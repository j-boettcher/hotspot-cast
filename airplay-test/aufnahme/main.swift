import AppKit

signal(SIGPIPE, SIG_IGN)
let app = NSApplication.shared
let imTerminal = CommandLine.arguments.count > 1 && CommandLine.arguments[1].hasPrefix("/")
let delegate: NSApplicationDelegate = imTerminal ? AufnahmeApp() : Menueleiste()
app.delegate = delegate
app.setActivationPolicy(.accessory)
app.run()
