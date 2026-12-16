"""Snap-assist behavior without moving windows on the running desktop."""
import copy
import importlib.util
from itertools import permutations
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch


spec = importlib.util.spec_from_file_location('snap', Path(__file__).resolve().parents[1] / 'home/desktop/snap.py')
snap = importlib.util.module_from_spec(spec)
spec.loader.exec_module(snap)


class SnapTests(unittest.TestCase):
    def setUp(self):
        runtime = tempfile.TemporaryDirectory()
        self.addCleanup(runtime.cleanup)
        env = patch.dict(snap.os.environ, XDG_RUNTIME_DIR=runtime.name)
        env.start()
        self.addCleanup(env.stop)
        self.source = dict(address='0x123', mapped=True, hidden=False, monitor=0,
                           workspace=dict(id=1, name='1'), fullscreen=1, floating=False)
        self.target = dict(address='0x456', mapped=True, hidden=False, monitor=1,
                           workspace=dict(id=-98, name='special:minimized-456'),
                           fullscreen=2, floating=False, title='選択するアプリ')
        self.other = dict(address='0x789', mapped=True, hidden=False, monitor=0,
                          workspace=dict(id=1, name='1'), fullscreen=0, floating=False)
        self.windows = [self.source, self.target, self.other]
        self.monitor = dict(id=0, width=1920, height=1200, scale=1, transform=0,
                            x=0, y=0, reserved=[0, 38, 0, 0],
                            activeWorkspace=dict(id=1, name='1'), specialWorkspace=dict(name=''))
        self.calls = []

    def query(self, name):
        return copy.deepcopy({'activewindow': self.source, 'clients': self.windows,
                              'monitors': [self.monitor], 'getoption general:border_size': {'int': 2}}[name])

    def dispatch(self, method, **options):
        self.calls.append((method, options))
        if 'window' not in options or method == 'focus':
            return
        window = next(w for w in self.windows if 'address:' + w['address'] == options['window'])
        if method == 'window.move' and 'workspace' in options:
            window['workspace'] = dict(id=options['workspace'], name=str(options['workspace']))
            window['monitor'] = 0
        if method == 'window.fullscreen_state':
            window['fullscreen'] = options['internal']
        if method == 'window.float':
            window['floating'] = options['action'] == 'on'
        if method == 'window.resize':
            window['size'] = [options['x'], options['y']]
        if method == 'window.move' and 'x' in options:
            window['at'] = [options['x'], options['y']]

    def run_snap(self, direction='right', choose=None):
        picker = choose or (lambda windows, side: self.target['address'])
        with patch.object(snap, 'query', side_effect=self.query), \
             patch.object(snap, 'dispatch', side_effect=self.dispatch), \
             patch.object(snap, 'choose', side_effect=picker) as selection:
            snap.snap(direction)
        return selection

    def test_switcher_passes_only_selected_address_to_focus_helper(self):
        self.target['workspace']['name'] = 'special:minimized'
        with patch.object(snap, 'query', self.query), patch.object(snap, 'choose') as choose, \
             patch.object(snap.sp, 'run') as run:
            choose.return_value = None
            snap.switch_window()
            run.assert_not_called()
            choose.return_value = self.target['address']
            snap.switch_window()
            self.assertIn(self.target, choose.call_args.args[0])
            run.assert_called_once_with(['desktop-focus-window', '--address', '0x456'], check=True)

    def test_normal_maximized_and_fullscreen_choose_opposite_half(self):
        for mode in (0, 1, 2):
            for direction, opposite in snap.OPPOSITE.items():
                with self.subTest(mode=mode, direction=direction):
                    self.setUp()
                    self.source['fullscreen'] = mode
                    untouched = copy.deepcopy(self.other)
                    picker = self.run_snap(direction)
                    self.assertEqual(picker.call_args.args[1], opposite)
                    self.assertEqual(self.target['workspace']['id'], 1)
                    self.assertEqual(self.target['monitor'], 0)
                    self.assertTrue(self.source['floating'] and self.target['floating'])
                    self.assertEqual(self.source['fullscreen'], 0)
                    self.assertEqual(self.target['fullscreen'], 0)
                    axis = 0 if direction in ('left', 'right') else 1
                    if direction in ('right', 'down'):
                        self.assertGreater(self.source['at'][axis], self.target['at'][axis])
                    else:
                        self.assertLess(self.source['at'][axis], self.target['at'][axis])
                    for window in (self.source, self.target):
                        self.assertGreaterEqual(window['at'][1], 40)  # reserved bar + border
                    self.assertEqual(self.other, untouched)
                    self.assertEqual(self.calls[-1], ('focus', {'window': 'address:0x456'}))

    def test_cancel_keeps_source_half_and_leaves_other_windows_alone(self):
        untouched = copy.deepcopy(self.windows[1:])
        self.run_snap(choose=lambda *args: None)
        self.assertTrue(self.source['floating'])
        self.assertEqual(self.source['fullscreen'], 0)
        self.assertEqual(self.windows[1:], untouched)

    def test_closed_companion_is_not_moved(self):
        def choose(*args):
            self.windows.remove(self.target)
            return self.target['address']
        self.run_snap(choose=choose)
        self.assertFalse(any(options.get('window') == 'address:0x456' for _, options in self.calls))

    def test_closed_source_is_not_replaced_by_another_window(self):
        def choose(*args):
            self.windows.remove(self.source)
            return self.target['address']
        self.run_snap(choose=choose)
        self.assertFalse(self.target['floating'])

    def test_workspace_change_during_selection_does_not_move_companion(self):
        def choose(*args):
            self.monitor['activeWorkspace']['id'] = 2
            return self.target['address']
        self.run_snap(choose=choose)
        self.assertFalse(self.target['floating'])

    def test_minimized_source_uses_ordinary_workspace_and_closes_overlay(self):
        self.source['workspace'] = dict(id=-97, name='special:minimized-123')
        self.monitor['specialWorkspace'] = dict(name='special:minimized-123')
        with patch.object(snap.sp, 'run') as process:
            selection = self.run_snap(choose=lambda *args: None)
        self.assertEqual(self.source['workspace']['id'], 1)
        self.assertEqual(process.call_args.args[0][-1], 'hl.dsp.workspace.toggle_special("minimized-123")')
        selection.assert_called_once()

    def test_no_other_windows_needs_no_picker(self):
        self.windows = [self.source]
        self.run_snap().assert_not_called()
        self.assertTrue(self.source['floating'])

    def test_named_ordinary_workspace_is_not_treated_as_minimized(self):
        self.source['workspace'] = dict(id=-1337, name='research')
        self.monitor['activeWorkspace'] = copy.deepcopy(self.source['workspace'])
        self.run_snap(choose=lambda *args: None)
        self.assertEqual(self.source['workspace'], dict(id=-1337, name='research'))
        self.assertFalse(any('workspace' in options for _, options in self.calls))

    def split(self, source, direction, target):
        with patch.object(snap, 'query', side_effect=self.query), \
             patch.object(snap, 'dispatch', side_effect=self.dispatch), \
             patch.object(snap, 'choose', return_value=target and target['address']) as picker:
            with patch.object(self, 'source', source):
                snap.snap(direction)
        return picker

    def minimize(self, window):
        window['workspace'] = dict(id=-97, name='special:minimized')
        with patch.object(snap, 'query', side_effect=self.query), \
             patch.object(snap, 'dispatch', side_effect=self.dispatch):
            snap.reflow(window['address'], 0, 1)

    def check_slot(self, window, slot):
        self.assertEqual((*window['at'], *window['size']), snap.rectangle(self.monitor, slot, 2))

    def test_sole_unsnapped_window_maximizes_but_multiple_do_not(self):
        a, b, c = self.windows
        b['monitor'], b['workspace'] = 0, dict(id=1, name='1')
        self.minimize(a)
        self.assertEqual(self.calls, [])
        self.minimize(b)
        self.assertEqual(c['fullscreen'], 1)

    def test_split_to_four_then_collapse_to_maximized(self):
        a, b, c = self.windows
        d = dict(c, address='0xabcd')
        self.windows.append(d)
        self.split(a, 'left', b)
        picker = self.split(b, 'up', c)
        self.assertEqual([w['address'] for w in picker.call_args.args[0]], ['0x789', '0xabcd'])
        self.check_slot(a, 'left')
        self.check_slot(b, 'right/up')
        self.check_slot(c, 'right/down')
        self.split(a, 'down', d)
        self.check_slot(a, 'left/down')
        self.check_slot(d, 'left/up')
        self.minimize(c)
        self.check_slot(b, 'right')
        self.check_slot(d, 'left/up')
        self.check_slot(a, 'left/down')
        self.minimize(d)
        self.check_slot(a, 'left')
        self.check_slot(b, 'right')
        self.minimize(b)
        self.assertEqual(a['fullscreen'], 1)
        self.assertEqual(self.calls[-1], ('window.fullscreen_state',
                         dict(window='address:0x123', internal=1, client=1, action='set')))
        self.assertFalse(snap.layout_path(0, 1).exists())

    def test_minimizing_large_pane_promotes_the_other_two(self):
        a, b, c = self.windows
        self.split(a, 'down', b)
        self.split(b, 'right', c)
        self.check_slot(b, 'up/right')
        self.minimize(a)
        self.check_slot(b, 'right')
        self.check_slot(c, 'left')

    def test_nested_cancel_keeps_both_halves(self):
        a, b, c = self.windows
        self.split(a, 'left', b)
        before = copy.deepcopy(self.windows)
        self.split(a, 'up', None)
        self.assertEqual(self.windows, before)
        self.minimize(a)
        self.assertEqual(b['fullscreen'], 1)
        self.assertEqual(c, before[2])

    def test_reflow_ignores_unrelated_or_reused_windows(self):
        a, b, c = self.windows
        self.split(a, 'left', b)
        self.calls.clear()
        self.minimize(c)
        self.assertEqual(self.calls, [])
        b['pid'] = 777
        self.minimize(a)
        self.assertEqual(self.calls, [])

    def test_reflow_does_not_follow_window_across_monitors(self):
        a, b, _ = self.windows
        self.split(a, 'right', b)
        b['monitor'] = 1
        self.calls.clear()
        self.minimize(a)
        self.assertEqual(self.calls, [])

    def test_every_minimize_order_preserves_remaining_screen_area(self):
        for axis, cross in [('left', 'up'), ('up', 'left')]:
            for order in permutations(range(4)):
                with self.subTest(axis=axis, order=order):
                    a, b, c, d = [dict(self.other, address=hex(i + 1), pid=i + 10) for i in range(4)]
                    self.windows = [a, b, c, d]
                    self.split(a, axis, b)
                    self.split(a, cross, c)
                    self.split(b, cross, d)
                    for step, index in enumerate(order[:3]):
                        self.minimize(self.windows[index])
                        remaining = [self.windows[i] for i in order[step + 1:]]
                        if len(remaining) == 1:
                            self.assertEqual(remaining[0]['fullscreen'], 1)
                            continue
                        boxes = [(w['at'][0] - 2, w['at'][1] - 2,
                                  w['size'][0] + 4, w['size'][1] + 4) for w in remaining]
                        self.assertEqual(sum(width * height for _, _, width, height in boxes),
                                         1920 * (1200 - 38))
                        for x, y, width, height in boxes:
                            for u, v, other_width, other_height in boxes:
                                if (x, y) != (u, v):
                                    self.assertTrue(x + width <= u or u + other_width <= x or
                                                    y + height <= v or v + other_height <= y)
                        self.assertEqual(len(set(boxes)), len(boxes))

    def test_quarters_cover_odd_scaled_rotated_area(self):
        monitor = dict(width=1202, height=1922, scale=1.5, transform=1,
                       x=-1281, y=-50, reserved=[10, 40, 20, 30])
        cells = [snap.rectangle(monitor, slot, 2) for slot in
                 ('left/up', 'right/up', 'left/down', 'right/down')]
        self.assertEqual(cells, [(-1269, -8, 621, 361), (-644, -8, 622, 361),
                                 (-1269, 357, 621, 362), (-644, 357, 622, 362)])

    def test_scaled_rotated_monitor_and_negative_origin(self):
        monitor = dict(width=1200, height=1920, scale=1.5, transform=1,
                       x=-1280, y=-50, reserved=[10, 40, 20, 30])
        left, right = snap.halves(monitor, 'left', 2)
        self.assertEqual(left, (-1268, -8, 621, 726))
        self.assertEqual(right, (-643, -8, 621, 726))
        self.assertEqual(snap.halves(monitor, 'right', 2), [right, left])

    def test_candidate_identity_is_independent_of_duplicate_or_multiline_titles(self):
        self.source['title'] = self.target['title'] = 'same\nname\x00\x1f'
        hidden = dict(self.other, address='0xaaa', hidden=True)
        unmapped = dict(self.other, address='0xbbb', mapped=False)
        windows = snap.candidates([self.source, self.target, hidden, unmapped], '0x123')
        self.assertEqual(windows, [self.target])
        with patch.object(snap.sp, 'run', return_value=subprocess.CompletedProcess([], 0, stdout='0\n')) as process:
            self.assertEqual(snap.choose(windows, 'left'), '0x456')
        self.assertEqual(process.call_args.kwargs['input'].count('\n'), 1)
        self.assertNotIn('\x00', process.call_args.kwargs['input'].split('\x00icon\x1f')[0])
        self.assertIn('最小化', process.call_args.kwargs['input'])
        self.assertIn('左側に並べるアプリ', process.call_args.args[0])
        self.assertIn('-show-icons', process.call_args.args[0])

    def test_icons_use_desktop_ids_wm_class_and_user_overrides(self):
        with tempfile.TemporaryDirectory() as directory:
            user, system = Path(directory) / 'user', Path(directory) / 'system'
            for base in (user, system):
                (base / 'applications').mkdir(parents=True)
            (user / 'applications/code.desktop').write_text('[Desktop Entry]\nIcon=custom-code\n')
            (system / 'applications/code.desktop').write_text('[Desktop Entry]\nIcon=vscode\nStartupWMClass=Code\n')
            (system / 'applications/com.google.Chrome.desktop').write_text(
                '[Desktop Entry]\nIcon=google-chrome\nStartupWMClass=google-chrome\n')
            (system / 'applications/kitty.desktop').write_text('[Desktop Entry]\nIcon=kitty\n')
            (system / 'applications/broken.desktop').write_text('invalid desktop entry')
            with patch.dict(snap.os.environ, XDG_DATA_HOME=str(user), XDG_DATA_DIRS=str(system)):
                icons = snap.desktop_icons()
        self.assertEqual(icons['code'], 'custom-code')
        self.assertEqual(icons['google-chrome'], 'google-chrome')
        self.assertEqual(icons['com.google.chrome'], 'google-chrome')
        self.assertEqual(snap.row(dict(self.target, **{'class': 'Code'}), icons).split('\x00icon\x1f')[1], 'custom-code')
        self.assertEqual(snap.row(dict(self.target, **{'class': 'kitty'}), icons).split('\x00icon\x1f')[1], 'kitty')
        self.assertTrue(snap.row(self.target, icons).endswith('\x00icon\x1fapplication-x-executable'))

    def test_picker_rejects_cancel_and_invalid_indices(self):
        for code, output in [(1, '0'), (0, '-1'), (0, '99'), (0, 'typed text')]:
            with self.subTest(code=code, output=output), patch.object(snap.sp, 'run', return_value=subprocess.CompletedProcess([], code, stdout=output)):
                self.assertIsNone(snap.choose([self.target], 'left'))

    def test_lua_ipc_escapes_names_without_shell_interpretation(self):
        with patch.object(snap.sp, 'run', return_value=subprocess.CompletedProcess([], 0, stdout='ok\n')) as process:
            snap.dispatch('window.move', window='address:0x123', workspace='name:日本語"\n\x01\\$(x)', follow=False)
        args = process.call_args.args[0]
        self.assertEqual(args[:2], ['hyprctl', 'dispatch'])
        self.assertIn('workspace = "name:日本語\\"\\010\\001\\\\$(x)"', args[2])
        self.assertIn('follow = false', args[2])
        self.assertNotIn('shell', process.call_args.kwargs)


if __name__ == '__main__':
    unittest.main()
