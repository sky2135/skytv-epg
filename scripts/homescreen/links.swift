import AppKit
import WebKit

/// Opens links that say http the way Safari does since version 18.2: over https first, and over http when that fails.
/// Says what each page came over, and after how long.
@MainActor final class Probe: NSObject, WKNavigationDelegate {
    var said: String?

    func webView(_ view: WKWebView, decidePolicyFor action: WKNavigationAction, preferences: WKWebpagePreferences,
                 decisionHandler: @escaping @MainActor (WKNavigationActionPolicy, WKWebpagePreferences) -> Void) {
        // 1: https first, then http without a question.
        preferences.preferredHTTPSNavigationPolicy = WKWebpagePreferences.UpgradeToHTTPSPolicy(rawValue: 1)!
        decisionHandler(.allow, preferences)
    }
    func webView(_ view: WKWebView, didFinish navigation: WKNavigation!) {
        view.evaluateJavaScript("document.body.innerText.slice(0, 60)") { text, _ in
            self.said = "opened over \(view.url?.scheme ?? "nothing"): \((text as? String ?? "").replacingOccurrences(of: "\n", with: " "))"
        }
    }
    func webView(_ view: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        said = "failed with \((error as NSError).code)"
    }

    func open(_ address: String, in store: WKWebsiteDataStore, _ seconds: Double) {
        let settings = WKWebViewConfiguration()
        settings.websiteDataStore = store
        let view = WKWebView(frame: NSRect(x: 0, y: 0, width: 390, height: 800), configuration: settings)
        view.navigationDelegate = self
        said = nil
        let begin = Date()
        view.load(URLRequest(url: URL(string: address)!))
        while said == nil, Date().timeIntervalSince(begin) < seconds { RunLoop.main.run(until: Date().addingTimeInterval(0.05)) }
        let host = URL(string: address)!.host!
        print("RESULT \(host.hasSuffix("trycloudflare.com") ? "Cloudflare" : host): \(said ?? "nothing") after \(String(format: "%.1f", Date().timeIntervalSince(begin))) s")
        fflush(stdout)
        view.stopLoading()
    }
}

@main struct Links {
    @MainActor static func main() {
        NSApplication.shared.setActivationPolicy(.prohibited)
        let probe = Probe()
        print("RESULT WebKit \(Bundle(for: WKWebView.self).infoDictionary?["CFBundleVersion"] ?? "?")")
        for address in CommandLine.arguments.dropFirst() {
            let store = WKWebsiteDataStore.nonPersistent()
            // The second time is what somebody meets who comes back.
            for time in 1...2 { probe.open("\(address)/\(time)", in: store, 45) }
        }
    }
}
