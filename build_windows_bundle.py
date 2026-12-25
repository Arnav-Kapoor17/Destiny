"""Bundle an installed Windows copy of 0 A.D. with the Destiny mod."""

import argparse
import json
import re
import shutil
import tempfile
from pathlib import Path, PurePosixPath
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile

from run_neo_batch import find_game


GAME_VERSION = "0.28.0"
ARCHIVE_LIMIT = 2 * 1024**3
MEDIA_DIRECTORIES = {"audio", "music", "sound", "sounds", "video", "videos"}
MEDIA_EXTENSIONS = {
    ".aac", ".aif", ".aiff", ".au", ".flac", ".m4a", ".mid", ".midi", ".mp3", ".oga",
    ".ogg", ".opus", ".wav", ".wma", ".avi", ".m4v", ".mkv", ".mov", ".mp4", ".mpeg",
    ".ogv", ".webm", ".wmv",
}
LOCAL_DIRECTORIES = {"__pycache__", "cache", "replays", "saves", "screenshots", "logs"}
LOCAL_FILES = {
    "dbghelp.dll", "local.cfg", "user.cfg", "neo_policy.json", "matchsettings.json", "matchsettings.mp.json",
}
NESTED_ARCHIVES = {".zip", ".7z", ".rar", ".tar", ".gz", ".xz", ".cab"}


def allowed_file(path):
    parts = {part.casefold() for part in path.parts}
    if path.is_absolute() or ".." in parts or any(":" in part for part in path.parts):
        raise ValueError(f"Invalid path in the game data: {path}")
    return (not parts.intersection(MEDIA_DIRECTORIES | LOCAL_DIRECTORIES)
            and path.name.casefold() not in LOCAL_FILES
            and path.suffix.lower() not in MEDIA_EXTENSIONS | {".dmp", ".log"})


def repack_game_archive(source, destination):
    with ZipFile(source) as original, ZipFile(destination, "w", ZIP_DEFLATED, compresslevel=6) as filtered:
        for item in original.infolist():
            relative = PurePosixPath(item.filename.replace("\\", "/"))
            if item.is_dir() or not allowed_file(relative) or relative.suffix.lower() in NESTED_ARCHIVES:
                continue
            # Preserve the game's compiled XML, textures, and scripts while leaving audio out.
            with original.open(item) as reader, filtered.open(relative.as_posix(), "w") as writer:
                shutil.copyfileobj(reader, writer, length=1024 * 1024)


def add_directory(bundle, source, destination, scratch):
    for path in sorted(source.rglob("*")):
        if not path.is_file() or path.is_symlink():
            continue
        relative = PurePosixPath(path.relative_to(source).as_posix())
        if not allowed_file(relative):
            continue
        member = str(destination / relative)
        if path.suffix.lower() == ".zip":
            filtered = scratch / "filtered-game-data.zip"
            repack_game_archive(path, filtered)
            bundle.write(filtered, member, compress_type=ZIP_STORED)
            filtered.unlink()
        elif path.suffix.lower() not in NESTED_ARCHIVES:
            bundle.write(path, member)


def batch_file(bundle, name, lines):
    bundle.writestr(f"Destiny/{name}", "\r\n".join(("@echo off", *lines, "")))


def build(game, output):
    if game.name.lower() != "pyrogenesis.exe" or game.parent.name.lower() != "system":
        raise ValueError("Select pyrogenesis.exe from the game's binaries\\system folder")
    binaries = game.parent.parent
    data = binaries / "data"
    mods = data / "mods"
    public = mods / "public"
    manifest = public / "mod.json"
    if manifest.is_file():
        metadata = json.loads(manifest.read_text(encoding="utf-8-sig"))
    else:
        with ZipFile(public / "public.zip") as original:
            metadata = json.loads(original.read("mod.json"))
    core = mods / "mod"
    if metadata["version"] != GAME_VERSION or not (
            (core / "mod.zip").is_file() or (core / "globalscripts").is_dir() or (core / "mod.json").is_file()):
        raise ValueError(f"Select a complete 0 A.D. {GAME_VERSION} installation")
    if output.exists():
        raise FileExistsError(f"A file already exists at {output}")

    project = Path(__file__).resolve().parent
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as temporary:
        scratch = Path(temporary)
        staged = scratch / output.name
        with ZipFile(staged, "w", ZIP_DEFLATED, compresslevel=6) as bundle:
            root = PurePosixPath("Destiny")
            add_directory(bundle, game.parent, root / "binaries/system", scratch)
            for name in ("config", "l10n", "tools"):
                add_directory(bundle, data / name, root / "binaries/data" / name, scratch)
            for name in ("mod", "public"):
                print(f"Packing 0 A.D. {name} data...", flush=True)
                add_directory(bundle, mods / name, root / "binaries/data/mods" / name, scratch)
            if not any(name in bundle.namelist() for name in (
                    "Destiny/binaries/data/mods/public/public.zip",
                    "Destiny/binaries/data/mods/public/simulation/helpers/InitGame.js")):
                raise ValueError("The installation is missing the public game data")
            add_directory(bundle, project / "projects/petra-observable", root / "binaries/data/mods/petra-observable", scratch)

            for folder, destination in ((binaries.parent, root), (data, root / "binaries/data")):
                for path in sorted(folder.iterdir()):
                    if (path.is_file() and not path.is_symlink()
                            and re.match(r"^(licen[cs]e|copying|copyright|credits|readme|notice)", path.name, re.I)
                            and path.suffix.lower() in ("", ".txt", ".md", ".html")):
                        bundle.write(path, str(destination / path.name))

            for name in ("destiny_paths.py", "export_observations.py", "run_neo_batch.py", "train_neo.py"):
                bundle.write(project / name, str(root / "tools" / name))
            bundle.write(project / "WINDOWS-BUNDLE.md", str(root / "DESTINY-WINDOWS.md"))
            batch_file(bundle, "Play Destiny.cmd", (
                'cd /d "%~dp0"',
                'start "" "%~dp0binaries\\system\\pyrogenesis.exe" -writableRoot -nosound -mod=public -mod=petra-observable',
            ))
            batch_file(bundle, "Run Neo Training Batch.cmd", (
                'setlocal',
                'set "DESTINY_PORTABLE_ROOT=%~dp0"',
                'py -3 "%~dp0tools\\run_neo_batch.py" --game "%~dp0binaries\\system\\pyrogenesis.exe"',
                'pause',
            ))
            batch_file(bundle, "Export Last Match.cmd", (
                'setlocal',
                'set "DESTINY_PORTABLE_ROOT=%~dp0"',
                'py -3 "%~dp0tools\\export_observations.py"',
                'pause',
            ))

        if staged.stat().st_size >= ARCHIVE_LIMIT:
            raise ValueError("The bundle is too large for a single GitHub release asset (2 GiB limit)")
        staged.rename(output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game", type=Path, help="path to the installed pyrogenesis.exe")
    parser.add_argument("--output", type=Path, default=Path("Destiny-Windows-0.2.7.zip"))
    args = parser.parse_args()
    try:
        game = args.game or find_game()
        if game is None or not game.is_file():
            parser.exit(1, "The installed 0 A.D. executable was not selected.\n")
        output = args.output.resolve()
        build(game.resolve(), output)
        print(f"Built the playable Windows ZIP at {output}")
    except (BadZipFile, ImportError, KeyError, OSError, ValueError) as error:
        parser.exit(1, f"Could not build the Destiny bundle. {error}\n")


if __name__ == "__main__":
    main()
