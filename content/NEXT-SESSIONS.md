# Regulation Desk: open work and standing rules

For whoever picks up the website next (a person or a Claude session). Kept current
by the session that changes things; newest first within each list.

## Standing rules

- **Nothing goes live without the owner's OK**: production SQL, function deploys,
  fast-forwarding `main`, DNS, uploads to docs.mangalamcoal.com, deletions. Work
  happens on `main-l3efey`; `main` is what Vercel deploys.
- **Never change a slug or a circular id**: they are page addresses. Fix titles,
  numbers and text instead. A changed circular id gets a redirect
  (`src/data/circular-redirects.json`, written by the corpus builder).
- **The seed JSON is the source of truth for the library**
  (`src/data/regulations-full-seed.json`); regenerate the SQL with
  `node tools/gen_regs_sql.mjs`, and put changes for the live table in a dated
  `supabase/regulations_<month>_….sql`.
- **Statuses** (`src/lib/status.ts`): `in_force`, `notified` (final text, in force
  later; the date goes in `status_note`), `draft`, `superseded`. Lists show them in
  that order: what is law today first.
- **Personal data never goes into the corpus**: `tools/pii.py` strips e-mails,
  +91 mobiles and the DGMS officers' telephone directory; exam call letters,
  rejection lists and certificate lists (they name people) stay unpublished.
- **Machine-read text is labelled as such**; a scan scoring under 0.7
  (`tools/ocr_quality.py`) says "Poor scan — read the PDF" and stays out of search.
- **Draft-Watch links must resolve**: the regulations page build fails if an item
  links to a library entry that isn't published.
- **The repository is public**: no personal e-mail addresses, credentials or
  applicant data in commits.

## Open work

| What | Who | Notes |
|---|---|---|
| MMDR Act text: fold in the 2026 changes | anyone | The library text is IBM's to 20 Nov 2025. When IBM issues a compilation that includes the Jan Vishwas changes (ss. 21, 25A–25D, in force 1 Aug 2026) and the MMDR Amendment Act 2026 (s. 9D, in force 22 Aug 2026), rebuild with `tools/rebuild_from_pdf.py` and update the row's `status_note`. |
| 30 poor-scan circulars | — | Mostly equipment-approval lists. Tesseract (Dec 2026) lifted 2 of the 32 over 0.7. Kept labelled and out of search; only better source copies would help. |
| Hindi summaries | owner / reviewer | 15 CMR 2017 regulations in `src/data/hindi-summaries.json`, labelled unchecked. A person who reads both languages should check each and set `checked` to the date. Extend once the pilot is reviewed. |
| DGMS check | desktop | Last checked 17 Dec 2026: Safety Alerts 38–52/2026 (listed 7 Dec) added; nothing else new. The check now covers Safety Alerts (mid=1362) too; add new ones with `tools/add_safety_alerts.py`, then `tools/append_library_circulars.py`. Re-run `tools/discover_dgms.mjs` monthly. |
| Draft-Watch review | desktop | Reviewed 4 Dec 2026: DGMS listings (4 Dec), the regulation desk's e-Gazette sweep to 1 Dec (nothing relevant; Colliery Control G.S.R. 865(E) still not final), coal.nic.in/whats-new (nothing new after 25 Nov; coal.gov.in returns 404 from the desktop), JBCCI-XII still not constituted per press. Re-check every item against its source; update `reviewed` in `src/data/draft-watch.json`. |
| **MPG-2026 comes into force 20 Dec 2026** | anyone, on or after 20 Dec | Set `moc-mining-plan-mine-closure-guidelines-2026` to `in_force` (clear its status_note to the SWCS proviso), MPG-2025 and its corrigendum to `superseded` with a note, in the seed and live; change the Draft-Watch item to In force. |
| Résumé retention | owner | 180 days since 2 Dec 2026 (was 90; function and /privacy in step). Applicants before that date were told 90 days: consider an e-mail to them. Orphaned file, 219 exact copies and older versions deleted 2 Dec (owner confirmed). |
| FTP credential in git history | owner decision (optional) | The file was `.hostinger.env.txt`, committed in 57663ea / 5de920b (4 Jul 2026) and removed in c15268b; 32f0744 holds no credential. The password was changed in August, so the copy in history no longer works (checked 12 Nov against the current one, without logging in). Only rewriting history remains, and it's the owner's call. |

## Done recently

- 17 Dec (desktop, live): DGMS Safety Alerts 38–52/2026 added to the library and Circular Finder with hosted PDFs (`supabase/regulations_dec2026_safety_alerts_38-52.sql`; PDFs in `Mining Regulation/sources/dgms_archive`). Issue dates are the documents' own (20–27 Nov; DGMS uploaded them 7 Dec); 43/2026 re-issues 30/2026 (same Daharra accident), noted on both rows. Six listing titles were tidied from the documents (40, 45 and 52 name no mine in the listing). coal.nic.in/whats-new: nothing regulatory since 25 Nov. e-Gazette not swept, so Draft-Watch dates were left alone.
- 4 Dec: the Ask Mangalam bot now reads the live job listings (`jobs`, status published), so questions about a post's requirements are answered from them; it previously only pointed to /careers.
- 2 Dec (desktop, live): 190 DGMS Safety Alerts (2016-2026) added to the library and Circular Finder with hosted PDFs (209 now). Alert titles: up to 2021 the listing's "03/2018" is the accident month, not a serial number; from 2024 take the title and number from the document, because the listing sits against the wrong file in places. Skipped: one photos-only PDF, one duplicate upload. Scans re-read with Tesseract eng and hin+eng (`tools/reocr_tesseract.py`; Hindi model in `..\corpus-work\tessdata`): 21 English texts improved, Hindi text added to 7 (`text_hi`, shown as हिंदी पाठ). Most DGMS circulars carry Hindi only in the letterhead. Circulars that share a compilation page (1,038; 56 of them touch a scan, 204 scanned pages) were read too, each page cut at the circular's own words: 3 more English texts improved, 2 more Hindi texts. Not found on dgms.gov.in: Tech Circulars 1 of 2020 and 9 of 2020 (the latter is (Tech)(OH) No. 09 of 22.6.2020, medical examinations, going by a DGMS notice).
- 25 Nov (desktop, live): MPG-2026 final (Ministry of Coal OM 20 Nov 2026, in force 20 Dec 2026) added as `notified`, with hosted PDF and full text; MPG-2025 and its corrigendum carry the hand-over note. Three Ministry of Coal orders under the MMDR penalty regime added (s.25B adjudicating officer and s.25C appellate authority, 20 Nov; Adjudication Rules r.3 complainant, 19 Nov), OCR'd with Windows OCR. Live rows in `supabase/regulations_nov2026_mpg.sql`. Draft-Watch: MPG item now Notified; ESI (General) Regulations 2026 final noted under the Labour Codes item. Not added: MCR 1960 (Third Amendment) Rules, G.S.R. 999(E) (MCR 1960 itself isn't in the library) and the APA/MPPA accreditation order.
- 12 Nov (desktop, live): six instruments added to the library, with hosted PDFs, full text and the live rows: MMDR Amendment Act 2026 (Act 20; s. 9D on State levies), Jan Vishwas Act 2026 (its MMDR and Coal Bearing Areas Act parts: pages 27 and 40–42), Mines and Minerals Adjudication of Penalties Rules 2026 (G.S.R. 682(E)), and the Explosives Rules amendments G.S.R. 284(E) of 2025, 154(E) and 887(E) of 2026 (887(E) verified final, 14 Oct 2026). Full texts were appended to the corpora by script rather than a full rebuild, so the earlier hand fixes stayed. The MMDR/MCDR/MCR hosted PDFs and `regulations_nov2026_library.sql` went live the same day.
- 12 Nov: the four dead source links (`cmr-2017-02-sep`, CBT-2020 notification, Standard Note 2024, time-extension notice) have no copy on DGMS's current listings or in the Internet Archive. They stay in `content/dead-source-links-2026-11.json`, so their pages point to our hosted copy.
- 12 Nov: Pit-head Bath Rules, 1959: no better copy exists. Our hosted file is byte-for-byte DGMS's own (`CoaPitHeadnew_22042026.pdf`, listed on its Gazette Notifications page), so the Lovely Prakashan reprint is what DGMS itself publishes. DGMS has no other file under the usual names, and the rules were superseded on 8 May 2026 anyway. Nothing to re-host.
- 12 Nov: `tools/upload_regs.mjs` crash fixed. Corpus `pdf` values that are full URLs were being sent as remote file names (550, then the connection reset); it now skips them, and connecting retries.

- 11 Nov (on `main-l3efey`, not live until `main` moves): MMDR Act 1957 principal text (IBM, to 20 Nov 2025, 64 sections); MCDR 2017 (to 31 Jan 2026) and MCR 2016 (to 30 Mar 2026) rebuilt with `tools/rebuild_from_pdf.py`; CMR 1957 regulation 36 restored (printed as a second "35." in our copy; DGMS cites it as 36); headings for 110 untitled provisions; tighter "likely now in" suggestions; Hindi summaries pilot (`/hi/regulations/saransh`).
- Cloud network: the "mangalam-website" environment also allows indiacode.nic.in, mines.gov.in, ibm.gov.in, cea.nic.in, labour.gov.in. egazette.gov.in, peso.gov.in and coal.gov.in fail TLS (weak CA key) and dgms.gov.in resets connections from cloud: those stay with the desktop.

- Labour Code texts cleaned of Gazette page headers, margin citations (including 15 stuck to line ends) and stray headings (`tools/clean_code_text.py`); 480 marginal headings restored (`tools/margin_headings.py`).
- Mines Act 1952 → OSH&WC Code 2020 concordance published, every pair checked by hand (`CHECKED` in `tools/build_concordance.py`); 23 missing Mines Act section headings filled.

- Hindi texts of the Mines Act, 1952 and OSH&WC Code, 2020 (machine-read, OCR), linked to the English texts. The Code's Hindi headings were recovered from its margin notes by OCR (`tools/hindi_margin_headings.py`, 143 of 143, checked against the English headings); the Mines Act's Hindi headings were cut at their "--".
- Light theme: sun/moon button beside the language button, remembered per browser; heroes and 3D sections stay dark (`.theme-dark`). New colours go in `src/styles/magic.css` for both themes.
- Git history: the owner decided (5 Nov) not to rewrite it for the e-mail addresses in old commits.
- Draft-Watch re-checked 4 Nov 2026 (NCWA-XII source fixed; G.S.R. 640(E) confirmed); BME exam notice of 8 Oct 2026 added to the seed.

## Where things are

- Corpus pipeline and tools: `content/REGULATIONS-UPDATE.md`
- Monitoring (build, uptime, analytics, Search Console): `README.md`
- Secrets and where they are set: `SECRETS.md`
