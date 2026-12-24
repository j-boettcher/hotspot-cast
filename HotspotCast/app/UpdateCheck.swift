// Asks GitHub once a day whether there is a newer version. Nothing is downloaded or installed.
import Foundation

final class UpdateCheck {
    static let page = URL(string: "https://github.com/j-boettcher/hotspot-cast/releases/latest")!
    private static let source = URL(string: "https://api.github.com/repos/j-boettcher/hotspot-cast/releases/latest")!
    private static let interval: TimeInterval = 24 * 3600

    private let current: String
    private let defaults: UserDefaults
    private var timer: Timer?
    private var isChecking = false

    init(current: String, defaults: UserDefaults = .standard) {
        self.current = current
        self.defaults = defaults
    }

    var isEnabled: Bool {
        get { defaults.object(forKey: "checkForUpdates") as? Bool ?? true }
        set {
            defaults.set(newValue, forKey: "checkForUpdates")
            if newValue { check() }
        }
    }

    /// Version number, if a newer one is known
    var newerVersion: String? {
        guard isEnabled, let latest = defaults.string(forKey: "latestVersion"),
              Self.isNewer(latest, than: current) else { return nil }
        return latest
    }

    func start() {
        check()
        timer = Timer.scheduledTimer(withTimeInterval: 3600, repeats: true) { [weak self] _ in self?.check() }
    }

    /// Does nothing if the last successful check was less than a day ago. Errors are ignored until the next time.
    func check(completion: (() -> Void)? = nil) {
        let last = defaults.object(forKey: "lastUpdateCheck") as? Date ?? .distantPast
        guard isEnabled, !isChecking, abs(last.timeIntervalSinceNow) > Self.interval else { completion?(); return }
        isChecking = true
        let request = URLRequest(url: Self.source, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 20)
        URLSession(configuration: .ephemeral).dataTask(with: request) { data, response, _ in
            let version = (response as? HTTPURLResponse)?.statusCode == 200 ? data.flatMap(Self.version) : nil
            DispatchQueue.main.async {
                self.isChecking = false
                if let version {
                    self.defaults.set(version, forKey: "latestVersion")
                    self.defaults.set(Date(), forKey: "lastUpdateCheck")
                }
                completion?()
            }
        }.resume()
    }

    /// The version number from GitHub's answer, for example 0.9 from the tag v0.9
    static func version(from data: Data) -> String? {
        guard let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let tag = json["tag_name"] as? String else { return nil }
        let version = tag.hasPrefix("v") ? String(tag.dropFirst()) : tag
        return version.range(of: #"^\d{1,4}(\.\d{1,4}){0,3}$"#, options: .regularExpression) == nil ? nil : version
    }

    static func isNewer(_ version: String, than other: String) -> Bool {
        let parts = [version, other].map { $0.split(separator: ".").map { Int($0) ?? 0 } }
        let length = max(parts[0].count, parts[1].count)
        let padded = parts.map { $0 + Array(repeating: 0, count: length - $0.count) }
        return padded[1].lexicographicallyPrecedes(padded[0])
    }
}
