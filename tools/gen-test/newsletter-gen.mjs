// Newsletter Step 2 — fact-grounded titles and summaries.
//
// Why this exists: Step 2 used to send Claude only each article's headline, so
// summaries were guesses ("Mondelez enters Brazil", "small stores lead") that
// could contradict the article. Now every article is read first (server-side),
// Claude summarises ONLY what that text says, and an article that cannot be
// read is looked up at another outlet — accepted only if that report is from
// the same month — or flagged for manual review instead of being invented.

export const GEN_MODEL = 'claude-opus-5-5';

const UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 ' +
           '(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36';

// ── pure helpers (unit-tested) ────────────────────────────────────────────
function decode(s) {
  return String(s || '')
    .replace(/&nbsp;/g, ' ').replace(/&amp;/g, '&').replace(/&quot;/g, '"')
    .replace(/&#39;|&#x27;|&apos;/g, "'").replace(/&lt;/g, '<').replace(/&gt;/g, '>')
    .replace(/&#(\d+);/g, (_, n) => String.fromCodePoint(+n))
    .replace(/\s+/g, ' ').trim();
}

function meta(html, names) {
  for (const n of names) {
    const e = n.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    const a = new RegExp(`<meta[^>]+(?:property|name|itemprop)=["']${e}["'][^>]*content=["']([^"']*)["']`, 'i').exec(html);
    if (a && a[1].trim()) return decode(a[1]);
    const b = new RegExp(`<meta[^>]+content=["']([^"']*)["'][^>]*(?:property|name|itemprop)=["']${e}["']`, 'i').exec(html);
    if (b && b[1].trim()) return decode(b[1]);
  }
  return '';
}

// Pull what a summary needs from an article page: headline, the publisher's
// own description, publish date and the opening paragraphs.
export function extractArticle(html) {
  const h = String(html || '');
  const title = meta(h, ['og:title', 'twitter:title']) ||
    decode((/<title[^>]*>([\s\S]*?)<\/title>/i.exec(h) || [])[1]);
  const description = meta(h, ['og:description', 'description', 'twitter:description']);
  let published = meta(h, ['article:published_time', 'og:article:published_time',
    'datePublished', 'pubdate', 'publish-date', 'date', 'dc.date']);
  if (!published) {
    const ld = /"datePublished"\s*:\s*"([^"]+)"/i.exec(h);
    if (ld) published = ld[1];
  }
  const body = h.replace(/<script[\s\S]*?<\/script>/gi, ' ')
                .replace(/<style[\s\S]*?<\/style>/gi, ' ')
                .replace(/<(nav|header|footer|aside|form)[\s\S]*?<\/\1>/gi, ' ');
  const paras = [];
  const re = /<p[^>]*>([\s\S]*?)<\/p>/gi;
  let m, len = 0;
  while ((m = re.exec(body)) && len < 3000) {
    const t = decode(m[1].replace(/<[^>]+>/g, ' '));
    if (t.length >= 40) { paras.push(t); len += t.length; }
  }
  return { title, description, published, text: paras.join('\n').slice(0, 3000) };
}

// "YYYY-MM" from an ISO-ish date, or from a /YYYY/MM/ or /DD/MM/YYYY/ URL path.
export function monthOf(dateStr, url) {
  const d = /(\d{4})-(\d{2})-\d{2}/.exec(String(dateStr || ''));
  if (d) return `${d[1]}-${d[2]}`;
  const t = Date.parse(String(dateStr || ''));          // e.g. "Mon, 07 Dec 2026 17:52:00 +02:00"
  if (!Number.isNaN(t)) return new Date(t).toISOString().slice(0, 7);
  const u = String(url || '');
  const iso = /[^0-9](20\d{2})-(0[1-9]|1[0-2])-[0-3]\d(?:[^0-9]|$)/.exec(u);   // ...-2026-12-10/
  if (iso) return `${iso[1]}-${iso[2]}`;
  const a = /\/(20\d{2})\/(0[1-9]|1[0-2])\//.exec(u);
  if (a) return `${a[1]}-${a[2]}`;
  const b = /\/(?:[0-3]\d)\/(0[1-9]|1[0-2])\/(20\d{2})\//.exec(u);
  if (b) return `${b[2]}-${b[1]}`;
  return '';
}

export function hasEnough(info, existingSummary) {
  return (info && info.text && info.text.length >= 300) ||
         (info && info.description && info.description.length >= 80) ||
         (String(existingSummary || '').length >= 60);
}

// Last JSON array/object found in a model reply (tolerates prose or fences).
export function lastJson(text, open) {
  const close = open === '[' ? ']' : '}';
  const t = String(text || '').replace(/```(?:json)?/gi, '');
  const s = t.indexOf(open), e = t.lastIndexOf(close);
  if (s === -1 || e <= s) return null;
  try { return JSON.parse(t.slice(s, e + 1)); } catch (_) { return null; }
}

// ── network helpers ───────────────────────────────────────────────────────
export async function readArticle(url, timeoutMs = 9000) {
  const ctl = new AbortController();
  const timer = setTimeout(() => ctl.abort(), timeoutMs);
  try {
    const r = await fetch(url, {
      signal: ctl.signal, redirect: 'follow',
      headers: { 'User-Agent': UA, 'Accept': 'text/html,application/xhtml+xml', 'Accept-Language': 'en,he;q=0.8,pl;q=0.6,pt;q=0.6,ro;q=0.6' },
    });
    if (!r.ok) return { ok: false, status: r.status };
    const ct = r.headers.get('content-type') || '';
    if (!/html/i.test(ct)) return { ok: false, status: 415 };
    const html = (await r.text()).slice(0, 600000);
    return { ok: true, ...extractArticle(html) };
  } catch (e) {
    return { ok: false, status: 0 };
  } finally {
    clearTimeout(timer);
  }
}

async function mapLimit(items, limit, fn) {
  const out = new Array(items.length);
  let next = 0;
  async function worker() {
    while (next < items.length) { const i = next++; out[i] = await fn(items[i], i); }
  }
  await Promise.all(Array.from({ length: Math.min(limit, items.length) }, worker));
  return out;
}

// One Messages API call; resumes server-tool pauses; retries once without the
// refusal-fallback option if this account doesn't accept it.
async function callClaude(apiKey, payload) {
  const base = { model: GEN_MODEL, fallbacks: 'default', ...payload };
  let withFallback = true;
  let messages = payload.messages;
  for (let loop = 0; loop < 4; loop++) {
    const body = { ...base, messages };
    if (!withFallback) delete body.fallbacks;
    const headers = { 'content-type': 'application/json', 'x-api-key': apiKey, 'anthropic-version': '2023-06-01' };
    if (withFallback) headers['anthropic-beta'] = 'server-side-fallback-2026-07-01';
    const res = await fetch('https://api.anthropic.com/v1/messages', { method: 'POST', headers, body: JSON.stringify(body) });
    const raw = await res.text();
    if (!res.ok) {
      if (withFallback && res.status === 400 && /fallback/i.test(raw)) { withFallback = false; loop--; continue; }
      let msg; try { msg = JSON.parse(raw).error.message; } catch (_) { msg = raw.slice(0, 300); }
      throw new Error('Anthropic error: ' + msg);
    }
    const data = JSON.parse(raw);
    if (data.stop_reason === 'pause_turn') {
      messages = [...messages, { role: 'assistant', content: data.content }];
      continue;
    }
    return (data.content || []).filter(b => b.type === 'text').map(b => b.text).join('\n');
  }
  throw new Error('Anthropic: search did not finish');
}

const RULES =
  'RULES:\n' +
  '- Write as an industry analyst briefing a reader: say what happened AND what the article itself presents as the ' +
  'reason, context or consequence (drivers it cites, what the move is meant to achieve, what experts or the company say it means). ' +
  'The reader should understand the article\'s message without opening it.\n' +
  '- Use ONLY what is in the provided material. The analysis must come from the article, not from you: do not add your own ' +
  'interpretation, outside knowledge, motives, numbers or implications the article does not state. If the article only ' +
  'reports facts, report the facts.\n' +
  '- Keep numbers, names and status exactly as written (e.g. "agreed to buy" is not "completed"; "$1bn" is not "over $1bn").\n' +
  '- title: English, Title Case, no parenthetical text. Never capitalise a letter after an apostrophe.\n' +
  '- COUNTRY IN TITLE: if the article is about Poland, Brazil or Romania (a company, retailer, market, regulator or ' +
  'statistic of that country; a .pl/.br/.ro source is a strong hint), name the country, preferably as "Country: ...".\n' +
  '- summary: English, 2 sentences, at most about 45 words: first explain in plain words what happened, then the reason, ' +
  'context or meaning the article gives it. Use only the 1-2 numbers that matter most (rounded where natural); do not list ' +
  'weekly figures, tonnages or secondary data points. Explaining beats listing.\n' +
  '- NUMBERS: prefer percentage changes (up/down X%) and deal or contract values ($2.8bn, €80m). Do NOT give before-and-after ' +
  'figures or absolute levels when the % change already says it (write "down 47%", not "330,843 t vs 618,899 t"; ' +
  '"discounters\' share rose to 45%", not "up 0.6 points to 45.3%"). Never repeat the same information as two numbers.\n' +
  '- Example of the right style: "Cocoa prices climbed to a 2.5-week high as deliveries from Ivory Coast, the top producer, ' +
  'ran 47% below last year and floods hit crops in Ecuador. Record exchange stocks and index funds trimming cocoa holdings are ' +
  'capping the rally."\n';

async function summariseBatch(apiKey, items) {
  const blocks = items.map(it =>
    `### ${it.id}\nSource: ${it.host}\nCurrent headline: ${it.title}\n` +
    (it.info.title ? `Page headline: ${it.info.title}\n` : '') +
    (it.info.published ? `Published: ${it.info.published}\n` : '') +
    (it.info.description ? `Publisher description: ${it.info.description}\n` : '') +
    (it.summary ? `Earlier summary (from the article feed): ${it.summary}\n` : '') +
    (it.info.text ? `Article text (opening):\n${it.info.text}\n` : '')
  ).join('\n');
  const prompt =
    'You write the headline and summary for each article in a monthly food & beverage industry newsletter.\n\n' + RULES +
    '- If the material for an article is too thin to state what happened, set "insufficient": true and leave summary empty.\n\n' +
    'Return ONLY a JSON array, one element per article: {"id": <number>, "title": "...", "summary": "...", "insufficient": false}.\n\n' +
    blocks;
  const text = await callClaude(apiKey, {
    max_tokens: 8000,
    output_config: { effort: 'low' },
    messages: [{ role: 'user', content: prompt }],
  });
  return lastJson(text, '[') || [];
}

// Find the same story at another outlet, published in the given month.
async function findAlternative(apiKey, it, month) {
  const prompt =
    'The article below could not be read (blocked or paywalled). Use web search to find a report of the SAME news ' +
    `story from another outlet, published in ${month} (YYYY-MM). Ignore reports from other months and ` +
    'different stories about the same company. Use an established news outlet or trade publication, not a news aggregator or AI-summary site.\n\n' +
    `Headline: ${it.title}\nOriginal URL: ${it.url}\n` + (it.info.description ? `Publisher description: ${it.info.description}\n` : '') +
    '\nThen write the headline and summary from what that report says.\n' + RULES +
    '\nReturn ONLY a JSON object: {"found": true|false, "alt_url": "...", "alt_published": "YYYY-MM-DD", "title": "...", "summary": "..."}. ' +
    'Use found=false if no same-month report of this story exists.';
  try {
    const text = await callClaude(apiKey, {
      max_tokens: 6000,
      output_config: { effort: 'low' },
      tools: [{ type: 'web_search_20260209', name: 'web_search', max_uses: 4 }],
      messages: [{ role: 'user', content: prompt }],
    });
    return lastJson(text, '{');
  } catch (_) {
    return null;
  }
}

// articles: [{url, title, summary?}], month: "YYYY-MM" of the newsletter.
// Returns [{id, title, summary, needs_review?, alt_url?, note?}] keyed by 1-based id.
export async function generateGrounded(apiKey, articles, month) {
  const host = u => { try { return new URL(u).hostname.replace(/^www\./, ''); } catch (_) { return ''; } };
  const items = articles.map((a, i) => ({
    id: i + 1, url: a.url || '', title: a.title || '', summary: String(a.summary || ''), host: host(a.url),
  }));
  const infos = await mapLimit(items, 5, it => it.url ? readArticle(it.url) : Promise.resolve({ ok: false }));
  items.forEach((it, i) => { it.info = infos[i] && infos[i].ok ? infos[i] : { title: '', description: '', text: '', published: '' }; });

  const results = Object.create(null);
  const readable = items.filter(it => hasEnough(it.info, it.summary));
  if (readable.length) {
    const parsed = await summariseBatch(apiKey, readable);
    (Array.isArray(parsed) ? parsed : []).forEach(p => { if (p && Number.isInteger(+p.id)) results[+p.id] = p; });
  }

  // Unreadable, or the material was too thin: look for the same story elsewhere.
  const needAlt = items.filter(it => !results[it.id] || results[it.id].insufficient || !results[it.id].summary);
  await mapLimit(needAlt, 3, async it => {
    const own = monthOf(it.info.published, it.url);
    const target = own || month || '';
    const otherMonth = own && month && own !== month
      ? ` Note: this article is from ${own}, not the newsletter month (${month}).` : '';
    const alt = target ? await findAlternative(apiKey, it, target) : null;
    const altMonth = alt && monthOf(alt.alt_published, alt.alt_url);
    if (alt && alt.found && alt.alt_url && alt.summary && altMonth === target) {
      results[it.id] = { id: it.id, title: alt.title, summary: alt.summary, alt_url: alt.alt_url,
        note: `Summarised from another outlet (${host(alt.alt_url)}, ${alt.alt_published}) — the original could not be read.` + otherMonth };
    } else {
      results[it.id] = { id: it.id, title: (results[it.id] && results[it.id].title) || it.title, summary: '',
        needs_review: true,
        note: `Could not read the article (the site blocks automated reading) or find a report of the same story from ${target || 'the same month'} elsewhere — please write the summary manually.` + otherMonth };
    }
  });

  return items.map(it => results[it.id] || { id: it.id, title: it.title, summary: '', needs_review: true,
    note: 'No summary generated — please review.' });
}


// Shorten an existing summary to a medium length: keep the key facts and
// numbers, drop secondary detail, add nothing new.
export function shortenTarget(summary) {
  const words = String(summary || '').trim().split(/\s+/).filter(Boolean).length;
  return Math.max(18, Math.min(40, Math.round(words * 0.65)));
}

export async function shortenSummary(apiKey, title, summary) {
  const target = shortenTarget(summary);
  const prompt =
    'Shorten this newsletter summary to about ' + target + ' words (one or two sentences). ' +
    'Keep the main fact, the one or two most important numbers or names (prefer % changes and deal values; drop before-and-after pairs), and the article\'s key point about why it matters; drop secondary details and extra figures. ' +
    'Do not add anything that is not in the original, and do not change numbers, names or status. ' +
    'Medium length, not a one-liner. Return ONLY the shortened summary text.\n\n' +
    'Headline: ' + String(title || '') + '\nSummary: ' + String(summary || '');
  const text = await callClaude(apiKey, {
    max_tokens: 2000,
    output_config: { effort: 'low' },
    messages: [{ role: 'user', content: prompt }],
  });
  return String(text || '').trim().replace(/^["“]|["”]$/g, '');
}


// Lengthen a summary with MORE facts from the article itself. Without readable
// article text there is nothing true to add, so it refuses instead of padding.
export function lengthenTarget(summary) {
  const words = String(summary || '').trim().split(/\s+/).filter(Boolean).length;
  return Math.max(35, Math.min(80, Math.round(words * 1.6)));
}

export async function lengthenSummary(apiKey, url, title, summary) {
  const info = url ? await readArticle(url) : { ok: false };
  const material = (info.ok && ((info.text && info.text.length >= 300) || (info.description && info.description.length >= 80)));
  if (!material) {
    const e = new Error('The article could not be read (the site blocks automated reading), so there are no extra facts to add without inventing them.');
    e.code = 'UNREADABLE';
    throw e;
  }
  const target = lengthenTarget(summary);
  const prompt =
    'Expand this newsletter summary to about ' + target + ' words (two or three sentences) by adding the most ' +
    'important additional information from the article text below: the reasons, context or consequences it gives, plus at most ' +
    'one or two more key numbers, names or timing (do not pile up figures; prefer % changes and deal values, never before-and-after pairs). Explain rather than list; ' +
    'consequences the article itself gives, written in an analyst\'s voice. Use ONLY what the article states; do not add your ' +
    'own interpretation or outside knowledge. Keep numbers, names and ' +
    'status exactly as written. Return ONLY the expanded summary text.\n\n' +
    'Headline: ' + String(title || '') + '\nCurrent summary: ' + String(summary || '') + '\n\n' +
    (info.description ? 'Publisher description: ' + info.description + '\n' : '') +
    (info.published ? 'Published: ' + info.published + '\n' : '') +
    'Article text (opening):\n' + (info.text || '');
  const text = await callClaude(apiKey, {
    max_tokens: 3000,
    output_config: { effort: 'low' },
    messages: [{ role: 'user', content: prompt }],
  });
  return String(text || '').trim().replace(/^["“]|["”]$/g, '');
}
