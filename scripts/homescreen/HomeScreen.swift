import XCTest

/// Opens a page that came over plain http in the simulated iPhone's Safari, adds it to the Home Screen the way a person
/// does, and opens it from there. The page itself tells the server on this Mac what it sees.
final class HomeScreen: XCTestCase {
    let safari = XCUIApplication(bundleIdentifier: "com.apple.mobilesafari")
    let home = XCUIApplication(bundleIdentifier: "com.apple.springboard")
    var number = 0

    func shot(_ name: String) {
        number += 1
        guard let folder = ProcessInfo.processInfo.environment["SHOTS"] else { return }
        try? XCUIScreen.main.screenshot().pngRepresentation.write(to: URL(fileURLWithPath: "\(folder)/\(number)-\(name).png"))
    }

    func note(_ name: String, _ app: XCUIApplication) {
        guard let folder = ProcessInfo.processInfo.environment["SHOTS"] else { return }
        try? app.debugDescription.write(toFile: "\(folder)/\(number)-\(name).txt", atomically: true, encoding: .utf8)
    }

    func named(_ app: XCUIApplication, _ names: String...) -> XCUIElement? {
        for name in names {
            for kind in [app.buttons, app.cells, app.staticTexts, app.otherElements, app.images] {
                let found = kind.matching(NSPredicate(format: "label ==[c] %@ OR identifier ==[c] %@", name, name)).firstMatch
                if found.exists { return found }
            }
        }
        return nil
    }

    func tap(_ app: XCUIApplication, _ names: String..., wait: Double = 12) -> Bool {
        let end = Date().addingTimeInterval(wait)
        while Date() < end {
            for name in names {
                if let found = named(app, name), found.isHittable { found.tap(); return true }
            }
            usleep(500_000)
        }
        return false
    }

    func testFromTheHomeScreen() throws {
        continueAfterFailure = false
        XCUIDevice.shared.system.open(URL(string: "http://webcheck.test/app.html")!)
        XCTAssertTrue(safari.wait(for: .runningForeground, timeout: 90))
        let page = safari.staticTexts["Made-up page"]
        for turn in 0..<6 where !page.waitForExistence(timeout: 15) {
            shot("waiting-\(turn)"); note("waiting-\(turn)", safari)
            for name in ["Continue", "Not Now", "Close", "OK"] where named(safari, name)?.isHittable == true { named(safari, name)!.tap(); sleep(2) }
        }
        sleep(14)
        shot("in-safari"); note("in-safari", safari)
        if !tap(safari, "Share", "ShareButton", wait: 4) {
            XCTAssertTrue(tap(safari, "More", "MoreMenuButton", "PageFormatMenuButton", "Page Menu"), "no menu")
            sleep(2); shot("menu"); note("menu", safari)
            XCTAssertTrue(tap(safari, "Share", "ShareButton"), "no Share")
        }
        sleep(4); shot("share"); note("share", safari)
        var found = tap(safari, "Add to Home Screen", wait: 3)
        for _ in 0..<4 where !found {
            _ = tap(safari, "View More", "More", wait: 1)
            safari.swipeUp()
            sleep(1)
            found = tap(safari, "Add to Home Screen", wait: 3)
        }
        shot("after-the-list"); note("after-the-list", safari)
        XCTAssertTrue(found, "no Add to Home Screen")
        sleep(4); shot("add"); note("add", safari)
        XCTAssertTrue(tap(safari, "Add"), "no Add")
        sleep(4)
        XCUIDevice.shared.press(.home)
        sleep(3); shot("home"); note("home", home)
        var icon = home.icons["Webcheck"]
        for _ in 0..<3 where !(icon.exists && icon.isHittable) { home.swipeLeft(); sleep(2); icon = home.icons["Webcheck"] }
        XCTAssertTrue(icon.exists, "no icon")
        icon.tap()
        sleep(15); shot("from-the-home-screen")
        note("from-the-home-screen", XCUIApplication(bundleIdentifier: "com.apple.webapp"))
    }
}
