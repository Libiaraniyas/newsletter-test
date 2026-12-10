import { readArticle } from './newsletter-gen.mjs';
const urls = ['https://www.gcrmag.com/eudr-delays-a-timeline/',
 'https://theeuropeanpost.eu/european-affairs/eudr-compliance-countdown-gives-cocoa-and-coffee-importers-29-days/',
 'https://coffeegeek.co/news/eu-deforestation-regulation-coffee',
 'https://wikifarmer.com/library/en/article/eudr-deforestation-regulation-december-2026'];
for (const u of urls) { const r = await readArticle(u, 15000);
  console.log('\n=====', u, '\nOK', r.ok, r.status||'', '| PUBLISHED', r.published, '\nTITLE', r.title, '\nDESC', r.description, '\nTEXT', (r.text||'').slice(0,1200)); }
