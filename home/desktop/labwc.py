"""Build labwc's rc.xml from the same executable paths as Hyprland."""
import json
import sys
from pathlib import Path
from xml.etree import ElementTree as ET


def render(c):
    root = ET.Element("labwc_config")
    add = ET.SubElement
    add(add(root, "mouse"), "default")
    devices = add(root, "libinput")
    pad = add(devices, "device", category="touchpad")
    add(pad, "sendEventsMode").text = "no"
    tp = add(devices, "device", category="TPPS/2 Elan TrackPoint")
    add(tp, "pointerSpeed").text = "-0.35"
    add(tp, "scrollMethod").text = "onbutton"
    add(tp, "scrollButton").text = "274"
    add(tp, "middleEmulation").text = "no"
    keyboard = add(root, "keyboard")
    help_rows = []

    def bind(key, action, **attrs):
        node = add(keyboard, "keybind", key=key)
        add(node, "action", name=action, **attrs)
        return node

    def execute(key, command):
        return bind(key, "Execute", command=command)

    for key, name in {
        "W-space": "launcher", "W-d": "launcher", "W-F1": "help",
        "W-Tab": "windowSwitcher", "W-F2": "keyboard", "W-F3": "touchpad",
        "W-v": "clipboard", "W-S-v": "clipboardPrivacy", "W-C-v": "clipboardClear",
        "W-Return": "terminal", "C-A-t": "terminal", "W-e": "fileManager",
        "W-l": "lock", "W-C-F5": "restartShell", "W-S-m": "logout",
    }.items():
        execute(key, c[name])

    ipc = c["dms"] + " ipc call "
    for key, cmd in {
        "W-p": "settings focusOrToggleWith displays", "W-i": "settings focusOrToggle",
        "W-a": "control-center toggle", "W-n": "notifications toggle", "W-x": "powermenu toggle",
        "W-C-m": "dotfiles-apps toggleMinimized",
        "XF86AudioRaiseVolume": "audio increment 5", "XF86AudioLowerVolume": "audio decrement 5",
        "XF86AudioMute": "audio mute", "XF86AudioMicMute": "audio micmute",
        "XF86MonBrightnessUp": 'brightness increment 5 ""',
        "XF86MonBrightnessDown": 'brightness decrement 5 ""',
        "XF86AudioPlay": "mpris playPause", "XF86AudioNext": "mpris next",
        "XF86AudioPrev": "mpris previous",
    }.items():
        execute(key, ipc + cmd)
    execute("Print", c["dms"] + " screenshot")
    for i in range(1, 11):
        digit = str(i % 10)
        execute("W-" + digit, ipc + f"dotfiles-apps activate {i}")

    bind("W-m", "Iconify")
    bind("W-S-q", "Close")
    bind("W-f", "ToggleMaximize")
    bind("W-C-f", "ToggleMaximize")
    bind("W-S-f", "ToggleFullscreen")
    bind("A-Tab", "NextWindow")
    bind("A-S-Tab", "PreviousWindow")
    toggle = bind("W-S-space", "If")[0]
    add(add(toggle, "query"), "tiled").text = "any"
    add(add(toggle, "then"), "action", name="UnSnap")
    add(add(toggle, "else"), "action", name="SnapToEdge", direction="left")

    # Internal virtual keys apply the second half only after picker success.
    partner = {"Left": "F31", "Right": "F32", "Up": "F33", "Down": "F34"}
    for direction, virtual in partner.items():
        edge = direction.lower()
        backward = direction in ("Left", "Up")
        axis = "right" if direction in ("Left", "Right") else "bottom"
        bind("W-C-" + direction, "ResizeRelative", **{axis: "-30" if backward else "30"})
        # Prefer the requested half of a split. Free windows have no tile edge.
        each = bind("W-" + direction, "ForEach")[0]
        query = add(each, "query")
        for field, value in {"desktop": "current", "iconified": "no", "tiled": edge}.items():
            add(query, field).text = value
        then = add(each, "then")
        add(then, "action", name="Raise")
        add(then, "action", name="Focus")
        add(add(each, "none"), "action", name="PreviousWindow" if backward else "NextWindow")
        snap = bind("W-S-" + direction, "SnapToEdge", direction=edge)
        add(snap, "action", name="Execute", command=ipc + "dotfiles-apps pair " + virtual)
        opposite = {"left": "right", "right": "left", "up": "down", "down": "up"}
        bind(virtual, "SnapToEdge", direction=opposite[edge]).set("layoutDependent", "yes")

    for node in keyboard:
        if node.get("key") in partner.values():
            continue
        action = node[0]
        label = action.get("command", action.get("name"))
        for name, value in c.items():
            if label == value:
                label = name
        help_rows.append(f"{node.get('key'):<24}{label.replace(ipc, '')}")
    ET.indent(root)
    return ET.tostring(root, encoding="unicode"), "\n".join(help_rows)


if __name__ == "__main__":
    xml, rows = render(json.loads(Path(sys.argv[1]).read_text()))
    Path("rc.xml").write_text(xml)
    Path("keys.txt").write_text(rows)
