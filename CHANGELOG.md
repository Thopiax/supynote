# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
- macOS menu bar app in `macos/` (build it yourself; not in the PyPI package). One click runs `supynote download Note --merge-by-date`; optional settings in `~/.config/supynote/sync.env`.

- `supynote send FILE...` uploads PDF and EPUB files to the tablet's `INBOX`, never overwriting (a taken name gets the date and time), and confirms each one by listing `INBOX` again.
- The menu bar app sends files: drop them on the icon, "Send File…", or Open With (also usable from the print dialog). One job at a time; files that arrive during a sync or send wait their turn.
- The menu bar app has Stop Syncing / Stop Sending in its menu: it stops the whole job, then sends any waiting files. Files written by `download` (the .note cache, converted PDFs, merged PDFs, dated markdown and its mirror into the journals folder) are now written to a `.part` file and renamed when complete, so an interrupted sync can't leave a truncated file; before, a half-downloaded .note with no size in the listing was skipped as done, and a half-written dated markdown replaced the old entry.
- The menu bar app opens at login (registered once on first launch; "Open at Login" in the menu turns it off for good).

### Fixed
- `merge` and `download Note --merge-by-date` now share cached LFM3 page reads: notes in the download cache are keyed relative to it, whatever the merge root. Existing cache keys stay valid.
- Device discovery ignores VPN tunnels and loopback, scans only the /24 around each real interface address, and accepts a host only if it answers HTTP on port 8089.
- Commands exit 1 on failure and print the success line only on success. `download` fails when the device is unreachable, its listing can't be read, or every file failed (some failures only warn); `merge` fails on a write error or a missing journals dir. Nothing to download or merge is still a success.

## [0.10.1] - 2026-12-02

### Fixed
- `merge` and `validate` skipped every note when the data path merely contained an output dir name as a substring (for example `md` inside a temp path). Output dirs are now matched by path component.

## [0.10.0] - 2026-12-02

### Added
- Opt-in LFM3 reader: `SUPYNOTE_READER=lfm3 supynote merge` reads every page locally with LFM3-VL-2B via mlx-vlm (8-bit MLX weights, no remote code; Apple Silicon, needs `uv`; run from a repo checkout, not the PyPI wheel). Reads are cached by ink hash in `~/.cache/supynote/pages.sqlite`. Optional vocabulary of proper nouns in `~/.config/supynote/vocab.txt` (`SUPYNOTE_VOCAB`). `merge --reread` ignores the cache. Vocab lines may be `Term <- Miss1, Miss2` to correct recurring misreadings in the output (cache keeps raw reads).
- Opt-in `SUPYNOTE_LINE_ARROW` (e.g. `SUPYNOTE_LINE_ARROW=↳`) normalizes line-start arrow misreadings in lfm3 output; the cache keeps raw reads.
- LFM3 reader prompt v2: an `EMPTY` sentinel for blank pages and a guard against the model narrating instead of transcribing (falls back to device text). Existing lfm3 cache rows re-read once.
- **Opting in rewrites existing markdown on the next `merge`.** The first run reads every page (roughly 2 to 3 s per page).

Default behaviour (`SUPYNOTE_READER` unset) is unchanged.

## [1.0.0] - 2025-12-05

### Initial Release

This is the first public release of supynote-cli, a command-line tool for interacting with Supernote e-ink tablets over local network.

#### Features
- **Device Discovery**: Auto-discovery of Supernote devices on local network
- **File Management**: List and browse files on device
- **High-Performance Downloads**: Parallel async downloads with configurable workers (20-30x faster than sync)
- **PDF Conversion**: Convert .note files to high-quality vector PDFs using supernotelib
- **OCR Support**: Multiple OCR engines for handwritten text recognition
  - Native text extraction (default, fast)
  - TrOCR (Microsoft, handwriting-optimized)
  - LLaVA (via Ollama, advanced)
  - Gemini API integration
- **Date-Based Merging**: Automatically merge PDFs by date with markdown generation
- **Apple Silicon Support**: MPS acceleration for OCR on M1/M2/M3/M4 Macs
- **CLI Commands**: find, list, download, convert, ocr, merge, browse, info, validate

#### Architecture
- Domain-Driven Design (DDD) layered architecture
- Separation of concerns: domain, application, infrastructure, presentation layers
- Repository pattern for data access
- Use case driven design
- Type hints throughout codebase

#### Performance
- Async HTTP with connection pooling and keep-alive
- Configurable worker concurrency for downloads and conversions
- Streaming file I/O for memory efficiency with large files
- Parallel PDF conversion with ThreadPoolExecutor
- Smart file size checking to skip unnecessary downloads

#### Documentation
- Comprehensive README with installation, usage, and troubleshooting
- Example automation scripts for Alfred (macOS) and remote sync
- Contributing guidelines and Code of Conduct
- GitHub issue and PR templates
- CI/CD with GitHub Actions

#### Developer Experience
- Modern Python tooling with uv support
- Optional dependencies for OCR features
- Comprehensive test suite (unit and integration)
- Pre-commit hooks compatible
- Multiple Python version support (3.8-3.12)

### Security
- No hardcoded credentials or personal data
- Environment variable support for configuration
- Secure network communication over local network only

---

## Future Releases

See [GitHub Issues](https://github.com/r4tb/supynote-cli/issues) for planned features and improvements.
