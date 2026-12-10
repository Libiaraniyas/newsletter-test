import { readArticle } from './newsletter-gen.mjs';
const urls = [
 'https://finance.yahoo.com/markets/commodities/articles/cocoa-prices-climb-ivory-coast-192321926.html',
 'https://www.procurementresource.com/news-and-articles/cocoa-prices-rebound-west-africa-crop-supply-el-nino',
 'https://wisevoter.com/world/2026/11/27/cocoa-futures-three-week-high-ivory-coast',
 'https://www.tradingview.com/news/barchart:503b19eb1094b:0-smaller-supplies-from-the-ivory-coast-boost-cocoa-prices/',
 'https://www.dailymaverick.co.za/article/2026-11-26-from-cocoa-to-fish-el-nino-hits-home-as-global-food-prices-surge/',
];
for (const u of urls) { const r = await readArticle(u, 15000);
  console.log('\n=====', u, '\nOK', r.ok, r.status||'', '| PUBLISHED', r.published, '\nTITLE', r.title, '\nDESC', r.description, '\nTEXT', (r.text||'').slice(0,1800)); }
