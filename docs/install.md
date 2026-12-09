# Install dos-win-mcp on Windows

`dos-win-mcp-setup.exe` installs dos-win-mcp for the Windows account that runs it. It needs no administrator rights and no Python on the machine: it brings its own Python with every dependency, and in user mode a tray app.

| Where | What |
| --- | --- |
| `%LOCALAPPDATA%\Programs\dos-win-mcp` | The app: `python\` (private Python and the package), `tray\` (the tray app), `bin\dos-win-mcp.cmd` |
| `%LOCALAPPDATA%\dos-win-mcp` | Logs, settings, recordings, `install.json` and the app's update downloads (`updates\`). Kept across upgrades and, unless you choose otherwise, uninstalls; `updates\` goes at every uninstall |
| Task Scheduler | The service, `dos-win-mcp-<your SID>-8765`, which runs in your desktop session |

Download `dos-win-mcp-setup.exe` from the project's GitHub releases. A release's installer, its uninstaller and its tray app are signed by **AnJ Arch-Tech LLC** (Explorer: right-click the file > **Properties** > **Digital Signatures**), and the release's `SHA256SUMS.txt` lists the installer's SHA-256 (`Get-FileHash .\dos-win-mcp-setup.exe`). Builds from pull requests are unsigned.

Installing from a pip install with `pip install .` (see the [quick start](../README.md#quick-start)) remains supported. Use one or the other on a machine.

## Choose a mode

| | User | Quiet |
| --- | --- | --- |
| For | People at the machine | Test VMs and other unattended machines |
| Service at sign-in | Your choice: "Start the service when I sign in" | Always |
| Service started at the end of setup | Yes | Yes, if you are signed in to the desktop; otherwise at the next sign-in |
| Tray app | Opens when setup finishes; your choice: "Show the tray icon when I sign in" | Not started, not added to sign-in |
| Start menu shortcut | `dos-win-mcp`, which opens the tray app | None |
| `dos-win-mcp` command on your PATH | Your choice, on by default | Always |

If you do not start the service at sign-in, start it from the tray app or with `dos-win-mcp service start`.

## Install interactively

Run `dos-win-mcp-setup.exe`, choose **User** or **Quiet**, and in user mode tick the options you want. When setup finishes in user mode it opens dos-win-mcp, where you can connect your agents.

## Install silently

These are the command lines for scripted installs, such as VM provisioning. Run them as the account that will use dos-win-mcp; setup installs for that account only.

```bat
:: Quiet mode: the service starts at every sign-in, no windows.
dos-win-mcp-setup.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /MODE=quiet

:: User mode with every option.
dos-win-mcp-setup.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /MODE=user /TASKS="autostart,trayicon,path"

:: User mode with no options: no start at sign-in, no tray at sign-in, not on PATH.
dos-win-mcp-setup.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /MODE=user /TASKS=
```

The user-mode options are `autostart` (start the service when I sign in), `trayicon` (show the tray icon when I sign in) and `path` (add the command to my PATH). `/TASKS=` sets the whole list; quiet mode ignores it. A silent install never opens the tray app; with `trayicon` it appears at the next sign-in.

Add `/LOG="C:\path\setup.log"` to keep a log. Without it, setup logs to `%TEMP%\Setup Log <date> #<n>.txt`.

Wait for setup to finish before you read its exit code. `cmd.exe` does not wait for it on its own, so use `start /wait` in a batch file, or PowerShell:

```powershell
$p = Start-Process .\dos-win-mcp-setup.exe -Wait -PassThru -ArgumentList '/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART','/MODE=quiet'
$p.ExitCode
```

| Exit code | Meaning |
| --- | --- |
| 0 | Installed, and the service is set up |
| 9 | Installed, but a service or agent step failed. The log lines that start with `ERROR:` say which |
| 7 | Nothing changed: dos-win-mcp is still running from the install folder. Quit the agents that use it and run setup again |
| Other | [Inno Setup's exit codes](https://jrsoftware.org/ishelp/index.php?topic=setupexitcodes) |

Two more switches are for testing: `/PORT=<n>` runs the service on another port (default 8765), and `/DIR="<folder>"` installs somewhere other than `%LOCALAPPDATA%\Programs\dos-win-mcp`. Setup refuses a `/DIR` folder that has files in it but no dos-win-mcp install, because uninstall deletes the install folder.

## Upgrade

In user mode the app checks for a newer release, and **Update** on its **Settings** page downloads, checks and runs the newer setup for you. [Updates](updates.md) describes when it checks, what it verifies and what it sends.

To upgrade by hand, run the newer `dos-win-mcp-setup.exe`, interactively or with the same silent command line. Setup closes the tray app, stops the service, replaces the files and starts the service again. It keeps your mode, options and port unless you pass `/MODE` or `/TASKS`.

An agent that is connected to dos-win-mcp keeps a copy of its Python open, so setup cannot replace the files. Setup then stops with a message (exit code 7) and changes nothing: quit Claude, ChatGPT or the other agent and run setup again.

OpenCode needs nothing from you. Its background server keeps dos-win-mcp open after the OpenCode window is closed, so setup takes dos-win-mcp out of OpenCode's settings itself (`dos-win-mcp clients suspend`), waits up to 30 seconds for OpenCode to close it, replaces the files, and puts the entry back as it was (`dos-win-mcp clients resume`): in the same file, with any keys and comments you added to it. OpenCode starts dos-win-mcp again by itself. If setup stops or is cancelled, the entry goes back too; if setup's own Python is gone by then, the next run of setup puts it back, and so does Connect for OpenCode, before it does anything else. If dos-win-mcp is still open after the wait, setup stops with exit code 7, as for the other agents. Its message says that OpenCode has not closed it only when a process OpenCode started is what remains; with another agent connected as well, quit that agent. On a computer whose OpenCode settings do not name dos-win-mcp, both commands do nothing.

An install from before dos-win-mcp supported OpenCode cannot take the entry out. If you added dos-win-mcp to OpenCode by hand there, whether the entry starts the install's Python, `bin\dos-win-mcp.cmd` or `dos-win-mcp` from your PATH, and OpenCode has it open, setup stops with exit code 7 and names the file: remove the `dos-win-mcp` server from it, run setup again, then run `dos-win-mcp clients connect opencode-desktop`.

A newer install takes out only the entry it manages: the server named `dos-win-mcp` that starts a Python with `-m dos_win_mcp attach`, or the `dos-win-mcp attach` command. A server you added under another name, or one that starts `bin\dos-win-mcp.cmd`, stays where it is. If OpenCode has that one open, setup stops with exit code 7 and names the file here too: remove that server and run setup again.

### From dos-win-mcp 0.2.0

Version 0.2.0 was installed with pip into `%LOCALAPPDATA%\dos-win-mcp\venv`, and its service ran that venv's Python. Installing this setup over it leaves one service, which runs from the new install folder: setup runs `dos-win-mcp service restart`, which stops the 0.2.0 service and points its scheduled task at the new Python, then checks which Python the task runs. Claude Desktop, Claude Code, the ChatGPT app or Codex CLI, and OpenCode configurations that started the venv's `dos-win-mcp.exe attach` are connected to the new install; setup reports any it could not change, and you can connect those from the app's **Agents** page or with `dos-win-mcp clients connect <id>`.

If the 0.2.0 task was registered from an elevated prompt (an administrator's SSH session is elevated), only an elevated command can change it. An interactive setup then asks once for administrator rights, and changes nothing if they are given for another account. A silent setup that is not elevated cannot ask: it leaves 0.2.0 running as it was, does not change the agents, and exits with code 9. Run the silent install from an elevated prompt or an administrator's SSH session, or run `dos-win-mcp service restart` once from an elevated prompt afterwards.

A service registered from an elevated prompt runs with administrator rights, and it runs Python code from your profile (`%LOCALAPPDATA%\Programs\dos-win-mcp`), which any program you run can change. Register it from a normal prompt unless you need it to drive elevated windows.

After the move, nothing starts 0.2.0's code again:

- Setup puts `%LOCALAPPDATA%\Programs\dos-win-mcp\bin` first on your PATH and takes the venv's `Scripts` folder off it, so `dos-win-mcp` runs the new install. New SSH sessions and newly started programs see the new PATH.
- The venv's own commands start the new install. Setup replaces the venv's `dos_win_mcp\server.py` with a short file that runs the new install's Python with the same arguments, and keeps the original beside it as `server.py.0.2.0`. A remote command or an agent setting that still names `...\dos-win-mcp\venv\Scripts\dos-win-mcp.exe attach` therefore keeps working, and a 0.2.0 command can no longer re-register the service for the venv.

Keep the venv while anything names a file in it. You can change such a command to `dos-win-mcp attach`, or to `%LOCALAPPDATA%\Programs\dos-win-mcp\bin\dos-win-mcp.cmd attach`, and then delete `%LOCALAPPDATA%\dos-win-mcp\venv`. Uninstalling dos-win-mcp puts the venv's original file back, and its PATH entry if setup took it off. Uninstall also removes the service's scheduled task, so 0.2.0 does not start at sign-in. The venv's `dos-win-mcp.exe attach` registers a task again when it finds no service, as 0.2.0 always did, without a logon trigger.

## Uninstall

Open **Settings > Apps**, choose **dos-win-mcp** and **Uninstall**. To uninstall silently:

```bat
"%LOCALAPPDATA%\Programs\dos-win-mcp\unins000.exe" /VERYSILENT /SUPPRESSMSGBOXES /NORESTART
```

Uninstall closes the tray app, stops the service, removes its scheduled task, removes the agent registrations that dos-win-mcp made, removes the tray's sign-in entry, the PATH entry and the Start menu shortcut, and deletes the install folder and the app's update downloads in `%LOCALAPPDATA%\dos-win-mcp\updates`. It takes dos-win-mcp out of OpenCode's settings first and waits for OpenCode to close it, as an upgrade does. If another agent still has dos-win-mcp open, it asks you to quit the agent and retry. If you cancel there, or answer No when it asks whether to remove dos-win-mcp, the service starts again if it was running and OpenCode's entry goes back. If an agent's settings could not be cleaned up, it says so, and `%LOCALAPPDATA%\dos-win-mcp-uninstall.log` lists what to fix.

A task registered from an elevated prompt can only be deleted by an elevated command. An interactive uninstall then asks once for administrator rights, and deletes nothing if they are given for another account. A silent uninstall that is not elevated cannot ask: it leaves the task and reports it. Run the silent uninstall from an elevated prompt or an administrator's SSH session, or run `dos-win-mcp service remove` from an elevated prompt first.

It then asks whether to delete `%LOCALAPPDATA%\dos-win-mcp` with your logs, settings and recordings. The default is **No**. A silent uninstall never deletes it.
