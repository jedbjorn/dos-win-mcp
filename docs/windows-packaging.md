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

The installer and its contents and requirements lists are written to `dist\`.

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

## Continuous integration

`.github/workflows/windows-installer.yml` builds on a GitHub-hosted `windows-latest` runner for every pull request and every `v*` tag. It installs the newest uv and Inno Setup 6.x, stages, packs, checks that the build is unsigned, installs and uninstalls it in quiet mode, and uploads `dist\` (installer, contents, requirements, `SHA256SUMS`) as the `dos-win-mcp-setup` artifact. It publishes nothing. Until `tray/` exists it builds without the tray app and says so; until the package has a `dos_win_mcp/__main__.py`, the install check accepts setup's exit code 9.

### Turn on signing

Signing follows Render-it: Azure Artifact Signing through GitHub OIDC, only for `v*` tags, only in the `signing` environment. The steps are in `.github/workflows/_windows-installer.yml` and do nothing until the owner does the following in GitHub and Azure.

1. Create the environment **signing** in the repository (**Settings > Environments**). Under deployment branches and tags, allow only tags matching `v*`. Add required reviewers if a person should approve each signing run.
2. In Microsoft Entra ID, on the identity that signs Render-it (or a new app registration), add a federated credential: issuer `https://token.actions.githubusercontent.com`, subject `repo:jedbjorn/dos-win-mcp:environment:signing`, audience `api://AzureADTokenExchange`.
3. Give that identity the **Artifact Signing Certificate Profile Signer** role on the Artifact Signing account or certificate profile, if it does not have it already.
4. Add these variables, in the repository or in the `signing` environment, with the same values as Render-it if you use the same account and profile:
   - `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID`: the identity from step 2;
   - `SIGNING_ENDPOINT`: the account's regional endpoint, such as `https://eus.codesigning.azure.net/`;
   - `SIGNING_ACCOUNT`: the Artifact Signing account name;
   - `SIGNING_PROFILE`: the certificate profile name.
5. Add the repository variable `WINDOWS_SIGNING` with the value `enabled`. From then on a `v*` tag runs the signed job; pull requests stay unsigned and get no OIDC token.
6. `verify-signatures.ps1` expects the signer **AnJ Arch-Tech LLC**, as Render-it does. If the certificate profile names someone else, pass `-Signer` in the workflow's "Verify signatures" step.

If the repository limits which actions may run, allow `actions/checkout`, `actions/setup-dotnet`, `actions/upload-artifact`, `azure/login` and `Azure/artifact-signing-action`. The workflow takes the latest release within each action's major version.
