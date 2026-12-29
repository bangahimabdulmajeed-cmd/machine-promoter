from __future__ import annotations

import json
import os
import stat
import tempfile
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


SORTED_FOLDER_NAME = "Sorted"

_CATEGORY_EXTENSIONS = {
    "Documents": {
        ".doc", ".docx", ".odt", ".pdf", ".rtf", ".txt", ".xls", ".xlsx",
        ".ppt", ".pptx", ".csv",
    },
    "Images": {
        ".bmp", ".gif", ".heic", ".jpeg", ".jpg", ".png", ".raw", ".svg",
        ".tif", ".tiff", ".webp",
    },
    "Audio": {".aac", ".flac", ".m4a", ".mp3", ".ogg", ".wav", ".wma"},
    "Video": {".avi", ".m4v", ".mkv", ".mov", ".mp4", ".mpeg", ".mpg", ".wmv"},
    "Archives": {".7z", ".bz2", ".gz", ".rar", ".tar", ".zip"},
    "Installers": {".appx", ".deb", ".dmg", ".exe", ".msi", ".pkg"},
    "Design": {".ai", ".blend", ".dxf", ".eps", ".fig", ".indd", ".psd"},
    "Code": {
        ".c", ".cpp", ".cs", ".css", ".go", ".html", ".java", ".js", ".json",
        ".py", ".rs", ".sh", ".ts", ".xml", ".yaml", ".yml",
    },
}


@dataclass(frozen=True)
class MoveSuggestion:
    source: Path
    destination: Path
    category: str
    root_label: str


def _known_folder_from_registry(value_name: str) -> Path | None:
    if os.name != "nt":
        return None

    import winreg

    key_path = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as key:
            value, _ = winreg.QueryValueEx(key, value_name)
    except OSError:
        return None
    return Path(os.path.expandvars(value)).expanduser()


def standard_roots() -> list[tuple[str, Path]]:
    home = Path.home()
    definitions = [
        ("Desktop", "Desktop", home / "Desktop"),
        ("Downloads", "{374DE290-123F-4565-9164-39C4925E467B}", home / "Downloads"),
        ("Documents", "Personal", home / "Documents"),
        ("Pictures", "My Pictures", home / "Pictures"),
        ("Videos", "My Video", home / "Videos"),
        ("Music", "My Music", home / "Music"),
    ]

    roots: list[tuple[str, Path]] = []
    seen: set[str] = set()
    for label, registry_value, fallback in definitions:
        path = _known_folder_from_registry(registry_value) or fallback
        if label == "Desktop" and not path.is_dir():
            onedrive_desktop = home / "OneDrive" / "Desktop"
            if onedrive_desktop.is_dir():
                path = onedrive_desktop
        try:
            resolved = path.resolve()
        except OSError:
            continue
        key = os.path.normcase(str(resolved))
        if resolved.is_dir() and key not in seen:
            roots.append((label, resolved))
            seen.add(key)
    return roots


def category_for(path: Path) -> str:
    suffix = path.suffix.casefold()
    for category, extensions in _CATEGORY_EXTENSIONS.items():
        if suffix in extensions:
            return category
    return "Other"


def _is_hidden_or_system(path: Path) -> bool:
    if path.name.startswith("."):
        return True
    if os.name == "nt":
        try:
            attributes = path.stat(follow_symlinks=False).st_file_attributes
        except (OSError, AttributeError):
            return True
        return bool(
            attributes
            & (
                getattr(stat, "FILE_ATTRIBUTE_HIDDEN", 0x2)
                | getattr(stat, "FILE_ATTRIBUTE_SYSTEM", 0x4)
            )
        )
    return False


def _available_destination(path: Path, reserved: set[str]) -> Path:
    if not path.exists() and os.path.normcase(str(path)) not in reserved:
        return path
    number = 2
    while True:
        candidate = path.with_name(f"{path.stem} ({number}){path.suffix}")
        if not candidate.exists() and os.path.normcase(str(candidate)) not in reserved:
            return candidate
        number += 1


def suggest_moves(roots: list[tuple[str, Path]]) -> list[MoveSuggestion]:
    suggestions: list[MoveSuggestion] = []
    reserved: set[str] = set()
    for label, root in roots:
        try:
            entries = sorted(root.iterdir(), key=lambda item: item.name.casefold())
        except OSError:
            continue
        for source in entries:
            try:
                if source.is_symlink() or not source.is_file() or _is_hidden_or_system(source):
                    continue
            except OSError:
                continue
            category = category_for(source)
            destination = _available_destination(
                root / SORTED_FOLDER_NAME / category / source.name, reserved
            )
            reserved.add(os.path.normcase(str(destination)))
            suggestions.append(MoveSuggestion(source, destination, category, label))
    return suggestions


def history_path() -> Path:
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    else:
        base = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local" / "state"))
    return base / "AmbyFileManager" / "history.json"


def _read_history(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"batches": []}
    except (OSError, json.JSONDecodeError) as error:
        raise RuntimeError(f"Could not read the move history: {error}") from error
    if not isinstance(data, dict) or not isinstance(data.get("batches"), list):
        raise RuntimeError("The move history has an invalid format.")
    return data


def _write_history(path: Path, data: dict[str, Any]) -> None:
    temporary_path: Path | None = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", dir=path.parent, delete=False
        ) as temporary:
            json.dump(data, temporary, indent=2)
            temporary.write("\n")
            temporary_path = Path(temporary.name)
        os.replace(temporary_path, path)
    except OSError as error:
        if temporary_path is not None:
            try:
                temporary_path.unlink(missing_ok=True)
            except OSError:
                pass
        raise RuntimeError(f"Could not save the move history: {error}") from error


def move_suggestions(
    suggestions: list[MoveSuggestion], journal: Path | None = None
) -> tuple[int, list[str]]:
    journal = journal or history_path()
    data = _read_history(journal)
    batch: dict[str, Any] = {
        "id": str(uuid.uuid4()),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "moves": [],
    }
    data["batches"].append(batch)
    errors: list[str] = []
    moved = 0

    for suggestion in suggestions:
        source, destination = suggestion.source, suggestion.destination
        if not source.is_file() or source.is_symlink():
            errors.append(f"Skipped because the source is no longer a regular file: {source}")
            continue
        if destination.exists():
            errors.append(f"Skipped because the destination now exists: {destination}")
            continue
        try:
            destination.parent.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            errors.append(f"Could not create {destination.parent}: {error}")
            continue

        action: dict[str, Any] = {
            "source": str(source),
            "destination": str(destination),
            "state": "pending",
        }
        batch["moves"].append(action)
        _write_history(journal, data)
        try:
            source.rename(destination)
        except OSError as error:
            batch["moves"].remove(action)
            errors.append(f"Could not move {source}: {error}")
            _write_history(journal, data)
            continue
        action["state"] = "moved"
        moved += 1
        _write_history(journal, data)

    if not batch["moves"]:
        data["batches"].remove(batch)
    data["batches"] = data["batches"][-100:]
    _write_history(journal, data)
    return moved, errors


def undo_last_batch(journal: Path | None = None) -> tuple[int, list[str]]:
    journal = journal or history_path()
    data = _read_history(journal)
    batches = data["batches"]
    if not batches:
        return 0, []

    batch = batches[-1]
    restored = 0
    errors: list[str] = []
    for action in reversed(batch["moves"]):
        if action.get("state") == "undone":
            continue
        source, destination = Path(action["source"]), Path(action["destination"])
        if action.get("state") == "pending":
            if source.exists() and not destination.exists():
                action["state"] = "undone"
                _write_history(journal, data)
                continue
            if source.exists() or not destination.exists():
                errors.append(f"Cannot safely resolve this interrupted move: {destination}")
                continue
        elif source.exists():
            errors.append(f"Cannot restore because the original path is occupied: {source}")
            continue
        elif not destination.exists():
            errors.append(f"Cannot restore because the moved file is missing: {destination}")
            continue

        try:
            source.parent.mkdir(parents=True, exist_ok=True)
            destination.rename(source)
        except OSError as error:
            errors.append(f"Could not restore {destination}: {error}")
            continue
        action["state"] = "undone"
        restored += 1
        _write_history(journal, data)
    return restored, errors
