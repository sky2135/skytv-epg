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
const w = walker(finger, eyes, out), began = Date.now(), minute = () => console.log(`--- ${((Date.now() - began) / 1000).toFixed(0)} s`);
const native = async (names: string[], app: string, wait?: number) => { const said = await finger.press(names, app, wait); if (!said.ok) throw new Error(said.why); return said.name; };
const signIn = async () => {
  await w.type('input[name=username]', 'sample'); await w.picture('typing the username');
  await w.type('input[name=password]', 'made-up-password'); await w.picture('typing the password');
  await w.tap('Sign in'); await w.sees('lines read over https'); await sleep(1000); await w.picture('signed in');
  return w.text(80);
};
const plays = async () => { await w.tap('Play film'); return JSON.stringify(await w.plays(2)); };
await w.step('the link opens', () => w.open(PAGE));
await w.picture('safari');
minute();
const kept = await w.step('Share, Add to Home Screen', () => w.addToHomeScreen('Webwalk'));
minute();
if (kept) {
  await w.step('the page opens from its picture', async () => { const ms = await w.fresh(async () => { await native(['Webwalk'], SPRINGBOARD); }); await sleep(1500); await w.picture('from the home screen'); return `${ms} ms, ${await w.text(60)}`; });
  console.log('running:', (await finger.apps()).join(' '));
  await w.step('typing and signing in there', signIn);
  await finger.read(APP, `${out}/app.txt`);
  await w.step('a film plays there', plays);
  await w.step('turned to the side', async () => { await finger.turn('left'); await sleep(2500); await w.picture('turned'); return w.ask('return innerWidth + " by " + innerHeight + ", turned by " + (window.orientation)'); });
  // Points stay those of the upright phone.
  await w.step('where a touch lands then', async () => { const said: string[] = []; for (const [x, y] of [[200, 300], [120, 600]] as const) { await w.ask('window.__finger = undefined'); await finger.touch(x, y); await sleep(400); said.push(`${x},${y} at ${JSON.stringify(await w.ask('return window.__finger || null'))}`); } await w.picture('turned, touched'); return said.join(' '); });
  await w.step('and up again', async () => { await finger.turn('up'); await sleep(2500); await w.tap('Close').catch(() => undefined); return `${JSON.stringify(w.corner.app)} ${await w.text(60)}`; });
  minute();
  await w.step('left and opened again', async () => { await plays(); await finger.home(); await sleep(4000); const pages = eyes.pages(); await native(['Webwalk'], SPRINGBOARD); await sleep(2500); await w.picture('opened again'); return `${eyes.pages() - pages} new pages, ${JSON.stringify(await w.video())}`; });
  await w.step('closed and opened again', async () => { execFileSync('xcrun', ['simctl', 'terminate', id, APP], { stdio: 'pipe' }); await sleep(1500); return `${await w.fresh(async () => { await native(['Webwalk'], SPRINGBOARD); })} ms, ${await w.text(60)}`; });
  await w.picture('closed and opened again');
  await finger.home(); await sleep(1000);
}
minute();
await w.step('the link opens in Safari again', () => w.open(PAGE));
await w.step('a touch lands in Safari', () => w.tap('Go on').then(() => JSON.stringify(w.corner.safari)));
await w.step('typing and signing in in Safari', signIn);
await finger.read(SAFARI, `${out}/safari.txt`); await finger.read(SPRINGBOARD, `${out}/springboard.txt`);
await w.step('does something lie over it', async () => { const said = await finger.press(['Not Now', 'Never for This Website', 'Close'], SAFARI, 1); return said.ok ? `yes, answered ${said.name}` : 'no'; });
await w.step('sliding a list in Safari', async () => { await finger.slide(200, 600, 200, 300); await sleep(900); return w.ask('return document.getElementById("room").scrollTop'); });
await w.step('a film plays in Safari', async () => { await w.ask('document.getElementById("room").scrollTop = 0'); return plays(); });
await w.picture('last');
minute();
console.log('errors in the page:', JSON.stringify(await w.errors().catch(() => 'no page')));
console.log(`${w.results.filter(r => r.ok).length} of ${w.results.length} fine`);
await finger.end(); eyes.close(); setTimeout(() => process.exit(0), 500).unref();
