"""Catalogue DGMS Safety Alerts (dgms.gov.in mid=1362) in the regulations library and the
Circular Finder.

    python tools/add_safety_alerts.py <alerts.json> <pdf_dir> <work_dir> [--apply]

alerts.json maps each PDF file name to {"url": <DGMS link>, "label": <listing text>, "verified": true
(optional: the label was checked by hand, e.g. the alert names no mine)}.
For every PDF:
  * pages are read from the text layer; a page with almost no text is OCR'd with
    Tesseract (Hindi + English, tools/tess_ocr.py), because many alerts are scans
    with the Hindi covering letter first;
  * the title comes from the DGMS listing ("SAFETY ALERT : 28/2026: Fatal accident ...")
    — but the listing sometimes puts a label on the wrong file, so the place named in
    the label must also appear in the document's own text; if it doesn't, the title is
    taken from the document's "Subject" line instead and the row is reported;
  * relevance 2 for coal mines, 3 for metal, stone, oil and other mines.
Writes <work_dir>/pages_library.json (input for tools/build_circular_corpus.library())
and <work_dir>/alerts_seed.json. --apply adds the rows to src/data/regulations-full-seed.json
(existing slugs are left alone).
"""
import json, os, re, sys
import pymupdf
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from tess_ocr import ocr_pages, page_png

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SEED = os.path.join(ROOT, 'src', 'data', 'regulations-full-seed.json')
COAL = re.compile(r'\bcoal|collier|incline|\bOCP\b|opencast coal|\b(?:BCCL|CCL|ECL|WCL|SECL|MCL|NCL|SCCL|NLC|lignite)\b|coalfield', re.I)
OTHER = re.compile(r'\b(?:stone|granite|marble|quarry|iron ore|manganese|bauxite|limestone|gold|copper|zinc|lead|oil|gas|well|rig|sand ?stone|road metal|dolomite|chromite|mica|uranium)\b', re.I)
STOP = {'mine', 'mines', 'colliery', 'fatal', 'accident', 'occurred', 'due', 'the', 'and', 'of', 'at', 'in', 'ltd', 'm/s', 'opencast', 'project'}


def slug_of(fn):
    return re.sub(r'-+', '-', re.sub(r'[^a-z0-9]+', '-', os.path.splitext(fn)[0].lower())).strip('-')


def date_of(fn, label):
    """Issue date from the file name or listing: 2018-02-02, 26-11-2016, 11-26-2016 (US order),
    14082026 (DDMMYYYY) — the first that is a real date."""
    for s in (fn, label):
        m = re.search(r'(20\d\d)[-_.](\d{1,2})[-_.](\d{1,2})(?!\d)', s)
        if m:
            y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
            if 1 <= mo <= 12 and 1 <= d <= 31:
                return f'{y:04d}-{mo:02d}-{d:02d}'
        m = (re.search(r'(?<!\d)(\d{1,2})[-_.](\d{1,2})[-_.](20\d\d)(?!\d)', s) or re.search(r'(?<!\d)(\d{2})(\d{2})(20\d\d)(?!\d)', s)
             or re.search(r'(?<![\dA-Za-z])(\d{1,2})[-_.](\d{1,2})[-_.](\d{2})(?!\d)', s))
        if m:
            a, b, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
            y = y + 2000 if y < 100 else y
            d, mo = (b, a) if a <= 12 < b else (a, b)          # 11-26-2016 is US order
            if 1 <= d <= 31 and 1 <= mo <= 12 and 2000 <= y <= 2030:
                return f'{y:04d}-{mo:02d}-{d:02d}'
    return None


def parse_label(label):
    label = re.sub(r'[​\s]+', ' ', label).strip()
    m = re.match(r'SAFETY ALERT\s*:?\s*(\d{1,3})\s*/\s*(20\d\d)\s*:?\s*(.*)$', label, re.I)
    if not m:
        return None, None, label
    subj = re.sub(r'\((?:cause|location)\)\s*', '', m.group(3)).strip(' .:-')
    return int(m.group(1)), int(m.group(2)), subj


def subject_from_text(text):
    m = re.search(r'(?:Sub(?:ject)?\s*[:.-]|विषय\s*:)\s*(.{20,320}?)(?:\n\n|\.\s+(?:\d|[A-Z])|$)', text, re.S)
    return re.sub(r'\s+', ' ', m.group(1)).strip(' .') if m else ''


ACRO = {'ug': 'UG', 'oc': 'OC', 'ocp': 'OCP', 'ocm': 'OCM', 'do': 'DO', 'secl': 'SECL', 'ccl': 'CCL', 'ecl': 'ECL', 'bccl': 'BCCL',
        'wcl': 'WCL', 'mcl': 'MCL', 'ncl': 'NCL', 'sccl': 'SCCL', 'ntpc': 'NTPC', 'ongc': 'ONGC', 'sail': 'SAIL', 'moil': 'MOIL',
        'nmdc': 'NMDC', 'hzl': 'HZL', 'ltd': 'Ltd', 'ltd.': 'Ltd.', 'pvt': 'Pvt', 'pvt.': 'Pvt.', 'm/s': 'M/s', 'i': 'I', 'ii': 'II',
        'iii': 'III', 'iv': 'IV', 'v': 'V', 'vi': 'VI'}
SMALL = {'a', 'an', 'and', 'at', 'by', 'due', 'for', 'from', 'in', 'into', 'of', 'on', 'the', 'to', 'with', 'while', 'during', 'near'}


def sentence_case(s):
    """Old DGMS labels are all lower case ("fatal accident at dhori khas colliery of m/s
    central coalfields ltd."): keep the first word as a sentence start and give the place
    and company after "at" its capitals; leave labels that already have capitals alone."""
    s = re.sub(r'\s+', ' ', s).strip()
    if s.isupper():
        s = s.lower()
    ws = re.findall(r'[A-Za-z]{3,}', s)
    if ws and sum(w[0].isupper() for w in ws) / len(ws) > 0.3:
        return s[:1].upper() + s[1:]
    words, out, place = s.split(' '), [], False
    for i, w in enumerate(words):
        lw = w.lower()
        if i == 0:
            out.append(w[:1].upper() + w[1:]); continue
        if lw in ('at', 'of') and i > 1:
            place = True
        if lw in ACRO:
            out.append(ACRO[lw])
        elif place and lw not in SMALL:
            out.append(w[:1].upper() + w[1:])
        else:
            out.append(w)
    return ' '.join(out)


def place_from_file(fn):
    """'Alert_Gauti_ExpansionA_OC_Mine_WCL_10-02-2018.pdf' -> 'Gauti ExpansionA OC Mine WCL'."""
    s = re.sub(r'\d{6,}', ' ', os.path.splitext(fn)[0])
    s = re.sub(r'\d{1,4}[-_.]\d{1,2}[-_.]\d{1,4}', ' ', s)
    s = re.sub(r'(?i)(?:alert|safety|safetyalert|do|fa|fatal|new)', ' ', re.sub(r'[_\-]+', ' ', s))
    return re.sub(r'\s+', ' ', s).strip()


def main(alerts_json, pdf_dir, work, apply=False):
    alerts = json.load(open(alerts_json, encoding='utf-8'))
    os.makedirs(os.path.join(work, 'png'), exist_ok=True)
    seed = json.load(open(SEED, encoding='utf-8'))
    have = {r['slug'] for r in seed} | {(r.get('source_filename') or '').lower() for r in seed}
    ign = json.load(open(os.path.join(ROOT, 'tools', 'dgms_ignore.json'), encoding='utf-8'))
    have |= {i['file'].lower() for i in ign.get('ignore', [])}          # deliberate skips (photos-only, duplicates)
    pages_out, rows, review = {}, [], []
    todo = []                                  # (slug, page index, png) for OCR
    docs = {}
    for fn, meta in sorted(alerts.items()):
        slug = slug_of(fn)
        if slug in have or fn.lower() in have:
            continue
        d = pymupdf.open(os.path.join(pdf_dir, fn))
        texts = []
        for i, p in enumerate(d):
            t = p.get_text()
            if len(re.sub(r'\s', '', t)) < 150 and (p.get_images() or not t.strip()):
                png = page_png(p, os.path.join(work, 'png', f'{slug}__p{i + 1:03d}.png'))
                todo.append((slug, i, png)); texts.append(None)
            else:
                texts.append(t)
        docs[slug] = (fn, meta, texts)
    print(f'{len(docs)} new alerts; {len(todo)} pages to OCR (Hindi + English)', flush=True)
    for (slug, i, _), txt in zip(todo, ocr_pages([t[2] for t in todo], 'hin+eng')):
        docs[slug][2][i] = '\x00OCR' + txt
    seen_text = {}
    for slug, (fn, meta, texts) in docs.items():
        sig = re.sub(r'\W', '', ''.join(t or '' for t in texts).lower())[:1500]
        if len(sig) > 300 and sig in seen_text:
            review.append(f'{fn}: same text as {seen_text[sig]} — duplicate upload, skipped'); continue
        seen_text[sig] = fn
        pages = [{'page': i + 1, 'text': t.replace('\x00OCR', '', 1), 'ocr': t.startswith('\x00OCR')} for i, t in enumerate(texts)]
        full = '\n'.join(p['text'] for p in pages)
        no, yr, subj = parse_label(meta.get('label') or '')
        # the label must name a place that the document itself mentions
        places = [w for w in re.findall(r'[A-Za-z][A-Za-z.&-]{3,}', subj) if w.lower() not in STOP]
        tail = ' '.join(places[-4:])
        ok = meta.get('verified') or not places or any(w.lower() in full.lower() for w in places[-4:])
        if not ok:
            alt = subject_from_text(full)
            review.append(f'{fn}: listing says "{subj[:80]}" but the text does not mention {tail!r}; '
                          + (f'using the document subject "{alt[:80]}"' if alt else 'title left generic'))
            subj = alt or 'Accident alert (see document)'
        if not re.search(r'(?i)accident|occurren|incident|alert|explosion|fire|inrush|collapse|fall|hit|run over', subj):
            subj = subject_from_text(full) or subj           # the listing gave only a place name
        if len(subj) < 25 or re.search(r'(?:at|of|in|due to)$', subj, re.I):
            subj = (subj.rstrip() + ' ' + place_from_file(fn)).strip() if subj else place_from_file(fn)
        # From 2024 the document states its own subject: trust it over the listing, which
        # sometimes sits against the wrong file.
        if yr and yr >= 2024:
            ds = subject_from_text(full)
            if len(re.findall(r'[A-Za-z]{3,}', ds)) >= 6:
                subj = ds
        subj = sentence_case(subj)
        # Up to 2021 the listing's "03/2018" is the month of the accident, not a serial
        # number (six alerts are "03/2018"), and the file-name date is the accident date.
        if yr and yr <= 2021:
            review.append(f'{fn}: {no}/{yr} is the accident month — title it by month, with no number, and date it {yr}')
            no = None
        num =f'{no:02d}/{yr}' if no and yr else ''
        title = f'DGMS Safety Alert {num} — {subj}' if num else f'DGMS Safety Alert — {subj}'
        date = date_of(fn, meta.get('label') or '') or (f'{yr}' if yr else None)
        coal = bool(COAL.search(subj + ' ' + full[:3000])) and not (OTHER.search(subj) and not COAL.search(subj))
        rows.append(dict(slug=slug, title=title[:240], category='dgms_circular',
                         summary=f'DGMS safety alert{" " + num if num else ""}: {subj.rstrip(".")}. It describes how the accident happened and the precautions DGMS asks mine managements to take to prevent a recurrence.',
                         doc_number=f'Safety Alert {num}' if num else None, authority='DGMS', issued_date=date,
                         status='in_force', status_note=None, source_url=meta['url'], source_filename=fn,
                         relevance=2 if coal else 3, sort_order=320, published=True, featured=False))
        pages_out[slug] = pages
    json.dump(pages_out, open(os.path.join(work, 'pages_library.json'), 'w', encoding='utf-8'), ensure_ascii=False)
    json.dump(rows, open(os.path.join(work, 'alerts_seed.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print(f'{len(rows)} rows ({sum(r["relevance"] == 2 for r in rows)} coal); OCR pages: {sum(p["ocr"] for v in pages_out.values() for p in v)}')
    print('needs a look:', len(review)); [print('  -', r) for r in review]
    if apply:
        seed += rows
        raw = open(SEED, 'rb').read()
        nl = '\r\n' if b'\r\n' in raw[:2000] else '\n'           # keep the file's line endings
        text = json.dumps(seed, ensure_ascii=False, indent=2) + ('\n' if raw.endswith(b'\n') else '')
        open(SEED, 'w', encoding='utf-8', newline=nl).write(text)
        print('seed now', len(seed))


if __name__ == '__main__':
    a = [x for x in sys.argv[1:] if not x.startswith('--')]
    main(a[0], a[1], a[2], '--apply' in sys.argv)
