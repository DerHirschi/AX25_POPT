from datetime import datetime
import logging
import tkinter as tk
from tkinter import ttk

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
import time

from cfg.constant import MON_BATCH_TO_PROCESS, MON_SYS_MSG_CLR_BG, MON_SYS_MSG_CLR_FG, PARAM_MAX_MON_LEN, \
    POPT_BANNER, VER
from cfg.popt_config import POPT_CFG
from gui.gui_classes.guiCL_autoscroll import AutoScroll
from gui.gui_classes.autoscroll_model import count_lines
from gui.guiMain.mon_color_model import CATEGORIES, tag_name
from gui.guiMain.mon_format import mon_conf_from, format_batch, port_tag_options, aprs_symbol_key, \
    PACSAT_TAG, pacsat_call_of
from gui.guiMain.frames.guiMain_MonFilterHost import FloatFilterHost
from fnc.str_fnc import get_strTab
from gui.guiMain.frames import text_font
from gui.guiMain.mon_history import SYS, MonHistory, frame_filter, replay_plan
from gui.guiMain.ui_access import mirror_of, snapshot

REDRAW_STEP_MS = 1          # PRIO 111: one chunk of a redraw per Tk round (after), the GUI stays responsive
REDRAW_KEEP = 10 ** 9       # while a redraw runs every drawn line stays (the next live batch cuts to the limit)



def _mon_conf_of(frame) -> dict:
    """ mon_conf from the decoder switches of the main window (Tk variables) """
    return mon_conf_from(distance=frame._mon_dec_dist_var.get(),
                         aprs_dec=frame._mon_dec_aprs_var.get(),
                         nr_dec=frame._mon_dec_nr_var.get(),
                         prp_dec=frame._mon_prp_dec_var.get(),
                         hex_out=frame._mon_dec_hex_var.get(),
                         decoding=frame._setting_mon_encoding.get(),
                         own_loc=mirror_of(frame._gui_root).get_guiCFG_locator())


def open_pacsat_line(gui_root, call: str):
    """ N182 point 3 (B-0569): the FT manager on its PACSAT tab, the entry of this source call marked (DEV-FileTransfer
        gui.ft.guiFT_Manager.open_pacsat). Without that tab (an FT manager before it) nothing, logged """
    try:
        from gui.ft.guiFT_Manager import open_pacsat
    except ImportError:
        log_throttled(logger, logging.INFO, 'mon_pacsat_open',
                      'Monitor: PACSAT line - the FT manager has no PACSAT tab')
        return None
    win = open_pacsat(gui_root, entry=call)
    if win is None:
        log_throttled(logger, logging.INFO, 'mon_pacsat_open', 'Monitor: PACSAT line - the FT manager did not open')
    return win


def insert_aprs_symbols(mon, mon_batch, symbol_at, end_idx):
    """ GUI-103 point 6: the APRS symbol of an APRS frame, same images as MH and map (DEV-APRS b992367b).
    R69 (user wish): in the SYMBOL line of the APRS block (symbol_at from format_batch), no longer in front of the
    frame header; a frame without that line gets no image. Inserted from the last frame backwards: an image takes
    one index and would shift the next.
    Cut with its line by the line limit. Switch: Monitor tab 'Symbols' (default on, needs APRS decoding). """
    sym_var = getattr(mon, '_mon_aprs_sym_var', None)
    if sym_var is None or not sym_var.get() or not mon._mon_dec_aprs_var.get():
        return
    icons = getattr(mon._gui_root, 'guiIcon', None)
    try:
        tab = icons.get_aprs_icon_tab_16() if icons is not None else None
    except Exception:      # noqa: BLE001 - no icons: no symbols, the text stays
        tab = None
    if not tab:
        return
    for frame, at in reversed(list(zip(mon_batch, symbol_at))):
        if at is None:
            continue
        img = tab.get(aprs_symbol_key(frame))
        if img is not None:
            mon.mon_txt.image_create(f"{end_idx} + {at}c", image=img, padx=1)


def _history_of(mon):
    """ the main window's monitor history (PRIO 111), None without (stand-ins, station monitors) """
    hist = getattr(getattr(mon, '_gui_root', None), 'mon_history', None)
    return hist if isinstance(hist, MonHistory) else None


def cut_to_limit(mon, keep_lines: int = 0):
    """ the monitor text at most PARAM_MAX_MON_LEN lines (keep_lines: a resumed monitor pause keeps all of its
        lines); mon: the monitor frame (mon_txt, _scroller) """
    cut_len = int(mon.mon_txt.index('end-1c').split('.')[0]) - max(PARAM_MAX_MON_LEN, keep_lines + 1) + 1
    if cut_len > 1:
        mon._scroller.cut_top(cut_len - 1)     # lines 1 .. cut_len-1, view kept for a reader


def set_port_tags(mon, port_id: int):
    """ the colours of a port's frames (tags tx<n> / rx<n>) from the port's configuration in the mirror """
    tx_opts, rx_opts = port_tag_options(mirror_of(mon._gui_root).get_port_CFG_fm_id(port_id))
    mon.mon_txt.tag_config(f"tx{port_id}", **tx_opts)
    mon.mon_txt.tag_config(f"rx{port_id}", **rx_opts)


def new_port_tag(mon, tag: str) -> bool:
    """ a frame of a port without its tags yet (the snapshot 'ports' was empty or had not the port when set_tags
        ran - a port the core opened later): its colours now, before the frame is drawn. Category tags and others
        are not made here (R63, 2.127.80 user report) """
    if tag[:2] not in ('tx', 'rx') or not tag[2:].isdigit():
        return False
    set_port_tags(mon, int(tag[2:]))
    set_category = getattr(mon, 'set_category_tags', None)
    if callable(set_category):
        set_category()                  # the categories stay on top of the new port colours
    return True


class MonitorFrame(ttk.Frame):
    def __init__(self, gui_root_cl, parent):
        super().__init__(parent)
        # self.pack(side='bottom', fill='both', expand=True)
        # ================================
        self._gui_root     = gui_root_cl
        # ================================
        self._text_size    = gui_root_cl.text_size
        # ================================
        self._getTabStr    = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())
        # ================================
        # GUI Vars
        self._mon_scroll_var        = gui_root_cl.mon_scroll_var
        self._mon_dec_dist_var      = gui_root_cl.mon_dec_dist_var
        self._mon_dec_aprs_var      = gui_root_cl.mon_dec_aprs_var
        self._mon_aprs_sym_var      = getattr(gui_root_cl, 'mon_aprs_sym_var', None)
        self._mon_dec_nr_var        = gui_root_cl.mon_dec_nr_var
        self._mon_dec_hex_var       = gui_root_cl.mon_dec_hex_var
        self._mon_prp_dec_var       = gui_root_cl.mon_prp_dec_var
        self._setting_mon_encoding  = gui_root_cl.setting_mon_encoding
        # ================================
        self._redraw = None         # PRIO 111: the redraw running ({'gen', 'plan', 'i', 'tail', ...}), else None
        self._redraw_gen = 0
        self.redraw_stats = {}      # of the last redraw: chunks, frames, max_ms, total_ms (measured per chunk)
        # ================================
        self._init_frame()
        self.set_tags()

    # ================================
    def _init_frame(self):
        self.mon_txt = tk.Text(self,
                          background=MON_SYS_MSG_CLR_BG,
                          foreground=MON_SYS_MSG_CLR_FG,
                          font=(text_font.resolve(self), self._text_size),
                          height=30,
                          width=5,
                          bd=0,
                          borderwidth=0,
                          # state="disabled",
                          relief="flat",  # Flache Optik für ttk-ähnliches Aussehen
                          highlightthickness=0,
                          )
        mon_scrollbar = ttk.Scrollbar(
            self,
            orient='vertical',
            command=self.mon_txt.yview
        )
        self.mon_txt.pack(side='left', fill='both', expand=True)
        mon_scrollbar.pack(side='left', fill='y', expand=False)
        # PRIO 184 (rest a): without line wrap a horizontal scroll bar for the content, under the text
        self._mon_xbar = ttk.Scrollbar(self, orient='horizontal', command=self.mon_txt.xview)
        self.mon_txt.config(xscrollcommand=self._mon_xbar.set)
        # GUI-71 quick filter, placed by a host (GUI-79: variant B, floating over the text; never resizes it)
        self.filter_host = FloatFilterHost(self, self.mon_txt, self._gui_root)
        self.filter_bar = self.filter_host.bar
        # G5: follow while the end is visible; "Auto scrolling" (mon_scroll_var) = always jump to the end
        self._scroller = AutoScroll([self.mon_txt], always=self._mon_scroll_var.get,
                                    hint_text=lambda n: self._getTabStr('asc_new_lines').format(n))

        def yscroll(first, last):
            mon_scrollbar.set(first, last)
            self._scroller.on_yview(first, last)
        self.mon_txt.config(yscrollcommand=yscroll)
        # N182 point 3 (B-0569): a double click on a PACSAT line opens the FT manager on its PACSAT tab
        self.mon_txt.bind('<Double-Button-1>', self._on_double_click, add='+')

    def set_wrap(self, on: bool):
        """ PRIO 184 (rest a, gui/guiMain/frames/text_wrap): on = wrap at the window width (as before), off = no
        wrap and the horizontal scroll bar under the text """
        self.mon_txt.configure(wrap='char' if on else 'none')
        if on:
            self._mon_xbar.pack_forget()
        elif not self._mon_xbar.winfo_manager():
            self._mon_xbar.pack(side='bottom', fill='x', before=self.mon_txt)

    def _on_double_click(self, event):
        try:
            call = pacsat_call_of(self.mon_txt.tag_names(self.mon_txt.index(f'@{event.x},{event.y}')))
        except tk.TclError:
            return None
        if not call:
            return None             # any other line: the usual word selection
        open_pacsat_line(self._gui_root, call)
        return 'break'

    def set_tags(self):
        self.mon_txt.configure(state="normal")
        # ==========================
        # Monitor Tags
        # S2: the port ids from the snapshot ports (int or str keys)
        for port_id in sorted(int(k) for k in (snapshot(self._gui_root, 'ports') or {})):
            set_port_tags(self, port_id)
        self.mon_txt.tag_config("sys-msg", foreground=MON_SYS_MSG_CLR_FG,
                                background=MON_SYS_MSG_CLR_BG)
        self.set_category_tags()
        self.mon_txt.configure(state="disabled")
        self.mon_txt.tag_raise(tk.SEL)

    def set_category_tags(self):
        """G6b: foreground per category on top of the port colours; switched-off categories get no colour."""
        colors = getattr(self._gui_root, 'mon_colors', None)
        for cat in CATEGORIES:
            ent = colors.cfg[cat] if colors is not None else {'on': False}
            self.mon_txt.tag_config(tag_name(cat), foreground=ent['fg'] if ent['on'] else '')
            self.mon_txt.tag_raise(tag_name(cat))
        self.mon_txt.tag_raise(tk.SEL)
    # ================================
    def monitor_start_msg(self):
        ban = POPT_BANNER.format(VER)
        tmp = ban.split('\r')
        for el in tmp:
            self.sysMsg_to_monitor_task(el)
        self.sysMsg_to_monitor_task('Python Other Packet Terminal ' + VER)
        for stat in mirror_of(self._gui_root).get_stat_CFG_keys():
            self.sysMsg_to_monitor_task(self._getTabStr('mon_start_msg1').format(stat))
        # S2 (GUI-177): the ports from the snapshot 'ports' (built by set_gui: called after it)
        ports = snapshot(self._gui_root, 'ports') or {}
        for port_k in sorted(int(k) for k in ports):
            row = ports.get(port_k, ports.get(str(port_k))) or {}
            msg = self._getTabStr('mon_start_msg2')
            if row.get('running'):
                msg = self._getTabStr('mon_start_msg3')
            elif row.get('device_state') == 'reconnecting':
                # U2c (DEV-TNC, review CORE>TNC-5 K2): device not there yet, the port keeps connecting
                msg = self._getTabStr('t2e_dev_state_reconnecting').format(int(row.get('device_retries') or 0) + 1)
            port_cfg = mirror_of(self._gui_root).get_port_CFG_fm_id(port_k)
            self.sysMsg_to_monitor_task('Info: Port {}: {} - {} {}'
                                   .format(port_k,
                                           port_cfg.get('parm_PortName', ''),
                                           port_cfg.get('parm_PortTyp', ''),
                                           msg
                                           ))
            self.sysMsg_to_monitor_task('Info: Port {}: Parameter: {} | {}'
                                   .format(port_k,
                                           port_cfg.get('parm_PortParm', ('', 0))[0],
                                           port_cfg.get('parm_PortParm', ('', 0))[1],
                                           ))

    # ================================
    def sysMsg_to_monitor_task(self, var: str):
        # var += bytes.fromhex('15').decode('UTF-8')+'\n'
        """ Called from AX25Conn """
        ins = 'SYS {0}: *** {1}\n'.format(datetime.now().strftime('%H:%M:%S'), var)
        hist = _history_of(self)
        if hist is not None:
            hist.add_sys(ins)               # PRIO 111: a redraw puts it back at its place
        running = getattr(self, '_redraw', None)
        if running is not None:
            running['tail'].append((SYS, ins))      # after the redraw, in its order
            return
        MonitorFrame._insert_sys(self, ins)

    def _insert_sys(self, ins: str):
        was_at_end = self._scroller.at_end()
        self.mon_txt.configure(state="normal")
        # always at the end: the INSERT mark moves with a click into the monitor
        ind = self.mon_txt.index('end-1c')
        self.mon_txt.insert(tk.END, ins)
        ind2 = self.mon_txt.index('end-1c')
        self.mon_txt.tag_add("sys-msg", ind, ind2)
        # R46: the line limit here too - with no frames from the core (AXIP/telnet only, a dead TNC) only system
        # messages came in and the monitor grew for days
        cut_to_limit(self)
        self.mon_txt.configure(state="disabled")
        self._scroller.after_insert(was_at_end, 1)

    def mon_conf(self) -> dict:
        """ the decoder switches of the monitor (also for the station monitor windows, PRIO 65 D4) """
        return _mon_conf_of(self)

    def count_mon_lines(self, mon_batch: list) -> int:
        """ lines these frames take in the text monitor (monitor pause, gui/guiMain/mon_freeze.py) """
        return count_lines(format_batch(mon_batch, _mon_conf_of(self), None)[0]) if mon_batch else 0

    def monitor_resume_task(self, mark):
        """ monitor pause ended (PRIO 111): the frames since its mark from the history, filtered as now, drawn
        after the paused view in chunks; every line stays, also past the line limit. System lines of the pause
        were shown already """
        return MonitorFrame.redraw_history(self, since=mark, clear=False, sys_lines=False, newest=None)

    # ================================ PRIO 111: the monitor drawn again from the history
    def redraw_history(self, since=None, until=None, clear=True, hint=False, sys_lines=True,
                       newest=PARAM_MAX_MON_LEN) -> bool:
        """ draw the history (entries since/until a mark) again with the port switches, filter and decoder
        switches as they are now - one chunk per Tk round; a new call ends a redraw still running (generation).
        hint: a first line says how many frames of the history are shown; newest: at most that many entries (the
        text keeps no more lines), None: all (a resumed pause). False without a history """
        hist = _history_of(self)
        if hist is None:
            return False
        entries = hist.entries(until)
        if since is not None:
            entries = entries[max(0, int(since) - hist.dropped):]
        if not sys_lines:
            entries = [e for e in entries if SYS not in e]
        keep = frame_filter(getattr(self._gui_root, 'mon_port_on_vars', {}), getattr(self._gui_root, 'mon_filter',
                                                                                       None))
        plan, shown, seen = replay_plan(entries, keep, len(entries) if newest is None else newest,
                                        MON_BATCH_TO_PROCESS)
        # live entries of a redraw ended now: the frames are in the history (this plan has them); system lines
        # too, unless they are left out here
        tail = self._redraw['tail'] if self._redraw is not None else []
        tail = [part for part in tail if part[0] == SYS and not (clear or sys_lines)]
        self._redraw_gen += 1
        if clear:
            self.mon_txt.configure(state='normal')
            self.mon_txt.delete('1.0', tk.END)
            self.mon_txt.configure(state='disabled')
            if hint and seen:               # nothing in the history yet (start): no line
                text = self._getTabStr('mon_hist_redrawn').format(shown, seen)
                if hist.dropped:
                    text += ' ' + self._getTabStr('mon_hist_older_gone')
                self._insert_sys('SYS {0}: *** {1}\n'.format(datetime.now().strftime('%H:%M:%S'), text))
        self._redraw = {'gen': self._redraw_gen, 'plan': plan, 'i': 0, 'tail': tail, 'chunks': 0, 'frames': 0,
                        'max_ms': 0.0, 'total_ms': 0.0}
        self._schedule_redraw()
        return True

    def _schedule_redraw(self):
        gen = self._redraw_gen
        try:
            self.after(REDRAW_STEP_MS, lambda: self._redraw_step(gen))
        except (tk.TclError, RuntimeError):
            self._redraw = None             # the window is going: nothing more to draw

    def _redraw_step(self, gen):
        st = self._redraw
        if st is None or st['gen'] != gen:
            return                          # ended by a newer redraw
        if st['i'] < len(st['plan']):
            kind, part = st['plan'][st['i']]
            st['i'] += 1
            t0 = time.monotonic()
            if kind == SYS:
                self._insert_sys(part)
            else:
                self._draw_batch(part, REDRAW_KEEP)
                st['frames'] += len(part)
            ms = (time.monotonic() - t0) * 1000.0
            st['chunks'] += 1
            st['total_ms'] += ms
            st['max_ms'] = max(st['max_ms'], ms)
            self._schedule_redraw()
            return
        self._redraw = None
        self.redraw_stats = {k: st[k] for k in ('chunks', 'frames', 'max_ms', 'total_ms')}
        logger.debug(f"Monitor: history drawn again: {st['frames']} frames in {st['chunks']} chunks, "
                     f"max {st['max_ms']:.1f} ms a chunk, {st['total_ms']:.0f} ms in all")
        for kind, part in st['tail']:      # what came meanwhile, in its order
            if kind == SYS:
                self._insert_sys(part)
            else:
                self._draw_batch(part, 0)

    @property
    def redrawing(self) -> bool:
        return self._redraw is not None

    def monitor_q_task(self, mon_batch: list, keep_lines: int = 0):
        running = getattr(self, '_redraw', None)
        if running is not None:
            running['tail'].append(('frames', list(mon_batch)))     # PRIO 111: after the redraw
            return True
        return MonitorFrame._draw_batch(self, mon_batch, keep_lines)

    def _draw_batch(self, mon_batch: list, keep_lines: int = 0):
        self.mon_txt.configure(state="normal")
        mon_txt_tags = set(self.mon_txt.tag_names(None))  # Cache Tags

        was_at_end = self._scroller.at_end()     # G5: before the insert
        colors = getattr(self._gui_root, 'mon_colors', None)       # G6b
        colors = colors if colors is not None and colors.active else None
        end_idx = self.mon_txt.index('end-1c')  # Cache Index
        # PRIO 65 D4: text and tags Tk-free (gui/guiMain/mon_format.py), shared with the station monitor
        symbol_at = []
        full_text, spans = format_batch(mon_batch, _mon_conf_of(self), colors, symbol_at, pacsat=True)
        tags_to_add = [(tag, f"{end_idx} + {start}c", f"{end_idx} + {end}c") for tag, start, end in spans]

        # Batch-Insert
        self.mon_txt.insert(tk.END, full_text)

        # Batch-Tags
        for tag, start, end in tags_to_add:
            if tag not in mon_txt_tags and new_port_tag(self, tag):
                mon_txt_tags.add(f"tx{tag[2:]}")
                mon_txt_tags.add(f"rx{tag[2:]}")
            if tag in mon_txt_tags or tag.startswith(PACSAT_TAG):      # PACSAT marks need no colour
                self.mon_txt.tag_add(tag, start, end)
        insert_aprs_symbols(self, mon_batch, symbol_at, end_idx)

        # Periodisches Cleanup (statt pro Task)
        # keep_lines: a resumed monitor pause keeps all its lines (user 22.12., GUI-103: never dropped)
        cut_to_limit(self, keep_lines)

        # Autoscroll (G5)
        self._scroller.after_insert(was_at_end, count_lines(full_text))

        self.mon_txt.configure(state="disabled", exportselection=True)
        return True

    # ================================
    def _see_end_mon_win(self):
        self._scroller.to_end()
    # ===================================
    def get_mon_txt(self):
        return self.mon_txt