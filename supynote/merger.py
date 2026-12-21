#!/usr/bin/env python3

from pathlib import Path
from datetime import datetime, timedelta
from typing import List, Dict, Optional, Tuple
import hashlib
import os
import re
from dataclasses import dataclass, field

try:
    from pypdf import PdfWriter
    PYPDF_AVAILABLE = True
except ImportError:
    PYPDF_AVAILABLE = False

try:
    import supernotelib as sn
    from supynote.reading.render import render_page
    SUPERNOTELIB_AVAILABLE = True
except ImportError:
    SUPERNOTELIB_AVAILABLE = False

from supynote.atomic import atomic_copy, atomic_open
from supynote.reading.cache import DEFAULT_CACHE, PageCache
from supynote.reading.lfm3 import READER_ID, Lfm3Reader, ReaderUnavailable
from supynote.reading.vocab import apply_corrections, load_corrections, load_vocab, normalize_line_arrows


@dataclass
class MergeConfig:
    """Configuration for merging operations."""
    pdf_output_dir: str = "pdfs"  # Changed from "pdf_notes" to match new structure
    markdown_output_dir: str = "markdowns"  # Changed from "markdown_notes" to match new structure
    time_range: str = "all"  # week, 2weeks, month, year, all
    merge_by_date: bool = True
    merge_only_timestamped: bool = True  # Only merge files with timestamp names (YYYYMMDD_HHMMSS)
    journals_dir: Optional[Path] = None  # Optional directory to copy markdown files to
    assets_dir: Optional[Path] = None  # Optional directory to copy PDFs to (e.g., Logseq assets)
    force: bool = False  # Overwrite existing files in journals directory
    verbose: bool = False  # Per-file logging; off by default (one line per date + summary)
    reader: str = field(default_factory=lambda: os.environ.get("SUPYNOTE_READER", "device"))  # device | lfm3
    reread: bool = False  # lfm3: ignore the page cache
    cache_path: Optional[Path] = None  # None -> DEFAULT_CACHE
    vocab_path: Optional[Path] = None  # None -> SUPYNOTE_VOCAB or ~/.config/supynote/vocab.txt


class DateBasedMerger:
    """Handles merging of PDFs and Markdown files by date."""
    
    def __init__(self, config: MergeConfig = None):
        self.config = config or MergeConfig()
        self._page_cache = None
        self._lfm3 = None
        self._vocab_list = None
        self._corrections = None
        self._line_arrow = None
        self._lfm3_dead = None
        self._pages_read = 0

    def _cache(self):
        if self._page_cache is None:
            self._page_cache = PageCache(self.config.cache_path or DEFAULT_CACHE)
        return self._page_cache

    def _reader(self):
        if self._lfm3 is None:
            self._lfm3 = Lfm3Reader()
        return self._lfm3

    def _vocab_file(self) -> Path:
        default = Path.home() / ".config" / "supynote" / "vocab.txt"
        return self.config.vocab_path or Path(os.environ.get("SUPYNOTE_VOCAB", default))

    def _vocab(self):
        if self._vocab_list is None:
            self._vocab_list = load_vocab(self._vocab_file())
        return self._vocab_list

    def _correct(self, text: str) -> str:
        if self._corrections is None:
            self._corrections = load_corrections(self._vocab_file())
        if self._line_arrow is None:
            self._line_arrow = os.environ.get("SUPYNOTE_LINE_ARROW", "")
        return normalize_line_arrows(apply_corrections(text, self._corrections), self._line_arrow)

    def _in_output_dir(self, f: Path, directory: Path, *extra: str) -> bool:
        """True if f sits inside an output dir of `directory`, matched by path component, not substring."""
        for name in (self.config.pdf_output_dir, self.config.markdown_output_dir, *extra):
            p = Path(name)
            if p.is_absolute():
                if f.is_relative_to(p):
                    return True
            elif name in f.relative_to(directory).parts[:-1]:
                return True
        return False

    def _has_timestamp_pattern(self, filename: str) -> bool:
        """Check if filename has automatic timestamp pattern (YYYYMMDD_HHMMSS)."""
        return bool(re.match(r'^\d{8}_\d{6}', filename))

    def _extract_date_from_file(self, file_path: Path) -> Optional[datetime]:
        """
        Extract creation date from filename or metadata.
        Supports formats like: YYYYMMDD_HHMMSS
        """
        filename = file_path.stem
        
        # Try to parse YYYYMMDD_HHMMSS format
        if re.match(r'^\d{8}_\d{6}', filename):
            date_part = filename[:15]
            try:
                return datetime.strptime(date_part, '%Y%m%d_%H%M%S')
            except ValueError:
                pass
        
        # If it's a .note file, try to extract from metadata
        if file_path.suffix.lower() == '.note' and SUPERNOTELIB_AVAILABLE:
            try:
                notebook = sn.load_notebook(str(file_path))
                if notebook:
                    metadata = notebook.get_metadata()
                    if hasattr(metadata, 'header') and hasattr(metadata.header, 'created_time'):
                        return datetime.fromtimestamp(metadata.header.created_time)
            except:
                pass
        
        # For PDFs, check if there's a corresponding .note file
        if file_path.suffix.lower() == '.pdf':
            note_file = file_path.with_suffix('.note')
            if note_file.exists():
                return self._extract_date_from_file(note_file)
        
        # Fallback to file modification time
        return datetime.fromtimestamp(file_path.stat().st_mtime)
    
    def _get_time_cutoff(self) -> Optional[datetime]:
        """Calculate cutoff date based on time range."""
        if self.config.time_range == "all":
            return None
        
        now = datetime.now()
        if self.config.time_range == "week":
            return now - timedelta(days=7)
        elif self.config.time_range == "2weeks":
            return now - timedelta(days=14)
        elif self.config.time_range == "month":
            return now - timedelta(days=30)
        elif self.config.time_range == "year":
            return now - timedelta(days=365)
        return None
    
    def _group_files_by_date(self, files: List[Path]) -> tuple[Dict[str, List[Tuple[Path, datetime]]], int, List[Path]]:
        """
        Group files by date, filtering by time range and optionally by timestamp pattern.

        Returns:
            tuple: (files_by_date, skipped_count, non_timestamp_files)
        """
        files_by_date: Dict[str, List[Tuple[Path, datetime]]] = {}
        non_timestamp_files: List[Path] = []
        cutoff = self._get_time_cutoff()
        skipped = 0

        for file_path in files:
            # Check if file has timestamp pattern (if selective merging is enabled)
            if self.config.merge_only_timestamped and not self._has_timestamp_pattern(file_path.stem):
                # File doesn't have timestamp pattern - keep separately for individual conversion
                if cutoff:
                    # Still apply time filter to non-timestamp files
                    file_date = self._extract_date_from_file(file_path)
                    if file_date < cutoff:
                        skipped += 1
                        continue
                non_timestamp_files.append(file_path)
                continue

            # Extract date
            file_date = self._extract_date_from_file(file_path)

            # Apply time filter
            if cutoff and file_date < cutoff:
                skipped += 1
                continue

            date_str = file_date.strftime("%Y-%m-%d")

            if date_str not in files_by_date:
                files_by_date[date_str] = []
            files_by_date[date_str].append((file_path, file_date))

        # Sort files within each date by time
        for date_str in files_by_date:
            files_by_date[date_str].sort(key=lambda x: x[1])

        if non_timestamp_files:
            print(f"ℹ️ Found {len(non_timestamp_files)} files without timestamp names (will convert but not merge)")

        return files_by_date, skipped, non_timestamp_files
    
    def _journals_missing(self) -> bool:
        if self.config.journals_dir and not Path(self.config.journals_dir).is_dir():
            print(f"❌ Journals directory not found: {self.config.journals_dir}")
            return True
        return False

    def merge_pdfs_by_date(self, directory: Path) -> bool:
        """
        Merge PDF files by date into the configured output directory.

        Returns False on a write error; nothing to merge is a success.
        """
        if not PYPDF_AVAILABLE:
            print("❌ PyPDF not available. Run: uv add pypdf")
            return False
        
        # Find all PDF files, excluding output directories
        all_pdfs = list(directory.glob("**/*.pdf"))
        pdf_files = [
            f for f in all_pdfs
            if not self._in_output_dir(f, directory, "merged_by_date")
        ]
        
        if not pdf_files:
            print("ℹ️ No PDF files found to merge")
            return True
        
        # Group by date
        files_by_date, skipped, non_timestamp_files = self._group_files_by_date(pdf_files)
        
        if not files_by_date:
            if skipped > 0:
                print(f"✅ No PDFs to merge ({skipped} files outside {self.config.time_range} range)")
            else:
                print("✅ No PDFs to merge")
            return True
        
        # Create output directory
        output_dir = directory / self.config.pdf_output_dir
        output_dir.mkdir(parents=True, exist_ok=True)
        
        total_files = sum(len(files) for files in files_by_date.values())
        print(f"📚 Merging {total_files} PDFs into {len(files_by_date)} date-based files...")
        if skipped > 0:
            print(f"⏭️ Skipped {skipped} files outside {self.config.time_range} range")
        
        ok = True
        # Merge PDFs for each date
        for date_str, date_files in sorted(files_by_date.items()):
            output_file = output_dir / f"{date_str}.pdf"

            if self.config.verbose:
                action = "Updating" if output_file.exists() else "Creating"
                print(f"📝 {action} {date_str}.pdf with {len(date_files)} files...")

            merger = PdfWriter()

            added = 0
            for pdf_file, creation_time in date_files:
                try:
                    merger.append(str(pdf_file))
                    added += 1
                    if self.config.verbose:
                        print(f"  ✅ Added {pdf_file.name} ({creation_time.strftime('%H:%M:%S')})")
                except Exception as e:
                    print(f"  ❌ Error adding {pdf_file.name}: {e}")

            # Write merged PDF — one concise line per date unless verbose
            try:
                with atomic_open(output_file) as output:
                    merger.write(output)
                if self.config.verbose:
                    print(f"✅ Created {output_file.name} ({added} file{'s' if added != 1 else ''})")
            except Exception as e:
                print(f"❌ Error writing {output_file.name}: {e}")
                ok = False
            finally:
                merger.close()
        
        print(f"🎉 Merged PDFs saved to {output_dir}")
        self._print_summary(output_dir)
        return ok
    
    def _extract_text_from_note(self, note_path: Path, root: Optional[Path] = None) -> Optional[List[str]]:
        """Extract recognized text per page from a .note file.

        Decodes each page's on-device recognition layer directly instead of
        going through supernotelib's `TextConverter.convert()`. That converter
        returns None for the *entire* note unless the header's FILE_RECOGN_TYPE
        == '1' (`is_realtime_recognition()`) and each page's status equals a
        specific RECOGNSTATUS code. Firmware updates change those values, so
        notes with perfectly good recognized text were silently dropped and the
        date produced an empty markdown. The recognition blob is the same data
        the converter reads — we just don't gate on the flag/status codes; if it
        decodes to text, it's recognized.
        """
        if not SUPERNOTELIB_AVAILABLE:
            return None

        try:
            notebook = sn.load_notebook(str(note_path))
            decoder = sn.converter.Decoder.TextDecoder()
            n = notebook.get_total_pages()
            device = [self._device_text(decoder, notebook.get_page(i)) for i in range(n)]
            if self.config.reader != "lfm3":
                pages = [t for t in device if t]
            else:
                pages = self._lfm3_pages(notebook, note_path, root, device)
            return pages or None
        except Exception:
            return None

    def _device_text(self, decoder, page) -> Optional[str]:
        try:
            elements = decoder.decode(page.get_recogn_text())
        except Exception:
            return None
        if not elements:
            return None
        # Decoder returns one {'label','y'} per recognized text
        # element; top-to-bottom order is the reading order.
        elements.sort(key=lambda e: e['y'])
        text = '\n'.join(e['label'] for e in elements if e['label'].strip())
        return text if text.strip() else None

    @staticmethod
    def _page_key(note_path: Path, root: Optional[Path]) -> str:
        # Notes in the download cache key relative to it, so `merge` (root = cache) and
        # `download Note --merge-by-date` (root = cache/Note) share page reads.
        downloads = DEFAULT_CACHE.parent.resolve()
        resolved = Path(note_path).resolve()
        if resolved.is_relative_to(downloads):
            return resolved.relative_to(downloads).as_posix()
        return note_path.relative_to(root).as_posix() if root else note_path.name

    def _lfm3_pages(self, notebook, note_path, root, device):
        cache = self._cache()
        key = self._page_key(note_path, root)
        inks = [hashlib.sha256(notebook.get_page(i).get_totalpath() or b"").hexdigest() for i in range(len(device))]
        due = [i for i in range(len(device)) if self.config.reread or cache.due(key, i, inks[i], READER_ID)]
        if due:
            try:
                if self._lfm3_dead:
                    raise ReaderUnavailable(self._lfm3_dead)
                texts = self._reader().read([render_page(notebook, i) for i in due], self._vocab())
                rows = [(key, i, inks[i], READER_ID, t or device[i]) for i, t in zip(due, texts)]
                self._pages_read += len(due)
                if self._pages_read // 50 > (self._pages_read - len(due)) // 50:
                    print(f"📖 read {self._pages_read} pages")
            except ReaderUnavailable as e:
                if not self._lfm3_dead:
                    print(f"⚠️ lfm3 reader unavailable ({e}); using device text")
                self._lfm3_dead = str(e) or "unavailable"
                rows = [(key, i, inks[i], "device", device[i]) for i in due]
            except Exception as e:
                print(f"⚠️ lfm3 read failed ({type(e).__name__}); using device text for this note")
                rows = [(key, i, inks[i], "device", device[i]) for i in due]
            cache.put(rows)
        return [self._correct(t) for t in (cache.get(key, i) for i in range(len(device))) if t]

    def _detect_moments(self, pages: List[str]) -> List[Tuple[Optional[str], List[str]]]:
        r"""
        Parse pages and group them by 'moment' pattern.
        Returns list of (moment_title, content_lines) tuples.
        Moment title is detected by pattern: ^-?\s*[mM][eE]?\s*\.?\s*\d+
        Matches: m. 7, M. 8, me 10, - m. 5, ME. 3, etc.
        """
        moments = []
        current_moment_title = None
        current_moment_content = []

        # More permissive pattern: optional dash/bullet, m/M/me/ME, optional dot, spaces, digits
        moment_pattern = re.compile(r'^-?\s*[mM][eE]?\s*\.?\s*\d+')

        for page in pages:
            lines = page.strip().split('\n')

            # Check if first line is a moment marker
            if lines and moment_pattern.match(lines[0].strip()):
                # Save previous moment if exists
                if current_moment_content:
                    moments.append((current_moment_title, current_moment_content))

                # Start new moment
                first_line = lines[0].strip()
                first_line = re.sub(r'^-\s*', '', first_line)  # Remove leading dash

                # Check if there's a dash anywhere in the line (indicating bullet content)
                if ' - ' in first_line or ' -' in first_line:
                    # Find the first occurrence of ' -' (dash with space before or after)
                    dash_idx = first_line.find(' -')
                    if dash_idx > 0:
                        # Split on the dash
                        current_moment_title = first_line[:dash_idx].strip()
                        content_after_dash = first_line[dash_idx+1:].strip()  # Skip the space and dash
                        if content_after_dash:
                            current_moment_content = [content_after_dash] + [line for line in lines[1:] if line.strip()]
                        else:
                            current_moment_content = [line for line in lines[1:] if line.strip()]
                    else:
                        # Shouldn't happen but fallback
                        current_moment_title = first_line
                        current_moment_content = [line for line in lines[1:] if line.strip()]
                else:
                    # No dash, keep whole line as title
                    current_moment_title = first_line
                    current_moment_content = [line for line in lines[1:] if line.strip()]
            else:
                # Continue current moment
                current_moment_content.extend([line for line in lines if line.strip()])

        # Add the last moment
        if current_moment_content:
            moments.append((current_moment_title, current_moment_content))

        return moments

    def _format_text_as_bullets(self, lines: List[str], indent_level: int = 1) -> str:
        """
        Convert text lines to Logseq-style bullets.
        indent_level: number of indentation levels (1 = 4 spaces)

        Handles:
        - Lines starting with '-' or '*' as bullet points
        - Lines starting with '↳' as sub-bullets (indented one level deeper)
        - Lines without markers are continuations of the previous bullet/sub-bullet
        """
        if not lines:
            return ""

        base_indent = "    " * indent_level
        bullets = []

        for line in lines:
            line = line.strip()
            if not line:
                continue

            # Check if it's a sub-bullet marker (↳)
            if line.startswith('↳'):
                sub_text = line[1:].strip()
                # Remove any leading bullet marker from sub-text
                sub_text = re.sub(r'^[-*]\s+', '', sub_text)
                if sub_text:
                    bullets.append(f"{base_indent}    - {sub_text}")
                continue

            # Check if line starts with a bullet marker
            if re.match(r'^[-*]\s+', line):
                # Remove the bullet marker and create new bullet
                text = re.sub(r'^[-*]\s+', '', line)
                bullets.append(f"{base_indent}- {text}")
            else:
                # This is a continuation of the previous bullet
                if bullets:
                    bullets[-1] = f"{bullets[-1]} {line}"
                else:
                    # No previous bullet, create a new one
                    bullets.append(f"{base_indent}- {line}")

        return '\n'.join(bullets)


    def merge_markdown_by_date(self, directory: Path) -> bool:
        """
        Create markdown files by date from .note files only.

        Returns False on a write error or a missing journals dir; nothing to merge is a success.
        """
        if self._journals_missing():
            return False

        # Find all .note files
        note_files = list(directory.glob("**/*.note"))
        
        # Exclude output directories
        note_files = [
            f for f in note_files
            if not self._in_output_dir(f, directory)
        ]
        
        all_files = note_files
        
        if not all_files:
            print("ℹ️ No files found to create markdown from")
            return True
        
        # Group by date
        files_by_date, skipped, non_timestamp_files = self._group_files_by_date(all_files)
        
        if not files_by_date:
            if skipped > 0:
                print(f"✅ No files to process ({skipped} files outside {self.config.time_range} range)")
            else:
                print("✅ No files to process")
            return True
        
        # Create output directory
        output_dir = directory / self.config.markdown_output_dir
        output_dir.mkdir(parents=True, exist_ok=True)
        
        total_files = sum(len(files) for files in files_by_date.values())
        print(f"📝 Creating {len(files_by_date)} markdown files from {total_files} source files...")
        if skipped > 0:
            print(f"⏭️ Skipped {skipped} files outside {self.config.time_range} range")
        
        ok = True
        # Create markdown for each date
        for date_str, date_files in sorted(files_by_date.items()):
            output_file = output_dir / f"{date_str}.md"

            if self.config.verbose:
                action = "Updating" if output_file.exists() else "Creating"
                print(f"📝 {action} {date_str}.md with {len(date_files)} files...")

            markdown_content = []

            for file_path, creation_time in date_files:
                # Extract pages from .note file
                pages = self._extract_text_from_note(file_path, root=directory)

                if not pages:
                    if self.config.verbose:
                        print(f"  ⏭️ No text in {file_path.name}")
                    continue

                if self.config.verbose:
                    print(f"  ✅ Extracted text from {file_path.name}")

                # Process each page as its own section
                moment_pattern = re.compile(r'^-?\s*[mM][oOeE]?\s*\.?\s*\d+')

                for page_idx, page_text in enumerate(pages):
                    lines = page_text.strip().split('\n')
                    if not lines or not any(line.strip() for line in lines):
                        continue

                    # Add page divider between pages
                    if markdown_content:
                        markdown_content.append("---")

                    first_line = lines[0].strip()
                    first_line = re.sub(r'^-\s*', '', first_line)  # Remove leading dash

                    # Check if first line is a moment marker
                    if moment_pattern.match(first_line):
                        # Check if there's a dash in the line (indicating bullet content)
                        if ' - ' in first_line or ' -' in first_line:
                            dash_idx = first_line.find(' -')
                            if dash_idx > 0:
                                # Split on the dash
                                moment_title = first_line[:dash_idx].strip()
                                content_after_dash = first_line[dash_idx+1:].strip()

                                # Add moment heading
                                markdown_content.append(f"- ## {moment_title}")

                                # Format content starting with text after dash
                                content_lines = [content_after_dash] + [line for line in lines[1:] if line.strip()]
                                bullets = self._format_text_as_bullets(content_lines)
                                if bullets:
                                    markdown_content.append(bullets)
                            else:
                                # Shouldn't happen but fallback
                                markdown_content.append(f"- ## {first_line}")
                                content_lines = [line for line in lines[1:] if line.strip()]
                                bullets = self._format_text_as_bullets(content_lines)
                                if bullets:
                                    markdown_content.append(bullets)
                        else:
                            # No dash, whole first line is title
                            markdown_content.append(f"- ## {first_line}")
                            content_lines = [line for line in lines[1:] if line.strip()]
                            bullets = self._format_text_as_bullets(content_lines)
                            if bullets:
                                markdown_content.append(bullets)
                    else:
                        # No moment marker, just format all lines as bullets
                        content_lines = [line for line in lines if line.strip()]
                        bullets = self._format_text_as_bullets(content_lines)
                        if bullets:
                            markdown_content.append(bullets)

            # Write markdown file
            content = '\n'.join(markdown_content)
            if not content.strip():
                # No recognized text for this date (pages lack on-device text
                # recognition, or the .note failed to parse). Skip rather than
                # write a 0-byte file that clobbers a previously-good entry.
                print(f"  ⏭️ No recognized text for {date_str}.md, skipping (kept existing)")
                continue
            try:
                with atomic_open(output_file, 'w', encoding='utf-8') as f:
                    # Join with single newline between sections
                    f.write(content)
                if self.config.verbose:
                    print(f"✅ Created {output_file.name}")

                # Mirror into the journals dir if configured. This is a mirror
                # of the freshly-derived markdown (guaranteed non-empty by the
                # guard above), so always overwrite. The old `not exists() or
                # force` gate meant a sync that refreshed recognition never
                # reached the vault if a stale/empty file already sat there —
                # the good text stayed stranded in the cache.
                if self.config.journals_dir:
                    journals_path = Path(self.config.journals_dir)
                    if output_file.parent.resolve() == journals_path.resolve():
                        pass  # Already written directly to journals_dir
                    elif journals_path.exists():
                        journal_file = journals_path / output_file.name
                        existed = journal_file.exists()
                        atomic_copy(output_file, journal_file)
                        if self.config.verbose:
                            action = "Overwrote" if existed else "Copied to"
                            print(f"  📔 {action} journals: {journal_file}")
                    else:
                        print(f"  ⚠️ Journals directory not found: {journals_path}")
            except Exception as e:
                print(f"❌ Error writing {output_file.name}: {e}")
                ok = False
        
        if self._lfm3:
            self._lfm3.close()
        print(f"🎉 Markdown files saved to {output_dir}")
        self._print_summary(output_dir)
        return ok
    
    def merge_all_by_date(self, directory: Path) -> bool:
        """
        Merge both PDFs and create markdown files by date. Returns False if either step failed.
        """
        if self._journals_missing():
            return False
        print("🚀 Starting date-based merge operation...")
        print(f"📅 Time range: {self.config.time_range}")
        print(f"📁 PDF output: {self.config.pdf_output_dir}/")
        print(f"📁 Markdown output: {self.config.markdown_output_dir}/")
        print()
        
        print("=" * 50)
        print("PDF MERGING")
        print("=" * 50)
        pdf_ok = self.merge_pdfs_by_date(directory)
        
        print()
        
        # Create markdown files
        print("=" * 50)
        print("MARKDOWN CREATION")
        print("=" * 50)
        md_ok = self.merge_markdown_by_date(directory)
        
        print()
        if not (pdf_ok and md_ok):
            print("❌ Merge finished with errors")
            return False
        print("✨ All merge operations completed!")
        return True
    
    def _print_summary(self, output_dir: Path) -> None:
        """Print summary of files in output directory."""
        files = sorted(output_dir.glob("*"))
        if files:
            print(f"\n📊 Summary - {len(files)} files in {output_dir.name}/:")
            total_size = 0
            for file in files[:10]:  # Show first 10 files
                size_mb = file.stat().st_size / (1024 * 1024)
                total_size += size_mb
                print(f"  📄 {file.name} ({size_mb:.1f} MB)")
            if len(files) > 10:
                print(f"  ... and {len(files) - 10} more files")
            print(f"  💾 Total size: {total_size:.1f} MB")

    def validate_text_recognition(self, directory: Path, sort_by_missing: bool = False, min_missing: int = 0) -> dict:
        """
        Scan all .note files and report text recognition status.

        Args:
            directory: Directory to scan
            sort_by_missing: If True, sort by missing pages count; otherwise sort by date
            min_missing: Only show files with at least this many unrecognized pages

        Returns dict with:
            - files_with_text: List of (path, pages_with_text, total_pages)
            - files_without_text: List of (path, total_pages)
            - files_partial_text: List of (path, pages_with_text, total_pages)
        """
        if not SUPERNOTELIB_AVAILABLE:
            print("❌ supernotelib not available. Install with: uv add supernotelib")
            return {'files_with_text': [], 'files_without_text': [], 'files_partial_text': []}

        note_files = list(directory.glob("**/*.note"))

        # Exclude output directories
        note_files = [
            f for f in note_files
            if not self._in_output_dir(f, directory)
        ]

        # Filter by time range (note content date, mtime fallback) — matches merge/download semantics
        cutoff = self._get_time_cutoff()
        if cutoff:
            before = len(note_files)
            note_files = [
                f for f in note_files
                if (d := self._extract_date_from_file(f)) is None or d >= cutoff
            ]
            skipped = before - len(note_files)
            if skipped:
                print(f"⏭️  Skipped {skipped} files outside {self.config.time_range} range")

        results = {
            'files_with_text': [],
            'files_without_text': [],
            'files_partial_text': [],
        }

        print(f"🔍 Scanning {len(note_files)} .note files for text recognition...")

        for note_path in sorted(note_files):
            try:
                notebook = sn.load_notebook(str(note_path))
                total_pages = notebook.get_total_pages()
                converter = sn.converter.TextConverter(notebook)

                pages_with_text = 0
                pages_with_content = 0  # Pages that have handwriting (strokes)

                for page_num in range(total_pages):
                    try:
                        page = notebook.get_page(page_num)
                        # Check if page has actual content (handwritten strokes)
                        # Use get_totalpath() which contains the stroke data
                        totalpath = page.get_totalpath()
                        has_content = totalpath is not None and len(totalpath) > 0

                        if has_content:
                            pages_with_content += 1
                            # Check if text was recognized
                            page_text = converter.convert(page_num)
                            if page_text and page_text.strip():
                                pages_with_text += 1
                    except:
                        continue

                # Only count pages with content (ignore empty pages)
                if pages_with_content == 0:
                    # All pages are empty - this is fine
                    results['files_with_text'].append((note_path, 0, 0))
                elif pages_with_text == 0:
                    results['files_without_text'].append((note_path, pages_with_content))
                elif pages_with_text < pages_with_content:
                    results['files_partial_text'].append((note_path, pages_with_text, pages_with_content))
                else:
                    results['files_with_text'].append((note_path, pages_with_text, pages_with_content))

            except Exception as e:
                results['files_without_text'].append((note_path, 0))

        # Combine all files with missing pages and sort together
        all_missing = []
        for note_path, pages_with_content in results['files_without_text']:
            all_missing.append((note_path, 0, pages_with_content, pages_with_content))  # (path, recognized, content, missing)
        for note_path, pages_with_text, pages_with_content in results['files_partial_text']:
            missing = pages_with_content - pages_with_text
            all_missing.append((note_path, pages_with_text, pages_with_content, missing))

        # Filter by min_missing threshold
        if min_missing > 0:
            all_missing = [x for x in all_missing if x[3] >= min_missing]

        # Sort by missing pages or by date
        if sort_by_missing:
            all_missing.sort(key=lambda x: x[3], reverse=True)
            print(f"\n📄 Files missing text (sorted by missing pages):\n")
        else:
            all_missing.sort(key=lambda x: x[0].name, reverse=True)
            print(f"\n📄 Files missing text (sorted by date, newest first):\n")

        for note_path, pages_with_text, pages_with_content, missing in all_missing:
            if pages_with_text == 0:
                print(f"  ❌ {note_path.name}: 0/{pages_with_content} content pages ({missing} unrecognized)")
            else:
                print(f"  ⚠️  {note_path.name}: {pages_with_text}/{pages_with_content} content pages ({missing} unrecognized)")

        # Print summary
        total_unrecognized = (
            sum(t[1] for t in results['files_without_text']) +
            sum(t[2] - t[1] for t in results['files_partial_text'])
        )
        print(f"\n📊 Summary:")
        print(f"   ✅ Files fully recognized: {len(results['files_with_text'])}")
        print(f"   ⚠️  Files partially recognized: {len(results['files_partial_text'])}")
        print(f"   ❌ Files not recognized: {len(results['files_without_text'])}")
        print(f"   📝 Total unrecognized content pages: {total_unrecognized}")

        return results

    def print_fix_instructions(self, results: dict) -> None:
        """Print instructions for fixing missing text recognition."""
        if not results['files_without_text'] and not results['files_partial_text']:
            print("\n✨ All files have complete text recognition!")
            return

        print("\n📝 To fix missing text recognition:")
        print("   1. Open each file on your Supernote device")
        print("   2. Use the 'Convert' menu to run text recognition")
        print("   3. Re-sync/download the files")
        print("\n   Files needing attention:")

        for path, content_pages in results['files_without_text']:
            print(f"   - {path.name} ({content_pages} content pages, none recognized)")

        for path, recognized, content_pages in results['files_partial_text']:
            print(f"   - {path.name} ({recognized}/{content_pages} content pages recognized)")