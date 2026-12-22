"""
PRIO 32 M5: new window 'APRS messages' (BESTAND_APRS_MSG §2.1/§2.2), replaces guiAPRS_pn_msg.APRS_msg_SYS_PN.

    [Messages] conversations | thread (bubbles with status) + input | side frame: route schema / map
    [Bulletins] the bulletin board (read; sending bulletins is M3, after the user's decision)
    [Outbox]   the spooler (tries, next try), reset / clear

The data come from the Tk-free view model ax25aprs/aprs_msg_view.py; the route from aprs_msg_route
(schema: route_schema.RouteSchema). Sending uses the same core call as the old window
(APRSmain.send_aprs_text_msg) - the send behaviour is unchanged. The map is built only when switched on
(no tiles are loaded before).
Same entry points as the old window for the toplevel manager: update_aprs_msg(), update_spooler_tree().
"""
import time
import tkinter as tk
from tkinter import messagebox, ttk

from ax25aprs.aprs_msg_store import can_resend, msg_default_path, retry_params
from ax25aprs.aprs_msg_view import bubble_routes, conversations, thread
from cfg.constant import COLOR_MAP
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from fnc.str_fnc import convert_umlaute_to_ascii, get_strTab, tk_filter_bad_chars
from gui.aprs.guiAPRS_SMS.guiAPRSnewMSG import NewMessageWindow
from gui.aprs.guiAPRS_SMS.route_schema import RouteSchema, to_map
from gui.routing.common import theme_background, theme_foreground

MSG_MAX_CHARS = 67


def _tr(key):
    return get_strTab(key, POPT_CFG.get_guiCFG_language())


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
        ph = root_win.get_PH_mainGUI()
        if hasattr(ph, 'api'):
            ph.api.set_aprsMailAlarm_PH(False)
        self._aprs_ais = root_win.get_AIS_mainGUI()
        self.new_msg_win = None
        self._own_calls = list(POPT_CFG.get_stat_CFG_keys())
        self._conv_key = None           # (own, peer) shown in the thread
        self._read_until = {}
        self._bubbles = []
        self._sel_bubble = None
        self._refresh_job = None
        self._map = self._layer = None
        self._build()
        root_win.toplevel_manager.aprs_pn_msg_win = self
        self._refresh()
        self.update_spooler_tree()
        self.lift()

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
        self._conv_tree.heading('peer', text=_tr('aprs_mw_partner'))
        self._conv_tree.heading('new', text=_tr('aprs_mw_new_count'))
        self._conv_tree.column('peer', width=140, stretch=True)
        self._conv_tree.column('new', width=50, stretch=False, anchor='e')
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
        self._text.tag_configure('meta', font='TkSmallCaptionFont', foreground='#777777')
        self._text.tag_configure('sel_bubble', background='#cfe3f0')
        inp = ttk.Frame(mid)
        inp.pack(fill='x', pady=(4, 0))
        self._out_var = tk.StringVar(self, value='')
        self._out_entry = ttk.Entry(inp, textvariable=self._out_var)
        self._out_entry.pack(side='left', fill='x', expand=True)
        self._out_entry.bind('<Return>', self._send)
        self._count_var = tk.StringVar(self, value=f'0/{MSG_MAX_CHARS}')
        ttk.Label(inp, textvariable=self._count_var, width=6).pack(side='left', padx=4)
        self._out_var.trace_add('write', lambda *_a: self._count_var.set(
            f'{len(convert_umlaute_to_ascii(self._out_var.get()))}/{MSG_MAX_CHARS}'))
        inp2 = ttk.Frame(mid)
        inp2.pack(fill='x', pady=(2, 0))
        ttk.Label(inp2, text=_tr('aprs_mw_path')).pack(side='left')
        self._path_var = tk.StringVar(self, value='')
        self._path_box = ttk.Combobox(inp2, textvariable=self._path_var, width=22)
        self._path_box.pack(side='left', padx=4)
        self._ack_var = tk.BooleanVar(self, value=True)
        ttk.Checkbutton(inp2, text=_tr('aprs_mw_ack'), variable=self._ack_var).pack(side='left', padx=4)
        self._send_btn = ttk.Button(inp2, text=_tr('aprs_mw_send'), command=self._send)
        self._send_btn.pack(side='right')
        self._resend_btn = ttk.Button(inp2, text=_tr('aprs_msg_resend'), command=self._resend, state='disabled')
        self._resend_btn.pack(side='right', padx=4)
        # side frame: route schema (top) / map (bottom)
        top = ttk.Frame(side)
        top.pack(fill='x')
        ttk.Label(top, text=_tr('aprs_mw_route')).pack(side='left')
        self._route_mode = tk.StringVar(self, value='last')
        for val, key in (('last', 'aprs_mw_route_last'), ('sel', 'aprs_mw_route_sel')):
            ttk.Radiobutton(top, text=_tr(key), value=val, variable=self._route_mode,
                            command=self._show_route).pack(side='left', padx=2)
        side_pw = ttk.PanedWindow(side, orient='vertical')
        side_pw.pack(fill='both', expand=True)
        sch_f = ttk.Frame(side_pw)
        self._map_f = ttk.Frame(side_pw)
        side_pw.add(sch_f, weight=1)
        side_pw.add(self._map_f, weight=1)
        self._schema = RouteSchema(sch_f, height=150, background=theme_background(self) or 'white')
        self._schema.pack(fill='both', expand=True)
        self._map_var = tk.BooleanVar(self, value=False)
        ttk.Checkbutton(self._map_f, text=_tr('aprs_mw_map'), variable=self._map_var,
                        command=self._toggle_map).pack(anchor='w')
        self._map_note = ttk.Label(self._map_f, text=_tr('aprs_mw_map_note'), foreground='#777777')
        self._map_note.pack(anchor='w')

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
        for col, key, width, stretch in (('from', 'aprs_mw_from', 90, False), ('id', 'ID', 40, False),
                                         ('group', 'aprs_mw_group', 70, False), ('text', 'aprs_mw_text', 400, True),
                                         ('last', 'aprs_mw_last', 110, False), ('port', 'Port', 60, False)):
            self._bln_tree.heading(col, text=_tr(key) if key.startswith('aprs_') else key)
            self._bln_tree.column(col, width=width, stretch=stretch)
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
        for col, key, width in (('addr', 'aprs_mw_to', 200), ('port', 'Port', 60), ('no', 'Msg#', 60),
                                ('tries', 'aprs_mw_tries', 80), ('next', 'aprs_mw_next', 90)):
            self._out_tree.heading(col, text=_tr(key) if key.startswith('aprs_') else key)
            self._out_tree.column(col, width=width, stretch=col == 'addr')
        self._out_tree.pack(fill='both', expand=True)

    # ------------------------------------------------------------------ data
    def _pool(self):
        try:
            return self._aprs_ais.get_aprs_msg_pool()
        except Exception as ex:      # core gone (closing)
            logger.debug(f'APRS messages: no pool: {ex!r}')
            return {'message': [], 'bulletin': []}

    def _spooled(self):
        try:
            return set(self._aprs_ais.get_spooler_buffer().keys())
        except Exception:           # core gone (closing): no status from the spooler
            return set()

    def _positions(self, call):
        fnc = getattr(self._aprs_ais, 'node_position', None)
        return fnc(call) if fnc else None

    def update_aprs_msg(self, aprs_pack=None):
        """ toplevel manager: a message came in or went out - refresh once at the next idle moment """
        if self._refresh_job is None:
            self._refresh_job = self.after_idle(self._refresh)

    def _refresh(self):
        self._refresh_job = None
        pool = self._pool()
        self._fill_conversations(pool['message'])
        self._fill_thread(pool['message'])
        self._fill_bulletins(pool['bulletin'])

    def _fill_conversations(self, messages):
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
        self._read_until[self._conv_key] = time.time()
        max_tries = retry_params()[2]
        self._bubbles = thread(messages, own, peer, self._own_calls, self._spooled(), max_tries)
        self._head_var.set(f'{own} ↔ {peer}')
        txt = self._text
        txt.configure(state='normal')
        txt.delete('1.0', 'end')
        for idx, b in enumerate(self._bubbles):
            side = 'out' if b['dir'] == 'out' else 'in'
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
            tag = f'b{idx}'
            txt.insert('end', ' · '.join(meta) + '\n', (side, 'meta', tag))
            txt.insert('end', tk_filter_bad_chars(b['text']) + '\n\n', (side, tag))
            txt.tag_bind(tag, '<Button-1>', lambda _e, i=idx: self._select_bubble(i))
        txt.configure(state='disabled')
        txt.see('end')
        self._update_path_choice()
        self._show_route()
        self._update_resend_btn()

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
        if not self._map_var.get() or self._map is not None:
            return
        try:
            from gui.MapView.tkMapView_override import SafeTkinterMapView
            from gui.routing.common import map_palette
            from gui.routing.map_layer import NetworkMapLayer
            self._map = SafeTkinterMapView(root_win=self, master=self._map_f, corner_radius=0)
            self._map_note.pack_forget()
            self._map.pack(fill='both', expand=True)
            ais = POPT_CFG.get_CFG_aprs_ais()
            self._map.set_position(ais.get('ais_lat', 0.0), ais.get('ais_lon', 0.0))
            self._map.set_zoom(8)
            self._layer = NetworkMapLayer(self._map, map_palette())
        except Exception as ex:
            logger.error(f'APRS messages: map not available: {ex!r}')
            self._map = self._layer = None
            return
        self._show_route()

    def _conv_port(self):
        """ port of the conversation: the last message received from the partner, else the last one sent """
        for b in reversed(self._bubbles):
            if b['port']:
                return b['port']
        return ''

    def _update_path_choice(self):
        port = self._conv_port()
        default = ','.join(msg_default_path(port)) if port else ''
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
        groups = sorted({str(b.get('bln_id', '') or '')[1:] for b in bulletins
                         if len(str(b.get('bln_id', '') or '')) > 1})
        self._group_box.configure(values=[''] + groups)
        group = self._group_var.get()
        tree = self._bln_tree
        tree.delete(*tree.get_children())
        for b in sorted(bulletins, key=lambda x: (str(x.get('from', '')), str(x.get('bln_id', '')))):
            bid = str(b.get('bln_id', '') or '')
            if group and bid[1:] != group:
                continue
            rx = b.get('last_rx') or b.get('rx_time')
            last = rx.strftime('%d.%m. %H:%M') if hasattr(rx, 'strftime') else ''
            tree.insert('', 'end', values=(b.get('from', ''), bid[:1], bid[1:], b.get('message_text', ''), last,
                                           b.get('port_id', '')))

    def update_spooler_tree(self):
        tree = self._out_tree
        tree.delete(*tree.get_children())
        try:
            spool = self._aprs_ais.get_spooler_buffer()
        except Exception:           # core gone (closing): empty outbox
            spool = {}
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
        own, peer = self._sender_var.get(), self._conv_key[1]
        port = self._conv_port()
        if not (msg and own and peer and port) or own == peer:
            return
        path = [p.strip() for p in self._path_var.get().split(',') if p.strip()]
        pack = {'from': own, 'addresse': peer, 'path': path, 'port_id': port}
        if self._aprs_ais.send_aprs_text_msg(pack, msg, bool(self._ack_var.get())):
            self._out_var.set('')

    def _resend(self):
        bubble = self._bubbles[self._sel_bubble] if self._sel_bubble is not None else None
        if bubble is None or not can_resend(bubble['msg']):
            return
        msg = bubble['msg']
        if not self._aprs_ais.resend_aprs_msg(msg.get('from', ''), msg.get('addresse', ''), msg.get('msgNo', '')):
            logger.warning(f"APRS messages: message {msg.get('msgNo', '')} could not be sent again")
        self.update_spooler_tree()

    def _btn_del_spooler(self):
        if messagebox.askokcancel(title=_tr('msg_box_delete_data'), message=_tr('msg_box_delete_data_msg'),
                                  parent=self):
            self._aprs_ais.del_spooler()
            self.update_spooler_tree()

    def _btn_reset_spooler(self):
        self._aprs_ais.reset_spooler()
        self.update_spooler_tree()

    def _btn_new_msg(self):
        if self.new_msg_win is None:
            NewMessageWindow(self)

    # NewMessageWindow uses these
    def get_aprs_ais(self):
        return self._aprs_ais

    def get_PH_guiAPRS_msg_sys(self):
        return self._root_cl.get_PH_mainGUI()

    def set_new_chat(self, packet: dict):
        own, peer = str(packet.get('from', '')), str(packet.get('addresse', ''))
        if own and peer and own != peer:
            self._conv_key = (own, peer)
            self._sender_var.set(own)
            self._refresh()

    def _destroy_win(self):
        if hasattr(self.new_msg_win, 'destroy_win'):
            self.new_msg_win.destroy_win()
        if self._refresh_job is not None:
            self.after_cancel(self._refresh_job)
        self._root_cl.toplevel_manager.aprs_pn_msg_win = None
        self.destroy()

    def destroy_win(self):
        self._destroy_win()
