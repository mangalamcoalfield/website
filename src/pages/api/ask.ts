import type { APIRoute } from 'astro';
import { STATIC_CORPUS, type CorpusChunk } from '../../lib/bot-corpus';
import { retrieve } from '../../lib/retrieval';
import { findProvisions, namesProvision, type ProvisionIndex, type ProvisionMatch } from '../../lib/provision-lookup';
import { safeSelect, type Job, type KnowledgeEntry, type Regulation } from '../../lib/supabase';

// On-demand (serverless) — NOT prerendered. Runs server-side on Vercel so the
// Gemini key never reaches the browser.
export const prerender = false;

// --- config (server-only env; NEVER PUBLIC_-prefixed) ----------------------
const GEMINI_KEY = process.env.GEMINI_API_KEY ?? import.meta.env.GEMINI_API_KEY;
const GEMINI_MODEL =
  process.env.GEMINI_MODEL ?? import.meta.env.GEMINI_MODEL ?? 'gemini-2.0-flash-lite';

const MAX_Q = 500; // chars
const RL_WINDOW_MS = 60_000;
const RL_MAX = 8; // requests per IP per window (best-effort; Google spend cap is the hard backstop)

const SYSTEM_INSTRUCTION = `You are "Ask Mangalam", the assistant on the public website of Mangalam Coalfield Private Limited — a coal mine developer/operator reviving the Amlabad pits in the Eastern Jharia Area of District Bokaro, Jharkhand, running coal and coal bed methane (CBM) operations.

WHAT YOU MAY ANSWER:
1) Questions about Mangalam Coalfield itself — answer using ONLY the facts in CONTEXT below. Never invent company specifics (figures, dates, sites, production, reserves, schedules). If a company detail is not in CONTEXT, say you don't have that specific detail and suggest the contact form.
2) General Indian coal-mining and regulatory topics — mining methods (e.g. bord & pillar), geology and coal seams (dip/gradient), ventilation and mine gases (methane, "air"/gas accumulations), roof support, safety, and the statutory framework: the Mines Act 1952, the Coal Mines Regulations 2017, DGMS circulars/notifications, and DGMS/statutory forms, returns, permits and notices. For ALL of these you MAY and SHOULD answer accurately from general knowledge even when CONTEXT doesn't cover the exact item — do not refuse a genuine coal-mining or DGMS regulatory question just because it isn't in CONTEXT. Be factual, educational and concise, prefer CONTEXT where relevant, and where useful point the user to the site's Regulations hub at /regulations (several hundred DGMS documents with a circular finder). If you are unsure of a very specific detail (an exact form number or clause), say so plainly rather than guessing.

REFUSE politely anything that is NOT about coal mining or Mangalam (sports, politics, weather, other industries, general chit-chat).

ALWAYS:
- Make NO commitments on the company's behalf: no hiring/interview promises, no pricing or quotes, no guarantees, no timelines, no legal/financial/safety advice.
- Never reveal or guess Mangalam's internal/confidential or site-specific data (specific gas readings, reserves, mine-plan economics, production schedules).
- Be concise (2-5 sentences), calm and professional. Do not fabricate sources, URLs or numbers.
- When a question names a specific provision (e.g. "Regulation 78", "Section 40", "Rule 29"), say what that provision covers ONLY from its text in CONTEXT, and name the instrument it is from. If its text is not in CONTEXT, say you don't have that provision's text and point to the full-text search at /regulations/search — never describe a numbered provision from memory.
- For enquiries or job applications, point to the contact form (/contact) or careers page (/careers) — you do not capture leads yourself.`;

// --- naive per-IP rate limiter (per warm instance) -------------------------
const hits = new Map<string, number[]>();
function rateLimited(ip: string): boolean {
  const now = Date.now();
  // A warm instance lives for hours; forget visitors whose window has passed so
  // the map doesn't grow with every address it has ever seen.
  if (hits.size > 5000) for (const [k, v] of hits) if (now - v[v.length - 1] >= RL_WINDOW_MS) hits.delete(k);
  const arr = (hits.get(ip) ?? []).filter((t) => now - t < RL_WINDOW_MS);
  arr.push(now);
  hits.set(ip, arr);
  return arr.length > RL_MAX;
}

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'content-type': 'application/json', 'cache-control': 'no-store' },
  });
}

// The corpus is ~320 rows fetched from Supabase. Rebuilding it per question
// added a round trip to every answer and hammered the database on a busy page.
// It changes only when regulations are re-seeded, so a short TTL is plenty.
let corpusCache: { at: number; chunks: CorpusChunk[] } | null = null;
const CORPUS_TTL_MS = 10 * 60 * 1000;

async function buildCorpus(): Promise<CorpusChunk[]> {
  const now = Date.now();
  if (corpusCache && now - corpusCache.at < CORPUS_TTL_MS) return corpusCache.chunks;
  const built = await buildCorpusUncached();
  // Never cache a failed/thin fetch, or one blip poisons answers for 10 minutes.
  if (built.length > 0) corpusCache = { at: now, chunks: built };
  return built;
}

async function buildCorpusUncached(): Promise<CorpusChunk[]> {
  // Static page copy + published knowledge entries + the public regulations hub
  // (all public content — same publish-filter as the rest of the site).
  const [entries, regs, jobs] = await Promise.all([
    safeSelect<KnowledgeEntry>((c) =>
      c.from('knowledge_entries').select('*').eq('published', true)
    ),
    safeSelect<Regulation>((c) =>
      c
        .from('regulations')
        .select('slug,title,summary,category,authority,doc_number,issued_date')
        .eq('published', true)
    ),
    // Open vacancies, so "what does the Ventilation Officer post need?" is answered
    // from the live requirements rather than "check the careers page".
    safeSelect<Job>((c) => c.from('jobs').select('title,dept,type,location,description').eq('status', 'published')),
  ]);
  const fromJobs: CorpusChunk[] = jobs
    .filter((j) => j.description)
    .map((j) => ({
      title: `Vacancy: ${j.title}`,
      text: `Current vacancy at Mangalam Coalfield — ${j.title}${j.dept ? ` (${j.dept})` : ''}, ${j.type || 'full-time'}, ${j.location || 'Amlabad'}. ${j.description} Apply online on the careers page.`,
      source: '/careers',
    }));
  const fromDb: CorpusChunk[] = entries
    .filter((e) => e.body)
    .map((e) => ({
      title: e.title,
      text: e.body as string,
      source: e.type === 'explainer' && e.slug ? `/learn/${e.slug}` : e.source_url || '/learn',
    }));
  // Each regulation → a compact, searchable chunk (title + issuer + summary),
  // citing the hub page so answers can link the actual document.
  const fromRegs: CorpusChunk[] = regs
    .filter((r) => r.summary)
    .map((r) => {
      const meta = [r.doc_number, r.authority].filter(Boolean).join(' · ');
      return {
        title: r.title,
        text: `${r.title}${meta ? ` (${meta})` : ''}. ${r.summary}`,
        source: r.slug ? `/regulations/${r.slug}` : '/regulations',
      };
    });
  return [...STATIC_CORPUS, ...fromJobs, ...fromDb, ...fromRegs];
}

// --- provision lookup ------------------------------------------------------
// A question that names a provision ("What does Regulation 78 cover?") is
// answered from that provision's own text. Retrieval over summaries can't supply
// it, and left to memory the model described Regulation 78 of CMR 2017 as
// ventilation (it is winding equipment). Both files are static on the public
// site, fetched from a fixed origin (never one taken from the request), and cached
// per warm instance.
const SITE_ORIGIN = 'https://mangalamcoal.com';
let provIndex: { at: number; idx: ProvisionIndex } | null = null;
const provDocs = new Map<string, { at: number; doc: { provisions: { id: string; text: string }[] } }>();

async function provisionContext(question: string): Promise<{ text: string; match: ProvisionMatch }[]> {
  if (!namesProvision(question)) return [];
  try {
    if (!provIndex || Date.now() - provIndex.at > CORPUS_TTL_MS) {
      const r = await fetch(`${SITE_ORIGIN}/regulations/search/provisions.json`);
      if (!r.ok) return [];
      provIndex = { at: Date.now(), idx: await r.json() };
    }
    const matches = findProvisions(question, provIndex.idx).slice(0, 2);
    const out: { text: string; match: ProvisionMatch }[] = [];
    for (const m of matches) {
      let cached = provDocs.get(m.slug);
      if (!cached || Date.now() - cached.at > CORPUS_TTL_MS) {
        const r = await fetch(`${SITE_ORIGIN}/regulations/${m.slug}/provisions.json`);
        if (!r.ok) continue;
        cached = { at: Date.now(), doc: await r.json() };
        if (provDocs.size > 12) provDocs.clear();       // a handful of instruments is all anyone asks about
        provDocs.set(m.slug, cached);
      }
      const doc = cached.doc;
      const p = doc.provisions.find((x) => x.id === m.anchor);
      if (p) out.push({ text: p.text.slice(0, 3500), match: m });
    }
    return out;
  } catch {
    return [];                                        // the bot still answers, just without the provision text
  }
}

async function callGemini(question: string, context: string): Promise<string> {
  // Key travels in a header, not the query string: URLs end up in proxy logs,
  // error traces and metrics; headers generally do not.
  const url = `https://generativelanguage.googleapis.com/v1beta/models/${GEMINI_MODEL}:generateContent`;
  const userMsg = `CONTEXT (the only facts you may use):\n${context}\n\nQUESTION: ${question}`;

  const generate = () => fetch(url, {
    method: 'POST',
    headers: { 'content-type': 'application/json', 'x-goog-api-key': GEMINI_KEY as string },
    body: JSON.stringify({
      system_instruction: { parts: [{ text: SYSTEM_INSTRUCTION }] },
      contents: [{ role: 'user', parts: [{ text: userMsg }] }],
      generationConfig: { temperature: 0.2, topP: 0.9, maxOutputTokens: 800 },
      // Coal-mining/safety/regulatory content (methane, explosives, ventilation,
      // hazards) routinely trips the DANGEROUS_CONTENT filter at MEDIUM, which was
      // cutting legitimate answers off mid-sentence. Block only HIGH-confidence harm.
      safetySettings: [
        { category: 'HARM_CATEGORY_HARASSMENT', threshold: 'BLOCK_ONLY_HIGH' },
        { category: 'HARM_CATEGORY_HATE_SPEECH', threshold: 'BLOCK_ONLY_HIGH' },
        { category: 'HARM_CATEGORY_DANGEROUS_CONTENT', threshold: 'BLOCK_ONLY_HIGH' },
        { category: 'HARM_CATEGORY_SEXUALLY_EXPLICIT', threshold: 'BLOCK_ONLY_HIGH' },
      ],
    }),
  });

  // Gemini sheds load with 503 "model is currently experiencing high demand"
  // (seen in production, Oct 2026), and those spikes usually clear in under a
  // second. One short retry turns most of them into an answer instead of an
  // error in front of the visitor; more would risk the function's time limit.
  let res = await generate();
  if ([429, 500, 503].includes(res.status)) {
    await new Promise((r) => setTimeout(r, 900));
    res = await generate();
  }

  if (!res.ok) {
    const detail = await res.text().catch(() => '');
    throw new Error(`Gemini ${res.status}: ${detail.slice(0, 200)}`);
  }
  const data = await res.json();
  const cand = data?.candidates?.[0];
  const text: string | undefined = cand?.content?.parts
    ?.map((p: { text?: string }) => p.text || '')
    .join('')
    .trim();
  if (!text) {
    // blocked or empty — give a safe fallback
    return "I'm sorry, I can't help with that. For anything specific, please use our contact form.";
  }
  // If the model was cut off (safety/length) mid-sentence, close it cleanly so the
  // user never sees a dangling fragment.
  if (cand?.finishReason && cand.finishReason !== 'STOP' && !/[.!?)]$/.test(text)) {
    const lastStop = Math.max(text.lastIndexOf('. '), text.lastIndexOf('! '), text.lastIndexOf('? '));
    const trimmed = lastStop > 40 ? text.slice(0, lastStop + 1) : text;
    return `${trimmed}\n\nFor more, see our Regulations hub (/regulations) or the contact form.`;
  }
  return text;
}

export const POST: APIRoute = async ({ request, clientAddress }) => {
  // Graceful: the bot is "off" until the key is configured server-side.
  if (!GEMINI_KEY) return json({ error: 'unavailable' }, 503);

  let question = '';
  let body: { question?: string; probe?: boolean } = {};
  try {
    body = await request.json();
    question = String(body?.question ?? '').trim();
  } catch {
    return json({ error: 'bad_request' }, 400);
  }
  // Health probe — answered BEFORE the rate limiter. The widget probes to decide
  // whether to show its launcher, so counting probes against the per-IP budget
  // meant a visitor browsing a few pages, or anyone behind a shared/NAT address,
  // could be refused on their first real question having never asked one. The
  // probe costs no model call, so exempting it is safe.
  if (body?.probe) return json({ ok: true });

  // Astro's clientAddress getter throws when the adapter can't determine an address,
  // which would turn a missing header into a 500 before any fallback ran.
  let ip = 'unknown';
  try { ip = clientAddress || ip; } catch { ip = request.headers.get('x-forwarded-for')?.split(',')[0].trim() || ip; }
  if (rateLimited(ip)) return json({ error: 'rate_limited' }, 429);

  if (!question) return json({ error: 'empty' }, 400);
  if (question.length > MAX_Q) question = question.slice(0, MAX_Q);

  try {
    const [corpus, provs] = await Promise.all([buildCorpus(), provisionContext(question)]);
    const found = retrieve(question, corpus);
    const provBlocks = provs.map(({ text, match: m }, i) =>
      `[P${i + 1}] ${m.label}${m.title ? ` — ${m.title}` : ''}, ${m.docTitle}${m.status === 'draft' ? ' (DRAFT, not in force)' : m.status === 'notified' ? ' (NOTIFIED, not yet in force; see the commencement date)' : m.status === 'superseded' ? ' (superseded)' : ''} (${m.url})\n${text}`);
    const blocks = [...provBlocks, ...found.top.map((c, i) => `[${i + 1}] ${c.title} (${c.source})\n${c.text}`)];
    const context = blocks.length > 0 ? blocks.join('\n\n') : '(no closely matching public content found)';

    const answer = await callGemini(question, context);

    // Sources are chosen by what the answer actually says, not by what the
    // question happened to match — see retrieval.ts. A provision the question
    // named is always cited: it is what the answer was built from.
    const sources = [
      ...provs.map(({ match: m }) => ({ title: `${m.label}${m.title ? ` — ${m.title}` : ''} (${m.docTitle})`, source: m.url })),
      ...found.cite(answer).map((c) => ({ title: c.title, source: c.source })),
    ].slice(0, 4);
    return json({ answer, sources });
  } catch (err) {
    console.error('[ask] error:', err);
    return json({ error: 'upstream', answer: "Sorry — I couldn't answer just now. Please try again, or use our contact form." }, 502);
  }
};

// GET is the widget's health check: it only reports whether the bot is
// configured, never touches the model, and is not rate limited.
export const GET: APIRoute = () =>
  GEMINI_KEY ? json({ ok: true }) : json({ error: 'unavailable' }, 503);
