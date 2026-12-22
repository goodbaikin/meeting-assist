"""LoRA-tune the judge on rows of {"context": [...], "text": ..., "label": 0|1, "me": my name (optional)}.

python judge/train.py --out adapter_dir --val val.jsonl [--test test.jsonl] train1.jsonl [train2.jsonl ...]
Prints the best-F1 threshold on --val (use it as judge.threshold) and on --test when given.
"""
import argparse
import json
import random
import time

import torch
from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training

from model import answer_logits, load, probability

ap = argparse.ArgumentParser()
ap.add_argument("train", nargs="+")
ap.add_argument("--val", required=True)
ap.add_argument("--test")
ap.add_argument("--out", required=True)
ap.add_argument("--epochs", type=int, default=2)
ap.add_argument("--bf16", action="store_true")
args = ap.parse_args()
torch.manual_seed(0)
random.seed(0)
model, enc = load(q4=not args.bf16)
if not args.bf16:
    model = prepare_model_for_kbit_training(model)
model = get_peft_model(model, LoraConfig(r=16, lora_alpha=32, lora_dropout=0.05, task_type="CAUSAL_LM",
                                         target_modules=["q_proj", "k_proj", "v_proj", "o_proj",
                                                         "gate_proj", "up_proj", "down_proj"]))


def rows(path):
    return [json.loads(line) for line in open(path, encoding="utf-8")]


@torch.no_grad()
def report(name, items):
    model.eval()
    probs = [probability(model, enc, it["context"], it["text"], it.get("me", "")) for it in items]
    model.train()
    pairs = sorted(((p, it["label"]) for p, it in zip(probs, items) if it["label"] is not None), key=lambda t: -t[0])
    P = sum(lab for _, lab in pairs)
    tp = fp = 0
    best = (0, 0, 0, 1.0)
    for p, lab in pairs:
        tp += lab
        fp += 1 - lab
        if lab:
            best = max(best, (2 * tp / (2 * tp + fp + P - tp), tp, fp, p))
    print(f"{name}: best F1 {best[0]:.2f} hit {best[1]}/{P} false {best[2]} threshold {best[3]:.3f}", flush=True)
    return probs


train = [r for path in args.train for r in rows(path)]
data = train + [r for r in train if r["label"]] * 2  # positives are ~10%
opt = torch.optim.AdamW([p for p in model.parameters() if p.requires_grad], lr=2e-4)
ACC = 8
steps = args.epochs * len(data) // ACC
sched = torch.optim.lr_scheduler.LambdaLR(opt, lambda s: min(1.0, (s + 1) / 20) * max(0.0, 1 - s / steps))
model.train()
t0, step = time.time(), 0
for ep in range(args.epochs):
    random.shuffle(data)
    for k, r in enumerate(data):
        target = torch.tensor([enc.yes if r["label"] else enc.no], device=model.device)
        loss = torch.nn.functional.cross_entropy(answer_logits(model, enc, r["context"], r["text"], r.get("me", ""))[None], target)
        (loss / ACC).backward()
        if (k + 1) % ACC == 0:
            opt.step()
            sched.step()
            opt.zero_grad()
            step += 1
            if step % 50 == 0:
                print(f"epoch {ep} step {step}/{steps} loss {loss.item():.3f} {time.time() - t0:.0f}s", flush=True)
    report(f"val after epoch {ep}", rows(args.val))
model.save_pretrained(args.out)
if args.test:
    report("test", rows(args.test))
print("done", round(time.time() - t0))
