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

    /// Touches a point of the phone's screen (402 by 874 points), without asking the app what is there.
    func at(_ app: XCUIApplication, _ x: Double, _ y: Double) {
        app.coordinate(withNormalizedOffset: CGVector(dx: x / 402, dy: y / 874)).tap()
    }

    /// Safari's own tips lie over the buttons of a phone that was never used.
    func closeTips() {
        for _ in 0..<3 {
            let close = safari.buttons["xmark.circle.fill"].firstMatch
            guard close.exists else { return }
            if close.isHittable { close.tap() } else { safari.otherElements["PopoverDismissRegion"].firstMatch.tap() }
            sleep(2)
        }
    }

    func testFromTheHomeScreen() throws {
        continueAfterFailure = false
        XCUIDevice.shared.system.open(URL(string: "http://webcheck.test/app.html")!)
        XCTAssertTrue(safari.wait(for: .runningForeground, timeout: 90))
        let page = safari.staticTexts["Made-up page"]
        for turn in 0..<6 where !page.waitForExistence(timeout: 15) {
            shot("waiting-\(turn)"); note("waiting-\(turn)", safari)
            for name in ["Continue", "Not Now", "Close", "OK"] where named(safari, name)?.isHittable == true { named(safari, name)!.tap(); sleep(2) }
            XCUIDevice.shared.system.open(URL(string: "http://webcheck.test/app.html")!)  // A phone that just started forgets the first one.
        }
        XCTAssertTrue(page.exists, "no page")
        sleep(14)
        shot("in-safari"); note("in-safari", safari)
        closeTips()
        if !tap(safari, "Share", "ShareButton", wait: 4) {
            let more = tap(safari, "MoreMenuButton", "More", wait: 6)
            if !more { at(safari, 344, 816) }
            sleep(3); shot("menu"); note("menu", safari)
            XCTAssertTrue(tap(safari, "Share", "ShareButton", "Share…"), "no Share")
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
        XCUIDevice.shared.press(.home)
        sleep(3)
        icon.press(forDuration: 0.1)
        sleep(15); shot("opened-again")
        at(home, 120, 600)  // the password box of the page
        sleep(8); shot("password-in-the-web-app")
        note("password-in-the-web-app", XCUIApplication(bundleIdentifier: "com.apple.webapp"))
    }

    /// What does Safari say when somebody types a password into a page that came over plain http?
    func testPasswordInSafari() throws {
        number = 50
        XCUIDevice.shared.system.open(URL(string: "http://webcheck.test/app.html")!)
        _ = safari.wait(for: .runningForeground, timeout: 60)
        sleep(20)
        at(safari, 365, 620)  // closes Safari's tip, if it is there
        sleep(3)
        at(safari, 120, 600)
        sleep(10); shot("password-in-safari")
    }
}
