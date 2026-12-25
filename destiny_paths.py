"""Locate the 0 A.D. log, user data, and installed Neo policy."""

import os
from pathlib import Path


def data_paths():
    portable_root = os.environ.get("DESTINY_PORTABLE_ROOT")
    if portable_root:
        binaries = Path(portable_root) / "binaries"
        return binaries / "logs" / "mainlog.html", binaries / "data"

    if os.name == "nt":
        import winreg

        try:
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders",
            ) as key:
                documents = Path(os.path.expandvars(winreg.QueryValueEx(key, "Personal")[0]))
        except OSError:
            documents = Path.home() / "Documents"

        local_app_data = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
        return local_app_data / "0ad" / "logs" / "mainlog.html", documents / "My Games" / "0ad"

    config = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    data = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    state = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local" / "state"))
    current_log = state / "0ad" / "log" / "mainlog.html"
    old_log = config / "0ad" / "logs" / "mainlog.html"
    logs = [path for path in (current_log, old_log) if path.is_file()]
    return max(logs, key=lambda path: path.stat().st_mtime, default=current_log), data / "0ad"


def neo_policy_path(user_data):
    return user_data / "mods/petra-observable/simulation/data/neo_policy.json"
