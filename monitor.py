"""Low-power scheduler: no UI Automation calls between due times."""
import threading
from contextlib import contextmanager
from datetime import datetime
from paths import APP_DIR
from schedule import IntervalSchedule

STATE_TEXT = {'waiting': '定时等待中', 'executing': '正在执行本次任务',
              'test_wait': '等待测试发送', 'test_success': '测试发送已调用', 'test_failed': '测试未完成',
              'success': '上次任务已执行', 'failed': '上次任务未完成',
              'unknown': '计时异常，已停止', 'not_found': '未找到 ChatGPT 桌面窗口',
              'limited': '检测到额度提示', 'working': '检测到工作状态',
              'idle': '检测空闲，待核验', 'stopped': '已停止'}


@contextmanager
def real_window():
    """Import and initialize UIA only for a due or explicit diagnostic action."""
    import uiautomation as auto
    from chatgpt_ui import ChatGPTWindow
    auto.InitializeUIAutomationInCurrentThread()
    try:
        yield ChatGPTWindow.find()
    finally:
        auto.UninitializeUIAutomationInCurrentThread()


class MonitorEngine:
    # A bounded LOCAL wall-clock wait handles sleep/wake and clock changes.
    # It does not read UI, logs, or the state file during the wait.
    MAX_WAIT = 300
    TEST_DELAY = 1

    def __init__(self, settings, on_state=None, on_log=None, window_context=None):
        self.settings = settings
        self.on_state = on_state or (lambda state, info: None)
        self.on_log = on_log or (lambda message: None)
        self.schedule = IntervalSchedule(APP_DIR / 'schedule_state.json')
        self.window_context = window_context or real_window
        self._send_lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread = None
        self.last_state = None
        self.cached_due = None

    @property
    def running(self):
        return self._thread is not None and self._thread.is_alive()

    @property
    def seconds(self):
        return min(168, max(1, self.settings.get('schedule_hours', 5))) * 3600

    def _state(self, state, detail=''):
        self.last_state = state
        self.on_state(state, {'detail': detail, 'next_due': self.cached_due})

    def start(self):
        if self.running:
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run_guarded, daemon=True)
        self._thread.start()

    def start_test(self):
        """Explicit, user-confirmed dedicated-chat test; never starts a periodic loop."""
        if self.running or self.settings.get('mode') != 'scheduled':
            return False
        if any(not self.settings.get(key, '').strip() for key in ('target_title', 'send_text')):
            return False
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._test_guarded, daemon=True)
        self._thread.start()
        return True

    def _test_guarded(self):
        try:
            self._state('test_wait', '确认后立即尝试一次；请保持 ChatGPT 窗口和侧栏打开。')
            if self._stop_event.wait(self.TEST_DELAY):
                self.on_log('测试已取消，未执行发送。')
                return
            with self._send_lock:
                if self._stop_event.is_set():
                    return
                # The manually confirmed test counts as one attempt, so an
                # imminent normal interval cannot immediately send a second time.
                self.schedule.ensure_started()
                self.schedule.reserve()
                self.cached_due = self.schedule.next_due(self.seconds)
                self._state('executing', '正在执行单次测试；定位会话，直接写入并识别发送控件。')
                with self.window_context() as win:
                    if win is None:
                        result = (False, '未找到 ChatGPT 桌面窗口')
                    elif self._stop_event.is_set():
                        result = (False, '测试已停止')
                    else:
                        result = self._scheduled_send(win)
                ok, detail = result
                self._state('test_success' if ok else 'test_failed', detail)
                self.on_log(f'单次测试：{detail}；下次最早尝试 {datetime.fromtimestamp(self.cached_due):%Y-%m-%d %H:%M:%S}')
        except Exception as exc:
            detail = f'测试异常：{type(exc).__name__}: {exc}'
            self._state('test_failed', detail)
            self.on_log(detail)
        finally:
            self._stop_event.set()

    def stop(self):
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=10)
            if not self._thread.is_alive():
                self._thread = None

    def run(self):
        self._stop_event.clear()
        self._run_guarded()

    def send_once(self):
        """Compatibility entry: check due time first, never force an extra action."""
        try:
            self.schedule.ensure_started()
            return self._tick()
        except Exception as exc:
            return False, f'计时或执行异常：{type(exc).__name__}: {exc}'

    def _run_guarded(self):
        try:
            self.schedule.ensure_started()
            self.cached_due = self.schedule.next_due(self.seconds)
            self._state('waiting', '定时等待中，不扫描 ChatGPT 界面。')
            while not self._stop_event.is_set():
                remaining = self.cached_due - self.schedule.clock()
                if remaining > 0:
                    self._stop_event.wait(min(self.MAX_WAIT, remaining))
                    continue
                self._tick()
                self.cached_due = self.schedule.next_due(self.seconds)
        except Exception as exc:
            self._state('unknown', f'计时文件或调度异常：{type(exc).__name__}: {exc}')
            self.on_log(f'调度已停止：{type(exc).__name__}: {exc}')
        finally:
            self._stop_event.set()

    def _tick(self):
        """One due attempt at most. Even a skipped or failed attempt is recorded."""
        with self._send_lock:
            if self._stop_event.is_set():
                return False, '定时任务已停止'
            if not self.schedule.due(self.seconds):
                self.cached_due = self.schedule.next_due(self.seconds)
                return False, 'not due'
            # Persist BEFORE loading/locating UI. Missing windows also wait until
            # the next cycle instead of repeatedly scanning.
            self.schedule.reserve()
            self.cached_due = self.schedule.next_due(self.seconds)
            self._state('executing', '已到期，正在执行一次操作。')
            try:
                with self.window_context() as win:
                    if win is None:
                        result = (False, '未找到 ChatGPT 桌面窗口；本周期跳过。')
                    elif self._stop_event.is_set():
                        result = (False, '任务已停止')
                    elif self.settings.get('mode') == 'new_chat':
                        # Never classify the previous conversation's working state.
                        send = self.settings.get('new_chat_send', False)
                        text = self.settings.get('send_text', '').strip() if send else ''
                        if send and not text:
                            result = (False, '新建后发送需配置内容')
                        else:
                            result = win.open_new_chat(text, self._ensure_running)
                    else:
                        result = self._scheduled_send(win)
            except Exception as exc:
                result = (False, f'执行失败：{type(exc).__name__}: {exc}')
            ok, detail = result
            self._state('success' if ok else 'failed', detail)
            self.on_log(f'{detail}；下次最早尝试 {datetime.fromtimestamp(self.cached_due):%Y-%m-%d %H:%M:%S}')
            return result

    def _ensure_running(self):
        if self._stop_event.is_set():
            raise RuntimeError('任务已停止')

    def _scheduled_send(self, win):
        # Do not classify work state or recent user input. The UI adapter
        # validates the actual destination, composer and send control.
        title = self.settings.get('target_title', '').strip()
        text = self.settings.get('send_text', '').strip()
        if not title or not text:
            return False, '请先配置专用会话和发送内容'
        return win.send_scheduled(title, text, self._ensure_running)
