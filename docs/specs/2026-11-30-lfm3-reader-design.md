# LFM3 reader: supynote reads every page itself

Date: 2026-11-30 · Status: approved in chat, spec under review

## Summary

With `SUPYNOTE_READER=lfm3`, supynote stops depending on the Supernote's on-device recognition. Every page is then read on the Mac by **LFM3-VL-2B**, with a vocabulary of names from zenborg added to the prompt. Each page is read once, keyed by a hash of its ink, so there is never a full re-index again.

## Why

- 407 of 4,286 cached pages (9.5 %) have no device text, so their days get no markdown. Today the only fix is re-running recognition on the device.
- The device can't be given a vocabulary list. LFM3 can.
- Downstream tools (search indexes, journals) can import supynote's markdown instead of each reading the pages again.

## Spike evidence (2026-11-30, local, numbers only)

| Finding | Consequence |
|---|---|
| transformers 5.24.1 returns junk (repeated `。` or `---`) on every page, including pages that read fine before. 5.21 works | Junk detection is a required guard, not optional. Update 2026-12-02: 5.21 only worked through the model repo's remote code, and 5.24 has a native `lfm3_vl` but returned junk, so the runtime is now mlx-vlm 0.8.2 with `LFM3-VL-2B-MLX-8bit`. The WER and name numbers in this table were measured on bf16 transformers and are pending re-validation on MLX |
| With the template visible, the notebook grid renders as heavy lines and breaks reading | Render with the background layer `INVISIBLE` |
| Render at 2/3 of 1404×1872, on a white background (the PNG has alpha) | 1–5 s/page, median 2.3 s on MPS |
| 32 pages: 6 % median WER against device text, with or without vocab | LFM3 and the device are about equally close. Neither is gold |
| Names recovered: 25/32 without vocab, 31/32 with it | Vocab goes in the prompt |
| With vocab, one page in 32 copied out the whole list (114 terms). Zero insertions on 8 control pages with no names | Guard: more than 8 distinct vocab terms in one transcript → re-read that page without vocab |

## Decisions

| Topic | Decision |
|---|---|
| Which text wins | Opt-in. With `SUPYNOTE_READER=lfm3`, LFM3 + vocab reads every page and the device text is only a fallback. Unset, supynote behaves exactly as in 0.9.x |
| Compatibility | The published package must not change for existing users: `readers/lfm3` isn't in the wheel, needs `uv` and mlx-vlm, and runs on Apple Silicon only. The changelog notes that opting in rewrites existing markdown on the next `merge` |
| Page identity | `sha256(page.get_totalpath())`, the ink strokes only, so a template change doesn't trigger a re-read. Key: `(note path relative to the data dir, page index)` |
| Cache | SQLite at `~/.cache/supynote/pages.sqlite`: key, `ink_hash`, `reader`, `text`, `read_at`. Derived data: deleting it means a re-read, not lost notes |
| When a page is due | Its `ink_hash` changed, **or** its `reader` is not the configured reader. Device-fallback rows upgrade themselves on the next run |
| Vocab changes | They do **not** invalidate the cache, otherwise adding one name would mean a 2.7 h re-read. `supynote read --reread [--since DATE]` forces it |
| Reader id | `lfm3-vl-2b-mlx8@<prompt version>`. Bumping the prompt version re-reads everything, on purpose |
| Reader runtime | `readers/lfm3/` is its own uv project (`mlx-vlm==0.8.2`, pillow; model `LiquidAI/LFM3-VL-2B-MLX-8bit`, no remote code executed). A subprocess per batch, JSONL on stdin and stdout, so the model loads once per batch. mlx stays out of supynote's dependencies |
| Vocab source | A plain file, `SUPYNOTE_VOCAB` (default `~/.config/supynote/vocab.txt`), one term per line, proper nouns only. supynote never calls zenborg. Generating the file from zenborg's people, places, areas and project habits is a separate one-off (a skill or script through the zenborg MCP) |
| Corrections | Vocab lines may be `Term <- Miss1, Miss2`. Exact, case-sensitive, whole-word replacement applied at output time; the cache keeps raw reads, so a new correction needs no re-read |
| Guards | (1) Junk: fewer than 4 distinct lines and more than 200 chars, or under 2 % word characters → retry once without vocab, then fall back to device text. (2) List dump: more than 8 distinct vocab terms → retry without vocab. (3) Narration: a transcript starting with a describing phrase ("the image", "I cannot", ...) is treated like junk. (4) Sentinel: the prompt asks for exactly `EMPTY` on a page with no handwriting; that is an empty page, no retry (prompt v2) |
| Fallback | Subprocess fails (missing env, crash, timeout) → device text for that batch, with `reader = "device"` and one log line per batch. The next run upgrades those rows |
| Config | `SUPYNOTE_READER=device` (default, the old behaviour) or `lfm3`. `SUPYNOTE_LFM3_PROJECT` defaults to the repo's `readers/lfm3` |
| Backfill | No new command. The first `supynote merge` reads every due page: about 2.7 h for 4,286 pages, with a progress line every 50 pages. Interrupting is safe because rows are committed per batch |
| Privacy | Everything runs locally. Page images are never stored, only rendered in memory to read. The vocab file holds personal names, so it stays under `~/.config`, never in the repo |

## Architecture

```
merge ─▶ _extract_text_from_note(note)
           │ for each page: ink_hash = sha256(totalpath)
           ▼
     PageCache.due(key, ink_hash, reader)? ──no──▶ cached text
           │yes (collected per note, then batched)
           ▼
     render_page(nb, i): background INVISIBLE, alpha on white, 2/3 scale
           ▼
     Lfm3Reader.read(batch, vocab) ──▶ subprocess readers/lfm3/read.py (JSONL)
           ▼
     guards (junk, list dump) ──retry without vocab──▶ device text fallback
           ▼
     PageCache.put(...) ──▶ pages → _detect_moments → markdown (unchanged)
```

## Units

| Unit | Does | Depends on |
|---|---|---|
| `readers/lfm3/read.py` | JSONL in `{"id", "png" (path), "vocab": [..]?}`, JSONL out `{"id", "text", "s"}`. The no-think prefill, `max_new_tokens=600`, `repetition_penalty=1.1`, greedy decoding, with an empty think block prefilled so the model answers directly | mlx-vlm 0.8.2 |
| `supynote/reading/render.py` | `render_page(notebook, index) -> PIL.Image` | supernotelib, PIL |
| `supynote/reading/cache.py` | `PageCache(path)`: `due()`, `get()`, `put()`, stdlib `sqlite3` | stdlib |
| `supynote/reading/lfm3.py` | `Lfm3Reader.read(images, vocab) -> list[str]`: writes temp PNGs, runs the subprocess, applies the guards | subprocess |
| `supynote/reading/vocab.py` | `load_vocab(path) -> list[str]`, `count_terms(text, vocab) -> int` | stdlib |
| `merger._extract_text_from_note` | Orchestrates the above. Its output (one string per page, `None` if empty) is unchanged | the units above |

## Testing

- Unit tests (no model runtime): cache due/hit/miss and reader upgrade; both guards, with a fake reader that returns junk or a list dump; fallback to device text when the subprocess exits non-zero; `count_terms` with accents and multi-word terms (`New York`, `Café de Flore`).
- Default unchanged: with `SUPYNOTE_READER` unset, `merge` output is byte-identical to before, and no subprocess is spawned.
- Manual smoke run: `SUPYNOTE_READER=lfm3 supynote merge` on a dir holding 3 notes, then check that the markdown has text for a page with no device text.
- Never commit fixtures containing real page content or vocab. Fixtures are synthetic.

## Out of scope

- Generating `vocab.txt` from zenborg (a separate one-off).
- Downstream consumers of the markdown.
- Line rects or crops. LFM3 returns text only.

## Sequencing

`feat/validate-time-range` has uncommitted edits to `_extract_text_from_note`. Those must be committed or merged before the build branches, or the build will conflict with them.
