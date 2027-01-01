/**
 * Uses a simulated iPhone on a Mac the way a person does: real Safari, real touches (Hand.swift), the real Home Screen.
 * The page itself says where its buttons are and what its film does (eyes.js, put into the page by the server below).
 * On Linux Chrome stands in for the phone, to try a walk before a Mac is used.
 */
import { execFile } from 'node:child_process';
import { existsSync, mkdirSync, readFileSync, renameSync, rmSync, writeFileSync } from 'node:fs';
import http from 'node:http';
import https from 'node:https';
import { extname, join } from 'node:path';
import { promisify } from 'node:util';

const here = (name: string) => new URL(`./${name}`, import.meta.url);
export const sleep = (ms: number) => new Promise<void>(done => setTimeout(done, ms));
const run = promisify(execFile);
const TYPES: Record<string, string> = {
  '.html': 'text/html; charset=utf-8', '.js': 'text/javascript', '.css': 'text/css', '.png': 'image/png', '.json': 'application/json',
  '.webmanifest': 'application/manifest+json', '.txt': 'text/plain; charset=utf-8', '.svg': 'image/svg+xml', '.mp4': 'video/mp4',
};
type Answer = (url: URL, req: http.IncomingMessage, res: http.ServerResponse) => unknown;

/** What the walk does to a phone. Points are counted from the corner of its screen. */
export interface Finger {
  touch(x: number, y: number, seconds?: number): Promise<void>;
  slide(x: number, y: number, toX: number, toY: number, more?: { speed?: number; rest?: number }): Promise<void>;
  /** With the keyboard, into the box that has it. The first of the apps that has one. */
  type(text: string, apps: string[]): Promise<void>;
  /** A button of the phone or of an app that is no web page. The first of the names that is there. `look` only looks for it. */
  press(names: string[], app?: string, wait?: number, look?: boolean): Promise<{ ok: boolean; name?: string; why?: string }>;
  read(app: string, file: string): Promise<void>;
  home(): Promise<void>;
  turn(to: 'left' | 'right' | 'up'): Promise<void>;
  picture(file: string): Promise<void>;
  /** What runs on the phone. */
  apps(): Promise<string[]>;
  open(url: string): Promise<void>;
  /** How far the page lies below the top of the screen, before the first touch has told it. */
  top: { safari: number; app: number };
  end(): Promise<void>;
}
export const SAFARI = 'com.apple.mobilesafari', APP = 'com.apple.webapp', SPRINGBOARD = 'com.apple.springboard';

/** The phone needs a while after its first start until it trusts the certificate of the made-up names. */
export async function trusted(): Promise<void> {
  const file = process.env.TRUSTED;
  for (let i = 0; file && !existsSync(file); i++) { if (i > 600) throw new Error('the phone never trusted the certificate'); await sleep(500); }
}

/** The simulated iPhone. Hand.swift must be running there, with the same folder. */
export async function simulator(id: string, desk: string): Promise<Finger> {
  let turn = 0;
  const hand = async (task: Record<string, unknown>, patience = 200_000): Promise<any> => {
    const file = `${desk}/${turn}`, until = Date.now() + patience;
    turn++;
    writeFileSync(`${file}.part`, JSON.stringify(task));
    renameSync(`${file}.part`, `${file}.task`);
    while (!existsSync(`${file}.done`)) {
      if (Date.now() > until) throw new Error(`the hand doesn't answer: ${task.do}`);
      await sleep(15);
    }
    return JSON.parse(readFileSync(`${file}.done`, 'utf8'));
  };
  for (let i = 0; !existsSync(`${desk}/ready`); i++) {
    if (i > 2400) throw new Error('the hand never came');
    await sleep(250);
  }
  return {
    touch: async (x, y, seconds) => void await hand({ do: 'touch', x, y, seconds: seconds ?? 0.06 }),
    slide: async (x, y, toX, toY, { speed = 900, rest = 0 } = {}) => void await hand({ do: 'slide', x, y, toX, toY, speed, rest }),
    type: async (text, apps) => {
      const why: string[] = [];
      for (const app of apps) {
        const said = await hand({ do: 'type', text, app, wait: why.length ? 1.5 : 5 });
        if (said.ok) { if (why.length) console.log(`  typed in ${app}, after ${why.join(', ')}`); return; }
        why.push(`${app}: ${said.why}, state ${said.state}`);
      }
      throw new Error(why.join('; '));
    },
    apps: async () => [...new Set((await run('xcrun', ['simctl', 'spawn', id, 'launchctl', 'list'])).stdout.match(/(?<=UIKitApplication:)[\w.-]+/g) ?? [])],
    press: (names, app = SPRINGBOARD, wait = 8, look = false) => hand({ do: 'press', names, app, wait, look }),
    read: async (app, file) => void await hand({ do: 'read', app, file }),
    home: async () => void await hand({ do: 'home' }),
    turn: async to => void await hand({ do: 'turn', to }),
    picture: async file => void await run('xcrun', ['simctl', 'io', id, 'screenshot', '--type=png', file]),
    open: async url => void await run('xcrun', ['simctl', 'openurl', id, url]),
    top: { safari: 62, app: 0 },
    end: async () => { writeFileSync(`${desk}/${turn}.task`, JSON.stringify({ do: 'end' })); },
  };
}

/** The Mac's little internet. `page` is a folder of files, or an address whose files are passed on from the machine `at`. */
export function serve({ host, page, at, others, certificate, ports = [8080, 8443] }: {
  host: string; page: string; at?: string; others?: Answer; certificate?: { key: Buffer; cert: Buffer }; ports?: [number, number];
}) {
  const eyes = readFileSync(here('eyes.js'), 'utf8');
  let last: { id: string; app: boolean } | undefined, number = 0;
  const waiting = new Map<string, (task: string) => void>(), queue: Array<{ for: string; text: string }> = [];
  const open = new Map<number, (said: { v?: any; e?: string }) => void>(), seen: string[] = [];
  const answer: Answer = async (url, req, res) => {
    if (url.hostname !== host) return others ? others(url, req, res) : void res.writeHead(502).end();
    const id = url.searchParams.get('page') ?? '';
    if (url.pathname === '/__eyes') {
      if (!seen.includes(id)) { seen.push(id); last = { id, app: url.searchParams.get('app') === '1' }; }
      const at = queue.findIndex(entry => entry.for === id);
      const give = (text: string) => { waiting.delete(id); clearTimeout(timer); res.writeHead(200, { 'content-type': 'application/json', 'cache-control': 'no-store' }).end(text); };
      const timer = setTimeout(() => give('{}'), 25_000);
      if (at >= 0) return give(queue.splice(at, 1)[0]!.text);
      waiting.set(id, give);
      res.on('close', () => { if (waiting.get(id) === give) waiting.delete(id); clearTimeout(timer); });
      return;
    }
    if (url.pathname === '/__said') {
      const parts: Buffer[] = [];
      for await (const part of req) parts.push(part as Buffer);
      res.writeHead(204).end();
      const n = Number(url.searchParams.get('n')), done = open.get(n);
      open.delete(n);
      return done?.(JSON.parse(Buffer.concat(parts).toString()));
    }
    const name = url.pathname.endsWith('/') ? `${url.pathname}index.html` : url.pathname;
    let body: Buffer, type = TYPES[extname(name)] ?? 'application/octet-stream';
    if (/^https?:/.test(page)) {
      const reply = await new Promise<http.IncomingMessage>((done, no) => http.get({ host: at ?? host, path: url.pathname, headers: { host } }, done).on('error', no)), parts: Buffer[] = [];
      for await (const part of reply) parts.push(part as Buffer);
      body = Buffer.concat(parts);
      type = reply.headers['content-type'] ?? type;
      if (reply.statusCode !== 200) return void res.writeHead(reply.statusCode ?? 502).end();
    } else {
      const file = join(page, name);
      if (!existsSync(file)) return void res.writeHead(404).end();
      body = readFileSync(file);
    }
    if (name.endsWith('index.html')) body = Buffer.from(body.toString().replace('<head>', () => `<head><script>${eyes}</script>`));
    res.writeHead(200, { 'content-type': type, 'cache-control': 'no-cache', 'content-length': body.length }).end(body);
  };
  const on = (scheme: string) => (req: http.IncomingMessage, res: http.ServerResponse) => {
    void (async () => answer(new URL(`${scheme}://${req.headers.host}${req.url}`), req, res))().catch(e => { console.log('server:', String(e?.message ?? e).slice(0, 200)); res.destroy(); });
  };
  const servers = [http.createServer(on('http')).listen(ports[0], '127.0.0.1')];
  if (certificate) servers.push(https.createServer(certificate, on('https')).listen(ports[1], '127.0.0.1') as unknown as http.Server);
  return {
    /** The page that spoke up last. */
    now: () => last,
    pages: () => seen.length,
    /** Runs a piece of script in the page that is in front. */
    ask: async <T = any>(js: string, args: unknown[] = [], patience = 15_000): Promise<T> => {
      if (!last) throw new Error('no page yet');
      const n = ++number, id = last.id, text = JSON.stringify({ n, js, args });
      const said = await new Promise<{ v?: any; e?: string }>((done, no) => {
        open.set(n, done);
        setTimeout(() => { if (open.delete(n)) { const at = queue.findIndex(entry => entry.text === text); if (at >= 0) queue.splice(at, 1); no(new Error("the page doesn't answer")); } }, patience);
        const give = waiting.get(id);
        if (give) give(text); else queue.push({ for: id, text });
      });
      if (said.e) throw new Error(said.e);
      return said.v;
    },
    close: () => servers.forEach(server => { server.closeAllConnections(); server.close(); }),
  };
}
export type Eyes = ReturnType<typeof serve>;

/** Finds something by its name, the way a person reads it. Gives its middle, in the page's own points. */
const FIND = `const [source, flags, nth, css] = __args, re = new RegExp(source, flags);
const name = e => (e.getAttribute('aria-label') || e.innerText || e.value || '').replace(/\\s+/g, ' ').trim();
const all = [...document.querySelectorAll(css || 'button,a,[role=button],[role=tab],[role=option],[role=slider],input,select')].filter(e => (css && !source) || re.test(name(e)));
const middle = e => { const r = e.getBoundingClientRect(); return r.width && r.height ? { x: r.x + r.width / 2, y: r.y + r.height / 2, w: r.width, h: r.height } : null; };
// With the keyboard open Safari counts from what is in sight, although offsetTop says how far the page has moved. Only a zoomed page is different.
const v = window.visualViewport, zoomed = v && Math.abs(v.scale - 1) > 0.01, left = zoomed ? v.offsetLeft : 0, up = zoomed ? v.offsetTop : 0, wide = v ? v.width : innerWidth, high = v ? v.height : innerHeight;
const shown = e => { const m = middle(e); if (!m || m.x < left || m.y < up || m.x > left + wide || m.y > up + high) return false; const at = document.elementFromPoint(m.x, m.y); return !!at && (e.contains(at) || at.contains(e)); };
let found = all.filter(shown)[nth];
if (!found) { const far = all.filter(e => middle(e) && !e.closest('.gone,[hidden],[inert]'))[nth]; if (far) { far.scrollIntoView({ block: 'center', inline: 'center' }); await new Promise(go => setTimeout(go, 350)); if (shown(far)) found = far; else { const m = middle(far); return { ...m, below: m.y > up + high, high }; } } }
if (!found) return null;
return { ...middle(found), name: name(found).slice(0, 60), scale: v ? v.scale : 1, left, up };`;

export function walker(finger: Finger, eyes: Eyes, out: string) {
  mkdirSync(out, { recursive: true });
  /** The page's corner on the screen, for Safari and for the page from the Home Screen. */
  const corner = { safari: { x: 0, y: finger.top.safari }, app: { x: 0, y: finger.top.app } };
  const app = () => (eyes.now()?.app ? 'app' : 'safari') as 'app' | 'safari';
  let pictures = 0;
  const results: Array<{ what: string; ok: boolean; note: string }> = [], born = Date.now();
  const me = {
    finger, eyes, corner, results, sleep,
    ask: eyes.ask,
    text: (n = 600) => eyes.ask<string>(`return document.body.innerText.replace(/\\s*\\n+\\s*/g, ' | ').slice(0, __args[0])`, [n]),
    errors: () => eyes.ask<string[]>('return window.__errors.splice(0)'),
    async picture(name: string) {
      const file = `${out}/${String(++pictures).padStart(2, '0')}-${name.replace(/[^\w]+/g, '-')}.png`;
      await finger.picture(file).catch(e => console.log('no picture:', String(e.message).slice(0, 120)));
      return file;
    },
    /**
     * Touches a point of the page. The page tells where the finger came down: so the walk learns where the page lies on the
     * screen, and sees when something of the phone's own lay over it, such as one of Safari's tips. Then it touches again.
     */
    async point(x: number, y: number, seconds?: number) {
      for (let turn = 1; ; turn++) {
        const at = corner[app()];
        await eyes.ask('window.__finger = undefined');
        await finger.touch(x + at.x, y + at.y, seconds);
        let real: { x: number; y: number } | null = null;
        for (let i = 0; i < 6 && !real; i++) { if (i) await sleep(100); real = await eyes.ask('return window.__finger || null').catch(() => null); }
        if (real) {
          const wrong = { x: real.x - x, y: real.y - y };
          if (Math.abs(wrong.x) < 160 && Math.abs(wrong.y) < 160) { at.x -= wrong.x; at.y -= wrong.y; }
          if (Math.abs(wrong.x) < 12 && Math.abs(wrong.y) < 12) return;
          return console.log(`  the finger came down ${Math.round(wrong.x)}, ${Math.round(wrong.y)} beside`);
        }
        if (turn === 3) throw new Error('the finger never reached the page');
        await me.picture(`the finger missed the page ${turn}`);
      }
    },
    async find(name: string | RegExp, { nth = 0, css = '', wait = 8000 } = {}) {
      const source = typeof name === 'string' ? (name ? `^${name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}$` : '') : name.source, until = Date.now() + wait;
      for (;;) {
        const spot = await eyes.ask<{ x: number; y: number; w: number; h: number; name: string; scale: number; left: number; up: number; below?: boolean; high?: number } | null>(FIND, [source, typeof name === 'string' ? '' : name.flags, nth, css]);
        if (spot && !spot.high) return spot;
        if (Date.now() > until) throw new Error(`${spot ? 'out of reach' : 'nothing to touch'}: ${name || css}`);
        if (spot?.high) {
          // The keyboard covers it. A finger moves the page.
          const x = 200 + corner[app()].x, y = corner[app()].y + spot.high / 2, far = spot.high / 5 * (spot.below ? 1 : -1);
          console.log(`  moves the page, ${name || css} lies ${spot.below ? 'below' : 'above'}`);
          await finger.slide(x, y + far, x, y - far, { speed: 400, rest: 0.2 }); await sleep(700);
        }
        await sleep(200);
      }
    },
    /** A slow Mac holds the finger down for so long that Safari takes no tap from it. Then once more. */
    async tap(name: string | RegExp, options: { nth?: number; css?: string; wait?: number; seconds?: number } = {}) {
      for (let turn = 1; ; turn++) {
        const spot = await me.find(name, options), page = eyes.now()?.id;
        if (Math.abs(spot.scale - 1) > 0.01) console.log(`  Safari has zoomed the page to ${spot.scale}`);
        const before = await eyes.ask<number>('return window.__clicks || 0');
        await me.point((spot.x - spot.left) * spot.scale, (spot.y - spot.up) * spot.scale, options.seconds);
        for (let i = 0; i < 12; i++) {
          await sleep(120);
          if (options.seconds || eyes.now()?.id !== page || await eyes.ask<number>('return window.__clicks || 0').catch(() => before) > before) return spot;
        }
        console.log(`  no tap came of it: ${name || options.css}`);
        if (turn === 3) throw new Error(`three touches and no tap: ${name || options.css}`);
      }
    },
    /** Types into a box with the phone's keyboard. On a slow Mac the keyboard may not come, or letters get lost: then once more. */
    async type(css: string, text: string) {
      const put = (words: string) => eyes.ask(`const box = document.querySelector(__args[0]); Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(box, __args[1]); box.dispatchEvent(new Event('input', { bubbles: true }))`, [css, words]);
      for (let turn = 1; ; turn++) {
        let wrong = '';
        await me.tap('', { css });
        for (let i = 0; i < 20 && !await eyes.ask(`return document.activeElement && document.activeElement.matches(__args[0])`, [css]); i++) await sleep(150);
        await finger.type(text, app() === 'app' ? [APP, SPRINGBOARD, SAFARI] : [SAFARI, SPRINGBOARD]).catch(e => { wrong = String(e.message); });
        const long = await eyes.ask<number>(`return document.querySelector(__args[0]).value.length`, [css]);
        if (!wrong && long === text.length) return;
        console.log(`  ${wrong || `the box holds ${long} letters, not ${text.length}`}`);
        // The rest of the walk is worth more than this. The words above tell that it didn't type.
        if (turn === 3) { console.log('  a script puts the letters in'); return void await put(text); }
        await eyes.ask(`document.querySelector(__args[0]).blur()`, [css]); await put(''); await sleep(1500);
      }
    },
    async until(what: string, js: string, args: unknown[] = [], wait = 15_000) {
      const until = Date.now() + wait, began = Date.now();
      for (;;) {
        const got = await eyes.ask(js, args).catch(e => { if (Date.now() > until) throw e; return null; });
        if (got) return { got, ms: Date.now() - began };
        if (Date.now() > until) throw new Error(`never: ${what}`);
        await sleep(200);
      }
    },
    sees: (words: string, wait = 15_000) => me.until(`"${words}"`, `return document.body.innerText.includes(__args[0])`, [words], wait),
    video: () => eyes.ask<Film | null>(`const v = document.querySelector('video'); if (!v) return null; const q = v.getVideoPlaybackQuality ? v.getVideoPlaybackQuality() : {}, own = document.querySelector('.surface canvas');
      return { at: v.currentTime, long: Number.isFinite(v.duration) ? v.duration : -1, paused: v.paused, ready: v.readyState, wide: own ? own.width : v.videoWidth, high: own ? own.height : v.videoHeight, own: own ? window.__drawn : -1, muted: v.muted, loud: v.volume, wrong: v.error ? v.error.code : 0,
        frames: q.totalVideoFrames || 0, dropped: q.droppedVideoFrames || 0, ahead: v.buffered.length ? v.buffered.end(v.buffered.length - 1) - v.currentTime : 0, sound: v.webkitAudioDecodedByteCount || 0, picture: v.webkitVideoDecodedByteCount || 0 }`),
    /** Waits until the film has moved on by so many seconds. */
    async plays(seconds = 2, wait = 25_000) {
      const began = Date.now();
      let first: Film | null = null, now: Film | null = null, moved = 0;
      while (Date.now() - began < wait) {
        now = await me.video();
        if (now && !now.paused && now.ready > 1) {
          if (first && now.at >= first.at) moved = now.at - first.at; else first = now;
          // What the page draws itself has to move, too: 50 halves a second, and never fewer than 10.
          const drawn = now.own < 0 ? 0 : Math.round((now.own - first.own) / moved);
          if (moved >= seconds && (now.own < 0 || drawn >= 10)) return { ms: Date.now() - began, drawn, ...now };
        }
        await sleep(250);
      }
      throw new Error(`doesn't play: ${JSON.stringify(now)}`);
    },
    /** The picture as it was decoded, as JPEG in base64. */
    frame: () => eyes.ask<string>(`const v = document.querySelector('video'), own = document.querySelector('.surface canvas');
      if (own) return (await Promise.race([new Promise(done => (window.__want = done)), new Promise((_, no) => setTimeout(() => no(Error('nothing is drawn')), 2000))])).split(',')[1];
      const c = Object.assign(document.createElement('canvas'), { width: v.videoWidth, height: v.videoHeight }); c.getContext('2d').drawImage(v, 0, 0); return c.toDataURL('image/jpeg', 0.85).split(',')[1]`),
    /** One thing to see. What goes wrong is written down and the walk goes on. */
    async step(what: string, work: () => Promise<unknown>) {
      const began = Date.now();
      let ok = true, note = '';
      try { note = String(await work() ?? ''); } catch (e) { ok = false; note = String((e as Error).message ?? e).slice(0, 400); }
      const line = `${ok ? 'fine ' : 'WRONG'} ${what}, ${((Date.now() - began) / 1000).toFixed(1)} s of ${((Date.now() - born) / 1000).toFixed(0)}${note ? `: ${note}` : ''}`;
      console.log(line);
      results.push({ what, ok, note });
      if (!ok) await me.picture(`WRONG-${what}`.slice(0, 60));
      return ok;
    },
    /** A new Safari explains its buttons in a bubble. Nothing else has a name until it is closed. */
    async closeTip() {
      for (let i = 0; i < 4 && !(await finger.press(['MoreMenuButton', 'ShareButton'], SAFARI, 2, true)).ok; i++) {
        const shut = (await finger.press(['Close', 'PopoverDismissRegion', 'dismiss popup'], SAFARI, 1.5)).name;
        console.log(`  something lies over Safari's buttons, pressed ${shut ?? 'beside it'}`);
        if (!shut) await finger.touch(60 + 90 * i, 300);
        await sleep(1200);
      }
    },
    /** Share, Add to Home Screen, Add, and the picture among the apps. Gives what it saw on the way. */
    async addToHomeScreen(name: string) {
      const press = async (names: string[], wait: number, app = SAFARI) => (await finger.press(names, app, wait)).name;
      await me.closeTip();
      let shared = await press(['ShareButton', 'Share'], 1);
      for (let i = 0; i < 3 && !shared; i++) { await press(['MoreMenuButton', 'More'], 5); await sleep(800); shared = await press(['ShareButton', 'Share', 'Share…'], 4); }
      if (!shared) throw new Error('no Share');
      await sleep(1500); await me.picture('share');
      let found = await press(['Add to Home Screen'], 1);
      for (let i = 0; i < 5 && !found; i++) {
        await press(['View More'], 0.5);
        await finger.slide(200, 760, 200, 420, { speed: 700 }); await sleep(900);
        await me.picture('share, further down');
        found = await press(['Add to Home Screen'], 2);
      }
      if (!found) throw new Error('no Add to Home Screen');
      await sleep(3000); await me.picture('add');
      // A slow Mac shows the empty sheet for a while.
      if (!await press(['Add'], 60)) throw new Error('no Add');
      // The phone goes to its Home Screen by itself.
      await sleep(4000);
      if (!(await finger.press([name], SPRINGBOARD, 6, true)).ok) { await finger.home(); await sleep(1500); await me.icon(name, true); }
      await me.picture('the home screen');
    },
    /** Touches the page's picture among the apps, on whatever side of the Home Screen it is. */
    async icon(name: string, look = false) {
      for (let i = 0; i < 4; i++) {
        if ((await finger.press([name], SPRINGBOARD, 1.5, look)).ok) return;
        await finger.slide(330, 450, 60, 450); await sleep(1200);
      }
      await me.picture('no icon');
      throw new Error(`no ${name} on the Home Screen`);
    },
    /** Opens a link the way a message does. A phone that has just started forgets the first one. */
    async open(url: string, wait = 120_000) {
      const before = eyes.pages(), until = Date.now() + wait;
      for (let i = 0; Date.now() < until; i++) {
        await finger.open(url).catch(e => console.log('open:', String(e.message).slice(0, 120)));
        for (let j = 0; j < 60; j++) { if (eyes.pages() > before) return `after ${i + 1} tries`; await sleep(250); }
      }
      throw new Error('the page never opened');
    },
    /** Waits for a page that was not there before `work`. */
    async fresh(work: () => Promise<unknown>, wait = 90_000) {
      const before = eyes.pages(), began = Date.now();
      await work();
      while (eyes.pages() === before) { if (Date.now() - began > wait) throw new Error('no new page'); await sleep(100); }
      return Date.now() - began;
    },
  };
  return me;
}
export interface Film { at: number; long: number; paused: boolean; ready: number; wide: number; high: number; own: number; muted: boolean; loud: number; wrong: number; frames: number; dropped: number; ahead: number; sound: number; picture: number }
export type Walker = ReturnType<typeof walker>;
export const clean = (folder: string) => { rmSync(folder, { recursive: true, force: true }); mkdirSync(folder, { recursive: true }); };
