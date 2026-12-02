"""LFM3-VL-2B page reader on mlx-vlm. JSONL in, JSONL out. Loads the model once."""
import json
import sys
import time

from mlx_vlm import generate, load
from mlx_vlm.prompt_utils import apply_chat_template

MODEL = "LiquidAI/LFM3-VL-2B-MLX-8bit"
PROMPT = "Transcribe the handwritten text on this page exactly, line by line. Output only the text. Write a hooked arrow at the start of a line as ↳. If the page has no handwriting, output exactly: EMPTY"

model, processor = load(MODEL)


def read(png: str, vocab) -> str:
    prompt = PROMPT
    if vocab:
        prompt += "\nNames that may appear: " + ", ".join(vocab) + "."
    p = apply_chat_template(processor, model.config, prompt, num_images=1)
    # the template ends with "<think>": close it so the model answers directly
    p += "\n\n</think>\n\n" if p.rstrip().endswith("<think>") else "<think>\n\n</think>\n\n"
    r = generate(model, processor, p, [png], max_tokens=600, verbose=False, temperature=0.0, repetition_penalty=1.1)
    return getattr(r, "text", r).strip()


for line in sys.stdin:
    req = json.loads(line)
    t0 = time.monotonic()
    text = read(req["png"], req.get("vocab"))
    print(json.dumps({"id": req["id"], "text": text, "s": round(time.monotonic() - t0, 2)}), flush=True)
