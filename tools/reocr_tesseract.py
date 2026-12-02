"""Re-read the Circular Finder's scanned pages with Tesseract (English, and Hindi + English),
keep whichever English reading is better, and add the Hindi text that was never read.

    python tools/reocr_tesseract.py <work_dir>            # OCR and report; changes nothing
    python tools/reocr_tesseract.py <work_dir> --apply    # write into src/data/circulars-corpus.json

Why: the corpus was built with Windows OCR, which on this machine reads English only.
Bilingual DGMS circulars lost their Hindi half, Hindi-only scans read as noise, and
Hindi typed in the legacy Kruti Dev font (a real text layer that extracts as Latin
gibberish, dropped by build_circular_corpus.strip_kruti) was never recovered.

For every entry:
  * scanned pages (text layer under 300 characters) are OCR'd twice: `eng` for the
    English reading and `hin+eng` for the Hindi lines;
  * pages whose text layer is Kruti Dev Hindi are OCR'd with `hin+eng` for their Hindi;
  * English: the new reading replaces the old one only when it scores at least 0.02
    higher on the corpus vocabulary (tools/ocr_quality.py's measure);
    and only if it keeps at least 90% of the old reading's words (a shorter reading with
    cleaner words is lost text, not an improvement);
  * Hindi: lines that are mostly Devanagari are kept as `text_hi` when, after dropping
    DGMS's letterhead, they are real prose (is_hindi); the circular page shows them under
    their own heading.
Only circulars that own all their pages are touched: in the compilations several short
circulars share a page, and a page's reading can't be attributed to one of them.
Ids, titles and references are not touched. Renders and OCR are cached in
<work_dir>/pages/, so a second run is quick. Needs: pymupdf, Tesseract with eng+hin
(see tools/tess_ocr.py).
"""
import json, os, re, sys
from collections import Counter
import pymupdf
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from tess_ocr import ocr_pages, page_png, split_scripts, has_kruti, DEV
from build_circular_corpus import clean
from pii import scrub
import ocr_quality

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CORPUS = os.path.join(ROOT, 'src', 'data', 'circulars-corpus.json')
SEED = os.path.join(ROOT, 'src', 'data', 'regulations-full-seed.json')
REG = os.environ.get('MINING_REGULATION_DIR', r'C:\Users\Mangalam\Mining Regulation')
COMPILATION = {'upto2017': 'CIRCULARSNew_19092025.pdf', '2018_2024': 'DGMScircularsfrom20182024_06122024.pdf'}


def index_pdfs():
    idx = {}
    for dp, ds, fs in os.walk(REG):
        ds[:] = [d for d in ds if d not in ('_extracted', 'tools')]
        for f in fs:
            if f.lower().endswith('.pdf'):
                idx.setdefault(f.lower(), os.path.join(dp, f))
    return idx


def vocabulary(entries):
    v = Counter(w for e in entries if not e.get('ocr') for w in re.findall(r'[a-z]{3,}', e['text'].lower()))
    return {w for w, n in v.items() if n >= 3}


def score(text, known):
    ws = re.findall(r'[A-Za-z]{3,}', text)
    return (sum(1 for w in ws if w.lower() in known) / len(ws), len(ws)) if ws else (0.0, 0)


HI_WORD = re.compile(r'[ऀ-ॿ]+')
# DGMS's own letterhead, printed in Hindi on every page: not part of any circular.
LETTERHEAD = set('भारत सरकार श्रम एवं रोजगार मंत्रालय खान सुरक्षा महानिदेशालय राष्ट्र सेवा सत्यमेव जयते वर्ष '
                 'खनिकों स्वास्थ्य प्रतिबद्ध वर्षों अधिक समर्पित'.split())
# Ordinary Hindi words (postpositions, auxiliaries, conjunctions). Real Hindi prose is
# roughly a quarter of these; OCR noise from drawings and English pages repeats one or
# two of them ("के न के न"), so variety is required as well.
GRAMMAR = set('के में है हैं और का की को से पर ने यह इस उस एक कि भी जो तथा या नहीं द्वारा लिए तक साथ हो होने '
              'गया गई किया करने जाता जाये जाने अपने सभी प्रत्येक उक्त ऐसे इसके'.split())


def hindi_clean(t):
    out = []
    for l in t.splitlines():
        l = re.sub(r'\s+', ' ', l).strip(' |_-—')
        ws = HI_WORD.findall(l)
        if len(DEV.findall(l)) < 4 or not ws:
            continue
        if sum(w in LETTERHEAD or w in ('की', 'में', 'से', 'के', 'एवं', 'लिए') for w in ws) / len(ws) >= 0.6:
            continue
        out.append(l)
    return scrub('\n'.join(out))


def is_hindi(t):
    """Genuine Hindi prose: 60+ Hindi words, 12%+ grammar words, 8+ different ones, and
    words of normal length (noise is mostly one- and two-letter fragments)."""
    ws = HI_WORD.findall(t)
    if len(ws) < 60:
        return False
    g = [w for w in ws if w in GRAMMAR]
    return len(g) / len(ws) >= 0.12 and len(set(g)) >= 8 and sum(len(w) >= 4 for w in ws) / len(ws) >= 0.35


def main(work, apply=False):
    corpus = json.load(open(CORPUS, encoding='utf-8'))
    seed = {r['slug']: r for r in json.load(open(SEED, encoding='utf-8'))}
    idx = index_pdfs()
    known = vocabulary(corpus)
    pngdir = os.path.join(work, 'pages'); os.makedirs(pngdir, exist_ok=True)
    plan, docs, missing = [], {}, []
    owners = Counter((e['set'], n) for e in corpus if e['set'] in COMPILATION
                     for n in range(int(e['page']), int(e['page_end']) + 1))
    shared = 0
    for k, e in enumerate(corpus):
        if e['set'] in COMPILATION and any(owners[(e['set'], n)] > 1 for n in range(int(e['page']), int(e['page_end']) + 1)):
            shared += 1; continue
        if e['set'] in COMPILATION:
            path, first, last = idx.get(COMPILATION[e['set']].lower()), int(e['page']), int(e['page_end'])
        else:
            r = seed.get(e.get('library_slug') or '')
            path = idx.get((r or {}).get('source_filename', '').lower()) if r else None
            first, last = 1, None
        if not path:
            missing.append(e['id']); continue
        d = docs.get(path) or docs.setdefault(path, pymupdf.open(path))
        last = min(last or d.page_count, d.page_count)
        for n in range(first, last + 1):
            p = d[n - 1]; t = p.get_text()
            scanned = len(re.sub(r'\s', '', t)) < 300 and bool(p.get_images())
            kruti = not scanned and has_kruti(t)
            if not (scanned or kruti) or (not e.get('ocr') and not kruti):
                plan.append((k, n, t, None)); continue
            png = page_png(p, os.path.join(pngdir, f"{os.path.basename(path)[:40]}__p{n:04d}.png"))
            plan.append((k, n, t, (png, scanned)))
    jobs = [x[3][0] for x in plan if x[3]]
    print(f'{len(corpus)} entries; {len(jobs)} pages to OCR ({sum(1 for x in plan if x[3] and x[3][1])} scanned, '
          f'{sum(1 for x in plan if x[3] and not x[3][1])} Kruti Dev); no source PDF for {len(missing)}; '
          f'{shared} share pages with another circular and are left alone', flush=True)
    hin = dict(zip(jobs, ocr_pages(jobs, 'hin+eng')))
    eng = dict(zip([x[3][0] for x in plan if x[3] and x[3][1]], ocr_pages([x[3][0] for x in plan if x[3] and x[3][1]], 'eng')))
    by = {}
    for k, n, t, ocr in plan:
        by.setdefault(k, []).append((n, t, ocr))
    stats = Counter(); report = []
    for k, pages in by.items():
        e = corpus[k]
        hi = '\n'.join(hindi_clean(split_scripts(hin[o[0]])) for _, _, o in pages if o)
        if e.get('ocr') and any(o and o[1] for _, _, o in pages):
            new = clean('\n'.join(eng[o[0]] if (o and o[1]) else t for _, t, o in pages))
            s_old, n_old = score(e['text'], known); s_new, nw = score(new, known)
            if nw >= 20 and nw >= 0.9 * n_old and s_new >= s_old + 0.02:
                report.append(f"{e['id']}: English {s_old:.2f} -> {s_new:.2f}, words {n_old} -> {nw}")
                stats['english improved'] += 1
                if apply:
                    e['text'] = new
        if is_hindi(hi):
            stats['hindi added'] += 1
            report.append(f"{e['id']}: Hindi {len(HI_WORD.findall(hi))} words :: {hi[:160]!r}")
            if apply:
                e['text_hi'] = hi
    if apply:
        ocr_quality.annotate(corpus)
        raw = open(CORPUS, 'rb').read()
        nl = '\r\n' if b'\r\n' in raw[:5000] else '\n'
        open(CORPUS, 'w', encoding='utf-8', newline=nl).write(json.dumps(corpus, ensure_ascii=False, indent=0))
    poor = sum(1 for e in corpus if e.get('ocr') and float(e.get('ocr_quality') or 1) < ocr_quality.POOR)
    print(dict(stats), '| poor scans now:', poor)
    open(os.path.join(work, 'reocr_report.txt'), 'w', encoding='utf-8').write('\n'.join(report))


if __name__ == '__main__':
    main([a for a in sys.argv[1:] if not a.startswith('--')][0], '--apply' in sys.argv)
