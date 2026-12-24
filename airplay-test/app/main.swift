import AppKit

signal(SIGPIPE, SIG_IGN)
let app = NSApplication.shared
let startedFromTerminal = CommandLine.arguments.count > 1 && CommandLine.arguments[1].hasPrefix("/")
let delegate: NSApplicationDelegate = startedFromTerminal ? CaptureApp() : MenuBar()
app.delegate = delegate
app.setActivationPolicy(.accessory)
app.run()
