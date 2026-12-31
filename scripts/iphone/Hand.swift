import XCTest

/// The hand of the walk: touches the phone the way a finger does, when the script on the Mac asks for it.
/// They talk through files in the folder HAND of the Mac: `<n>.task` says what to do, `<n>.done` what came of it.
final class Hand: XCTestCase {
    let desk = ProcessInfo.processInfo.environment["HAND"] ?? "/tmp/hand"
    let home = XCUIApplication(bundleIdentifier: "com.apple.springboard")

    func testHand() throws {
        continueAfterFailure = true
        var turn = 0
        try? Data("{}".utf8).write(to: URL(fileURLWithPath: "\(desk)/ready"))
        while true {
            guard let data = FileManager.default.contents(atPath: "\(desk)/\(turn).task"),
                  let task = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] else { usleep(20_000); continue }
            let what = task["do"] as? String ?? ""
            if what == "end" { return }
            let began = Date()
            var answer = perform(what, task)
            answer["ms"] = Int(Date().timeIntervalSince(began) * 1000)
            try JSONSerialization.data(withJSONObject: answer).write(to: URL(fileURLWithPath: "\(desk)/\(turn).done"), options: .atomic)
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
        switch what {
        case "touch":
            spot("x", "y").press(forDuration: number("seconds", 0.06))
        case "slide":
            spot("x", "y").press(forDuration: 0.03, thenDragTo: spot("toX", "toY"), withVelocity: XCUIGestureVelocity(rawValue: number("speed", 900)),
                                 thenHoldForDuration: number("rest"))
        case "type":
            // XCTest fails the whole test when nothing has the keyboard, so ask first.
            let field = app.descendants(matching: .any).matching(NSPredicate(format: "hasKeyboardFocus == true")).firstMatch
            guard field.waitForExistence(timeout: number("wait", 6)) else {
                return ["ok": false, "why": "no field has the keyboard", "state": app.state.rawValue, "keys": app.keyboards.firstMatch.exists]
            }
            field.typeText(task["text"] as? String ?? "")
        case "press":
            // A button of the phone itself or of an app, by what it is called. The first name that is there counts.
            let names = task["names"] as? [String] ?? [], end = Date().addingTimeInterval(number("wait", 8))
            repeat {
                for name in names {
                    let found = app.descendants(matching: .any).matching(NSPredicate(format: "label ==[c] %@ OR identifier ==[c] %@", name, name))
                    for one in found.allElementsBoundByIndex.prefix(6) where one.isHittable {
                        if task["look"] as? Bool != true { one.tap() }
                        return ["ok": true, "name": name]
                    }
                }
                usleep(300_000)
            } while Date() < end
            return ["ok": false, "why": "none of \(names.joined(separator: ", "))", "state": app.state.rawValue]
        case "read":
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
