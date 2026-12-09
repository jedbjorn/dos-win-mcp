# Updates

The dos-win-mcp app checks GitHub for a newer release, tells you when there is one, and installs it when you click **Update**. It installs nothing on its own.

## When it checks

With **Check for updates automatically** on, which is the default, the app checks once a few minutes after it starts (a random delay of 2 to 10 minutes), then every 24 hours. If a check falls due while the PC sleeps, it runs a few minutes after the PC wakes. **Check now** on the **Settings** page and **Check for updates** in the icon's menu check at once, whatever the setting.

Turn the setting off on the **Settings** page, in the **Updates** panel. With it off, the app contacts nothing until you click **Check now** or **Check for updates**.

The app considers full releases only. Pre-releases (`v0.5.0-rc.1`) are never offered. An app installed from a pre-release reports its version as `0.5.0-rc.1` and counts as older than `0.5.0`, so it is offered that release once it is published.

A check that fails, for example with no network, writes one line to the app's log and shows "Couldn't check" with the reason in the **Updates** panel. It opens no dialog and shows no notification. The app tries again at the next check. **Up to date** appears only when the most recent check succeeded within the last day. The app remembers a failed check when it starts again.

## What it tells you

When a check finds a version newer than the app, Windows shows one notification, "dos-win-mcp 0.4.1 is available". Each version is announced once. Click the notification to open the **Settings** page at the **Updates** panel. The **Status** page also shows a line with a link to it.

The **Updates** panel shows the installed version, the latest release, when the last successful check ran, **Check now**, and **Update to 0.4.1** when there is a newer release.

## Install an update

**Update** is offered when setup installed dos-win-mcp in user mode and the app runs from that install. Any other copy, such as a pip install or a development build, shows a link to the release page instead.

Before you click **Update**, quit the agents that use dos-win-mcp. While an agent has dos-win-mcp open, setup cannot replace its files. The panel names the connected agents to quit; OpenCode is not among them, because setup takes dos-win-mcp out of OpenCode's settings and puts it back itself, as described in [Upgrade](install.md#upgrade). If agents are still connected when you click **Update**, the app asks first, and you can update anyway.

**Update** then:

1. downloads `SHA256SUMS.txt` and `dos-win-mcp-setup.exe` from the release on GitHub;
2. checks the installer's SHA-256 against the line in `SHA256SUMS.txt` and against the SHA-256 digest GitHub records for the uploaded file, which must all agree;
3. checks the installer's signature. A release of the app is signed by **AnJ Arch-Tech LLC**, and then the installer must be validly signed by AnJ Arch-Tech LLC. An unsigned app, such as a build from a pull request, also accepts an unsigned installer, but never one with a broken signature or another signer;
4. closes the app and runs the installer silently, with the options, mode and port you installed with.

If a check fails, the app deletes the download, runs nothing and says why in the panel.

When setup has finished, the app opens again on the **Updates** panel with the result:

| Result | Meaning |
| --- | --- |
| Updated | Setup installed the new version |
| Installed, but a step failed | Setup installed the new version, but a service or agent step failed. The panel names setup's log; its lines that start with `ERROR:` say which step |
| Not updated: its files were in use | Something still had dos-win-mcp's files open, so setup changed nothing. Usually that is an agent: quit the agents and click **Update** again. The panel names setup's log, which says what held the files |
| Not updated | Setup stopped with another exit code, or the installer was refused when it was about to run. The panel gives the reason and the log |
| Setup didn't finish within 30 minutes | The updater stopped waiting and left setup running. The panel names setup's log; check the installed version in Windows **Settings > Apps** |

The result is shown in the panel until the app quits. If the app was started at sign-in with no window, a notification tells you instead, and clicking it opens the panel. To update by hand instead, run the newer `dos-win-mcp-setup.exe` as described in [Upgrade](install.md#upgrade).

## What it sends

A check is one request to `https://github.com/jedbjorn/dos-win-mcp/releases/latest`. Its User-Agent is `dos-win-mcp-tray`; it carries no version, no user or machine name and no identifier. The app keeps no cookies and sends no credentials to GitHub. It uses the Windows proxy settings, and your Windows sign-in only when the proxy asks for it.

An update adds one request to `https://api.github.com/repos/jedbjorn/dos-win-mcp/releases/tags/<tag>` for the digest, and downloads the two files from the release. To allow updates through a firewall or proxy, allow HTTPS to these hosts:

| Host | Used for |
| --- | --- |
| `github.com` | The check, and the start of each download |
| `api.github.com` | The installer's digest, when you click **Update** |
| `objects.githubusercontent.com` | The downloads, where GitHub redirects them |
| `release-assets.githubusercontent.com` | The downloads, where GitHub redirects them |

The app follows a download's redirect only to the last two hosts, and makes no other request. To check the installer's signature it asks Windows, which may fetch a root certificate it does not have yet from Windows Update, as it does when you open a signed file.

## Files

Everything is under `%LOCALAPPDATA%\dos-win-mcp`:

| Path | What |
| --- | --- |
| `tray.json` | The setting, `"check_for_updates": true` or `false` |
| `tray-updates.json` | The last successful check, the latest version it found, the version last announced, and the last failed check with its reason |
| `updates\cache\<version>\` | The downloaded installer and `verified.json`, its recorded SHA-256 |
| `updates\updater\` | A copy of the app that runs setup while the app's own files are replaced |
| `updates\logs\setup-<version>-<time>.log` | Setup's log for each update |
| `updates\result.json` | The updater's result, until the app that starts next has read it |
| `tray.log` | The app's log: checks, downloads, refusals and the updater's lines |

The app removes the updater copy, the installers of versions that are not newer than itself, and all but the newest five setup logs two minutes after it starts. Uninstalling dos-win-mcp removes the `updates` folder, also when you keep the rest of `%LOCALAPPDATA%\dos-win-mcp`.
