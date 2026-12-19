# -*- coding: utf-8 -*-
"""ChatGPT 桌面版窗口封装：定位窗口、读取会话和额度提示、发送消息。"""
import ctypes
import ctypes.wintypes as wt
import time
import re

import uiautomation as auto

import config

_user32 = ctypes.windll.user32
_kernel32 = ctypes.windll.kernel32
_psapi = ctypes.windll.psapi

NEW_CHAT_NAMES = {'new chat', 'new conversation', '新建聊天', '新聊天', '新建对话', '新对话'}
SEND_BUTTON_NAMES = {'send', 'send message', 'send prompt', 'submit message',
                     '发送', '发送消息', '发送提示', '发送提示词', '提交消息'}
SEND_BUTTON_IDS = {'sendbutton', 'sendmessagebutton', 'composersubmitbutton',
                   'composersendbutton', 'submitmessagebutton'}
CONVERSATION_ROW_TYPES = {'ButtonControl', 'HyperlinkControl', 'ListItemControl',
                          'TreeItemControl', 'TabItemControl', 'DataItemControl',
                          'MenuItemControl'}


def _silence_uiautomation_logger():
    """禁用 uiautomation 向 stdout 打印横幅/调试信息。

    pythonw / PyInstaller --noconsole 环境下 sys.stdout 为 None 或管道，
    其 ResetConsoleColor 里的 sys.stdout.flush() 会直接抛 OSError 杀死线程，
    必须在任何工作线程启动前静默。
    """
    try:
        noop = staticmethod(lambda *args, **kwargs: None)
        auto.Logger.Write = noop
        auto.Logger.WriteLine = noop
        auto.Logger.ColorfullyWrite = noop
    except Exception:
        pass


_silence_uiautomation_logger()


def process_image_name(pid):
    """按 pid 取进程映像路径（设备路径），失败返回空串。"""
    handle = _kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return ''
    try:
        buf = ctypes.create_unicode_buffer(260)
        size = wt.DWORD(260)
        _psapi.GetProcessImageFileNameW(handle, buf, ctypes.byref(size))
        return buf.value
    finally:
        _kernel32.CloseHandle(handle)


def find_chatgpt_window():
    """按 类名 + 标题关键字 + 进程名 + 可见 找 ChatGPT 主窗口，排除同名浏览器标签页。

    注意：最小化的窗口 UIA 矩形为 0x0（如 Typora/Edge 最小化时），
    因此可见性用 win32 IsWindowVisible 判定，不能依赖 UIA 矩形尺寸。
    """
    root = auto.GetRootControl()
    matches = []
    for w in root.GetChildren():
        try:
            if w.ControlTypeName != 'WindowControl' or w.ClassName != config.WINDOW_CLASS:
                continue
            if config.WINDOW_NAME_KEYWORD not in (w.Name or ''):
                continue
            if not _user32.IsWindowVisible(w.NativeWindowHandle):
                continue
            image = process_image_name(w.ProcessId).lower()
            if image.rsplit('\\', 1)[-1] != config.PROCESS_NAME.lower():
                continue
            matches.append(w)
        except Exception:
            continue
    return matches[0] if len(matches) == 1 else None


class ChatGPTWindow:

    def __init__(self, window):
        self.window = window

    @classmethod
    def find(cls):
        window = find_chatgpt_window()
        return cls(window) if window else None

    # ------------------------------------------------------------------ #
    def _walk(self, on_node, max_depth=40):
        def rec(ctrl, depth):
            if depth > max_depth:
                return
            try:
                go_on = on_node(ctrl)
            except Exception:
                go_on = True
            if not go_on:
                return
            try:
                children = ctrl.GetChildren()
            except Exception:
                return
            for ch in children:
                rec(ch, depth + 1)
        rec(self.window, 0)

    @staticmethod
    def _desktop_ready(hwnd):
        """Never focus or restore the user's window, nor act on a locked desktop."""
        if _user32.IsIconic(hwnd):
            return False, '窗口已最小化'
        _user32.OpenInputDesktop.restype = ctypes.c_void_p
        desktop = _user32.OpenInputDesktop(0, False, 0x0001)
        if not desktop:
            return False, '桌面不可访问'
        try:
            name = ctypes.create_unicode_buffer(256)
            needed = wt.DWORD()
            if not _user32.GetUserObjectInformationW(ctypes.c_void_p(desktop), 2, name, ctypes.sizeof(name), ctypes.byref(needed)) or name.value.lower() != 'default':
                return False, '桌面已锁定或不可确认'
        finally:
            _user32.CloseDesktop(ctypes.c_void_p(desktop))
        return True, ''

    @staticmethod
    def _new_title(title):
        value = (title or '').strip().casefold()
        if value.startswith('chatgpt - '):
            value = value[len('chatgpt - '):]
        if value.endswith(' - chatgpt'):
            value = value[:-len(' - chatgpt')]
        return value in NEW_CHAT_NAMES

    def _new_chat_snapshot(self, target_title=''):
        """Single, bounded scan of visible controls. Timeout/ambiguity fails closed."""
        buttons, edits, send_buttons = [], [], []
        target_rows, selected_rows, target_headers = [], [], []
        complete = True
        limit_hint = False
        # Conversation navigation is restricted to visible, exact-name rows
        # in the left sidebar; never invoke a message or search result by text.
        window_rect = None
        sidebar_edge = None
        if target_title:
            try:
                window_rect = self.window.BoundingRectangle
                if window_rect.width() > 0:
                    sidebar_edge = window_rect.left + min(window_rect.width() * .32, 440)
            except Exception:
                pass
        stack = [(self.window, 0)]
        count = 0
        deadline = time.monotonic() + 8
        while stack:
            if count >= 5000 or time.monotonic() >= deadline:
                complete = False
                break
            ctrl, depth = stack.pop()
            if depth > 40:
                complete = False
                continue
            count += 1
            try:
                ctype = ctrl.ControlTypeName
                name = (ctrl.Name or '').strip()
                if not ctrl.IsOffscreen:
                    if ctype in ('TextControl', 'DocumentControl') and any(key.casefold() in name.casefold() for key in config.LIMIT_KEYWORDS):
                        limit_hint = True
                    if ctype in ('ButtonControl', 'HyperlinkControl', 'MenuItemControl') and ctrl.IsEnabled and name.casefold() in NEW_CHAT_NAMES:
                        buttons.append(ctrl)
                    if ctype == 'ButtonControl':
                        # Keep visible buttons for semantic matching and
                        # diagnostics; an icon may have an ID but no name.
                        send_buttons.append(ctrl)
                    if ctype == 'EditControl':
                        r = ctrl.BoundingRectangle
                        if r.width() > 200 and r.top > 120 and not any(k in name.casefold() for k in ('地址', '搜索', 'search', 'address')):
                            edits.append(ctrl)
                    if target_title and name == target_title and sidebar_edge is not None:
                        r = ctrl.BoundingRectangle
                        in_sidebar = (r.width() > 0 and r.height() > 0 and
                                      r.left >= window_rect.left and
                                      (r.left + r.right) / 2 <= sidebar_edge and
                                      r.top >= window_rect.top + 85)
                        if in_sidebar and ctype in CONVERSATION_ROW_TYPES and ctrl.IsEnabled:
                            target_rows.append(ctrl)
                            try:
                                if ctrl.GetSelectionItemPattern().IsSelected:
                                    selected_rows.append(ctrl)
                            except Exception:
                                pass
                        # Some clients expose the current conversation in the
                        # top header rather than a selected sidebar item.
                        if (ctype in ('ButtonControl', 'TextControl', 'HeaderItemControl') and
                                r.width() > 0 and r.height() > 0 and
                                r.left >= window_rect.left + min(window_rect.width() * .20, 360) and
                                window_rect.top <= r.top <= window_rect.top + 110):
                            target_headers.append(ctrl)
                children = ctrl.GetChildren()
                stack.extend((child, depth + 1) for child in reversed(children))
            except Exception:
                complete = False
        return {'complete': complete, 'buttons': buttons, 'edits': edits,
                'title': self.window.Name, 'limit_hint': limit_hint,
                'target_rows': target_rows, 'selected_rows': selected_rows, 'target_headers': target_headers,
                'send_buttons': send_buttons}

    @staticmethod
    def _composer(data):
        """Only identify a writable editor; never examine its old draft."""
        if not data['complete'] or len(data['edits']) != 1:
            return None
        edit = data['edits'][0]
        return edit if edit.IsEnabled else None

    def inspect_new_chat(self):
        """Read-only diagnostic; no draft-content or working-state checks."""
        data = self._new_chat_snapshot()
        return {'window_title': data['title'],
                'new_chat_found': data['complete'] and len(data['buttons']) == 1,
                'composer_found': self._composer(data) is not None,
                'complete': data['complete']}

    def _write_and_send(self, data, target_title, text, matches_target, ensure_running):
        """One write, one immediate write confirmation, one post-write target scan.

        The user explicitly opted into overwriting the destination composer.
        The unrelated source conversation composer is never read or changed.
        """
        edit = self._composer(data)
        if edit is None:
            return False, '已定位目标会话，但无法唯一识别可用输入框'
        value = edit.GetValuePattern()
        if value is None:
            return False, '目标输入框不支持 UIA 文本写入'
        hwnd = self.window.NativeWindowHandle
        ensure_running()
        if not self._desktop_ready(hwnd)[0] or not matches_target(data) or data['limit_hint']:
            return False, '桌面不可访问或目标不明确；未发送'
        # Overwrite only the confirmed destination composer. Do not read a
        # replacement editor/value after Chromium recreates its DOM control.
        value.SetValue(text)
        if value.Value.strip() != text:
            return False, '目标输入框写入校验失败；未调用发送按钮'
        ensure_running()
        fresh = self._new_chat_snapshot(target_title)
        if not matches_target(fresh) or fresh['limit_hint']:
            return False, '写入后目标会话无法确认，或出现额度提示；未发送'
        # Use the current editor bounds if available, rather than requiring the
        # newly created accessibility editor to expose the previously written value.
        active_edit = fresh['edits'][0] if len(fresh['edits']) == 1 else edit
        button = self._find_send_button(active_edit, fresh.get('send_buttons'))
        if button is None or button.IsOffscreen or not button.IsEnabled:
            return False, '消息已写入，但无法识别唯一可用的发送按钮；' + self._send_diagnostic(active_edit, fresh.get('send_buttons', []))
        invoke = button.GetInvokePattern()
        if invoke is None:
            return False, '消息已写入，但发送按钮不支持安全调用'
        ensure_running()
        if not self._desktop_ready(hwnd)[0]:
            return False, '桌面不可访问；未发送'
        invoke.Invoke()
        return True, '已调用发送按钮（请在目标会话确认服务器是否接收）'

    def open_new_chat(self, text='', ensure_running=lambda: None):
        """Navigate once and, optionally, send in the verified new chat."""
        try:
            hwnd = self.window.NativeWindowHandle
            ready, detail = self._desktop_ready(hwnd)
            if not ready:
                return False, detail + '；本周期跳过'
            data = self._new_chat_snapshot()
            if not data['complete'] or len(data['buttons']) != 1:
                return False, '无法唯一确认新建对话按钮；本周期跳过'
            if data['limit_hint']:
                return False, '当前存在额度提示；本周期跳过'
            invoke = data['buttons'][0].GetInvokePattern()
            if invoke is None:
                return False, '新建对话按钮不支持安全调用'
            ensure_running()
            if not self._desktop_ready(hwnd)[0]:
                return False, '桌面不可访问；本周期跳过'
            invoke.Invoke()
            if not text:
                return True, '已调用新建对话按钮（未发送消息）'
            def matches(snapshot):
                return snapshot['complete'] and self._new_title(snapshot['title'])
            for _ in range(3):
                time.sleep(0.8)
                ensure_running()
                if not self._desktop_ready(hwnd)[0]:
                    return False, '已请求新建对话；桌面不可访问，未发送'
                data = self._new_chat_snapshot()
                if matches(data) and self._composer(data) is not None and not data['limit_hint']:
                    return self._write_and_send(data, '', text, matches, ensure_running)
            return False, '已请求新建对话；无法确认新会话或可用输入框，未发送'
        except Exception as exc:
            return False, f'新建对话操作未完成：{type(exc).__name__}: {exc}'

    @staticmethod
    def _button_identity(ctrl):
        name = (ctrl.Name or '').strip().casefold()
        # Accessibility labels frequently include a keyboard shortcut.
        name = re.sub(r'\s*[（(][^）)]*(?:enter|return|回车|↵)[^）)]*[）)]\s*$', '', name).strip()
        try:
            aid = re.sub(r'[^a-z0-9]', '', (ctrl.AutomationId or '').casefold())
        except Exception:
            aid = ''
        return name, aid

    @staticmethod
    def _near_composer(ctrl, edit):
        try:
            er, r = edit.BoundingRectangle, ctrl.BoundingRectangle
            return (r.right >= er.left and r.left <= er.right + 300 and
                    r.bottom >= er.top - 160 and r.top <= er.bottom + 300)
        except Exception:
            return False

    def _find_send_button(self, edit, candidates=None):
        """Prefer exact send-button semantics; geometry only disambiguates."""
        found = []
        def on_node(ctrl):
            try:
                if ctrl.ControlTypeName == 'ButtonControl' and ctrl.IsEnabled and not ctrl.IsOffscreen:
                    name, aid = self._button_identity(ctrl)
                    if name in SEND_BUTTON_NAMES or aid in SEND_BUTTON_IDS:
                        found.append(ctrl)
            except Exception:
                pass
            return True
        if candidates is None:
            self._walk(on_node)
        else:
            for ctrl in candidates:
                on_node(ctrl)
        if len(found) == 1:
            return found[0]
        near = [ctrl for ctrl in found if self._near_composer(ctrl, edit)]
        return near[0] if len(near) == 1 else None

    def _send_diagnostic(self, edit, candidates):
        """Log only nearby control metadata (never read draft or chat text)."""
        rows = []
        for ctrl in candidates:
            if len(rows) >= 12:
                break
            try:
                if self._near_composer(ctrl, edit):
                    name, aid = self._button_identity(ctrl)
                    rows.append(f'{name[:60] or "无名称"}/{aid[:60] or "无ID"}/' + ('可用' if ctrl.IsEnabled else '禁用'))
            except Exception:
                continue
        return '输入框附近按钮：' + ('；'.join(rows) if rows else '未读取到')

    @staticmethod
    def _is_dedicated_open(data, title):
        if not data['complete'] or len(data['target_rows']) > 1:
            return False
        name = (data['title'] or '').strip()
        return (name in (title, f'{title} - ChatGPT', f'ChatGPT - {title}') or
                len(data['selected_rows']) == 1 or len(data['target_headers']) == 1)

    @staticmethod
    def _row_action(row):
        """Invoke a semantic conversation row, never coordinate/keyboard click."""
        try:
            pattern = row.GetInvokePattern()
            if pattern is not None:
                return pattern.Invoke
        except Exception:
            pass
        try:
            pattern = row.GetSelectionItemPattern()
            if pattern is not None:
                return pattern.Select
        except Exception:
            pass
        return None

    def inspect_target(self, title=''):
        """Read-only diagnostic of the named sidebar target (no navigation)."""
        data = self._new_chat_snapshot(target_title=title)
        opened = bool(title and self._is_dedicated_open(data, title))
        found = data['complete'] and len(data['target_rows']) == 1
        return {'window_title': data['title'], 'selected': [title] if opened else [],
                'target_title': title, 'target_open': opened, 'target_found': found,
                'target_ambiguous': len(data['target_rows']) > 1,
                'complete': data['complete'], 'composer_found': self._composer(data) is not None}

    def send_message(self, text):
        return False, '旧版键盘/剪贴板发送接口已禁用'

    def send_scheduled(self, title, text, reserve):
        """Switch to the named dedicated chat, overwrite its composer, send once."""
        try:
            title, text = title.strip(), text.strip()
            if not title or not text or title.casefold() in ('chatgpt', 'new chat', '新聊天', '新建聊天', '新建对话', '新对话'):
                return False, '请使用唯一的专用会话名称，并配置消息'
            def matches(data):
                return self._is_dedicated_open(data, title)
            hwnd = self.window.NativeWindowHandle
            ready, detail = self._desktop_ready(hwnd)
            if not ready:
                return False, detail + '；本周期跳过'
            data = self._new_chat_snapshot(title)
            if not data['complete'] or data['limit_hint']:
                return False, '当前界面不可完整确认或存在额度提示；本周期跳过'
            if not self._is_dedicated_open(data, title):
                if len(data['target_rows']) != 1:
                    return False, '侧栏专用会话未找到或标题不唯一；请确认置顶标题及侧栏可见'
                navigate = self._row_action(data['target_rows'][0])
                if navigate is None:
                    return False, '专用会话控件不支持安全切换'
                reserve()
                if not self._desktop_ready(hwnd)[0]:
                    return False, '桌面不可访问；未切换'
                navigate()
                for _ in range(3):
                    time.sleep(0.8)
                    reserve()
                    if not self._desktop_ready(hwnd)[0]:
                        return False, '已请求切换；桌面不可访问，未发送'
                    data = self._new_chat_snapshot(title)
                    if matches(data) and not data['limit_hint'] and self._composer(data) is not None:
                        break
                else:
                    return False, '已请求切换；无法确认专用会话或可用输入框，未发送'
            if not matches(data) or data['limit_hint']:
                return False, '无法确认专用会话；未发送'
            return self._write_and_send(data, title, text, matches, reserve)
        except Exception as exc:
            return False, f'发送未完成：{type(exc).__name__}: {exc}'
