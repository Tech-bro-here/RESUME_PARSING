"""
resume_parser.py  —  v2  (OCR fallback added)

WHY BLANKS HAPPEN:
  Many Indian college students submit scanned/photographed PDFs — the PDF
  contains images of pages, not actual text. pypdf and pdfminer both return
  empty string for these. When text extraction returns empty, every field
  (name, email, phone, year, location, qualification, internship) comes back
  blank — because there is literally nothing for the AI extractor to read.

OCR STRATEGY:
  Step 1: Try pypdf + pdfminer as before (fast, works for text-layer PDFs).
  Step 2: If combined text is < 100 chars, assume image-based PDF.
           Convert each PDF page to an image (pdf2image / poppler),
           run Tesseract OCR on each image, combine results.
  Step 3: Return whichever result is longer (text-layer vs OCR).

  For DOCX/DOC: text extraction already works perfectly — no OCR needed.

DEPENDENCIES (add to requirements.txt):
  pdf2image>=1.17    pip install pdf2image
  pytesseract>=0.3   pip install pytesseract
  pillow>=10.0       pip install Pillow
  tesseract binary   sudo apt install tesseract-ocr   (already installed)
  poppler binary     sudo apt install poppler-utils   (already installed)
"""

import io
import logging
import tempfile
import os
import re
from pathlib import Path

logger = logging.getLogger(__name__)

# If extracted text is shorter than this, treat the PDF as image-based and run OCR
OCR_FALLBACK_THRESHOLD = 100   # characters

# Max pages to OCR per resume (resumes are 1-3 pages; cap for performance)
MAX_OCR_PAGES = 4


def extract_text_from_bytes(file_bytes: bytes, filename: str) -> str:
    """
    Extract text from resume. Tries multiple methods.
    For PDFs: text-layer first, then OCR if text is too short.
    Returns best result found — never raises exception.
    """
    ext = Path(filename).suffix.lower()
    text = ''

    try:
        if ext == '.pdf':
            text = _extract_pdf(file_bytes)
        elif ext == '.docx':
            text = _extract_docx(file_bytes)
        elif ext == '.doc':
            text = _extract_doc(file_bytes)
        else:
            logger.warning(f"Unsupported: {ext}")
            return ''
    except Exception as e:
        logger.error(f"Extraction failed for {filename}: {e}")
        return ''

    text = _clean(text)
    if text:
        logger.info(f"Extracted {len(text)} chars from {filename}")
    else:
        logger.warning(f"Zero text from {filename}")
    return text


def _extract_pdf(file_bytes: bytes) -> str:
    """
    Extract text from PDF.
    1. Try pypdf + pdfminer (fast, works for digital/text PDFs).
    2. If result is too short: OCR fallback (for scanned/image PDFs).
    """
    text_results = []

    # Method 1: pypdf
    try:
        import pypdf
        reader = pypdf.PdfReader(io.BytesIO(file_bytes))
        parts = []
        for page in reader.pages:
            try:
                t = page.extract_text()
                if t:
                    parts.append(t)
            except Exception:
                continue
        text = '\n'.join(parts)
        if text.strip():
            text_results.append(text)
    except Exception as e:
        logger.debug(f"pypdf failed: {e}")

    # Method 2: pdfminer
    try:
        from pdfminer.high_level import extract_text as pm_extract
        text = pm_extract(io.BytesIO(file_bytes)) or ''
        if text.strip():
            text_results.append(text)
    except Exception as e:
        logger.debug(f"pdfminer failed: {e}")

    # Best text-layer result
    best_text = ''
    if text_results:
        best_text = max(text_results, key=lambda t: len(t.strip()))

    # OCR FALLBACK: text layer too short → likely a scanned/image PDF
    if len(best_text.strip()) < OCR_FALLBACK_THRESHOLD:
        logger.info(
            f"Text layer short ({len(best_text.strip())} chars) "
            f"— trying OCR for image-based PDF"
        )
        ocr_text = _ocr_pdf(file_bytes)
        if len(ocr_text.strip()) > len(best_text.strip()):
            logger.info(f"OCR extracted {len(ocr_text.strip())} chars")
            return ocr_text
        else:
            logger.warning("OCR also returned short/empty text")

    return best_text


def _ocr_pdf(file_bytes: bytes) -> str:
    """
    Convert PDF pages to images and run Tesseract OCR on each.
    Returns combined text from all pages (up to MAX_OCR_PAGES).
    """
    try:
        from pdf2image import convert_from_bytes
    except ImportError:
        logger.warning("pdf2image not installed — run: pip install pdf2image")
        return ''

    try:
        import pytesseract
        from PIL import Image, ImageFilter
    except ImportError:
        logger.warning("pytesseract/Pillow not installed — run: pip install pytesseract Pillow")
        return ''

    try:
        images = convert_from_bytes(
            file_bytes,
            dpi=300,              # 300 DPI = best quality for OCR
            first_page=1,
            last_page=MAX_OCR_PAGES,
            fmt='PNG',
        )
    except Exception as e:
        logger.warning(f"pdf2image error: {e}")
        return ''

    parts = []
    for page_num, img in enumerate(images, 1):
        try:
            # 1. Grayscale — removes colour noise from fancy resume templates
            img = img.convert('L')

            # 2. Upscale if too small — Tesseract needs at least 1000px wide
            w, h = img.size
            if w < 1000:
                scale = 1000 / w
                img = img.resize((int(w * scale), int(h * scale)), Image.LANCZOS)

            # 3. Sharpen to improve character edge detection
            img = img.filter(ImageFilter.SHARPEN)

            # psm 3 = automatic page segmentation (works well for resume layouts)
            page_text = pytesseract.image_to_string(
                img, lang='eng',
                config='--oem 3 --psm 3'
            )
            if page_text.strip():
                logger.debug(f"  OCR page {page_num}: {len(page_text.strip())} chars")
                parts.append(page_text)

        except Exception as e:
            logger.warning(f"OCR page {page_num} failed: {e}")
            continue

    return '\n'.join(parts)


def _extract_docx(file_bytes: bytes) -> str:
    """Extract from DOCX — paragraphs + tables."""
    try:
        import docx
        doc = docx.Document(io.BytesIO(file_bytes))
        parts = []
        for p in doc.paragraphs:
            if p.text.strip():
                parts.append(p.text.strip())
        for table in doc.tables:
            for row in table.rows:
                row_texts = [c.text.strip() for c in row.cells if c.text.strip()]
                if row_texts:
                    parts.append(' | '.join(row_texts))
        return '\n'.join(parts)
    except Exception as e:
        logger.error(f"DOCX failed: {e}")
        return ''


def _extract_doc(file_bytes: bytes) -> str:
    """Extract from legacy DOC — try docx2txt first, then treat as DOCX."""
    try:
        import docx2txt
        with tempfile.NamedTemporaryFile(suffix='.doc', delete=False) as tmp:
            tmp.write(file_bytes)
            tmp_path = tmp.name
        try:
            text = docx2txt.process(tmp_path) or ''
            if text.strip():
                return text
        finally:
            try:
                os.unlink(tmp_path)
            except Exception:
                pass
    except Exception as e:
        logger.debug(f"docx2txt failed: {e}")

    # Some .doc files are actually DOCX internally
    try:
        return _extract_docx(file_bytes)
    except Exception:
        pass

    return ''


def _clean(text: str) -> str:
    """Normalize whitespace; remove null bytes and pure-noise lines."""
    if not text:
        return ''
    text = text.replace('\x00', ' ').replace('\r', '\n')
    text = re.sub(r'\n{3,}', '\n\n', text)
    text = re.sub(r' {3,}', ' ', text)
    # Drop lines that contain no alphanumeric characters (OCR border noise)
    lines = [l for l in text.split('\n') if re.search(r'[a-zA-Z0-9]', l)]
    return '\n'.join(lines).strip()