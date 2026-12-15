"""Append Fcitx5 hotkeys without replacing user settings or comments."""
import re
import sys
import tempfile
from pathlib import Path


def configure(path):
    if path.is_symlink():
        raise ValueError(f"Refusing to replace a managed symlink: {path}")
    path.parent.mkdir(exist_ok=True, parents=True)
    original = path.read_text() if path.exists() else ""
    lines = original.splitlines()
    for group, key in (("ActivateKeys", "Henkan"), ("DeactivateKeys", "Muhenkan")):
        header = f"[Hotkey/{group}]"
        if header not in lines:
            lines.extend(["", header])
        start = lines.index(header) + 1
        end = next((i for i in range(start, len(lines)) if lines[i].startswith("[")), len(lines))
        entries = dict(re.findall(r"^(\d+)=(.*)$", "\n".join(lines[start:end]), re.M))
        if key not in entries.values():
            index = max(map(int, entries), default=-1) + 1
            lines.insert(start, f"{index}={key}")
    updated = "\n".join(lines) + "\n"
    if updated != original:
        with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as tmp:
            tmp.write(updated)
        Path(tmp.name).replace(path)


if __name__ == "__main__":
    configure(Path(sys.argv[1]))
