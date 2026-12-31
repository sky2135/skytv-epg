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
const css = (name: string, rule: string): [string, string] => [name, `document.getElementById('try')?.remove(); const s = document.createElement('style'); s.id = 'try'; s.textContent = ${JSON.stringify(rule)}; document.head.append(s);`];
const TRIES: Array<[string, string]> = [
  css('html 100lvh', 'html { height: 100lvh }'), css('nothing', ''), css('body 100lvh', 'body { height: 100lvh }'), css('nothing again', ''),
  css('html min 100lvh', 'html { min-height: 100lvh }'), css('nothing a third time', ''),
  ['the rule of the page', `localStorage.fix = 1; document.getElementById('fix').media = '(display-mode: standalone)';`],
];
for (const [name, js] of TRIES) await w.step(name, async () => { await w.ask(js); return say(name); });
await w.step('a finger cannot push it', async () => {
  const said: number[] = [];
  for (const [y, to] of [[840, 500], [400, 100], [400, 780]] as const) { await finger.slide(200, y, 200, to); await sleep(700); said.push(await w.ask<number>('return Math.round(scrollY * 10) / 10 + (window.visualViewport.offsetTop || 0)')); }
  await w.picture('pushed'); return said.join(', ');
});
await w.step('after the keyboard with the rule', async () => { await keyboard(); return say('after the keyboard with the rule'); });
await w.step('turned and back', async () => { await finger.turn('left'); await sleep(2500); await say('turned'); await finger.turn('up'); await sleep(2500); return say('up again'); });
await w.step('after the keyboard again', async () => { await keyboard('script'); return say('after the keyboard again'); });
await w.step('loaded again by itself', async () => { await w.fresh(async () => { await w.ask('setTimeout(() => location.reload(), 50)'); }); await sleep(1500); return say('loaded again'); });
await w.step('left and back', async () => { await finger.home(); await sleep(3000); await w.icon('Webwalk'); await sleep(2500); return say('left and back'); });
await w.step('closed and opened', async () => { execFileSync('xcrun', ['simctl', 'terminate', id, APP], { stdio: 'pipe' }); await sleep(1500); await w.fresh(async () => { await w.icon('Webwalk'); }); await sleep(1500); return say('closed and opened'); });
console.log('errors in the page:', JSON.stringify(await w.errors().catch(() => 'no page')));
await finger.end(); eyes.close(); setTimeout(() => process.exit(0), 500).unref();
