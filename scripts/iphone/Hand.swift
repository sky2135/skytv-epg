import XCTest

/// The hand of the walk: touches the phone the way a finger does, when the script on the Mac asks for it.
/// They talk through files in the folder HAND of the Mac: `<n>.task` says what to do, `<n>.done` what came of it.
final class Hand: XCTestCase {
    let desk = ProcessInfo.processInfo.environment["HAND"] ?? "/tmp/hand"
    let home = XCUIApplication(bundleIdentifier: "com.apple.springboard")

    func testHand() throws {
        continueAfterFailure = true
        let there = { (name: String) in FileManager.default.fileExists(atPath: "\(self.desk)/\(name)") }
        func write(_ name: String, _ answer: [String: Any]) throws {
            try JSONSerialization.data(withJSONObject: answer).write(to: URL(fileURLWithPath: "\(desk)/\(name)"), options: .atomic)
        }
        // Apple's tools end the test when an app goes away at the wrong moment. The Mac then starts it again, and it goes on here.
        var turn = 0
        while there("\(turn).done") { turn += 1 }
        if there("\(turn).begun") { try write("\(turn).done", ["ok": false, "why": "the hand fell"]); turn += 1 }
        try write("ready", [:])
        while true {
            guard let data = FileManager.default.contents(atPath: "\(desk)/\(turn).task"),
                  let task = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] else { usleep(20_000); continue }
            let what = task["do"] as? String ?? ""
            if what == "end" { return }
            try write("\(turn).begun", [:])
            let began = Date()
            var answer = perform(what, task)
            answer["ms"] = Int(Date().timeIntervalSince(began) * 1000)
            try write("\(turn).done", answer)
            turn += 1
        }
    }

    func perform(_ what: String, _ task: [String: Any]) -> [String: Any] {
        func number(_ key: String, _ other: Double = 0) -> Double { (task[key] as? NSNumber)?.doubleValue ?? other }
        // Counted from the corner of the whole screen, so it reaches whatever app is in front.
        func spot(_ x: String, _ y: String) -> XCUICoordinate {
            home.coordinate(withNormalizedOffset: .zero).withOffset(CGVector(dx: number(x), dy: number(y)))
        }
        let app = XCUIApplication(bundleIdentifier: task["app"] as? String ?? "com.apple.springboard")
        // Whoever asks an app that has just left the screen brings the test down.
        let gone = app.state != .runningForeground
        switch what {
        case "touch":
            if number("seconds") > 0.1 { spot("x", "y").press(forDuration: number("seconds")) } else { spot("x", "y").tap() }
        case "slide":
            spot("x", "y").press(forDuration: 0.03, thenDragTo: spot("toX", "toY"), withVelocity: XCUIGestureVelocity(rawValue: number("speed", 900)),
                                 thenHoldForDuration: number("rest"))
        case "type":
            // XCTest fails the whole test when nothing has the keyboard, so ask first.
            let field = app.descendants(matching: .any).matching(NSPredicate(format: "hasKeyboardFocus == true")).firstMatch
            guard !gone, field.waitForExistence(timeout: number("wait", 6)) else {
                return ["ok": false, "why": gone ? "not in front" : "no field has the keyboard", "state": app.state.rawValue]
            }
            field.typeText(task["text"] as? String ?? "")
        case "press":
            // A button of the phone itself or of an app, by what it is called. The first name that is there counts.
            // To look for it, what stands in a web page counts too. To press it, it doesn't: ours says "Share" as well.
            let names = task["names"] as? [String] ?? [], look = task["look"] as? Bool == true, end = Date().addingTimeInterval(number("wait", 8))
            repeat {
                guard app.state == .runningForeground else { usleep(200_000); continue }
                for name in names {
                    let called = NSPredicate(format: "label ==[c] %@ OR identifier ==[c] %@", name, name)
                    var page: [CGRect]?
                    for one in app.descendants(matching: .any).matching(called).allElementsBoundByIndex.prefix(8) where one.isHittable && one.isEnabled {
                        if !look && one.elementType == .staticText {
                            if page == nil { page = app.webViews.descendants(matching: .any).matching(called).allElementsBoundByIndex.map { $0.frame } }
                            if page!.contains(one.frame) { continue }
                        }
                        if !look { one.tap() }
                        return ["ok": true, "name": name]
                    }
                }
                usleep(300_000)
            } while Date() < end
            return ["ok": false, "why": "none of \(names.joined(separator: ", "))", "state": app.state.rawValue]
        case "read":
            if gone { return ["ok": false, "why": "not in front", "state": app.state.rawValue] }
            try? app.debugDescription.write(toFile: task["file"] as? String ?? "\(desk)/read.txt", atomically: true, encoding: .utf8)
            return ["ok": true, "state": app.state.rawValue]
        case "home":
            XCUIDevice.shared.press(.home)
        case "turn":
            XCUIDevice.shared.orientation = ["left": .landscapeLeft, "right": .landscapeRight][task["to"] as? String ?? ""] ?? .portrait
        default:
            return ["ok": false, "why": "unknown: \(what)"]
        }
        return ["ok": true]
    }
}
