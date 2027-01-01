"""
PRIO 32 M5: new window 'APRS messages' (BESTAND_APRS_MSG §2.1/§2.2), replaces the old PN window (removed R47).

    [Messages] conversations | thread (bubbles with status) + input | side frame: route schema / map
    [Bulletins] the bulletin board (read; sending bulletins is M3, after the user's decision)
    [Outbox]   the spooler (tries, next try), reset / clear

The data come from the Tk-free view model ax25aprs/aprs_msg_view.py; the route from aprs_msg_route
(schema: route_schema.RouteSchema). Sending uses the same core call as the old window
(APRSmain.send_aprs_text_msg) - the send behaviour is unchanged. Fern-GUI S2 order 5: the window reaches the
core only over core/ui_port (aprs.msg_pool, aprs.spooler, aprs.msg_reply ..., ax25aprs/aprs_ui_port.py). The map is built only when switched on
(no tiles are loaded before).
Review DEV-GUI (GUI>APRS-16): measured columns, theme colours (is_dark), map folded away without taking room,
sash positions and map state kept in the APRS config ('aprs_msgwin_layout', as ratios), status tooltips,
counter red over 67 characters, context menu only copy / info (N5).
Same entry points as the old window for the toplevel manager: update_aprs_msg(), update_spooler_tree().
"""
import time
import tkinter as tk
import tkinter.font as tkfont
from tkinter import messagebox, ttk

from ax25aprs.aprs_msg_store import bulletin_parts, can_resend, msg_default_path, msg_status, retry_params
from ax25aprs.aprs_msg_view import bubble_routes, conversations, thread
from cfg.constant import COLOR_MAP
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from fnc.str_fnc import convert_umlaute_to_ascii, get_strTab, tk_filter_bad_chars
from gui.aprs import aprs_ui
from gui.aprs.aprs_read_marks import CoreReadMarks
from gui.aprs.guiAPRS_SMS.guiAPRSnewMSG import NewMessageWindow
from gui.aprs.guiAPRS_SMS.route_schema import RouteSchema, to_map
from gui.gui_classes.guiCL_info import info_icon
from gui.gui_classes.guiCL_popup import popup_menu
from gui.gui_classes.guiCL_tooltip import HeadingTip, Tooltip
from gui.routing.common import theme_background, theme_foreground
from gui.settings.port_settings.common import is_dark
from gui import fonts
from gui.gui_classes.guiCL_row_menu import bind_menu
import fnc.date_fmt as date_fmt  # PRIO 184 (rest d): the date format of the GUI

MSG_MAX_CHARS = 67
MARK_READ_WAIT_S = 10.0     # aprs.bulletins_mark_read without job_done by then: send it again (R66)
LAYOUT_KEY = 'aprs_msgwin_layout'
SASH_RANGE = (0.08, 0.92)
# (light, dark): selected bubble, meta line (GUI>APRS-16 item 2)
COLORS = {'sel': ('#cfe3f0', '#2d4a5e'), 'meta': ('grey45', 'grey65'), 'over': ('#c00000', '#ff7070')}
STATUS_TIP = {'unsent': 'aprs_mw_tip_unsent', 'queued': 'aprs_mw_tip_queued', 'sent': 'aprs_mw_tip_sent', 'ack': 'aprs_mw_tip_ack',
              'rej': 'aprs_mw_tip_rej', 'timeout': 'aprs_mw_tip_timeout', 'resent': 'aprs_mw_tip_resent',
              'noack': 'aprs_mw_tip_noack', 'old': 'aprs_mw_tip_old'}


def _tr(key):
    return get_strTab(key, POPT_CFG.get_guiCFG_language())


def _measure(widget, text: str, font: str = 'TkDefaultFont') -> int:
    try:
        return tkfont.Font(root=widget, name=font, exists=True).measure(text)
    except tk.TclError:
        return 8 * len(text)


def setup_columns(tree, specs):
    """ specs: (column, heading, longest expected content, stretch, anchor); width measured in the fonts
    (GUI>APRS-15/16: DejaVu Sans and +10 % fonts must fit), only the stretch column grows """
    for col, head, sample, stretch, anchor in specs:
        tree.heading(col, text=head)
        width = max(_measure(tree, head, 'TkHeadingFont'), _measure(tree, sample)) + 16
        tree.column(col, width=width, minwidth=min(width, 60) if stretch else width, stretch=stretch, anchor=anchor)


class APRSMessageWindow(tk.Toplevel):
    def __init__(self, root_win):
        tk.Toplevel.__init__(self, master=root_win.main_win)
        self._root_cl = root_win
        self.style = getattr(root_win, 'style', None)
        self.style_name = getattr(root_win, 'style_name', '')
        self._get_colorMap = lambda: COLOR_MAP.get(self.style_name, ('black', '#d9d9d9'))
        self.title(_tr('aprs_mw_title'))
        self.geometry(f"1200x640+{root_win.main_win.winfo_x()}+{root_win.main_win.winfo_y()}")
        self.minsize(900, 480)
        self.protocol("WM_DELETE_WINDOW", self._destroy_win)
        aprs_ui.call(self, 'alarm.reset', name='aprs_mail')
        self._mark_bulletins_read()
        self.new_msg_win = None
        self._own_calls = list(aprs_ui.cfg(self).get_stat_CFG_keys())
        self._conv_key = None           # (own, peer) shown in the thread
        self._read_until = CoreReadMarks(self, on_new=self.update_aprs_msg)   # the core's, shared with 'APRS'
        self._bubbles = []
        self._sel_bubble = None
        self._shown_thread = None       # R47 A1: (conversation, rendered bubbles) now in the text widget
        self._refresh_job = None
        self._map = self._layer = None
        self._closing = False
        self.is_destroyed = False
        self._build()
        self._row_menus()
        self._apply_theme()
        self.bind('<<ThemeChanged>>', lambda _e: self._apply_theme(), add='+')
        root_win.toplevel_manager.aprs_pn_msg_win = self
        self._refresh()
        self.update_spooler_tree()
        self._restore_layout()
        self.lift()

    # ------------------------------------------------------------------ theme / layout
    def _color(self, name):
        return COLORS[name][1 if is_dark(self) else 0]

    def _apply_theme(self):
        self._text.tag_configure('meta', foreground=self._color('meta'))
        self._text.tag_configure('sel_bubble', background=self._color('sel'))
        self._on_count()

    def _on_count(self):
        n = len(convert_umlaute_to_ascii(self._out_var.get()))
        self._count_var.set(f'{n}/{MSG_MAX_CHARS}')
        over = n > MSG_MAX_CHARS
        self._count_lbl.configure(foreground=self._color('over') if over else '')
        self._send_btn.configure(state='disabled' if over else 'normal')

    def _layout(self) -> dict:
        """ sash positions as ratios of the pane size (they fit any later window size) and the map state """
        out = {'map': bool(self._map_var.get())}
        try:
            width = max(self._pw.winfo_width(), 1)
            out['main'] = [round(self._pw.sashpos(i) / width, 3) for i in range(len(self._pw.panes()) - 1)]
            if len(self._side_pw.panes()) > 1:
                out['side'] = round(self._side_pw.sashpos(0) / max(self._side_pw.winfo_height(), 1), 3)
        except tk.TclError:
            pass                        # window already half gone: keep what we have
        return out

    def _save_layout(self):
        try:
            layout = self._layout()
            cfg = dict(aprs_ui.cfg(self).get_CFG_aprs_ais())     # a copy: the mirror's dict stays untouched
            if cfg.get(LAYOUT_KEY) != layout:
                cfg[LAYOUT_KEY] = layout
                aprs_ui.cfg_set(self, 'aprs_ais', cfg)
        except Exception as ex:         # the layout is a nicety, closing must go on
            logger.warning(f'APRS messages: layout not saved: {ex!r}')

    def _restore_layout(self):
        layout = aprs_ui.cfg(self).get_CFG_aprs_ais().get(LAYOUT_KEY) or {}
        if not isinstance(layout, dict):
            return
        if layout.get('map'):
            self._map_var.set(True)
            self._toggle_map()
        self.update_idletasks()
        if self._pw.winfo_width() <= 1:
            # R83 (TESTWACHE Win desktop): Windows maps the window later - the panes have no width yet and every
            # sash went to 0; the division waits for the first real size of the panes
            self._sash_wait = layout
            self._pw.bind('<Configure>', self._on_first_size, '+')
            return
        self._place_sashes(layout)

    def _on_first_size(self, _event=None):
        layout, self._sash_wait = getattr(self, '_sash_wait', None), None
        if layout is not None and self._pw.winfo_width() > 1:
            self.update_idletasks()     # the side pane's height too
            self._place_sashes(layout)
        elif layout is not None:
            self._sash_wait = layout

    def _place_sashes(self, layout: dict):
        lo, hi = SASH_RANGE
        try:
            main = [min(max(float(r), lo), hi) for r in list(layout.get('main') or [])[:2]]
            if len(main) == 2 and main[0] < main[1]:
                width = self._pw.winfo_width()
                for i, ratio in enumerate(main):
                    self._pw.sashpos(i, int(ratio * width))
            if layout.get('side') is not None and len(self._side_pw.panes()) > 1:
                self._side_pw.sashpos(0, int(min(max(float(layout['side']), lo), hi) *
                                             self._side_pw.winfo_height()))
        except (tk.TclError, TypeError, ValueError):
            pass                        # unreadable layout: Tk's own division stays

    # ------------------------------------------------------------------ bubble tooltip / menu
    def _bubble_at(self, x, y):
        index = self._text.index(f'@{x},{y}')
        for tag in self._text.tag_names(index):
            if tag[:1] == 'b' and tag[1:].isdigit() and int(tag[1:]) < len(self._bubbles):
                return int(tag[1:])
        return None

    def _on_text_motion(self, event):
        idx = self._bubble_at(event.x, event.y)
        if idx != self._hover:
            self._hover = idx
            self._bubble_tip.set_text(self._bubble_tip_text)

    def bubble_info(self, idx) -> str:
        """ long text of a bubble: status in words (GUI>APRS-16 item 6: '× 6/6' alone says too little), path """
        if idx is None or idx >= len(self._bubbles):
            return ''
        bubble = self._bubbles[idx]
        msg = bubble['msg'] or {}
        lines = []
        if bubble['dir'] == 'out':
            state = msg_status(msg)
            key = STATUS_TIP.get(state)
            if key:
                lines.append(_tr(key).format(int(msg.get('tries', 0) or 0), retry_params(self._station_ais())[2]))
        path = msg.get('path') or []
        if path:
            lines.append(f"{_tr('aprs_mw_path')} {','.join(str(p) for p in path)}")
        if bubble['copies']:
            lines.append(f"{bubble['copies'] + 1} {_tr('aprs_mw_copies')}")
        return '\n'.join(lines)

    def _bubble_tip_text(self):
        return self.bubble_info(self._hover)

    def _on_text_click(self, event):
        idx = self._bubble_at(event.x, event.y)
        if idx is not None:
            self._select_bubble(idx)

    def _bubble_menu(self, event):
        """ N5: only copy and info, never send again from a context menu """
        idx = self._bubble_at(event.x, event.y)
        if idx is None:
            return
        menu = tk.Menu(self, tearoff=0)
        menu.add_command(label=_tr('aprs_mw_copy'), command=lambda: self._copy_bubble(idx))
        menu.add_command(label=_tr('aprs_mw_info'), command=lambda: messagebox.showinfo(
            title=_tr('aprs_mw_info'), message=self.bubble_info(idx) or self._bubbles[idx]['text'], parent=self))
        popup_menu(menu, event.x_root, event.y_root, once=True)     # GUI-612: built per click

    def _copy_bubble(self, idx):
        self.clipboard_clear()
        self.clipboard_append(self._bubbles[idx]['text'])

    # ------------------------------------------------------------------ build
    def _build(self):
        head = ttk.Frame(self)
        head.pack(fill='x', padx=6, pady=(6, 2))
        ttk.Button(head, text=_tr('aprs_mw_new'), command=self._btn_new_msg).pack(side='right')
        self._sender_var = tk.StringVar(self, value=self._own_calls[0] if self._own_calls else '')
        ttk.Combobox(head, textvariable=self._sender_var, values=self._own_calls, width=10,
                     state='readonly').pack(side='right', padx=4)
        ttk.Label(head, text=_tr('aprs_mw_sender')).pack(side='right')
        self._nb = ttk.Notebook(self)
        self._nb.pack(fill='both', expand=True, padx=6, pady=(2, 6))
        self._msg_tab = ttk.Frame(self._nb)
        self._bln_tab = ttk.Frame(self._nb)
        self._out_tab = ttk.Frame(self._nb)
        self._nb.add(self._msg_tab, text=_tr('aprs_mw_msgs'))
        self._nb.add(self._bln_tab, text=_tr('aprs_mw_bulletins'))
        self._nb.add(self._out_tab, text=_tr('aprs_mw_outbox'))
        self._build_msgs(self._msg_tab)
        self._build_bulletins(self._bln_tab)
        self._build_outbox(self._out_tab)

    def _row_menus(self):
        """ PRIO 67 stage 2: show on the map, message to …, user DB (only open, gui/aprs/aprs_row_actions.py) """
        from gui.aprs.aprs_row_actions import call_entries
        from gui.gui_classes.guiCL_row_menu import RowMenu
        for tree, column in ((self._conv_tree, 'peer'), (self._bln_tree, 'from'), (self._out_tree, 'addr')):
            RowMenu(tree, call_entries(self._root_cl, column), _tr)

    def _build_msgs(self, tab):
        self._pw = ttk.PanedWindow(tab, orient='horizontal')
        self._pw.pack(fill='both', expand=True)
        left = ttk.Frame(self._pw)
        mid = ttk.Frame(self._pw)
        side = ttk.Frame(self._pw)
        self._pw.add(left, weight=1)
        self._pw.add(mid, weight=3)
        self._pw.add(side, weight=2)
        # conversations
        self._conv_tree = ttk.Treeview(left, columns=('peer', 'new'), show='headings', selectmode='browse')
        setup_columns(self._conv_tree, (('peer', _tr('aprs_mw_partner'), 'MD1AAA-15', True, 'w'),
                                        ('new', '✉', '999', False, 'e')))
        HeadingTip(self._conv_tree, lambda col: _tr('aprs_mw_new_count') if col == 'new' else '')
        sb = ttk.Scrollbar(left, orient='vertical', command=self._conv_tree.yview)
        self._conv_tree.configure(yscrollcommand=sb.set)
        sb.pack(side='right', fill='y')
        self._conv_tree.pack(fill='both', expand=True)
        self._conv_tree.bind('<<TreeviewSelect>>', self._on_conv)
        # thread (bubbles) + input
        self._head_var = tk.StringVar(self, value='')
        ttk.Label(mid, textvariable=self._head_var, font='TkHeadingFont').pack(anchor='w', padx=4)
        txt_f = ttk.Frame(mid)
        txt_f.pack(fill='both', expand=True)
        self._text = tk.Text(txt_f, wrap='word', state='disabled', cursor='arrow', height=10, width=40,
                             background=theme_background(self) or 'white', foreground=theme_foreground(self))
        tsb = ttk.Scrollbar(txt_f, orient='vertical', command=self._text.yview)
        self._text.configure(yscrollcommand=tsb.set)
        tsb.pack(side='right', fill='y')
        self._text.pack(fill='both', expand=True)
        self._text.tag_configure('in', lmargin1=6, lmargin2=6, rmargin=80)
        self._text.tag_configure('out', justify='right', lmargin1=80, lmargin2=80, rmargin=6)
        self._text.tag_configure('meta', font='TkSmallCaptionFont')
        self._hover = None
        self._bubble_tip = Tooltip(self._text, self._bubble_tip_text, focus=False)
        self._text.bind('<Motion>', self._on_text_motion, add='+')
        bind_menu(self._text, self._bubble_menu)    # GUI-2-166 (Mac M2): right button per Tk version
        # R47 A1: one binding for all bubbles (a tag_bind per bubble added Tcl commands on every rebuild)
        self._text.bind('<Button-1>', self._on_text_click, add='+')
        inp = ttk.Frame(mid)
        inp.pack(fill='x', pady=(4, 0))
        self._out_var = tk.StringVar(self, value='')
        self._out_entry = ttk.Entry(inp, textvariable=self._out_var, font=fonts.mono(inp))
        self._out_entry.pack(side='left', fill='x', expand=True)
        self._out_entry.bind('<Return>', self._send)
        self._count_var = tk.StringVar(self, value=f'0/{MSG_MAX_CHARS}')
        self._count_lbl = ttk.Label(inp, textvariable=self._count_var, width=6)
        self._count_lbl.pack(side='left', padx=4)
        self._out_var.trace_add('write', lambda *_a: self._on_count())
        inp2 = ttk.Frame(mid)
        inp2.pack(fill='x', pady=(2, 0))
        ttk.Label(inp2, text=_tr('aprs_mw_path')).pack(side='left')
        self._path_var = tk.StringVar(self, value='')
        # buttons packed first: with long texts (NL/FR, DejaVu +10 %) the path box gives way, not the buttons
        self._send_btn = ttk.Button(inp2, text=_tr('aprs_mw_send'), command=self._send)
        self._send_btn.pack(side='right')
        self._resend_btn = ttk.Button(inp2, text=_tr('aprs_msg_resend'), command=self._resend, state='disabled')
        self._resend_btn.pack(side='right', padx=4)
        self._ack_var = tk.BooleanVar(self, value=True)
        ttk.Checkbutton(inp2, text=_tr('aprs_mw_ack'), variable=self._ack_var).pack(side='right', padx=4)
        self._path_box = ttk.Combobox(inp2, textvariable=self._path_var, width=10)
        self._path_box.pack(side='left', padx=4, fill='x', expand=True)
        # side frame: route schema (top) / map (bottom)
        top = ttk.Frame(side)
        top.pack(fill='x')
        ttk.Label(top, text=_tr('aprs_mw_route')).pack(side='left')
        self._route_mode = tk.StringVar(self, value='last')
        for val, key in (('last', 'aprs_mw_route_last'), ('sel', 'aprs_mw_route_sel')):
            ttk.Radiobutton(top, text=_tr(key), value=val, variable=self._route_mode,
                            command=self._show_route).pack(side='left', padx=2)
        # map folded away by default: it takes no room and loads no tiles (GUI>APRS-16 item 4); its switch is a
        # bar below the schema (in the route header it did not fit with RU texts and +10 % fonts)
        bar = ttk.Frame(side)
        bar.pack(side='bottom', fill='x')
        self._map_var = tk.BooleanVar(self, value=False)
        ttk.Checkbutton(bar, text=_tr('aprs_mw_map'), variable=self._map_var,
                        command=self._toggle_map).pack(side='left', padx=(0, 2))
        info_icon(bar, _tr('aprs_mw_map_note')).pack(side='left')
        self._side_pw = ttk.PanedWindow(side, orient='vertical')
        self._side_pw.pack(fill='both', expand=True)
        sch_f = ttk.Frame(self._side_pw)
        self._map_f = ttk.Frame(self._side_pw)
        self._side_pw.add(sch_f, weight=1)
        self._schema = RouteSchema(sch_f, height=150, empty_text=_tr('aprs_mw_no_route'))
        self._schema.pack(fill='both', expand=True)

    def _build_bulletins(self, tab):
        top = ttk.Frame(tab)
        top.pack(fill='x')
        ttk.Label(top, text=_tr('aprs_mw_group')).pack(side='left')
        self._group_var = tk.StringVar(self, value='')
        self._group_box = ttk.Combobox(top, textvariable=self._group_var, width=10, state='readonly')
        self._group_box.pack(side='left', padx=4)
        self._group_box.bind('<<ComboboxSelected>>', lambda _e: self._fill_bulletins())
        cols = ('from', 'id', 'group', 'text', 'last', 'port')
        self._bln_tree = ttk.Treeview(tab, columns=cols, show='headings')
        setup_columns(self._bln_tree, (('from', _tr('aprs_mw_from'), 'MD1AAA-15', False, 'w'),
                                       ('id', 'ID', 'W', False, 'w'), ('group', _tr('aprs_mw_group'), 'WXXXX', False, 'w'),
                                       ('text', _tr('aprs_mw_text'), 'x' * 20, True, 'w'),
                                       ('last', _tr('aprs_mw_last'), '22.12. 23:59', False, 'w'),
                                       ('port', 'Port', 'I-NET', False, 'w')))
        sb = ttk.Scrollbar(tab, orient='vertical', command=self._bln_tree.yview)
        self._bln_tree.configure(yscrollcommand=sb.set)
        sb.pack(side='right', fill='y')
        self._bln_tree.pack(fill='both', expand=True)

    def _build_outbox(self, tab):
        btns = ttk.Frame(tab)
        btns.pack(fill='x')
        ttk.Button(btns, text=_tr('aprs_mw_delete'), command=self._btn_del_spooler).pack(side='right', padx=2)
        ttk.Button(btns, text=_tr('aprs_mw_reset'), command=self._btn_reset_spooler).pack(side='right', padx=2)
        cols = ('addr', 'port', 'no', 'tries', 'next')
        self._out_tree = ttk.Treeview(tab, columns=cols, show='headings')
        setup_columns(self._out_tree, (('addr', _tr('aprs_mw_to'), 'MD1AAA-15:MD2BBB-15', True, 'w'),
                                       ('port', 'Port', 'I-NET', False, 'w'), ('no', 'Msg#', '99999', False, 'e'),
                                       ('tries', _tr('aprs_mw_tries'), '6/6', False, 'e'),
                                       ('next', _tr('aprs_mw_next'), '9999', False, 'e')))
        self._out_tree.pack(fill='both', expand=True)

    # ------------------------------------------------------------------ data
    def _pool(self):
        """ query aprs.msg_pool (no answer - core gone, closing: empty) """
        pool = aprs_ui.unpacked(aprs_ui.kept(self, 'aprs.msg_pool', None, self.update_aprs_msg)) or {}  # R68
        return {'message': list(pool.get('message') or []), 'bulletin': list(pool.get('bulletin') or [])}

    def _spool(self) -> dict:
        """ query aprs.spooler: the outbox {msg_no: packet} (no answer: empty) """
        return aprs_ui.unpacked(aprs_ui.kept(self, 'aprs.spooler', None, self._spool_came)) or {}     # R68

    def _spool_came(self):
        """ R68: a new outbox from the core (asked without waiting) """
        try:
            if self.winfo_exists():
                self.update_spooler_tree()
        except tk.TclError:
            pass                        # the window closed meanwhile

    def _spooled(self):
        return set(self._spool().keys())

    def _positions(self, call):
        pos = aprs_ui.query(self, 'aprs.node_position', call=str(call))
        return tuple(pos) if pos else None

    def _station_ais(self) -> dict:
        """ aprs_ais of the station (the mirror's; a remote GUI must not take its local paths/retries, P172 S5) """
        return aprs_ui.cfg(self).get_CFG_aprs_ais()

    def _gone(self) -> bool:
        """ TESTWACHE-120 (R79): closing or closed - a kept answer (aprs.msg_pool, read marks) may still call
        back after the window is gone; the answers have no way to unregister, so the callbacks look here """
        if self._closing or getattr(self, 'is_destroyed', False):
            return True
        try:
            return not self.winfo_exists()
        except tk.TclError:
            return True

    def update_aprs_msg(self, aprs_pack=None):
        """ toplevel manager: a message came in or went out - refresh once at the next idle moment; also the
        on_new of the kept answers, which may come after closing (then nothing) """
        if self._gone():
            return
        if self._refresh_job is None:
            self._refresh_job = self.after_idle(self._refresh)

    def _mark_bulletins_read(self):
        """ E6: the open window shows the board - its lines are read, the re-sound stops. R66 (GUI-2 bug hunt):
        one at a time - opened and closed quickly, a second window sent it while the first still waited and the
        core refused it ('not queued'). The mark lives on the main GUI (the windows come and go); a lost answer
        frees it after MARK_READ_WAIT_S """
        gui = aprs_ui.main_gui(self)
        holder = gui.__dict__ if hasattr(gui, '__dict__') else {}
        since = holder.get('_aprs_bln_mark_read_since')
        now = time.monotonic()
        if since is not None and now - since < MARK_READ_WAIT_S:
            return
        holder['_aprs_bln_mark_read_since'] = now
        job = aprs_ui.call_then(self, 'aprs.bulletins_mark_read',
                                lambda _ok, _err: holder.pop('_aprs_bln_mark_read_since', None))
        if not job:
            holder.pop('_aprs_bln_mark_read_since', None)

    def _refresh(self):
        self._refresh_job = None
        if self._gone():
            return                      # TESTWACHE-120: planned before the window closed
        self._mark_bulletins_read()
        pool = self._pool()
        self._fill_conversations(pool['message'])
        self._fill_thread(pool['message'])
        self._fill_bulletins(pool['bulletin'])
        if aprs_ui.not_offered(self, 'aprs.msg_pool'):
            # GCV-30: the role may not read them - the window's note line (GCV-20 pattern), not an empty window
            from gui.guiMain.unread_note import role_refused
            role_refused(self, _tr('aprs_mw_title'))

    def _fill_conversations(self, messages):
        self._read_until.refresh()
        rows = conversations(messages, self._own_calls, self._read_until)
        tree = self._conv_tree
        tree.delete(*tree.get_children())
        for row in rows:
            key = f"{row['own']}|{row['peer']}"
            label = f"{row['peer']}" if not row['heard'] else f"{row['own']} ↔ {row['peer']} ({_tr('aprs_mw_heard')})"
            if row['own'] != self._sender_var.get() and not row['heard']:
                label += f"  [{row['own']}]"
            tree.insert('', 'end', iid=key, values=(label, row['new'] or ''))
        if self._conv_key and tree.exists('|'.join(self._conv_key)):
            tree.selection_set('|'.join(self._conv_key))

    def _on_conv(self, _event=None):
        sel = self._conv_tree.selection()
        if not sel:
            return
        own, peer = sel[0].split('|', 1)
        if (own, peer) == self._conv_key:
            return
        self._conv_key = (own, peer)
        self._sel_bubble = None
        if own in self._own_calls:
            self._sender_var.set(own)
        messages = self._pool()['message']
        self._fill_thread(messages)
        self._fill_conversations(messages)      # 'new' of this conversation is read now

    def _fill_thread(self, messages):
        if not self._conv_key:
            return
        own, peer = self._conv_key
        max_tries = retry_params(self._station_ais())[2]
        self._bubbles = thread(messages, own, peer, self._own_calls, self._spooled(), max_tries)
        # GUI-2-179: read up to its newest message, not 'now' - a redraw without a new message marks nothing
        newest = max((b.get('ts') or 0.0 for b in self._bubbles), default=0.0)
        if newest:
            self._read_until.mark(self._conv_key, newest)
        self._head_var.set(f'{own} ↔ {peer}')
        rendered = []
        for b in self._bubbles:
            meta = [b['time']]
            if b['status_text']:
                meta.append(b['status_text'])
            if b['port']:
                meta.append(f"Port {b['port']}")
            if b['via']:
                meta.append(f"via {b['via']}")
            if b['copies']:
                meta.append(f"{b['copies'] + 1} {_tr('aprs_mw_copies')}")
            if b['dir'] == 'heard':
                meta.insert(0, b['from'])
            rendered.append(('out' if b['dir'] == 'out' else 'in', ' · '.join(meta), tk_filter_bad_chars(b['text'])))
        shown = (self._conv_key, tuple(rendered))
        if shown != self._shown_thread:
            # R47 A1: rebuild only when the conversation or a bubble changed (the spooler calls once a
            # second); a changed thread keeps the reader's place unless it was at the end already
            same_conv = self._shown_thread is not None and self._shown_thread[0] == self._conv_key
            self._shown_thread = shown
            self._write_thread(rendered, keep_place=same_conv)
        self._update_path_choice()
        self._show_route()
        self._update_resend_btn()

    def _write_thread(self, rendered, keep_place: bool):
        txt = self._text
        top, bottom = txt.yview()
        txt.configure(state='normal')
        txt.delete('1.0', 'end')
        for idx, (side, meta, text) in enumerate(rendered):
            tag = f'b{idx}'
            txt.insert('end', meta + '\n', (side, 'meta', tag))
            txt.insert('end', text + '\n\n', (side, tag))
        txt.configure(state='disabled')
        if self._sel_bubble is not None:
            ranges = txt.tag_ranges(f'b{self._sel_bubble}')
            if ranges:
                txt.tag_add('sel_bubble', ranges[0], ranges[-1])
        if keep_place and bottom < 1.0:
            txt.yview_moveto(top)
        else:
            txt.see('end')

    def _select_bubble(self, idx):
        self._sel_bubble = idx
        self._text.tag_remove('sel_bubble', '1.0', 'end')
        ranges = self._text.tag_ranges(f'b{idx}')
        if ranges:
            self._text.tag_add('sel_bubble', ranges[0], ranges[-1])
        self._route_mode.set('sel')
        self._show_route()
        self._update_resend_btn()

    def _current_bubble(self):
        if not self._bubbles:
            return None
        if self._route_mode.get() == 'sel' and self._sel_bubble is not None and self._sel_bubble < len(self._bubbles):
            return self._bubbles[self._sel_bubble]
        return self._bubbles[-1]

    def _show_route(self):
        bubble = self._current_bubble()
        routes = bubble_routes(bubble['msg'], self._own_calls, self._positions) if bubble else []
        self._schema.set_routes(routes)
        if self._layer is not None:
            nodes, positions, edges = to_map(routes)
            try:
                self._layer.update(nodes, positions, edges)
            except Exception as ex:
                logger.warning(f'APRS messages: map: {ex!r}')

    def _toggle_map(self):
        if not self._map_var.get():
            if str(self._map_f) in self._side_pw.panes():
                self._side_pw.forget(self._map_f)
            return
        if str(self._map_f) not in self._side_pw.panes():
            self._side_pw.add(self._map_f, weight=1)
        if self._map is not None:
            return
        try:
            from gui.MapView.tkMapView_override import SafeTkinterMapView
            from gui.routing.common import map_palette
            from gui.routing.map_layer import NetworkMapLayer
            self._map = SafeTkinterMapView(root_win=self, master=self._map_f, corner_radius=0)
            self._map.pack(fill='both', expand=True)
            self._map.set_position(*self.map_home())
            self._map.set_zoom(8)
            self._layer = NetworkMapLayer(self._map, map_palette())
        except Exception as ex:
            logger.error(f'APRS messages: map not available: {ex!r}')
            self._map = self._layer = None
            return
        self._show_route()

    def map_home(self) -> tuple:
        """ start position of the map: the own APRS position, else the own locator; (0, 0) only if neither is
            set (the map then shows open sea, which looks like a map without tiles) """
        mirror = aprs_ui.cfg(self)
        ais = mirror.get_CFG_aprs_ais() or {}
        try:
            lat, lon = float(ais.get('ais_lat') or 0.0), float(ais.get('ais_lon') or 0.0)
        except (TypeError, ValueError):
            lat = lon = 0.0
        if (lat, lon) != (0.0, 0.0):
            return lat, lon
        from fnc.loc_fnc import locator_to_coordinates
        loc = (ais.get('ais_loc') or mirror.get_guiCFG_locator() or '').strip()
        lat, lon = locator_to_coordinates(loc) if loc else (0, 0)
        return float(lat), float(lon)

    def _conv_port(self):
        """ port of the conversation: the last message received from the partner, else the last one sent """
        for b in reversed(self._bubbles):
            if b['port']:
                return b['port']
        return ''

    def _update_path_choice(self):
        port = self._conv_port()
        default = ','.join(msg_default_path(port, self._station_ais())) if port else ''
        self._path_box.configure(values=[v for v in dict.fromkeys((default, 'WIDE1-1,WIDE2-1', 'WIDE1-1', ''))])
        if not self._path_var.get():
            self._path_var.set(default)

    def _update_resend_btn(self):
        bubble = self._bubbles[self._sel_bubble] if self._sel_bubble is not None and \
            self._sel_bubble < len(self._bubbles) else None
        ok = bubble is not None and bubble['dir'] == 'out' and can_resend(bubble['msg'])
        self._resend_btn.configure(state='normal' if ok else 'disabled')

    def _fill_bulletins(self, bulletins=None):
        if bulletins is None:
            bulletins = self._pool()['bulletin']
        groups = sorted({bulletin_parts(b.get('bln_id'))[1] for b in bulletins} - {''})
        self._group_box.configure(values=[''] + groups)
        group = self._group_var.get()
        tree = self._bln_tree
        tree.delete(*tree.get_children())
        for b in sorted(bulletins, key=lambda x: (str(x.get('from', '')), str(x.get('bln_id', '')))):
            bid, bgroup = bulletin_parts(b.get('bln_id'))       # 'BLN3WX' -> '3', 'WX'
            if group and bgroup != group:
                continue
            rx = b.get('last_rx') or b.get('rx_time')
            last = date_fmt.strftime('%d.%m. %H:%M', rx) if hasattr(rx, 'strftime') else ''
            tree.insert('', 'end', values=(b.get('from', ''), bid, bgroup, b.get('message_text', ''), last,
                                           b.get('port_id', '')))

    def update_spooler_tree(self):
        tree = self._out_tree
        tree.delete(*tree.get_children())
        spool = self._spool()
        now = time.time()
        for msg_no, pack in spool.items():
            timer = pack.get('send_timer', 0)
            nxt = max(round(timer - now), 0) if timer else 0
            tree.insert('', 'end', values=(pack.get('address_str', ''), pack.get('port_id', ''),
                                           pack.get('msgNo', msg_no), pack.get('N', 0), nxt))
        if self._conv_key:
            self._fill_thread(self._pool()['message'])

    # ------------------------------------------------------------------ actions (same core calls as before)
    def _send(self, _event=None):
        if not self._conv_key:
            return
        msg = self._out_var.get().strip()
        if len(convert_umlaute_to_ascii(msg)) > MSG_MAX_CHARS:
            return
        own, peer = self._sender_var.get(), self._conv_key[1]
        port = self._conv_port()
        if not (msg and own and peer and port) or own == peer:
            return
        path = [p.strip() for p in self._path_var.get().split(',') if p.strip()]
        pack = {'from': own, 'addresse': peer, 'path': path, 'port_id': port}
        aprs_ui.call_then(self, 'aprs.msg_reply', self._sent, from_call=own, to_call=peer, path=path,
                          port_id=str(port), text=msg, ack=bool(self._ack_var.get()))

    def _sent(self, ok: bool, _error: str = ''):
        """ job_done of aprs.msg_reply: the input is cleared only when the message went to the core """
        if ok and not self.is_destroyed:
            self._out_var.set('')

    def _resend(self):
        bubble = self._bubbles[self._sel_bubble] if self._sel_bubble is not None else None
        if bubble is None or not can_resend(bubble['msg']):
            return
        msg = bubble['msg']
        msg_no = str(msg.get('msgNo', ''))

        def done(ok, _error=''):
            if not ok:
                logger.warning(f"APRS messages: message {msg_no} could not be sent again")
            if not self.is_destroyed:
                self.update_spooler_tree()
        aprs_ui.call_then(self, 'aprs.msg_resend', done, own=str(msg.get('from', '')),
                          dest=str(msg.get('addresse', '')), msg_no=msg_no)

    def _btn_del_spooler(self):
        if messagebox.askokcancel(title=_tr('msg_box_delete_data'), message=_tr('msg_box_delete_data_msg'),
                                  parent=self):
            aprs_ui.call_then(self, 'aprs.spooler_delete', self._spooler_done)

    def _btn_reset_spooler(self):
        aprs_ui.call_then(self, 'aprs.spooler_reset', self._spooler_done)

    def _spooler_done(self, _ok=True, _error=''):
        if not self.is_destroyed:
            self.update_spooler_tree()

    def _btn_new_msg(self):
        if self.new_msg_win is None:
            NewMessageWindow(self)

    def new_message(self) -> bool:
        """ side tab 'APRS', button 'New message': the new message window, empty (nothing is sent) """
        self._btn_new_msg()
        return self.new_msg_win is not None

    def new_message_to(self, call: str) -> bool:
        """ PRIO 67 stage 2: new message window with the recipient filled in (nothing is sent) """
        self._btn_new_msg()
        win = self.new_msg_win
        if not hasattr(win, 'set_recipient'):
            return False
        win.set_recipient(call)
        return True

    def set_new_chat(self, packet: dict):
        own, peer = str(packet.get('from', '')), str(packet.get('addresse', ''))
        if own and peer and own != peer:
            self._conv_key = (own, peer)
            self._sender_var.set(own)
            self._refresh()

    def show_conversation(self, own: str, peer: str) -> bool:
        """ side tab 'APRS': show the conversation (own, peer); nothing is sent """
        own, peer = str(own or ''), str(peer or '')
        if not own or not peer:
            return False
        self._conv_key = (own, peer)
        self._sel_bubble = None
        if own in self._own_calls:
            self._sender_var.set(own)
        self._refresh()
        if self._conv_tree.exists(f'{own}|{peer}'):
            self._conv_tree.see(f'{own}|{peer}')
        self.lift()
        return True

    # ---- MapView life cycle (GUI>APRS-22, PRIO 28 audit B2): like guiAPRSmon / routing.tab_network
    def tasker(self) -> bool:
        """ toplevel manager (prio tasker): the map loads its tiles here; after closing, the window waits
            in the window GC until the tile threads are gone, then it is destroyed in the Tk thread """
        if self._closing:
            if not self.is_destroyed and self.all_dead():
                self.is_destroyed = True
                tk.Toplevel.destroy(self)
            return True
        if self._map is not None:
            return bool(self._map.tasker())
        return False

    def all_dead(self) -> bool:
        if self._map is None:
            return True
        return all(not thread.is_alive() for thread in self._map.get_threads())

    def _stop_map(self):
        """ no new tiles; the tile threads go to the thread GC of the main window """
        if self._layer is not None:
            try:
                self._layer.clear()
            except Exception as ex:     # canvas already gone
                logger.debug(f'APRS messages: map layer not cleared: {ex!r}')
        self._map.running = False
        self._map.image_load_queue_tasks = []
        self._map.image_load_queue_results = []
        add = getattr(self._root_cl, 'add_thread_gc', None)
        for thread in self._map.get_threads():
            if callable(add):
                add(thread)

    def _destroy_win(self):
        if self._closing:
            return
        self._closing = True
        if hasattr(self.new_msg_win, 'destroy_win'):
            self.new_msg_win.destroy_win()
        if self._refresh_job is not None:
            self.after_cancel(self._refresh_job)
        self._save_layout()
        self._root_cl.toplevel_manager.aprs_pn_msg_win = None
        if self._map is None:
            self.is_destroyed = True
            self.destroy()
            return
        self._stop_map()
        self.withdraw()
        add = getattr(self._root_cl, 'add_win_gc', None)
        if callable(add):
            add(self)               # destroyed by tasker() once the tile threads are gone
        else:
            self.is_destroyed = True
            self.destroy()

    def destroy_win(self):
        self._destroy_win()
