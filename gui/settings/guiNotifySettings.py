"""
Settings tab "Notifications" (Headless S2/S6, decision E5 B-0304; draft
planung/HEADLESS/SKIZZE_GUI_BENACHRICHTIGUNGEN.md, §10 decided with DEV-GUI and DEV-Config).

Logic in gui/settings/notify_model.py (Tk-free); labels and help texts from cfg/schema/notify.py.
Local only: no remote path writes this section. The bot token is never shown: only "set" / "not set";
a new one is typed in a dialog with hidden input and taken over when saving.
The test button works on the saved config: locked while there are changes.
"""
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

from cfg.popt_config import POPT_CFG
from gui.routing.common import Tooltip
from gui.settings import notify_model as nm
from gui.settings.port_settings.common import show_state
from gui.settings.settings_base import SettingsTab

WRAP = 760
STATUS_POLL_MS = 1000           # after the test button: read hub.status() this often ...
STATUS_POLLS = 15               # ... this many times (the hub sends in its own thread)
TARGET_TITLES = {'log': 'Log', 'telegram': 'Telegram'}
TARGET_TITLE_KEYS = {'pr_mail': 'notify_target_pr_mail', 'popup': 'notify_target_popup'}


def _hub():
    try:
        from core import notify
    except ImportError:
        return None
    return notify.get_notify()


class NotifySettings(SettingsTab):
    def __init__(self, tabctl, settings_win=None):
        SettingsTab.__init__(self, tabctl, settings_win)
        self._cfg = POPT_CFG.get_notify_cfg()
        self._form = nm.form_from_cfg(self._cfg)
        self._targets = list(self._form['targets'])
        self._token = nm.KEEP
        self._tooltips = []
        self._polls = 0
        self._poll_id = None           # after() id of the state query after the test button
        self._vars = {}
        self._build()
        self._show_token()
        self._refresh_test()
        self._show_states(self._status())

    # ------------------------------------------------------------------ build
    def _build(self):
        lang = self._lang
        top = ttk.Frame(self, padding=(10, 8))
        top.pack(fill='x')
        self._vars['enabled'] = tk.BooleanVar(self, value=self._form['enabled'])
        chk = ttk.Checkbutton(top, text=nm.label('notify.enabled', lang), variable=self._vars['enabled'],
                              command=self._changed)
        chk.grid(row=0, column=0, columnspan=3, sticky='w')
        self._tip(chk, nm.help_text('notify.enabled', lang))
        ttk.Label(top, text=nm.label('notify.window_s', lang) + ':').grid(row=1, column=0, sticky='w', pady=(4, 0))
        self._vars['window_s'] = tk.StringVar(self, value=self._form['window_s'])
        ent = ttk.Entry(top, textvariable=self._vars['window_s'], width=6)
        ent.grid(row=1, column=1, sticky='w', padx=(6, 0), pady=(4, 0))
        ttk.Label(top, text='s').grid(row=1, column=2, sticky='w', padx=(4, 0), pady=(4, 0))
        self._tip(ent, nm.help_text('notify.window_s', lang))
        self._vars['window_s'].trace_add('write', lambda *_a: self._changed())

        body = ttk.Frame(self, padding=(10, 0))
        body.pack(fill='both', expand=True)
        body.columnconfigure(0, weight=3)
        body.columnconfigure(1, weight=2)
        self._build_table(body)
        side = ttk.Frame(body)
        side.grid(row=0, column=1, sticky='nsew')
        side.columnconfigure(0, weight=1)
        self._build_telegram(side)
        self._build_pr_mail(side)

        foot = ttk.Frame(self, padding=(10, 6))
        foot.pack(fill='x')
        self._test_btn = ttk.Button(foot, text=self._get('notify_test'), command=self._send_test)
        self._test_btn.grid(row=0, column=0, sticky='w')
        self._test_hint = ttk.Label(foot, wraplength=WRAP - 200, justify='left')
        self._test_hint.grid(row=0, column=1, sticky='w', padx=(8, 0))
        self._state_label = ttk.Label(foot, wraplength=WRAP, justify='left')
        self._state_label.grid(row=1, column=0, columnspan=2, sticky='w', pady=(4, 0))
        self._count_label = ttk.Label(foot, wraplength=WRAP, justify='left')
        self._count_label.grid(row=2, column=0, columnspan=2, sticky='w')
        ttk.Label(foot, text=self._get('notify_note'), wraplength=WRAP, justify='left').grid(
            row=3, column=0, columnspan=2, sticky='w', pady=(6, 0))
        error_label = ttk.Label(foot, wraplength=WRAP, justify='left')
        error_label.grid(row=4, column=0, columnspan=2, sticky='w', pady=(4, 0))
        self.set_error_label(error_label)

    def _build_table(self, parent):
        """ Events × targets: the columns come from the config (log, telegram, pr_mail, popup, others). """
        lang = self._lang
        frame = ttk.LabelFrame(parent, text=nm.group_title('notify.events', lang), padding=(10, 6))
        frame.grid(row=0, column=0, sticky='nsew', padx=(0, 6))
        ttk.Label(frame, text=self._get('notify_col_event')).grid(row=0, column=0, sticky='w')
        for col, name in enumerate(self._targets, start=1):
            ttk.Label(frame, text=self._title(name)).grid(row=0, column=col, padx=8)
        rows = [('enabled', self._get('notify_row_enabled'), nm.help_text('notify.targets.*.enabled', lang)),
                ('details', self._get('notify_row_details'), nm.help_text('notify.targets.*.details', lang))]
        for row, (key, text, help_txt) in enumerate(rows, start=1):
            lbl = ttk.Label(frame, text=text)
            lbl.grid(row=row, column=0, sticky='w')
            self._tip(lbl, help_txt)
            for col, name in enumerate(self._targets, start=1):
                var = tk.BooleanVar(self, value=self._form['targets'][name][key])
                self._vars[(name, key)] = var
                ttk.Checkbutton(frame, variable=var, command=lambda n=name, k=key: self._on_target(n, k)).grid(
                    row=row, column=col)
        ttk.Separator(frame).grid(row=3, column=0, columnspan=len(self._targets) + 1, sticky='we', pady=4)
        for row, cat in enumerate(nm.categories(), start=4):
            lbl = ttk.Label(frame, text=nm.category_label(cat, lang))
            lbl.grid(row=row, column=0, sticky='w')
            self._tip(lbl, nm.category_help(cat, lang))
            for col, name in enumerate(self._targets, start=1):
                var = tk.BooleanVar(self, value=self._form['targets'][name]['categories'][cat])
                self._vars[(name, 'cat', cat)] = var
                ttk.Checkbutton(frame, variable=var, command=self._changed).grid(row=row, column=col)

    def _build_telegram(self, parent):
        lang = self._lang
        frame = ttk.LabelFrame(parent, text=nm.group_title('notify.telegram', lang), padding=(10, 6))
        frame.grid(row=0, column=0, sticky='nsew')
        frame.columnconfigure(1, weight=1)
        ttk.Label(frame, text=self._get('notify_token') + ':').grid(row=0, column=0, sticky='w')
        self._token_label = ttk.Label(frame)
        self._token_label.grid(row=0, column=1, sticky='w', padx=(6, 0))
        self._tip(self._token_label, nm.help_text('notify.targets.*.token', lang))
        btns = ttk.Frame(frame)
        btns.grid(row=1, column=0, columnspan=2, sticky='w', pady=(2, 6))
        ttk.Button(btns, text=self._get('notify_token_change'), command=self._change_token).pack(side='left')
        ttk.Button(btns, text=self._get('notify_token_delete'), command=self._delete_token).pack(
            side='left', padx=(6, 0))
        ttk.Label(frame, text=nm.label('notify.targets.*.chat_ids', lang) + ':').grid(row=2, column=0, sticky='w')
        self._vars['chat_ids'] = tk.StringVar(self, value=self._form['telegram']['chat_ids'])
        ent = ttk.Entry(frame, textvariable=self._vars['chat_ids'], width=24)
        ent.grid(row=2, column=1, sticky='we', padx=(6, 0))
        self._tip(ent, nm.help_text('notify.targets.*.chat_ids', lang))
        self._vars['chat_ids'].trace_add('write', lambda *_a: self._changed())
        self._vars['commands'] = tk.BooleanVar(self, value=self._form['telegram']['commands'])
        chk = ttk.Checkbutton(frame, text=nm.label('notify.targets.*.commands', lang),
                              variable=self._vars['commands'], command=self._changed)
        chk.grid(row=3, column=0, columnspan=2, sticky='w', pady=(4, 0))
        self._tip(chk, nm.help_text('notify.targets.*.commands', lang))

    def _build_pr_mail(self, parent):
        lang = self._lang
        frame = ttk.LabelFrame(parent, text=self._get('notify_pr_mail'), padding=(10, 6))
        frame.grid(row=1, column=0, sticky='nsew', pady=(6, 0))
        frame.columnconfigure(1, weight=1)
        ttk.Label(frame, text=nm.label('notify.targets.*.call', lang) + ':').grid(row=0, column=0, sticky='w')
        self._vars['pr_call'] = tk.StringVar(self, value=self._form['pr_mail']['call'])
        ent = ttk.Entry(frame, textvariable=self._vars['pr_call'], width=12)
        ent.grid(row=0, column=1, sticky='w', padx=(6, 0))
        self._tip(ent, nm.help_text('notify.targets.*.call', lang))
        self._vars['pr_call'].trace_add('write', lambda *_a: self._changed())
        sysop = nm.sysop_call() or self._get('notify_pr_mail_none')
        ttk.Label(frame, text=self._get('notify_pr_mail_sysop').format(sysop), wraplength=260,
                  justify='left').grid(row=1, column=0, columnspan=2, sticky='w', pady=(2, 0))

    def _title(self, name: str) -> str:
        key = TARGET_TITLE_KEYS.get(name)
        return self._get(key) if key else TARGET_TITLES.get(name, name)

    def _tip(self, widget, text):
        if text:
            self._tooltips.append(Tooltip(widget, text))

    # ------------------------------------------------------------------ form
    def _form_now(self) -> dict:
        targets = {}
        for name in self._targets:
            targets[name] = {
                'enabled': bool(self._vars[(name, 'enabled')].get()),
                'details': bool(self._vars[(name, 'details')].get()),
                'categories': {cat: bool(self._vars[(name, 'cat', cat)].get()) for cat in nm.categories()},
            }
        return {
            'enabled': bool(self._vars['enabled'].get()),
            'window_s': self._vars['window_s'].get(),
            'targets': targets,
            'telegram': {'chat_ids': self._vars['chat_ids'].get(), 'commands': bool(self._vars['commands'].get())},
            'pr_mail': {'call': self._vars['pr_call'].get()},
        }

    def _on_target(self, name, key):
        if key == 'details':
            var = self._vars[(name, 'details')]
            was_on = bool(self._form['targets'][name]['details'])
            if nm.needs_confirm(name, was_on, bool(var.get())) and not self._confirm_details():
                var.set(False)
        self._changed()

    def _confirm_details(self) -> bool:
        try:
            return bool(messagebox.askyesno(self._get('notify_details_confirm_title'),
                                            self._get('notify_details_confirm'),
                                            icon='warning', default='no', parent=self))
        except tk.TclError:
            return False

    def _changed(self):
        self._refresh_test()

    # ------------------------------------------------------------------ token (never shown)
    def _show_token(self):
        if self._token is nm.KEEP:
            key = 'notify_token_set' if nm.token_set(self._cfg) else 'notify_token_unset'
        elif self._token == nm.DELETE:
            key = 'notify_token_gone'
        else:
            key = 'notify_token_new'
        self._token_label.configure(text=self._get(key))

    def _change_token(self):
        try:
            value = simpledialog.askstring(self._get('notify_token'), self._get('notify_token_prompt'),
                                           show='*', parent=self)
        except tk.TclError:
            return
        value = (value or '').strip()
        if value:
            self._token = value
            self._show_token()
            self._changed()

    def _delete_token(self):
        if not nm.token_set(self._cfg) and self._token is nm.KEEP:
            return
        try:
            ok = messagebox.askyesno(self._get('notify_token'), self._get('notify_token_delete_confirm'),
                                     icon='warning', default='no', parent=self)
        except tk.TclError:
            return
        if ok:
            self._token = nm.DELETE
            self._show_token()
            self._changed()

    # ------------------------------------------------------------------ test button and state
    def _status(self):
        hub = _hub()
        if hub is None:
            return None
        try:
            return hub.status()
        except Exception:           # hub stopped meanwhile: the state line shows 'unknown' (no log, DEV-GUI)
            return None

    def _refresh_test(self):
        enabled, hint = nm.test_button(_hub(), self.has_changes())
        try:
            self._test_btn.state(['!disabled'] if enabled else ['disabled'])
            self._test_hint.configure(text=self._get(hint) if hint else '')
        except tk.TclError:         # tab already closed
            pass

    def _send_test(self):
        hub = _hub()
        enabled, _hint = nm.test_button(hub, self.has_changes())
        if not enabled:
            self._refresh_test()
            return
        try:
            hub.send_test()
        except Exception:           # hub stopped meanwhile: the state line shows 'unknown' (no log, DEV-GUI)
            self._show_states(None)
            return
        self._test_hint.configure(text=self._get('notify_test_sent'))
        self._cancel_poll()                 # a second click restarts the query, never a second chain
        self._polls = STATUS_POLLS
        self._poll_id = self.after(STATUS_POLL_MS, self._poll_status)

    def _cancel_poll(self):
        if self._poll_id is not None:
            try:
                self.after_cancel(self._poll_id)
            except tk.TclError:             # already run or the tab is gone
                pass
            self._poll_id = None

    def _poll_status(self):
        self._poll_id = None
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        self._show_states(self._status())
        self._polls -= 1
        if self._polls > 0:
            self._poll_id = self.after(STATUS_POLL_MS, self._poll_status)

    def destroy(self):
        self._cancel_poll()
        SettingsTab.destroy(self)

    def _show_states(self, status):
        parts, worst = [], 'up'
        order = ('up', 'off', 'wait', 'down')
        for name, state, key, args in nm.target_states(status, self._cfg):
            parts.append(f"{self._title(name)}: {self._get(key).format(*args)}")
            if order.index(state) > order.index(worst):
                worst = state
        show_state(self._state_label, worst, ' · '.join(parts))
        counts = nm.counts(status)
        self._count_label.configure(text=self._get(counts[0]).format(*counts[1]) if counts else '')

    # ------------------------------------------------------------------ SettingsTab
    def has_changes(self) -> bool:
        return self._token is not nm.KEEP or nm.has_changes(POPT_CFG.get_notify_cfg(), self._form_now())

    def save_config(self) -> bool:
        old = POPT_CFG.get_notify_cfg()
        new, self.errors = nm.collect(old, self._form_now(), self._lang, token=self._token)
        self.show_errors()
        if not self.errors and new == old and self._token is not nm.KEEP:
            self._token = nm.KEEP           # the same token again: nothing to save, no pending change
            self._show_token()
        if self.errors or new == old:
            self._refresh_test()
            return False
        POPT_CFG.set_notify_cfg(new)
        self._cfg = POPT_CFG.get_notify_cfg()
        self._form = nm.form_from_cfg(self._cfg)
        # show the stored spelling (MD2XYZ, '60', '1001, 1002'): else the tab keeps reporting a change
        self._vars['window_s'].set(self._form['window_s'])
        self._vars['chat_ids'].set(self._form['telegram']['chat_ids'])
        self._vars['pr_call'].set(self._form['pr_mail']['call'])
        self._token = nm.KEEP
        self._show_token()
        self._refresh_test()
        self._show_states(self._status())
        return True
