"""
Settings page "Remote GUI" (Lücken-Audit vor RC; plan DEV-GUI/berichte/PLAN_S3_FERN_GUI_LISTENER_SEITE.md): the
listener 'gui' of the remote GUI (S3.1, web/gui_listener.py) - on/off, address, port, TLS files, allowed host
names, limits, where the role is set, and what the core really does. One page, no scroll, no sub tabs.

Logic in gui/settings/remote_gui_model.py (Tk-free). Local only: written with set_web_cfg (section web), never
over the network; no allow_plain (always off for this listener). The notice when the listener opens to the network
comes from the core at its start (DEV-Core); the page asks before saving a switch-on and shows the state.
"""
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG  # noqa: F401  (the local mirror reads this module's POPT_CFG)
from gui.gui_classes.guiCL_bind import trace_owned
from gui.routing.common import Tooltip
from gui.settings import remote_gui_model as rm
from gui.settings.cfg_write import cfg_tx
from gui.settings.port_settings.common import show_state
from gui.settings.settings_base import SettingsTab

ENTRY_WIDTH = {'host': 22, 'path': 30, 'list': 30, 'int': 8}
WRAP = 470                      # px: room for 10 % wider fonts at 1280x720 (as the web page)
FIELD_PADY = 1
APPLY_POLL_MS = 100
LIMIT_KEYS = ('max_gui', 'max_unauth', 'idle_s', 'max_s')
TIP_KEYS = {'host': 'rgui_tip_host', 'allowed_hosts': 'rgui_tip_hosts', 'tls_cert': 'rgui_tip_tls',
            'tls_key': 'rgui_tip_tls', 'idle_s': 'rgui_tip_idle', 'max_s': 'rgui_tip_max_s'}


class RemoteGuiSettings(SettingsTab):
    def __init__(self, tabctl, settings_win=None):
        SettingsTab.__init__(self, tabctl, settings_win)
        self._cfg = self.cfg_view().get_web_cfg()
        self._form = rm.form_from_cfg(self._cfg)
        self._vars = {}
        self._widgets = {}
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
        cols.columnconfigure(0, weight=3, uniform='rgui')
        cols.columnconfigure(1, weight=2, uniform='rgui')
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
        self._run = ttk.Label(conn, wraplength=WRAP, justify='left')
        self._run.grid(row=rows[id(conn)] + 1, column=0, columnspan=3, sticky='w', pady=(2, 0))

        ttk.Label(role, wraplength=WRAP * 2 // 3, justify='left', text=self._role_hint()).pack(side='top', anchor='w')
        self._userdb_btn = ttk.Button(role, text=self._get('rgui_open_userdb'), command=self._open_user_db)
        self._userdb_btn.pack(side='top', anchor='w', pady=(4, 2))

        self._update_hints()
        self._show_run_state(self._status())

    # ------------------------------------------------------------------ build
    def _build_field(self, frame, key, typ, label_key, row) -> int:
        frame.columnconfigure(1, weight=1)
        label = self._get(label_key)
        value = self._form[key]
        if typ == 'bool':
            var = tk.BooleanVar(self, value=value)
            widget = ttk.Checkbutton(frame, text=label, variable=var, command=self._update_hints)
            widget.grid(row=row, column=0, columnspan=3, sticky='w', pady=FIELD_PADY)
        else:
            ttk.Label(frame, text=label + ':').grid(row=row, column=0, sticky='w', pady=FIELD_PADY)
            var = tk.StringVar(self, value=value)
            cell = ttk.Frame(frame)
            cell.grid(row=row, column=1, columnspan=2, sticky='we', pady=FIELD_PADY, padx=(6, 0))
            wide = typ in ('path', 'list', 'host')
            widget = ttk.Entry(cell, textvariable=var, width=ENTRY_WIDTH.get(typ, 22))
            widget.pack(side='left', fill='x' if wide else None, expand=wide)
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

    # ------------------------------------------------------------------ events
    def _form_now(self) -> dict:
        return {key: var.get() for key, var in self._vars.items()}

    def _browse(self, key):
        try:
            path = filedialog.askopenfilename(parent=self, filetypes=[('PEM', '*.pem *.crt *.key'), ('*', '*')])
        except tk.TclError:
            return
        if path:
            self._vars[key].set(path)

    def _update_hints(self):
        hint = rm.start_hint(self._form_now())
        if hint is None:
            self._start.configure(text='')
        else:
            show_state(self._start, hint[0], self._get(hint[1]))

    def _open_user_db(self):
        root = getattr(self._settings_win, '_root_win', None)
        fnc = getattr(root, 'open_user_db_win', None)
        if callable(fnc):
            fnc()

    # ------------------------------------------------------------------ state of the core
    @staticmethod
    def _status():
        try:
            from web.service import get_web_service
        except ImportError:
            return None
        service = get_web_service()
        if service is None:
            return None
        try:
            return service.status()
        except Exception as ex:     # noqa: BLE001 - a state line only
            logger.warning(f'Remote GUI page: web status not read ({ex})')
            return None

    def _show_run_state(self, status):
        state = rm.run_state(status, bool(self._form.get('enabled')))
        if state is None:
            self._run.configure(text='')
            return
        tag, key, arg = state
        show_state(self._run, tag, self._get(key).format(arg) if arg else self._get(key))

    def _start_apply(self):
        """ after the core stored the section: the web service starts or stops the listener (as the web page) """
        try:
            from web.service import apply_web
        except ImportError:
            return
        self._apply_gen += 1
        box = {'gen': self._apply_gen}
        worker = threading.Thread(target=self._apply_worker, args=(apply_web, box), name='RemoteGuiApply',
                                  daemon=True)
        worker.start()
        try:
            self.after(APPLY_POLL_MS, self._apply_poll, box, worker)
        except tk.TclError:             # closed with OK meanwhile: the service applies anyway
            pass

    @staticmethod
    def _apply_worker(apply_web, box: dict):
        try:
            box['status'] = apply_web()
        except Exception:               # noqa: BLE001 - apply_web never raises; the guard is for a stub
            box['status'] = None

    def _apply_poll(self, box: dict, worker):
        try:
            if not self.winfo_exists():
                return
            if worker.is_alive():
                self.after(APPLY_POLL_MS, self._apply_poll, box, worker)
                return
        except tk.TclError:
            return
        if box['gen'] == self._apply_gen:
            self._show_run_state(box.get('status'))

    # ------------------------------------------------------------------ SettingsTab
    def has_changes(self) -> bool:
        return rm.has_changes(self.cfg_view().get_web_cfg(), self._form_now())

    def _confirmed(self, old: dict, new: dict) -> bool:
        """ a switch-on (or a move while on) is asked first: it opens a service that controls the station """
        if not rm.switched_on(old, new):
            return True
        area = rm.area_of(new)
        try:
            return bool(messagebox.askyesno(self._get('rgui_confirm_title'),
                                            self._get('rgui_confirm_on').format(rm.address(area)), parent=self))
        except tk.TclError:
            return False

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
            tx.on_done(lambda _failed: self._start_apply())
        self._cfg = new
        self._form = rm.form_from_cfg(new)
        return True
