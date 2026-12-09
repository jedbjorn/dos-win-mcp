# Build the Windows installer

`packaging/windows/` builds `dist\dos-win-mcp-setup.exe` from a checkout. [Installing](install.md) describes what it does on a machine.

| File | Purpose |
| --- | --- |
| `build.py` | Stages the private Python, the package and the tray app, and compiles the installer. Runs on Windows and Linux |
| `build.ps1` | Runs `build.py` on Windows |
| `setup.iss` | The Inno Setup script |
| `dos-win-mcp.cmd` | The command that setup puts on the PATH |
| `verify-signatures.ps1` | Checks the signatures on what we sign, or that a build is unsigned |
| `smoke-install.ps1` | Installs silently into its own folder on port 18765, checks, uninstalls and checks again |

## What a build resolves

Nothing in the build names a version of Python, a dependency or a tool. Each build:

- takes the newest final CPython 3.x for which uv has a Windows x64 download and every dependency in `pyproject.toml` has a Windows wheel, and locks those dependencies with hashes (`dist\dos-win-mcp-setup-requirements.txt`). The ranges in `pyproject.toml` decide what can change;
- downloads that Python with `uv python install`, which checks it against uv's published SHA-256, and installs the locked wheels with `--require-hashes`, then the package itself;
- compiles every module to bytecode, because the app runs with `-B` and would otherwise compile them at each start;
- publishes the tray app self-contained for win-x64, if the checkout has `tray/`;
- lists every component with its licence in `dist\dos-win-mcp-setup-contents.txt`.

`build.py --python 3.13` limits the choice to one Python minor.

## Build on Windows

You need uv, the .NET SDK for the tray app, and Inno Setup 6. To fetch the newest Inno Setup 6.x into a folder, checked against GitHub's digest and its Authenticode signature:

```powershell
./packaging/windows/build.ps1 -Phase fetch-inno -Dest C:\dwm\inno
$env:DWM_ISCC = 'C:\dwm\inno\ISCC.exe'
./packaging/windows/build.ps1                 # or -SkipTray while tray/ does not exist
```

The installer, its contents and requirements lists, and the package wheel it carries are written to `dist\`.

## Build on Linux

The same script runs on Linux, with Inno Setup's compiler under Wine. uv fetches the Windows Python and Windows wheels; the tray app needs the .NET SDK, which can publish for Windows from Linux. Use a Wine prefix of its own:

```sh
export WINEPREFIX=$HOME/.cache/dwm-wine
uv run --no-project --python '>=3.11' packaging/windows/build.py fetch-inno --dest "$WINEPREFIX/inno"
export DWM_ISCC="$WINEPREFIX/inno/ISCC.exe"
uv run --no-project --python '>=3.11' packaging/windows/build.py build    # add --skip-tray without tray/
```

On Linux `fetch-inno` checks the download against GitHub's SHA-256 digest only; there is no Authenticode check. Packing the same stage twice gives a byte-identical installer.

## Phases, for signing

`build` stages into a temporary folder and packs. To sign, run the phases one by one and sign between them, in this order:

```powershell
./packaging/windows/build.ps1 -Phase stage -Stage C:\dwm\stage
#   sign C:\dwm\stage\tray\dos-win-mcp-tray.exe and C:\dwm\stage\tray\DosWinMcp*.dll
./packaging/windows/build.ps1 -Phase uninstaller -Stage C:\dwm\stage
#   sign the one C:\dwm\stage\uninstaller\uninst-*.e32 (copy it to an .exe name for the signing tool and back)
./packaging/windows/build.ps1 -Phase pack -Stage C:\dwm\stage -SignedUninstaller
#   sign dist\dos-win-mcp-setup.exe
./packaging/windows/verify-signatures.ps1 -Installer dist\dos-win-mcp-setup.exe -Stage C:\dwm\stage
```

Inno Setup embeds the uninstaller it wrote in the `uninstaller` phase only if the compiler and inputs are the same, so pack from the same stage with the same compiler. The private Python's own files are not ours and are not signed.

## The app's updates

The tray app updates dos-win-mcp itself ([Updates](updates.md) is the user's view). The code is in `tray/src/DosWinMcp.Tray.Core/Updates/` (the decisions, tested on Linux) and `tray/src/DosWinMcp.Tray/Updates/` (HTTP, Authenticode and processes).

**The updater is a copy of the tray.** Setup closes `dos-win-mcp-tray.exe` when it runs from `{app}\tray`, and refuses to install while files in the install folder are in use, so the running tray cannot run setup and wait for it. On **Update** the tray copies its own folder to `%LOCALAPPDATA%\dos-win-mcp\updates\updater\`, renames `dos-win-mcp-tray.exe` to `dos-win-mcp-updater.exe`, starts it with `--apply <verified setup> --wait-pid <tray pid>` and quits. `--apply` is honoured only by that exe in that folder. The updater waits for the tray to exit, holds the tray's single-instance mutex while setup runs (a tray started meanwhile exits at once), re-checks the setup's SHA-256 and signature, runs `dos-win-mcp-setup.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /LOG="<updates\logs\...>"`, writes `updates\result.json`, releases the mutex and starts `<app>\tray\dos-win-mcp-tray.exe` from `install.json`. The copy carries the release's signatures, so nothing extra is signed. Its lines in `tray.log` start with `updater:`.

`updates\result.json` is what the next tray shows once and then deletes:

```json
{ "version": "0.4.1", "outcome": "Installed", "exitCode": 0,
  "log": "C:\\Users\\me\\AppData\\Local\\dos-win-mcp\\updates\\logs\\setup-0.4.1-20261209-091402.log",
  "problem": null, "atUtc": "2026-12-09T09:14:40+00:00" }
```

`outcome` is `Installed` (exit 0), `Partial` (9), `FilesInUse` (7), `Failed` (any other exit code), `Refused` (the updater would not run the setup; `problem` says why, such as `HashMismatch` or `WrongSigner`), `UpdaterFailed` or `TimedOut` (setup ran over 30 minutes). A result that is damaged, more than a day old or more than five minutes in the future is ignored.

Setup's `[UninstallDelete]` removes `%LOCALAPPDATA%\dos-win-mcp\updates`, also when the person keeps the rest of the folder. Setup never touches `updates\` during an install, so the updater's own folder is safe while it runs setup.

### Test updates without GitHub

An **unsigned** tray, such as a pull request's build, reads the environment variable `DOS_WIN_MCP_UPDATE_BASE`. Set to a base URL (`http://` or `https://`, no query), it replaces `github.com`, `api.github.com` and the download hosts: every request goes to that origin and under that path, and redirects are followed only within it. A signed tray ignores the variable and logs `DOS_WIN_MCP_UPDATE_BASE is set but ignored: this tray is signed`. The tray logs the source it uses on its first check (`update source: ...`). While the variable is set, honoured or not, the tray keeps its update state in `tray-updates-test.json` instead of `tray-updates.json`, so a version the fake announced is never taken for GitHub's once the variable is gone.

The fake must answer, for a release `v<version>`:

| Request | Answer |
| --- | --- |
| `HEAD <base>/jedbjorn/dos-win-mcp/releases/latest` | `302` with `Location: <base>/jedbjorn/dos-win-mcp/releases/tag/v<version>` (to `.../releases` for "no release") |
| `GET <base>/jedbjorn/dos-win-mcp/releases/download/v<version>/SHA256SUMS.txt` | The release's `SHA256SUMS.txt` |
| `GET <base>/repos/jedbjorn/dos-win-mcp/releases/tags/v<version>` | `{"tag_name": "v<version>", "draft": false, "prerelease": false, "assets": [{"name": "dos-win-mcp-setup.exe", "digest": "sha256:<hex>"}]}` |
| `GET <base>/jedbjorn/dos-win-mcp/releases/download/v<version>/dos-win-mcp-setup.exe` | The installer, or a redirect to the same origin |

`scripts/fake_release_server.py` answers exactly these from a folder that holds `dos-win-mcp-setup.exe` and `SHA256SUMS.txt`, with the standard library only, so the Python that setup installs can run it. Its base has no path:

```powershell
& "$env:LOCALAPPDATA\Programs\dos-win-mcp\python\python.exe" fake_release_server.py --dir C:\qa\dist --version 0.4.1 --port 8780
```

`--digest sha256:<other hex>` reports a wrong digest, to see the tray refuse the release; `--no-release` answers as a repository with no release.

To test an update you need an installed, unsigned build and a newer unsigned installer:

1. Install a pull request's `dos-win-mcp-setup` artifact in user mode. Its version is the one in `pyproject.toml`.
2. Build a second installer with a higher `version` in `pyproject.toml`: on a throwaway branch, change the version and open a draft pull request for its artifact, or run `build.py build` locally with the change. Put its `dos-win-mcp-setup.exe` and `SHA256SUMS.txt` in the fake's folder and start the fake with that version. `SHA256SUMS.txt` from the artifact lists the installer and the wheel; one for the installer alone works too (`<sha256>  dos-win-mcp-setup.exe`, lower-case hex, two spaces, LF).
3. Set the variable for your account, so that every tray sees it: the one at sign-in (the Run value), the one setup starts and the one the updater starts. `setx DOS_WIN_MCP_UPDATE_BASE http://127.0.0.1:8780` writes it to `HKCU\Environment`; sign out and in so that Explorer, and everything it starts, has it. Remove it afterwards with `reg delete HKCU\Environment /v DOS_WIN_MCP_UPDATE_BASE /f`.
4. Open the app, click **Check now** on **Settings**, then **Update**.

Look at `%LOCALAPPDATA%\dos-win-mcp\tray.log` (the tray's and the updater's lines), `tray-updates-test.json`, `updates\cache\<version>\verified.json`, `updates\logs\setup-*.log` and `updates\result.json` (gone once the new tray has read it). The schedule cannot be shortened: the first automatic check comes 2 to 10 minutes after the tray starts.

## Continuous integration and releases

`.github/workflows/windows-installer.yml` builds on a GitHub-hosted `windows-latest` runner. The reusable `_windows-installer.yml` stages the build; its `sign` input says whether to pack it there unsigned or hand it to `_windows-signing.yml`, which holds the signing jobs. Only the tag run calls `_windows-signing.yml`, so a pull request's run never references a job that asks for an OIDC token.

**Every run** first runs the tests on `ubuntu-latest`: `pytest` and the tray's `dotnet test`. Nothing builds if they fail.

**Pull requests** build unsigned. The job installs the newest uv and Inno Setup 6.x, stages, packs, checks that the installer, the staged uninstaller and the tray files are unsigned, installs and uninstalls in quiet mode, writes `SHA256SUMS.txt` and prints it, and uploads `dist\` as the `dos-win-mcp-setup` artifact. A failed upload, such as when the account's artifact storage is full, is a warning rather than a failure. A tag run needs its artifacts to pass the build between jobs, so there a failed upload fails the run. The quiet install also checks that the service's task runs the installed Python with a logon trigger and that the service answers, and that uninstall removes the task. It publishes nothing and gets no OIDC token.

**A pushed `v*` tag** is the only signing run: `sign` is `true` only when the event is a push of a `refs/tags/v*` ref. Branch pushes do not trigger the workflow, and there is no manual trigger. A tag push runs:

1. **Check the tag.** The tag must be `v<version>` or `v<version>-rc.<n>`, where `<version>` is the `version` in `pyproject.toml`, and must point to a commit on `main`. A `-rc.<n>` tag makes a pre-release, and its tray reports `<version>-rc.<n>` (the stage step passes the tag to `build.py` as `DWM_RELEASE_TAG`), so the tray's update check counts it as older than `<version>`.
2. **Build** (`build`, no OIDC permission): install uv, .NET 10 and Inno Setup, stage, and write the Inno Setup uninstaller with a probe compile. The stage and the compiler are passed on as artifacts.
3. **Sign** in two short jobs that run in the `signing` environment with `id-token: write` and do nothing but download, log in, sign and check: `sign-parts` signs the tray's own `dos-win-mcp-tray.exe`, `dos-win-mcp-tray.dll` and `DosWinMcp*.dll` and the uninstaller; `pack` (no OIDC permission) packs the installer from the stage with those signed files; `sign-installer` signs `dos-win-mcp-setup.exe`. Each signing job logs in with `azure/login` (`AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID`), and `Azure/artifact-signing-action` signs with `SIGNING_ENDPOINT`, `SIGNING_ACCOUNT` and `SIGNING_PROFILE`, a SHA-256 file digest, an RFC 3161 timestamp from `http://timestamp.acs.microsoft.com` (SHA-256) and the description "Designs/OS", as the sister apps do. The .NET runtime, Python and the third-party wheels are not ours and are not signed.
   **Verify** (`verify`, no OIDC permission): `verify-signatures.ps1` requires the installer, the staged uninstaller and every tray file above to be Valid, signed by AnJ Arch-Tech LLC, timestamped, SHA-256 and "Designs/OS". The quiet install then checks the installed `unins000.exe` and tray files the same way.
4. **Checksums** (in `verify`). `SHA256SUMS.txt` is computed from the final signed bytes of `dos-win-mcp-setup.exe` and the wheel `dos_win_mcp-<version>-py3-none-any.whl` that the installer carries. `dist\` is uploaded as the `dos-win-mcp-setup-signed` artifact.
5. **Publish.** Only if every step above passed, the release job downloads that artifact, checks that `SHA256SUMS.txt` lists exactly the installer and the wheel and that both hashes match, and creates the tag's GitHub release with those three files. Its notes come from `docs/releases/v<version>.md` if that file exists, otherwise GitHub generates them.

A failed tag run publishes nothing. Delete the tag, fix, and push it again.

### Signing setup

Already configured in GitHub and Azure; nothing in this repository holds a secret.

- The repository environment **signing** admits deployments from tags matching `v*` only.
- Its environment variables (not secrets, and not repository variables) are `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID`, `SIGNING_ENDPOINT`, `SIGNING_ACCOUNT` and `SIGNING_PROFILE`.
- The shared signing app registration in Entra has a federated credential for this repository's subject in the immutable-subject format, `repo:<owner>@<owner id>/<repository>@<repository id>:environment:signing`. `gh api repos/<owner>/<repository>/actions/oidc/customization/sub` prints the prefix; it changes if the repository is recreated, and the credential must then be updated. Only a job in the `signing` environment can get a token for it, so pull requests and branches cannot sign.
- The certificate names **AnJ Arch-Tech LLC**, which `verify-signatures.ps1` and `smoke-install.ps1` expect. Pass `-Signer` to both if that changes.

If login fails with AADSTS70021 ("no matching federated identity record"), the job is not in the `signing` environment, the run is not from a `v*` tag, or the repository's OIDC subject format changed.

If the repository limits which actions may run, allow `actions/checkout`, `actions/setup-python`, `actions/setup-dotnet`, `actions/upload-artifact`, `actions/download-artifact`, `azure/login` and `Azure/artifact-signing-action`. The workflow takes the latest release within each action's major version.
