// The eyes of the walk, put into the page by the server on the Mac: they do what the script asks for and tell what came of it.
(() => {
  const ask = window.fetch.bind(window), errors = (window.__errors = []);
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
