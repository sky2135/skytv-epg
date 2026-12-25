import java.net.*; import java.util.*; import okhttp3.*;
/** Which connections one client uses for GitHub's hosts on a direct line. */
public class Line {
  static List<String> note = new ArrayList<>();
  public static void main(String[] a) throws Exception {
    okhttp3.EventListener listen = new okhttp3.EventListener() {
      @Override public void connectEnd(Call c, InetSocketAddress at, Proxy p, Protocol protocol) { note.add("new connection " + at + " " + protocol); }
      @Override public void connectionAcquired(Call c, Connection to) { note.add("over " + to.route().address().url().host() + " (" + to.route().socketAddress().getAddress().getHostAddress() + ")"); }
    };
    String pointer = "https://github.com/sky2135/skytv-epg/releases/download/app-files/app-files.json.gz";
    String[] first = {"https://raw.githubusercontent.com/sky2135/skytv-updates/main/latest.json", "https://sky2135.github.io/skytv-epg/skytvplayer/index.json"};
    for (int turn = 0; turn < 3; turn++) {
      OkHttpClient client = new OkHttpClient.Builder().eventListener(listen).build();
      System.out.println("---- turn " + turn);
      if (turn < 2) for (String u : first) get(client, u, null);
      get(client, pointer, null);
      String signed = null;
      for (int i = 0; i < 3; i++) signed = get(client, pointer, "bytes=0-99");
      for (int i = 0; i < 3; i++) get(client, signed, "bytes=" + i * 100 + "-" + (i * 100 + 99));
      if (turn == 2) for (String u : first) get(client, u, null);
      client.connectionPool().evictAll(); client.dispatcher().executorService().shutdown();
    }
  }
  static String get(OkHttpClient client, String url, String range) throws Exception {
    Request.Builder r = new Request.Builder().url(url); if (range != null) r.header("Range", range);
    long at = System.nanoTime();
    try (Response x = client.newCall(r.build()).execute()) {
      int n = x.body().bytes().length;
      Object from = x.handshake() == null ? "" : ((java.security.cert.X509Certificate) x.handshake().peerCertificates().get(0)).getIssuerX500Principal().getName().replaceAll(".*?CN=([^,]*).*", "$1");
      System.out.printf("%d %s %s range %s: %d bytes, %d ms, %s, certificate by %s%n   %s%n", x.code(), x.protocol(), HttpUrl.get(url).host(), range, n, (System.nanoTime() - at) / 1_000_000, x.header("Content-Range"), from, note);
      note.clear(); return x.request().url().toString();
    }
  }
}
