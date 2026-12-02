"""Stands in for readers/lfm3/read.py. Behaviour picked by FAKE_MODE."""
import json
import os
import sys

mode = os.environ.get("FAKE_MODE", "ok")
if mode == "crash":
    sys.exit(1)
calls = 0
for line in sys.stdin:
    req = json.loads(line)
    vocab = req.get("vocab")
    if mode == "garbage":
        print("not json", flush=True)
        continue
    if mode == "empty":
        calls += 1
        text = "EMPTY" if calls == 1 else "second call"
    elif mode == "narrate":
        text = "The image appears to be blank." if vocab else "clean read"
    elif mode == "always_narrate":
        text = "Unfortunately I cannot read this page."
    elif mode == "junk":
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
