"""Client for the readers/lfm3 subprocess, with the junk and list-dump guards."""
import json
import os
import select
import subprocess
import tempfile
from pathlib import Path
from typing import Optional

from .vocab import count_terms

PROMPT_VERSION = 2
READER_ID = f"lfm3-vl-2b-mlx8@{PROMPT_VERSION}"
DEFAULT_PROJECT = Path(
    os.environ.get("SUPYNOTE_LFM3_PROJECT", Path(__file__).resolve().parents[2] / "readers" / "lfm3")
)


class ReaderUnavailable(Exception):
    pass


def is_junk(text: str) -> bool:
    lines = {l.strip() for l in text.splitlines() if l.strip()}
    word_share = sum(c.isalnum() for c in text) / max(len(text), 1)
    return (len(lines) < 4 and len(text) > 200) or (bool(text) and word_share < 0.02)


NARRATION_PREFIXES = (
    "the image", "the handwritten", "this page", "the page", "the user", "i cannot", "i can't",
    "i'm unable", "i am unable", "there is no", "there are no", "unfortunately",
)


def is_narration(text: str) -> bool:
    """The model described the page instead of transcribing it. May false-positive on real text."""
    return text.strip().lower().startswith(NARRATION_PREFIXES)


def is_list_dump(text: str, vocab: list[str]) -> bool:
    return count_terms(text, vocab) > 8


class Lfm3Reader:
    def __init__(self, cmd: Optional[list[str]] = None, project: Path = DEFAULT_PROJECT, timeout: float = 300):
        self._cmd = cmd or ["uv", "run", "--project", str(project), "python", str(Path(project) / "read.py")]
        self._needs_project = cmd is None and not Path(project, "read.py").exists()
        self._timeout = timeout  # ponytail: one timeout for load + read; split if first-page loads exceed it
        self._proc = None

    def _start(self):
        if self._needs_project:
            raise ReaderUnavailable(f"no reader project at {self._cmd[3]}")
        if self._proc is None:
            try:
                self._proc = subprocess.Popen(
                    self._cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1
                )
            except OSError as e:
                raise ReaderUnavailable(str(e)) from e

    def _ask(self, rid: str, png: str, vocab: Optional[list[str]]) -> str:
        self._start()
        try:
            self._proc.stdin.write(json.dumps({"id": rid, "png": png, "vocab": vocab}) + "\n")
            self._proc.stdin.flush()
        except (BrokenPipeError, OSError) as e:
            self.close()
            raise ReaderUnavailable("reader exited") from e
        ready, _, _ = select.select([self._proc.stdout], [], [], self._timeout)
        line = self._proc.stdout.readline() if ready else ""
        if not line:
            self.close()
            raise ReaderUnavailable("reader timed out or exited")
        try:
            return json.loads(line)["text"]
        except (ValueError, KeyError, TypeError) as e:
            self.close()
            raise ReaderUnavailable("reader sent a malformed line") from e

    def read(self, images, vocab: list[str]) -> list[Optional[str]]:
        out: list[Optional[str]] = []
        with tempfile.TemporaryDirectory() as tmp:
            for i, img in enumerate(images):
                png = str(Path(tmp) / f"{i}.png")
                img.save(png)
                text = self._ask(str(i), png, vocab or None)
                if text.strip() == "EMPTY":
                    out.append(None)
                    continue
                if vocab and (is_junk(text) or is_narration(text) or is_list_dump(text, vocab)):
                    text = self._ask(str(i), png, None)
                bad = not text.strip() or text.strip() == "EMPTY" or is_junk(text) or is_narration(text)
                out.append(None if bad else text)
        return out

    def close(self) -> None:
        if self._proc:
            try:
                self._proc.stdin.close()
            except OSError:
                pass
            self._proc.kill()
            self._proc.wait()
            self._proc = None
