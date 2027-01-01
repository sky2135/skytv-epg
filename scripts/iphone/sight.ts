/** Asks a simulated iPhone which tiny films with pictures in halves it shows, and how. Made-up page, made-up films. */
import { copyFileSync, mkdirSync, readFileSync } from 'node:fs';
import { serve, simulator, sleep, walker, type Finger } from './iphone.ts';

const [mode = 'mac', id = '', desk = '/tmp/hand', out = '/tmp/walk'] = process.argv.slice(2);
const PAGE = 'http://page.test/', site = `${out}-site`;
mkdirSync(site, { recursive: true });
copyFileSync(new URL('./sight.html', import.meta.url), `${site}/index.html`);
copyFileSync(new URL('./sight-films.json', import.meta.url), `${site}/films.json`);
const eyes = serve({ host: 'page.test', page: site, certificate: { key: readFileSync(process.env.KEY!), cert: readFileSync(process.env.CERT!) } });
const finger: Finger = mode === 'mac' ? await simulator(id, desk) : await (await import('./chrome.ts')).chrome({ 'page.test': '127.0.0.1:8080' }, /\.test$/);
const w = walker(finger, eyes, out);
await w.step('the link opens', () => w.open(PAGE));
await sleep(1500);
console.log('  the browser:', await w.ask(`return navigator.userAgent.replace(/.*(iPhone OS [\\d_]+|Version.[\\d.]+).*/, '$1') + ', ' + ['MediaSource', 'ManagedMediaSource', 'VideoDecoder'].filter(n => n in window).join(' ')`));
const one = async (index: number, options: Record<string, unknown> = {}) => console.log('  ', JSON.stringify(await w.ask('return window.tryFilm(...__args)', [index, options], 30_000).catch(e => String(e.message))));
for (const index of [10, 11, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9]) await one(index);
console.log('  the same in sight, and without being told the end:');
for (const index of [11, 1, 2, 3, 4]) { await one(index, { big: true }); await one(index, { end: false, still: 2500, moving: 2500 }); }
await w.picture('the end');
await finger.end(); eyes.close(); setTimeout(() => process.exit(0), 500).unref();
