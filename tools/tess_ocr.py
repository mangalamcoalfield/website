"""Tesseract OCR for the regulation corpus: English, Hindi or both, run in parallel.

    from tess_ocr import ocr_pages, page_png, has_kruti, split_scripts
    texts = ocr_pages([png1, png2], lang='hin+eng')

Why: the Windows OCR engine on this machine reads English only (en-US / en-GB), so
Hindi on scanned DGMS circulars, and Hindi set in the legacy Kruti Dev font (which
extracts as Latin gibberish), was never read. Tesseract 5 with the tessdata_best
`hin` model reads both scripts on the same page.

Setup (once): Tesseract 5 (C:\\Program Files\\Tesseract-OCR) and a tessdata folder
holding eng/hin/osd .traineddata. The folder is taken from TESSDATA_PREFIX, else
..\\corpus-work\\tessdata next to the repo (hin.traineddata from
github.com/tesseract-ocr/tessdata_best, ~11 MB).
"""
import os, re, shutil, subprocess
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXE = shutil.which('tesseract') or r'C:\Program Files\Tesseract-OCR\tesseract.exe'
TESSDATA = os.environ.get('TESSDATA_PREFIX') or os.path.join(os.path.dirname(ROOT), 'corpus-work', 'tessdata')
DEV = re.compile(r'[\u0900-\u097f]')
LAT = re.compile(r'[A-Za-z]')


def page_png(page, path, dpi=300):
    """Render a PyMuPDF page to a greyscale PNG (cached)."""
    if not os.path.exists(path):
        import pymupdf
        page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY).save(path)
    return path


def ocr_one(png, lang='hin+eng', psm=3):
    """Text of one image; cached next to it as <png>.<lang>.txt."""
    cache = f"{png}.{lang.replace('+', '_')}.txt"
    if os.path.exists(cache):
        return open(cache, encoding='utf-8').read()
    r = subprocess.run([EXE, png, '-', '-l', lang, '--psm', str(psm), '--tessdata-dir', TESSDATA],
                       capture_output=True, text=True, encoding='utf-8', errors='replace')
    open(cache, 'w', encoding='utf-8').write(r.stdout)
    return r.stdout


def ocr_pages(pngs, lang='hin+eng', workers=12):
    with ThreadPoolExecutor(workers) as ex:
        return list(ex.map(lambda p: ocr_one(p, lang), pngs))


def devanagari_share(text):
    d, l = len(DEV.findall(text)), len(LAT.findall(text))
    return d / (d + l) if d + l else 0.0


def split_scripts(text, min_share=0.6):
    """Lines that are mostly Devanagari (Hindi) — the Hindi part of a bilingual page."""
    return '\n'.join(l for l in text.splitlines() if len(DEV.findall(l)) >= 4 and devanagari_share(l) >= min_share)


def has_kruti(text, min_lines=3):
    """Does an extracted text layer carry Hindi in a legacy (Kruti Dev-style) font?"""
    import sys
    sys.path.insert(0, os.path.join(ROOT, 'tools'))
    from build_circular_corpus import strip_kruti
    return sum(1 for l in text.splitlines() if l.strip() and strip_kruti(l) != l) >= min_lines
