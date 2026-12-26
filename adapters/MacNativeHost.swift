// Minimal isolated macOS NSTextView host for opt-in mac-native-500 evaluation.
// Build: swiftc -O MacNativeHost.swift -framework Cocoa -o MacNativeHost
// Purpose: Provides a clean focused text field with zero distractions so
// mac_native_harness.py can inject physical CGEvent keycodes into Apple's
// native macOS Pinyin IME and read back committed text via stdout/AXUIElement.

import Cocoa

private func jsonTextPayload(_ text: String) -> String {
    if let data = try? JSONSerialization.data(withJSONObject: ["text": text], options: []),
       let s = String(data: data, encoding: .utf8) {
        return s
    }
    return "{\"text\":\"\"}"
}

final class BenchTextView: NSTextView {
    override func insertText(_ string: Any, replacementRange: NSRange) {
        super.insertText(string, replacementRange: replacementRange)
        fputs("COMMIT:\(jsonTextPayload(self.string))\n", stdout)
        fflush(stdout)
    }
}

final class AppDelegate: NSObject, NSApplicationDelegate {
    var window: NSWindow!
    var textView: BenchTextView!

    func applicationDidFinishLaunching(_ notification: Notification) {
        let rect = NSRect(x: 120, y: 120, width: 640, height: 180)
        window = NSWindow(
            contentRect: rect,
            styleMask: [.titled, .closable],
            backing: .buffered,
            defer: false
        )
        window.title = "ime-bench macOS Native IME Sandbox"
        textView = BenchTextView(frame: rect)
        textView.font = NSFont.systemFont(ofSize: 18)
        textView.isAutomaticQuoteSubstitutionEnabled = false
        textView.isAutomaticDashSubstitutionEnabled = false
        textView.isAutomaticSpellingCorrectionEnabled = false
        window.contentView = textView
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        window.makeFirstResponder(textView)
        fputs("READY\n", stdout)
        fflush(stdout)
        startControlLoop()
    }

    private func startControlLoop() {
        DispatchQueue.global(qos: .userInteractive).async { [weak self] in
            while let line = readLine(strippingNewline: true) {
                guard let self = self else { break }
                guard let data = line.data(using: .utf8),
                      let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
                      let cmd = obj["cmd"] as? String else {
                    continue
                }
                let seq = obj["seq"] as? Int ?? 0
                if cmd == "reset" {
                    let ctx = obj["context"] as? String ?? ""
                    DispatchQueue.main.sync {
                        self.textView.unmarkText()
                        self.textView.string = ctx
                        let endPos = (ctx as NSString).length
                        self.textView.setSelectedRange(NSRange(location: endPos, length: 0))
                        fputs("RESET_OK:\(seq)\n", stdout)
                        fflush(stdout)
                    }
                } else if cmd == "sync" {
                    DispatchQueue.main.sync {
                        let payload = jsonTextPayload(self.textView.string)
                        fputs("SYNC:\(seq):\(payload)\n", stdout)
                        fflush(stdout)
                    }
                } else if cmd == "quit" {
                    DispatchQueue.main.async {
                        NSApp.terminate(nil)
                    }
                    return
                }
            }
            DispatchQueue.main.async {
                NSApp.terminate(nil)
            }
        }
    }
}
let app = NSApplication.shared
app.setActivationPolicy(.regular)
let delegate = AppDelegate()
app.delegate = delegate
app.run()
