# Security policy

dos-win-mcp lets an AI agent see and drive a Windows desktop and run Python as the signed-in user, so report security problems privately first.

## Reporting a vulnerability

**Please do not open a public issue.** Use GitHub's private vulnerability reporting:

1. Open the repository's **Security** tab and choose **Report a vulnerability**
   (`https://github.com/jedbjorn/dos-win-mcp/security/advisories/new`).
2. Describe what you found, how to reproduce it, the version or commit, the Windows version, and what an attacker gains.

GitHub keeps the report private between you and the maintainers until an advisory is published.

Supported versions: the latest release and `main`. There are no backports to older versions.

## Trust boundary

dos-win-mcp trusts the machine, the Windows account that runs it, and every program that can connect to its port on `127.0.0.1`. It does not try to protect you from them. The agent acts with your Windows permissions, and dos-win-mcp does not limit what it does on your desktop.

These are known and documented, and are not vulnerabilities on their own:

- `/mcp` has no authentication. Any program on the machine, including one run by another signed-in user, and anyone who can open a tunnel to the port, can drive the desktop and run Python as you through it.
- A web page served from `http://localhost`, `http://127.0.0.1` or `http://[::1]` on any port of the machine can call `/mcp`.
- `execute_script` runs any Python the agent sends, with your Windows permissions.
- A service whose task was registered from an elevated prompt runs with administrator rights the Python in `%LOCALAPPDATA%\Programs\dos-win-mcp`, which any program you run can change.
- Another program can take port 8765 before the service starts.
- An agent can be misled by what it reads on the screen and do something you did not intend.

In scope, for example:

- Reaching `/mcp` or the control interface from another machine without a tunnel or relay you set up, or from a web page served from any other origin.
- Using the control interface without its token, or reading the token as another Windows user.
- Activity summaries or the control interface showing text an agent typed, keys, script code, script arguments or screenshots.
- The installer, the uninstaller, the scheduled task or the app gaining rights or changing files beyond what [Installing](docs/install.md) describes, or running code from a folder another user can write to.
- A signed release file whose signature or `SHA256SUMS.txt` entry does not match what the release workflow built.

The [safety model](README.md#safety-model) in the README explains how to run dos-win-mcp safely: keep the port on loopback, use SSH to reach it from another machine, and register the service from a normal prompt unless you need it to drive elevated windows.
