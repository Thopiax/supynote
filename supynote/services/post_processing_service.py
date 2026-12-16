"""Shared post-processing service for OCR and merging operations."""
import os
from pathlib import Path
from typing import Optional
from concurrent.futures import ThreadPoolExecutor, as_completed


class PostProcessingService:
    """Handles OCR and merging operations after download/conversion."""
    
    def process_downloaded_files(
        self,
        local_dir: Path,
        device,
        args,
        conversion_workers: int = 8,
        output_dir: Optional[Path] = None
    ) -> bool:
        """Process downloaded files with OCR and merger. Returns False if the merge failed."""
        
        # OCR the converted PDFs if requested (do this BEFORE merging)
        if getattr(args, 'ocr', False):
            self._process_ocr(local_dir, args, conversion_workers)
        
        # Merge searchable PDFs by date if requested (do this AFTER OCR)
        if getattr(args, 'merge_by_date', False):
            return self._process_merger(local_dir, device, args, output_dir)
        return True
    
    def _process_ocr(self, local_dir: Path, args, conversion_workers: int) -> None:
        """Handle OCR processing."""
        print("🔍 Starting OCR processing...")
        from ..ocr.native_service import NativeSupernoteService
        from ..converter import PDFConverter
        
        native_service = NativeSupernoteService()
        
        # Find all .note files that were converted
        all_note_files = list(local_dir.glob("**/*.note"))
        
        # Filter by time range if specified
        if getattr(args, 'time_range', 'all') != "all":
            temp_converter = PDFConverter()
            note_files = [f for f in all_note_files if temp_converter._should_include_file(f, args.time_range)]
            if len(note_files) < len(all_note_files):
                print(f"🔍 Creating searchable PDFs for {len(note_files)} files (filtered from {len(all_note_files)} by time range)...")
            else:
                print(f"🔍 Creating searchable PDFs for {len(note_files)} files...")
        else:
            note_files = all_note_files
            print(f"🔍 Creating searchable PDFs for {len(note_files)} files...")
        
        def process_note_for_ocr(note_file):
            pdf_file = note_file.with_suffix('.pdf')
            if not pdf_file.exists():
                return False
            searchable_pdf = pdf_file.with_stem(f"{pdf_file.stem}_searchable")
            try:
                # Pass existing PDF to avoid reconversion
                success = native_service.convert_note_to_searchable_pdf(
                    note_file, searchable_pdf, existing_pdf_path=pdf_file)
                if success and searchable_pdf.exists():
                    # Swap the searchable PDF into the original's place
                    pdf_file.unlink(missing_ok=True)
                    searchable_pdf.rename(pdf_file)
                    return True
                # Drop any stray partial output so it isn't merged later
                searchable_pdf.unlink(missing_ok=True)
            except Exception as e:
                print(f"  ❌ OCR failed for {note_file.name}: {e}")
                searchable_pdf.unlink(missing_ok=True)
            return False
        
        successful_ocr = 0
        with ThreadPoolExecutor(max_workers=conversion_workers) as executor:
            futures = {executor.submit(process_note_for_ocr, note_file): note_file 
                      for note_file in note_files}
            
            for future in as_completed(futures):
                if future.result():
                    successful_ocr += 1
        
        print(f"🎉 Created {successful_ocr}/{len(note_files)} searchable PDFs")
        
        # Display warning summary
        warning_summary = native_service.get_warning_summary()
        if warning_summary:
            print(f"\n⚠️ Text recognition warnings found in {len(warning_summary)} document(s):")
            for doc_path, warnings in sorted(warning_summary.items()):
                filename = Path(doc_path).name
                print(f"  📄 {filename}: {len(warnings)} page(s) with incomplete recognition")
            
            # Save report if requested
            report_path = local_dir / "ocr_warnings_report.txt"
            native_service.save_warning_report(report_path)
            print(f"  📝 Full report saved to: {report_path}")
    
    def _process_merger(self, local_dir: Path, device, args, output_dir: Optional[Path] = None) -> bool:
        """Handle merger processing."""
        print("🚀 Starting merger processing...")
        from ..merger import DateBasedMerger, MergeConfig
        
        # Get journals directory from env var or args
        journals_dir_str = os.environ.get("SUPYNOTE_JOURNALS_DIR") or getattr(args, 'journals_dir', None)
        journals_dir = Path(journals_dir_str) if journals_dir_str else None

        # Resolve output roots
        if output_dir:
            pdf_output = str(output_dir / "pdfs")
            markdown_output = str(output_dir / "markdowns")
        else:
            pdf_output = str(device.pdfs_dir)
            markdown_output = str(device.markdowns_dir)

        # When journals_dir provided, write both markdowns and merged PDFs there.
        if journals_dir is not None:
            markdown_output = str(journals_dir)
            pdf_output = str(journals_dir)

        merge_config = MergeConfig(
            pdf_output_dir=pdf_output,
            markdown_output_dir=markdown_output,
            time_range=getattr(args, 'time_range', 'all'),
            merge_only_timestamped=getattr(args, 'merge_only_timestamped', True),
            journals_dir=journals_dir,
            verbose=getattr(args, 'verbose', False),
        )
        merger = DateBasedMerger(merge_config)
        return merger.merge_all_by_date(local_dir)