"""Stands in for readers/lfm3/read.py. Behaviour picked by FAKE_MODE."""
import json
import os
import sys

mode = os.environ.get("FAKE_MODE", "ok")
if mode == "crash":
    sys.exit(1)
for line in sys.stdin:
    req = json.loads(line)
    vocab = req.get("vocab")
    if mode == "garbage":
        print("not json", flush=True)
        continue
    if mode == "junk":
        text = "。" * 300 if vocab else "clean read"
    elif mode == "always_junk":
        text = "。" * 300
    elif mode == "dump":
        text = "\n".join(vocab) if vocab else "clean read"
    elif mode == "die_after_one":
        print(json.dumps({"id": req["id"], "text": "first", "s": 0}), flush=True)
        sys.exit(1)
    else:
        text = f"page {req['id']}" + (" with vocab" if vocab else "")
    print(json.dumps({"id": req["id"], "text": text, "s": 0}), flush=True)
