#!/bin/bash
# One-click Supernote sync for the menu bar app: download new notes and update the dated markdown.
# On failure the last line starts with "❌ "; the app shows that line in its bubble.
# `sync.sh --notes-dir` prints the folder the dated markdown lands in.
# `sync.sh --send FILE...` sends PDF or EPUB files to the Supernote INBOX instead of syncing.
set -uo pipefail
export LC_ALL=en_US.UTF-8  # apps start without a locale
# Appended, not prepended: an app starts with a bare PATH, and a PATH you set wins.
export PATH="$PATH:$HOME/.local/bin:$HOME/.cargo/bin:/opt/homebrew/bin:/usr/local/bin"

# Optional settings, plain VAR=value lines: SUPYNOTE_JOURNALS_DIR, SUPYNOTE_READER,
# SUPYNOTE_LINE_ARROW, SUPYNOTE_AFTER_SYNC. SUPYNOTE_SYNC_ENV points elsewhere (tests).
settings="${SUPYNOTE_SYNC_ENV:-$HOME/.config/supynote/sync.env}"
if [ -f "$settings" ]; then set -a; . "$settings"; set +a; fi

# Where `supynote download` writes markdown: the journals dir, else <output dir>/markdowns.
notes_dir="${SUPYNOTE_JOURNALS_DIR:-${SUPYNOTE_OUTPUT_DIR:-$HOME/Documents/Supernote/data}/markdowns}"
if [ "${1:-}" = --notes-dir ]; then echo "$notes_dir"; exit 0; fi

fail() { printf '\n❌ %s\n' "$1"; exit 1; }

command -v supynote >/dev/null || fail "Can’t find the supynote command. Install it, then click again."

log="$(mktemp)"
trap 'rm -f "$log"' EXIT

if [ "${1:-}" = --send ]; then
  shift
  supynote send "$@" 2>&1 | tee "$log"
  if [ "${PIPESTATUS[0]}" -ne 0 ]; then
    # Same two lines as below mean the device was out of reach. Otherwise `supynote send`
    # has already named each file and its reason; show the last one.
    if grep -qE '^❌ (No Supernote device found|.*Error connecting to device)' "$log"; then
      fail "Can’t find your Supernote. Turn on its screen and Browse & Access, then try again."
    fi
    reason="$(grep '^❌ ' "$log" | grep -v '^❌ Command failed' | tail -1)"
    fail "${reason#❌ }"
  fi
  printf '\n✅ Sent to Supernote.\n'
  exit 0
fi

[ -z "${SUPYNOTE_JOURNALS_DIR:-}" ] || [ -d "$SUPYNOTE_JOURNALS_DIR" ] || fail "Can’t find your journals folder."

supynote download Note --merge-by-date 2>&1 | tee "$log"
if [ "${PIPESTATUS[0]}" -ne 0 ]; then
  # supynote exits 1 on any failure. These two lines are how it says the device was out of
  # reach: discovery found nothing, or the device didn't answer. Anything else came later.
  if grep -qE '^❌ (No Supernote device found|Error connecting to device)' "$log"; then
    fail "Can’t find your Supernote. Turn on its screen and Browse & Access, then click again."
  fi
  fail "Found your Supernote, but couldn’t update the notes. The log has the details."
fi

if [ -n "${SUPYNOTE_AFTER_SYNC:-}" ] && ! bash -c "$SUPYNOTE_AFTER_SYNC"; then
  printf '\n⚠️ Synced, but the after-sync command failed.\n'
else
  printf '\n✅ Synced.\n'
fi
