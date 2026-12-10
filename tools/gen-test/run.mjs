import { generateGrounded, readArticle } from './newsletter-gen.mjs';
import fs from 'node:fs';
const arts = JSON.parse(fs.readFileSync(new URL('./articles.json', import.meta.url)));
for (const a of arts) { const r = await readArticle(a.url); console.log('READ', r.ok ? 'ok ' : 'NO ', r.status || '', (r.text||'').length, r.published || '', a.url.slice(0,70)); }
const out = await generateGrounded(process.env.ANTHROPIC_API_KEY, arts, '2026-11');
out.forEach((o, i) => console.log(`\n#${i+1} ${arts[i].url.slice(0,70)}\n  TITLE: ${o.title}\n  SUMMARY: ${o.summary}\n  ${o.needs_review ? 'NEEDS_REVIEW ' : ''}${o.alt_url ? 'ALT: ' + o.alt_url : ''} ${o.note || ''}`));
