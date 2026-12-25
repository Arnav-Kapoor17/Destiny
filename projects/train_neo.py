#!/usr/bin/env python3
"""Train Neo's villager-priority Q-table from exported matches."""

import argparse
import csv
import json
import random
import tempfile
from collections import Counter, defaultdict
from pathlib import Path
from typing import NamedTuple

from destiny_paths import data_paths, neo_policy_path


ACTIONS = ("lower", "normal", "higher")
PHASES = ("village", "town", "city")
PACES = ("low", "medium", "high")
TRENDS = ("falling", "steady", "rising", "unknown")
STATES = {f"{phase}|{pace}|{trend}" for phase in PHASES for pace in PACES for trend in TRENDS}
DEFAULT_EPOCHS = 10
DEFAULT_ALPHA = 0.1
DEFAULT_GAMMA = 0.9
POLICY_FILE_BYTES = 1024 * 1024


class TrainingSummary(NamedTuple):
    opponents: int
    states: int
    windows: int
    unattributed: int


def recorded_opponents(path):
    try:
        metadata = json.loads(path.with_name("match.json").read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return {}
    return {str(player["id"]): player.get("opponent_key") or ("ai:" + player["ai"] if player.get("ai") else None)
            for player in metadata.get("players", [])}


def read_transitions(paths):
    transitions = {}
    for path in paths:
        opponents = recorded_opponents(path)
        with path.open(encoding="utf-8-sig", newline="") as file:
            for row in csv.DictReader(file):
                state, action, next_state = row["state"], row["action"], row["next_state"]
                own, opponent = int(row["own_trained"]), int(row["opponent_trained"])
                reward = float(row["reward"])
                if (state not in STATES or action not in ACTIONS or next_state not in STATES or
                        min(own, opponent) < 0 or reward != -abs(own - opponent) or
                        int(row["time_ms"]) - int(row["window_start_ms"]) != 120000):
                    raise ValueError(f"Invalid Neo transition in {path}")
                key = (row["match_id"], row["player_id"], row["window_start_ms"])
                opponent_key = row.get("opponent_key") or opponents.get(row["opponent_id"])
                transitions[key] = (opponent_key, (state, action, reward, next_state))

    by_opponent = defaultdict(list)
    unattributed = 0
    for opponent_key, transition in transitions.values():
        if opponent_key:
            by_opponent[opponent_key].append(transition)
        else:
            unattributed += 1
    return by_opponent, unattributed


def train(transitions, alpha, gamma, epochs):
    q = {}
    rng = random.Random(42)
    samples = list(transitions)
    visits = Counter((state, action) for state, action, _, _ in transitions)
    for _ in range(epochs):
        rng.shuffle(samples)
        for state, action, reward, next_state in samples:
            target = reward + gamma * max(q.get(next_state, {}).values(), default=0.0)
            values = q.setdefault(state, {})
            previous = values.get(action, 0.0)
            values[action] = previous + alpha * (target - previous)
    return {
        "q": q,
        "visits": {
            state: {action: visits[state, action] for action in actions}
            for state, actions in q.items()
        },
    }


def save_policy(policy, output):
    # 0 A.D. can retain the file size in its virtual filesystem after a replacement.
    # Keep each version the same size so it can read the full JSON between matches.
    content = (json.dumps(policy, indent=2, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")
    if len(content) > POLICY_FILE_BYTES:
        raise ValueError("Neo policy exceeded the fixed file size")
    output.parent.mkdir(parents=True, exist_ok=True)
    file = tempfile.NamedTemporaryFile(dir=output.parent, suffix=".tmp", delete=False)
    staged = Path(file.name)
    try:
        with file:
            file.write(content.ljust(POLICY_FILE_BYTES, b" "))
        staged.replace(output)
    finally:
        staged.unlink(missing_ok=True)


def prepare_policy(data, output):
    result = update_policy(data, output)
    if result is not None:
        return result

    try:
        content = output.read_bytes()
    except FileNotFoundError:
        save_policy({"version": 2, "opponents": {}}, output)
        return None
    policy = json.loads(content)
    policy_field = {1: "q", 2: "opponents"}.get(policy.get("version")) if isinstance(policy, dict) else None
    if not policy_field or not isinstance(policy.get(policy_field), dict):
        raise ValueError(f"Invalid saved Neo policy in {output}")
    if len(content) != POLICY_FILE_BYTES:
        save_policy(policy, output)
    return None


def update_policy(data, output, *, alpha=DEFAULT_ALPHA, gamma=DEFAULT_GAMMA, epochs=DEFAULT_EPOCHS):
    def transition_files():
        return [data] if data.is_file() else sorted(data.rglob("neo_transitions.csv"))

    files = transition_files()
    while True:
        by_opponent, unattributed = read_transitions(files)
        if not by_opponent:
            return None
        profiles = {key: train(transitions, alpha, gamma, epochs) for key, transitions in by_opponent.items()}
        save_policy({"version": 2, "opponents": profiles}, output)

        # If another export published a match during training, include it before returning.
        current_files = transition_files()
        if current_files == files:
            return TrainingSummary(len(profiles), sum(len(profile["q"]) for profile in profiles.values()),
                                   sum(map(len, by_opponent.values())), unattributed)
        files = current_files


def main():
    _, user_data = data_paths()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=user_data / "destiny-data" / "matches",
                        help="a neo_transitions.csv file or folder of exported matches")
    parser.add_argument("--output", type=Path, default=neo_policy_path(user_data))
    parser.add_argument("--epochs", type=int, default=DEFAULT_EPOCHS)
    parser.add_argument("--alpha", type=float, default=DEFAULT_ALPHA)
    parser.add_argument("--gamma", type=float, default=DEFAULT_GAMMA)
    args = parser.parse_args()
    if not (args.epochs > 0 and 0 < args.alpha <= 1 and 0 <= args.gamma < 1):
        parser.error("Use positive epochs, 0 < alpha <= 1, and 0 <= gamma < 1.")

    try:
        result = update_policy(args.data, args.output, alpha=args.alpha, gamma=args.gamma, epochs=args.epochs)
        if result is None:
            parser.exit(1, "No complete learning windows with a known opponent were found.\n")
        print(f"Saved {result.states} states for {result.opponents} opponents from {result.windows} training windows "
              f"to {args.output}")
        if result.unattributed:
            print(f"Skipped {result.unattributed} historical windows with no opponent identity.")
    except (OSError, csv.Error, KeyError, TypeError, ValueError) as error:
        parser.exit(1, f"Training failed: {error}\n")


if __name__ == "__main__":
    main()
