/** Measures the empty strip under a page that was opened from the Home Screen, and what takes it away. Made-up page. */
import { execFileSync } from 'node:child_process';
import { copyFileSync, mkdirSync, readFileSync } from 'node:fs';
import { APP, serve, simulator, sleep, walker, type Finger } from './iphone.ts';

const [mode = 'mac', id = '', desk = '/tmp/hand', out = '/tmp/walk'] = process.argv.slice(2);
const mac = mode === 'mac', PAGE = 'http://page.test/', site = `${out}-site`;
mkdirSync(site, { recursive: true });
copyFileSync(new URL('./strip.html', import.meta.url), `${site}/index.html`);
const eyes = serve({ host: 'page.test', page: site, certificate: { key: readFileSync(process.env.KEY!), cert: readFileSync(process.env.CERT!) } });
let finger: Finger;
if (mac) finger = await simulator(id, desk);
else finger = await (await import('./chrome.ts')).chrome({ 'page.test': '127.0.0.1:8080' }, /\.test$/);
const w = walker(finger, eyes, out);
const say = async (what: string) => { await sleep(900); await w.picture(what); const said = await w.ask('return numbers()'); console.log(`  ${what}: ${said}`); return said; };
const keyboard = async (shut: 'script' | 'finger' = 'finger') => {
  await w.type('input', 'abc'); await say('keyboard open');
  if (shut === 'finger') await w.tap('Done'); else await w.ask('document.activeElement.blur()');
  await sleep(1500);
};
await w.step('the link opens', () => w.open(PAGE));
await say('safari');
if (!await w.step('Share, Add to Home Screen', () => w.addToHomeScreen('Webwalk'))) { await finger.end(); process.exit(1); }
await w.step('opens from its picture', async () => { await w.fresh(async () => { await w.icon('Webwalk'); }); await sleep(1500); return say('first opening'); });
await w.step('after the keyboard', async () => { await keyboard(); return say('after the keyboard'); });
const TRIES: Array<[string, string]> = [
  ['the whole page hidden and shown', `const r = document.documentElement; r.style.display = 'none'; void r.offsetHeight; await new Promise(go => requestAnimationFrame(() => requestAnimationFrame(go))); r.style.display = '';`],
  ['a high box hidden and shown', `const b = document.createElement('div'); b.style.cssText = 'position:absolute;top:0;left:0;width:1px;height:100vh'; document.body.append(b); await new Promise(go => setTimeout(go, 60)); b.style.display = 'none'; void b.offsetHeight; await new Promise(go => setTimeout(go, 60)); b.style.display = ''; await new Promise(go => setTimeout(go, 60)); b.remove();`],
  ['other words for the viewport', `const m = document.querySelector('meta[name=viewport]'), was = m.content; m.content = 'width=device-width, initial-scale=1'; await new Promise(go => setTimeout(go, 300)); m.content = was;`],
  ['the page as high as 100lvh', `document.documentElement.style.height = '100lvh'; document.body.style.height = '100lvh';`],
  ['and free to overflow', `document.documentElement.style.overflow = 'visible'; document.body.style.overflow = 'visible';`],
  ['scrolled by one and back', `document.documentElement.style.height = 'calc(100lvh + 5px)'; await new Promise(go => setTimeout(go, 100)); scrollTo(0, 5); await new Promise(go => setTimeout(go, 300)); scrollTo(0, 0);`],
  ['the frame absolute and 100lvh', `const r = document.getElementById('room'); r.style.position = 'absolute'; r.style.bottom = 'auto'; r.style.height = '100lvh';`],
  ['all as before', `document.documentElement.style.cssText = ''; document.body.style.cssText = ''; document.getElementById('room').style.cssText = '';`],
  ['the frame fixed and 100lvh', `const r = document.getElementById('room'); r.style.bottom = 'auto'; r.style.height = '100lvh';`],
];
for (const [name, js] of TRIES) await w.step(name, async () => { await w.ask(js); return say(name); });
await w.step('a touch in the strip', async () => {
  await w.ask(`window.__finger = undefined; document.querySelector('nav').onclick = () => { window.__strip = (window.__strip || 0) + 1; }`);
  const high = await w.ask<number>('return screen.height');
  const said: string[] = [];
  for (const up of [90, 50, 25]) { await finger.touch(200, high - up); await sleep(500); said.push(`${up} from the end: ${JSON.stringify(await w.ask('const f = window.__finger || null; window.__finger = undefined; return f'))}`); }
  return `${said.join(' ')}, taps ${await w.ask('return window.__strip || 0')}`;
});
await w.step('turned and back', async () => { await finger.turn('left'); await sleep(2500); await say('turned'); await finger.turn('up'); await sleep(2500); return say('up again'); });
await w.step('after the keyboard again', async () => { await keyboard('script'); return say('after the keyboard again'); });
await w.step('loaded again by itself', async () => { await w.fresh(async () => { await w.ask('setTimeout(() => location.reload(), 50)'); }); await sleep(1500); return say('loaded again'); });
await w.step('left and back', async () => { await finger.home(); await sleep(3000); await w.icon('Webwalk'); await sleep(2500); return say('left and back'); });
await w.step('closed and opened', async () => { execFileSync('xcrun', ['simctl', 'terminate', id, APP], { stdio: 'pipe' }); await sleep(1500); await w.fresh(async () => { await w.icon('Webwalk'); }); await sleep(1500); return say('closed and opened'); });
console.log('errors in the page:', JSON.stringify(await w.errors().catch(() => 'no page')));
await finger.end(); eyes.close(); setTimeout(() => process.exit(0), 500).unref();
