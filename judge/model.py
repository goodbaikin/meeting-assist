"""Load the base judge (optionally with a LoRA adapter) and score utterances."""
import torch
from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig

from prompt import Encoder

BASE = "kizuna-intelligence/sarashina2.2-3b-onepass-judge-ja"


def load(q4=True, adapter=None, train=False):
    tok = AutoTokenizer.from_pretrained(BASE)
    # use_kernels=False: transformers would otherwise fetch hub kernels that need triton, absent on Windows
    if q4:  # ~2.5 GB, so it fits beside a game and Whisper
        q = BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4", bnb_4bit_compute_dtype=torch.bfloat16)
        model = AutoModelForCausalLM.from_pretrained(BASE, quantization_config=q, device_map="cuda", use_kernels=False)
    else:
        model = AutoModelForCausalLM.from_pretrained(BASE, dtype=torch.bfloat16, device_map="cuda", use_kernels=False)
    if adapter:
        from peft import PeftModel
        model = PeftModel.from_pretrained(model, adapter, is_trainable=train)
    return model, Encoder(tok)


def answer_logits(model, enc, context, text, me=""):
    """Next-token logits over the whole vocabulary at the answer position."""
    x = torch.tensor([enc(context, text, me)], device=model.device)
    return model(input_ids=x, logits_to_keep=1).logits[0, -1].float()


@torch.no_grad()
def probability(model, enc, context, text, me=""):
    logits = answer_logits(model, enc, context, text, me)
    return torch.softmax(logits[[enc.yes, enc.no]], dim=-1)[0].item()
