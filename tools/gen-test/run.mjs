import { generateGrounded } from './newsletter-gen.mjs';
import fs from 'node:fs';
const arts = JSON.parse(fs.readFileSync(new URL('./articles.json', import.meta.url)));
const out = await generateGrounded(process.env.ANTHROPIC_API_KEY, arts, '2026-11');
out.forEach((o, i) => console.log(`\n#${i+1} ${arts[i].url.slice(0,60)}\n  TITLE: ${o.title}\n  SUMMARY (${o.summary.split(/\s+/).length}w): ${o.summary}`));
