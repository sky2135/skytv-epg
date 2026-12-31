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

    func testLinks() throws {
        // A phone that just started forgets the first one.
        for _ in 0..<6 {
            open("http://refuse.skycheck.test/first")
            _ = safari.wait(for: .runningForeground, timeout: 60)
            if wait(["refuse over http first", "refuse over https first"], 20).0 != "nothing" { break }
        }
        for name in ["refuse", "silent", "both", "wrong", "back", "both", "silent"] {
            let mark = "try\(number)"
            open("http://\(name).skycheck.test/\(mark)")
            let (text, after) = wait(["\(name) over http \(mark)", "\(name) over https \(mark)"], 40)
            print("RESULT link to \(name): \(text) after \(String(format: "%.1f", after)) s")
            shot("link-\(name)")
            if name == "both", text.contains("https") {
                for way in ["Link", "Replace", "Port"] {
                    let button = safari.webViews.links[way].firstMatch
                    guard button.exists else { continue }
                    button.tap()
                    let (text, after) = wait(["both over http \(way.lowercased())", "both over https \(way.lowercased())"], 20)
                    print("RESULT from the https page by \(way): \(text) after \(String(format: "%.1f", after)) s")
                    shot("from-https-\(way)")
                    open("http://both.skycheck.test/again")
                    _ = wait(["both over http again", "both over https again"], 20)
                }
            }
        }
        for turn in 1...2 {
            open("http://example-bucket.s3-website-us-east-1.amazonaws.com/\(turn)")
            let (text, after) = wait(["404 Not Found"], 60)
            print("RESULT link to Amazon, turn \(turn): \(text) after \(String(format: "%.1f", after)) s")
            shot("amazon-\(turn)")
            open("http://refuse.skycheck.test/between\(turn)")
            _ = wait(["refuse over http between\(turn)", "refuse over https between\(turn)"], 30)
        }
    }
}
