"""Archive 0 A.D. matches and update Neo's policy in the background."""

import argparse
import codecs
import csv
import logging
import os
import shutil
import subprocess
import sys
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

from destiny_paths import data_paths, neo_policy_path
from export_observations import ObservationLog, export_match
from train_neo import prepare_policy, update_policy


class MatchArchive:
    def __init__(self, log_path, matches_dir, policy_path):
        self.log_path = log_path
        self.matches_dir = matches_dir
        self.policy_path = policy_path
        self.policy_needs_update = True
        self.reset_log()

    def reset_log(self):
        self.log = ObservationLog()
        self.decoder = codecs.getincrementaldecoder("utf-8-sig")()
        self.offset = 0
        self.tail = b""
        self.ordinal = 0

    def archive_matches(self, log_finished):
        while self.log.matches:
            records = self.log.matches[0]
            if records[-1]["type"] != "end" and len(self.log.matches) == 1 and not log_finished:
                break

            self.matches_dir.mkdir(parents=True, exist_ok=True)
            path, metadata = export_match(records, self.ordinal, self.matches_dir)
            self.log.matches.pop(0)
            self.ordinal += 1
            self.policy_needs_update |= metadata.get("neo_transition_count", 0) > 0
            logging.info("Archived %s (%s)", path.name, metadata["status"])

    def read_log(self):
        try:
            stream = self.log_path.open("rb")
        except FileNotFoundError:
            self.archive_matches(log_finished=True)
            self.reset_log()
            return

        with stream:
            # 0 A.D. truncates this file on launch. Check bytes already read in case
            # the new log has grown past the old position between polls.
            stream.seek(self.offset - len(self.tail))
            if stream.read(len(self.tail)) != self.tail:
                self.archive_matches(log_finished=True)
                self.reset_log()
            stream.seek(self.offset)
            chunk = stream.read()

        self.offset += len(chunk)
        self.tail = (self.tail + chunk)[-256:]
        if chunk:
            self.log.feed(self.decoder.decode(chunk))
        self.archive_matches(log_finished=self.log.engine_exited)

    def sync(self):
        self.read_log()
        if self.policy_needs_update:
            result = update_policy(self.matches_dir, self.policy_path)
            if result is not None:
                logging.info("Updated opponent Q-tables (%d opponents, %d states, %d training windows)",
                             result.opponents, result.states, result.windows)
                if result.unattributed:
                    logging.info("Skipped %d historical windows with no opponent identity", result.unattributed)
            self.policy_needs_update = False


def install_dir():
    return Path(os.environ["LOCALAPPDATA"]) / "Destiny" / "AutoExport"


RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "DestinyAutoExport"


def watch(folder):
    import msvcrt

    with (folder / "watch.lock").open("a+b") as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            return  # An existing watcher already handles this log.

        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", handlers=[
            RotatingFileHandler(folder / "status.log", maxBytes=250_000, backupCount=1, encoding="utf-8"),
        ])
        log_path, user_data = data_paths()
        archive = MatchArchive(log_path, user_data / "destiny-data" / "matches", neo_policy_path(user_data))
        logging.info("Watching %s", log_path)
        previous_error = None
        while (folder / "enabled").is_file():
            try:
                archive.sync()
                previous_error = None
            except (OSError, csv.Error, KeyError, TypeError, ValueError) as error:
                message = str(error)
                if message != previous_error:
                    logging.error("Automatic export or training failed: %s", message)
                previous_error = message
            time.sleep(1)
        logging.info("Automatic export stopped")


def wait_for_watcher(folder):
    import msvcrt

    deadline = time.monotonic() + 10
    with (folder / "watch.lock").open("a+b") as lock:
        while True:
            lock.seek(0)
            try:
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                return
            except OSError:
                if time.monotonic() >= deadline:
                    raise OSError("The existing watcher is still stopping. Try setup again shortly.")
                time.sleep(0.2)


def enable(folder):
    import winreg

    pythonw = Path(sys.executable).with_name("pythonw.exe")
    if not pythonw.is_file():
        raise OSError("This Python installation is missing pythonw.exe.")

    folder.mkdir(parents=True, exist_ok=True)
    (folder / "enabled").unlink(missing_ok=True)
    wait_for_watcher(folder)
    source = Path(__file__).resolve().parent
    if source != folder.resolve():
        for name in ("watch_0ad.py", "destiny_paths.py", "export_observations.py", "train_neo.py"):
            shutil.copy2(source / name, folder / name)

    _, user_data = data_paths()
    prepared = prepare_policy(user_data / "destiny-data" / "matches", neo_policy_path(user_data))
    command = [str(pythonw), str(folder / "watch_0ad.py")]
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
        winreg.SetValueEx(key, RUN_NAME, 0, winreg.REG_SZ, subprocess.list2cmdline(command))
    (folder / "enabled").touch()
    subprocess.Popen(command, cwd=folder)
    print("Destiny automatic export is enabled for this Windows account.")
    if prepared is not None:
        print(f"Prepared opponent Q-tables ({prepared.opponents} opponents, {prepared.states} states, "
              f"{prepared.windows} training windows).")
    print(f"Status log: {folder / 'status.log'}")


def disable(folder):
    import winreg

    (folder / "enabled").unlink(missing_ok=True)
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, RUN_NAME)
    except FileNotFoundError:
        pass
    print("Destiny automatic export is disabled for this Windows account.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--enable", action="store_true")
    actions.add_argument("--disable", action="store_true")
    args = parser.parse_args()
    if os.name != "nt":
        parser.exit(1, "Destiny automatic startup is available on Windows.\n")

    folder = install_dir()
    try:
        if args.enable:
            enable(folder)
        elif args.disable:
            disable(folder)
        elif (folder / "enabled").is_file():
            watch(folder)
    except (OSError, csv.Error, KeyError, TypeError, ValueError) as error:
        parser.exit(1, f"Destiny automatic export failed: {error}\n")


if __name__ == "__main__":
    main()
