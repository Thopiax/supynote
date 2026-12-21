# Send files to the Supernote from the Mac app

Drop a PDF or EPUB on the menu bar pencil and it lands in the tablet's `INBOX`. supynote finds the tablet.

Confirmed 2026-12-21 on the real tablet: `POST http://<ip>:8089/INBOX`, multipart, field `file`, part type `application/octet-stream` puts the file in INBOX.

## 1. `supynote send FILE...`

- Finds the device as the other commands do (honours `--ip` and `--port`), uploads each file to `INBOX`.
- Accepts `.pdf` and `.epub` (any case). Anything else, a missing file or a folder is rejected with a plain reason before any network call.
- Never overwrites: list INBOX first; if the name is taken, add date and time to the second. An overwrite could cost annotations. If the listing can't be read, do not guess the name is free: use the timestamped name.
- After uploading, list INBOX again and report success only if the file is there. Print the name as it is on the tablet.
- Several files: carry on after one fails, name each failure, exit non-zero if any failed.
- Stream the body from disk if `requests` alone can; otherwise mark the memory ceiling with a `ponytail:` comment. No new dependency. Upload timeouts must not cut off a large PDF.
- Follow the existing command, use case, dispatcher and container pattern, with the least code that fits it.

## 2. Mac app (`macos/`)

- Drop one or more files on the menu bar icon to send them; highlight the icon during a valid drag. Left click still syncs, right click still opens the menu.
- Menu gets "Send File…" (open panel, PDF and EPUB, multiple selection), so there is a route without dragging.
- The app also handles files opened with it (`application(_:open:)`, document types PDF and EPUB as Viewer, rank Alternate so it never becomes the default). That gives Finder's "Open With" and, through an alias in `~/Library/PDF Services`, a "Send to Supernote" entry in the macOS print dialog. Check that a print-dialog file still exists when the send runs, copying it first if needed. Do not install the alias from build.sh; document the one-line command in the README.
- Sending uses the same phases, icon, error bubble and log pattern as syncing, with its own wording: "Sending to Supernote", "Sent to Supernote". After a send, `lastSync` must not change.
- One job at a time. Files that arrive during a sync or send wait and go next; they are never dropped silently.
- The shell side reuses sync.sh's PATH, locale, settings and `fail` conventions, without running a sync. Pass filenames as arguments, never through string interpolation.
- User-facing text is plain and short, in the style already there: "Can’t find your Supernote. Turn on its screen and Browse & Access, then try again."

## 3. Always running

- The app registers itself as a login item with `SMAppService.mainApp` (no LaunchAgent, no helper), once, on first launch (a never-registered app reports `.notFound`, so register unless `.enabled` or `.requiresApproval`). That is remembered once registered (or already in place) in UserDefaults (`loginItemOffered`), so turning it off later is respected and never undone.
- Menu item "Open at Login" with a checkmark read from the live `SMAppService.mainApp.status`. `.requiresApproval` opens System Settings' Login Items from the item. A failed registration shows its reason in the error bubble when the user clicked the item; on first launch it is only logged.
- Quit still quits until next login.
- Launching the app again while it runs: LaunchServices opens a bundle once and activates the running copy (only `open -n` or running the executable directly makes a second one), so no extra code.
- `--self-check` registers nothing. The decision logic is pure and self-checked; the registration itself is not exercised in tests.

## 4. Stop

- Right-click menu: "Stop Syncing" or "Stop Sending" under the status line while a job runs. Left click does nothing while busy.
- Stop ends the job's whole process group (jobs start through perl's `setpgrp`), waits until it is empty, SIGKILLs after 3 s, then sends any waiting files at once. No bubble, no checkmark, `lastSync` unchanged. A job that finished by itself keeps its real result. Quit uses the same function.
- Writers `download` goes through write to `.<name>.part` in the same folder and `os.replace` it (`supynote/atomic.py`), so a kill never leaves a truncated file.

## Checks

- pytest: upload against a local mock server (path, field, filename including accents and spaces, exact bytes), name collision, wrong type, one failure among several, missing after upload, exit codes.
- Extend `tests/unit/test_macos_sync.py` for the send script path (success, not found, filename with spaces and quotes) and the app's `--self-check` for any new pure logic.
- Build to a temp path with `APP_PATH`; full existing test suite stays green.

## Out of scope

The Chrome extension, web page capture, folder choice, format conversion, renaming the app.
