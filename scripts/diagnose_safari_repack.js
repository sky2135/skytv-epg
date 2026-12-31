// Reads a film's packets over the network and hands them to the browser in the box it knows (fragmented MP4). Nothing is
// encoded again. Needs Mediabunny. arguments[0] = {url, wait, seconds}; the last argument takes the result.
var given = arguments[0], done = arguments[arguments.length - 1];
(async function () {
  var M = window.Mediabunny, out = {plays: false}, began = performance.now(), trouble = null, first = null, over = false;
  var video = document.createElement('video'), Kind = window.ManagedMediaSource || window.MediaSource;
  function clean(e) { return String((e && e.name) || e).slice(0, 40); }   // never a message: it could hold an address
  function end() {
    if (over) return; over = true;
    var moved = first === null ? 0 : video.currentTime - first;
    out.plays = moved > 0.5; out.picture = video.videoWidth + 'x' + video.videoHeight; out.state = video.readyState;
    if (trouble) out.why = trouble;
    try { video.pause(); video.removeAttribute('src'); video.load(); video.remove(); } catch (e) {}
    try { input.dispose(); } catch (e) {}
    done(out);
  }
  video.muted = true; video.setAttribute('playsinline', ''); video.disableRemotePlayback = true; document.body.appendChild(video);
  video.addEventListener('error', function () { trouble = trouble || 'error ' + (video.error ? video.error.code : '?'); });
  var timer = setInterval(function () {
    if (first === null && video.currentTime > 0) { first = video.currentTime; out.after = Math.round((performance.now() - began) / 100) / 10; }
    if ((first !== null && video.currentTime - first > 2) || trouble || performance.now() - began > given.wait * 1000) { clearInterval(timer); end(); }
  }, 200);
  try {
    var input = new M.Input({formats: M.ALL_FORMATS, source: new M.UrlSource(given.url, {requestInit: {credentials: 'omit'}, maxCacheSize: 32 << 20, parallelism: 1, getRetryDelay: function (n) { return n < 2 ? 1 : null; }})});
    var picture = await input.getPrimaryVideoTrack(), sound = await input.getPrimaryAudioTrack();
    out.codecs = [picture && await picture.getCodecParameterString(), sound && await sound.getCodecParameterString()].join(' + ');
    var pieces = [], buffer = null, finished = false;
    var feed = function () { if (buffer && !buffer.updating && pieces.length) { try { buffer.appendBuffer(pieces.shift()); } catch (e) { trouble = trouble || 'append ' + clean(e); } } };
    var output = new M.Output({format: new M.Mp4OutputFormat({fastStart: 'fragmented', minimumFragmentDuration: 1}),
      target: new M.StreamTarget(new WritableStream({write: function (chunk) { pieces.push(chunk.data.slice()); feed(); }}))});
    var tracks = [];
    for (var track of [picture, sound]) {
      if (!track) continue;
      var codec = await track.getCodec();
      var source = track === picture ? new M.EncodedVideoPacketSource(codec) : new M.EncodedAudioPacketSource(codec);
      if (track === picture) output.addVideoTrack(source); else output.addAudioTrack(source);
      tracks.push({source: source, config: await track.getDecoderConfig(), packets: new M.EncodedPacketSink(track).packets(), next: null, last: -1});
    }
    var type = 'video/mp4; codecs="' + tracks.map(function (t) { return t.config.codec.replace(/^hev1/, 'hvc1'); }).join(',') + '"';
    out.taken = Kind.isTypeSupported(type);
    var source = new Kind();
    source.addEventListener('sourceopen', function () {
      if (buffer) return;
      try { buffer = source.addSourceBuffer(type); buffer.addEventListener('updateend', feed); feed(); } catch (e) { trouble = trouble || 'type ' + clean(e); }
    });
    video.src = URL.createObjectURL(source);
    video.play().catch(function (e) { out.start = clean(e); });
    await output.start();
    for (var t of tracks) { t.next = (await t.packets.next()).value; }
    while (!over) {
      var turn = tracks.filter(function (t) { return t.next; }).sort(function (a, b) { return a.next.timestamp - b.next.timestamp; })[0];
      if (!turn || turn.next.timestamp > given.seconds) break;
      await turn.source.add(turn.next, turn.last < 0 ? {decoderConfig: turn.config} : undefined);
      turn.last = turn.next.timestamp;
      turn.next = (await turn.packets.next()).value;
    }
    if (!over) await output.finalize();
  } catch (e) { trouble = trouble || 'repack ' + clean(e); }
})();
