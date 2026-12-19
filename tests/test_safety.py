"""Offline tests: never use a real window, clipboard, keystroke, or message."""
import sys
import types
import tempfile
import time
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import MagicMock, patch

import config
import monitor
from schedule import IntervalSchedule
with patch.dict(sys.modules, {'uiautomation': types.ModuleType('uiautomation')}):
    from chatgpt_ui import ChatGPTWindow


class FakeEvent:
    def __init__(self, advance, end_after=None):
        self.advance = advance
        self.end_after = end_after
        self.waits = []
        self.stopped = False

    def is_set(self):
        return self.stopped

    def set(self):
        self.stopped = True

    def wait(self, seconds):
        self.waits.append(seconds)
        self.advance(seconds)
        if self.end_after is not None and len(self.waits) >= self.end_after:
            self.set()
        return self.stopped


class ScheduleEngineTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.now = 100000
        self.settings = dict(config.DEFAULT_SETTINGS, mode='new_chat', target_title='Test', send_text='你好')
        self.win = MagicMock()
        self.win.open_new_chat.return_value = (True, 'mock new chat')
        self.win.get_state.return_value = ('idle', {'input_found': True})
        self.win.send_scheduled.return_value = (True, 'mock dedicated')
        self.window_calls = 0
        self.states = []
        self.logs = []
        @contextmanager
        def context():
            self.window_calls += 1
            yield self.win
        self.engine = monitor.MonitorEngine(self.settings, self.on_state, self.logs.append, context)
        self.engine.schedule = IntervalSchedule(Path(self.temp.name) / 'state.json', clock=lambda: self.now)
        self.engine.schedule.ensure_started()

    def on_state(self, state, info):
        self.states.append(state)

    def advance(self, seconds):
        self.now += seconds

    def make_due(self):
        self.advance(18000)

    def test_default_dedicated_chat_and_message(self):
        self.assertEqual(config.DEFAULT_SETTINGS['mode'], 'scheduled')
        self.assertEqual(config.DEFAULT_SETTINGS['target_title'], '刷新额度对话')
        self.assertNotIn('model_label', config.DEFAULT_SETTINGS)
        self.assertNotIn('use_current_model', config.DEFAULT_SETTINGS)
        self.assertTrue(config.DEFAULT_SETTINGS['new_chat_send'])
        self.assertEqual(config.DEFAULT_SETTINGS['send_text'], '你好')

    def test_before_due_no_ui(self):
        self.advance(17999)
        self.assertEqual(self.engine._tick(), (False, 'not due'))
        self.assertEqual(self.window_calls, 0)
        self.assertIsNone(self.engine.schedule.last_attempt())

    def test_exactly_due_new_chat_send_no_work_check(self):
        self.make_due()
        self.assertTrue(self.engine._tick()[0])
        self.assertEqual(self.window_calls, 1)
        self.win.open_new_chat.assert_called_once()
        self.assertEqual(self.win.open_new_chat.call_args.args[0], '你好')
        self.win.get_state.assert_not_called()
        self.win.send_scheduled.assert_not_called()
        self.assertEqual(self.engine._tick(), (False, 'not due'))
        self.assertEqual(self.window_calls, 1)

    def test_open_only_when_disabled(self):
        self.settings['new_chat_send'] = False
        self.make_due()
        self.assertTrue(self.engine._tick()[0])
        self.assertEqual(self.win.open_new_chat.call_args.args[0], '')

    def test_missing_message_aborts_sending(self):
        self.settings['send_text'] = ''
        self.make_due()
        self.assertFalse(self.engine._tick()[0])
        self.win.open_new_chat.assert_not_called()

    def test_failed_ui_attempt_not_retried(self):
        self.win.open_new_chat.return_value = (False, 'mock failure')
        self.make_due()
        self.assertFalse(self.engine._tick()[0])
        self.assertEqual(self.engine._tick(), (False, 'not due'))
        self.assertEqual(self.window_calls, 1)

    def test_missed_intervals_coalesce(self):
        self.advance(5 * 18000 + 20)
        self.assertTrue(self.engine._tick()[0])
        self.assertEqual(self.engine._tick(), (False, 'not due'))
        self.assertEqual(self.window_calls, 1)

    def test_window_missing_not_repeated(self):
        self.win = None
        self.make_due()
        self.assertFalse(self.engine._tick()[0])
        self.assertEqual(self.engine._tick(), (False, 'not due'))
        self.assertEqual(self.states[-1], 'failed')
        self.assertEqual(self.window_calls, 1)

    def test_stop_no_ui(self):
        self.make_due()
        self.engine._stop_event.set()
        self.assertFalse(self.engine._tick()[0])
        self.assertEqual(self.window_calls, 0)

    def test_wait_59_local_checks_no_scan_no_disk_per_wait(self):
        event = FakeEvent(self.advance, end_after=59)
        self.engine._stop_event = event
        with patch.object(self.engine.schedule, '_read', wraps=self.engine.schedule._read) as read:
            self.engine._run_guarded()
            self.assertEqual(read.call_count, 2)
        self.assertEqual(len(event.waits), 59)
        self.assertEqual(self.window_calls, 0)
        self.win.get_state.assert_not_called()

    def test_full_five_hour_wait_exactly_one_scan(self):
        event = FakeEvent(self.advance)
        self.engine._stop_event = event
        def callback(state, info):
            self.states.append(state)
            if state in ('success', 'failed'):
                event.set()
        self.engine.on_state = callback
        self.engine._run_guarded()
        self.assertEqual(sum(event.waits), 18000)
        self.assertEqual(self.window_calls, 1)
        self.win.open_new_chat.assert_called_once()
        self.win.get_state.assert_not_called()

    def test_scheduled_ignores_work_status_at_due(self):
        self.settings['mode'] = 'scheduled'
        self.win.get_state.return_value = ('working', {'input_found': True})
        self.make_due()
        self.assertTrue(self.engine._tick()[0])
        self.win.get_state.assert_not_called()
        self.win.send_scheduled.assert_called_once()
        self.win.open_new_chat.assert_not_called()

    def test_scheduled_due_only_once(self):
        self.settings['mode'] = 'scheduled'
        self.make_due()
        self.assertTrue(self.engine._tick()[0])
        self.win.send_scheduled.assert_called_once()
        self.assertEqual(self.win.send_scheduled.call_args.args[:2], ('Test', '你好'))
        self.assertEqual(self.engine._tick(), (False, 'not due'))
        self.win.open_new_chat.assert_not_called()

    def test_manual_test_waits_and_counts_one_attempt(self):
        self.settings['mode'] = 'scheduled'
        event = FakeEvent(self.advance)
        self.engine._stop_event = event
        initial = self.now
        self.engine._test_guarded()
        delay = self.engine.TEST_DELAY
        self.assertEqual(event.waits, [delay])
        self.assertEqual(self.window_calls, 1)
        self.win.send_scheduled.assert_called_once()
        self.assertEqual(self.engine.schedule.last_attempt(), initial + delay)
        self.assertEqual(self.engine.schedule.next_due(self.engine.seconds), initial + delay + self.engine.seconds)
        self.assertEqual(self.win.send_scheduled.call_args.kwargs, {})
        self.win.get_state.assert_not_called()
        self.assertEqual(self.states[-1], 'test_success')

    def test_manual_test_cancel_skips_ui_and_keeps_interval(self):
        self.settings['mode'] = 'scheduled'
        event = FakeEvent(self.advance, end_after=1)
        self.engine._stop_event = event
        self.engine._test_guarded()
        self.assertEqual(self.window_calls, 0)
        self.assertIsNone(self.engine.schedule.last_attempt())
        self.win.send_scheduled.assert_not_called()

    def test_manual_test_blocks_new_chat_mode(self):
        self.assertFalse(self.engine.start_test())
        self.assertEqual(self.window_calls, 0)

    def test_manual_test_failure_not_retried(self):
        self.settings['mode'] = 'scheduled'
        self.win.send_scheduled.return_value = (False, 'mock failure')
        self.engine._stop_event = FakeEvent(self.advance)
        self.engine._test_guarded()
        self.assertEqual(self.window_calls, 1)
        self.win.send_scheduled.assert_called_once()
        self.assertEqual(self.states[-1], 'test_failed')

    def test_scheduled_needs_only_title_and_message(self):
        self.settings.update(mode='scheduled')
        self.make_due()
        self.assertTrue(self.engine._tick()[0])
        self.assertEqual(self.win.send_scheduled.call_args.args[:2], ('Test', '你好'))
        self.assertEqual(self.win.send_scheduled.call_args.kwargs, {})
        self.win.get_state.assert_not_called()

    def test_corrupt_schedule_never_scans(self):
        self.engine.schedule.path.write_text('bad')
        self.engine._run_guarded()
        self.assertEqual(self.window_calls, 0)
        self.assertEqual(self.states[-1], 'unknown')


class NewChatUiTests(unittest.TestCase):
    def setUp(self):
        self.window = types.SimpleNamespace(Name='New chat - ChatGPT', NativeWindowHandle=1)
        self.win = ChatGPTWindow(self.window)
        self.win._desktop_ready = MagicMock(return_value=(True, ''))
        self.win._user_idle = MagicMock(return_value=True)
        self.win.get_state = MagicMock(side_effect=AssertionError('must not classify work status'))
        self.button = MagicMock()
        self.edit = MagicMock()
        self.value = MagicMock()
        self.value.Value = ''
        self.value.SetValue.side_effect = lambda text: setattr(self.value, 'Value', text)
        self.edit.GetValuePattern.return_value = self.value
        self.send_button = MagicMock(IsOffscreen=False, IsEnabled=True)
        self.win._find_send_button = MagicMock(return_value=self.send_button)
        self.snap = {'complete': True, 'buttons': [self.button], 'edits': [self.edit],
                     'title': 'New chat - ChatGPT', 'limit_hint': False}
        self.win._new_chat_snapshot = MagicMock(return_value=self.snap)

    def test_new_chat_only(self):
        self.assertTrue(self.win.open_new_chat()[0])
        self.button.GetInvokePattern.return_value.Invoke.assert_called_once()
        self.value.SetValue.assert_not_called()
        self.win.get_state.assert_not_called()
        self.assertEqual(self.win._new_chat_snapshot.call_count, 1)

    def test_new_chat_sends_once_after_confirming(self):
        with patch.object(time, 'sleep'):
            self.assertTrue(self.win.open_new_chat('你好')[0])
        self.button.GetInvokePattern.return_value.Invoke.assert_called_once()
        self.value.SetValue.assert_called_once_with('你好')
        self.send_button.GetInvokePattern.return_value.Invoke.assert_called_once()
        self.win.get_state.assert_not_called()

    def test_new_chat_navigation_does_not_check_old_draft(self):
        self.value.Value = 'user draft'
        self.assertTrue(self.win.open_new_chat()[0])
        self.button.GetInvokePattern.return_value.Invoke.assert_called_once()
        self.value.SetValue.assert_not_called()

    def test_ambiguous_control_blocks(self):
        self.snap['buttons'].append(MagicMock())
        self.assertFalse(self.win.open_new_chat()[0])
        self.button.GetInvokePattern.return_value.Invoke.assert_not_called()

    def test_incomplete_scan_blocks(self):
        self.snap['complete'] = False
        self.assertFalse(self.win.open_new_chat()[0])
        self.button.GetInvokePattern.return_value.Invoke.assert_not_called()

    def test_unconfirmed_new_chat_never_sends(self):
        self.snap['title'] = 'ChatGPT'
        with patch.object(time, 'sleep'):
            self.assertFalse(self.win.open_new_chat('你好')[0])
        self.button.GetInvokePattern.return_value.Invoke.assert_called_once()
        self.value.SetValue.assert_not_called()

    def test_unavailable_editor_never_sends(self):
        self.edit.IsEnabled = False
        with patch.object(time, 'sleep'):
            self.assertFalse(self.win.open_new_chat('你好')[0])
        self.value.SetValue.assert_not_called()

    def test_limit_hint_never_sends(self):
        self.snap['limit_hint'] = True
        with patch.object(time, 'sleep'):
            self.assertFalse(self.win.open_new_chat('你好')[0])
        self.value.SetValue.assert_not_called()

    def test_recent_user_activity_does_not_block_navigation(self):
        self.win._user_idle.return_value = False
        self.assertTrue(self.win.open_new_chat()[0])
        self.button.GetInvokePattern.return_value.Invoke.assert_called_once()
        self.win._user_idle.assert_not_called()

    def test_inspection_is_read_only(self):
        self.assertTrue(self.win.inspect_new_chat()['new_chat_found'])
        self.button.GetInvokePattern.return_value.Invoke.assert_not_called()
        self.value.SetValue.assert_not_called()


class DedicatedChatTests(unittest.TestCase):
    def setUp(self):
        self.title = '刷新额度对话'
        self.win = ChatGPTWindow(types.SimpleNamespace(Name='ChatGPT', NativeWindowHandle=1))
        self.win._desktop_ready = MagicMock(return_value=(True, ''))
        self.win._user_idle = MagicMock(return_value=True)
        self.win.get_state = MagicMock(return_value=('idle', {'input_found': True}))
        self.row = MagicMock()
        self.old_edit, self.edit = MagicMock(), MagicMock()
        self.old_value, self.value = MagicMock(), MagicMock()
        self.old_value.Value = self.value.Value = ''
        self.old_edit.GetValuePattern.return_value = self.old_value
        self.edit.GetValuePattern.return_value = self.value
        self.value.SetValue.side_effect = lambda text: setattr(self.value, 'Value', text)
        self.send_button = MagicMock(IsEnabled=True, IsOffscreen=False)
        self.win._find_send_button = MagicMock(return_value=self.send_button)
        self.before = {'complete': True, 'target_rows': [self.row], 'selected_rows': [],
                       'target_headers': [], 'title': 'Other - ChatGPT', 'edits': [self.old_edit],
                       'limit_hint': False}
        self.after = dict(self.before, selected_rows=[self.row], title='ChatGPT', edits=[self.edit])
        self.win._new_chat_snapshot = MagicMock(side_effect=[self.before, self.after, self.after, self.after])
        self.ensure_running = MagicMock()

    def run_send(self):
        with patch.object(time, 'sleep'):
            return self.win.send_scheduled(self.title, '你好', self.ensure_running)

    def assert_no_actions(self):
        self.row.GetInvokePattern.return_value.Invoke.assert_not_called()
        self.old_value.SetValue.assert_not_called()
        self.value.SetValue.assert_not_called()
        self.send_button.GetInvokePattern.return_value.Invoke.assert_not_called()

    def test_switch_once_then_send_once(self):
        self.assertTrue(self.run_send()[0])
        self.row.GetInvokePattern.return_value.Invoke.assert_called_once()
        self.old_value.SetValue.assert_not_called()
        self.value.SetValue.assert_called_once_with('你好')
        self.send_button.GetInvokePattern.return_value.Invoke.assert_called_once()

    def test_already_open_does_not_navigate(self):
        self.win._new_chat_snapshot.side_effect = None
        self.win._new_chat_snapshot.return_value = self.after
        self.assertTrue(self.run_send()[0])
        self.row.GetInvokePattern.return_value.Invoke.assert_not_called()
        self.value.SetValue.assert_called_once_with('你好')

    def test_duplicate_title_blocks(self):
        self.before['target_rows'].append(MagicMock())
        self.assertFalse(self.run_send()[0])
        self.assert_no_actions()

    def test_old_draft_is_ignored_and_not_touched(self):
        self.old_value.Value = '未发送的草稿'
        self.assertTrue(self.run_send()[0])
        self.old_value.SetValue.assert_not_called()
        self.value.SetValue.assert_called_once_with('你好')
        self.row.GetInvokePattern.return_value.Invoke.assert_called_once()
        self.send_button.GetInvokePattern.return_value.Invoke.assert_called_once()

    def test_working_page_does_not_block_navigation(self):
        self.win.get_state.return_value = ('working', {'input_found': True})
        self.old_edit.IsEnabled = False
        self.assertTrue(self.run_send()[0])
        self.win.get_state.assert_not_called()
        self.row.GetInvokePattern.return_value.Invoke.assert_called_once()
        self.send_button.GetInvokePattern.return_value.Invoke.assert_called_once()

    def test_limit_hint_blocks(self):
        self.before['limit_hint'] = True
        self.assertFalse(self.run_send()[0])
        self.assert_no_actions()

    def test_unconfirmed_navigation_never_sends(self):
        self.win._new_chat_snapshot.side_effect = None
        self.win._new_chat_snapshot.return_value = self.before
        self.assertFalse(self.run_send()[0])
        self.row.GetInvokePattern.return_value.Invoke.assert_called_once()
        self.value.SetValue.assert_not_called()

    def test_unavailable_editor_after_switch_never_sends(self):
        self.edit.IsEnabled = False
        self.assertFalse(self.run_send()[0])
        self.row.GetInvokePattern.return_value.Invoke.assert_called_once()
        self.value.SetValue.assert_not_called()

    def test_sending_needs_no_model_data(self):
        with patch.object(time, 'sleep'):
            result = self.win.send_scheduled(self.title, '你好', self.ensure_running)
        self.assertTrue(result[0])
        self.value.SetValue.assert_called_once_with('你好')
        self.send_button.GetInvokePattern.return_value.Invoke.assert_called_once()
        self.win._user_idle.assert_not_called()

    def test_no_model_check_still_blocks_limit_hint(self):
        self.before['limit_hint'] = True
        with patch.object(time, 'sleep'):
            result = self.win.send_scheduled(self.title, '你好', self.ensure_running)
        self.assertFalse(result[0])
        self.assert_no_actions()

    def test_target_draft_is_replaced_by_configured_message(self):
        self.value.Value = '目标草稿'
        self.assertTrue(self.run_send()[0])
        self.value.SetValue.assert_called_once_with('你好')
        self.send_button.GetInvokePattern.return_value.Invoke.assert_called_once()

    def test_editor_recreated_after_write_does_not_require_draft_readback(self):
        replacement = MagicMock()
        replacement.GetValuePattern.return_value = None
        fresh = dict(self.after, edits=[replacement])
        self.win._new_chat_snapshot.side_effect = [self.before, self.after, fresh]
        self.assertTrue(self.run_send()[0])
        self.value.SetValue.assert_called_once_with('你好')
        replacement.GetValuePattern.assert_not_called()
        self.send_button.GetInvokePattern.return_value.Invoke.assert_called_once()

    def test_source_may_have_no_editor_at_all(self):
        self.before['edits'] = []
        self.assertTrue(self.run_send()[0])
        self.row.GetInvokePattern.return_value.Invoke.assert_called_once()
        self.value.SetValue.assert_called_once_with('你好')

    def test_send_button_shortcut_suffix_and_position(self):
        button = types.SimpleNamespace(Name='发送消息（Enter）', AutomationId='',
                                       ControlTypeName='ButtonControl', IsEnabled=True, IsOffscreen=False)
        self.assertIs(ChatGPTWindow._find_send_button(self.win, self.edit, [button]), button)

    def test_send_button_semantic_id_with_no_name(self):
        button = types.SimpleNamespace(Name='', AutomationId='composer-submit-button',
                                       ControlTypeName='ButtonControl', IsEnabled=True, IsOffscreen=False)
        self.assertIs(ChatGPTWindow._find_send_button(self.win, self.edit, [button]), button)

    def test_unrelated_send_feedback_button_not_selected(self):
        button = types.SimpleNamespace(Name='Send feedback', AutomationId='feedback',
                                       ControlTypeName='ButtonControl', IsEnabled=True, IsOffscreen=False)
        self.assertIsNone(ChatGPTWindow._find_send_button(self.win, self.edit, [button]))

    def test_disabled_send_button_not_selected(self):
        button = types.SimpleNamespace(Name='Send message', AutomationId='send-button',
                                       ControlTypeName='ButtonControl', IsEnabled=False, IsOffscreen=False)
        self.assertIsNone(ChatGPTWindow._find_send_button(self.win, self.edit, [button]))

    def test_failed_write_does_not_send_existing_content(self):
        self.value.Value = '其他内容'
        self.value.SetValue.side_effect = lambda text: None
        self.assertFalse(self.run_send()[0])
        self.send_button.GetInvokePattern.return_value.Invoke.assert_not_called()

    def test_user_activity_after_navigation_not_checked(self):
        self.win._user_idle.return_value = False
        self.assertTrue(self.run_send()[0])
        self.row.GetInvokePattern.return_value.Invoke.assert_called_once()
        self.value.SetValue.assert_called_once_with('你好')
        self.win._user_idle.assert_not_called()

    def test_locked_desktop_after_navigation_blocks(self):
        self.win._desktop_ready.side_effect = [(True, ''), (True, ''), (False, '桌面不可访问')]
        self.assertFalse(self.run_send()[0])
        self.row.GetInvokePattern.return_value.Invoke.assert_called_once()
        self.value.SetValue.assert_not_called()

    def test_target_change_after_write_never_sends(self):
        self.win._new_chat_snapshot.side_effect = [self.before, self.after, self.before]
        self.assertFalse(self.run_send()[0])
        self.value.SetValue.assert_called_once_with('你好')
        self.send_button.GetInvokePattern.return_value.Invoke.assert_not_called()

    def test_inspection_never_navigates(self):
        self.assertTrue(self.win.inspect_target(self.title)['target_found'])
        self.assert_no_actions()

    def test_spatial_scan_excludes_same_named_chat_content(self):
        def rect(l, t, r, b):
            return types.SimpleNamespace(left=l, top=t, right=r, bottom=b,
                                         width=lambda: r-l, height=lambda: b-t)
        def node(name, kind, bounds, children=(), selected=False, offscreen=False):
            return types.SimpleNamespace(Name=name, ControlTypeName=kind, IsOffscreen=offscreen,
                                         IsEnabled=True, BoundingRectangle=bounds,
                                         GetChildren=lambda: list(children),
                                         GetSelectionItemPattern=lambda: types.SimpleNamespace(IsSelected=selected))
        row = node(self.title, 'ButtonControl', rect(10, 400, 380, 430))
        content = node(self.title, 'ButtonControl', rect(550, 500, 900, 540))
        hidden = node(self.title, 'ButtonControl', rect(10, 450, 380, 480), offscreen=True)
        header = node(self.title, 'ButtonControl', rect(430, 50, 600, 80))
        root = node('ChatGPT', 'WindowControl', rect(0, 0, 2000, 1200), (row, content, hidden, header))
        actual = ChatGPTWindow(root)._new_chat_snapshot(target_title=self.title)
        self.assertTrue(actual['complete'])
        self.assertEqual(actual['target_rows'], [row])
        self.assertEqual(actual['target_headers'], [header])
        self.assertTrue(ChatGPTWindow._is_dedicated_open(actual, self.title))


if __name__ == '__main__':
    unittest.main()

