# Homebrew cask template, filled at release: the Release workflow sets `version`
# and `sha256` (the SHA-256 of Alberuni-macOS.dmg as listed in SHA256SUMS) and
# attaches the filled alberuni.rb to the release. The zero placeholder below
# never matches a real download, so an unfilled cask fails closed.
cask "alberuni" do
  version "0.0.0"
  sha256 "0000000000000000000000000000000000000000000000000000000000000000"

  url "https://github.com/Azaucifer/alberuni/releases/download/v#{version}/Alberuni-macOS.dmg",
      verified: "github.com/Azaucifer/alberuni/"
  name "Alberuni"
  desc "Open-source voice and screen agent that clicks and types in your apps"
  homepage "https://github.com/Azaucifer/alberuni"

  livecheck do
    url :url
    strategy :github_latest
  end

  depends_on arch: :arm64
  depends_on macos: ">= :sonoma"

  app "Alberuni.app"

  zap trash: [
    "~/.config/freefall",
    "~/.config/alberuni",
    "~/.freefall",
    "~/.alberuni",
    "~/Library/Application Support/Freefall",
    "~/Library/Application Support/Alberuni",
    "~/Library/Logs/Freefall",
    "~/Library/Logs/Alberuni",
    "~/Library/Preferences/ai.alberuni.app.plist",
  ]

  caveats <<~EOS
    Alberuni is not notarized yet. The first time you open it, macOS blocks it:
    open System Settings > Privacy & Security and click Open Anyway.
  EOS
end
