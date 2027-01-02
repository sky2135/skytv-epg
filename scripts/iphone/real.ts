/**
 * The same iPhone with real servers, once the page is online: does it open from there, sign in, and do its channels, movies and
 * episodes play? One stream is open at a time. PAGE is the page's address; SERVER_1_USERNAME and so on are the accounts.
 *   node --experimental-transform-types real.ts mac <id of the phone> <folder of the hand> <folder> server_1 server_2 server_3
 * With `none` for the servers it only opens the page straight from its host, by link and typed, and from the Home Screen.
 * Everybody can read a public log, so it gets a line without names for each step. What was seen goes into the folder, as log.txt and
 * pictures, and leaves the Mac only sealed (seal.mjs). No address of a server and no login is written down, there either.
 * `real.ts webkit - - <folder> server_1` does it with Safari's engine alone, which takes 4 minutes instead of 20 (webkit.ts).
 * To try the walk itself on Linux, with Chrome and the made-up world: PAGE_FILES=../../dist-phone FILMS=films KEY=... CERT=... ONLY=movie
 *   node --experimental-transform-types real.ts linux - - <folder> server_2
 */
import { execFile, execFileSync } from 'node:child_process';
import { lookup } from 'node:dns/promises';
import { appendFileSync, readFileSync, readdirSync, writeFileSync } from 'node:fs';
import { promisify } from 'node:util';
import { APP, SAFARI, SPRINGBOARD, clean, serve, simulator, sleep, walker, type Film, type Finger } from './iphone.ts';
import { inside } from './inside.ts';

const [mode = 'linux', id = '', desk = '', out = '/tmp/walk', ...rest] = process.argv.slice(2), servers = rest.filter(name => name.startsWith('server_'));
const mac = mode === 'mac', address = process.env.PAGE ?? 'http://phone.test/', { hostname: host } = new URL(address), FRONT = '.pages > .page:not(.gone)';
clean(out);
const linux = mode === 'linux', internet = linux ? await (await import('./internet.ts')).madeUp(process.env.FILMS!) : undefined, made = linux ? (await import('../browser/world.ts')).ACCOUNT : undefined;
const account = (server: string) => made ? [made.username, made.password] : ['USERNAME', 'PASSWORD'].map(what => process.env[`${server.toUpperCase()}_${what}`]?.trim() ?? '');
const secrets = servers.flatMap(account).filter(Boolean);
const plain = (words: unknown) => secrets.reduce((text, secret) => text.replaceAll(secret, '<login>'), String(words)).replace(/\w+:\/\/\S+/g, '<address>');
const say = console.log, run = promisify(execFile);
const only = process.env.ONLY ? new RegExp(process.env.ONLY) : undefined;
/** What the viewer picks, in this order. */
const PICKED = [...linux ? ['English', 'Hindi'] : ['Punjabi', 'Hindi', 'English'], 'Gurbani', 'Cricket'];
let steps = 0;
console.log = (...words: unknown[]) => {
  const line = plain(words.join(' '));
  appendFileSync(`${out}/log.txt`, `${line}\n`);
  if (/^(fine |WRONG) /.test(line)) say(`${++steps} ${line.slice(0, 5)}`);
};

const eyes = serve({
  host, page: process.env.PAGE_FILES ?? address, at: process.env.PAGE_FILES ? undefined : (await lookup(host)).address, others: internet?.answer,
  certificate: linux ? { key: readFileSync(process.env.KEY!), cert: readFileSync(process.env.CERT!) } : undefined,
});
const finger: Finger = mac ? await simulator(id, desk) : !linux ? await (await import('./webkit.ts')).webkit(host) : await (await import('./chrome.ts')).chrome({
  [host]: '127.0.0.1:8080', 'provider.test': '127.0.0.1:8080', 'sky2135.github.io': '127.0.0.1:8443', 'image.tmdb.org': '127.0.0.1:8443',
}, /(\.test|^sky2135\.github\.io|^image\.tmdb\.org)$/);
const w = walker(finger, eyes, out), picture = w.picture;
// No picture while a login stands in the page.
w.picture = async name => eyes.now() && await w.ask<boolean>(`return [...document.querySelectorAll('input')].some(e => e.value && e.type !== 'search')`).catch(() => true) ? '' : picture(name);
const says = () => w.ask<string>(`const e = document.querySelector('.player .over, .player .notice'); return e ? e.innerText.replace(/\\s+/g, ' ').slice(0, 200) : ''`);
const kind = () => w.ask<string>(`const v = document.querySelector('video'), s = v?.currentSrc || ''; return s.startsWith('blob:') || v?.srcObject ? 'in new pieces' : /\\.(\\w+)(\\?|$)/.exec(s)?.[1] ?? '?'`);
const title = () => w.ask<string>(`return document.querySelector('.player .below, .player h1, .player h2')?.innerText.replace(/\\s+/g, ' ').slice(0, 70) ?? ''`);
const short = (film: Film & { ms: number; drawn: number }, seconds: number) => `it began after ${(film.ms / 1000 - seconds).toFixed(1)} s, ${film.wide} by ${film.high}${film.drawn ? ` decoded by the page, ${film.drawn} a second` : ''}, ${film.muted || !film.loud ? 'SILENT' : 'sound on'}${film.sound ? `, ${film.sound} bytes of sound` : ''}, ${film.dropped} of ${film.frames} pictures dropped, ${film.ahead.toFixed(0)} s loaded`;
/** The buttons lie on the picture for a few seconds. A touch brings them back. */
async function buttons() {
  if (await w.ask(`return !!document.querySelector('.controls.gone')`)) { const spot = await w.find('', { css: '.touch' }); await w.point(spot.x, spot.y - spot.h / 4); await sleep(300); }
}
const close = async () => {
  // On a slow Mac the buttons can be gone again before the finger comes down. After two tries the page presses it by itself.
  for (let turn = 1; turn < 8; turn++) {
    if (turn < 3) await buttons().then(() => w.tap('Close')).catch(e => console.log(`  the finger can't close it: ${String(e.message).slice(0, 80)}`));
    else await w.ask(`document.querySelector('.player button[aria-label="Close"]')?.click()`);
    await sleep(2500);
    if (!await w.ask(`return !!document.querySelector('.player')`)) return;
    console.log('  the player is still open');
  }
  throw new Error("the player doesn't close");
};
/** Plays, or says in the page's own words why not. */
async function look(seconds: number, wait = 40_000) {
  try { const film = await w.plays(seconds, wait), words = await says(); return { ok: true, words: `${await title()}: ${await kind()}, ${short(film, seconds)}${words ? `. The page says: ${words}` : ''}` }; }
  catch (e) { return { ok: false, words: `${await title()}: ${String((e as Error).message)}. The page says: ${await says() || 'nothing'}` }; }
}
/** What the page asked the server for since the last time, and what it said. Safari's own player asks without telling. */
const asked = async () => (await w.ask<Array<{ at: number; what: string; part: string; said: string | number; ms?: number; shut?: number; over?: string }>>('return (window.__asked || []).splice(0)').catch(() => []))
  .map(one => `${(one.at / 1000).toFixed(1)} s ${one.what}${one.part ? ` ${one.part}` : ''} = ${one.said}${one.ms === undefined ? '' : ` in ${one.ms} ms`}${one.shut === undefined ? '' : `, shut after ${(one.shut / 1000).toFixed(1)} s`}${one.over ? `, over ${one.over}` : ''}`).join('; ');
/** A film without pictures, or after which the page says nothing: what the film holds, what the screen shows, and what fell on the Mac. */
async function dead(film: string) {
  if (film.startsWith('http')) console.log(`  the film holds: ${await inside(film, 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.5 Mobile/15E148 Safari/604.1').catch(e => `not read: ${(e as Error).message}`)}`);
  // After "Make it yours" no login stands in the page any more.
  await picture('without a word from the page').catch(() => undefined);
  if (!mac) return;
  const folder = `${process.env.HOME}/Library/Logs/DiagnosticReports`;
  for (const file of readdirSync(folder).filter(name => name.endsWith('.ips')).slice(-8)) {
    const text = readFileSync(`${folder}/${file}`, 'utf8'), why = /"exception"\s*:\s*(\{[^}]*\})/.exec(text)?.[1], end = /"termination"\s*:\s*(\{[^}]*\})/.exec(text)?.[1];
    console.log(`  fell on the Mac: ${file}: ${why ?? ''} ${end ?? ''}`.slice(0, 500));
  }
  const said = await run('xcrun', ['simctl', 'spawn', id, 'log', 'show', '--last', '4m', '--style', 'compact', '--predicate', '(process CONTAINS "WebKit" OR process == "MobileSafari" OR process == "Web") AND (eventMessage CONTAINS[c] "terminat" OR eventMessage CONTAINS[c] "jetsam" OR eventMessage CONTAINS[c] "unresponsive" OR eventMessage CONTAINS[c] "crash")'], { timeout: 90_000, maxBuffer: 32e6 }).then(({ stdout }) => stdout, e => String(e.message));
  for (const line of said.split('\n').slice(-14)) console.log(`    ${line.slice(0, 260)}`);
}
const top = `return document.querySelector('${FRONT}')?.innerText.replace(/\\s+/g, ' ').slice(0, 240) ?? ''`;

/** What the video went through, counted from the tap before. */
const course = async () => {
  const all = await w.ask<Array<[string, number]>>('return (window.__film || []).splice(0)').catch(() => []);
  let from = all[0]?.[1] ?? 0; const said: string[] = [];
  all.forEach(([what, at], i) => { if (what !== 'tap') said.push(`${what} ${((at - from) / 1000).toFixed(1)}`); else { from = at; if (all[i + 1] && all[i + 1]![0] !== 'tap') said.push('| tap'); } });
  return said.join(' ');
};
/** The formats that this browser knows and doesn't know, of those the page asked about so far. */
const formats = async () => JSON.stringify(await w.ask('return window.__formats || {}').catch(() => 'no page'));
/** How far down the page and its tabs go, and whether something pushed the page away. */
const edge = () => w.ask<string>(`const end = e => Math.round(e?.getBoundingClientRect().bottom ?? 0); return 'the page ends at ' + end(document.getElementById('root')) + ', its tabs at ' + end(document.querySelector('nav')) + ' of ' + innerHeight + ', the screen has ' + screen.height + ', pushed by ' + Math.round(scrollY + visualViewport.offsetTop)`);
/** From here on the Mac passes the page on, so that the eyes can be put into it. Everything else is asked by the phone itself. */
const passOn = () => execFileSync('sudo', ['sh', '-c', 'echo "127.0.0.2 $1" >> /etc/hosts; dscacheutil -flushcache; killall -HUP mDNSResponder', 'x', host]);
/** From the page that tells how to put it on the Home Screen to the sign-in. */
const past = async () => { for (let i = 0; i < 3 && !await w.sees('Username', 3000).then(() => true, () => false); i++) await w.tap('Continue in Safari').catch(e => console.log('not past the welcome:', String(e.message))); };

if (!servers.length) {
  // The real thing, without any help: the page straight from its host. Only the phone's own names of buttons tell that it is there.
  const there = async (names: string[], app: string) => {
    const began = Date.now(), { ok, why } = await finger.press(names, app, 60, true);
    if (!ok) throw new Error(why);
    return `${Date.now() - began} ms`;
  };
  await w.step('the real address opens in Safari', async () => { await finger.open(address); await there(['Continue in Safari'], SAFARI); await picture('from the real address'); });
  await w.step('and typed without http', async () => {
    await w.closeTip();
    const box = await finger.press(['TabBarItemTitle', 'Address', 'Search or enter website name'], SAFARI, 10);
    await sleep(2000); await picture('before typing'); await finger.type(`${host}\n`, [SAFARI, SPRINGBOARD]); await sleep(4000); await picture('typed');
    return `${await there(['Continue in Safari'], SAFARI)}, in the box ${box.name}`;
  });
  const home = await w.step('it goes on the Home Screen', () => w.addToHomeScreen('SKY TV'));
  if (home) await w.step('and opens from there', async () => { await w.icon('SKY TV'); const how = await there(['Username', 'Server 1'], APP); await picture('from the home screen'); return how; });
  // How the sign-in looks with the keyboard, with made-up letters.
  passOn(); await sleep(6000);
  const letters = async () => {
    await w.sees('Username'); await w.tap('Server 2'); await w.type('input[name=username]', 'sample'); await sleep(800); await picture('the username');
    await w.type('input[name=password]', 'made-up-password'); await sleep(800); await picture('the password');
    return w.ask(`return JSON.stringify([innerHeight, visualViewport.height, visualViewport.offsetTop, ...[...document.querySelectorAll('input, [type=submit]')].map(e => Math.round(e.getBoundingClientRect().y))])`);
  };
  if (home) await w.step('typing in the page from the Home Screen', async () => {
    await run('xcrun', ['simctl', 'terminate', id, APP]).catch(() => undefined); await sleep(2000);
    await w.fresh(() => w.icon('SKY TV')); return letters();
  });
  await w.step('typing in Safari', async () => { await w.open(address); await past(); return letters(); });
  await finger.end(); process.exit(0);
}
if (mac) { passOn(); await sleep(2000); }
await w.step('the page opens in Safari', async () => { const how = await w.open(address); await w.sees('Put SKY TV on your Home Screen'); await w.picture('welcome'); return how; });
if (mac) {
  if (await w.step('it is on the Home Screen', () => w.addToHomeScreen('SKY TV')))
    await w.step('it opens from there', async () => { const ms = await w.fresh(() => w.icon('SKY TV')); await w.sees('Username'); await sleep(900); await w.picture('from the home screen'); return `${ms} ms, ${eyes.now()?.app ? 'as an app' : 'NOT as an app'}`; });
  else await w.open(address);
}
if (!eyes.now()?.app) await past();

for (const server of servers) {
  const name = `Server ${server.at(-1)}`, [username, password] = account(server), since = Date.now();
  const step = async (what: string, work: () => Promise<unknown>) => Date.now() - since < 14 * 60_000 && (!only || what === 'signs in' || only.test(what)) && w.step(`${name}: ${what}`, work).then(async ok => { const said = await asked(); if (said) console.log(`  asked: ${said}`); const film = await course(); if (film) console.log(`  the film, seconds after a tap: ${film}`); if (!ok) console.log(`  the page asked about: ${await formats()}`); return ok; });
  if (!await step('signs in', async () => {
    await w.tap(name); await w.type('input[name=username]', username!); await w.type('input[name=password]', password!); await w.tap('Sign in');
    const { ms } = await w.sees('Make it yours', 40_000);
    // Two of the steps go through the server's own categories. Those are the chips of who picked nothing.
    if (!/each kind|India again/.test(only?.source ?? '')) for (const pick of PICKED) await w.tap(pick);
    await w.picture('make it yours'); await w.tap('Start watching');
    const rows = await w.until('rows', `return document.querySelectorAll('${FRONT} .track').length`, [], 60_000);
    await sleep(3000); await w.picture('home');
    const pictures = await w.ask<number[]>(`const all = [...document.querySelectorAll('${FRONT} img')].filter(e => e.complete); return [all.filter(e => e.naturalWidth).length, all.length]`);
    return `after ${ms} ms, Home after ${rows.ms} ms with ${rows.got} rows, ${pictures[0]} of ${pictures[1]} pictures`;
  })) { console.log('it says:', await w.text(400).catch(() => '')); await w.fresh(() => w.ask('setTimeout(() => location.reload(), 50)')).catch(() => undefined); continue; }

  await step('the page fills the screen', async () => { const before = await edge(); if (mac) for (const [y, to] of [[805, 400], [400, 750]] as const) { await finger.slide(200, y, 200, to); await sleep(700); } return `${before}. After a finger pushed: ${await edge()}`; });
  const rows = () => w.ask<string[]>(`return [...document.querySelectorAll('${FRONT} .shelf')].filter(e => e.querySelector('h2')).map(e => e.querySelector('h2').innerText.trim() + ' ' + e.querySelectorAll('.track > *').length)`);
  await step('the rows of Home', async () => {
    // Each comes as it is scrolled to.
    for (let turn = 0, high = 0; turn < 12; turn++) { const now = await w.ask<number>(`const page = document.querySelector('${FRONT}'); page.scrollTo(0, page.scrollHeight); return page.scrollHeight`); await sleep(1200); if (now === high) break; high = now; await w.picture(`home ${turn + 2}`); }
    const all = await rows(); await w.ask(`document.querySelector('${FRONT}').scrollTo(0, 0)`); await sleep(600); return all.join(', ');
  });
  await step('a row of Home moves under a finger', async () => {
    const list = `${PICKED[1]} channels`, corner = w.corner[eyes.now()!.app ? 'app' : 'safari'].y;
    await w.tap('Edit Home'); await sleep(1200); await w.picture('edit home');
    const names = () => w.ask<string[]>(`return [...document.querySelectorAll('${FRONT} .move .name')].map(e => e.innerText.trim().split('\\n')[0])`), before = await names();
    const from = await w.find(`Move ${list}`), to = await w.find(`Move ${before[0]}`);
    await finger.slide(from.x, from.y + corner, to.x, to.y + corner - 12, { speed: 300, rest: 0.3 }); await sleep(1000); await w.picture('the row moved'); const after = await names();
    await w.tap('Done'); await sleep(1500); await w.picture('home after the move'); const [first = ''] = await rows();
    if (after[0] !== list || !first.startsWith(list)) throw new Error(`${before.join(', ')}. After the finger: ${after.join(', ')}. Home begins with ${first}`);
    return `${before.join(', ')}. After the finger: ${after.slice(0, 3).join(', ')}. Home begins with ${first}`;
  });
  await step('the page of Sri Harmandir Sahib', async () => {
    // YouTube's player is a page of its own that ours can't look into. Pictures tell whether it plays, by itself and after a touch.
    await w.tap(/Sri Harmandir Sahib/); const began = Date.now();
    await w.until('a broadcast', `return !document.querySelector('${FRONT} .youtube .looking')`, [], 40_000).catch(() => undefined); const found = Date.now() - began;
    await sleep(9000); await w.picture('gurbani');
    const frame = await w.ask<{ x: number; y: number; high: number }>(`const r = document.querySelector('${FRONT} iframe').getBoundingClientRect(); return { x: r.x + r.width / 2, y: r.y + r.height / 2, high: Math.round(r.height) }`), corner = w.corner[eyes.now()!.app ? 'app' : 'safari'];
    await finger.touch(frame.x + corner.x, frame.y + corner.y); await sleep(12_000); await w.picture('gurbani after a touch'); await sleep(8000); await w.picture('gurbani later');
    const said = await w.ask<string>(`const src = document.querySelector('${FRONT} iframe').src; return document.querySelector('${FRONT} .about-youtube').innerText + ', ' + (src.includes('live_stream') ? 'the one broadcast that is on' : src.includes('videoseries') ? 'the newest of its list' : 'chosen from its list') + ', ' + document.querySelectorAll('${FRONT} .channel').length + ' channels below it'`);
    for (const [at, told] of await w.ask<Array<[number, string]>>('return (window.__tube || []).splice(0)')) if (/videoData|onError|onReady/.test(told)) console.log(`  YouTube's player at ${(at / 1000).toFixed(1)} s: ${told.slice(0, 1500)}`);
    await w.tap('Back'); await sleep(700); return `after ${(found / 1000).toFixed(1)} s: ${said}, the player is ${frame.high} high`;
  });
  await step('a live game from Home', async () => {
    if (!await w.ask(`return !!document.querySelector('${FRONT} .game .live-mark:not(.later)')`)) return 'none is on';
    await w.tap('', { css: `${FRONT} .game` }); const { ok, words } = await look(4, 30_000); await w.picture('a live game'); await close(); if (!ok) throw new Error(words); return words;
  });
  let playing = 0;
  await step('channels', async () => { await w.tap('Live TV'); const { got, ms } = await w.until('channels', `return document.querySelectorAll('${FRONT} .channel').length`, [], 60_000); await sleep(1500); await w.picture('live tv');
    const logos = await w.ask<string>(`const all = [...document.querySelectorAll('${FRONT} .channel .logo')], seen = all.filter(e => { const r = e.getBoundingClientRect(); return r.bottom > 0 && r.top < innerHeight; }), img = seen.map(e => e.querySelector('img'));
      return seen.length + ' logos in sight: ' + img.filter(e => e && e.complete && e.naturalWidth).length + ' loaded, ' + img.filter(e => e && !e.complete).length + ' on their way, ' + img.filter(e => !e).length + ' as names'`);
    return `${got} on the first page after ${ms} ms, ${logos}: ${await w.ask(top)}`; });
  await step('each list of picks in Live TV', async () => {
    const chips = `${FRONT} .chip-row button`, said: string[] = [];
    for (const [nth, name] of (await w.ask<string[]>(`return [...document.querySelectorAll('${chips}')].map(e => e.innerText.trim())`)).entries()) {
      const began = Date.now(); await w.tap('', { css: chips, nth });
      await w.until(name, `return document.querySelector('${chips}[aria-pressed=true]')?.innerText.trim() === __args[0] && (!!document.querySelector('${FRONT} .channel') || /No .* channels/.test(document.querySelector('${FRONT}').innerText))`, [name], 30_000);
      const ms = Date.now() - began; await sleep(1200); await w.picture(`list ${name}`);
      said.push(`${name} after ${ms} ms: ${await w.ask(`const all = [...document.querySelectorAll('${FRONT} .channel strong')].map(e => e.innerText.trim()); return all.length + ' (' + all.slice(0, 8).join(' / ') + ')'`)}`);
    }
    await w.tap('', { css: chips }); await sleep(900);
    return said.join('; ');
  });
  await step('a category goes and comes back', async () => {
    await w.tap('Categories'); await w.until('categories', `return document.querySelectorAll('${FRONT} button').length > 3`, [], 30_000); await sleep(900); await w.picture('categories');
    await w.tap('Edit'); await sleep(1200); await w.picture('edit categories');
    const first = `const e = document.querySelector('${FRONT} [role=switch]'); return e && { name: e.getAttribute('aria-label'), on: e.getAttribute('aria-checked') === 'true' }`;
    type Switched = { name: string; on: boolean };
    const before = await w.ask<Switched>(first); await w.tap('', { css: `${FRONT} [role=switch]` }); await sleep(900); const off = await w.ask<Switched>(first); await w.picture('one is off');
    await w.tap('', { css: `${FRONT} [role=switch]` }); await sleep(900); const on = await w.ask<Switched>(first);
    await w.tap('Everything'); await sleep(900); await w.picture('everything'); const many = await w.ask<number>(`return document.querySelectorAll('${FRONT} [role=switch]').length`);
    await w.tap('Done'); await sleep(700); await w.tap('Back'); await sleep(900);
    if (!before.on || off.on || !on.on) throw new Error(JSON.stringify([before, off, on])); return `${before.name} off and on again, ${many} under Everything`;
  });
  for (const nth of [0, 3, 7, 12]) {
    if (playing) break;
    await step(`channel ${nth + 1}`, async () => {
      await w.tap('', { css: `${FRONT} .channel`, nth });
      const { ok, words } = await look(4); await w.picture(`channel ${nth + 1}`);
      if (!ok) { await close(); throw new Error(words); }
      playing++;
      return words;
    });
  }
  if (playing) {
    // The account allows one stream, so the old one has to be gone before the next one starts.
    for (const nth of [1, 2]) await step(`the next channel, ${nth}`, async () => {
      await buttons(); await w.tap('Next channel'); await sleep(800);
      const { ok, words } = await look(4); await w.picture('next channel'); if (!ok) throw new Error(words); return words;
    });
    await step('45 seconds of it', async () => {
      await w.ask(`window.__halts = 0; document.querySelector('video').addEventListener('waiting', () => window.__halts++)`);
      const a = (await w.video())!, from = Date.now(); await sleep(45_000); const b = (await w.video())!;
      return `${(b.at - a.at).toFixed(1)} s in ${((Date.now() - from) / 1000).toFixed(1)} s, ${await w.ask('return window.__halts')} halts, ${b.dropped - a.dropped} of ${b.frames - a.frames} pictures dropped`;
    });
    if (mac) await step('leave the app and come back', async () => { await finger.home(); await sleep(5000); const pages = eyes.pages(); await w.icon('SKY TV'); await sleep(1500); const { ok, words } = await look(3); if (!ok) throw new Error(words); return `${eyes.pages() - pages} new pages, ${words}`; });
    await step('close the channel', close);
  }
  // Only when ONLY asks for it: more streams than a walk needs.
  if (only?.test('a channel of each kind')) await step('a channel of each kind', async () => {
    await w.tap('Live TV'); await w.until('channels', `return document.querySelectorAll('${FRONT} .channel').length`, [], 60_000);
    const chips = `${FRONT} .chip-row button`, kinds = await w.ask<string[]>(`return [...document.querySelectorAll('${chips}')].map(e => e.innerText.trim())`);
    await w.ask(`document.addEventListener('error', e => { if (e.target?.error) window.__why = e.target.error.code + ' ' + e.target.error.message; }, true); return 1`);
    let plays = 0, tried = 0;
    for (const [nth, kind] of kinds.slice(0, 18).entries()) {
      try { await w.tap('', { css: chips, nth }); await sleep(1500); await w.tap('', { css: `${FRONT} .channel`, nth: 1 }); } catch (e) { console.log(`  ${kind}: ${String((e as Error).message).slice(0, 80)}`); continue; }
      const { ok, words } = await look(3, 25_000); tried++; if (ok) plays++;
      const why = await w.ask<string>(`const why = window.__why ?? ''; window.__why = ''; return why`); await w.picture(kind);
      // TV from India comes in halves, and somebody has to join them.
      if (ok && kind.startsWith('India')) {
        const frame = await w.frame().catch(() => '');
        if (frame) writeFileSync(`${out}/frame-${kind.replace(/\W+/g, '-')}.jpg`, Buffer.from(frame, 'base64'));
      }
      console.log(`  ${ok ? 'plays' : 'DOES NOT PLAY'}: ${kind}: ${words.slice(0, 420)}${why && `. The browser says: ${why.slice(0, 200)}`}`); const way = await asked(); if (way) console.log(`    ${way}`);
      await close().catch(() => undefined);
    }
    return `${plays} of ${tried}`;
  });
  // Also only when asked for: the first channels of each kind of India's, and what the player was up to where one doesn't begin.
  if (only?.test('India again')) await step('India again', async () => {
    await w.tap('Live TV'); await w.until('channels', `return document.querySelectorAll('${FRONT} .channel').length`, [], 60_000);
    await w.ask(`for (const Kind of [window.MediaSource, window.ManagedMediaSource]) { if (!Kind) continue; const add = Kind.prototype.addSourceBuffer; Kind.prototype.addSourceBuffer = function (type) { const buffer = add.call(this, type), parts = []; (window.__buffers ||= []).push([type, buffer, parts]); const append = buffer.appendBuffer; buffer.appendBuffer = function (data) { if (parts.length < 14) try { parts.push(window.__told(data)); } catch (e) { parts.push('unread ' + e.message); } return append.call(this, data); }; return buffer; }; }
      window.__told = data => { const b = new DataView(data.buffer || data), name = at => String.fromCharCode(b.getUint8(at + 4), b.getUint8(at + 5), b.getUint8(at + 6), b.getUint8(at + 7)), out = []; let from = 0, base = 0, size = 0; const walk = (at, end) => { while (at + 8 <= end) { const long = b.getUint32(at), kind = name(at); if (long < 8) break; if (kind === 'moof' || kind === 'traf') walk(at + 8, at + long); else if (kind === 'moov') out.push('head'); else if (kind === 'tfdt') base = b.getUint8(at + 8) ? Number(b.getBigUint64(at + 12)) : b.getUint32(at + 12); else if (kind === 'trun') { const flags = b.getUint32(at + 8) & 0xffffff, many = b.getUint32(at + 12); let p = at + 16 + (flags & 1 ? 4 : 0) + (flags & 4 ? 4 : 0), t = base; for (let i = 0; i < many; i++) { const long = flags & 0x100 ? b.getUint32(p) : -1; if (flags & 0x100) p += 4; const bytes = flags & 0x200 ? b.getUint32(p) : -1; if (flags & 0x200) p += 4; const mark = flags & 0x400 ? b.getUint32(p) : 0; if (flags & 0x400) p += 4; const later = flags & 0x800 ? b.getInt32(p) : 0; if (flags & 0x800) p += 4; if (i < 14 || i > many - 3) out.push((mark & 0x10000 ? '' : 'K') + t + '+' + long + '@' + (t + later)); else if (i === 14) out.push('(' + (many - 16) + ')'); t += long; } } at += long; } }; walk(from, b.byteLength); return out.join(' '); }; return 1`);
    const chips = `${FRONT} .chip-row button`, kinds = await w.ask<string[]>(`return [...document.querySelectorAll('${chips}')].map(e => e.innerText.trim())`);
    const state = `const v = document.querySelector('video'), q = v && v.getVideoPlaybackQuality(), r = b => { const o = []; for (let i = 0; i < b.length; i++) o.push(b.start(i).toFixed(3) + ' to ' + b.end(i).toFixed(3)); return o.join(', ') || 'nothing'; }; return !v ? 'no video' : 'at ' + v.currentTime.toFixed(3) + ', ready ' + v.readyState + (v.seeking ? ', seeking' : '') + (v.paused ? ', paused' : '') + ', holds ' + r(v.buffered) + (window.__buffers || []).map(([type, b]) => { let has; try { has = r(b.buffered); } catch { has = 'gone'; } return '; ' + /codecs="?([^"]*)/.exec(type)[1] + ' ' + has; }).join('') + '; decoded ' + q.totalVideoFrames + ', dropped ' + q.droppedVideoFrames`;
    let plays = 0, tried = 0;
    for (const [nth, kind] of kinds.entries()) if (/India/.test(kind) && !/24\/7|Sport/.test(kind)) {
      await w.tap('', { css: chips, nth }); await sleep(1500); const many = Math.min(only.source.includes('short') ? 2 : 5, await w.ask<number>(`return document.querySelectorAll('${FRONT} .channel').length`));
      for (let row = 0; row < many && tried < 26; row++) {
        const before = await course(); if (/[[<]|chip-lost|error/.test(before)) console.log(`    since then: ${before.slice(-900)}`);
        const named = await w.ask<string>(`return (document.querySelectorAll('${FRONT} .channel')[${row}]?.innerText || '').replace(/\\s+/g, ' ').trim().slice(0, 60)`);
        await w.ask(`window.__states = []; window.__buffers = []; for (const ms of [1500, 4000, 9000, 15000]) setTimeout(() => window.__states.push('after ' + ms / 1000 + ' s ' + (() => { ${state} })()), ms); return 1`);
        try { await w.tap('', { css: `${FRONT} .channel`, nth: row }); } catch (e) { console.log(`  ${kind} ${row}: ${String((e as Error).message).slice(0, 80)}`); continue; }
        const { ok, words } = await look(2, 22_000), late = Number(/began after ([\d.]+)/.exec(words)?.[1] ?? 99) > 6; tried++; if (ok && !late) plays++;
        console.log(`  ${ok ? late ? 'LATE' : 'plays' : 'DOES NOT PLAY'}: ${kind} ${row}: ${ok ? '' : `<${named}> `}${words.slice(0, 260)}`); const way = await asked(); if (way) console.log(`    ${way}`);
        if (ok && row < 2) { await w.picture(`${kind} ${row}`); const frame = await w.frame().catch(() => ''); if (frame) writeFileSync(`${out}/frame-${kind.replace(/\W+/g, '-')}-${row}.jpg`, Buffer.from(frame, 'base64')); }
        // The first of each kind a while longer: does it go on, and does the page stay quick?
        const long = !row && ok ? 25 : 0, smooth = `const r = window.__runs, now = performance.now(), s = (now - r.since) / 1000, n = window.__drawn - (r.drawn || 0), said = s.toFixed(0) + ' s: ' + Math.round(r.frames / s) + ' frames a second, longest gap ' + Math.round(r.gap) + ' ms, ' + Math.round(n / s) + ' own pictures a second, at ' + (document.querySelector('video')?.currentTime.toFixed(1) ?? 'none'); r.since = now; r.frames = 0; r.gap = 0; r.drawn = window.__drawn; return said`;
        console.log(`    ${await w.ask<string>(smooth).catch(() => 'no answer')}`); if (long) { await sleep(long * 1000); console.log(`    then ${await w.ask<string>(smooth).catch(() => 'no answer')}`); const then = await asked(); if (then) console.log(`    then ${then}`); }
        if (!ok || late || words.includes('decoded by the page')) console.log(`    ${await course()}`);
        if (!ok || late) { for (const line of await w.ask<string[]>('return window.__states')) console.log(`    ${line}`); }
        if (!ok || late || row < 2) for (const [n, line] of (await w.ask<string[]>("const first = (window.__buffers || []).find(([type]) => /avc1|hvc1/.test(type)); return first ? first[2] : []")).entries()) if (n < 9) console.log(`      ${n}: ${line.slice(0, 420)}`);
        await close().catch(() => undefined);
      }
    }
    return `${plays} of ${tried}`;
  });
  for (const [tab, what] of [['Movies', 'movie'], ['TV Shows', 'show']] as const) {
    const ways = new Set<string>();
    for (const nth of [0, 1, 2, 4]) {
      if (ways.size === 2) break;
      await step(`${what} ${nth + 1}`, async () => {
        await w.tap(tab); await sleep(1500); if (!nth) await w.picture(tab);
        await w.tap('', { css: `${FRONT} .poster`, nth }); await sleep(2500); await w.picture(`${what} ${nth + 1}`);
        await w.tap(/^(Play|Resume|Watch)/, { wait: 20_000 }).catch(async e => { throw new Error(`${e.message}. The page: ${await w.ask(top)}`); });
        const film = await w.until('the film', `return document.querySelector('video')?.currentSrc`, [], 15_000).then(({ got }) => String(got), () => '');
        const first = await look(3, 50_000); await w.picture(`${what} ${nth + 1} plays`);
        if (!first.ok || / 0 of 0 pictures/.test(first.words)) await dead(film);
        if (!first.ok) { await close().catch(() => undefined); throw new Error(first.words); }
        ways.add(await kind());
        await buttons(); const line = await w.find('Place in the film'); await w.point(line.x, line.y); await sleep(500);
        const jumped = await look(3, 40_000), at = await w.video(); await w.picture(`${what} ${nth + 1} after a jump`); await close();
        if (!jumped.ok) throw new Error(`${first.words}. After a jump: ${jumped.words}`);
        return `${first.words}. After a jump to ${at ? (at.at / at.long * 100).toFixed(0) : '?'} percent: ${jumped.words}`;
      });
    }
  }
  await step('Search', async () => { await w.tap('Search'); await w.type('input[type=search]', made ? 'harbour' : 'love'); const { ms, got } = await w.until('results', `return document.querySelectorAll('${FRONT} .poster').length`, [], 60_000); await sleep(1500); await w.picture('search');
    // Safari's engine alone has no finger that slides.
    if (!mac && !linux) return `${got} after ${ms} ms`;
    const typing = () => w.ask<boolean>(`return document.activeElement?.type === 'search'`), before = await typing(), { x, y } = w.corner[eyes.now()!.app ? 'app' : 'safari'];
    await finger.slide(200 + x, 380 + y, 200 + x, 240 + y); await sleep(1200); await w.picture('search after a finger'); const after = await typing();
    if (after) throw new Error(`${got} after ${ms} ms, and the keyboard stays when a finger moves what was found`);
    return `${got} after ${ms} ms, the keyboard ${before ? 'goes away under a finger' : 'was never there'}`; });
  await w.step(`${name}: signs out`, async () => { await w.tap('Home'); await w.tap('Settings'); await sleep(600); await w.picture('settings'); await w.tap('Account'); await w.tap(/^Sign out/); await w.tap('Sign out', { css: '.sheet button' }); await w.sees('Username'); });
  await sleep(4000);
}
console.log('running:', (await finger.apps()).join(' '));
console.log('errors in the page:', JSON.stringify(await w.errors().catch(() => 'no page')));
if (internet) console.log('the most streams at one time:', internet.streams.most);
say(`${w.results.filter(r => r.ok).length} of ${w.results.length} fine, as an app: ${eyes.now()?.app}, ${APP}`);
await finger.end(); eyes.close(); setTimeout(() => process.exit(0), 500).unref();
