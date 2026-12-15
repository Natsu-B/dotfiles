"""Activation regressions; no changes to the running compositor."""
import copy
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('focus_window', Path(__file__).resolve().parents[1] / 'home/desktop/focus_window.py')
focus = importlib.util.module_from_spec(spec)
spec.loader.exec_module(focus)


class FocusTests(unittest.TestCase):
    def setUp(self):
        self.target = dict(address='0x123', mapped=True, hidden=False, floating=False,
                           fullscreen=0, fullscreenClient=0, monitor=0,
                           workspace=dict(id=1, name='1'), at=[20, 40], size=[800, 600])
        self.cover = dict(address='0x456', mapped=True, hidden=False, floating=True,
                          fullscreen=0, fullscreenClient=0, monitor=0,
                          workspace=dict(id=1, name='1'), at=[100, 100], size=[400, 300])
        self.windows = [self.target, self.cover]
        self.monitor = dict(id=0, activeWorkspace=dict(id=1, name='1'), specialWorkspace=dict(id=0, name=''))
        self.calls = []
        self.active = None
        self.now = 0

    def query(self, name):
        return copy.deepcopy({'clients': self.windows, 'monitors': [self.monitor],
                              'activewindow': self.active or {}}[name])

    def dispatch(self, method, **options):
        self.calls.append((method, options))
        w = next((w for w in self.windows if 'address:' + w['address'] == options.get('window')), None)
        if method == 'focus':
            self.active = w
        elif method == 'window.float':
            w['floating'] = True
        elif method == 'window.move' and 'workspace' in options:
            w['workspace'] = dict(id=options['workspace'], name=str(options['workspace']))
        elif method == 'window.fullscreen_state':
            w['fullscreen'] = options['internal']
            w['fullscreenClient'] = options['client']

    def activate(self):
        def sleep(delay):
            self.now += delay
        with patch.object(focus, 'query', self.query), patch.object(focus, 'dispatch', self.dispatch), \
             patch.object(focus.time, 'monotonic', lambda: self.now), patch.object(focus.time, 'sleep', sleep):
            return focus.activate('0x123')

    def test_occluded_tiled_window_becomes_visible_and_keeps_geometry(self):
        self.assertTrue(self.activate())
        self.assertTrue(self.target['floating'])
        self.assertIn(('window.resize', dict(window='address:0x123', x=800, y=600, relative=False)), self.calls)
        self.assertIn(('window.move', dict(window='address:0x123', x=20, y=40, relative=False)), self.calls)
        self.assertEqual(self.calls[-2:], [('window.alter_zorder', dict(window='address:0x123', mode='top')),
                                         ('focus', dict(window='address:0x123'))])

    def test_normal_tiling_remains_without_visible_overlap(self):
        for update in ({'hidden': True}, {'mapped': False}, {'floating': False},
                       {'at': [900, 40]}, {'workspace': dict(id=2, name='2')}):
            with self.subTest(update=update):
                self.setUp()
                self.cover.update(update)
                self.activate()
                self.assertFalse(self.target['floating'])

    def test_pinned_float_on_other_workspace_still_occludes(self):
        self.cover.update(workspace=dict(id=2, name='2'), pinned=True)
        self.activate()
        self.assertTrue(self.target['floating'])

    def test_shared_storage_restores_only_requested_window(self):
        for w in self.windows:
            w.update(floating=True, workspace=dict(id=-98, name='special:minimized'))
        untouched = copy.deepcopy(self.cover)
        self.assertTrue(self.activate())
        self.assertEqual(self.cover, untouched)
        self.assertEqual(self.target['workspace']['id'], 1)
        self.assertTrue(all(options['window'] == 'address:0x123' for _, options in self.calls))

    def test_failed_move_never_focuses_storage(self):
        self.target['workspace'] = dict(id=-98, name='special:minimized')
        with patch.object(focus, 'query', self.query), patch.object(focus, 'dispatch') as dispatch:
            self.assertFalse(focus.reveal('0x123'))
        dispatch.assert_called_once_with('window.move', window='address:0x123', workspace=1, follow=False)

    def test_minimized_target_returns_to_ordinary_workspace_and_closes_overlay(self):
        self.target['workspace'] = dict(id=-95, name='special:minimized-123')
        self.monitor['specialWorkspace'] = dict(id=-95, name='special:minimized-123')
        with patch.object(focus.sp, 'check_output', return_value='ok\n') as command:
            self.activate()
        self.assertEqual(self.calls[0], ('window.move', dict(window='address:0x123', workspace=1, follow=False)))
        self.assertIn('toggle_special("minimized-123")', command.call_args.args[0][-1])
        self.assertEqual(self.target['workspace']['id'], 1)

    def test_restoring_last_minimized_window_does_not_reopen_closed_overlay(self):
        self.target['workspace'] = dict(id=-95, name='special:minimized-123')
        self.monitor['specialWorkspace'] = dict(id=-95, name='special:minimized-123')
        dispatch = self.dispatch

        def auto_close(method, **options):
            dispatch(method, **options)
            if method == 'window.move' and 'workspace' in options:
                self.monitor['specialWorkspace'] = dict(id=0, name='')

        self.dispatch = auto_close
        with patch.object(focus.sp, 'check_output') as command:
            self.assertTrue(self.activate())
        command.assert_not_called()
        self.assertEqual(self.target['workspace']['id'], 1)

    def test_only_fullscreen_blocker_on_destination_is_cleared(self):
        self.cover.update(fullscreen=1, fullscreenClient=2)
        unrelated = copy.deepcopy(self.cover)
        unrelated.update(address='0x789', workspace=dict(id=2, name='2'))
        self.windows.append(unrelated)
        self.activate()
        self.assertEqual((self.cover['fullscreen'], self.cover['fullscreenClient']), (0, 0))
        self.assertEqual(unrelated['fullscreen'], 1)

    def test_target_fullscreen_is_preserved(self):
        self.target['fullscreen'] = 2
        self.activate()
        self.assertEqual(self.target['fullscreen'], 2)
        self.assertFalse(self.target['floating'])

    def test_closed_window_does_not_change_focus(self):
        self.windows = [self.cover]
        self.assertFalse(self.activate())
        self.assertEqual(self.calls, [])

    def test_invalid_addresses_are_rejected_before_ipc(self):
        for value in ('active', '0x', '0x123"})', '123', ''):
            with self.subTest(value=value), patch.object(focus, 'query') as query:
                with self.assertRaises(ValueError):
                    focus.activate(value)
                query.assert_not_called()

    def test_failed_focus_is_reported(self):
        with patch.object(focus, 'query', self.query), patch.object(focus, 'dispatch'):
            with self.assertRaisesRegex(RuntimeError, 'did not receive stable focus'):
                focus.activate('0x123')

    def test_delayed_fullscreen_blocker_is_cleared_after_first_focus(self):
        query = self.query
        reappeared = False
        def delayed(name):
            nonlocal reappeared
            if self.now >= 0.1 and not reappeared:
                self.cover['fullscreen'] = self.cover['fullscreenClient'] = 1
                reappeared = True
            return query(name)
        self.query = delayed
        self.assertTrue(self.activate())
        self.assertTrue(reappeared)
        self.assertEqual(self.cover['fullscreen'], 0)
        self.assertGreaterEqual(sum(method == 'focus' for method, _ in self.calls), 2)

    def test_transient_focus_loss_is_retried(self):
        query = self.query
        lost = False
        def delayed(name):
            nonlocal lost
            if self.now >= 0.1 and not lost:
                self.active = self.cover
                lost = True
            return query(name)
        self.query = delayed
        self.assertTrue(self.activate())
        self.assertIs(self.active, self.target)
        self.assertGreaterEqual(sum(method == 'focus' for method, _ in self.calls), 2)

    def test_later_request_cancels_previous_wait_without_cancelling_itself(self):
        with tempfile.TemporaryDirectory() as directory:
            first = focus.new_request(Path(directory))
            self.assertTrue(first())
            latest = focus.new_request(Path(directory))
            self.assertFalse(first())
            self.assertTrue(latest())

    def test_cancelled_activation_cannot_steal_focus(self):
        with patch.object(focus, 'dispatch') as dispatch:
            self.assertFalse(focus.activate('0x123', lambda: False))
        dispatch.assert_not_called()


if __name__ == '__main__':
    unittest.main()
