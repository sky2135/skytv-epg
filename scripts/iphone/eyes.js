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
      (answer) => ((one.said = answer.status), (one.ms = Math.round(performance.now() - began)), answer),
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
  const film = (window.__film = []), went = (what) => film.length < 60 && film.push([what, Math.round(performance.now())]);
  for (const what of ["loadstart", "loadedmetadata", "canplay", "playing", "waiting", "seeking", "seeked", "error", "emptied"])
    addEventListener(what, (e) => e.target instanceof HTMLVideoElement && went(what), true);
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
        said = { v: await new Work("__args", task.js)(task.args || []) };
      } catch (e) {
        said = { e: stack(e) };
      }
      await ask(`/__said?${me}&n=${task.n}`, { method: "POST", body: JSON.stringify(said) }).catch(() => undefined);
    }
  })();
})();
