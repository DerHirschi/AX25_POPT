"""
Settings tab "Web" (PRIO 21, B-0155, KOORDINATION>GUI-75): one sub-tab each for BBS-Web and System-Web.

Built from the central schema (cfg/schema/web.py): every field with label, unit and help (tooltip).
Logic in gui/settings/web_model.py (Tk-free). Local only: no remote path writes this section.
allow_plain (N51): off by default; for the System-Web a confirmation and a lasting red warning.
"""
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from cfg.popt_config import POPT_CFG
from cfg.web_cfg import AREAS
from gui.gui_classes.guiCL_bind import trace_owned
from gui.routing.common import Tooltip
from gui.settings import web_model as wm
from gui.settings.port_settings.common import show_state
from gui.settings.settings_base import SettingsTab

ENTRY_WIDTH = {'host': 22, 'path': 28, 'list': 28, 'int': 8, 'float': 8, 'str': 22}
WRAP = 480                       # px: room for 10 % wider fonts at 1280x720 (user 22.12.)
# BBS web: what the web page offers, on an inner tab of its own, so the connection fits at 1280x720 with 10 %
# wider fonts and the plain text warning shown (user 22.12., settings without scroll bars)
FUNC_KEYS = ('reg_radio', 'reg_approve', 'aprs_map', 'converse', 'send', 'send_bulletins', 'map_tiles')
APPLY_POLL_MS = 100              # check of the apply worker (WEB-8)


class WebSettings(SettingsTab):
    def __init__(self, tabctl, settings_win=None):
        SettingsTab.__init__(self, tabctl, settings_win)
        self._cfg = POPT_CFG.get_web_cfg()
        self._form = wm.form_from_cfg(self._cfg)
        self._vars = {area: {} for area in AREAS}
        self._plain_labels = {}
        self._map_label = None          # PRIO 66 O2: state of the offline tile source under map_tiles
        self._map_shown = None          # mode the map label shows (checked again only when it changes)
        self._start_labels = {}
        self._run_labels = {}
        self._apply_gen = 0             # newest save; an older apply result is not shown
        self._widgets = {area: {} for area in AREAS}
        self._tooltips = []
        self._inner_tabs = {}           # area -> inner notebook (BBS web: connection, functions)

        areas = ttk.Notebook(self)
        areas.pack(fill='both', expand=True, padx=10, pady=(4, 2))     # user 22.12.: height for wider fonts
        for area in AREAS:
            areas.add(self._build_area(areas, area), text=f' {wm.area_title(area, self._lang)} ')
        foot = ttk.Frame(self)
        foot.pack(fill='x', padx=10, pady=(0, 6))
        ttk.Label(foot, text=self._get('web_restart_note'), wraplength=900, justify='left').pack(anchor='w')
        error_label = ttk.Label(foot, wraplength=900, justify='left')
        error_label.pack(anchor='w', pady=(4, 0))
        self.set_error_label(error_label)
        for area in AREAS:
            self._update_hints(area)
        self._sys_unavailable()
        self._show_run_state(self._web_status())

    # ------------------------------------------------------------------ build
    def _build_area(self, parent, area):
        """ One sub-tab: left connection and TLS (with the hints), right the limits. BBS web: the functions of the
        web page on an inner tab of their own (user 22.12., settings without scroll bars). """
        has_funcs = any(f['key'] in FUNC_KEYS for f in wm.fields(area))
        outer = page = ttk.Frame(parent, padding=(4, 2))
        funcs = None
        if has_funcs:
            inner = ttk.Notebook(outer)
            inner.pack(fill='both', expand=True)
            page = ttk.Frame(inner, padding=(4, 4))
            funcs = ttk.Frame(inner, padding=(10, 8))
            funcs.columnconfigure(1, weight=1)
            inner.add(page, text=f' {self._get("web_grp_conn")} ')
            inner.add(funcs, text=f' {self._get("web_grp_funcs")} ')
            self._inner_tabs[area] = inner
        page.columnconfigure(0, weight=3, uniform='web')
        page.columnconfigure(1, weight=2, uniform='web')
        conn = ttk.LabelFrame(page, text=self._get('web_grp_conn'), padding=(10, 6))
        conn.grid(row=0, column=0, sticky='nsew', padx=(0, 6))
        limits = ttk.LabelFrame(page, text=self._get('web_grp_limits'), padding=(10, 6))
        limits.grid(row=0, column=1, sticky='nsew')
        rows = {id(conn): 0, id(limits): 0, id(funcs): 0}
        for field in wm.fields(area):
            if field['key'] in FUNC_KEYS:
                frame = funcs
            elif field['type'] in ('int', 'float') and field['key'] != 'port':
                frame = limits
            else:
                frame = conn
            rows[id(frame)] = self._build_field(frame, area, field, rows[id(frame)])
        start = ttk.Label(conn, wraplength=WRAP, justify='left')
        start.grid(row=rows[id(conn)], column=0, columnspan=3, sticky='w', pady=(8, 0))
        self._start_labels[area] = start
        run = ttk.Label(conn, wraplength=WRAP, justify='left')     # what the server really does (WEB-7)
        run.grid(row=rows[id(conn)] + 1, column=0, columnspan=3, sticky='w', pady=(4, 0))
        self._run_labels[area] = run
        return outer

    def _build_field(self, frame, area, field, row) -> int:
        """ Label and widget of one schema field in row; returns the next free row. """
        frame.columnconfigure(1, weight=1)
        key, typ = field['key'], field['type']
        label = wm.text_of(field['label'], self._lang)
        value = self._form[area][key]
        if typ == 'bool':
            var = tk.BooleanVar(self, value=value)
            widget = ttk.Checkbutton(frame, text=label, variable=var,
                                     command=lambda a=area, k=key: self._on_bool(a, k))
            widget.grid(row=row, column=0, columnspan=3, sticky='w', pady=2)
        elif typ == 'choice':
            ttk.Label(frame, text=label + ':').grid(row=row, column=0, sticky='w', pady=2)
            var = tk.StringVar(self, value=value)
            names = wm.choice_names(field, self._lang)
            shown = tk.StringVar(self, value=dict(names).get(value, names[0][1]))
            widget = ttk.Combobox(frame, textvariable=shown, values=[n for _v, n in names], state='readonly',
                                  width=max(len(n) for _v, n in names) + 2)
            widget.grid(row=row, column=1, columnspan=2, sticky='w', pady=2, padx=(6, 0))
            widget.bind('<<ComboboxSelected>>',
                        lambda _e, a=area, f=field, v=var, sh=shown: self._on_choice(a, f, v, sh))
        else:
            ttk.Label(frame, text=label + ':').grid(row=row, column=0, sticky='w', pady=2)
            var = tk.StringVar(self, value=value)
            cell = ttk.Frame(frame)
            cell.grid(row=row, column=1, columnspan=2, sticky='we', pady=2, padx=(6, 0))
            wide = typ in ('path', 'list', 'host')
            widget = ttk.Entry(cell, textvariable=var, width=ENTRY_WIDTH.get(typ, 22))
            widget.pack(side='left', fill='x' if wide else None, expand=wide)
            if field['unit']:
                ttk.Label(cell, text=field['unit']).pack(side='left', padx=(4, 0))
            if typ == 'path':
                ttk.Button(cell, text='…', width=2,
                           command=lambda a=area, k=key: self._browse(a, k)).pack(side='left', padx=(4, 0))
            trace_owned(self, var, 'write', lambda *_a, a=area: self._update_hints(a))
        self._vars[area][key] = var
        self._widgets[area][key] = widget
        self._tooltips.append(Tooltip(widget, wm.text_of(field['help'], self._lang)))
        row += 1
        if key == 'allow_plain':
            plain = ttk.Label(frame, wraplength=WRAP, justify='left')
            plain.grid(row=row, column=0, columnspan=3, sticky='w', padx=(20, 0), pady=(0, 4))
            plain.grid_remove()                     # shown only while allow_plain is on
            self._plain_labels[area] = plain
            row += 1
        if key == 'map_tiles':
            hint = ttk.Label(frame, wraplength=WRAP, justify='left')
            hint.grid(row=row, column=0, columnspan=3, sticky='w', padx=(20, 0), pady=(0, 4))
            hint.grid_remove()                      # shown only for 'folder' and 'mbtiles'
            self._map_label = hint
            row += 1
        return row

    # ------------------------------------------------------------------ events
    def _form_now(self) -> dict:
        return {area: {key: var.get() for key, var in self._vars[area].items()} for area in AREAS}

    def _on_bool(self, area, key):
        if key == 'allow_plain':
            var = self._vars[area][key]
            was_on = bool(self._form[area]['allow_plain'])
            if wm.needs_confirm(area, was_on, var.get()) and not self._confirm_plain(area):
                var.set(False)
        self._update_hints(area)

    def _on_choice(self, area, field, var, shown):
        names = wm.choice_names(field, self._lang)
        new = next((v for v, n in names if n == shown.get()), names[0][0])
        if wm.needs_choice_confirm(field['key'], var.get(), new) and not self._confirm_choice(field):
            shown.set(dict(names).get(var.get(), names[0][1]))
            return
        var.set(new)
        self._update_hints(area)

    def _confirm_choice(self, field) -> bool:
        """ map_tiles 'fetch' (PRIO 66 K3): the schema help says what happens; asked, default no. """
        try:
            return bool(messagebox.askyesno(wm.text_of(field['label'], self._lang),
                                            self._get('web_plain_confirm').format(
                                                wm.text_of(field['help'], self._lang)),
                                            icon='warning', default='no', parent=self))
        except tk.TclError:
            return False

    def _confirm_plain(self, area) -> bool:
        warning = wm.plain_warning(area, {'allow_plain': True}, self._lang)[1]
        try:
            return bool(messagebox.askyesno(self._get('web_plain_confirm_title'),
                                            self._get('web_plain_confirm').format(warning),
                                            icon='warning', default='no', parent=self))
        except tk.TclError:
            return False

    def _browse(self, area, key):
        try:
            path = filedialog.askopenfilename(parent=self, filetypes=[('PEM', '*.pem *.crt *.key'), ('*', '*')])
        except tk.TclError:
            return
        if path:
            self._vars[area][key].set(path)

    def _update_hints(self, area):
        if area not in self._start_labels:
            return
        form_area = self._form_now()[area]
        plain = wm.plain_warning(area, form_area, self._lang)
        label = self._plain_labels.get(area)
        if label is not None:
            if plain:
                show_state(label, plain[0], plain[1])
                label.grid()
            else:
                label.configure(text='')
                label.grid_remove()
        if 'map_tiles' in form_area:
            self._update_map_hint(form_area['map_tiles'])
        if area == 'sys' and not wm.sys_available():
            show_state(self._start_labels[area], 'wait', self._get('web_sys_w4'))
            return
        hint = wm.start_hint(form_area)
        if hint:
            show_state(self._start_labels[area], hint[0], self._get(hint[1]))
        else:
            show_state(self._start_labels[area], 'off', self._get('web_hint_off'))

    def _update_map_hint(self, mode):
        """ PRIO 66 O2: is the offline tile source there (local reads only, checked when the choice changes). """
        if self._map_label is None or mode == self._map_shown:
            return
        self._map_shown = mode
        hint = wm.map_source_hint(mode, self._lang)
        if hint:
            show_state(self._map_label, hint[0], hint[1])
            self._map_label.grid()
        else:
            self._map_label.configure(text='')
            self._map_label.grid_remove()

    # ------------------------------------------------------------------ running state (KOORDINATION>WEB-7)
    def _sys_unavailable(self):
        """ System-Web not built yet (W4): its switch greyed out with a note instead of silently doing nothing. """
        if wm.sys_available():
            return
        widget = self._widgets['sys'].get('enabled')
        if widget is not None:
            widget.state(['disabled'])
            self._tooltips.append(Tooltip(widget, self._get('web_sys_w4')))
        show_state(self._start_labels['sys'], 'wait', self._get('web_sys_w4'))

    @staticmethod
    def _web_status():
        try:
            from web.service import get_web_service
        except ImportError:
            return None
        service = get_web_service()
        if service is None:
            return None
        try:
            return service.status()
        except Exception:
            return None

    def _show_run_state(self, status):
        form = self._form_now()
        for area, label in self._run_labels.items():
            state = wm.run_state(None if status is None else status.get(area), bool(form[area].get('enabled')))
            if state is None:
                label.configure(text='')
            else:
                show_state(label, state[0], self._get(state[1]).format(state[2]))

    def _apply_web(self, old: dict, new: dict):
        """ After saving: the web server takes the settings at once; warn about plain text in the network. """
        try:
            from web.service import apply_web
        except ImportError:
            apply_web = None
        if apply_web is None:
            self._show_run_state(None)
        else:
            # stopping a listener can take up to ~2 s: never in the Tk thread (KOORDINATION>WEB-8)
            self._apply_gen += 1
            box = {'gen': self._apply_gen}
            worker = threading.Thread(target=self._apply_worker, args=(apply_web, box), name='WebApply', daemon=True)
            worker.start()
            self.after(APPLY_POLL_MS, self._apply_poll, box, worker)
        plain = [a for a in wm.plain_on_net(new) if a not in wm.plain_on_net(old)]
        if plain:
            areas = ', '.join(wm.area_title(a, self._lang) for a in plain)
            try:
                messagebox.showwarning(self._get('web_plain_saved_title'),
                                       self._get('web_plain_saved').format(areas), parent=self)
            except tk.TclError:
                pass

    @staticmethod
    def _apply_worker(apply_web, box: dict):
        """ Worker thread: only web.service, no Tk. apply_web never raises; the guard is for a stub. """
        try:
            box['status'] = apply_web()
        except Exception:
            box['status'] = None

    def _apply_poll(self, box: dict, worker):
        """ Tk thread: shows the result once the worker is done; an older save's result is dropped. """
        try:
            if not self.winfo_exists():
                return
            if worker.is_alive():
                self.after(APPLY_POLL_MS, self._apply_poll, box, worker)
                return
        except tk.TclError:             # window closed meanwhile: the web server applied anyway
            return
        if box['gen'] == self._apply_gen:
            self._show_run_state(box.get('status'))

    # ------------------------------------------------------------------ SettingsTab
    def has_changes(self) -> bool:
        return wm.has_changes(POPT_CFG.get_web_cfg(), self._form_now())

    def save_config(self) -> bool:
        old = POPT_CFG.get_web_cfg()
        new, self.errors = wm.collect(old, self._form_now(), self._lang)
        self.show_errors()
        if self.errors or new == old:
            return False
        POPT_CFG.set_web_cfg(new)
        self._cfg = new
        self._form = wm.form_from_cfg(new)
        self._apply_web(old, new)
        return True
