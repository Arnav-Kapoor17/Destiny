"""Run a local batch of Neo Training matches and update the opponent's Q-table."""

import argparse
import csv
import json
import math
import os
import random
import re
import shutil
import signal
import subprocess
import tempfile
import time
from pathlib import Path

from destiny_paths import data_paths, neo_policy_path
from export_observations import export_match, read_observation_log
from train_neo import prepare_policy, update_policy


OPPONENTS = {"petra": "Petra", "petra-observable": "Petra Observable"}
MAPS = {"magadha": "magadha_2p", "acropolis-bay": "acropolis_bay_2p"}


def find_game():
    if os.name == "nt":
        for variable in ("ProgramW6432", "ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
            base = os.environ.get(variable)
            if not base:
                continue
            directory = Path(base) / "Programs" if variable == "LOCALAPPDATA" else Path(base)
            installed = sorted(directory.glob("0 A.D.*/binaries/system/pyrogenesis.exe"))
            if installed:
                return installed[0]
        executable = shutil.which("pyrogenesis.exe")
        if executable:
            return Path(executable)

        from tkinter import Tk, filedialog

        window = Tk()
        window.withdraw()
        try:
            selected = filedialog.askopenfilename(
                parent=window, title="Select the 0 A.D. game executable (pyrogenesis.exe)",
                initialdir=os.environ.get("ProgramFiles"), filetypes=[("0 A.D.", "pyrogenesis.exe")],
            )
        finally:
            window.destroy()
        return Path(selected) if selected else None

    executable = shutil.which("0ad") or shutil.which("pyrogenesis")
    return Path(executable) if executable else None


def game_arguments(game, opponent, map_name, seed, ai_seed):
    arguments = [
        str(game), "-mod=public", "-mod=petra-observable", "-unique-logs",
        f"-autostart=skirmishes/{map_name}", "-autostart-player=-1", "-autostart-nonvisual",
        "-autostart-visibility=hidden", "-autostart-disable-replay", "-autostart-victory=conquest",
        "-autostart-ai=1:neo-training", f"-autostart-ai=2:{opponent}",
        "-autostart-aidiff=1:3", "-autostart-aidiff=2:3",
        "-autostart-civ=1:random", "-autostart-civ=2:random",
        f"-autostart-seed={seed}", f"-autostart-aiseed={ai_seed}",
    ]
    if os.environ.get("DESTINY_PORTABLE_ROOT"):
        arguments.append("-writableRoot")
    return arguments


def game_log(logs_dir, console_path, pid, started):
    for path in sorted(logs_dir.glob(f"mainlog_*_{pid}.html"), reverse=True):
        match = re.fullmatch(r"mainlog_(\d+)_\d+\.html", path.name)
        if match and int(match[1]) >= started:
            return path

    # Launchers on some platforms spawn the actual engine in a separate process.
    with console_path.open(encoding="utf-8", errors="replace") as console:
        for line in console:
            match = re.fullmatch(r"FILES\| Main log written to '(.*)'\s*", line)
            if not match:
                continue
            path = Path(match[1])
            if (path.parent.resolve() == logs_dir.resolve() and
                    re.fullmatch(r"mainlog_(\d+)_\d+\.html", path.name) and path.is_file()):
                return path
    return None


def signal_game(game, force=False):
    try:
        if os.name != "nt":
            os.killpg(game.pid, signal.SIGKILL if force else signal.SIGTERM)
        elif force:
            game.kill()
        else:
            game.terminate()
    except ProcessLookupError:
        pass


def run_match(arguments, logs_dir, console_path, timeout):
    flags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
    started = int(time.time())
    interrupted = None
    with console_path.open("wb") as console:
        with subprocess.Popen(arguments, cwd=Path(arguments[0]).parent, stdin=subprocess.DEVNULL,
                              stdout=console, stderr=subprocess.STDOUT, creationflags=flags,
                              start_new_session=os.name != "nt") as game:
            try:
                game.wait(timeout=timeout)
            except (KeyboardInterrupt, subprocess.TimeoutExpired) as error:
                interrupted = "stopped" if isinstance(error, KeyboardInterrupt) else "timed out"
                signal_game(game)
                try:
                    game.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    signal_game(game, force=True)
                    game.wait()
    return game_log(logs_dir, console_path, game.pid, started), game.returncode, interrupted


def log_matches(log, opponent):
    matches = read_observation_log(log).matches
    expected = {1: "neo-training", 2: opponent}
    if any({slot["id"]: slot["ai"] for slot in match[0]["players"]} != expected for match in matches):
        raise ValueError("The log did not contain the expected Neo Training matchup")
    return matches


def run_batch(game, opponent, map_name, count, timeout, standard_log, user_data):
    mod_path = user_data / "mods/petra-observable/mod.json"
    try:
        version = tuple(map(int, json.loads(mod_path.read_text(encoding="utf-8-sig"))["version"].split(".")))
    except FileNotFoundError as error:
        raise ValueError("Install the Petra Observable mod from Destiny 0.2.6 or later first") from error
    if version < (0, 2, 6):
        raise ValueError("Update the Petra Observable mod to Destiny 0.2.6 or later first")

    archive_root = user_data / "destiny-data"
    matches_dir = archive_root / "matches"
    batch_dir = archive_root / "batches"
    matches_dir.mkdir(parents=True, exist_ok=True)
    batch_dir.mkdir(parents=True, exist_ok=True)
    console_dir = Path(tempfile.mkdtemp(prefix="neo-", dir=batch_dir))
    output = neo_policy_path(user_data)
    prepare_policy(matches_dir, output)
    rng = random.SystemRandom()
    print(f"Neo Training vs. {OPPONENTS[opponent]} on {map_name}. Match logs in {console_dir}", flush=True)

    for index in range(1, count + 1):
        seed, ai_seed = (rng.randrange(1, 2**31) for _ in range(2))
        print(f"Starting match {index} of {count} (map seed {seed}, AI seed {ai_seed}). Ctrl+C stops the batch.",
              flush=True)
        log, code, interrupted = run_match(game_arguments(game, opponent, map_name, seed, ai_seed),
                                           standard_log.parent, console_dir / f"match-{index}.log", timeout)
        if log is None:
            if interrupted == "stopped":
                return
            raise ValueError(f"No separate 0 A.D. log was found for match {index}. See {console_dir}")

        matches = log_matches(log, opponent)
        if not matches:
            if interrupted == "stopped":
                print("Batch stopped.", flush=True)
                return
            raise ValueError(f"0 A.D. did not start match {index}. See {log}")
        transitions = 0
        for ordinal, records in enumerate(matches):
            path, metadata = export_match(records, ordinal, matches_dir)
            transitions += metadata.get("neo_transition_count", 0)
            print(f"Archived {path.name} ({metadata['status']}).", flush=True)

        if transitions:
            result = update_policy(matches_dir, output)
            if result is None:
                raise ValueError("The exported training windows could not be assigned to an opponent")
            print(f"The updated policy uses {result.windows} windows across all opponents, including "
                  f"{transitions} from this match.", flush=True)
        else:
            print("This match produced zero complete training windows.", flush=True)

        if interrupted == "stopped":
            print("Batch stopped.", flush=True)
            return
        if interrupted:
            print("The game process timed out. Continuing with the next match.", flush=True)
        elif code != 0 or metadata["status"] not in ("completed", "draw"):
            raise ValueError(f"0 A.D. exited without finishing match {index}. See {console_dir}")
    print("Batch finished.", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game", type=Path, help="path to the 0 A.D. game executable")
    parser.add_argument("--count", type=int, help="number of matches")
    parser.add_argument("--opponent", choices=OPPONENTS, help="AI opponent")
    parser.add_argument("--map", choices=MAPS, default="magadha")
    parser.add_argument("--timeout-minutes", type=float, default=10, help="wall-clock limit per match")
    args = parser.parse_args()
    try:
        count = args.count if args.count is not None else int(input("How many matches? [5] ").strip() or "5")
        choice = args.opponent
        if choice is None:
            answer = input("Opponent [1 Petra, 2 Petra Observable] (default 1) ").strip() or "1"
            choice = {"1": "petra", "2": "petra-observable"}.get(answer)
        if count < 1 or choice is None:
            raise ValueError("Enter a positive match count and select a listed opponent")
        if not math.isfinite(args.timeout_minutes) or args.timeout_minutes <= 0:
            raise ValueError("The match time limit must be positive and finite")
        game = args.game or find_game()
        if game is None or not game.is_file():
            raise ValueError("0 A.D. game executable could not be found")
        log, user_data = data_paths()
        run_batch(game.resolve(), choice, MAPS[args.map], count, args.timeout_minutes * 60, log, user_data)
    except KeyboardInterrupt:
        print("Batch stopped.")
    except (OSError, EOFError, csv.Error, KeyError, TypeError, ValueError, ImportError) as error:
        parser.exit(1, f"Neo batch training stopped. {error}\n")


if __name__ == "__main__":
    main()
