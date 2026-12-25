#!/usr/bin/env python3
"""Export Petra Observable records and update Neo's offline policy."""

import argparse
import csv
import hashlib
import json
import tempfile
from html.parser import HTMLParser
from pathlib import Path

from destiny_paths import data_paths, neo_policy_path
from train_neo import update_policy


PREFIX = "PETRA_OBSERVABLE "
BASE_FIELDS = (
    "time_ms", "observer_id", "opponent_id", "last_contact_ms",
    "map_explored_percent", "units",
)
UNIT_FIELDS = {
    1: ("active_gatherers", "military_units"),
    2: ("active_gatherers", "working_gatherers", "military_units"),
    3: ("working_gatherers", "total_gatherers", "military_units"),
    4: ("total_gatherers", "idle_units", "military_units", "offensive_military_units"),
    5: ("active_gatherers", "working_gatherers", "military_units"),
    6: ("active_gatherers", "working_gatherers", "military_units"),
    7: ("active_gatherers", "working_gatherers", "military_units"),
}
JSON_FIELDS = (
    "visible_cells", "counts_by_cell", "first_seen_types", "units_by_type",
    "military_by_type", "buildings_by_type", "foundations_by_type",
)
NEO_FILES = {
    "own_state": (
        "own_state.csv",
        (
            "time_ms", "player_id", "phase", "population", "population_limit", "population_cap",
            "units", "total_gatherers", "active_gatherers", "working_gatherers", "idle_gatherers",
            "military_units", "idle_military_units", "fighting_military_units",
            "villagers_queued", "villagers_trained", "food", "wood", "stone", "metal",
        ),
        ("resources",),
    ),
    "neo_decision": (
        "neo_decisions.csv",
        (
            "time_ms", "window_start_ms", "player_id", "opponent_id",
            "state", "action", "villager_priority", "reason",
        ),
        (),
    ),
    "neo_transition": (
        "neo_transitions.csv",
        (
            "time_ms", "window_start_ms", "player_id", "opponent_id",
            "state", "action", "own_trained", "opponent_trained", "reward", "next_state",
        ),
        (),
    ),
    "neo_update": (
        "neo_updates.csv",
        (
            "time_ms", "window_start_ms", "player_id", "opponent_id", "state",
            "action", "reward", "next_state", "q_before", "bootstrap_q", "target_q",
            "q_after", "learning_rate", "discount_factor",
        ),
        (),
    ),
}


class ObservationLog(HTMLParser):
    def __init__(self):
        super().__init__()
        self.paragraph = None
        self.matches = []
        self.engine_exited = False

    def handle_starttag(self, tag, attrs):
        if tag == "p":
            self.paragraph = []

    def handle_data(self, data):
        if self.paragraph is not None:
            self.paragraph.append(data)

    def handle_endtag(self, tag):
        if tag != "p" or self.paragraph is None:
            return
        message = "".join(self.paragraph).strip()
        self.paragraph = None
        if message.startswith("Engine exited successfully on "):
            self.engine_exited = True
        if not message.startswith(PREFIX):
            return

        record = json.loads(message[len(PREFIX):])
        if record["type"] == "start":
            if record["schema"] not in UNIT_FIELDS:
                raise ValueError(f"Unsupported observation schema {record['schema']}")
            self.matches.append([record])
        elif record["type"] in ("observation", "end", *NEO_FILES):
            if not self.matches or self.matches[-1][-1]["type"] == "end":
                raise ValueError("Found a record outside a match. Use the full mainlog.html file.")
            self.matches[-1].append(record)
        else:
            raise ValueError(f"Unknown record type {record['type']!r}")


def read_observation_log(path):
    collector = ObservationLog()
    with path.open(encoding="utf-8-sig") as file:
        for line in file:
            collector.feed(line)
    collector.close()
    return collector


def write_csv(path, match_id, records, scalar_fields, json_fields):
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=("match_id", *scalar_fields, *json_fields))
        writer.writeheader()
        for record in records:
            row = {key: record[key] for key in scalar_fields}
            row.update({key: json.dumps(record[key], separators=(",", ":")) for key in json_fields})
            writer.writerow({"match_id": match_id, **row})


def export_match(records, ordinal, matches_dir):
    digest = hashlib.sha256(json.dumps([ordinal, records], sort_keys=True).encode()).hexdigest()
    match_id = digest[:20]
    destination = matches_dir / match_id
    start = records[0]
    scalar_fields = (
        *BASE_FIELDS, *UNIT_FIELDS[start["schema"]], "buildings", "foundations",
    )
    end = records[-1] if records[-1]["type"] == "end" else {}
    observations = [record for record in records if record["type"] == "observation"]
    neo_records = {
        kind: [record for record in records if record["type"] == kind]
        for kind in NEO_FILES
        if start["schema"] in (6, 7) or (start["schema"] == 5 and kind != "neo_update")
    }
    metadata = {
        **{key: value for key, value in start.items() if key not in ("type", "time_ms")},
        "match_id": match_id,
        "recording_start_ms": start["time_ms"],
        "recording_end_ms": end.get("time_ms"),
        "status": end.get("status", "incomplete"),
        "winners": end.get("winners", []),
        "observation_count": len(observations),
    }
    if neo_records:
        metadata.update({kind + "_count": len(items) for kind, items in neo_records.items()})

    if not destination.is_dir():
        with tempfile.TemporaryDirectory(dir=matches_dir.parent) as staging:
            staged = Path(staging) / match_id
            staged.mkdir()
            write_csv(staged / "observations.csv", match_id, observations, scalar_fields, JSON_FIELDS)
            for kind, items in neo_records.items():
                name, fields, json_fields = NEO_FILES[kind]
                if start["schema"] == 7 and kind != "own_state":
                    fields = (*fields, "opponent_key")
                write_csv(staged / name, match_id, items, fields, json_fields)
            (staged / "match.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
            try:
                staged.rename(destination)
            except OSError:
                if not destination.is_dir():
                    raise

    return destination, metadata


def main():
    default_log, user_data = data_paths()
    default_dataset = user_data / "destiny-data"
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--log", type=Path, default=default_log, help="path to mainlog.html")
    parser.add_argument("--output", type=Path, default=default_dataset, help="dataset directory")
    parser.add_argument("--policy-output", type=Path,
                        help="Q-table path (defaults to the installed mod for the default dataset)")
    args = parser.parse_args()

    matches_dir = args.output / "matches"
    try:
        try:
            collector = read_observation_log(args.log)
        except FileNotFoundError:
            if args.log != default_log:
                raise
            collector = ObservationLog()

        if collector.matches:
            matches_dir.mkdir(parents=True, exist_ok=True)
        for ordinal, records in enumerate(collector.matches):
            path, metadata = export_match(records, ordinal, matches_dir)
            print(f"{path} ({metadata['observation_count']} observations, {metadata['status']})")
    except (OSError, ValueError, KeyError) as error:
        parser.exit(1, f"Export failed: {error}\n")

    try:
        policy_output = args.policy_output
        if policy_output is None and args.output.resolve() == default_dataset.resolve():
            policy_output = neo_policy_path(user_data)
        if policy_output is not None:
            result = update_policy(matches_dir, policy_output)
            if result is not None:
                print(f"Updated the Neo Q-tables for {result.opponents} opponents with {result.states} states "
                      f"from {result.windows} training windows in the export history: {policy_output}")
                if result.unattributed:
                    print(f"Skipped {result.unattributed} historical windows with no opponent identity.")
                return
            if collector.matches:
                print("The export history contains no complete training windows with a known opponent.")
    except (OSError, csv.Error, KeyError, TypeError, ValueError) as error:
        parser.exit(1, f"Offline Q-table update failed: {error}\n")

    if not collector.matches:
        parser.exit(1, f"No scouting records in {args.log}. Play a match with Petra Observable or Neo selected.\n")


if __name__ == "__main__":
    main()
