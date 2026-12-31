// Opens the doors 80 and 443, which only root may, and passes everything on: sudo node doors.mjs 127.0.0.2:80=8080 127.0.0.1:443=8443
import net from "node:net";
for (const door of process.argv.slice(2)) {
  const [, host, port, to] = /^(.+):(\d+)=(\d+)$/.exec(door);
  net
    .createServer((from) => {
      const on = net.connect(Number(to), "127.0.0.1");
      from.on("error", () => on.destroy()).on("close", () => on.destroy());
      on.on("error", () => from.destroy()).on("close", () => from.destroy());
      from.pipe(on).pipe(from);
    })
    .listen(Number(port), host, () => console.log("open", door));
}
