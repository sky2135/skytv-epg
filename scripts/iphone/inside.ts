/**
 * What an MP4 film says about itself: the kind of its picture and sound. Only its index is read, a few kB of it. The film's address
 * holds the login: it is never written down.
 */
const LETTERS = (view: DataView, at: number) => String.fromCharCode(...[0, 1, 2, 3].map(n => view.getUint8(at + n)));

export async function inside(url: string, agent: string): Promise<string> {
  let whole = 0;
  const read = async (from: number, long: number) => {
    const stop = new AbortController(), answer = await fetch(url, { headers: { range: `bytes=${from}-${from + long - 1}`, 'user-agent': agent }, signal: AbortSignal.any([stop.signal, AbortSignal.timeout(20_000)]) });
    if (answer.status !== 206 && from) { stop.abort(); throw new Error(`the server answered ${answer.status} for a part of the film`); }
    if (!answer.ok) { stop.abort(); throw new Error(`the server answered ${answer.status}`); }
    whole ||= Number(answer.headers.get('content-range')?.split('/')[1]) || Number(answer.headers.get('content-length')) || 0;
    const bytes = new Uint8Array(long); let got = 0;
    for await (const part of answer.body!) { const room = (part as Uint8Array).subarray(0, long - got); bytes.set(room, got); got += room.length; if (got >= long) break; }
    stop.abort();
    return new DataView(bytes.buffer, 0, got);
  };
  /** The boxes between two places of `view`, which begins at `base` in the film. */
  const boxes = (view: DataView, from: number, to: number) => {
    const all: Array<{ kind: string; at: number; body: number; end: number }> = [];
    for (let at = from; at + 8 <= Math.min(to, view.byteLength);) {
      let long = view.getUint32(at), body = at + 8;
      if (long === 1 && at + 16 <= view.byteLength) { long = Number(view.getBigUint64(at + 8)); body = at + 16; }
      if (long < 8) break;
      all.push({ kind: LETTERS(view, at + 4), at, body, end: at + long }); at += long;
    }
    return all;
  };
  const top: string[] = [];
  for (let at = 0, turn = 0; turn < 12; turn++) {
    const head = await read(at, 4096), [box] = boxes(head, 0, 16);
    if (!box) return `no MP4: it begins with ${[...new Uint8Array(head.buffer, 0, Math.min(8, head.byteLength))].map(n => n.toString(16).padStart(2, '0')).join(' ')}`;
    top.push(`${box.kind} ${((box.end - box.at) / 1e6).toFixed(1)} MB`);
    if (box.kind !== 'moov') { at += box.end - box.at; if (whole && at >= whole) break; continue; }
    const tracks: string[] = [];
    for (let track = at + (box.body - box.at), end = at + box.end; track < end - 8;) {
      const view = await read(track, 8192), [one] = boxes(view, 0, 16);
      if (!one) break;
      if (one.kind === 'trak') {
        const find = (names: string[], from: number, to: number): { kind: string; at: number; body: number; end: number } | undefined => { const hit = boxes(view, from, to).find(({ kind }) => kind === names[0]); return !hit || names.length === 1 ? hit : find(names.slice(1), hit.body, hit.end); };
        const stsd = find(['mdia', 'minf', 'stbl', 'stsd'], one.body, one.end), mdhd = find(['mdia', 'mdhd'], one.body, one.end);
        if (stsd) {
          const entry = stsd.body + 8, kind = LETTERS(view, entry + 4), seconds = mdhd ? view.getUint8(mdhd.body) ? Number(view.getBigUint64(mdhd.body + 24)) / view.getUint32(mdhd.body + 20) : view.getUint32(mdhd.body + 16) / view.getUint32(mdhd.body + 12) : 0;
          const picture = /^(avc|hvc|hev|dvh|av01|vp0|mp4v)/.test(kind), parts = boxes(view, entry + 8 + (picture ? 78 : 28), entry + view.getUint32(entry));
          const set = parts.find(({ kind }) => /^(avcC|hvcC)$/.test(kind));
          const facts = !picture ? `${view.getUint16(entry + 24)} channels` : `${view.getUint16(entry + 32)} by ${view.getUint16(entry + 34)}${!set ? '' : set.kind === 'avcC' ? `, profile ${view.getUint8(set.body + 1)}, level ${view.getUint8(set.body + 3) / 10}` : `, profile ${view.getUint8(set.body + 1) & 31}, ${(view.getUint8(set.body + 17) & 7) + 8} bit, level ${view.getUint8(set.body + 12) / 30}`}`;
          tracks.push(`${kind} ${facts}, ${Math.round(seconds)} s, parts ${parts.map(({ kind }) => kind).join(' ')}`);
        } else tracks.push(`a track without a format${find(['mdia'], one.body, one.end) ? '' : ' or its parts'}`);
      }
      track += one.end - one.at;
    }
    return `${(whole / 1e6).toFixed(0)} MB, ${top.join(', ')}: ${tracks.join('; ')}`;
  }
  return `no index found behind ${top.join(', ')}`;
}
