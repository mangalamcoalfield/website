"""Append newly catalogued library circulars (e.g. DGMS Safety Alerts) to the Circular
Finder corpus without a full rebuild, so hand fixes made since the last rebuild stay.

    python tools/append_library_circulars.py <work_dir> [<work_dir> ...]

Each work_dir holds a pages_library.json ({slug: [{page, text, ocr}]}) for rows that are
already in src/data/regulations-full-seed.json (tools/add_safety_alerts.py writes one).
Entries are built with build_circular_corpus's own functions (library(), wing(),
tidy_title()), get new ids that clash with no published or redirected id, and the OCR
quality of the whole corpus is re-scored. Slugs already in the corpus are skipped.
"""
import json, os, re, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build_circular_corpus as B
import ocr_quality


def main(works):
    corpus = json.load(open(B.OUT, encoding='utf-8'))
    have = {e.get('library_slug') for e in corpus if e.get('library_slug')}
    pages = {}
    for w in works:
        pages.update(json.load(open(os.path.join(w, 'pages_library.json'), encoding='utf-8')))
    pages = {k: v for k, v in pages.items() if k not in have}
    with tempfile.TemporaryDirectory() as tmp:
        json.dump(pages, open(os.path.join(tmp, 'pages_library.json'), 'w', encoding='utf-8'), ensure_ascii=False)
        new = B.library(tmp)
    redirects = json.load(open(B.REDIRECTS, encoding='utf-8')) if os.path.exists(B.REDIRECTS) else {}
    reserved = {e['id'] for e in corpus} | set(redirects)
    for e in new:
        e['ocr'] = bool(e.pop('ocr_pages'))
        e['dept'] = B.wing(e)
        if e['year'] and re.search(r'Circular', e['ref'] or '', re.I) and re.search(r'\d', e['ref']) and not B.YEAR.search(e['ref']):
            e['ref'] = f"{e['ref'].rstrip(' .,')} of {e['year']}"
        e['title'] = B.tidy_title(e['title'])
        base = B.slugify(f"{e['ref'] or e['title']} {e['title'] if e['ref'] else ''}")
        i, n = base, 1
        while i in reserved:
            n += 1; i = f'{base}-{n}'
        e['id'] = i; reserved.add(i)
    corpus += new
    ocr_quality.annotate(corpus)
    raw = open(B.OUT, 'rb').read()
    nl = '\r\n' if b'\r\n' in raw[:5000] else '\n'
    open(B.OUT, 'w', encoding='utf-8', newline=nl).write(json.dumps(corpus, ensure_ascii=False, indent=0))
    print(f'appended {len(new)}; corpus now {len(corpus)}; OCR-derived {sum(1 for e in new if e["ocr"])}; '
          f'departments {sorted(set(e["dept"] for e in new))}')


if __name__ == '__main__':
    main(sys.argv[1:])
