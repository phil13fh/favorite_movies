// Checks that the map keeps working as the movie list grows.
// Adds made-up movies to a copy of the page, using real people and themes from links.json, and opens it at desktop and phone size.
import { chromium } from 'playwright';
import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';

const root = path.resolve(import.meta.dirname, '..');
const html = fs.readFileSync(path.join(root, 'index.html'), 'utf8');

// Runs in the page, between reading the workbook and drawing.
function addMovies(movies, links, count) {
  let seed = count + 7;
  const random = () => (seed = seed * 16807 % 2147483647) / 2147483647, pick = list => list[Math.floor(random() * list.length)];
  const known = Object.values(links), real = movies.filter(m => m.genre);
  for (let i = 0; i < count; i++) {
    const m = { ...pick(real), title: `New Movie ${i + 1}`, year: 2027, rating: i % 7 ? 5 + random() * 4.5 : null };
    // Some have a genre the site has never seen, no genre, or no information from TMDB.
    if (i % 11 === 0) Object.assign(m, { genre: 'Noir', genre2: '' });
    if (i % 13 === 0) Object.assign(m, { genre: '', genre2: '' });
    if (i % 5) { const a = pick(known), b = pick(known); links[`${m.title.toLowerCase()}|2027`] = { ...a, cast: [...a.cast.slice(0, 6), ...b.cast.slice(6)] }; }
    movies.push(m);
  }
}

function patch(count) {
  const swap = (text, from, to) => { if (!text.includes(from)) throw new Error(`index.html no longer contains: ${from}`); return text.replace(from, () => to); };
  const page = swap(html, '  return { movies, weights };\n', `  (${addMovies})(movies, links, ${count});\n  return { movies, weights };\n`);
  return swap(page, '\n/* Moving around */', '\nObject.defineProperty(window, "theMap", { get: () => map });\n/* Moving around */');
}

const server = http.createServer((request, response) => {
  const url = new URL(request.url, 'http://localhost'), file = path.join(root, path.normalize(url.pathname));
  if (url.pathname === '/') return response.writeHead(200, { 'content-type': 'text/html' }).end(patch(+url.searchParams.get('add')));
  if (!fs.existsSync(file)) return response.writeHead(404).end();
  response.writeHead(200).end(fs.readFileSync(file));
});
await new Promise(ready => server.listen(0, ready));
const site = `http://localhost:${server.address().port}`, browser = await chromium.launch(), before = {};
let failed = false;

async function check(add, [width, height], slow) {
  const page = await browser.newPage({ viewport: { width, height } }), problems = [];
  page.on('pageerror', e => problems.push(`error: ${e.message}`));
  await page.route('**/*', route => route.request().url().startsWith(site) ? route.continue() : route.abort());
  // Someone can press Map before the list has arrived.
  if (slow) await page.route('**/movies.xlsx', async route => { await new Promise(done => setTimeout(done, 800)); await route.continue(); });
  await page.goto(`${site}/?add=${add}`);
  if (!slow) await page.waitForSelector('.dvd');
  await page.click('#v-map');
  await page.waitForFunction(() => /\d/.test(document.querySelector('#n').textContent) && !/^(All )?0 /.test(document.querySelector('#n').textContent));
  await page.waitForSelector('#map');
  const seen = await page.evaluate(() => {
    const { nodes, areas, box } = window.theMap, overlaps = [];
    nodes.forEach((a, i) => nodes.slice(i + 1).forEach(b => { if (Math.abs(a.x - b.x) < (a.w + b.w) / 2 - 1 && Math.abs(a.y - b.y) < (a.h + b.h) / 2 - 1) overlaps.push(`${a.m.title} and ${b.m.title}`); }));
    return {
      total: parseInt(document.querySelector('#n').textContent.replace(/\D+/, '')), placed: nodes.filter(n => n.road && isFinite(n.x) && isFinite(n.y)).length, overlaps,
      longest: Math.max(...areas.flatMap(a => a.roads.map(o => o.on.length))), shape: box.w / box.h, roads: Object.fromEntries(nodes.filter(n => n.road?.t && n.road.t.name !== 'New Arrivals' && n.m.genre).map(n => [n.m.title, `${n.area.name}, ${n.road.t.name}`]))
    };
  });
  if (!add) before[width] = seen.roads;
  const moved = Object.entries(before[width]).filter(([title, road]) => seen.roads[title] !== road);
  if (seen.placed !== seen.total) problems.push(`${seen.total - seen.placed} movies have no spot`);
  if (seen.overlaps.length) problems.push(`posters overlap: ${seen.overlaps.slice(0, 3).join('; ')}`);
  if (moved.length) problems.push(`moved to another road: ${moved.slice(0, 3).map(([title, road]) => `${title} (was ${road})`).join('; ')}`);
  if (seen.longest > 13) problems.push(`a road has ${seen.longest} movies`);
  if (seen.shape > 2 || seen.shape < .35) problems.push(`the map is ${seen.shape.toFixed(2)} times as wide as it is high`);
  failed ||= problems.length > 0;
  console.log(`${problems.length ? 'FAIL' : 'ok  '} ${add} added${slow ? ', slow download' : ''}, ${width}px wide: ${seen.total} movies, longest road ${seen.longest}, shape ${seen.shape.toFixed(2)}`, ...problems.map(p => `\n     ${p}`));
  await page.close();
}

const sizes = [[1440, 900], [390, 844]];
for (const add of [0, 1, 5, 25, 75, 175, 400]) await Promise.all(sizes.map(size => check(add, size)));
await Promise.all(sizes.map(size => check(0, size, true)));
await browser.close();
server.close();
process.exit(failed ? 1 : 0);
