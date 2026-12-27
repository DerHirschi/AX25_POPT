"""
R72 PRIO 106: window "Fern-GPIO" (remote GPIO) - the GPIO header of another PoPT (a Raspberry Pi) as a scheme of
the 40 pins with their state, a detail field on the right, switching with a confirmation question (sketch
DEV-Plan-Wizard SKIZZE_FERN_GPIO.md, N194; spec doc/protokolle/PRP_GPIO.md sections 7 and 11).

Every rule and text choice is in gui/automation/remote_gpio_view.py (Tk-free, tested); this window only draws.
The core only through the facade of prp/prp_gpio/ui_port.py (admin, local only, CORE_ONLY: a remote GUI never
drives remote GPIO, the window then says so and sends nothing):
    query   prp.gpio_client(peer)                   the rows of section 11, every second while a peer is open;
                                                    asked without waiting (query_async), one at a time (R72 review)
    command prp.gpio_client_send(peer, op, ...)     open / close / tick / refresh / set / pulse / interval
    query   prp.ui_keys                             the peers with a key (pairs own/peer, never a key)
    command prp.ui_key_set                          "Neue Gegenstation ...": the pair key of PRP over UI
Nothing is asked on the air when the window opens (sketch section 4): it shows the cached layout of the core with
'?' until "Abfragen" (by hand, then 10 s grey) or the automatic interval (off by default, only while open).
Opened from Netz > "Fern-GPIO ..." (ToplevelManager.open_window('remote_gpio')) and by the right click
"Fern-GPIO ..." in MH / UserDB for a station with a key (ToplevelManager.open_remote_gpio(peer)).
Fixed size 1200 x 640, no scrolling at 1280 x 720 and 1536 x 810 (fit test).
"""
import time
import tkinter as tk
from collections.abc import Mapping
from tkinter import ttk

import gui.automation.remote_gpio_view as view
from gui.gui_classes.guiCL_popup import popup_menu
from gui.gui_classes.guiCL_tooltip import Tooltip
from gui.guiMain.ui_access import gui_cfg_merge, mirror_of
from gui.guiToplevelBase import PoPTToplevel
from gui.settings import core_link

WIN_SIZE = (1200, 640)
TICK_MS = 1000
CANVAS_W, CANVAS_H = 880, 370
DETAIL_W = 275
COL_W, PIN = 42, 30
BOARD_X = 20
ROW_Y = (140, 182)                      # centres of the even (top) and the odd (bottom) row
BOARD = '#1e5631'
SELECT = '#ffffff'
FACADE_ROWS, FACADE_SEND = 'prp.gpio_client', 'prp.gpio_client_send'


def plain_signs(widget) -> bool:
    """ letters instead of the Unicode signs: an old Tk under Windows lacks them (sketch section 3) """
    try:
        return widget.tk.call('tk', 'windowingsystem') == 'win32' and float(tk.TkVersion) < 8.6
    except (tk.TclError, ValueError):
        return False


def _fg(widget) -> str:
    try:
        return ttk.Style(widget).lookup('TLabel', 'foreground') or 'black'
    except tk.TclError:
        return 'black'


class RemoteGpioWin(PoPTToplevel):
    def __init__(self, root_win):
        super().__init__(root_win, title='', size=WIN_SIZE, resizable=(False, False),
                         manager_attr='remote_gpio_win')
        self.title(self._getTabStr('rg_title'))
        self._lang = self._gui_lang()
        self._plain = plain_signs(self)
        self._remote = core_link.remote(self)       # a remote GUI: only the hint, nothing sent
        self._pairs = []                            # [(own, peer)] with a key (prp.ui_keys)
        self._peer = ''                             # the peer of the open client ('' none)
        self._opened = ''                           # its own call / port / path when opened
        self._open_args = None
        self._rows = None                           # the last prp.gpio_client answer (frozen Mapping)
        self._rows_ticket = 0                       # the prp.gpio_client query on its way (0 none, -1 being sent)
        self._rows_again = []                       # callbacks waiting for the answer after the one on its way
        self._targets = {}                          # bcm -> value sent (ON/OFF check after the answer)
        self._selected = None                       # phys of the chosen pin
        self._refresh_until = 0.0                   # "Abfragen" grey until then (monotonic)
        self._status = ''                           # one line of the last action
        self._hover = ''
        self._blink = False
        self._after_id = None
        self._open_error = ''
        self._fg = _fg(self)
        self._build()
        self._load_pairs()
        if self._remote:
            self._show_remote()
        else:
            self._choose_first()
            self._tick()

    # ================================================================== build
    def _build(self):
        frm = ttk.Frame(self, padding=8)
        frm.pack(fill='both', expand=True)
        frm.columnconfigure(0, weight=1)
        self._frm = frm
        # head line 1: peer, own call, port, path, key state
        head = ttk.Frame(frm)
        head.grid(row=0, column=0, columnspan=2, sticky='we')
        ttk.Label(head, text=self._getTabStr('rg_peer')).pack(side='left')
        self._peer_var = tk.StringVar(self)
        self._peer_box = ttk.Combobox(head, textvariable=self._peer_var, width=12, state='readonly')
        self._peer_box.pack(side='left', padx=(4, 10))
        self._peer_box.bind('<<ComboboxSelected>>', lambda _e: self._peer_chosen())
        ttk.Label(head, text=self._getTabStr('rg_own')).pack(side='left')
        self._own_var = tk.StringVar(self)
        self._own_box = ttk.Combobox(head, textvariable=self._own_var, width=10, state='readonly')
        self._own_box.pack(side='left', padx=(4, 10))
        self._own_box.bind('<<ComboboxSelected>>', lambda _e: self._own_chosen())
        ttk.Label(head, text=self._getTabStr('rg_port')).pack(side='left')
        self._port_var = tk.StringVar(self)
        self._port_box = ttk.Combobox(head, textvariable=self._port_var, width=4, state='readonly')
        self._port_box.pack(side='left', padx=(4, 10))
        ttk.Label(head, text=self._getTabStr('rg_path')).pack(side='left')
        self._path_var = tk.StringVar(self)
        self._path_ent = ttk.Entry(head, textvariable=self._path_var, width=12)
        self._path_ent.pack(side='left', padx=(4, 6))
        self._open_btn = ttk.Button(head, text=self._getTabStr('rg_open'), command=self._open_peer)
        self._open_btn.pack(side='left')
        self._new_btn = ttk.Button(head, text=self._getTabStr('rg_new_peer'), command=self._new_peer)
        self._new_btn.pack(side='left', padx=(6, 0))
        self._key_var = tk.StringVar(self)          # shown in the status line (right): the head is full
        # head line 2: refresh, interval, state age, air time, version
        head2 = ttk.Frame(frm)
        head2.grid(row=1, column=0, columnspan=2, sticky='we', pady=(6, 0))
        self._refresh_btn = ttk.Button(head2, text=self._getTabStr('rg_refresh'), command=self._refresh)
        self._refresh_btn.pack(side='left')
        ttk.Label(head2, text=self._getTabStr('rg_auto')).pack(side='left', padx=(10, 4))
        self._auto_var = tk.StringVar(self)
        self._auto_values = [self._getTabStr('rg_auto_off')] + [f'{m} min' for m in view.INTERVALS[1:]]
        self._auto_box = ttk.Combobox(head2, textvariable=self._auto_var, width=8, state='readonly',
                                      values=self._auto_values)
        self._auto_var.set(self._auto_values[0])
        self._auto_box.pack(side='left')
        self._auto_box.bind('<<ComboboxSelected>>', lambda _e: self._interval_chosen())
        self._age_var = tk.StringVar(self)
        self._age_lbl = ttk.Label(head2, textvariable=self._age_var)
        self._age_lbl.pack(side='left', padx=(12, 0))
        self._cost_var = tk.StringVar(self)
        ttk.Label(head2, textvariable=self._cost_var).pack(side='left', padx=(12, 0))
        self._head_var = tk.StringVar(self)         # CPU sensor and version: status line (right), see below
        # hint line: at most one, with its buttons
        hint = ttk.Frame(frm, height=26)
        hint.grid(row=2, column=0, columnspan=2, sticky='we', pady=(6, 2))
        self._hint_var = tk.StringVar(self)
        self._hint_lbl = ttk.Label(hint, textvariable=self._hint_var, wraplength=980, justify='left')
        self._hint_lbl.pack(side='left')
        self._hint_btns = []
        for _ in range(2):
            btn = ttk.Button(hint)
            self._hint_btns.append(btn)
        # the scheme and the detail field
        self._canvas = tk.Canvas(frm, width=CANVAS_W, height=CANVAS_H, highlightthickness=0,
                                 background=self._canvas_bg())
        self._canvas.grid(row=3, column=0, sticky='nw')
        self._intro = ttk.Frame(frm, width=CANVAS_W + DETAIL_W, height=CANVAS_H)
        self._intro.grid_propagate(False)
        self._intro_lbl = ttk.Label(self._intro, text=self._getTabStr('rg_intro'), justify='left', wraplength=900)
        self._intro_lbl.grid(row=0, column=0, sticky='nw', pady=(12, 8))
        ttk.Button(self._intro, text=self._getTabStr('rg_new_peer'), command=self._new_peer).grid(
            row=1, column=0, sticky='w')
        self._build_detail(frm)
        # legend (two lines) and the status line
        self._legend = ttk.Frame(frm)
        self._legend.grid(row=4, column=0, columnspan=2, sticky='w', pady=(6, 0))
        per_line = (len(view.LEGEND) + 1) // 2
        lines = [ttk.Frame(self._legend) for _ in range(2)]        # own rows: no shared column widths
        for line in lines:
            line.pack(anchor='w', pady=1)
        for i, (sym, style, key) in enumerate(view.LEGEND):
            cell = ttk.Frame(lines[i // per_line])
            cell.pack(side='left', padx=(0, 10))
            tk.Label(cell, text=view.symbol(sym, self._plain), width=2, bg=view.FILL[style],
                     fg=view.TEXT_ON.get(style, '#000000')).pack(side='left')
            ttk.Label(cell, text=self._getTabStr(key)).pack(side='left', padx=(3, 0))
        status = ttk.Frame(frm)
        status.grid(row=5, column=0, columnspan=2, sticky='we', pady=(6, 0))
        self._status_var = tk.StringVar(self)
        ttk.Label(status, textvariable=self._status_var).pack(side='left')
        self._pending_var = tk.StringVar(self)
        for var in (self._head_var, self._key_var, self._pending_var):      # right to left
            ttk.Label(status, textvariable=var).pack(side='right', padx=(12, 0))
        # "Pending (n) / Discard": what the client collected and not sent yet (rows 'wanted'), only while n > 0
        self._wanted_box = ttk.Frame(status)
        self._wanted_var = tk.StringVar(self)
        ttk.Label(self._wanted_box, textvariable=self._wanted_var).pack(side='left')
        self._discard_btn = ttk.Button(self._wanted_box, text=self._getTabStr('rg_b_discard'), command=self._discard)
        self._discard_btn.pack(side='left', padx=(4, 0))
        self._wanted_shown = False
        self._add_tips()

    # R74 H1 (GUI audit R72): what the head fields and buttons do, in a tooltip (cfg/string_tab_remote_gpio_tips.py)
    def _add_tips(self):
        self._tips = {}
        for key, widget in (('peer', self._peer_box), ('own', self._own_box), ('port', self._port_box),
                            ('path', self._path_ent), ('open', self._open_btn), ('new_peer', self._new_btn),
                            ('refresh', self._refresh_btn), ('auto', self._auto_box), ('discard', self._discard_btn),
                            ('pulse', self._d_btns['pulse']), ('on_for', self._d_btns['on_for'])):
            self._tips[key] = Tooltip(widget, self._getTabStr('rg_tw_' + key))

    def _build_detail(self, frm):
        box = ttk.LabelFrame(frm, text=self._getTabStr('rg_d_head'), width=DETAIL_W, height=CANVAS_H, padding=6)
        box.grid(row=3, column=1, sticky='nw', padx=(8, 0))
        box.grid_propagate(False)
        box.columnconfigure(0, weight=1)
        self._detail = box
        self._d_vars = {}
        for row, key in enumerate(('title', 'name', 'kind', 'state', 'left', 'limits', 'reason', 'sensors')):
            var = tk.StringVar(self)
            ttk.Label(box, textvariable=var, wraplength=DETAIL_W - 20, justify='left').grid(
                row=row, column=0, sticky='w', pady=1)
            self._d_vars[key] = var
        btns = ttk.Frame(box)
        btns.grid(row=9, column=0, sticky='w', pady=(8, 0))
        self._d_btns = {}
        for i, (op, key) in enumerate((('on', 'rg_m_on'), ('off', 'rg_m_off'), ('pulse', 'rg_b_pulse'),
                                       ('on_for', 'rg_b_on_for'))):
            btn = ttk.Button(btns, text=self._getTabStr(key), command=lambda o=op: self._detail_op(o), width=9)
            btn.grid(row=i // 2, column=i % 2, padx=(0, 4), pady=2, sticky='w')
            self._d_btns[op] = btn
        self._show_detail()

    def _canvas_bg(self) -> str:
        try:
            return ttk.Style(self).lookup('TFrame', 'background') or self.cget('background')
        except tk.TclError:
            return self.cget('background')

    # ================================================================== peers
    def _load_pairs(self):
        if self._remote:
            self._pairs = []
            return
        self._pairs = view.pairs_of(core_link.query(self, 'prp.ui_keys'))
        peers = sorted({peer for _own, peer in self._pairs})
        self._peer_box.configure(values=peers)
        self._show_intro(not peers)

    def _show_intro(self, show: bool):
        if show:
            self._canvas.grid_remove()
            self._detail.grid_remove()
            self._intro.grid(row=3, column=0, columnspan=2, sticky='nw')
        else:
            self._intro.grid_remove()
            self._canvas.grid()
            self._detail.grid()

    def _choose_first(self):
        peers = list(self._peer_box.cget('values') or ())
        if peers and not self._peer_var.get():
            self._peer_var.set(peers[0])
            self._peer_chosen()

    def select_peer(self, peer: str):
        """ the right click "Fern-GPIO ..." of MH / UserDB: this peer chosen and opened (nothing sent) """
        self._load_pairs()
        peer = str(peer or '').upper()
        if self._remote or peer not in {p for _o, p in self._pairs}:
            return False
        self._peer_var.set(peer)
        self._peer_chosen()
        return True

    def _peer_chosen(self):
        peer = self._peer_var.get()
        owns = view.own_of(self._pairs, peer)
        self._own_box.configure(values=owns)
        self._own_var.set(owns[0] if owns else '')
        self._own_chosen(open_now=True)

    def _own_chosen(self, open_now=False):
        ports = self._ports_for(self._own_var.get())
        self._port_box.configure(values=[str(p) for p in ports])
        port, path = view.peer_way(self._ways(), self._peer_var.get())     # R72 audit: as last used for this peer
        self._port_var.set(str(port) if port in ports else (str(ports[0]) if ports else ''))
        self._path_var.set(path)
        self._key_var.set(self._getTabStr('rg_key_set' if self._own_var.get() else 'rg_key_none'))
        if open_now:
            self._open_peer()

    def _ways(self):
        try:
            return (mirror_of(self).get_CFG_by_key('gui_main_parm') or {}).get(view.PEER_WAYS_KEY) or {}
        except Exception:               # noqa: BLE001 - no mirror: nothing kept
            return {}

    def _keep_way(self, peer, port, vias):
        """ port and path of the peer just opened into the GUI config (only when they changed) """
        raw = self._ways()
        if view.peer_way(raw, peer) == (port, ', '.join(vias)):
            return
        try:
            gui_cfg_merge(self, 'gui_main_parm', {view.PEER_WAYS_KEY: view.with_way(raw, peer, port, vias)})
        except Exception:               # noqa: BLE001 - not kept: the window still works with its fields
            pass

    def _port_cfgs(self):
        try:
            return mirror_of(self).get_port_CFGs() or {}
        except Exception:               # no mirror yet: no port to offer
            return {}

    def _ports_for(self, own) -> list:
        cfgs = self._port_cfgs()
        ports = view.ports_of(cfgs, own)
        return ports or sorted(p for p in cfgs if isinstance(p, int))

    # ================================================================== the core
    def _send(self, op, done=None, **args):
        """ one op of the facade for the open peer; done(ok, error, result) in the Tk thread """
        if self._remote or not self._peer:
            return False
        job, reason = core_link.call_result(self, FACADE_SEND, done or (lambda *_a: None), peer=self._peer, op=op,
                                            **args)
        if not job:
            self._set_status(self._getTabStr('rg_st_failed').format(why=reason))
        return bool(job)

    def _open_peer(self):
        peer, own = self._peer_var.get(), self._own_var.get()
        if self._remote or not peer or not own:
            return
        try:
            port = int(self._port_var.get())
        except ValueError:
            self._set_status(self._getTabStr('rg_n_no_port'))
            return
        vias = view.vias_of(self._path_var.get())
        if len(vias) > 2:
            self._set_hint(view.Hint('H7', 'rg_h_path', ()))
            return
        if self._peer and self._peer != peer:
            self._send('close')
        self._peer, self._targets, self._selected, self._open_error = peer, {}, None, ''
        self._open_args = dict(own=own, port_id=port, vias=','.join(vias))
        if self._send('open', self._opened_done, **self._open_args):
            self._keep_way(peer, port, vias)

    def _opened_done(self, ok, error, _result=None):
        if not ok:
            self._open_error = str(error or core_link.NO_CORE)
        self._update()

    def _refresh(self):
        if not self._peer or time.monotonic() < self._refresh_until:
            return
        self._refresh_until = time.monotonic() + view.MANUAL_MIN_S
        self._refresh_btn.state(['disabled'])

        def done(ok, error, result=None):
            if ok and isinstance(result, Mapping) and result.get('ok') is False:
                self._set_status(self._getTabStr('rg_st_too_soon'))
        self._send('refresh', done)

    def _interval_chosen(self):
        try:
            minutes = view.INTERVALS[self._auto_values.index(self._auto_var.get())]
        except ValueError:
            return
        self._send('interval', minutes=minutes)

    # ================================================================== the timer
    def _tick(self):
        if self._after_id is not None:
            try:
                self.after_cancel(self._after_id)
            except tk.TclError:
                pass
        self._after_id = None
        if self._peer and not self._remote:
            core_link.call(self, FACADE_SEND, peer=self._peer, op='tick')
            self._read_rows(self._reopen_if_forgotten)
        self._blink = not self._blink
        self._update()
        try:
            self._after_id = self.after(TICK_MS, self._tick)
        except tk.TclError:
            pass                        # closed meanwhile

    def _reopen_if_forgotten(self):
        if self._rows is not None and self._rows.get('state') == 'none' and self._open_args \
                and not self._open_error:
            self._send('open', self._opened_done, **self._open_args)    # the core forgot it (restart)

    def _read_rows(self, then=None):
        """ prp.gpio_client without waiting (R72 review: a synchronous query waited for the core's round every
        second in the Tk thread): at most one query on its way - a read asked meanwhile follows once that one
        answered. The answer comes in a later collector round (Tk thread); then() runs after it, then the window is
        drawn. An answer for a peer no longer open is dropped """
        if not self._peer or self._remote:
            self._rows = None
            return
        if self._rows_ticket:
            self._rows_again.append(then)
            return
        peer = self._peer

        def done(ok, _error='', value=None):
            self._rows_ticket = 0
            again, self._rows_again = self._rows_again, []
            if self._peer == peer:          # else another peer meanwhile, or the window closed (destroy_win)
                self._rows = value if ok and isinstance(value, Mapping) else None
                if then is not None:
                    then()
                self._update()
            if again and self._peer:
                self._read_rows(lambda: [cb() for cb in again if cb is not None])
        self._rows_ticket = -1
        ticket = core_link.query_async(self, FACADE_ROWS, done, peer=peer)
        if self._rows_ticket == -1:         # not answered yet (the usual way); 0 = not sent, the next second again
            self._rows_ticket = int(ticket or 0)

    def _update(self):
        rows = self._rows
        if time.monotonic() >= self._refresh_until and self._peer:
            self._refresh_btn.state(['!disabled'])
        elif not self._peer:
            self._refresh_btn.state(['disabled'])
        if self._open_error:
            self._set_hint(view.Hint('H0', 'rg_h_open_failed', ()), why=self._open_error)
        elif isinstance(rows, Mapping) and rows.get('state') == 'open':
            self._set_hint(view.hint(rows, self._peer), code=view.error_code(rows))
        else:
            self._set_hint(None)
        self._show_head(rows)
        self._draw(rows)
        self._show_detail()

    # ================================================================== head and hint
    def _show_head(self, rows):
        interval = rows.get('interval', 0) if isinstance(rows, Mapping) else 0
        age = rows.get('age_s') if isinstance(rows, Mapping) else None
        key, seconds = view.age_text(age, interval)
        if seconds is None:
            self._age_var.set(self._getTabStr(key))
        else:
            stamp = time.strftime('%H:%M:%S', time.localtime(time.time() - seconds))
            ago_key, n = view.ago(seconds)
            self._age_var.set(self._getTabStr(key).format(t=stamp, ago=self._getTabStr(ago_key).format(n=n)))
        pins = rows.get('pins', ()) if isinstance(rows, Mapping) else ()
        sensors = sum(len(p.get('sensors') or ()) for p in pins if isinstance(p, Mapping))
        sensors += len(rows.get('head_sensors') or ()) if isinstance(rows, Mapping) else 0
        digis = len(view.vias_of(self._path_var.get()))
        layout = bool(rows.get('layout')) if isinstance(rows, Mapping) else False
        self._cost_var.set(self._getTabStr('rg_cost').format(
            s=view.number(view.refresh_cost(sensors, digis, layout), self._lang),
            s2=view.number(view.refresh_cost(sensors, 2, layout), self._lang)))
        head = [view.sensor_text(s, self._lang) for s in (rows.get('head_sensors') or ())] \
            if isinstance(rows, Mapping) else []
        ver = rows.get('svc_ver') if isinstance(rows, Mapping) else None
        if ver is not None:
            head.append(self._getTabStr('rg_svc').format(v=ver))
        self._head_var.set('  ·  '.join(head))
        pending = sum(1 for p in pins if isinstance(p, Mapping) and p.get('pending') == 'sent')
        self._pending_var.set(self._getTabStr('rg_st_pending').format(n=pending) if pending else '')
        self._show_wanted(rows)

    def _show_wanted(self, rows):
        try:
            wanted = int(rows.get('wanted') or 0) if isinstance(rows, Mapping) else 0
        except (TypeError, ValueError):
            wanted = 0
        if self._remote:
            wanted = 0
        self._wanted_var.set(self._getTabStr('rg_st_wanted').format(n=wanted) if wanted else '')
        if wanted and not self._wanted_shown:
            self._wanted_box.pack(side='right', padx=(12, 0))
        elif not wanted and self._wanted_shown:
            self._wanted_box.pack_forget()
        self._wanted_shown = bool(wanted)

    def _set_hint(self, hint, **fmt):
        for btn in self._hint_btns:
            btn.pack_forget()
        if hint is None:
            self._hint_var.set('')
            return
        self._hint_var.set(self._getTabStr(hint.key).format(peer=self._peer, own=self._own_var.get(), **fmt))
        actions = {'refresh': ('rg_b_refresh', self._refresh), 'new_peer': ('rg_b_new_peer', self._new_peer)}
        for btn, name in zip(self._hint_btns, hint.buttons):
            key, cmd = actions[name]
            btn.configure(text=self._getTabStr(key), command=cmd)
            btn.pack(side='left', padx=(8, 0))

    def _show_remote(self):
        for widget in (self._peer_box, self._own_box, self._port_box, self._path_ent, self._open_btn,
                       self._new_btn, self._refresh_btn, self._auto_box):
            widget.state(['disabled'])
        self._show_intro(False)
        self._set_hint(view.Hint('H0', 'rg_h_remote', ()))
        self._draw(None)
        self._show_detail()

    def _set_status(self, text):
        self._status = text
        self._status_var.set(text)

    # ================================================================== the scheme
    def _pins(self, rows=None):
        rows = self._rows if rows is None else rows
        pins = rows.get('pins') if isinstance(rows, Mapping) else None
        if pins:
            return {p.get('phys'): p for p in pins if isinstance(p, Mapping)}
        return view.unknown_pins()              # no rows yet: the fixed table with every pin unknown

    def _now_pin(self, pin, rows):
        """ the pin with its time left counted down to now (left_s of READ minus the age of the state) """
        left = pin.get('left_s')
        age = rows.get('age_s') if isinstance(rows, Mapping) else None
        if not isinstance(left, int) or not isinstance(age, int):
            return pin
        now = dict(pin)
        now['left_s'] = max(0, left - age)
        return now

    def _draw(self, rows):
        cv = self._canvas
        cv.delete('all')
        old = view.age_text(rows.get('age_s') if isinstance(rows, Mapping) else None,
                            rows.get('interval', 0) if isinstance(rows, Mapping) else 0)[0] == 'rg_age_old'
        cv.create_rectangle(BOARD_X - 8, ROW_Y[0] - 26, BOARD_X + view.COLS * COL_W + 2, ROW_Y[1] + 26,
                            fill=BOARD, outline='#0f2e1a', width=2)
        shields = []
        for phys, pin in sorted(self._pins(rows).items()):
            pin = self._now_pin(pin, rows)
            row, col = view.board_pos(phys)
            x, y = BOARD_X + col * COL_W + COL_W // 2 - 4, ROW_Y[row]
            look = view.pin_look(pin, self._targets.get(pin.get('bcm')))
            tag = f'p{phys}'
            outline = SELECT if phys == self._selected else ('#f1c40f' if look.style == 'wait' and self._blink
                                                               else '#0f2e1a')
            cv.create_rectangle(x - PIN // 2, y - PIN // 2, x + PIN // 2, y + PIN // 2, fill=view.FILL[look.style],
                                outline=outline, width=3 if phys == self._selected else 2,
                                stipple='gray50' if look.locked or old else '', tags=('pin', tag))
            cv.create_text(x, y, text=view.symbol(look.sym, self._plain), tags=('pin', tag),
                           fill=view.TEXT_ON.get(look.style, '#000000'), font=('TkDefaultFont', 11, 'bold'))
            num_y = y - PIN // 2 - 8 if row == 0 else y + PIN // 2 + 8
            cv.create_text(x, num_y, text=str(phys), fill='#e0e0e0',
                           font=('TkDefaultFont', 7), tags=('pin', tag))
            text = self._pin_label(pin)
            if text:
                lbl_y = ROW_Y[0] - 32 if row == 0 else ROW_Y[1] + 32
                cv.create_text(x - 2, lbl_y, text=text, angle=45 if row == 0 else -45, anchor='w',
                               fill=self._fg, font=('TkDefaultFont', 8), tags=('pin', tag))
            for sensor in pin.get('sensors') or ():
                shields.append((x, y, row, view.sensor_text(sensor, self._lang), sensor.get('stale') is True))
            cv.tag_bind(tag, '<Button-1>', lambda e, p=phys: self._click(p, e))
            cv.tag_bind(tag, '<Enter>', lambda _e, p=phys: self._hover_pin(p))
            cv.tag_bind(tag, '<Leave>', lambda _e: self._hover_pin(None))
        self._draw_shields(shields)

    def _pin_label(self, pin) -> str:
        kind = pin.get('kind')
        if kind == '3V3':
            return view.number(3.3, self._lang) + 'V'
        if kind == '5V':
            return '5V'
        if kind == 'GND':
            return self._getTabStr('rg_k_gnd_short')
        if kind == 'ID':
            return 'ID'
        return view.label(pin, self._plain)

    def _draw_shields(self, shields):
        """ sensor values as shields under the board, a line to their pin (sketch section 2) """
        cv, x_end = self._canvas, BOARD_X
        y = CANVAS_H - 22
        for x, y_pin, row, text, stale in sorted(shields):
            left = max(x - 10, x_end + 6)
            item = cv.create_text(left + 4, y, text=text, anchor='w', font=('TkDefaultFont', 8),
                                  fill='#808080' if stale else self._fg)
            box = cv.bbox(item) or (left, y - 8, left + 80, y + 8)
            cv.create_rectangle(box[0] - 4, box[1] - 2, box[2] + 4, box[3] + 2, outline='#8e44ad')
            cv.create_line(x, y_pin + PIN // 2, x, box[1] - 2, fill='#8e44ad')
            x_end = box[2] + 4

    def _hover_pin(self, phys):
        if phys is None:
            self._status_var.set(self._status)
            return
        pin = self._pins().get(phys)
        if pin is not None:
            self._status_var.set(f'{self._pin_title(pin)}: {self._reason_text(pin)}')

    def _click(self, phys, event=None):
        self._selected = phys
        self._draw(self._rows)
        self._show_detail()
        pin = self._pins().get(phys)
        items = view.switch_menu(pin) if pin is not None and not self._remote else []
        if items and event is not None:
            self._popup(pin, items, event)

    def _popup(self, pin, items, event):
        menu = tk.Menu(self, tearoff=0)
        menu.add_command(label=self._pin_title(pin), state='disabled')
        for item in items:
            menu.add_command(label=self._item_label(item), command=lambda i=item, p=pin: self._ask(p, i))
        popup_menu(menu, event.x_root, event.y_root)      # X11: no grab_release (closes on a click beside it)

    def _item_label(self, item) -> str:
        if item.op == 'pulse':
            limit = f'{view.number(item.max_value / 1000, self._lang)} s'
        elif item.op == 'on_for':
            limit = view.duration_text(item.max_value * 60, self._lang)
        else:
            limit = view.duration_text(item.max_value, self._lang) if item.max_value else ''
        return self._getTabStr(item.key).format(t=limit)

    # ================================================================== the detail field
    def _pin_title(self, pin) -> str:
        if pin.get('bcm') is None:
            return self._getTabStr('rg_d_title_pin').format(phys=pin.get('phys'))
        return self._getTabStr('rg_d_title').format(bcm=pin.get('bcm'), phys=pin.get('phys'))

    def _reason_text(self, pin) -> str:
        look = view.pin_look(pin, self._targets.get(pin.get('bcm')))
        level = self._getTabStr('rg_v_on' if pin.get('level') else 'rg_v_off')
        return self._getTabStr(look.reason).format(peer=self._peer or '?', bus=pin.get('bus') or '?',
                                                    level=level, code=str(pin.get('pending') or '').split(':')[-1])

    def _show_detail(self):
        rows = self._rows
        pin = self._pins().get(self._selected) if self._selected is not None else None
        for var in self._d_vars.values():
            var.set('')
        for btn in self._d_btns.values():
            btn.state(['disabled'])
        if pin is None:
            self._d_vars['title'].set(self._getTabStr('rg_d_none'))
            return
        pin = self._now_pin(pin, rows)
        self._d_vars['title'].set(self._pin_title(pin))
        if pin.get('bcm') is not None:
            self._d_vars['name'].set(str(pin.get('name') or ''))
            kind = 'rg_d_out' if pin.get('out') else 'rg_d_in'
            self._d_vars['kind'].set(self._getTabStr(kind) + (f" · {pin.get('bus')}" if pin.get('bus') else ''))
            level = pin.get('level')
            if level is not None:
                self._d_vars['state'].set(self._getTabStr('rg_d_level').format(
                    v=self._getTabStr('rg_v_on' if level else 'rg_v_off')) +
                    ('  ' + view.symbol(view.SYM_OK, self._plain) if pin.get('pending') == 'confirmed' else ''))
            timer = view.timer_text(pin.get('left_s'))
            if timer:
                self._d_vars['left'].set(self._getTabStr('rg_d_left').format(t=timer[1:]))
            if view.switchable(pin):
                self._d_vars['limits'].set(self._limits_text(pin))
        self._d_vars['reason'].set(self._reason_text(pin))
        self._d_vars['sensors'].set('\n'.join(view.sensor_text(s, self._lang) for s in pin.get('sensors') or ()))
        if not self._remote:
            for item in view.switch_menu(pin):
                self._d_btns[item.op].state(['!disabled'])

    def _limits_text(self, pin) -> str:
        on = pin.get('max_on_s') or 0
        at_most = self._getTabStr('rg_d_at_most')
        on_text = at_most.format(t=view.duration_text(on, self._lang)) if on else self._getTabStr('rg_d_unlimited')
        pulse = view.pulse_max_ms(pin)
        pulse_text = at_most.format(t=f'{view.number(pulse / 1000, self._lang)} s') if pulse \
            else self._getTabStr('rg_d_no_pulse')
        return self._getTabStr('rg_d_limits').format(on=on_text, pulse=pulse_text,
                                                     rest=self._getTabStr(view.rest_key(pin)))

    def _detail_op(self, op):
        pin = self._pins().get(self._selected)
        for item in view.switch_menu(pin) if pin is not None else ():
            if item.op == op:
                self._ask(pin, item)
                return

    # ================================================================== switching
    def confirm_text(self, pin, item, dur) -> str:
        """ the question before every switch (sketch section 5): what, the path, frames and time, readable """
        what = self._getTabStr('rg_c_pin').format(bcm=pin.get('bcm'), name=pin.get('name') or '')
        if item.op == 'pulse':
            t = f'{view.number(dur / 1000, self._lang)} s'
        elif item.op == 'on_for':
            t = view.duration_text(dur * 60, self._lang)
        else:
            t = view.duration_text(item.dur, self._lang) if item.dur else ''
        lines = [self._getTabStr(view.action_key(item)).format(
            peer=self._peer, pin=what, t=t, rest=self._getTabStr(view.rest_key(pin)))]
        vias = view.vias_of(self._open_args.get('vias') if self._open_args else '')
        frames, seconds = view.switch_cost(item.op, len(vias))
        via = self._getTabStr('rg_c_via').format(vias=', '.join(vias)) if vias else ''
        port = self._open_args.get('port_id') if self._open_args else '?'
        lines.append(self._getTabStr('rg_c_path').format(port=port, via=via, n=frames,
                                                         s=view.number(seconds, self._lang)))
        lines.append(self._getTabStr('rg_c_readable'))
        return '\n'.join(lines)

    def _ask(self, pin, item):
        if self._remote or not view.switchable(pin):
            return
        spec = None
        if item.op == 'on_for':
            spec = ('min', 1, item.max_value, item.dur)
        elif item.op == 'pulse':
            spec = ('s', view.PULSE_MIN_MS / 1000, item.max_value / 1000, item.dur / 1000)
        answer = self.confirm(pin, item, spec)
        if answer is None:
            return
        bcm = pin.get('bcm')
        if item.op == 'pulse':
            ms = int(round(float(answer) * 1000))
            if not view.PULSE_MIN_MS <= ms <= item.max_value:
                return
            self._targets.pop(bcm, None)
            self._send('pulse', self._switch_done, pin=bcm, ms=ms)
            return
        dur = item.dur
        if item.op == 'on_for':
            minutes = int(answer)
            if not 1 <= minutes <= item.max_value:
                return
            dur = minutes * 60
        self._targets[bcm] = item.value
        self._send('set', self._switch_done, pin=bcm, value=item.value, dur=dur)

    def _switch_done(self, ok, error, result=None):
        if not ok:
            self._set_status(self._getTabStr('rg_st_failed').format(why=error))
        elif isinstance(result, Mapping) and result.get('ok') is False:
            self._set_status(self._getTabStr('rg_st_full'))
        self._read_rows()               # the pin shows ◷ now, not only at the next second
        self._update()

    def _discard(self):
        """ drops the collected, unsent entries at the client (sends nothing on the air, so no question) """
        self._send('discard', self._discard_done)

    def _discard_done(self, ok, error, result=None):
        if not ok:
            self._set_status(self._getTabStr('rg_st_failed').format(why=error))
        else:
            dropped = result.get('dropped', 0) if isinstance(result, Mapping) else 0
            self._set_status(self._getTabStr('rg_st_dropped').format(n=dropped))
        self._read_rows(self._drop_targets)
        self._update()

    def _drop_targets(self):
        rows = self._rows if isinstance(self._rows, Mapping) else {}
        for pin in rows.get('pins') or ():          # a dropped pin has no target any more
            if isinstance(pin, Mapping) and not pin.get('pending') and pin.get('bcm') in self._targets:
                del self._targets[pin.get('bcm')]

    def confirm(self, pin, item, spec):
        """ the confirmation dialog: None = cancelled, else True or the chosen duration (minutes / seconds);
        tests replace it """
        dlg = ConfirmDialog(self, self._getTabStr('rg_c_title'), pin, item, spec)
        self.wait_window(dlg)
        return dlg.answer

    # ================================================================== new peer
    def _new_peer(self):
        if self._remote:
            return
        NewPeerDialog(self)

    def peer_saved(self, own, peer, port, vias):
        """ NewPeerDialog: the key is stored - choose the peer; on 'yes' a first refresh (connection test) """
        self._load_pairs()
        self._peer_var.set(peer)
        self._peer_chosen()
        self._own_var.set(own)
        self._own_chosen()
        self._port_var.set(str(port))
        self._path_var.set(', '.join(vias))
        self._open_peer()
        seconds = view.refresh_cost(0, len(vias), layout=False)
        from tkinter import messagebox
        if messagebox.askyesno(self._getTabStr('rg_n_test_title'),
                               self._getTabStr('rg_n_test').format(s=view.number(seconds, self._lang)), parent=self):
            self.after(300, self._refresh)

    def destroy_win(self):
        if self._after_id is not None:
            try:
                self.after_cancel(self._after_id)
            except tk.TclError:
                pass
            self._after_id = None
        if self._peer and not self._remote:
            core_link.call(self, FACADE_SEND, peer=self._peer, op='close')     # no more requests on the air
            self._peer = ''
        super().destroy_win()


class ConfirmDialog(tk.Toplevel):
    """ "Schalten bestätigen": the text of RemoteGpioWin.confirm_text, the duration inside the limits """

    def __init__(self, win: RemoteGpioWin, title, pin, item, spec):
        super().__init__(win)
        self.title(title)
        self.transient(win)
        self.resizable(False, False)
        self.answer = None
        self._spec = spec
        frm = ttk.Frame(self, padding=10)
        frm.pack(fill='both', expand=True)
        self._var = tk.StringVar(self)
        self._text = tk.StringVar(self)
        self._win, self._pin, self._item = win, pin, item
        ttk.Label(frm, textvariable=self._text, justify='left', wraplength=520).grid(row=0, column=0, columnspan=3,
                                                                                    sticky='w')
        if spec is not None:
            unit, low, high, start = spec
            key = 'rg_c_dur_min' if unit == 'min' else 'rg_c_dur_s'
            maximum = high if unit == 'min' else view.number(high, win._lang)
            ttk.Label(frm, text=win._getTabStr(key).format(max=maximum)).grid(row=1, column=0, sticky='w',
                                                                               pady=(8, 0))
            inc = 1 if unit == 'min' else 0.1
            box = ttk.Spinbox(frm, from_=low, to=high, increment=inc, textvariable=self._var, width=6,
                              command=self._changed)
            box.grid(row=1, column=1, sticky='w', padx=(6, 0), pady=(8, 0))
            box.bind('<KeyRelease>', lambda _e: self._changed())
            self._var.set(str(start if unit == 'min' else round(start, 1)))
        btns = ttk.Frame(frm)
        btns.grid(row=2, column=0, columnspan=3, sticky='e', pady=(10, 0))
        self._ok = ttk.Button(btns, text=win._getTabStr('rg_c_send'), command=self._send)
        self._ok.pack(side='left')
        ttk.Button(btns, text=win._getTabStr('rg_c_cancel'), command=self.destroy).pack(side='left', padx=(6, 0))
        self.bind('<Escape>', lambda _e: self.destroy())
        self._changed()
        self.grab_set()

    def _value(self):
        if self._spec is None:
            return True
        unit, low, high, _start = self._spec
        try:
            value = int(self._var.get()) if unit == 'min' else float(self._var.get().replace(',', '.'))
        except ValueError:
            return None
        return value if low <= value <= high else None

    def _changed(self):
        value = self._value()
        dur = 0 if self._spec is None else (value if value is not None else self._spec[3])
        if self._spec is not None and self._spec[0] == 's':
            dur = dur * 1000
        self._text.set(self._win.confirm_text(self._pin, self._item, dur))
        self._ok.state(['!disabled'] if value is not None else ['disabled'])

    def _send(self):
        value = self._value()
        if value is None:
            return
        self.answer = value
        self.destroy()


class NewPeerDialog(tk.Toplevel):
    """ "Neue Gegenstation": call with SSID, port, own call of the port, path (at most 2 digis), the pair key of
    PRP over UI (prp.ui_key_set through gui/prp/ui_key_proxy.py; the key text is not kept) """

    def __init__(self, win: RemoteGpioWin):
        super().__init__(win)
        self._win = win
        tr = win._getTabStr
        self.title(tr('rg_n_title'))
        self.transient(win)
        self.resizable(False, False)
        frm = ttk.Frame(self, padding=10)
        frm.pack(fill='both', expand=True)
        self._call, self._port, self._own = tk.StringVar(self), tk.StringVar(self), tk.StringVar(self)
        self._path, self._key, self._msg = tk.StringVar(self), tk.StringVar(self), tk.StringVar(self)
        cfgs = win._port_cfgs()
        ports = sorted(p for p in cfgs if isinstance(p, int))
        rows = (('rg_n_call', ttk.Entry(frm, textvariable=self._call, width=12)),
                ('rg_port', ttk.Combobox(frm, textvariable=self._port, values=[str(p) for p in ports], width=5,
                                         state='readonly')),
                ('rg_own', ttk.Combobox(frm, textvariable=self._own, width=10, state='readonly')),
                ('rg_path', ttk.Entry(frm, textvariable=self._path, width=20)),
                ('rg_n_key', ttk.Entry(frm, textvariable=self._key, width=44, show='•')))
        for row, (key, widget) in enumerate(rows):
            ttk.Label(frm, text=tr(key)).grid(row=row, column=0, sticky='w', pady=2)
            widget.grid(row=row, column=1, sticky='w', padx=(6, 0), pady=2)
        self._own_box = rows[2][1]
        rows[1][1].bind('<<ComboboxSelected>>', lambda _e: self._port_chosen())
        if ports:
            self._port.set(str(ports[0]))
            self._port_chosen()
        ttk.Label(frm, textvariable=self._msg, foreground='#c0392b', wraplength=420).grid(
            row=5, column=0, columnspan=2, sticky='w', pady=(6, 0))
        btns = ttk.Frame(frm)
        btns.grid(row=6, column=0, columnspan=2, sticky='e', pady=(8, 0))
        self._save_btn = ttk.Button(btns, text=tr('rg_n_save'), command=self.save)
        self._save_btn.pack(side='left')
        ttk.Button(btns, text=tr('rg_c_cancel'), command=self.destroy).pack(side='left', padx=(6, 0))
        self.bind('<Escape>', lambda _e: self.destroy())

    def _port_chosen(self):
        try:
            port = int(self._port.get())
        except ValueError:
            return
        cfg = self._win._port_cfgs().get(port)
        calls = [str(c).upper() for c in (cfg.get('parm_StationCalls') or ()) if isinstance(c, str)] \
            if isinstance(cfg, Mapping) else []
        self._own_box.configure(values=calls)
        self._own.set(calls[0] if calls else '')

    def save(self):
        from prp.prp_ui.ui_const import parse_key
        from gui.automation.remote_gpio_view import vias_of
        tr = self._win._getTabStr
        peer = self._call.get().strip().upper()
        if not peer or len(peer) > 12 or not all(c.isalnum() or c == '-' for c in peer):
            self._msg.set(tr('rg_n_bad_call'))
            return
        own = self._own.get().strip().upper()
        try:
            port = int(self._port.get())
        except ValueError:
            port = None
        if not own or port is None:
            self._msg.set(tr('rg_n_no_port'))
            return
        vias = vias_of(self._path.get())
        if len(vias) > 2:
            self._msg.set(tr('rg_h_path'))
            return
        try:
            key = parse_key(self._key.get())
        except ValueError:
            self._msg.set(tr('rg_n_bad_key'))
            return
        self._key.set('')               # the key text: not kept in the dialog
        from gui.prp.ui_key_proxy import UiKeyProxy
        self._save_btn.state(['disabled'])

        def done(ok, error):
            if not ok:
                try:
                    self._save_btn.state(['!disabled'])
                    self._msg.set(tr('rg_n_failed').format(why=error))
                except tk.TclError:
                    pass
                return
            try:
                self.destroy()
            except tk.TclError:
                pass
            self._win.peer_saved(own, peer, port, vias)
        UiKeyProxy(self._win).set_key(own, peer, key, done)
        key = None                      # noqa: F841  (no reference left here)

