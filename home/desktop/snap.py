"""Manage two to four floating panes and restore space after Win+M."""
import argparse
import configparser
import fcntl
import json
import os
from pathlib import Path
import subprocess as sp
import sys
import tempfile


OPPOSITE = {'left': 'right', 'right': 'left', 'up': 'down', 'down': 'up'}
SIDE = {'left': '左側', 'right': '右側', 'up': '上側', 'down': '下側'}


def query(name):
    return json.loads(sp.check_output(['hyprctl', '-j', *name.split()], text=True))


def lua(value):
    if isinstance(value, str):
        # Lua has no JSON-style \u escapes. Keep UTF-8 and escape control bytes.
        return '"' + ''.join(
            '\\' + ch if ch in '\\"' else
            f'\\{ord(ch):03d}' if ord(ch) < 32 or ord(ch) == 127 else ch
            for ch in value) + '"'
    if isinstance(value, bool):
        return 'true' if value else 'false'
    return str(int(value))


def dispatch(method, **options):
    args = ', '.join(f'{key} = {lua(value)}' for key, value in options.items())
    result = sp.run(['hyprctl', 'dispatch', f'hl.dsp.{method}({{{args}}})'],
                    check=True, capture_output=True, text=True)
    if result.stdout.strip() != 'ok':
        raise RuntimeError(result.stdout.strip() or result.stderr.strip())


def work_area(monitor):
    width, height = monitor['width'], monitor['height']
    if monitor.get('transform', 0) % 2:
        width, height = height, width
    width, height = int(width / monitor['scale']), int(height / monitor['scale'])
    left, top, right, bottom = monitor['reserved']
    x, y = monitor['x'] + left, monitor['y'] + top
    width, height = width - left - right, height - top - bottom
    return x, y, width, height


def rectangle(monitor, slot, border):
    # Split the outer rectangle first, including the odd pixel in the
    # right/bottom pane. Inset borders only once, even for a quarter.
    x, y, width, height = work_area(monitor)
    for edge in slot.split('/'):
        if edge in ('left', 'right'):
            cut = width // 2
            if edge == 'right':
                x, width = x + cut, width - cut
            else:
                width = cut
        else:
            cut = height // 2
            if edge == 'down':
                y, height = y + cut, height - cut
            else:
                height = cut
    if min(width, height) <= 2 * border:
        raise RuntimeError('The monitor has no usable space for this split')
    return x + border, y + border, width - 2 * border, height - 2 * border


def halves(monitor, direction, border):
    return [rectangle(monitor, edge, border) for edge in (direction, OPPOSITE[direction])]


def layout_path(monitor, workspace):
    return Path(os.environ['XDG_RUNTIME_DIR']) / f'dotfiles-split-{monitor}-{workspace}.json'


def save_layout(path, panes):
    # No titles or application data. The address alone may be reused.
    data = {slot: [w['address'], w.get('pid')] for slot, w in panes.items()}
    with tempfile.NamedTemporaryFile('w', dir=path.parent, delete=False) as f:
        json.dump([os.getenv('HYPRLAND_INSTANCE_SIGNATURE'), data], f)
    Path(f.name).replace(path)


def read_layout(path):
    try:
        session, data = json.loads(path.read_text())
    except (FileNotFoundError, ValueError, TypeError):
        return {}
    return data if session == os.getenv('HYPRLAND_INSTANCE_SIGNATURE') and isinstance(data, dict) else {}


def members(layout, clients, monitor, workspace):
    live = {(w['address'], w.get('pid')): w for w in clients
            if w.get('mapped') and not w.get('hidden') and w.get('floating')
            and not w.get('pinned') and not w.get('grouped')
            and w['monitor'] == monitor and w['workspace']['id'] == workspace}
    return {slot: live[tuple(key)] for slot, key in layout.items() if tuple(key) in live}


def collapse(panes):
    # A missing half promotes its two children to full halves. A missing
    # quarter promotes its sibling to the parent half.
    roots = {slot.split('/')[0] for slot in panes}
    if len(roots) == 1:
        return {slot.split('/')[-1]: w for slot, w in panes.items()}
    result = {}
    for slot, w in panes.items():
        parent, _, child = slot.partition('/')
        if child and parent + '/' + OPPOSITE[child] not in panes:
            slot = parent
        result[slot] = w
    return result


def reflow(address, monitor_id, workspace):
    path = layout_path(monitor_id, workspace)
    layout = read_layout(path)
    monitor = next((m for m in query('monitors') if m['id'] == monitor_id), None)
    if not monitor or monitor['activeWorkspace']['id'] != workspace or monitor.get('specialWorkspace', {}).get('name'):
        return
    clients = query('clients')
    removed = next((w for w in clients if w['address'] == address
                    and w['workspace']['name'] == 'special:minimized'), None)
    if not removed:
        return
    if [address, removed.get('pid')] in layout.values():
        panes = members(layout, clients, monitor_id, workspace)
    else:
        # With no active split, only expand an unambiguous last window.
        remaining = [w for w in clients if w.get('mapped') and not w.get('hidden')
                     and w['workspace']['id'] == workspace and w['monitor'] == monitor_id]
        if len(remaining) != 1 or layout:
            return
        last = remaining[0]
        if last.get('pinned') or last.get('fullscreen') or last.get('grouped'):
            return
        panes = {'last': last}
    if len(panes) <= 1:
        path.unlink(missing_ok=True)
        if panes:
            last = 'address:' + next(iter(panes.values()))['address']
            dispatch('window.alter_zorder', window=last, mode='top')
            dispatch('focus', window=last)
            dispatch('window.fullscreen_state', window=last, internal=1, client=1, action='set')
        return
    border = query('getoption general:border_size')['int']
    updated = collapse(panes)
    for slot, w in updated.items():
        if slot not in panes:
            place(w, monitor['activeWorkspace'], rectangle(monitor, slot, border))
    save_layout(path, updated)


def place(window, workspace, box):
    selector = 'address:' + window['address']
    dispatch('window.fullscreen_state', window=selector, internal=0, client=0, action='set')
    if window.get('pinned'):
        dispatch('window.pin', window=selector, action='off')
    if window.get('grouped'):
        dispatch('window.move', window=selector, out_of_group=True)
    if window['workspace']['id'] != workspace['id']:
        destination = workspace['id'] if workspace['id'] > 0 else 'name:' + workspace['name']
        dispatch('window.move', window=selector, workspace=destination, follow=False)
    # Keep unrelated floating and tiled windows at their existing positions.
    dispatch('window.float', window=selector, action='on')
    x, y, width, height = box
    dispatch('window.resize', window=selector, x=width, y=height, relative=False)
    dispatch('window.move', window=selector, x=x, y=y, relative=False)
    dispatch('window.alter_zorder', window=selector, mode='top')


def candidates(windows, source):
    return sorted((w for w in windows if w.get('mapped') and not w.get('hidden')
                   and w['address'] != source),
                  key=lambda w: w.get('focusHistoryID', -1) if w.get('focusHistoryID', -1) >= 0 else sys.maxsize)


def label(window):
    workspace = window['workspace']['name']
    workspace = '最小化' if workspace.startswith('special:minimized') else f'WS {workspace}'
    text = f"{window.get('class') or 'アプリ'} — {window.get('title') or '無題'}  [{workspace}]"
    return ' '.join(''.join(ch if ord(ch) >= 32 and ord(ch) != 127 else ' ' for ch in text).split())


def desktop_icons():
    """Match native app IDs and StartupWMClass to their installed desktop icons."""
    directories = [Path(os.environ.get('XDG_DATA_HOME', Path.home() / '.local/share'))]
    directories.extend(Path(p) for p in os.environ.get('XDG_DATA_DIRS', '/usr/local/share:/usr/share').split(':') if p)
    icons = {}
    for directory in directories:
        for path in sorted((directory / 'applications').glob('*.desktop')):
            entry = configparser.ConfigParser(interpolation=None, strict=False)
            try:
                entry.read(path, encoding='utf-8')
                app = entry['Desktop Entry']
                icon = app.get('Icon', '').strip()
            except (OSError, UnicodeError, configparser.Error, KeyError):
                continue
            if not icon or any(ord(ch) < 32 or ord(ch) == 127 for ch in icon):
                continue
            for key in (path.stem, app.get('StartupWMClass', '')):
                if key:
                    icons.setdefault(key.casefold(), icon)
    return icons


def row(window, icons):
    app_id = str(window.get('class', '')).casefold()
    icon = icons.get(app_id) or icons.get(str(window.get('initialClass', '')).casefold())
    return label(window) + '\x00icon\x1f' + (icon or 'application-x-executable')


def choose(windows, direction):
    icons = desktop_icons()
    result = sp.run([
        'rofi', '-dmenu', '-i', '-no-custom', '-sync', '-show-icons', '-format', 'i',
        '-p', '起動中のアプリ' if direction is None else f'{SIDE[direction]}に並べるアプリ', '-click-to-exit',
        '-me-select-entry', '', '-me-accept-entry', 'MousePrimary',
        '-theme-str', 'entry { placeholder: "起動中のアプリを検索"; }',
    ], input='\n'.join(row(w, icons) for w in windows) + '\n', capture_output=True, text=True)
    if result.returncode:
        return None
    try:
        index = int(result.stdout.strip())
    except ValueError:
        return None
    return windows[index]['address'] if 0 <= index < len(windows) else None


def switch_window():
    # Select by address without activating a hidden workspace via Wayland.
    windows = candidates(query('clients'), None)
    if not windows:
        return
    selected = choose(windows, None)
    if selected is not None:
        sp.run(['desktop-focus-window', '--address', selected], check=True)


def snap(direction):
    source = query('activewindow')
    if not source.get('address'):
        return
    monitors = query('monitors')
    monitor = next((m for m in monitors if m['id'] == source['monitor']), None)
    if monitor is None:
        return
    destination = source['workspace']
    # Recalled minimized windows live on a special workspace. Bring the pair to
    # this monitor's ordinary workspace so minimizing it later hides only one.
    if destination['name'].startswith('special:'):
        destination = monitor['activeWorkspace']
    workspace = destination['id']
    border = query('getoption general:border_size')['int']
    path = layout_path(monitor['id'], workspace)
    layout = read_layout(path)
    panes = members(layout, query('clients'), monitor['id'], workspace)
    slot = next((k for k, w in panes.items() if w['address'] == source['address']), None)
    # A perpendicular split subdivides only the selected half. Other arrows
    # retain the original whole-screen pair picker.
    nested = (slot in OPPOSITE and direction not in (slot, OPPOSITE[slot])
              and not source.get('fullscreen') and len(panes) == len(layout) >= 2)
    prefix = slot + '/' if nested else ''
    own_slot, other_slot = prefix + direction, prefix + OPPOSITE[direction]
    own = rectangle(monitor, own_slot, border)
    companion = rectangle(monitor, other_slot, border)
    if not nested:
        path.unlink(missing_ok=True)
        place(source, destination, own)
    special = monitor.get('specialWorkspace', {}).get('name', '')
    if special and special == source['workspace']['name']:
        current = next((m for m in query('monitors') if m['id'] == monitor['id']), {})
        if current.get('specialWorkspace', {}).get('name') == special:
            # This dispatcher takes a string rather than a table.
            sp.run(['hyprctl', 'dispatch', f'hl.dsp.workspace.toggle_special({lua(special.removeprefix("special:"))})'],
                   check=True, capture_output=True, text=True)
    dispatch('focus', window='address:' + source['address'])
    windows = candidates(query('clients'), source['address'])
    if nested:
        occupied = {w['address'] for w in panes.values()}
        windows = [w for w in windows if w['address'] not in occupied]
    if not windows:
        return
    selected = choose(windows, OPPOSITE[direction])
    if selected is None or not any(w['address'] == selected for w in windows):
        return
    # A window may close or the user may change workspace while choosing.
    current = {w['address']: w for w in query('clients') if w.get('mapped')}
    source_now, target = current.get(source['address']), current.get(selected)
    if not source_now or not target or target.get('hidden'):
        return
    if source_now['workspace']['id'] != workspace or source_now['monitor'] != monitor['id']:
        return
    monitor_now = next((m for m in query('monitors') if m['id'] == monitor['id']), {})
    if monitor_now.get('activeWorkspace', {}).get('id') != workspace or monitor_now.get('specialWorkspace', {}).get('name'):
        return
    if nested:
        panes = members(layout, current.values(), monitor['id'], workspace)
        if len(panes) != len(layout):
            return
        del panes[slot]
    else:
        panes = {}
    # Reapply the source box in case extracting the companion changed its group.
    place(target, destination, companion)
    place(source_now, destination, own)
    dispatch('focus', window='address:' + selected)
    panes.update({own_slot: source_now, other_slot: target})
    save_layout(path, panes)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('direction', choices=[*OPPOSITE, 'switch', 'reflow'])
    parser.add_argument('--removed')
    parser.add_argument('--monitor', type=int)
    parser.add_argument('--workspace', type=int)
    args = parser.parse_args()
    if args.direction == 'switch':
        switch_window()
        return
    with (Path(os.environ['XDG_RUNTIME_DIR']) / 'dotfiles-snap-assist.lock').open('a') as lock:
        try:
            wait = args.direction == 'reflow'
            fcntl.flock(lock, fcntl.LOCK_EX if wait else fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        if args.direction == 'reflow':
            if None in (args.removed, args.monitor, args.workspace):
                parser.error('reflow requires the minimized window, monitor and workspace')
            reflow(args.removed, args.monitor, args.workspace)
        else:
            snap(args.direction)


if __name__ == '__main__':
    main()
