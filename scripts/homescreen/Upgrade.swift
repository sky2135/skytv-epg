import XCTest

/// Safari tries https first when a link says http. This opens such links to made-up names on this Mac, whose https is
/// missing, silent, good, wrong or sends back to http, and to one of Amazon's website addresses, and says what the page came over.
final class Upgrade: XCTestCase {
    let safari = XCUIApplication(bundleIdentifier: "com.apple.mobilesafari")
    let home = XCUIApplication(bundleIdentifier: "com.apple.springboard")
    var number = 0

    func shot(_ name: String) {
        number += 1
        guard let folder = ProcessInfo.processInfo.environment["SHOTS"] else { return }
        try? XCUIScreen.main.screenshot().pngRepresentation.write(to: URL(fileURLWithPath: "\(folder)/\(number)-\(name).png"))
    }

    func open(_ address: String) { XCUIDevice.shared.system.open(URL(string: address)!) }

    /// Seconds until one of these texts is on the page.
    func wait(_ texts: [String], _ seconds: Double) -> (String, Double) {
        let begin = Date()
        while Date().timeIntervalSince(begin) < seconds {
            for text in texts where safari.staticTexts[text].exists { return (text, Date().timeIntervalSince(begin)) }
            for name in ["Continue", "Not Now", "Close", "OK"] where safari.buttons[name].exists && safari.buttons[name].isHittable { safari.buttons[name].tap() }
            usleep(200_000)
        }
        return ("nothing", seconds)
    }

    /// Opens a link in a Safari that was closed before, so that no earlier page can hold it up.
    func fresh(_ name: String, _ address: String, _ texts: [String], _ seconds: Double) -> String {
        safari.terminate()
        sleep(2)
        open(address)
        let (text, after) = wait(texts, seconds)
        print("RESULT \(name): \(text) after \(String(format: "%.1f", after)) s")
        shot(name.replacingOccurrences(of: " ", with: "-"))
        return text
    }

    func testLinks() throws {
        // A phone that just started forgets the first one.
        for _ in 0..<6 {
            open("http://refuse.skycheck.test/first")
            _ = safari.wait(for: .runningForeground, timeout: 60)
            if wait(["refuse over http first", "refuse over https first"], 20).0 != "nothing" { break }
        }
        for name in ["both", "back", "wrong", "refuse"] {
            let texts = ["\(name) over http one", "\(name) over https one"]
            let text = fresh("link to \(name)", "http://\(name).skycheck.test/one", texts, 45)
            if name == "both", text.contains("https") {
                for way in ["Link", "Replace", "Port"] {
                    let button = safari.webViews.links[way].firstMatch
                    guard button.exists else { print("RESULT no link \(way)"); continue }
                    button.tap()
                    let (text, after) = wait(["both over http \(way.lowercased())", "both over https \(way.lowercased())"], 30)
                    print("RESULT from the https page by \(way): \(text) after \(String(format: "%.1f", after)) s")
                    shot("from-https-\(way)")
                    _ = fresh("again both", "http://both.skycheck.test/again", ["both over http again", "both over https again"], 30)
                }
            }
        }
        for turn in 1...2 {
            _ = fresh("Amazon turn \(turn)", "http://example-bucket.s3-website-us-east-1.amazonaws.com/\(turn)", ["404 Not Found"], 90)
        }
        _ = fresh("link to silent", "http://silent.skycheck.test/one", ["silent over http one", "silent over https one"], 90)
        _ = fresh("again refuse", "http://refuse.skycheck.test/two", ["refuse over http two", "refuse over https two"], 45)
    }

    /// The address typed by hand, with and without http in front.
    func testTyped() throws {
        number = 50
        for (name, typed) in [("refuse", "refuse.skycheck.test/typed"), ("both", "both.skycheck.test/typed"), ("both", "http://both.skycheck.test/typed"),
                              ("silent", "http://silent.skycheck.test/typed")] {
            safari.terminate()
            sleep(2)
            safari.launch()
            sleep(4)
            let bar = safari.textFields.firstMatch
            let place = bar.exists ? bar : safari.buttons.matching(NSPredicate(format: "label CONTAINS[c] 'search or enter' OR identifier CONTAINS 'Address' OR identifier CONTAINS 'TabBarItem'")).firstMatch
            guard place.exists else { print("RESULT no address bar"); shot("no-bar"); continue }
            place.tap()
            sleep(2)
            safari.typeText(typed + "\n")
            let (text, after) = wait(["\(name) over http typed", "\(name) over https typed"], 45)
            print("RESULT typed \(typed): \(text) after \(String(format: "%.1f", after)) s")
            shot("typed-\(name)")
        }
    }
}
