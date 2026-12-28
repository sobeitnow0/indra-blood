class Pdfblood < Formula
  desc "Read PDFs: Markdown with tables, text, words and tables"
  homepage "https://github.com/ohernandezdev/pdfblood"
  version "@VERSION@"
  license "MIT"

  on_macos do
    depends_on arch: :arm64
    depends_on macos: :sequoia
    on_arm do
      url "https://github.com/ohernandezdev/pdfblood/releases/download/v@VERSION@/pdfblood-macos-arm64.tar.gz"
      sha256 "@SHA256:pdfblood-macos-arm64.tar.gz@"
    end
  end

  on_linux do
    on_arm do
      url "https://github.com/ohernandezdev/pdfblood/releases/download/v@VERSION@/pdfblood-linux-arm64.tar.gz"
      sha256 "@SHA256:pdfblood-linux-arm64.tar.gz@"
    end
    on_intel do
      url "https://github.com/ohernandezdev/pdfblood/releases/download/v@VERSION@/pdfblood-linux-x64.tar.gz"
      sha256 "@SHA256:pdfblood-linux-x64.tar.gz@"
    end
  end

  def install
    bin.install "pdfblood"
  end

  test do
    assert_match version.to_s, shell_output("#{bin}/pdfblood --version")
    assert_match "invalid_pdf", pipe_output("#{bin}/pdfblood text --jsonl - 2>/dev/null", "no PDF", 4)
  end
end
