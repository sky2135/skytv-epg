// The eyes of the walk, put into the page by the server on the Mac: they do what the script asks for and tell what came of it.
(() => {
  const ask = window.fetch.bind(window), errors = (window.__errors = []);
  // What the page asks other machines for, without an address: the kind of thing, the part of it, the answer and how long it took.
  const asked = (window.__asked = []);
  window.fetch = (what, how) => {
    const url = new URL(what.url || what, location.href), headers = new Headers((how && how.headers) || what.headers), signal = (how && how.signal) || what.signal;
    if (url.hostname === location.hostname) return ask(what, how);
    const began = performance.now(), one = { at: Math.round(began), what: (/^\/(live|movie|series|timeshift|player_api|[\w-]+)/.exec(url.pathname) || [])[1] || "?", part: headers.get("range") || "", said: "nothing yet" };
    if (/^(live|movie|series|timeshift)$/.test(one.what)) asked.push(one);
    if (signal) signal.addEventListener("abort", () => (one.shut = Math.round(performance.now() - began)));
    return ask(what, how).then(
      (answer) => {
        one.said = answer.status; one.ms = Math.round(performance.now() - began);
        // Who ended a channel, and after how much of it.
        if (one.what === "live" && answer.body) {
          const get = answer.body.getReader.bind(answer.body);
          answer.body.getReader = (...as) => {
            const reader = get(...as), read = reader.read.bind(reader);
            let bytes = 0;
            const ended = (by) => { one.over = `${by} after ${((performance.now() - began) / 1000).toFixed(1)} s and ${Math.round(bytes / 1000)} kB`; went(`[stream over ${one.over}]`); };
            reader.read = () => read().then((part) => { if (part.done) ended("by the server"); else bytes += part.value.length; return part; }, (error) => { ended(error.name); throw error; });
            return reader;
          };
        }
        return answer;
      },
      (error) => { one.said = error.name; one.ms = Math.round(performance.now() - began); throw error; },
    );
  };
  // Which formats the page asked the browser about, and what it said.
  const formats = (window.__formats = {});
  for (const Kind of [window.MediaSource, window.ManagedMediaSource]) {
    if (!Kind) continue;
    const knows = Kind.isTypeSupported.bind(Kind);
    Kind.isTypeSupported = (type) => (formats[type] = knows(type));
  }
  // What the video went through since the last tap, to see which part of a slow start is whose.
  const film = (window.__film = []), went = (what) => film.length < 120 && film.push([what, Math.round(performance.now())]);
  for (const what of ["loadstart", "loadedmetadata", "canplay", "playing", "waiting", "seeking", "seeked", "error", "emptied"])
    addEventListener(what, (e) => e.target instanceof HTMLVideoElement && went(what), true);
  addEventListener("webglcontextlost", () => went("chip-lost"), true);
  // What the page writes down about a try that failed. It holds no address (engine.ts, describe).
  const join = Array.prototype.join;
  Array.prototype.join = function (between) {
    const said = join.call(this, between);
    if (/^(ts|m3u8|file|repack)$/.test(this[0])) went(`<${said}>`);
    return said;
  };
  // How smoothly the page runs: its frames, and the longest time without one.
  const runs = (window.__runs = { since: performance.now(), frames: 0, gap: 0, last: performance.now() });
  const frame = () => { const now = performance.now(); runs.gap = Math.max(runs.gap, now - runs.last); runs.last = now; runs.frames++; requestAnimationFrame(frame); };
  requestAnimationFrame(frame);
  addEventListener("click", () => went("tap"), true);
  // Channels whose pictures come in halves are drawn by the page itself: how often, and the next one for whoever wants it.
  window.__drawn = 0;
  const Chip = window.WebGL2RenderingContext && window.WebGL2RenderingContext.prototype;
  if (Chip) {
    const draw = Chip.drawArrays, program = Chip.getProgramParameter, after = Element.prototype.after;
    let first = false;
    Element.prototype.after = function (...those) {
      if (those[0] instanceof HTMLCanvasElement) went("taken-over"), (first = true);
      return after.apply(this, those);
    };
    Chip.getProgramParameter = function (...how) {
      const began = performance.now(), said = program.apply(this, how);
      went(`chip-took-${Math.round(performance.now() - began)}-ms`);
      return said;
    };
    Chip.drawArrays = function (...how) {
      draw.apply(this, how);
      if (first) went("own-picture"), (first = false);
      window.__drawn++;
      const want = window.__want;
      window.__want = undefined;
      if (want) want(this.canvas.toDataURL("image/jpeg", 0.85));
    };
  }
  // What YouTube's player tells the page around it. It is a page of its own, and nothing can look into that.
  const tube = (window.__tube = []);
  addEventListener("message", (e) => {
    if (!/\.youtube\.com$/.test(e.origin) || tube.length > 60) return;
    const said = String(e.data).slice(0, 1800);
    if (said !== (tube[tube.length - 1] || [])[1]) tube.push([Math.round(performance.now()), said]);
  });
  const stack = (it) => String((it && it.stack) || it).slice(0, 300);
  addEventListener("error", (e) => errors.push(`error ${e.message} ${e.error ? stack(e.error) : ""}`));
  addEventListener("unhandledrejection", (e) => errors.push(`rejection ${stack(e.reason)}`));
  // Where a finger came down, to learn where the page lies on the screen.
  addEventListener("pointerdown", (e) => (window.__finger = { x: e.clientX, y: e.clientY, kind: e.pointerType, at: Date.now() }), true);
  addEventListener("click", () => (window.__clicks = (window.__clicks || 0) + 1), true);
  const me = `page=${Math.random().toString(36).slice(2)}&app=${navigator.standalone ? 1 : 0}`;
  const Work = (async () => {}).constructor;
  (async () => {
    for (;;) {
      let task = {};
      try {
        task = await (await ask(`/__eyes?${me}`, { cache: "no-store" })).json();
      } catch {
        await new Promise((go) => setTimeout(go, 400));
      }
      if (!task.js) continue;
      let said;
      try {
        said = JSON.stringify({ v: await new Work("__args", task.js)(task.args || []) });
      } catch (e) {
        said = JSON.stringify({ e: stack(e) });
      }
      await ask(`/__said?${me}&n=${task.n}`, { method: "POST", body: said }).catch(() => undefined);
    }
  })();
})();
