"""
    PoPT - APRS settings, page "Bulletins (send)" (N128, doc/protokolle/aprs_bulletins.md 7.1 / 7.4).

    - switches of 7.1: master switch 'aprs_bln_tx_active' (asks before it is switched on: it sends on air),
      user lines 'aprs_bln_user_tx', the RF ports for users, allow and block list (base calls)
    - the sysop lines 'aprs_bln_tx': id, group, text (counter up to 67), ports, interval, lifetime, active;
      every line is checked like aprs.bln_tx_set (cfg.schema.aprs_bln.normalize_line strict): a refused line is not taken
    - the user lines of the core (aprs.bln_tx_list) with "Stop" and "Delete" (aprs.bln_tx_stop / _delete)

    No scroll bar, no sub-tab (KOORDINATION 26.12.): 10 sysop lines at most, the user list shows 4 rows and
    "... more". Without a core (Fern-GUI, closed core) the page is readable and the actions are greyed out.
    Text from the air (user lines) goes through safe_text. Answers of the facade may be frozen (Mapping,
    tuple): only read, never changed. Factory values stay: a key is only written when it differs.
"""
import tkinter as tk
from collections.abc import Mapping
from tkinter import messagebox, ttk

from cfg.schema.aprs_bln import (BlnError, CFG_DEFAULTS, SYSOP_ACTIVE_MAX, TEXT_MAX, _call_list, normalize_line,
                                  parse_id, sysop_limits)
from cfg.log_helpers import safe_text
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from gui.aprs import aprs_ui
from gui.gui_classes.guiCL_tooltip import Tooltip
from gui.guiMain import ui_access
from gui.guiMain.ask_again import AskAgain, after_again
from gui.settings.port_settings.radio_ports import radio_cfg_ids

LINES_MAX = SYSOP_ACTIVE_MAX        # the table shows every sysop line (no scroll bar)
USER_ROWS = 4                       # user lines shown, the rest as "... more"
KEYS = ('aprs_bln_tx_active', 'aprs_bln_tx', 'aprs_bln_user_tx', 'aprs_bln_user_ports', 'aprs_bln_user_allow',
        'aprs_bln_user_block')


def _ports_text(ports) -> str:
    return ','.join(str(p) for p in (ports or ()))


def _ports_of(text: str) -> list:
    """ '1, 2' -> [1, 2]; a bad word -> None """
    out = []
    for word in str(text or '').replace(';', ',').replace(' ', ',').split(','):
        if not word:
            continue
        if not (word.isascii() and word.isdigit()):
            return None
        if int(word) not in out:
            out.append(int(word))
    return out


def _calls_of(text: str):
    """ 'md1abc, MD2XYZ-7' -> (['MD1ABC', 'MD2XYZ'], []) ; bad words in the second list """
    words = [w for w in str(text or '').replace(';', ',').replace(' ', ',').split(',') if w]
    good = [w for w in words if _call_list([w]) is not None]
    return _call_list(good) or [], [w for w in words if w not in good]


def _left(seconds) -> str:
    try:
        seconds = int(seconds)
    except (TypeError, ValueError):
        return ''
    return f'{seconds // 3600}:{seconds % 3600 // 60:02d}' if seconds > 0 else '-'


TEXT_ENTRY_WIDTH = 56          # characters of the text field (was 60)


class APRSblnTxSettings(ttk.Frame):
    def __init__(self, tabctl, root_win):
        ttk.Frame.__init__(self, tabctl)
        self._root_win = root_win
        self._lang = POPT_CFG.get_guiCFG_language()
        aprs_cfg = self._aprs_cfg()
        self._radio_ports = [int(p) for p in radio_cfg_ids(aprs_ui.cfg(self).get_port_CFGs())
                             if str(p).isdigit()]
        self.lines = [ln for ln in (normalize_line(dict(x)) for x in aprs_cfg.get('aprs_bln_tx', []) or []
                                    if isinstance(x, Mapping)) if ln is not None][:LINES_MAX]
        self.user_rows = []

        # --- switches (7.1) ---
        top = ttk.LabelFrame(self, text=self._s('bt_switches'))
        top.pack(fill='x', padx=10, pady=(2, 1))
        self.master_var = tk.BooleanVar(self, value=aprs_cfg.get('aprs_bln_tx_active', False) is True)
        self.user_var = tk.BooleanVar(self, value=aprs_cfg.get('aprs_bln_user_tx', False) is True)
        ttk.Checkbutton(top, text=self._s('bt_master'), variable=self.master_var,
                        command=self._on_master).grid(row=0, column=0, columnspan=2, sticky='w', padx=3, pady=1)
        ttk.Checkbutton(top, text=self._s('bt_user'), variable=self.user_var).grid(
            row=0, column=2, sticky='w', padx=3, pady=1)
        ports_f = ttk.Frame(top)
        ports_f.grid(row=0, column=3, sticky='w', padx=3, pady=1)
        ttk.Label(ports_f, text=self._s('bt_user_ports')).grid(row=0, column=0, sticky='w', padx=(0, 4))
        user_ports = [p for p in (aprs_cfg.get('aprs_bln_user_ports', []) or []) if not isinstance(p, bool)]
        self.port_vars = {}
        for col, port in enumerate(self._radio_ports):
            var = tk.BooleanVar(self, value=port in user_ports or str(port) in [str(p) for p in user_ports])
            self.port_vars[port] = var
            ttk.Checkbutton(ports_f, text=str(port), variable=var).grid(row=0, column=col + 1, sticky='w', padx=(0, 3))
        self.allow_var = tk.StringVar(self, value=', '.join(_call_list(list(aprs_cfg.get(
            'aprs_bln_user_allow', []) or [])) or []))
        self.block_var = tk.StringVar(self, value=', '.join(_call_list(list(aprs_cfg.get(
            'aprs_bln_user_block', []) or [])) or []))
        allow_l = ttk.Label(top, text=self._s('bt_allow'))
        allow_l.grid(row=1, column=0, sticky='w', padx=3, pady=(1, 3))
        allow_e = ttk.Entry(top, textvariable=self.allow_var, width=20)
        allow_e.grid(row=1, column=1, sticky='w', padx=3, pady=(1, 3))
        for widget in (allow_l, allow_e):
            Tooltip(widget, text=self._s('bt_allow_tip'))
        ttk.Label(top, text=self._s('bt_block')).grid(row=1, column=2, sticky='e', padx=3, pady=(1, 3))
        ttk.Entry(top, textvariable=self.block_var, width=20).grid(row=1, column=3, sticky='w', padx=3, pady=(1, 3))

        # --- sysop lines ---
        mid = ttk.LabelFrame(self, text=self._s('bt_sysop'))
        mid.pack(fill='x', padx=10, pady=1)
        cols = ('id', 'text', 'ports', 'int', 'dur', 'active')
        self.tree = ttk.Treeview(mid, columns=cols, show='headings', height=LINES_MAX, selectmode='browse')
        for col, width in zip(cols, (70, 470, 70, 70, 70, 50)):
            self.tree.heading(col, text=self._s(f'bt_col_{col}'))
            self.tree.column(col, width=width, stretch=col == 'text')
        self.tree.grid(row=0, column=0, columnspan=8, sticky='we', padx=5, pady=0)
        self.tree.bind('<<TreeviewSelect>>', self._on_select)
        self.id_var = tk.StringVar(self, value='')
        self.text_var = tk.StringVar(self, value='')
        self.int_var = tk.StringVar(self, value='')
        self.dur_var = tk.StringVar(self, value='')
        self.ports_var = tk.StringVar(self, value='')
        self.active_var = tk.BooleanVar(self, value=False)
        self.count_var = tk.StringVar(self, value=f'0/{TEXT_MAX}')
        self.text_var.trace_add('write', lambda *_a: self.count_var.set(f'{len(self.text_var.get())}/{TEXT_MAX}'))
        edit = ttk.Frame(mid)
        edit.grid(row=1, column=0, columnspan=8, sticky='w', padx=5, pady=(1, 2))
        ttk.Label(edit, text=self._s('bt_id')).grid(row=0, column=0, sticky='w')
        ttk.Entry(edit, textvariable=self.id_var, width=9).grid(row=0, column=1, sticky='w', padx=(2, 8))
        ttk.Label(edit, text=self._s('bt_text')).grid(row=0, column=2, sticky='w')
        # R82 (vps fit, awdark NL +10 %: the row 7 px too wide): TEXT_ENTRY_WIDTH, the field scrolls; the counter
        # beside it shows the length
        ttk.Entry(edit, textvariable=self.text_var, width=TEXT_ENTRY_WIDTH).grid(row=0, column=3, columnspan=5,
                                                                                 sticky='w', padx=(2, 4))
        ttk.Label(edit, textvariable=self.count_var, width=6).grid(row=0, column=8, sticky='w')
        ttk.Label(edit, text=self._s('bt_interval')).grid(row=1, column=0, sticky='w', pady=(1, 0))
        ttk.Entry(edit, textvariable=self.int_var, width=5).grid(row=1, column=1, sticky='w', padx=(2, 4))
        ttk.Label(edit, text=self._s('bt_duration')).grid(row=1, column=2, sticky='w')
        ttk.Entry(edit, textvariable=self.dur_var, width=5).grid(row=1, column=3, sticky='w', padx=(2, 4))
        ttk.Label(edit, text=self._s('bt_ports')).grid(row=1, column=4, sticky='w')
        ttk.Entry(edit, textvariable=self.ports_var, width=6).grid(row=1, column=5, sticky='w', padx=(2, 4))
        ttk.Checkbutton(edit, text=self._s('bt_col_active'), variable=self.active_var).grid(row=1, column=6,
                                                                                             sticky='w')
        btns = ttk.Frame(edit)
        btns.grid(row=1, column=7, columnspan=2, sticky='w', padx=(4, 0))
        self._new_btn = ttk.Button(btns, text=self._s('bt_new'), command=self.new_line)
        self._new_btn.pack(side='left')
        ttk.Button(btns, text=self._s('bt_apply'), command=self.apply_line).pack(side='left', padx=2)
        ttk.Button(btns, text=self._s('bt_delete'), command=self.delete_line).pack(side='left')
        self._fill_tree()

        # --- user lines (core) ---
        self._low = low = ttk.LabelFrame(self, text=self._s('bt_users'))
        low.pack(fill='x', padx=10, pady=(1, 2))
        ucols = ('call', 'id', 'text', 'left')
        self.user_tree = ttk.Treeview(low, columns=ucols, show='headings', height=USER_ROWS, selectmode='browse')
        for col, width in zip(ucols, (100, 70, 520, 70)):
            self.user_tree.heading(col, text=self._s(f'bt_col_{col}'))
            self.user_tree.column(col, width=width, stretch=col == 'text')
        self.user_tree.grid(row=0, column=0, rowspan=3, sticky='we', padx=5, pady=0)
        self._stop_btn = ttk.Button(low, text=self._s('bt_stop'), command=lambda: self.user_action('stop'))
        self._stop_btn.grid(row=0, column=1, sticky='we', padx=5, pady=2)
        self._del_btn = ttk.Button(low, text=self._s('bt_delete'), command=lambda: self.user_action('delete'))
        self._del_btn.grid(row=1, column=1, sticky='we', padx=5, pady=2)
        self.more_var = tk.StringVar(self, value='')     # shown in the frame title: no extra height (fit)
        self.refresh_users()

    # ------------------------------------------------------------------
    def _s(self, key: str) -> str:
        return get_strTab(key, self._lang)

    def _aprs_cfg(self) -> dict:
        cfg = self._root_win.get_aprs_cfg()
        return cfg if isinstance(cfg, dict) else {}

    def _warn(self, key: str, *values):
        logger.warning(f"APRS settings bulletins: {key}")      # no text of a line in the log
        messagebox.showwarning(get_strTab('aprs_set_err_title', self._lang), self._s(key).format(*values),
                               parent=self)

    def core_ok(self) -> bool:
        """ a core to ask: the user lines and their actions need it (Fern-GUI, closed core: greyed out) """
        try:
            return ui_access.client_of(aprs_ui.main_gui(self)) is not None
        except Exception as ex:     # noqa: BLE001 - a missing window part: no core, nothing more
            logger.debug(f'APRS settings bulletins: no core ({type(ex).__name__})')
            return False

    # ------------------------------------------------------------------ master switch
    def _on_master(self):
        """ switching on sends on air: ask first, with the number of active sysop lines and their ports """
        if not self.master_var.get():
            return
        active = [ln for ln in self.lines if ln['active']]
        ports = sorted({p for ln in active for p in ln['ports']})
        if not messagebox.askyesno(self._s('bt_confirm_title'),
                                   self._s('bt_confirm').format(len(active), _ports_text(ports) or '-'),
                                   parent=self):
            self.master_var.set(False)

    # ------------------------------------------------------------------ sysop lines
    def _fill_tree(self):
        self.tree.delete(*self.tree.get_children())
        for nr, ln in enumerate(self.lines):
            self.tree.insert('', 'end', iid=str(nr), values=(
                ln['id'] + ln['group'], safe_text(ln['text'], TEXT_MAX), _ports_text(ln['ports']),
                ln['interval_min'], ln['duration_min'], 'x' if ln['active'] else ''))
        self._new_btn.state(['disabled'] if len(self.lines) >= LINES_MAX else ['!disabled'])

    def _selected(self):
        sel = self.tree.selection()
        return int(sel[0]) if sel and sel[0].isdigit() and int(sel[0]) < len(self.lines) else None

    def _on_select(self, _event=None):
        nr = self._selected()
        if nr is None:
            return
        ln = self.lines[nr]
        self.id_var.set(ln['id'] + ln['group'])
        self.text_var.set(ln['text'])
        self.int_var.set(str(ln['interval_min']))
        self.dur_var.set(str(ln['duration_min']))
        self.ports_var.set(_ports_text(ln['ports']))
        self.active_var.set(ln['active'])

    def new_line(self):
        self.tree.selection_remove(*self.tree.selection())
        for var in (self.id_var, self.text_var, self.int_var, self.dur_var):
            var.set('')
        self.ports_var.set(_ports_text(self._radio_ports[:1]))
        self.active_var.set(False)

    def _edit_line(self):
        """ the edit row as a line checked like aprs.bln_tx_set (strict), or None after a warning """
        try:
            bid, group = parse_id(self.id_var.get())
        except BlnError:
            bid, group = '', ''
        limits = sysop_limits(bid or '0')
        number = (lambda text, default: int(text) if text.strip().isascii() and text.strip().isdigit()
                  else (default if not text.strip() else None))
        line = {'id': bid, 'group': group, 'text': self.text_var.get(), 'ports': _ports_of(self.ports_var.get()),
                'interval_min': number(self.int_var.get(), limits[0][0]),
                'duration_min': number(self.dur_var.get(), limits[1][0]), 'active': bool(self.active_var.get())}
        bad_port = line['ports'] is None or any(p not in self._radio_ports for p in line['ports'] or ())
        clean = None if (not bid or bad_port) else normalize_line(line, strict=True)
        if clean is None:
            self._warn('bt_err_line', f'{limits[0][1]}-{limits[0][2]}', f'{limits[1][1]}-{limits[1][2]}', TEXT_MAX)
        return clean

    def apply_line(self) -> bool:
        clean = self._edit_line()
        if clean is None:
            return False
        nr = self._selected()
        key = (clean['id'], clean['group'])
        if any((ln['id'], ln['group']) == key for i, ln in enumerate(self.lines) if i != nr):
            self._warn('bt_err_dup', clean['id'] + clean['group'])
            return False
        if nr is None:
            if len(self.lines) >= LINES_MAX:
                self._warn('bt_err_full', LINES_MAX)
                return False
            self.lines.append(clean)
            nr = len(self.lines) - 1
        else:
            self.lines[nr] = clean
        self._fill_tree()
        self.tree.selection_set(str(nr))
        return True

    def delete_line(self) -> bool:
        nr = self._selected()
        if nr is None:
            return False
        del self.lines[nr]
        self._fill_tree()
        self.new_line()
        return True

    # ------------------------------------------------------------------ user lines (core)
    def refresh_users(self):
        if self.core_ok():
            aprs_ui.ask(self, 'aprs.bln_tx_list', self._fill_users)     # R68: without waiting
        else:
            self._fill_users(None)

    def _fill_users(self, answer):
        if not self.winfo_exists():
            return
        rows = []
        live = False
        if answer is not None:
            # a closed client is still a client: no list from the core (None, refusal) counts as no core (GUI-2-10)
            live = isinstance(answer, (list, tuple))
            if live:
                rows = [r for r in answer if isinstance(r, Mapping) and r.get('kind') == 'user']
        self._core_live = live
        self.user_rows = rows
        self.user_tree.delete(*self.user_tree.get_children())
        for nr, row in enumerate(rows[:USER_ROWS]):
            self.user_tree.insert('', 'end', iid=str(nr), values=(
                safe_text(row.get('call', ''), 10), safe_text(str(row.get('id', '')) + str(row.get('group', '')), 6),
                safe_text(row.get('text', ''), TEXT_MAX), _left(row.get('left_s'))))
        if not live:
            self.more_var.set(self._s('bt_no_core'))
            # NETMAP-LEER (R73): no list (timeout, refusal, no core) is asked again later, never 'no core' for good
            if getattr(self, '_users_again', None) is None:
                self._users_again = AskAgain()
            after_again(self, self._users_again, self.refresh_users)
        else:
            if getattr(self, '_users_again', None) is not None:
                self._users_again.answered()
            self.more_var.set(self._s('bt_more').format(len(rows) - USER_ROWS) if len(rows) > USER_ROWS else '')
        more = self.more_var.get()
        self._low.configure(text=self._s('bt_users') + (f' - {more}' if more else ''))
        state = ['!disabled'] if live and rows else ['disabled']
        for btn in (self._stop_btn, self._del_btn):
            btn.state(state)

    def user_action(self, what: str) -> int:
        """ 'stop' / 'delete' of the selected user line over the core; the list again when it ran """
        sel = self.user_tree.selection()
        if not sel or not getattr(self, '_core_live', False) or not self.core_ok():
            return 0
        row = self.user_rows[int(sel[0])]
        done = lambda ok, error: self.refresh_users() if ok else self._warn('bt_err_core', safe_text(error, 60))
        return aprs_ui.call_then(self, f'aprs.bln_tx_{what}', done, id=str(row.get('id', '')) +
                                 str(row.get('group', '')), call=str(row.get('call', '')))

    def update_win(self):
        self.refresh_users()

    # ------------------------------------------------------------------ save
    def save_config(self) -> bool:
        """ always False: no reinit (the bulletin service reads the keys at every tick); writes only what
        differs from the value used now, an invalid call list warns and keeps the old list """
        aprs_cfg = self._aprs_cfg()
        new = {'aprs_bln_tx_active': bool(self.master_var.get()),
               'aprs_bln_user_tx': bool(self.user_var.get()),
               'aprs_bln_user_ports': [p for p, var in self.port_vars.items() if var.get()],
               'aprs_bln_tx': [dict(ln) for ln in self.lines]}
        for key, var in (('aprs_bln_user_allow', self.allow_var), ('aprs_bln_user_block', self.block_var)):
            calls, bad = _calls_of(var.get())
            if bad:
                self._warn('bt_err_calls', ', '.join(safe_text(b, 12) for b in bad))
                continue
            new[key] = calls
            var.set(', '.join(calls))
        for key, value in new.items():
            used = aprs_cfg.get(key, CFG_DEFAULTS[key])
            if used != value:
                aprs_cfg[key] = value
        return False
