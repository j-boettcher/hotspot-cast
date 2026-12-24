import AppKit

/// Translates an English text into the user's language (see the *.lproj folders).
/// Languages without a translation get the English text.
func L(_ text: String, _ arguments: CVarArg...) -> String {
    let translated = Bundle.main.localizedString(forKey: text, value: text, table: nil)
    return arguments.isEmpty ? translated : String(format: translated, arguments: arguments)
}

/// Direction of the language in which the app is shown, for example right to left for Arabic.
let layoutDirection: NSUserInterfaceLayoutDirection = {
    let language = Locale.Language(identifier: Bundle.main.preferredLocalizations.first ?? "en")
    return language.characterDirection == .rightToLeft ? .rightToLeft : .leftToRight
}()
