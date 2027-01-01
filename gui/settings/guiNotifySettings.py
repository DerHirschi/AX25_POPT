"""
Settings tab "Notifications" (Headless S2/S6, decision E5 B-0304; draft
planung/HEADLESS/SKIZZE_GUI_BENACHRICHTIGUNGEN.md, §10 decided with DEV-GUI and DEV-Config).

Logic in gui/settings/notify_model.py (Tk-free); labels and help texts from cfg/schema/notify.py.
Local only: no remote path writes this section. The bot token is never shown: only "set" / "not set";
a new one is typed in a dialog with hidden input and taken over when saving.
The test button works on the saved config: locked while there are changes.
Without scroll bars (KOORDINATION round 40, sketch 'Einstellungen ohne Scrollbalken'): inner tabs events,
channels (Telegram, PR mail) and monthly report; the long hints are ⓘ tooltips (same string keys).
"""
import copy
import tkinter as tk
from tkinter import messagebox, ttk

from cfg.popt_config import POPT_CFG  # noqa: F401  (the local mirror reads this module's POPT_CFG)
from gui.settings import core_link
from gui.settings.cfg_write import cfg_tx
from gui.gui_classes.guiCL_ask import ask_string
from gui.gui_classes.guiCL_bind import trace_owned
from gui.gui_classes.guiCL_info import elide, info_icon
from gui.guiToplevelBase import set_popt_icon
from gui.routing.common import Tooltip, theme_background, theme_foreground
from gui.settings import notify_model as nm
from gui.settings.port_settings.common import show_state
from gui.settings.settings_base import SettingsTab

WRAP = 760
STATUS_POLL_MS = 1000           # after the test button: ask notify.status this often ...
STATUS_POLLS = 15               # ... this many times (the hub sends in its own thread)
NOTE_HEIGHT = 3
# R83 (KOORDINATION, GUI-2): the gap around a target column's head (was 8): with two blocks of 5 targets each the
# events page was up to 58 px too wide at 1280 with +10 % fonts (IT 7, UA 58, ESP 23) - 4 px keep the checkboxes
# under their heads apart and give 80 px back
HEAD_PADX = 4
EVENT_CHARS = 23                # R83 fit (it/ru/ua/esp +10 %: 8-32 px too wide at 1280): an event name wider than this
                                # many average characters is cut with …, the whole name heads its tooltip
TABLE_SPLIT = 12                # B-0572: this many event rows or more: the table goes into two blocks side by side
TARGET_TITLES = {'log': 'Log', 'telegram': 'Telegram'}
TARGET_TITLE_KEYS = {'pr_mail': 'notify_target_pr_mail', 'popup': 'notify_target_popup'}


def _ask_status(win):
    """ the core's notify.status (R61, CONFIG-101), or None: no core, no hub, refused """
    try:
        answer = core_link.query(win, 'notify.status')
    except Exception:               # refused or the core stopped: the state line shows 'unknown' (no log, DEV-GUI)
        return None
    return answer if isinstance(answer, dict) and answer.get('hub') else None


def _ask_test(win, done) -> tuple:
    """ the core's notify.test: done(ok, error, result) in the Tk thread; (job, '') or (0, reason) """
    return core_link.call_result(win, 'notify.test', done)


class NotifySettings(SettingsTab):
    def __init__(self, tabctl, settings_win=None):
        SettingsTab.__init__(self, tabctl, settings_win)
        self._cfg = self.cfg_view().get_notify_cfg()
        self._form = nm.form_from_cfg(self._cfg)
        self._targets = list(self._form['targets'])
        self._token = nm.KEEP
        self._tooltips = []
        self._polls = 0
        self._poll_id = None           # after() id of the state query after the test button
        self._preview_id = None        # query id while the core builds the preview
        self._preview_win = None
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
        chk.grid(row=0, column=0, sticky='w')
        self._tip(chk, nm.help_text('notify.enabled', lang))
        info_icon(top, self._get('notify_note')).grid(row=0, column=1, sticky='w', padx=(6, 24))
        ttk.Label(top, text=nm.label('notify.window_s', lang) + ':').grid(row=0, column=2, sticky='w')
        self._vars['window_s'] = tk.StringVar(self, value=self._form['window_s'])
        ent = ttk.Entry(top, textvariable=self._vars['window_s'], width=6)
        ent.grid(row=0, column=3, sticky='w', padx=(6, 0))
        ttk.Label(top, text='s').grid(row=0, column=4, sticky='w', padx=(4, 0))
        self._tip(ent, nm.help_text('notify.window_s', lang))
        trace_owned(self, self._vars['window_s'], 'write', lambda *_a: self._changed())

        error_label = ttk.Label(self, wraplength=WRAP, justify='left', padding=(10, 4))
        error_label.pack(side='bottom', fill='x')
        self.set_error_label(error_label)
        self._inner = ttk.Notebook(self)
        self._inner.pack(fill='both', expand=True, padx=10)
        self._inner_pages = {}
        for key, build in (('notify.events', self._build_table), ('notify.target', self._build_channels),
                           ('notify.status_report', self._build_report)):
            page = ttk.Frame(self._inner, padding=(8, 6))
            self._inner.add(page, text=nm.group_title(key, lang))
            self._inner_pages[key] = page
            build(page)

    def show_report(self):
        """ B11: the inner tab of the monthly report in front (the way from the BBS settings) """
        page = getattr(self, '_inner_pages', {}).get('notify.status_report')
        if page is not None:
            self._inner.select(page)

    def _build_table(self, parent):
        """ Events × targets: the columns come from the config (log, telegram, pr_mail, popup, others). """
        lang = self._lang
        frame = ttk.Frame(parent)
        frame.grid(row=0, column=0, sticky='nw')
        ttk.Label(frame, text=self._get('notify_col_event')).grid(row=0, column=0, sticky='w')
        for col, name in enumerate(self._targets, start=1):
            ttk.Label(frame, text=self._title(name)).grid(row=0, column=col, padx=HEAD_PADX)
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
        width = len(self._targets) + 1
        ttk.Separator(frame).grid(row=3, column=0, columnspan=width, sticky='we', pady=4)
        # B-0572 (PRIO 109): from TABLE_SPLIT categories on, the rest goes into a second block on the right with its
        # own head row (one column of 18+ rows no longer fits 1280x720 with wider fonts)
        cats = list(nm.categories())
        first = (len(cats) + 1) // 2 if len(cats) >= TABLE_SPLIT else len(cats)
        if first < len(cats):
            base = width + 1
            frame.columnconfigure(width, minsize=24)            # gap between the two blocks
            ttk.Label(frame, text=self._get('notify_col_event')).grid(row=0, column=base, sticky='w')
            for col, name in enumerate(self._targets, start=1):
                ttk.Label(frame, text=self._title(name)).grid(row=0, column=base + col, padx=HEAD_PADX)
        for n, cat in enumerate(cats):
            row, base = (4 + n, 0) if n < first else (1 + n - first, width + 1)
            name = nm.category_label(cat, lang)
            lbl = ttk.Label(frame, text=name)
            lbl.grid(row=row, column=base, sticky='w')
            shown = self._event_name(lbl, name)
            help_txt = nm.category_help(cat, lang)
            self._tip(lbl, name + ('\n' + help_txt if help_txt else '') if shown != name else help_txt)
            for col, name in enumerate(self._targets, start=1):
                var = tk.BooleanVar(self, value=self._form['targets'][name]['categories'][cat])
                self._vars[(name, 'cat', cat)] = var
                ttk.Checkbutton(frame, variable=var, command=self._changed).grid(row=row, column=base + col)
            if cat == 'bbs_held':
                self._build_held_every(frame, row + 1, base, width)

    def _build_held_every(self, frame, row, base, width):
        """ B7 (KOORDINATION): the gap between two held-mail notices, in the row under 'bbs_held' (the right
        block has rows left: no extra height); over the whole block, so the event column keeps its width """
        lang = self._lang
        line = ttk.Frame(frame)
        line.grid(row=row, column=base, columnspan=width, sticky='w', padx=(12, 0))
        lbl = ttk.Label(line, text=nm.label('notify.held_every_min', lang) + ':')
        lbl.pack(side='left')
        self._vars['held_every_min'] = tk.StringVar(self, value=self._form['held_every_min'])
        ent = ttk.Entry(line, textvariable=self._vars['held_every_min'], width=5)
        ent.pack(side='left', padx=(6, 0))
        ttk.Label(line, text='min').pack(side='left', padx=(4, 0))
        for widget in (lbl, ent):
            self._tip(widget, nm.help_text('notify.held_every_min', lang))
        trace_owned(self, self._vars['held_every_min'], 'write', lambda *_a: self._changed())

    def _build_channels(self, parent):
        """ Telegram and PR mail side by side """
        parent.columnconfigure(0, weight=1)
        parent.columnconfigure(1, weight=1)
        self._build_telegram(parent)
        self._build_pr_mail(parent)
        test = ttk.Frame(parent)
        test.grid(row=1, column=0, columnspan=2, sticky='we', pady=(8, 0))
        self._test_btn = ttk.Button(test, text=self._get('notify_test'), command=self._send_test)
        self._test_btn.grid(row=0, column=0, sticky='w')
        self._test_hint = ttk.Label(test, wraplength=WRAP - 200, justify='left')
        self._test_hint.grid(row=0, column=1, sticky='w', padx=(8, 0))
        self._state_label = ttk.Label(test, wraplength=WRAP, justify='left')
        self._state_label.grid(row=1, column=0, columnspan=2, sticky='w', pady=(4, 0))
        self._count_label = ttk.Label(test, wraplength=WRAP, justify='left')
        self._count_label.grid(row=2, column=0, columnspan=2, sticky='w')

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
        # chat ids (and token, api_url) are replaced in popup texts (notify.popup_take) from 5 characters on; a
        # shorter one stays (SECURITY>CONFIG-45 KANN 2; group chat ids and tokens are longer)
        ttk.Label(frame, text=nm.label('notify.targets.*.chat_ids', lang) + ':').grid(row=2, column=0, sticky='w')
        self._vars['chat_ids'] = tk.StringVar(self, value=self._form['telegram']['chat_ids'])
        ent = ttk.Entry(frame, textvariable=self._vars['chat_ids'], width=24)
        ent.grid(row=2, column=1, sticky='we', padx=(6, 0))
        self._tip(ent, nm.help_text('notify.targets.*.chat_ids', lang))
        trace_owned(self, self._vars['chat_ids'], 'write', lambda *_a: self._changed())
        self._vars['commands'] = tk.BooleanVar(self, value=self._form['telegram']['commands'])
        chk = ttk.Checkbutton(frame, text=nm.label('notify.targets.*.commands', lang),
                              variable=self._vars['commands'], command=self._changed)
        chk.grid(row=3, column=0, columnspan=2, sticky='w', pady=(4, 0))
        self._tip(chk, nm.help_text('notify.targets.*.commands', lang))

    def _build_pr_mail(self, parent):
        lang = self._lang
        frame = ttk.LabelFrame(parent, text=self._get('notify_pr_mail'), padding=(10, 6))
        frame.grid(row=0, column=1, sticky='nsew', padx=(6, 0))
        frame.columnconfigure(1, weight=1)
        ttk.Label(frame, text=nm.label('notify.targets.*.call', lang) + ':').grid(row=0, column=0, sticky='w')
        self._vars['pr_call'] = tk.StringVar(self, value=self._form['pr_mail']['call'])
        ent = ttk.Entry(frame, textvariable=self._vars['pr_call'], width=24)
        ent.grid(row=0, column=1, sticky='w', padx=(6, 0))
        self._tip(ent, nm.help_text('notify.targets.*.call', lang))
        trace_owned(self, self._vars['pr_call'], 'write', lambda *_a: self._changed())
        sysop = nm.sysop_call(self.cfg_view().get_BBS_cfg()) or self._get('notify_pr_mail_none')
        ttk.Label(frame, text=self._get('notify_pr_mail_sysop').format(sysop), wraplength=260,
                  justify='left').grid(row=1, column=0, columnspan=2, sticky='w', pady=(2, 0))

    def _build_report(self, parent):
        """ Monthly report (PRIO 54): independent of the master switch, off by default """
        lang = self._lang
        rep = self._form['report']
        frame = ttk.Frame(parent)
        frame.grid(row=0, column=0, sticky='nw')
        frame.columnconfigure(2, weight=1)          # the wide note gives its room to the ⓘ column, not the fields
        self._vars['report_on'] = tk.BooleanVar(self, value=rep['enabled'])
        chk = ttk.Checkbutton(frame, text=nm.label('notify.status_report.enabled', lang),
                              variable=self._vars['report_on'], command=self._changed)
        chk.grid(row=0, column=0, columnspan=2, sticky='w')
        self._tip(chk, nm.help_text('notify.status_report.enabled', lang))
        ttk.Label(frame, text=nm.label('notify.status_report.topic', lang) + ':').grid(
            row=1, column=0, sticky='w', pady=(4, 0))
        self._vars['report_topic'] = tk.StringVar(self, value=rep['topic'])
        ent = ttk.Entry(frame, textvariable=self._vars['report_topic'], width=8)
        ent.grid(row=1, column=1, sticky='w', padx=(6, 0), pady=(4, 0))
        self._tip(ent, nm.help_text('notify.status_report.topic', lang))
        trace_owned(self, self._vars['report_topic'], 'write', lambda *_a: self._changed())
        lbl = ttk.Label(frame, text=nm.label('notify.status_report.note', lang) + ':')
        lbl.grid(row=2, column=0, columnspan=2, sticky='w', pady=(4, 0))
        self._tip(lbl, nm.help_text('notify.status_report.note', lang))
        self._note = tk.Text(frame, height=NOTE_HEIGHT, width=60, wrap='word', undo=True)
        self._note.grid(row=3, column=0, columnspan=3, sticky='w')
        self._note.insert('1.0', rep['note'])
        self._note.edit_modified(False)
        self._note.bind('<<Modified>>', self._on_note)
        ttk.Label(frame, text=nm.label('notify.status_report.dist', lang) + ':').grid(
            row=4, column=0, sticky='w', pady=(4, 0))
        self._vars['report_dist'] = tk.StringVar(self, value=rep['dist'])
        ent = ttk.Entry(frame, textvariable=self._vars['report_dist'], width=8)
        ent.grid(row=4, column=1, sticky='w', padx=(6, 0), pady=(4, 0))
        self._tip(ent, nm.help_text('notify.status_report.dist', lang))
        trace_owned(self, self._vars['report_dist'], 'write', lambda *_a: self._changed())
        info_icon(frame, self._get('notify_report_hint')).grid(row=4, column=2, sticky='w', padx=(6, 0),
                                                              pady=(4, 0))
        # PRIO 129 e: monthly (default) or weekly
        ttk.Label(frame, text=nm.label('notify.status_report.interval', lang) + ':').grid(
            row=5, column=0, sticky='w', pady=(4, 0))
        self._intervals = nm.choices('notify.status_report.interval', lang)
        self._vars['report_interval'] = tk.StringVar(self, value=self._interval_text(rep['interval']))
        box = ttk.Combobox(frame, textvariable=self._vars['report_interval'], state='readonly', width=12,
                           values=[text for _v, text in self._intervals])
        box.grid(row=5, column=1, sticky='w', padx=(6, 0), pady=(4, 0))
        self._tip(box, nm.help_text('notify.status_report.interval', lang))
        trace_owned(self, self._vars['report_interval'], 'write', lambda *_a: self._changed())
        self._preview_btn = ttk.Button(frame, text=self._get('notify_report_preview'), command=self._preview)
        self._preview_btn.grid(row=6, column=0, columnspan=2, sticky='w', pady=(4, 0))

    def _interval_text(self, value) -> str:
        return next((text for v, text in self._intervals if v == value), self._intervals[0][1])

    def _interval_value(self) -> str:
        text = self._vars['report_interval'].get()
        return next((v for v, t in self._intervals if t == text), self._intervals[0][0])

    def _on_note(self, _event=None):
        if self._note.edit_modified():
            self._note.edit_modified(False)
            self._changed()

    def _note_text(self) -> str:
        return self._note.get('1.0', 'end-1c').strip()

    # ------------------------------------------------------------------ report preview
    def _preview(self):
        """ the core's notify.report_preview (CONFIG-95 F4); the answer comes in the Tk thread """
        if self._preview_id is not None:
            return                          # one preview at a time
        job = core_link.query_then(self, 'notify.report_preview', self._preview_done,
                                   note=self._note_text()[:nm.REPORT_NOTE_MAX],
                                   dist=self._vars['report_dist'].get().strip()[:nm.REPORT_DIST_MAX],
                                   interval=self._interval_value())
        if not job:
            self._preview_info('notify_report_no_core')
            return
        if job != -1 and self._preview_id is None:
            self._preview_id = job
            self._preview_btn.state(['disabled'])

    def _preview_info(self, key: str):
        try:
            messagebox.showinfo(self._get('notify_report_preview'), self._get(key), parent=self)
        except tk.TclError:
            pass                            # the tab closed meanwhile: nobody to tell

    def _preview_done(self, ok, error, answer):
        self._preview_id = None
        try:
            if not self.winfo_exists():
                return
            self._preview_btn.state(['!disabled'])
        except tk.TclError:
            return
        if not ok or not isinstance(answer, dict) or not answer.get('ok'):
            no_job = isinstance(answer, dict) and answer.get('error') == 'no_job'
            self._preview_info('notify_report_no_core' if no_job else 'notify_report_failed')
            return
        self._show_preview(str(answer.get('subject') or ''), str(answer.get('text') or ''))

    def _show_preview(self, subject: str, text: str):
        win = self._preview_win
        try:
            if win is None or not win.winfo_exists():
                win = self._preview_win = tk.Toplevel(self)
                win.transient(self.winfo_toplevel())
                set_popt_icon(win)
                win.title(self._get('notify_report_preview'))
                frame = ttk.Frame(win, padding=6)
                frame.pack(fill='both', expand=True)
                win.subject = ttk.Label(frame)
                win.subject.pack(fill='x')
                body = ttk.Frame(frame)
                body.pack(fill='both', expand=True, pady=(4, 0))
                win.text = tk.Text(body, width=82, height=30, wrap='none', font='TkFixedFont',
                                   background=theme_background(win), foreground=theme_foreground(win),
                                   highlightthickness=0)
                bar = ttk.Scrollbar(body, orient='vertical', command=win.text.yview)
                win.text.configure(yscrollcommand=bar.set)
                win.text.pack(side='left', fill='both', expand=True)
                bar.pack(side='right', fill='y')
                ttk.Button(frame, text='OK', command=win.destroy).pack(anchor='e', pady=(6, 0))
            win.subject.configure(text=subject)
            win.text.configure(state='normal')
            win.text.delete('1.0', 'end')
            win.text.insert('1.0', text)
            win.text.configure(state='disabled')
            win.deiconify()
            win.lift()
        except tk.TclError:                 # tab or window closed meanwhile
            pass

    @staticmethod
    def _event_name(lbl, name: str) -> str:
        """ the event column keeps its width in every language (EVENT_CHARS average characters of the label's
        font): a longer name is cut with … (the tooltip has it whole) """
        import tkinter.font as tkfont
        try:
            font = tkfont.nametofont(str(lbl.cget('font') or 'TkDefaultFont'))
        except Exception:       # noqa: BLE001 - a font given as a tuple, not a named font (as guiCL_info.elide)
            font = tkfont.Font(root=lbl, font=lbl.cget('font') or 'TkDefaultFont')
        return elide(lbl, name, font.measure('n' * EVENT_CHARS))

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
            'held_every_min': self._vars['held_every_min'].get(),
            'targets': targets,
            'telegram': {'chat_ids': self._vars['chat_ids'].get(), 'commands': bool(self._vars['commands'].get())},
            'pr_mail': {'call': self._vars['pr_call'].get()},
            'report': {'enabled': bool(self._vars['report_on'].get()),
                       'topic': self._vars['report_topic'].get().strip(), 'note': self._note_text(),
                       'dist': self._vars['report_dist'].get().strip(), 'interval': self._interval_value()},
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
            value = ask_string(self._get('notify_token'), self._get('notify_token_prompt'),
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
        return _ask_status(self)

    def _refresh_test(self):
        enabled, hint = nm.test_button(self._status(), self.has_changes())
        try:
            self._test_btn.state(['!disabled'] if enabled else ['disabled'])
            self._test_hint.configure(text=self._get(hint) if hint else '')
        except tk.TclError:         # tab already closed
            pass

    def _send_test(self):
        enabled, _hint = nm.test_button(self._status(), self.has_changes())
        if not enabled:
            self._refresh_test()
            return
        job, _reason = _ask_test(self, self._test_done)
        if not job:
            self._show_states(None)
            return

    def _test_done(self, ok, error, result):
        """ the answer of notify.test (Tk thread) """
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        key, args = nm.test_answer(ok, result)
        self._test_hint.configure(text=self._get(key).format(*args))
        if key != 'notify_test_sent':
            self._show_states(self._status())
            return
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
        core_link.renew(self, 'notify.status')     # the hub's new state comes with one of the next polls
        self._show_states(self._status())
        self._polls -= 1
        if self._polls > 0:
            self._poll_id = self.after(STATUS_POLL_MS, self._poll_status)

    def destroy(self):
        self._cancel_poll()
        if self._preview_id is not None:
            try:
                self.after_cancel(self._preview_id)
            except tk.TclError:             # already run
                pass
            self._preview_id = None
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
        return self._token is not nm.KEEP or nm.has_changes(self.cfg_view().get_notify_cfg(), self._form_now())

    def _confirm_dist(self, dist: str) -> bool:
        try:
            return bool(messagebox.askyesno(nm.label('notify.status_report.dist', self._lang),
                                            self._get('notify_report_dist_confirm').format(dist),
                                            icon='warning', default='no', parent=self))
        except tk.TclError:
            return False

    def save_config(self) -> bool:
        old = self.cfg_view().get_notify_cfg()
        form = self._form_now()
        if nm.dist_needs_confirm(old, form) and not self._confirm_dist(form['report']['dist'].upper()):
            self._vars['report_dist'].set(nm.form_from_cfg(old)['report']['dist'])
            form = self._form_now()
        new, self.errors = nm.collect(old, form, self._lang, token=self._token,
                                      sysop=nm.sysop_call(self.cfg_view().get_BBS_cfg()))
        self.show_errors()
        if not self.errors and new == old and self._token is not nm.KEEP:
            self._token = nm.KEEP           # the same token again: nothing to save, no pending change
            self._show_token()
        if self.errors or new == old:
            self._refresh_test()
            return False
        with cfg_tx(self) as tx:
            tx.set_notify_cfg(new)
            self._cfg = copy.deepcopy(tx.get_notify_cfg())     # the stored spelling (normalized on the copy)
        self._form = nm.form_from_cfg(self._cfg)
        # show the stored spelling (MD2XYZ, '60', '1001, 1002'): else the tab keeps reporting a change
        self._vars['window_s'].set(self._form['window_s'])
        self._vars['held_every_min'].set(self._form['held_every_min'])
        self._vars['chat_ids'].set(self._form['telegram']['chat_ids'])
        self._vars['pr_call'].set(self._form['pr_mail']['call'])
        self._vars['report_topic'].set(self._form['report']['topic'])
        self._vars['report_dist'].set(self._form['report']['dist'])
        self._vars['report_interval'].set(self._interval_text(self._form['report']['interval']))
        if self._note_text() != self._form['report']['note']:
            self._note.delete('1.0', 'end')
            self._note.insert('1.0', self._form['report']['note'])
            self._note.edit_modified(False)
        self._token = nm.KEEP
        self._show_token()
        self._refresh_test()
        self._show_states(self._status())
        return True
