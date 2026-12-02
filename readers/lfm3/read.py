"""LFM3-VL-2B page reader. JSONL in, JSONL out. Loads the model once."""
import json
import sys
import time

import torch
from PIL import Image
from transformers import AutoModelForImageTextToText, AutoProcessor

MODEL = "LiquidAI/LFM3-VL-2B"
PROMPT = "Transcribe the handwritten text on this page exactly, line by line. Output only the text."
NO_THINK = "<think>\n\n</think>\n\n"  # empty think block: answer directly

device = "mps" if torch.backends.mps.is_available() else "cpu"
processor = AutoProcessor.from_pretrained(MODEL)
model = AutoModelForImageTextToText.from_pretrained(MODEL, torch_dtype=torch.bfloat16).to(device).eval()


def read(png: str, vocab) -> str:
    prompt = PROMPT
    if vocab:
        prompt += "\nNames that may appear: " + ", ".join(vocab) + "."
    messages = [{"role": "user", "content": [{"type": "image"}, {"type": "text", "text": prompt}]}]
    text = processor.apply_chat_template(messages, add_generation_prompt=True, tokenize=False) + NO_THINK
    inputs = processor(images=[Image.open(png).convert("RGB")], text=text, return_tensors="pt").to(device)
    with torch.inference_mode():
        out = model.generate(**inputs, max_new_tokens=600, repetition_penalty=1.1, do_sample=False)
    return processor.decode(out[0, inputs["input_ids"].shape[1]:], skip_special_tokens=True).strip()


for line in sys.stdin:
    req = json.loads(line)
    t0 = time.monotonic()
    text = read(req["png"], req.get("vocab"))
    print(json.dumps({"id": req["id"], "text": text, "s": round(time.monotonic() - t0, 2)}), flush=True)
