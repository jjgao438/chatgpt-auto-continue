"""Windows management dashboard. Starts stopped and never sends on inspection."""
import queue
import threading
import tkinter as tk
from tkinter import ttk, messagebox
from datetime import datetime
import os
import time
import importlib.util

import config
from schedule import IntervalSchedule
from paths import APP_DIR
from version import __version__
from single_instance import single_instance
from applog import setup_logging


class Dashboard:
    def __init__(self, root):
        self.root = root
        self.log = setup_logging(console=False)
        self.events = queue.Queue()
        self.settings = config.load_settings()
        if self.settings.get('mode') not in ('new_chat', 'scheduled'):
            self.settings['mode'] = 'new_chat'
        self.settings.update(auto_start=False, prevent_sleep=False)
        self.engine = None
        self.schedule = IntervalSchedule(APP_DIR / 'schedule_state.json')
        self.busy = False
        self.closing = False
        self.deps_error = None
        self.last_attempt = None
        self.due_at = None
        self.timing_error = False
        try:
            from monitor import MonitorEngine, STATE_TEXT
            self.engine = MonitorEngine(self.settings, self.on_state, self.on_log)
            self.state_text = STATE_TEXT
            if importlib.util.find_spec('uiautomation') is None:
                self.deps_error = 'uiautomation'
        except ImportError as exc:
            self.deps_error = str(exc)
            self.state_text = {}
        root.title(f'ChatGPT 自动继续 · {__version__}')
        root.geometry('1000x760')
        root.minsize(840, 690)
        root.configure(bg='#eef2f6')
        root.protocol('WM_DELETE_WINDOW', self.close)
        style = ttk.Style(root)
        style.theme_use('clam')
        style.configure('TFrame', background='#eef2f6')
        style.configure('TLabel', background='#eef2f6', foreground='#26374a', font=('Microsoft YaHei UI', 10))
        style.configure('Title.TLabel', font=('Microsoft YaHei UI', 21, 'bold'), foreground='#13283d')
        style.configure('Card.TLabel', font=('Microsoft YaHei UI', 15, 'bold'), foreground='#173b63')
        style.configure('TLabelframe', background='#eef2f6', padding=12)
        style.configure('TLabelframe.Label', background='#eef2f6', foreground='#173b63', font=('Microsoft YaHei UI', 11, 'bold'))
        style.configure('TButton', padding=8, font=('Microsoft YaHei UI', 10))
        style.configure('Primary.TButton', background='#176b87', foreground='white')
        style.map('Primary.TButton', background=[('active', '#11566d'), ('disabled', '#9caeba')])
        outer = ttk.Frame(root, padding=18)
        outer.pack(fill='both', expand=True)
        outer.columnconfigure(0, weight=1)
        outer.rowconfigure(4, weight=1)
        ttk.Label(outer, text='ChatGPT 定时助手', style='Title.TLabel').grid(row=0, column=0, sticky='w')
        top = ttk.LabelFrame(outer, text='运行状态')
        top.grid(row=1, column=0, sticky='ew', pady=(12, 8))
        for i in range(3): top.columnconfigure(i, weight=1)
        self.state = tk.StringVar(value='已停止' if not self.deps_error else '缺少运行依赖')
        self.last = tk.StringVar(value='—')
        self.next = tk.StringVar(value='—')
        for i, (label, var) in enumerate([('监测状态', self.state), ('上次尝试', self.last), ('下次最早尝试', self.next)]):
            ttk.Label(top, text=label).grid(row=0, column=i, sticky='w', padx=8)
            ttk.Label(top, textvariable=var, style='Card.TLabel').grid(row=1, column=i, sticky='w', padx=8, pady=(3, 8))
        self.detail = tk.StringVar(value='尚未启动。到期前不读取 ChatGPT 界面。')
        ttk.Label(top, textvariable=self.detail, wraplength=850).grid(row=2, column=0, columnspan=3, sticky='w', padx=8)
        settings = ttk.LabelFrame(outer, text='定时操作设置')
        settings.grid(row=2, column=0, sticky='ew', pady=8)
        settings.columnconfigure(1, weight=1)
        self.title_var = tk.StringVar(value=self.settings['target_title'])
        self.text_var = tk.StringVar(value=self.settings['send_text'])
        self.hours_var = tk.StringVar(value=str(self.settings['schedule_hours']))
        self.mode_var = tk.StringVar(value='新建对话' if self.settings['mode'] == 'new_chat' else '继续专用会话')
        self.send_var = tk.BooleanVar(value=self.settings.get('new_chat_send', False))
        ttk.Label(settings, text='定时模式').grid(row=0, column=0, sticky='w', pady=4)
        self.mode_box = ttk.Combobox(settings, textvariable=self.mode_var, values=('新建对话', '继续专用会话'), state='readonly')
        self.mode_box.grid(row=0, column=1, sticky='ew', padx=10, pady=4)
        self.mode_box.bind('<<ComboboxSelected>>', lambda e: self.refresh_controls())
        self.send_check = ttk.Checkbutton(settings, text='新建后发送自定义内容（可能消耗额度）', variable=self.send_var, command=self.refresh_controls)
        self.send_check.grid(row=1, column=1, sticky='w', padx=10, pady=4)
        ttk.Label(settings, text='置顶会话完整标题').grid(row=2, column=0, sticky='w', pady=4)
        self.title_box = ttk.Combobox(settings, textvariable=self.title_var)
        self.title_box.grid(row=2, column=1, sticky='ew', padx=10, pady=4)
        ttk.Label(settings, text='发送内容').grid(row=3, column=0, sticky='w', pady=4)
        self.text_box = ttk.Entry(settings, textvariable=self.text_var)
        self.text_box.grid(row=3, column=1, sticky='ew', padx=10, pady=4)
        ttk.Label(settings, text='定时间隔').grid(row=4, column=0, sticky='w', pady=4)
        times = ttk.Frame(settings); times.grid(row=4, column=1, sticky='w', padx=10)
        self.hours_box = ttk.Spinbox(times, from_=1, to=168, textvariable=self.hours_var, width=7)
        self.hours_box.pack(side='left'); ttk.Label(times, text='小时（仅到期时操作）').pack(side='left', padx=4)
        actions = ttk.Frame(outer)
        actions.grid(row=3, column=0, sticky='ew', pady=(5, 10))
        self.inspect_button = ttk.Button(actions, text='检查当前目标', command=self.inspect)
        self.inspect_button.pack(side='left', padx=(0, 8))
        self.test_button = ttk.Button(actions, text='测试发送一次', command=self.test_send)
        self.test_button.pack(side='left', padx=8)
        self.start_button = ttk.Button(actions, text='开始监测', style='Primary.TButton', command=self.start)
        self.start_button.pack(side='left', padx=8)
        self.stop_button = ttk.Button(actions, text='停止监测', command=self.stop)
        self.stop_button.pack(side='left', padx=8)
        ttk.Button(actions, text='保存设置', command=self.save).pack(side='left', padx=8)
        ttk.Button(actions, text='日志文件夹', command=lambda: os.startfile(APP_DIR / config.LOG_DIR)).pack(side='right')
        history = ttk.LabelFrame(outer, text='运行记录')
        history.grid(row=4, column=0, sticky='nsew')
        history.columnconfigure(0, weight=1); history.rowconfigure(0, weight=1)
        self.history = tk.Text(history, bg='#ffffff', fg='#283c4d', font=('Microsoft YaHei UI', 10), height=7, wrap='word', relief='flat', state='disabled')
        self.history.grid(row=0, column=0, sticky='nsew')
        scrollbar = ttk.Scrollbar(history, command=self.history.yview); scrollbar.grid(row=0, column=1, sticky='ns')
        self.history.configure(yscrollcommand=scrollbar.set)
        if self.deps_error:
            self.detail.set('缺少依赖，请运行 install.cmd 后重新打开。')
            self.on_log('依赖未安装：' + self.deps_error)
        self.refresh_controls()
        self.refresh_timing()
        self.update_view()

    def on_log(self, message):
        self.log.info(message)
        self.events.put(('log', str(message)))

    def on_state(self, state, info):
        self.events.put(('state', (state, info)))

    def refresh_controls(self):
        running = self.engine is not None and self.engine.running
        self.start_button.configure(state='disabled' if running or self.busy or self.deps_error else 'normal')
        self.stop_button.configure(state='normal' if running and not self.busy else 'disabled')
        self.inspect_button.configure(state='disabled' if running or self.busy or self.deps_error else 'normal')
        locked = running or self.busy
        new = self.mode_var.get() == '新建对话'
        self.test_button.configure(state='disabled' if locked or self.deps_error or new else 'normal')
        self.mode_box.configure(state='disabled' if locked else 'readonly')
        self.send_check.configure(state='disabled' if locked or not new else 'normal')
        self.title_box.configure(state='disabled' if locked or new else 'normal')
        disabled = locked or (new and not self.send_var.get())
        self.text_box.configure(state='disabled' if disabled else 'normal')
        self.hours_box.configure(state='disabled' if locked else 'normal')

    def save(self):
        if self.busy or (self.engine and self.engine.running):
            messagebox.showinfo('提示', '请先停止监测再修改设置。'); return False
        try:
            hours = int(self.hours_var.get())
            title, text = self.title_var.get().strip(), self.text_var.get().strip()
            new = self.mode_var.get() == '新建对话'
            send = self.send_var.get()
            if not 1 <= hours <= 168:
                raise ValueError('间隔需为 1–168 小时。')
            if (not new or send) and not text:
                raise ValueError('请填写发送内容。')
            if not new and (not title or title.casefold() in ('chatgpt', 'new chat', '新聊天', '新建聊天', '新建对话', '新对话')):
                raise ValueError('专用会话模式需使用唯一的会话标题。')
            candidate = dict(self.settings, target_title=title, send_text=text,
                              schedule_hours=hours, mode='new_chat' if new else 'scheduled', new_chat_send=send,
                              auto_start=False)
            config.save_settings(candidate); self.settings.update(candidate)
            self.refresh_timing()
            self.on_log('设置已保存。')
            return True
        except (ValueError, OSError) as exc:
            messagebox.showerror('无法保存', str(exc)); return False

    def inspect(self):
        self.busy = True; self.refresh_controls(); self.detail.set('正在读取窗口信息（不会发送）…')
        new = self.mode_var.get() == '新建对话'
        title = self.title_var.get().strip()
        def work():
            try:
                import uiautomation as auto
                from chatgpt_ui import ChatGPTWindow
                auto.InitializeUIAutomationInCurrentThread()
                try:
                    win = ChatGPTWindow.find()
                    result = (win.inspect_new_chat() if new else win.inspect_target(title)) if win else None
                finally:
                    auto.UninitializeUIAutomationInCurrentThread()
                self.events.put(('inspect', result))
            except Exception as exc:
                self.events.put(('inspect_error', str(exc)))
        threading.Thread(target=work, daemon=True).start()

    def start(self):
        if not self.engine or self.engine.running or not self.save(): return
        new = self.settings['mode'] == 'new_chat'
        action = ('定时新建对话；开启后发送自定义消息。' if self.settings.get('new_chat_send') else '定时新建对话；不发送消息。') if new else f'到期时自动定位「{self.settings["target_title"]}」，不检查正在工作、键鼠活动或旧草稿；直接写入配置内容并发送。'
        if not messagebox.askyesno('启动定时任务', action + '\n首次启动从现在起计时，到期再尝试。该操作不能刷新服务端额度，且可能切换当前界面、覆盖目标会话中的未发送草稿。是否启动？'): return
        self.engine.last_state = None
        self.engine.start(); self.state.set('定时等待中'); self.on_log('定时任务已启动'); self.refresh_controls()

    def test_send(self):
        if not self.engine or self.engine.running or self.mode_var.get() == '新建对话' or not self.save():
            return
        title = self.settings['target_title']
        text = self.settings['send_text']
        message = (f'专用会话：{title}\n实际发送内容：{text}\n\n'
                   '确认后立即尝试一次（约1秒），不会检查工作状态或键鼠活动。请保持 ChatGPT 客户端和侧栏打开。'
                   '\n将直接写入配置的消息，可能覆盖专用会话中已有的未发送内容。测试尝试会重新开始定时间隔，不会自动重复。'
                   '\n发送可能消耗额度，不会刷新或绕过服务端限制。是否开始测试？')
        if not messagebox.askyesno('确认真实测试发送', message):
            return
        if self.engine.start_test():
            self.state.set('等待测试发送')
            self.on_log('用户已确认单次发送测试，立即尝试。')
            self.refresh_controls()

    def stop(self):
        if not self.engine: return
        self.busy = True; self.detail.set('正在停止…'); self.refresh_controls()
        def work():
            self.engine.stop(); self.events.put(('stopped', not self.engine.running))
        threading.Thread(target=work, daemon=True).start()

    def refresh_timing(self):
        """Read disk only on setup, state changes and explicit configuration."""
        try:
            self.last_attempt, self.due_at = self.schedule.display_times(max(1, int(self.settings['schedule_hours'])) * 3600)
            self.timing_error = False
        except Exception:
            self.timing_error = True

    @staticmethod
    def set_if_changed(variable, value):
        if variable.get() != value:
            variable.set(value)

    def update_view(self):
        while True:
            try: kind, value = self.events.get_nowait()
            except queue.Empty: break
            if kind == 'log':
                self.history.configure(state='normal')
                self.history.insert('end', f'{datetime.now():%H:%M:%S}  {value}\n'); self.history.see('end')
                if int(self.history.index('end-1c').split('.')[0]) > 500: self.history.delete('1.0', '101.0')
                self.history.configure(state='disabled')
            elif kind == 'state':
                state, info = value
                self.state.set(self.state_text.get(state, state))
                self.detail.set(info.get('detail', '') + '  本地时钟不代表服务端额度。')
                self.refresh_timing()
                self.refresh_controls()
            elif kind == 'inspect':
                self.busy = False
                if value:
                    title = (value['window_title'] or '').strip()
                    titles = list(value.get('selected', []))
                    if title.endswith(' - ChatGPT'): titles.append(title[:-10])
                    elif title.startswith('ChatGPT - '): titles.append(title[10:])
                    elif title.casefold() != 'chatgpt' and title: titles.append(title)
                    self.title_box.configure(values=sorted(set(titles)))
                    if 'new_chat_found' in value:
                        detail = '新建按钮：' + ('唯一确认' if value['new_chat_found'] else '未确认') + '；输入框：' + ('已识别' if value.get('composer_found') else '未识别')
                        if not value['complete']: detail += '；扫描达上限或控件不可读'
                        self.detail.set(detail + '；未执行操作。')
                        self.on_log('目标检查：' + detail)
                    else:
                        if value.get('target_ambiguous'):
                            target = '标题重复，需唯一命名'
                        elif value.get('target_open'):
                            target = '已打开专用会话'
                        elif value.get('target_found'):
                            target = '已唯一定位侧栏会话'
                        else:
                            target = '侧栏会话未确认，请保持侧栏展开并核对完整标题'
                        composer = '已识别' if value.get('composer_found') else '未识别'
                        detail = f'目标：{target}；当前输入框：{composer}。'
                        if not value.get('complete'): detail += ' 扫描不完整。'
                        self.detail.set(detail + ' 未切换或发送。')
                        self.on_log('目标检查：' + detail)
                else: self.detail.set('未找到 ChatGPT 桌面窗口。网页浏览器不受此工具控制。')
                self.refresh_controls()
            elif kind == 'inspect_error':
                self.busy = False; self.detail.set('检查失败：' + value); self.refresh_controls()
            elif kind == 'stopped':
                self.busy = False
                self.state.set('已停止' if value else '仍在停止')
                self.detail.set('监测已停止。' if value else '后台线程尚未退出，请稍候再停止。')
                self.on_log(self.detail.get()); self.refresh_controls()
                if self.closing and value: self.root.destroy(); return
        if self.timing_error:
            self.set_if_changed(self.last, '计时文件异常')
            self.set_if_changed(self.next, '禁止执行')
        else:
            last = self.last_attempt
            self.set_if_changed(self.last, datetime.fromtimestamp(last).strftime('%m-%d %H:%M:%S') if last is not None else '尚无记录')
            if self.due_at is None:
                self.set_if_changed(self.next, '启动后开始计时')
            else:
                remaining = max(0, int(self.due_at - time.time()))
                hh, rem = divmod(remaining, 3600); mm, ss = divmod(rem, 60)
                self.set_if_changed(self.next, f'{hh:02}:{mm:02}:{ss:02}' if remaining else '已到期')
        running = bool(self.engine and self.engine.running)
        if running != getattr(self, '_last_running', None):
            self._last_running = running
            self.refresh_controls()
        # No disk I/O or UIA in this refresh. Further reduce wakeups minimized.
        self.root.after(10000 if self.root.state() in ('iconic', 'withdrawn') else 1000, self.update_view)

    def close(self):
        if self.engine and self.engine.running:
            self.closing = True; self.stop()
        elif self.busy:
            messagebox.showinfo('请稍候', '当前检查尚未完成。')
        else: self.root.destroy()


def main():
    with single_instance() as acquired:
        root = tk.Tk()
        if not acquired:
            root.withdraw(); messagebox.showinfo('ChatGPT 自动继续', '已有一个工具实例正在运行。'); root.destroy(); return 1
        Dashboard(root); root.mainloop()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
