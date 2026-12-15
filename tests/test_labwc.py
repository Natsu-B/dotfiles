import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from xml.etree import ElementTree as ET

DESKTOP = Path(__file__).resolve().parents[1] / "home/desktop"


class SessionTests(unittest.TestCase):
    def test_single_desktop_and_shortcuts(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            names = ("launcher help windowSwitcher keyboard touchpad clipboard clipboardPrivacy "
                     "clipboardClear terminal fileManager lock restartShell logout dms").split()
            (path / "commands.json").write_text(json.dumps({k: "/bin/" + k for k in names}))
            subprocess.run([sys.executable, DESKTOP / "labwc.py", "commands.json"],
                           cwd=directory, check=True)
            root = ET.parse(path / "rc.xml")
        nodes = root.findall("keyboard/keybind")
        keys = {n.get("key"): n for n in nodes}
        self.assertEqual(len(keys), len(nodes))
        self.assertIsNone(root.find("desktops"))
        self.assertFalse({"GoToDesktop", "SendToDesktop"} & {a.get("name") for a in root.iter("action")})
        self.assertEqual(keys["W-m"][0].get("name"), "Iconify")
        self.assertEqual(keys["W-f"][0].get("name"), "ToggleMaximize")
        for key, cmd in {"S-m": "logout", "space": "launcher", "Tab": "windowSwitcher",
                         "v": "clipboard", "Return": "terminal", "F1": "help",
                         "F2": "keyboard", "F3": "touchpad"}.items():
            self.assertEqual(keys["W-" + key][0].get("command"), "/bin/" + cmd)
        for i in range(1, 11):
            self.assertEqual(keys[f"W-{i % 10}"][0].get("command"),
                             f"/bin/dms ipc call dotfiles-apps activate {i}")
        for direction, opposite in zip(("Left", "Right", "Up", "Down"), ("right", "left", "down", "up")):
            self.assertEqual(keys["W-" + direction].findtext("action/query/tiled"), direction.lower())
            snap = keys["W-S-" + direction]
            self.assertEqual(snap[0].get("direction"), direction.lower())
            partner = snap[1].get("command").split()[-1]
            self.assertEqual(keys[partner][0].get("direction"), opposite)

    def test_ime_preserves_existing_keys_and_comments(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config"
            path.write_text("[Hotkey/ActivateKeys]\n0=Hangul_Hanja\n# keep\n[Behavior]\nFoo=Bar\n")
            for _ in range(2):
                subprocess.run([sys.executable, DESKTOP / "ime_keys.py", path], check=True)
            text = path.read_text()
            self.assertIn("0=Hangul_Hanja\n# keep\n[Behavior]\nFoo=Bar", text)
            self.assertEqual(text.count("1=Henkan\n"), 1)
            self.assertEqual(text.count("[Hotkey/DeactivateKeys]\n0=Muhenkan"), 1)
