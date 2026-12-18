"""Client for judge/server.py: how likely the remote utterance is addressed to me."""
import json
import urllib.request


def probability(url, context, text, timeout=3.0):
    req = urllib.request.Request(url.rstrip("/") + "/judge", json.dumps({"context": context, "text": text}).encode(),
                                 {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)["p"]
