import Foundation

/// The app's provider list, manual onboarding choices and vision hints, read
/// from providers.json (src/freefall/providers.json; bundle.sh copies it into
/// the app's Resources). The built-in copy below is the fallback when the file
/// cannot be read, so a missing resource never leaves the app without models.
public struct ProviderCatalog: Decodable, Equatable, Sendable {
    public struct ProviderEntry: Codable, Equatable, Sendable {
        public var name: String
        public var vendor: String
        public var keyAccount: String?
        public var defaultModel: String
        public var keyHint: String

        enum CodingKeys: String, CodingKey {
            case name, vendor
            case keyAccount = "key_account"
            case defaultModel = "default_model"
            case keyHint = "key_hint"
        }

        public init(name: String, vendor: String, keyAccount: String?, defaultModel: String, keyHint: String) {
            self.name = name
            self.vendor = vendor
            self.keyAccount = keyAccount
            self.defaultModel = defaultModel
            self.keyHint = keyHint
        }
    }

    public struct ManualEntry: Codable, Equatable, Sendable {
        public var provider: String
        public var title: String

        public init(provider: String, title: String) {
            self.provider = provider
            self.title = title
        }
    }

    public var defaultProvider: String
    public var providers: [ProviderEntry]
    public var manualProviders: [ManualEntry]
    public var visionHints: [String]

    enum CodingKeys: String, CodingKey {
        case defaultProvider = "default_provider"
        case providers
        case manualProviders = "manual_providers"
        case visionHints = "vision_hints"
    }

    public init(defaultProvider: String, providers: [ProviderEntry], manualProviders: [ManualEntry], visionHints: [String]) {
        self.defaultProvider = defaultProvider
        self.providers = providers
        self.manualProviders = manualProviders
        self.visionHints = visionHints
    }

    /// Parses the file; nil when it is not the expected JSON or names no providers.
    public static func parse(_ data: Data) -> ProviderCatalog? {
        guard let catalog = try? JSONDecoder().decode(ProviderCatalog.self, from: data),
              !catalog.providers.isEmpty,
              catalog.providers.contains(where: { $0.name == catalog.defaultProvider })
        else { return nil }
        return catalog
    }

    /// Where the app finds the file: in its own Resources (bundle.sh copies
    /// it), else in the repo it was built from (`<root>/app/build/Freefall.app`).
    public static func candidates(resources: URL?, bundlePath: String) -> [URL] {
        var out: [URL] = []
        if let resources { out.append(resources.appendingPathComponent("providers.json")) }
        let root = BrainLaunch.rootNextTo(bundlePath: bundlePath)
        out.append(URL(fileURLWithPath: root).appendingPathComponent("src/freefall/providers.json"))
        return out
    }

    /// The first readable candidate, else the built-in copy below.
    public static func load(from urls: [URL]) -> ProviderCatalog {
        for url in urls {
            if let data = try? Data(contentsOf: url), let catalog = parse(data) { return catalog }
        }
        return .fallback
    }

    /// The app's catalog, read once.
    public static let shared = load(from: candidates(resources: Bundle.main.resourceURL, bundlePath: Bundle.main.bundlePath))

    /// The same values as src/freefall/providers.json, kept for when the
    /// resource cannot be read (tests, a stripped bundle).
    public static let fallback = ProviderCatalog(
        defaultProvider: "OpenRouter",
        providers: [
            ProviderEntry(name: "OpenRouter", vendor: "openrouter", keyAccount: "OPENROUTER_API_KEY",
                          defaultModel: "anthropic/claude-haiku-5.5",
                          keyHint: "One key for many models: openrouter.ai/keys"),
            ProviderEntry(name: "OpenAI", vendor: "openai", keyAccount: "OPENAI_API_KEY",
                          defaultModel: "gpt-6-luna", keyHint: "platform.openai.com/api-keys"),
            ProviderEntry(name: "Anthropic", vendor: "anthropic", keyAccount: "ANTHROPIC_API_KEY",
                          defaultModel: "claude-haiku-5-5", keyHint: "console.anthropic.com/settings/keys"),
            ProviderEntry(name: "Gemini", vendor: "gemini", keyAccount: "GEMINI_API_KEY",
                          defaultModel: "gemini-3.1-flash-lite", keyHint: "aistudio.google.com/apikey"),
            ProviderEntry(name: "DeepSeek", vendor: "deepseek", keyAccount: "DEEPSEEK_API_KEY",
                          defaultModel: "deepseek-flash", keyHint: "platform.deepseek.com/api_keys"),
            ProviderEntry(name: "Local", vendor: "ollama", keyAccount: nil,
                          defaultModel: "qwen3-vl:4b-instruct",
                          keyHint: "Runs on this Mac with Ollama, no key needed"),
            ProviderEntry(name: "ChatGPT plan", vendor: "chatgpt", keyAccount: nil,
                          defaultModel: "default",
                          keyHint: "Uses your own Codex CLI (codex login), no API key"),
            ProviderEntry(name: "Demo", vendor: "fake", keyAccount: nil,
                          defaultModel: "demo",
                          keyHint: "A scripted model for a first look: no key, no network"),
        ],
        manualProviders: [
            ManualEntry(provider: "OpenAI", title: "OpenAI"),
            ManualEntry(provider: "Anthropic", title: "Anthropic"),
            ManualEntry(provider: "Gemini", title: "Gemini"),
            ManualEntry(provider: "OpenRouter", title: "OpenRouter"),
            ManualEntry(provider: "DeepSeek", title: "DeepSeek"),
            ManualEntry(provider: "Local", title: "Ollama"),
        ],
        visionHints: ["qwen3-vl", "qwen2.5vl", "qwen3.5", "holo", "llava", "llama3.2-vision", "minicpm-v",
                      "moondream", "gemma3", "granite3.2-vision", "mistral-small3", "-vl", "vision"]
    )
}
