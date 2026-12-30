import logging
import time
import weakref
from types import SimpleNamespace
import tkinter as tk
from tkinter import ttk
from tkinter import font as tkfont

from cfg.constant import DEF_QSO_SYSMSG_BG, DEF_QSO_SYSMSG_FG, DEF_STAT_QSO_TX_COL, DEF_STAT_QSO_BG_COL, \
    DEF_STAT_QSO_RX_COL, TAG_QSO_PRP_STATUS_TX, CLR_QSO_PRP_STATUS_TX, CLR_QSO_PRP_STATUS_BG, TAG_QSO_PRP_STATUS_RX, \
    CLR_QSO_PRP_STATUS_RX, PARAM_MAX_QSO_LEN
from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from fnc.gui_fnc import set_new_tags, set_all_tags, limit_ch_vars_output
from gui.gui_classes.guiCL_autoscroll import AutoScroll
from gui.gui_classes.autoscroll_model import count_lines
from gui.gui_classes.ansi_model import (AnsiDecoder, parse_style_tag, tag_options, wrap_segments, TagBudget, TAG_SEP,
                                        BOLD, ITALIC)
from fnc.str_fnc import tk_filter_bad_chars, get_strTab, find_eol_in_str
from gui.boxmail.hook import feed as boxmail_feed
from gui.guiMain.frames import text_font, text_wrap
from gui.guiMain.frames.qso_timestamp import Stamper
from gui.guiMain.frames import qso_colours
from gui.guiMain.ui_access import channel_snap, channel_state, core_query, mirror_of, snapshot
import fnc.date_fmt as date_fmt  # PRIO 184 (rest d): the date format of the GUI



class ConnView:
    """ S2: what the QSO window needs of a connection, from the rows of the UI client (no connection object):
    the attributes the spooler, the box mail observer and the ANSI state read. One object per connection (uid),
    so the ANSI colour state starts fresh with a new connection. """
    ft_obj = None

    def __init__(self, ch_index: int, uid: str):
        self.ch_index = int(ch_index)
        self.uid = uid
        self.my_call_str = self.my_call = self.to_call_str = ''
        self.user_db_ent = None
        self.is_incoming_conn = True        # unknown: the box mail observer leaves it out (fail closed)

    def fill_entry(self, entry):
        """ A12 / PRIO 169: an entry that carries its station (a fetched one of an ended connection, gone from
        the snapshots) - own call and encoding from the entry, as the live rows would have given them """
        from gui.guiMain.ui_streams_tk import F_ENC, F_MY_CALL
        call = entry.get(F_MY_CALL)
        if isinstance(call, str) and call:
            self.my_call_str = call
            self.my_call = call.split('-')[0]
        enc = entry.get(F_ENC)
        if isinstance(enc, str):
            self.user_db_ent = SimpleNamespace(Encoding=enc) if enc else None

    def fill(self, row, state):
        """ row: snapshot channels, state: snapshot channel_states, both of this connection (uid); None: the
        connection is gone or the channel has a new one - keep the last """
        if row:
            self.my_call_str = str(row.get('my_call', '') or '')
            self.my_call = self.my_call_str.split('-')[0]
            self.to_call_str = str(row.get('to_call', '') or '')
            if row.get('incoming') is not None:
                self.is_incoming_conn = bool(row['incoming'])
        if state:
            encoding = str(state.get('encoding', '') or '')     # '': no UserDB entry, the window decodes UTF-8
            self.user_db_ent = SimpleNamespace(Encoding=encoding) if encoding else None



def pick_tag_call(tag_calls, my_call_str: str, my_call: str, last: str) -> tuple:
    """ -> (call of the QSO colour tag, known). Own call with SSID, then without; else the last one of the
        channel ('NOCALL' if empty: that tag always exists), known False """
    if my_call_str in tag_calls:
        return my_call_str, True
    if my_call in tag_calls:
        return my_call, True
    return (last or 'NOCALL'), False

class QsoFrame(ttk.Frame):
    def __init__(self, gui_root_cl, parent):
        super().__init__(parent)
        self.pack(side='top', fill='both', expand=True)
        # ================================
        self._gui_root      = gui_root_cl
        # ================================
        self._text_size     = gui_root_cl.text_size
        #self._channel_index = gui_root_cl.channel_index
        # ================================
        self._all_tag_calls = []
        self._ansi_dec      = {}        # G8: ch_index (RX) / ('tx', ch_index) (R82 TX echo) -> (weakref(conn), AnsiDecoder)
        self._conn_views    = {}        # S2: ch_index -> ConnView of the connection whose lines came last
        self._ansi_tags     = set()     # combined ANSI tags configured in the QSO window
        self._ansi_fonts    = {}        # GUI-2-161: (bold, italic) -> font of the QSO text in that variant
        self._ansi_budget   = TagBudget(live=self._live_ansi_tags)    # GUI-2-161: the tags stay bounded
        self.stamper        = Stamper()     # time stamps per channel (sketch 22.12.)
        # ================================
        self._getTabStr     = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())
        # ================================
        self._init_frame()
        self.set_tags()

    # ================================
    def _init_frame(self):
        text_frame = ttk.Frame(self)
        text_frame.pack(fill='both', expand=True)
        self._qso_txt = tk.Text(text_frame,
                               background=DEF_QSO_SYSMSG_BG,
                               foreground=DEF_QSO_SYSMSG_FG,
                               font=(text_font.resolve(self), self._text_size),
                               height=30,
                               width=5,
                               bd=0,
                               borderwidth=0,
                               # state="disabled",
                               relief="flat",  # Flache Optik für ttk-ähnliches Aussehen
                               highlightthickness=0,
                               )

        out_scrollbar = ttk.Scrollbar(
            text_frame,
            orient='vertical',
            command=self._qso_txt.yview
        )
        self._qso_txt.pack( side='left', fill='both', expand=True)
        out_scrollbar.pack(side='left', fill='y', expand=False)
        # G5: follow while the end is visible; channel autoscroll (side bar) = always jump to the end
        self._scroller = AutoScroll([self._qso_txt], always=lambda: self._gui_root.get_ch_var().autoscroll,
                                    hint_text=lambda n: get_strTab('asc_new_lines',
                                                                   POPT_CFG.get_guiCFG_language()).format(n))

        def yscroll(first, last):
            out_scrollbar.set(first, last)
            self._scroller.on_yview(first, last)
        self._qso_txt.config(yscrollcommand=yscroll)

    def _station_colours(self) -> dict:
        """ GUI-315: {call: (tx, rx, bg)} - the config's stations (admin, local), else the core's QSO colours
        (stat.qso_colors: every role of the remote GUI) """
        self._colours_asked = time.monotonic()
        return qso_colours.stations(mirror_of(self._gui_root).get_stat_CFGs(),
                                    lambda: core_query(self._gui_root, qso_colours.QUERY))

    def set_tags(self):
        self._all_tag_calls = []
        colours = self._station_colours()
        if colours:
            self._qso_txt.configure(state="normal")
        # ==========================
        # QSO Call/Station Tags
        for call, (tx_fg, rx_fg, tx_bg) in colours.items():
            tx_tag = 'TX-' + str(call)
            rx_tag = 'RX-' + str(call)
            self._all_tag_calls.append(str(call))

            self._qso_txt.tag_config(tx_tag,
                                    foreground=tx_fg,
                                    background=tx_bg,
                                    selectbackground=tx_fg,
                                    selectforeground=tx_bg,
                                    )
            self._qso_txt.tag_config(rx_tag,
                                    foreground=rx_fg,
                                    background=tx_bg,
                                    selectbackground=rx_fg,
                                    selectforeground=tx_bg,
                                    )
        # ==========================
        # QSO Sys Msg / Status Msg Tags
        self._qso_txt.tag_config('SYS-MSG',
                                foreground=DEF_QSO_SYSMSG_FG,
                                background=DEF_QSO_SYSMSG_BG,
                                selectbackground=DEF_QSO_SYSMSG_FG,
                                selectforeground=DEF_QSO_SYSMSG_BG,
                                )
        self._qso_txt.tag_config('TX-NOCALL',
                                foreground='#ffffff',
                                background='#000000',
                                selectbackground='#ffffff',
                                selectforeground='#000000',
                                )
        self._qso_txt.tag_config('RX-NOCALL',
                                foreground='#000000',
                                background='#ffffff',
                                selectbackground='#000000',
                                selectforeground='#ffffff',
                                )
        # PRP CLI-ESC Status MSG
        self._qso_txt.tag_config(TAG_QSO_PRP_STATUS_TX,
                                foreground=CLR_QSO_PRP_STATUS_TX,
                                background=CLR_QSO_PRP_STATUS_BG,
                                selectbackground=CLR_QSO_PRP_STATUS_TX,
                                selectforeground=CLR_QSO_PRP_STATUS_BG,
                                )
        self._qso_txt.tag_config(TAG_QSO_PRP_STATUS_RX,
                                foreground=CLR_QSO_PRP_STATUS_RX,
                                background=CLR_QSO_PRP_STATUS_BG,
                                selectbackground=CLR_QSO_PRP_STATUS_RX,
                                selectforeground=CLR_QSO_PRP_STATUS_BG,
                                )

        self._ansi_tags = set()
        self._config_ansi_tags()                # base colours may have changed
        self._qso_txt.configure(state="disabled")
        self._qso_txt.tag_raise(tk.SEL)

    # ================================
    # G8 ANSI colours (only in the QSO window, per channel, default off)
    def _get_ansi_font(self, bold: bool, italic: bool):
        """ the QSO text font (family of the window, its size) in a bold / italic variant (GUI-2-161) """
        size = self._gui_root.text_size
        font = self._ansi_fonts.get((bold, italic))
        if font is None:
            font = tkfont.Font(family=text_font.resolve(self._qso_txt), size=size,
                               weight='bold' if bold else 'normal', slant='italic' if italic else 'roman')
            self._ansi_fonts[(bold, italic)] = font
        elif font.cget('size') != size:
            font.configure(size=size)
        return font

    def font_changed(self):
        """ the text font of the GUI settings changed: the ANSI font variants in the new family (guiMain) """
        self._ansi_fonts = {}
        self._ansi_tags = set()                 # all configured again, with the new fonts
        self._config_ansi_tags()

    def _live_ansi_tags(self) -> set:
        """ the combined ANSI tags still in use: in the window (with text) and in the buffers of the channels.
            Tags of the window without text are deleted (TagBudget asks when a pool is full) """
        live = set()
        try:
            for tag in self._qso_txt.tag_names():
                if TAG_SEP not in tag:
                    continue
                if self._qso_txt.tag_ranges(tag):
                    live.add(tag)
                else:
                    self._qso_txt.tag_delete(tag)
                    self._ansi_tags.discard(tag)
        except tk.TclError:
            pass
        chans = getattr(getattr(self._gui_root, 'guiChannels', None), 'channel_vars', None)
        for ch_var in (dict(chans).values() if isinstance(chans, dict) else ()):
            live.update(tag for tag, _n in (getattr(ch_var, 'new_tags', None) or ()) if TAG_SEP in str(tag))
            live.update(tag for tag in (getattr(ch_var, 'output_win_tags', None) or {}) if TAG_SEP in str(tag))
        return live

    def _config_ansi_tags(self):
        """Configure combined ANSI tags not yet known (new style, restored or buffered channel text)."""
        new = False
        for tag in self._qso_txt.tag_names():
            if tag in self._ansi_tags:
                continue
            base, style = parse_style_tag(tag)
            if style is None:
                continue
            base_fg = self._qso_txt.tag_cget(base, 'foreground') or DEF_QSO_SYSMSG_FG
            base_bg = self._qso_txt.tag_cget(base, 'background') or DEF_QSO_SYSMSG_BG
            opts = tag_options(style, base_fg, base_bg)
            flags = int(style[2])
            if flags & (BOLD | ITALIC):
                opts['font'] = self._get_ansi_font(bool(flags & BOLD), bool(flags & ITALIC))
            self._qso_txt.tag_config(tag, **opts)
            self._ansi_tags.add(tag)
            new = True
        if new:
            self._qso_txt.tag_raise(tk.SEL)

    def reset_ansi(self, ch_index: int):
        """Forget colour state and unfinished sequences of a channel (ANSI switched off, disconnect), RX and TX."""
        self._ansi_dec.pop(ch_index, None)
        self._ansi_dec.pop(('tx', ch_index), None)

    def _ansi_segments(self, conn, ch_var, text: str, tx: bool = False):
        """[(text, style)] for RX text - or the own TX echo (tx, R82 user screenshot): the same decoder, a state of
        its own (an open colour in sending never colours the reception, and the other way); the one channel switch
        ansi_opt for both. Plain text with one segment when ANSI is off for the channel."""
        key = ('tx', conn.ch_index) if tx else conn.ch_index
        bound, uid = str(getattr(ch_var, 'ansi_uid', '') or ''), str(getattr(conn, 'uid', '') or '')
        if bound and uid and bound != uid:              # R82 (CORE>GUI-2-14): another connection - starts off
            ch_var.ansi_opt, ch_var.ansi_uid = False, ''
            if getattr(self._gui_root, 'channel_index', None) == conn.ch_index:
                for side in (getattr(self._gui_root, 'tabbed_sideFrame', None),
                             getattr(self._gui_root, 'tabbed_sideFrame2', None)):
                    if hasattr(side, 'show_channel_checks'):
                        side.show_channel_checks()
        if not getattr(ch_var, 'ansi_opt', False):
            self._ansi_dec.pop(key, None)
            return [(tk_filter_bad_chars(text), None)]
        conn_ref, dec = self._ansi_dec.get(key, (None, None))
        if dec is None or conn_ref() is not conn:               # new connection: fresh colour state
            dec = AnsiDecoder()
            try:
                conn_ref = weakref.ref(conn)
            except TypeError:                                   # object without weak references (tests)
                conn_ref = (lambda c: (lambda: c))(conn)
            self._ansi_dec[key] = (conn_ref, dec)
        segments = []
        for seg, style in dec.feed(text.replace('\r\n', '\n')):
            seg = tk_filter_bad_chars(seg)
            if seg:
                segments.append((seg, style))
        return segments

    # ================================
    def update_qso_win(self):
        # S2: the QSO stream of the UI client (ui_streams_tk), read when the core said qso_new. A channel with a
        # file transfer waits as before (its lines stay in the stream) and keeps the status line going.
        states = snapshot(self._gui_root, 'channel_states') or {}
        ft_busy = {int(ch) for ch, row in states.items() if row.get('ft_dir')}
        tr = bool(ft_busy)
        reader = getattr(self._gui_root, 'ui_streams', None)
        batches = reader.qso_entries(hold=ft_busy) if reader is not None else {}
        for ch_id, entries in batches.items():
            self.spool_entries(ch_id, entries)
            tr = True
        # channel 0 (no channel, H48F-GUI-1/R49): with the stream on the core puts it into the QSO store itself,
        # with a window too (popt_core.qso_drain_task, GUI>KOORDINATION-301)
        if tr:
            self._gui_root.ch_status_update()
            return True
        return False

    def conn_view(self, ch_id: int, uid: str) -> ConnView:
        """ the ConnView of the connection a QSO entry came from, from the snapshots channels (calls, uid,
        incoming) and channel_states (encoding): no job per channel """
        view = self._conn_views.get(ch_id)
        if view is None or view.uid != uid:
            view = self._conn_views[ch_id] = ConnView(ch_id, uid)
        row = channel_snap(self._gui_root, ch_id)
        if row and str(row.get('uid', '')) == uid:
            view.fill(row, channel_state(self._gui_root, ch_id))
        return view

    def spool_entries(self, ch_id: int, entries):
        """ S2: QSO stream entries of a channel (core/ui_port/streams.py) into the window, as the buffer's were """
        items = []
        for entry in entries:
            kind = entry.get('dir', '')
            if 'raw' in entry:
                data = bytes.fromhex(entry['raw'])
            else:
                data = str(entry.get('text', ''))
            tag = {'PRP_TX': TAG_QSO_PRP_STATUS_TX, 'PRP_RX': TAG_QSO_PRP_STATUS_RX}.get(kind, kind)
            items.append((tag, data, str(entry.get('uid', '')), entry.get('time'), entry))
        for tag, data, uid, stamp, entry in items:
            self._new_conn_clears(ch_id, uid)
            view = self.conn_view(ch_id, uid)
            view.fill_entry(entry)          # A12: an entry with its station wins (the snapshots forget ended ones)
            self._spool_one(view, ch_id, (tag, data), stamp)

    def _new_conn_clears(self, ch_id: int, uid: str):
        """ PRIO 108 d (G2): the remote GUI's operator sees only the QSO of its own connection - a new connection
        on the channel (another uid) starts its window empty, nothing of the one before stays readable """
        view = getattr(self, '_conn_views', {}).get(ch_id)
        if view is None or not uid or not view.uid or view.uid == uid:
            return
        from gui.guiMain.chan_mine import net_operator
        if not net_operator(self._gui_root):
            return
        self.clear_channel_qso(ch_id)

    def qso_from_core(self):
        """ A12 (user decision): the core gives the QSO history of every channel - each channel's own copy (from
        gui_channel_vars, shown since the start) empty once, before the core's entries come """
        for ch_id in [ch for ch in list(getattr(self._gui_root, 'channel_vars', {}) or {}) if ch]:
            self.clear_channel_qso(ch_id)

    def clear_channel_qso(self, ch_id: int):
        """ the QSO of one channel empty: its buffer, and the window when it shows that channel """
        ch_var = self._gui_root.get_ch_var(ch_index=ch_id)
        ch_var.output_win = ''
        ch_var.output_win_tags = {}
        ch_var.t2speech_buf = ''
        self.reset_ansi(ch_id)
        if self._gui_root.channel_index == ch_id:
            self._qso_txt.configure(state='normal')
            self._qso_txt.delete('1.0', tk.END)
            self._qso_txt.configure(state='disabled')

    def _spool_one(self, conn, ch_id, qso_data, stamp=None):
        if qso_data[0] == 'SYS':
            # Sys Msg (Link Setup, Connected to, ...); A12: a line fetched later keeps the time the core gave it
            self.sysMsg_to_qso_task(arg=(qso_data[1], ch_id, stamp))
        elif qso_data[0] in [TAG_QSO_PRP_STATUS_TX, TAG_QSO_PRP_STATUS_RX]:
            # PRP Msg (CLI-ESC Status)
            self._PRPstatus_to_qso_task(qso_data[1], ch_id, qso_data[0])
        # QSO Data
        elif qso_data[0] == 'RX':
            boxmail_feed(self._gui_root, conn, 'RX', qso_data[1])      # box mail list: passive
            self._update_qso_rx(conn, qso_data[1])
        else:
            boxmail_feed(self._gui_root, conn, 'TX', qso_data[1])
            self._update_qso_tx(conn, qso_data[1])

    def _update_qso_tx(self, conn, data):
        txt_enc = 'UTF-8'
        if conn.user_db_ent:
            txt_enc = str(conn.user_db_ent.Encoding)
        my_call_str = str(conn.my_call_str)
        my_call = str(conn.my_call)
        Ch_var = self._gui_root.get_ch_var(ch_index=conn.ch_index)
        # R82 (user screenshot): the own echo through the ANSI decoder too, with its own state (also does
        # tk_filter_bad_chars); the stamp stays without colour (apply_segments)
        # GUI-307 (e585c6f2f): 0x1A, the end of a mail text, visible as ^Z - before the decoder (no ESC in it)
        inp = data.decode(txt_enc, 'ignore')
        segments = self._ansi_segments(conn, Ch_var, inp.replace('\x1a', '^Z'), tx=True)
        if getattr(Ch_var, 'timestamp_opt', False):
            segments = self.stamper.apply_segments(conn.ch_index, segments)
        inp = ''.join(seg for seg, _style in segments)
        # Ch_var.output_win += inp
        tag_name_tx = 'TX-' + self._tag_call(conn, Ch_var, my_call_str, my_call)
        #print("TX " + tag_name_tx)

        if self._gui_root.channel_index == conn.ch_index:
            # Max wide
            eol = find_eol_in_str(inp, default='\n')
            inp = text_wrap.hard_wrap(inp, eol)             # PRIO 184 (rest a): 100 characters or none
            if any(style is not None for _seg, style in segments):     # plain text (also stamped): one insert
                segments = wrap_segments(segments, inp, eol)
            else:
                segments = [(inp, None)]
            was_at_end = self._scroller.at_end()
            self._qso_txt.configure(state="normal")

            for seg, style in segments:
                ind = self._qso_txt.index('end-1c')
                self._qso_txt.insert('end', seg)
                ind2 = self._qso_txt.index('end-1c')
                if tag_name_tx:
                    self._qso_txt.tag_add(self._ansi_budget.tag(tag_name_tx, style), ind, ind2)
            if any(style is not None for _seg, style in segments):
                self._config_ansi_tags()

            # ==== Line Limit
            self._qso_line_limit()

            self._qso_txt.configure(state="disabled",
                                   exportselection=True
                                   )
            # active channel: the text lives in the widget (sync_output_win on switch/save)
            self._scroller.after_insert(was_at_end, count_lines(inp) or 1)     # G5
        else:
            Ch_var.output_win += inp
            if tag_name_tx:
                for seg, style in segments:
                    Ch_var.new_tags.append(
                        (self._ansi_budget.tag(tag_name_tx, style), len(seg))
                    )
            limit_ch_vars_output(Ch_var, PARAM_MAX_QSO_LEN, text_wrap.width())

    def _tag_call(self, conn, ch_var, my_call_str: str, my_call: str) -> str:
        """ call of the colour tag of this connection's own call; not a station call (e.g. a local link uplink on
            channel 0, CORE-53): the channel's last one ('NOCALL' at first), said once a minute as WARNING -
            before it was two ERROR lines on every received frame """
        call, known = pick_tag_call(self._all_tag_calls, my_call_str, my_call, getattr(ch_var, 'last_tag_name', ''))
        if not known and self._stations_changed():
            # GUI-285: the remote GUI built the tags on the factory copy (no station read yet) - the station's
            # colours came since: the tags again, then the call is known
            self.set_tags()
            call, known = pick_tag_call(self._all_tag_calls, my_call_str, my_call,
                                        getattr(ch_var, 'last_tag_name', ''))
        if known:
            ch_var.last_tag_name = call
        else:
            log_throttled(logger, logging.WARNING, ('qso_no_tag', getattr(conn, 'ch_index', None), my_call_str),
                          f"QSO: no colour tag for own call {my_call_str} (channel {getattr(conn, 'ch_index', '?')}),"
                          f" using {call}")
        return call

    def _stations_changed(self) -> bool:
        """ GUI-285: the stations of the config differ from those the tags were built for. GUI-315: without
        stations in the config (an operator's / viewer's remote GUI) the core is asked again, ASK_AGAIN_S at most """
        try:
            keys = mirror_of(self._gui_root).get_stat_CFG_keys()
        except (KeyError, ValueError, AttributeError) as e:   # no mirror / not readable: the tags stay
            logger.debug(f"QSO: station list not readable ({e})")
            return False
        if not keys:
            return time.monotonic() - getattr(self, '_colours_asked', 0.0) >= qso_colours.ASK_AGAIN_S
        return {str(k) for k in keys} != set(self._all_tag_calls)

    def _update_qso_rx(self, conn, data):
        txt_enc = 'UTF-8'
        if conn.user_db_ent:
            txt_enc = str(conn.user_db_ent.Encoding)
        my_call_str = str(conn.my_call_str)
        my_call = str(conn.my_call)
        Ch_var = self._gui_root.get_ch_var(ch_index=conn.ch_index)
        out = data.decode(txt_enc, 'ignore')
        segments = self._ansi_segments(conn, Ch_var, out)       # G8: also does tk_filter_bad_chars
        spoken = ''.join(seg for seg, _style in segments)       # text to speech: without time stamps
        if getattr(Ch_var, 'timestamp_opt', False):
            segments = self.stamper.apply_segments(conn.ch_index, segments)
        out = ''.join(seg for seg, _style in segments)

        # Write RX Date to Window/Channel Buffer
        # Ch_var.output_win += out
        tag_name_rx = 'RX-' + self._tag_call(conn, Ch_var, my_call_str, my_call)

        #print("RX " + tag_name_rx)
        if self._gui_root.channel_index == conn.ch_index:
            if Ch_var.t2speech:
                Ch_var.t2speech_buf += spoken.replace('\n', '')

            # Max wide
            eol = find_eol_in_str(out, default='\n')
            out = text_wrap.hard_wrap(out, eol)
            if any(style is not None for _seg, style in segments):     # plain text (also stamped): one insert
                segments = wrap_segments(segments, out, eol)
            else:
                segments = [(out, None)]

            was_at_end = self._scroller.at_end()
            self._qso_txt.configure(state="normal")

            # configuring a tag called start
            for seg, style in segments:
                ind = self._qso_txt.index('end-1c')
                self._qso_txt.insert('end', seg)
                ind2 = self._qso_txt.index('end-1c')
                if tag_name_rx:
                    self._qso_txt.tag_add(self._ansi_budget.tag(tag_name_rx, style), ind, ind2)
            if any(style is not None for _seg, style in segments):
                self._config_ansi_tags()

            # ==== Line Limit
            self._qso_line_limit()

            self._qso_txt.configure(state="disabled",
                                   exportselection=True
                                   )
            # active channel: the text lives in the widget (sync_output_win on switch/save)
            self._scroller.after_insert(was_at_end, count_lines(out) or 1)     # G5
        else:
            Ch_var.new_data_tr = True
            if Ch_var.t2speech:
                # TODO ?????????????????????????????????????????????
                Ch_var.t2speech_buf += '{} {} . {} . {}'.format(
                    self._getTabStr('channel'),
                    conn.ch_index,
                    conn.to_call_str,
                    spoken.replace('\n', '')
                )

            Ch_var.output_win += out
            if tag_name_rx:
                for seg, style in segments:
                    Ch_var.new_tags.append(
                        (self._ansi_budget.tag(tag_name_rx, style), len(seg))
                    )
            limit_ch_vars_output(Ch_var, PARAM_MAX_QSO_LEN, text_wrap.width())
        Ch_var.rx_beep_tr = True

    # ================================
    def sync_output_win(self, ch_vars):
        """The QSO text of the active channel lives in the widget. It is copied into its ChVars
        only when needed (channel switch, saving the channel vars), not after every RX/TX:
        that copy was O(n) per packet (up to PARAM_MAX_QSO_LEN lines)."""
        ch_vars.output_win = self._qso_txt.get('1.0', 'end-1c')

    # ================================
    def update_qso_Vars(self):
        #print(f"QSO-Frame ChID: {self._channel_index} - Main ChID: {self._gui_root.channel_index}")
        ch_vars = self._gui_root.get_ch_var(ch_index=self._gui_root.channel_index)

        #limit_ch_vars_output(ch_vars, PARAM_MAX_QSO_LEN)

        self._qso_txt.configure(state="normal")
        self._qso_txt.delete('1.0', tk.END)
        self._qso_txt.insert(tk.END, ch_vars.output_win)

        set_all_tags(self._qso_txt, ch_vars.output_win_tags)
        set_new_tags(self._qso_txt, ch_vars.new_tags)
        self._config_ansi_tags()                # G8
        # ==== Line Limit
        self._qso_line_limit()
        ch_vars.output_win = self._qso_txt.get('1.0', 'end-1c')

        self._qso_txt.configure(state="disabled")
        self._scroller.reset()                  # channel switch: at the end, no hint
        ch_vars.new_tags = []

    # ================================
    def sysMsg_to_qso_task(self, arg: tuple):
        data, ch_index = arg[0], arg[1]
        stamp = arg[2] if len(arg) > 2 and isinstance(arg[2], (int, float)) and arg[2] > 0 else None
        if not data or not ch_index:
            return
        data = data.replace('\r', '')
        data = f"\n    <{date_fmt.de_str(stamp)}>\n" + data + '\n'
        data = tk_filter_bad_chars(data)
        ch_vars = self._gui_root.get_ch_var(ch_index=ch_index)
        tag_name = 'SYS-MSG'
        # ch_vars.output_win += data
        if self._gui_root.channel_index == ch_index:

            was_at_end = self._scroller.at_end()
            self._qso_txt.configure(state="normal")

            ind = self._qso_txt.index('end-1c')       # not INSERT: that mark moves with a click
            self._qso_txt.insert('end', data)
            ind2 = self._qso_txt.index('end-1c')
            self._qso_txt.tag_add(tag_name, ind, ind2)

            # ==== Line Limit
            self._qso_line_limit()

            self._qso_txt.configure(state="disabled",
                                   exportselection=True
                                   )
            # active channel: the text lives in the widget (sync_output_win on switch/save)

            self._scroller.after_insert(was_at_end, count_lines(data) or 1)    # G5

        else:
            ch_vars.output_win += data
            ch_vars.new_tags.append(
                (tag_name, len(data))
            )
            limit_ch_vars_output(ch_vars, PARAM_MAX_QSO_LEN, text_wrap.width())
            ch_vars.new_data_tr = True
        ch_vars.rx_beep_tr = True
        self._gui_root.ch_status_update()

    # ================================
    def _PRPstatus_to_qso_task(self, data: str, ch_index, tag_name: str):
        if not data or ch_index < 1:
            return
        data = tk_filter_bad_chars(data)
        data += '\n'
        ch_vars = self._gui_root.get_ch_var(ch_index=ch_index)
        if self._gui_root.channel_index == ch_index:
            # Max wide
            eol = find_eol_in_str(data, default='\n')
            data = text_wrap.hard_wrap(data, eol)

            was_at_end = self._scroller.at_end()
            self._qso_txt.configure(state="normal")

            ind = self._qso_txt.index('end-1c')       # not INSERT: that mark moves with a click
            self._qso_txt.insert('end', data)
            ind2 = self._qso_txt.index('end-1c')
            self._qso_txt.tag_add(tag_name, ind, ind2)
            # ==== Line Limit (R70 PRIO 28: PRP status lines alone grew the text without one)
            self._qso_line_limit()
            self._qso_txt.configure(state="disabled",
                                   exportselection=True
                                   )
            self._scroller.after_insert(was_at_end, count_lines(data) or 1)    # G5
        else:
            ch_vars.output_win += data
            ch_vars.new_tags.append(
                (tag_name, len(data))
            )
            limit_ch_vars_output(ch_vars, PARAM_MAX_QSO_LEN, text_wrap.width())
            ch_vars.new_data_tr = True
        ch_vars.rx_beep_tr = True
        self._gui_root.ch_status_update()

    # ================================
    def see_end_qso_win(self):
        self._scroller.to_end()

    # ================================
    def get_qso_txt(self):
        return self._qso_txt

    # ================================
    def _qso_line_limit(self):
        # ==== Line Limit
        lines = int(self._qso_txt.index('end-1c').split('.')[0])
        if lines > PARAM_MAX_QSO_LEN + 1:
            self._scroller.cut_top(lines - PARAM_MAX_QSO_LEN - 1)     # same lines as before, view kept
