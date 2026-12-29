"""
Settings page "Remote GUI" (Lücken-Audit vor RC; plan DEV-GUI/berichte/PLAN_S3_FERN_GUI_LISTENER_SEITE.md): the
listener 'gui' of the remote GUI (S3.1, web/gui_listener.py) - on/off, address, port, TLS files, allowed host
names, limits, where the role is set, and what the core really does. One page, no scroll, no sub tabs.

Logic in gui/settings/remote_gui_model.py (Tk-free). Local only: written with set_web_cfg (section web), never
over the network; no allow_plain (always off for this listener). The notice when the listener opens to the network
comes from the core at its start (DEV-Core); the page asks before saving a switch-on and shows the state.
The listener restarts by the core command web.apply after the save (gui/settings/web_apply.py).
"""
import logging
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from cfg.popt_config import POPT_CFG  # noqa: F401  (the local mirror reads this module's POPT_CFG)
from gui.gui_classes.guiCL_bind import trace_owned
from gui.gui_classes.guiCL_tooltip import HelpButton
from gui.routing.common import Tooltip
from gui.settings import remote_gui_model as rm
from gui.settings import web_apply
from gui.settings.cfg_write import cfg_tx
from gui.settings.port_settings.common import show_state, state_color
from gui.settings.settings_base import SettingsTab
from gui.settings import remote_fields
from gui.settings import open_from_page

logger = logging.getLogger('PoPT')

# path/list 26 (was 30): reserve on the vps (classic, +10 %, es/pt) for the two R68 fields (max_conn, max_conn_ip)
ENTRY_WIDTH = {'host': 22, 'path': 26, 'list': 26, 'int': 8}
WRAP = 470                      # px: room for 10 % wider fonts at 1280x720 (as the web page)
FIELD_PADY = 1
LIMIT_KEYS = ('max_gui', 'max_unauth', 'max_conn', 'max_conn_ip', 'idle_s', 'max_s')
TIP_KEYS = {'host': 'rgui_tip_host', 'allowed_hosts': 'rgui_tip_hosts', 'tls_cert': 'rgui_tip_tls',
            'tls_key': 'rgui_tip_tls', 'idle_s': 'rgui_tip_idle', 'max_s': 'rgui_tip_max_s',
            'max_conn': 'rgui_tip_max_conn', 'max_conn_ip': 'rgui_tip_max_conn_ip',
            'max_unauth': 'rgui_tip_max_unauth'}        # N202: every remote GUI logs in, this is flood protection
# a short line under a switch (KOORDINATION R69: step_up says what it does - password again, 10 min per login)
# R70 core_only: remote_system warns under its switch, and asks again before a save switches it on (SKIZZE 2.2)
# R70: one short line under each switch, the whole text as its tooltip - two full hints made the page up to 55 px
# too high at 1280x720 with 10 % wider fonts (fit test on ws); the warning in full asks again before a switch-on
HINT_KEYS = {'step_up': 'rgui_short_step_up', 'remote_system': 'rgui_short_remote_system'}
# N199 SOLL C: without TLS outside loopback the short line under these two switches is red and says so (it takes the
# place of the short line: no new row, the page keeps its height at 1200x660)
PLAIN_HINT_KEY = 'rgui_short_plain'
TIP_KEYS.update({'step_up': 'rgui_hint_step_up', 'remote_system': 'rgui_hint_remote_system',
                 'secrets_plain': 'rgui_hint_secrets_plain', 'error_addresses_plain': 'rgui_tip_err_addr'})
# N201: 'show secrets without TLS' sits in the row of remote_system (the shortest switch label: in the row of
# step_up German was 21 px too wide on the vps with +10 % fonts; no new row, fit 1200x660); when on, the short line
# under the row is red and says so. Only at the core's computer: grey in a --remote window
PAIRED = {'secrets_plain': 'remote_system',
          # GUI-276: in the row of enabled (the shortest label) - a row of its own made the page 10 px too high in
          # Dutch (+10 % fonts), in the row of step_up (the longest) Dutch/German 9-12 px too wide on the vps (GUI-280);
          # changeable in a --remote window too (the core asks REMOTE_SYSTEM)
          'error_addresses_plain': 'enabled'}
LOCAL_ONLY_SWITCHES = ('secrets_plain',)    # grey in a --remote window
SECRETS_PLAIN_HINT_KEY = 'rgui_short_secrets_plain'


class RemoteGuiSettings(SettingsTab):
    def __init__(self, tabctl, settings_win=None):
        SettingsTab.__init__(self, tabctl, settings_win)
        self._cfg = self.cfg_view().get_web_cfg()
        self._form = rm.form_from_cfg(self._cfg)
        self._vars = {}
        self._widgets = {}
        self._hints = {}                # switch -> its short line (N199: red without TLS)
        self._cells = {}                # N201: switch -> the frame of its row (PAIRED switches go in there)
        self._tooltips = []
        self._apply_gen = 0

        foot = ttk.Frame(self)
        foot.pack(side='bottom', fill='x', padx=10, pady=(0, 4))
        self._err = ttk.Label(foot, wraplength=900, justify='left')
        self._err.pack(side='left', fill='x')
        self.set_error_label(self._err)

        page = ttk.Frame(self, padding=(10, 6))
        page.pack(fill='both', expand=True)
        intro = ttk.Label(page, wraplength=900, justify='left', text=self._get('rgui_intro'))
        intro.pack(side='top', anchor='w', pady=(0, 6))
        cols = ttk.Frame(page)
        cols.pack(side='top', fill='both', expand=True)
        # no uniform group: 3:2 forced the right column to 2/3 of the left (70-90 px empty), the page needed
        # 1050-1080 px of 1018 on the vps (Testwache, R67). The right column keeps its natural width, the left
        # one takes the rest
        cols.columnconfigure(0, weight=1)
        cols.columnconfigure(1, weight=0)
        conn = ttk.LabelFrame(cols, text=self._get('web_grp_conn'), padding=(10, 3))
        conn.grid(row=0, column=0, sticky='nsew', padx=(0, 6))
        side = ttk.Frame(cols)
        side.grid(row=0, column=1, sticky='nsew')
        limits = ttk.LabelFrame(side, text=self._get('web_grp_limits'), padding=(10, 3))
        limits.pack(side='top', fill='x')
        role = ttk.LabelFrame(side, text=self._get('rgui_grp_role'), padding=(10, 3))
        role.pack(side='top', fill='x', pady=(6, 0))

        rows = {id(conn): 0, id(limits): 0}
        for key, typ, label in rm.FIELDS:
            frame = limits if key in LIMIT_KEYS else conn
            rows[id(frame)] = self._build_field(frame, key, typ, label, rows[id(frame)])
        self._start = ttk.Label(conn, wraplength=WRAP, justify='left')
        self._start.grid(row=rows[id(conn)], column=0, columnspan=3, sticky='w', pady=(4, 0))
        # N199 SOLL A: the red hint is short (the page keeps its height); its tooltip says it in full
        self._tooltips.append(Tooltip(self._start, lambda: self._get('rgui_tip_plain')
                                      if rm.plain(self._form_now()) else ''))
        self._run = ttk.Label(conn, wraplength=WRAP, justify='left')
        self._run.grid(row=rows[id(conn)] + 1, column=0, columnspan=3, sticky='w', pady=(2, 0))

        ttk.Label(role, wraplength=WRAP * 2 // 3, justify='left', text=self._role_hint()).pack(side='top', anchor='w')
        self._userdb_btn = ttk.Button(role, text=self._get('rgui_open_userdb'), command=self._open_user_db)
        self._userdb_btn.pack(side='top', anchor='w', pady=(4, 2))
        # N202 (user): who may connect by address is the whitelist of the security window, service gui. The
        # button is the short hint, the sentence with the way there its tooltip: a hint line of its own made the
        # page 9-56 px too high (fit test, ws and vps, +10 %)
        self._wl_btn = ttk.Button(role, text=self._get('rgui_open_whitelist'), command=self._open_whitelist)
        self._wl_btn.pack(side='top', anchor='w', pady=(2, 2))
        self._wl_tip = Tooltip(self._wl_btn, self._wl_hint())

        self._update_hints()
        web_apply.read_status(self, self._status_came)

    # ------------------------------------------------------------------ build
    def _build_field(self, frame, key, typ, label_key, row) -> int:
        frame.columnconfigure(1, weight=1)
        label = self._get(label_key)
        value = self._form[key]
        if typ == 'bool' and key in PAIRED:
            var = tk.BooleanVar(self, value=value)
            widget = ttk.Checkbutton(self._cells[PAIRED[key]], text=label, variable=var, command=self._update_hints)
            widget.pack(side='left', padx=(12, 0))
            if key in LOCAL_ONLY_SWITCHES and remote_fields.remote(self):   # N201: only the local sysop (core too)
                widget.state(['disabled'])
            self._vars[key] = var
            self._widgets[key] = widget
            self._tooltips.append(Tooltip(widget, self._get(TIP_KEYS[key])))
            return row                          # no row of its own
        if typ == 'bool':
            var = tk.BooleanVar(self, value=value)
            if key in PAIRED.values():          # N201: a row frame, the paired switch goes in there too
                cell = ttk.Frame(frame)
                cell.grid(row=row, column=0, columnspan=3, sticky='w', pady=FIELD_PADY)
                self._cells[key] = cell
                widget = ttk.Checkbutton(cell, text=label, variable=var, command=self._update_hints)
                widget.pack(side='left')
            else:
                widget = ttk.Checkbutton(frame, text=label, variable=var, command=self._update_hints)
                widget.grid(row=row, column=0, columnspan=3, sticky='w', pady=FIELD_PADY)
            hint = HINT_KEYS.get(key)
            if hint:
                row += 1
                self._hints[key] = ttk.Label(frame, wraplength=WRAP, justify='left', text=self._get(hint))
                self._hints[key].grid(row=row, column=0, columnspan=3, sticky='w', padx=(20, 0))
        else:
            ttk.Label(frame, text=label + ':').grid(row=row, column=0, sticky='w', pady=FIELD_PADY)
            var = tk.StringVar(self, value=value)
            cell = ttk.Frame(frame)
            cell.grid(row=row, column=1, columnspan=2, sticky='we', pady=FIELD_PADY, padx=(6, 0))
            wide = typ in ('path', 'list', 'host')
            widget = ttk.Entry(cell, textvariable=var, width=ENTRY_WIDTH.get(typ, 22))
            widget.pack(side='left', fill='x' if wide else None, expand=wide)
            if key == 'allowed_hosts':  # PRIO 135: whose name belongs here (THIS station's, not the client's)
                HelpButton(cell, lambda: self._get('rgui_help_hosts'), title=label).pack(side='left',
                                                                                         padx=(4, 0))
            if typ == 'path':           # a path only: the page never reads or shows the file's content
                ttk.Button(cell, text='…', width=2, command=lambda k=key: self._browse(k)).pack(side='left',
                                                                                             padx=(4, 0))
            trace_owned(self, var, 'write', lambda *_a: self._update_hints())
        self._vars[key] = var
        self._widgets[key] = widget
        tip = TIP_KEYS.get(key)
        if tip:
            self._tooltips.append(Tooltip(widget, self._get(tip)))
        return row + 1

    def _role_hint(self) -> str:
        """ the way to the role in the names the user DB window shows (as the web page's System-Web note) """
        from fnc.str_fnc import get_strTab
        parts = [self._get('user_db'), self._get('remote_rights')]
        title = get_strTab('sysweb_title', self._lang, warning=False)
        parts.append(title if title != 'sysweb_title' else 'System-Web')
        return self._get('rgui_role_hint').format(' › '.join(parts))

    def _wl_hint(self) -> str:
        """ N202: the way to the whitelist in the names the security window shows """
        from fnc.str_fnc import get_strTab
        title = get_strTab('sec_win_title', self._lang, warning=False).split(' – ')[0]
        parts = [title] + [get_strTab(k, self._lang, warning=False)
                           for k in ('sec_tab_rules', 'sec_rules_sub_protect', 'sec_whitelist')]
        return self._get('rgui_wl_hint').format(' › '.join(parts))

    # ------------------------------------------------------------------ events
    def _form_now(self) -> dict:
        return {key: var.get() for key, var in self._vars.items()}

    def _browse(self, key):
        if remote_fields.refuse_picker(self):     # PRIO 98: over the net a path of the core's computer
            return
        try:
            path = filedialog.askopenfilename(parent=self, filetypes=[('PEM', '*.pem *.crt *.key'), ('*', '*')])
        except tk.TclError:
            return
        if path:
            self._vars[key].set(path)

    def _update_hints(self):
        form = self._form_now()
        hint = rm.start_hint(form)
        if hint is None:
            self._start.configure(text='')
        elif hint[0] == 'alert':        # N199 SOLL A: a red warning, no error mark
            self._red(self._start, '▲ ' + self._get(hint[1]))
        else:
            show_state(self._start, hint[0], self._get(hint[1]))
        plain = rm.plain(form)
        for key, label in self._hints.items():
            if key == PAIRED['secrets_plain'] and form.get('secrets_plain') is True:   # N201: red at the switch
                self._red(label, self._get(SECRETS_PLAIN_HINT_KEY))
            elif plain:
                self._red(label, self._get(PLAIN_HINT_KEY))
            else:
                try:
                    label.configure(text=self._get(HINT_KEYS[key]), foreground='')
                except tk.TclError:
                    pass        # the page is being closed: nothing to show

    @staticmethod
    def _red(label, text):
        try:
            label.configure(text=text, foreground=state_color(label, 'down'))
        except tk.TclError:
            pass        # the page is being closed: nothing to show

    def _open_whitelist(self):
        """ N202: Security › Rules › Protection with the whitelist of the service gui chosen """
        # R73: through open_from_page - in front of the settings window, a reason instead of silence
        if not open_from_page.open_window(self, 'open_security_win', 'rules', front='security_win',
                                          what=self._get('rgui_open_whitelist').rstrip(' …')):
            return
        win = getattr(open_from_page.manager_of(self), 'security_win', None)
        if hasattr(win, 'show'):
            win.show('rules', section='protect', service='gui')

    def _open_user_db(self):
        """ R73 (user, 2.127.91): did nothing - open_user_db_win is on the main window's toplevel_manager, not on
        the main window. Now User DB > Remote Rights > access (System-Web, as the hint says), in front """
        open_from_page.open_window(self, 'open_user_db_win', tab='access', front='userdb_win',
                                   what=self._get('user_db'))

    # ------------------------------------------------------------------ state of the core
    def _show_run_state(self, status):
        state = rm.run_state(status, bool(self._vars['enabled'].get()))     # as entered: the save may still run
        if state is None:
            self._run.configure(text='')
            return
        tag, key, arg = state
        show_state(self._run, tag, self._get(key).format(arg) if arg else self._get(key))

    def _status_came(self, status):
        """ the answer to web.status (web_apply.read_status), in a later Tk round: the page may be gone """
        try:
            if self.winfo_exists():
                self._show_run_state(status)
        except tk.TclError:             # the settings window closed before the answer: nothing to show
            pass

    def _applied(self, _applied: bool):
        """ the core answered the save and web.apply (SECURITY>GUI-32; a failure is logged there) """
        try:
            if self.winfo_exists():
                web_apply.read_status(self, self._status_came)
        except tk.TclError:             # closed with OK meanwhile: the core applied anyway
            pass

    # ------------------------------------------------------------------ SettingsTab
    def has_changes(self) -> bool:
        return rm.has_changes(self.cfg_view().get_web_cfg(), self._form_now())

    def _confirmed(self, old: dict, new: dict) -> bool:
        """ a switch-on (or a move while on) is asked first: it opens a service that controls the station;
        switching remote_system on is asked with its own warning (SKIZZE 2.2). No (or no dialog): nothing saved """
        try:
            if rm.remote_system_on(old, new) and not messagebox.askyesno(
                    self._get('rgui_confirm_rs_title'), self._get('rgui_confirm_remote_system'), icon='warning',
                    parent=self):
                return False
            if rm.secrets_plain_on(old, new) and not messagebox.askyesno(          # N201
                    self._get('rgui_confirm_sp_title'), self._get('rgui_confirm_secrets_plain'), icon='warning',
                    parent=self):
                return False
            if not rm.switched_on(old, new):
                return True
            area = rm.area_of(new)
            return bool(messagebox.askyesno(self._get('rgui_confirm_title'),
                                            self._get('rgui_confirm_on').format(rm.address(area)), parent=self))
        except tk.TclError:
            return False

    @staticmethod
    def _audit_switches(old: dict, new: dict):
        """ audit gui_switch for each SKIZZE 2.2 switch the save changed (SKIZZE §3: switch, old -> new, who);
        never raises: the save stands """
        changes = rm.switch_changes(old, new)
        if not changes:
            return
        try:
            from core.security import get_security
            sec = get_security()
            for key, was, now in changes:
                sec.audit('gui', 'gui_switch', switch=key, old=was, new=now, by='local')
        except Exception as ex:     # noqa: BLE001 - only the audit line is missing
            logger.warning(f'Remote GUI page: audit gui_switch not written ({type(ex).__name__})')

    def save_config(self) -> bool:
        form = self._form_now()
        with cfg_tx(self) as tx:
            old = tx.get_web_cfg()      # the transaction's view: the web page may have written the section too
            new, errors = rm.collect(old, form)
            labels = {key: self._get(label) for key, _typ, label in rm.FIELDS}
            self.errors = [(key, msg, (labels.get(key, key),) + tuple(args)) for key, msg, args in errors]
            self.show_errors()
            if self.errors or new == old or not self._confirmed(old, new):
                return False
            tx.set_web_cfg(new)
            web_apply.apply_after_save(tx, self, self._applied)    # once the core stored it
        if not remote_fields.remote(self):     # SECURITY>WEB-48 KANN: in a --remote window the core audits cfg.set
            self._audit_switches(old, new)
        self._cfg = new
        self._form = rm.form_from_cfg(new)
        return True
