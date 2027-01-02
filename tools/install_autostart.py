"""Make Deepcut start by itself when you log in, so its library keeps growing.

python3 tools/install_autostart.py            turn it on
python3 tools/install_autostart.py --remove   turn it off
python3 tools/install_autostart.py --print    only show what would be written, and where
"""
import os, plistlib, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NAME = "local.deepcut"


def mac(python, home):
    logs = str(home / "Library/Logs/Deepcut.log")
    text = plistlib.dumps({"Label": NAME, "ProgramArguments": [python, str(ROOT / "server/server.py")], "WorkingDirectory": str(ROOT),
                           "RunAtLoad": True, "KeepAlive": {"SuccessfulExit": False}, "ThrottleInterval": 60, "ProcessType": "Background", "StandardOutPath": logs, "StandardErrorPath": logs}).decode()
    path, user = home / f"Library/LaunchAgents/{NAME}.plist", f"gui/{os.getuid() if hasattr(os, 'getuid') else 0}"
    return path, text, [["launchctl", "bootstrap", user, str(path)]], [["launchctl", "bootout", f"{user}/{NAME}"]]

def linux(python, home):
    def quoted(s): return '"' + s.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%").replace("$", "$$") + '"'
    text = f"""[Unit]
Description=Deepcut

[Service]
ExecStart={quoted(python)} {quoted(str(ROOT / "server/server.py"))}
Restart=on-failure
RestartSec=60

[Install]
WantedBy=default.target
"""
    path = Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config") / "systemd/user/deepcut.service"
    ctl = ["systemctl", "--user"]
    return path, text, [[*ctl, "daemon-reload"], [*ctl, "enable", "--now", "deepcut.service"]], [[*ctl, "disable", "--now", "deepcut.service"]]

def windows(python, home):
    def quoted(s): return '"' + s.replace("%", "%%") + '"'
    text = f'@echo off\nchcp 65001 >nul\nstart "Deepcut" /min {quoted(python)} {quoted(str(ROOT / "server" / "server.py"))}\n'
    folder = Path(os.environ.get("APPDATA") or home / "AppData/Roaming") / "Microsoft/Windows/Start Menu/Programs/Startup"
    return folder / "Deepcut.cmd", text, [], []

def plan(platform=sys.platform, python=sys.executable, home=None):
    """(file, its text, commands to turn it on, commands to turn it off)"""
    make = mac if platform == "darwin" else windows if platform == "win32" else linux
    return make(python, home or Path.home())


def run(commands):
    """True if all of them worked."""
    for command in commands:
        try: done = subprocess.run(command, capture_output=True, text=True)
        except OSError as e: return print(f"{command[0]} could not be started: {e.strerror}.", file=sys.stderr)
        if done.returncode: return print(f"{' '.join(command)} failed: {(done.stderr or done.stdout).strip()}", file=sys.stderr)
    return True

def main(args):
    if args not in ([], ["--remove"], ["--print"]): sys.exit(__doc__)
    path, text, on, off = plan()
    if args == ["--print"]:
        print(f"{path}\n\n{text}")
        for command in on: print("Then it runs:", " ".join(command))
        return
    if args == ["--remove"]:
        if not path.exists(): return print("Deepcut was not set to start at login.")
        run(off)
        path.unlink()
        return print("Deepcut no longer starts at login.")
    if path.exists(): run(off)                                      # so that a moved folder or a new Python is picked up
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, "utf8")
    if not run(on): sys.exit(f"The file {path} was written, but Deepcut could not be started now. Log out and in again to try it.")
    print("Deepcut now starts when you log in." + (" It is running now: http://127.0.0.1:8787" if on else ""))
    print(f"To undo this, run: python3 tools/install_autostart.py --remove\nThe file is {path}")

if __name__ == "__main__": main(sys.argv[1:])
