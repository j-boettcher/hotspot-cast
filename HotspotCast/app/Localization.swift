import Foundation

/// Translates an English text into the user's language (see de.lproj/Localizable.strings).
/// Languages without a translation get the English text.
func L(_ text: String, _ arguments: CVarArg...) -> String {
    let translated = Bundle.main.localizedString(forKey: text, value: text, table: nil)
    return arguments.isEmpty ? translated : String(format: translated, arguments: arguments)
}
