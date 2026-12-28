# Releasing

One version goes out in six places, all made from one commit: GitHub, npm, PyPI, Homebrew, Scoop and winget.

## Each time

1. **Set the version** in `src/cli.blood`, `package.blood`, `npm/package.json`, `python/pdfblood/__init__.py` and the README. The scripts
   stop when they do not agree. Merge to `main` and push.
2. **On a Mac** with Apple silicon, from that commit: `scripts/package_mac.sh`. It builds the program, and installs and tries it in every
   way. On Windows: build `pdfblood.exe` from that commit. Bring both here, each with its `.commit` file.
3. **On Linux:**

   ```sh
   PDFBLOOD_DARWIN_ARM64=FILE PDFBLOOD_WINDOWS_X64=FILE scripts/package.sh
   scripts/package_test.sh                # clean Ubuntu, Debian, Alpine and Fedora; again with --arch arm64
   scripts/package_test_brew.sh           # Homebrew in its container
   scripts/publish.sh --dry-run           # checks the release and the accounts, and says what would go out
   scripts/publish.sh
   ```

4. **winget:** `wingetcreate submit build/release/winget` on Windows, or a pull request to `microsoft/winget-pkgs` that puts the
   three files in `manifests/o/ohernandezdev/pdfblood/VERSION/`. Microsoft tests and merges it, usually within days.
5. **Scoop:** put the file of `build/release/scoop` in `bucket/` of the bucket's repository.

### What `publish.sh` does

| Step | What goes out | What it asks | When it stops there |
|---|---|---|---|
| Checks | nothing | the version, typed once | nothing has happened |
| GitHub | the tag and the release, with all files; a draft until every checksum on GitHub is right | nothing | at most a draft, which nobody else sees |
| npm | the four packages with the programs, then `pdfblood` | the second factor, up to five times; npm's page offers not to ask again for some minutes | `npm install pdfblood` still gives the last version |
| PyPI | four wheels, then the source package | the API token | `pip` gives the new version where its wheel is out, and the last one elsewhere |
| Homebrew | the formula, as a commit in the tap | nothing | `brew` still gives the last version |

Run it again after a stop: it compares what is out with the files of the release, sends what is missing, and asks for no token when
nothing is. It never replaces anything, and it stops when somebody else's file is out under one of our names. A version that is out
on npm or PyPI cannot be replaced or used again, only followed by another.

The PyPI token is typed or pasted at twine's own prompt, which does not show it. It is in no file, argument, variable or log, and twine is
told to look into no settings and no keyring. Do not put it into a command or an environment variable instead.

## Once

| Place | What the owner has to do |
|---|---|
| GitHub | nothing: `gh` is logged in. Releases without files stay as they are; `install.sh` works from the first one with files |
| npm | nothing new: the four packages `pdfblood-linux-x64`, `pdfblood-linux-arm64`, `pdfblood-darwin-arm64` and `@ohernandezdev/pdfblood-win32-x64` are made by the first `npm publish`. The one for Windows is in the owner's scope, because npm refused `pdfblood-win32-x64` as spam. Each of the five publications asks for the second factor; npm's page offers to not ask again for some minutes |
| PyPI | an account with a second factor, and an API token for the whole account for the first upload; after that, one for the project `pdfblood` alone |
| Homebrew | nothing: the tap `ohernandezdev/homebrew-tap` exists |
| Scoop | a public repository `ohernandezdev/scoop-bucket` with a folder `bucket/` |
| winget | a GitHub account, and Microsoft's contributor agreement, which a bot asks for in the first pull request |

## Tests that need Windows

`scripts/package_test_windows.sh` tests with a stand-in what can be tested on Linux. With the real program, on a clean Windows 10
or 11 without administrator rights:

1. `scripts/package_test_inside.ps1` against `scripts/package_server.py` (its first lines say how), in Windows PowerShell 5.1 and
   in PowerShell 7: installs, updates, refuses changed archives, removes. Then once more while a `pdfblood` is running: the
   update has to fail with a message and leave the old one.
2. The line that `install.ps1` prints for PATH, and `pdfblood --version` in a new terminal.
3. `pip install pdfblood` from the same server, then `python python\tests\test_pdfblood.py`, `python -m pdfblood --version`, and
   `pip uninstall`; `uvx pdfblood --version`.
4. `npm install -g pdfblood` from the same server, in cmd and in PowerShell: a file name with blanks and accents, the exit
   status of a file that does not exist (3), Ctrl+C during a long run, and `npm uninstall -g pdfblood`.
5. `scoop install .\pdfblood.json`, `winget validate` and `winget install --manifest build\release\winget`, once the release is out.
6. What SmartScreen and Defender say of a program that is not signed, downloaded with a browser and with `install.ps1`.
