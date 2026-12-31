/** Tries the tools of the walk with a made-up page: touches, typing, Share, the Home Screen, turning, leaving and coming back. */
import { execFileSync } from 'node:child_process';
import { copyFileSync, mkdirSync, readFileSync, statSync, openSync, readSync, closeSync } from 'node:fs';
import { APP, SAFARI, SPRINGBOARD, serve, simulator, sleep, walker, type Finger } from './iphone.ts';

const [mode = 'mac', id = '', desk = '/tmp/hand', out = '/tmp/walk', film = ''] = process.argv.slice(2);
const mac = mode === 'mac', PAGE = 'http://page.test/';
const site = `${out}-site`;
mkdirSync(site, { recursive: true });
copyFileSync(new URL('./stand-in.html', import.meta.url), `${site}/index.html`);
const CORS = { 'access-control-allow-origin': '*' };
const eyes = serve({
  host: 'page.test', page: site,
  certificate: { key: readFileSync(process.env.KEY!), cert: readFileSync(process.env.CERT!) },
  others: (url, req, res) => {
    if (url.pathname === '/film.mp4') {
      const size = statSync(film).size, [, from = '0', to = ''] = /bytes=(\d+)-(\d*)/.exec(req.headers.range ?? '') ?? [], a = Number(from), b = Math.min(to ? Number(to) : size - 1, size - 1);
      const part = Buffer.alloc(b - a + 1), file = openSync(film, 'r');
      readSync(file, part, 0, part.length, a); closeSync(file);
      return res.writeHead(req.headers.range ? 206 : 200, { ...CORS, 'content-type': 'video/mp4', 'accept-ranges': 'bytes', 'content-length': part.length, 'content-range': `bytes ${a}-${b}/${size}` }).end(part);
    }
    res.writeHead(200, { ...CORS, 'content-type': 'application/json' }).end(JSON.stringify(url.hostname === 'guide.test' ? Array.from({ length: 12 }, (_, i) => i) : { ok: true }));
  },
});
let finger: Finger;
if (mac) finger = await simulator(id, desk);
else finger = await (await import('./chrome.ts')).chrome({ 'page.test': '127.0.0.1:8080', 'data.test': '127.0.0.1:8080', 'guide.test': '127.0.0.1:8443' }, /\.test$/);
const w = walker(finger, eyes, out);
const native = async (names: string[], app: string, wait?: number) => { const said = await finger.press(names, app, wait); if (!said.ok) throw new Error(said.why); return said.name; };
const signIn = async () => {
  await w.type('input[name=username]', 'sample');
  await w.picture('keyboard');
  await w.type('input[name=password]', 'made-up-password');
  await w.tap('Sign in');
  await sleep(1500);
  await w.picture('after signing in');
  return (await w.text(80));
};
await w.step('the link opens', async () => w.open(PAGE));
await w.picture('safari');
await w.step('a touch lands in Safari', () => w.tap('Go on').then(() => JSON.stringify(w.corner.safari)));
await w.step('typing and signing in in Safari', signIn);
if (mac) await finger.read(SAFARI, `${out}/safari-after-signing-in.txt`);
await w.step('no sheet lies over Safari', async () => { const said = await finger.press(['Not Now'], SAFARI, 2); return said.ok ? 'there was one, Not Now' : 'none in Safari'; });
await w.step('sliding a list in Safari', async () => { await finger.slide(200, 600, 200, 300); await sleep(900); return w.ask('return document.getElementById("room").scrollTop'); });
await w.step('a film plays in Safari', async () => { await w.ask('document.getElementById("room").scrollTop = 0'); await w.tap('Play film'); return JSON.stringify(await w.plays(2)); });
await w.picture('film in safari');
await w.step('Share', async () => {
  for (const names of [['ShareButton', 'Share'], ['MoreMenuButton', 'More'], ['ShareButton', 'Share', 'Share…']]) { const said = await finger.press(names, SAFARI, 4); console.log('  ', names[0], JSON.stringify(said)); if (said.ok && /share/i.test(said.name!)) return said.name; await sleep(1200); }
  throw new Error('no Share');
});
await sleep(2500); await w.picture('share');
await w.step('Add to Home Screen', async () => {
  for (let i = 0; i < 5; i++) {
    if ((await finger.press(['Add to Home Screen'], SAFARI, 2)).ok) return `after ${i} slides`;
    await finger.press(['View More'], SAFARI, 0.5);
    await finger.slide(200, 760, 200, 420, { speed: 700 }); await sleep(900);
  }
  throw new Error('not found');
});
await sleep(2500); await w.picture('add');
await w.step('Add', () => native(['Add'], SAFARI));
await sleep(3000); await finger.home(); await sleep(1500); await w.picture('home screen');
await w.step('the icon opens the page', async () => `${await w.fresh(async () => { await native(['Webwalk'], SPRINGBOARD); })} ms, ${await w.text(60)}`);
await sleep(1000); await w.picture('from the home screen');
await w.step('typing and signing in there', signIn);
if (mac) await finger.read(APP, `${out}/app-after-signing-in.txt`), await finger.read(SPRINGBOARD, `${out}/springboard-after-signing-in.txt`);
await w.step('a film plays there', async () => { await w.tap('Play film'); return JSON.stringify(await w.plays(2)); });
await w.step('turned to the side', async () => { await finger.turn('left'); await sleep(2500); await w.picture('turned'); return w.ask('return innerWidth + " by " + innerHeight'); });
await w.step('a touch on the side', async () => { await w.tap('Two').catch(e => console.log(e.message)); await w.picture('turned, second page'); return `${JSON.stringify(w.corner.app)} ${await w.text(60)}`; });
await w.step('and up again', async () => { await finger.turn('up'); await sleep(2500); await w.tap('One'); return `${JSON.stringify(w.corner.app)} ${await w.text(60)}`; });
await w.step('left and opened again', async () => { await w.tap('Play film'); await w.plays(1); await finger.home(); await sleep(4000); const pages = eyes.pages(); await native(['Webwalk'], SPRINGBOARD); await sleep(2500); await w.picture('opened again'); return `${eyes.pages() - pages} new pages, ${JSON.stringify(await w.video())}`; });
if (mac) await w.step('closed and opened again', async () => {
  execFileSync('xcrun', ['simctl', 'terminate', id, APP]); await sleep(1500);
  return `${await w.fresh(async () => { await native(['Webwalk'], SPRINGBOARD); })} ms, ${await w.text(60)}`;
});
await w.picture('last');
console.log('errors in the page:', JSON.stringify(await w.errors().catch(() => 'no page')));
console.log(`${w.results.filter(r => r.ok).length} of ${w.results.length} fine`);
await finger.end(); eyes.close(); setTimeout(() => process.exit(0), 500).unref();
