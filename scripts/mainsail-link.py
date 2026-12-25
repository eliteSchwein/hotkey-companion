"""Put the settings page into Mainsail's sidebar: python3 mainsail-link.py ~/printer_data/config/.theme/navi.json"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

LINK = {"title": "Hotkey Companion", "href": "/server/hotkey_companion", "target": "_self", "position": 88}
ICON = "M4 4h4v4H4V4m6 0h4v4h-4V4m6 0h4v4h-4V4M4 10h4v4H4v-4m6 0h4v4h-4v-4m6 0h4v4h-4v-4M4 16h4v4H4v-4m6 0h4v4h-4v-4m6 0h4v4h-4v-4Z"


def main(path: Path) -> None:
    entries = json.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else []
    if not isinstance(entries, list) or not all(isinstance(entry, dict) for entry in entries):
        raise ValueError("it must contain an array of navigation entries")
    if any(str(entry.get("href", "")).rstrip("/") == LINK["href"] for entry in entries):
        return  # already there, maybe moved or renamed by the user
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = path.stat().st_mode & 0o777 if path.exists() else 0o644
    file = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False)
    temporary = Path(file.name)
    try:
        with file:
            json.dump([*entries, {**LINK, "icon": ICON}], file, ensure_ascii=False, indent=2)
            file.write("\n")
        temporary.chmod(mode)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


if __name__ == "__main__":
    try:
        main(Path(sys.argv[1]).resolve())
    except (OSError, ValueError) as error:
        sys.exit(f"Could not update Mainsail's navi.json: {error}")
