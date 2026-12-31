/** Safari's engine on a Mac in the place of the iPhone: a look at real servers within a few minutes. It has no Home Screen and no Share menu. */
import { readFileSync } from 'node:fs';
import http from 'node:http';
import { devices, webkit as engine } from '@playwright/test';
import type { Finger } from './iphone.ts';

/** `host` is the page's name. What the eyes ask goes to the walk's own server at 127.0.0.1:8080. */
export async function webkit(host: string): Promise<Finger> {
  const browser = await engine.launch(), context = await browser.newContext({ ...devices['iPhone 15'] });
  await context.addInitScript({ content: readFileSync(new URL('./eyes.js', import.meta.url), 'utf8') });
  await context.route(url => url.hostname === host && url.pathname.startsWith('/__'), async route => {
    const request = route.request(), { pathname, search } = new URL(request.url());
    const reply = await new Promise<{ status: number; body: string }>((done, no) => {
      const line = http.request({ host: '127.0.0.1', port: 8080, path: pathname + search, method: request.method(), headers: { host } }, answer => {
        let body = '';
        answer.on('data', part => (body += part)).on('end', () => done({ status: answer.statusCode ?? 502, body }));
      });
      line.on('error', no).end(request.postData() ?? undefined);
    }).catch(() => ({ status: 502, body: '' }));
    await route.fulfill({ ...reply, contentType: 'application/json' }).catch(() => undefined);
  });
  const page = await context.newPage();
  return {
    touch: (x, y) => page.touchscreen.tap(x, y),
    slide: async (x, y, toX, toY) => { await page.mouse.move(x, y); await page.mouse.wheel(x - toX, y - toY); },
    type: text => page.keyboard.type(text),
    press: async names => ({ ok: false, why: `there is no ${names[0]}` }),
    read: async () => undefined,
    apps: async () => ['WebKit', browser.version()],
    home: async () => undefined,
    turn: async () => undefined,
    picture: async file => void await page.screenshot({ path: file, scale: 'css' }),
    open: async url => void await page.goto(url),
    top: { safari: 0, app: 0 },
    end: () => browser.close(),
  };
}
