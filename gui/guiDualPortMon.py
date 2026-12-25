import logging
import tkinter as tk
from tkinter import ttk, TclError, Menu

from ax25.ax25_util.ax25monitor import monitor_frame_inp
from cfg.constant import PARAM_MAX_MON_LEN
from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from gui.guiMain.ui_access import mirror_of
from core.ui_port.dualport import decode_side
from fnc.str_fnc import tk_filter_bad_chars, get_strTab
from gui.gui_classes.guiCL_autoscroll import AutoScroll
from gui.gui_classes.autoscroll_model import count_lines
from gui.guiToplevelBase import PoPTToplevel
from gui import fonts

DP_MAX_LINES = PARAM_MAX_MON_LEN    # lines per text widget (like the main monitor)
# R46: frame pairs formatted per tick (0.25 s). A tab that was not shown collects up to GROUP_MON_MAX pairs in the
# port; formatting all of them at the tab switch froze the GUI - the rest follows in the next ticks
DP_CHUNK = 300
DP_READ_PAGES = 4                   # pages of the stream query read per tick (500 pairs each, 'more')
# Fern-GUI S2 (Auftrag 3): the frame pairs come from the core's ring with a sequence number (stream query
# 'dualport_monitor', sketch §3.5). The window only remembers how far it has read: a closed and opened monitor reads
# the ring from the start (since=0) - what the window history (KOORDINATION>GUI-67) did before - and two
# user interfaces see the same pairs (no take() that empties the port for the other one).


def _side(side) -> dict:
    """ one side of a pair as the window draws it: {} or {'tx', 'ax25frame': frame conf} """
    if not side:
        return {}
    conf = decode_side(side)
    return {'tx': bool(side.get('tx', False)), 'ax25frame': conf} if conf else {}


class DP_MonitorTab(ttk.Frame):
    def __init__(self, root_win, ui_client, group: dict, cfg_owner=None):
        """ group: a row of the query 'port_groups' {'primary': port id, 'secondary': port id}; cfg_owner: the main
        window (its config mirror, S2) """
        ttk.Frame.__init__(self, root_win)
        self.pack(fill=tk.BOTH, expand=True)
        self._text_size     = POPT_CFG.get_guiCFG_text_size()
        self._ui            = ui_client
        self._cfg_owner     = cfg_owner
        self.port_id        = int(group.get('primary'))
        self._sec_port_id   = group.get('secondary')
        self._since         = 0         # sequence number read up to (ring of the core)
        self._pending       = []        # pairs read but not drawn yet (DP_CHUNK per tick), oldest first
        #################################################
        upper_frame = ttk.Frame(self, height=15)
        upper_frame.pack(side=tk.TOP, fill=tk.X, expand=False)
        self._autoscroll_var = tk.BooleanVar(self, value=True)
        self._aprs_dec_var = tk.BooleanVar(self, value=False)
        autoscroll_ent = ttk.Checkbutton(upper_frame, text='Autoscroll', variable=self._autoscroll_var)
        autoscroll_ent.pack(side=tk.LEFT)
        aprs_ent = ttk.Checkbutton(upper_frame, text='APRS-Decoding', variable=self._aprs_dec_var)
        aprs_ent.pack(side=tk.LEFT)
        ##################
        # Port
        mon_frame = ttk.Frame(self)
        mon_frame.pack(fill=tk.BOTH, expand=True, padx=5, pady=5)

        pw_pn = ttk.PanedWindow(mon_frame, orient=tk.HORIZONTAL)
        frame_l = ttk.Frame(pw_pn)
        frame_r = ttk.Frame(pw_pn)
        pw_pn.add(frame_l, weight=1)
        pw_pn.add(frame_r, weight=1)
        pw_pn.pack(fill=tk.BOTH, expand=True)
        self._scroll_l = ttk.Scrollbar(frame_l, command=self.sync_scroll)
        self._primPort_text = tk.Text(frame_l,
                                      font=fonts.mono(self, self._text_size),
                                      bd=0,
                                      height=3,
                                      width=10,
                                      borderwidth=0,
                                      background='black',
                                      foreground='white',
                                      state="normal",
                                      highlightthickness=0,
                                      # wrap=tk.NONE,
                                      yscrollcommand=self._scroll_prim
                                      )
        self._primPort_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self._scroll_l.pack(side=tk.LEFT, fill=tk.Y)

        self._scroll_r = ttk.Scrollbar(frame_r, command=self.sync_scroll)
        self._secPort_text = tk.Text(frame_r,
                                     font=fonts.mono(self, self._text_size),
                                     bd=0,
                                     height=3,
                                     width=10,
                                     borderwidth=0,
                                     background='#000068',
                                     foreground='white',
                                     state="normal",
                                     highlightthickness=0,
                                     # wrap = tk.NONE,
                                     yscrollcommand=self._scroll_sec
                                     )
        self._secPort_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self._scroll_r.pack(side=tk.LEFT, fill=tk.Y)

        # G5: follow while the end is visible; "Autoscroll" = always jump to the end (both sides together)
        self._scroller = AutoScroll([self._primPort_text, self._secPort_text], always=self._autoscroll_var.get,
                                    hint_text=lambda n: get_strTab('asc_new_lines',
                                                                   POPT_CFG.get_guiCFG_language()).format(n),
                                    hint_parent=mon_frame)
        self._set_tags()
        self._init_text_fm_buf()
        self._scroller.to_end()

    def increase_textsize(self):
        self._text_size += 1
        self._text_size = max(self._text_size, 3)
        self._primPort_text.configure(font=fonts.mono(self, self._text_size), )
        self._secPort_text.configure(font=fonts.mono(self, self._text_size), )

    def decrease_textsize(self):
        self._text_size -= 1
        self._text_size = max(self._text_size, 3)
        self._primPort_text.configure(font=fonts.mono(self, self._text_size), )
        self._secPort_text.configure(font=fonts.mono(self, self._text_size), )

    def sync_scroll(self, *args):
        """ https://stackoverflow.com/questions/74635102/tkinter-how-can-i-sync-two-scrollbars-with-two-text-widgets-to-mirrow-each-o """
        self._primPort_text.yview(*args)
        self._secPort_text.yview(*args)
        # self._secPort_text.yview_moveto(self._primPort_text.yview()[0])

    def _scroll_sec(self, *args):
        self._scroll_r.set(*args)
        self._scroll_l.set(*args)
        if hasattr(self, '_scroller'):
            self._scroller.on_yview(*args)
        self._primPort_text.yview_moveto(self._secPort_text.yview()[0])

    def _scroll_prim(self, *args):
        self._scroll_r.set(*args)
        self._scroll_l.set(*args)
        if hasattr(self, '_scroller'):
            self._scroller.on_yview(*args)
        self._secPort_text.yview_moveto(self._primPort_text.yview()[0])

    def _get_mon_buf(self):
        """ the frame pairs since the last read: stream query 'dualport_monitor' (oldest first). A side comes in
        the compact form {tx, raw (hex), time, mod} or None; decode_side gives the formatter its frame conf back.
        'more': the answer was cut (DP_READ_PAGES pages per tick at most, the rest next tick) """
        out = []
        for _page in range(DP_READ_PAGES):
            try:
                ans = self._ui.query('dualport_monitor', port_id=self.port_id, since=self._since) or {}
            except Exception as ex:
                log_throttled(logger, logging.WARNING, ('dp_mon_read', self.port_id),
                              f"Port group monitor {self.port_id}: not read ({ex})")
                break
            self._since = int(ans.get('seq', self._since) or self._since)
            out += [[_side(side) for side in pair] for pair in (ans.get('entries') or ())]
            if not ans.get('more'):
                break
        return out

    def del_mon_buf(self):
        """ 'Delete' as before: the core empties the port group's ring (command), the window its texts """
        try:
            self._ui.call('portgroup.monitor_clear', port_id=self.port_id)
        except Exception as ex:
            logger.warning(f"Port group monitor {self.port_id}: not cleared ({ex})")
        self._pending = []
        self._primPort_text.configure(state='normal')
        self._primPort_text.delete('1.0', tk.END)
        self._primPort_text.configure(state='disabled')
        self._secPort_text.configure(state='normal')
        self._secPort_text.delete('1.0', tk.END)
        self._secPort_text.configure(state='disabled')

    def _init_text_fm_buf(self):
        # each pair takes at least one line: older pairs than the last DP_MAX_LINES would be cut at once anyway
        mon_buf = (self._pending + self._get_mon_buf())[-DP_MAX_LINES:]
        self._pending = mon_buf[DP_CHUNK:]
        mon_buf = mon_buf[:DP_CHUNK]
        cfg = mirror_of(self._cfg_owner)
        prim_port_cfg = cfg.get_port_CFG_fm_id(self.port_id) or {}
        sec_port_cfg = (cfg.get_port_CFG_fm_id(self._sec_port_id) if self._sec_port_id is not None else {}) or {}
        scroll = False
        mon_conf = {
            "port_name": '',
            "distance" : False, # TODO
            "aprs_dec" : bool(self._aprs_dec_var.get()),
            "nr_dec"   : False, # TODO
            "hex_out"  : False, # TODO
            "decoding" : 'Auto',# TODO
            "own_loc"  : cfg.get_guiCFG_locator(),
        }
        was_at_end = self._scroller.at_end()        # G5: before the insert
        new_lines = 0
        if mon_buf:
            self._primPort_text.configure(state='normal')
            self._secPort_text.configure(state='normal')
        for data in mon_buf:
            prim_frame = data[0].get('ax25frame', {})
            sec_frame  = data[1].get('ax25frame', {})
            prim_data = ''
            sec_data = ''
            prim_ind1 = self._primPort_text.index('end-1c')
            sec_ind1 = self._secPort_text.index('end-1c')

            if prim_frame or sec_frame:
                if prim_frame and sec_frame:
                    mon_conf['port_name'] = prim_port_cfg.get('parm_PortName', '')
                    prim_data = monitor_frame_inp(prim_frame, mon_conf)
                    mon_conf['port_name'] = sec_port_cfg.get('parm_PortName', '')
                    sec_data  = monitor_frame_inp(sec_frame, mon_conf)

                elif prim_frame:
                    mon_conf['port_name'] = prim_port_cfg.get('parm_PortName', '')
                    prim_data = monitor_frame_inp(prim_frame, mon_conf)
                    sec_data = ''
                    for line in prim_data.split('\n'):
                        sec_data += ' ' * len(line) + '\n'
                    sec_data = sec_data[:-1]
                else:
                    mon_conf['port_name'] = sec_port_cfg.get('parm_PortName', '')
                    sec_data = monitor_frame_inp(sec_frame, mon_conf)

                    prim_data = ''
                    for line in sec_data.split('\n'):
                        prim_data += ' ' * len(line) + '\n'
                    prim_data = prim_data[:-1]
                scroll = True

            prim_data = tk_filter_bad_chars(prim_data)
            sec_data = tk_filter_bad_chars(sec_data)
            self._primPort_text.insert(tk.END, prim_data)
            self._secPort_text.insert(tk.END, sec_data)
            new_lines += count_lines(prim_data)
            prim_ind2 = self._primPort_text.index('end-1c')
            sec_ind2 = self._secPort_text.index('end-1c')
            if data[0].get('tx', False) or data[1].get('tx', False):
                self._primPort_text.tag_add('TX', prim_ind1, prim_ind2)
                self._secPort_text.tag_add('TX', sec_ind1, sec_ind2)

        if mon_buf:
            # both sides end with the newest frame and have the same line count: cut both by the same lines
            self._scroller.cut_top(int(self._primPort_text.index('end-1c').split('.')[0]) - DP_MAX_LINES)
            for text in (self._primPort_text, self._secPort_text):
                self._limit_lines(text)             # safety net if the sides ever differ
                text.configure(state='disabled')
            if scroll:
                self._scroller.after_insert(was_at_end, new_lines or 1)

    @staticmethod
    def _limit_lines(text):
        """Keep the last DP_MAX_LINES lines (both sides end with the newest frame, so they stay aligned)."""
        cut = int(text.index('end-1c').split('.')[0]) - DP_MAX_LINES
        if cut > 0:
            text.delete('1.0', f'{cut + 1}.0')

    def _set_tags(self):
        self._primPort_text.tag_config('TX',
                                       foreground='#90fca2',
                                       background='#000000',
                                       selectbackground='#90fca2',
                                       selectforeground='#000000',
                                       )
        self._secPort_text.tag_config('TX',
                                      foreground='#90fca2',
                                      background='#000068',
                                      selectbackground='#90fca2',
                                      selectforeground='#000068',
                                      )

    def close_tab(self):
        """ nothing to hand back: the pairs stay in the core's ring (Fern-GUI S2) """
        return

    def tab_tasker(self):
        self._init_text_fm_buf()


class DualPort_Monitor(PoPTToplevel):
    def __init__(self, root_win):
        self._ui = root_win.get_ui_client()        # Fern-GUI S2: the core only through the facade
        # R34: title 'Port group monitor' like the menu entry (mb_pg_monitor, all languages)
        super().__init__(root_win, title=get_strTab('mb_pg_monitor', POPT_CFG.get_guiCFG_language()),
                         size=(1250, 700), offset=(0, 0),
                         manager_attr='dualPortMon_win')
        self.text_size  = root_win.text_size
        #################################################
        tab_frame = ttk.Frame(self)
        tab_frame.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
        self._tabControl_prim_ports = ttk.Notebook(
            tab_frame,
            padding=5,
        )
        self._tabControl_prim_ports.pack(side=tk.TOP, fill=tk.BOTH, expand=True, )
        self.tab_list: {int: DP_MonitorTab} = {}

        try:
            groups = dict(self._ui.query('port_groups') or {})
        except Exception as ex:
            logger.warning(f"Port group monitor: port groups not read ({ex})")
            groups = {}
        i = 0
        for port_id in sorted(groups):
            group = groups.get(port_id)
            if group:
                tab = DP_MonitorTab(self._tabControl_prim_ports, self._ui, group, cfg_owner=self._root_win)
                self.tab_list[i] = tab
                port_lable_text = 'Port {}'.format(tab.port_id)
                self._tabControl_prim_ports.add(tab, text=port_lable_text)
                i += 1

        self._init_menubar()
        self.bind('<Control-plus>',  lambda event: self._increase_textsize())
        self.bind('<Control-minus>', lambda event: self._decrease_textsize())

    def _init_menubar(self):
        menubar = Menu(self, tearoff=False)
        self.config(menu=menubar)
        MenuVerb = Menu(menubar, tearoff=False)
        MenuVerb.add_command(label=self._getTabStr('delete'), command=self._del_monitor_buf)
        menubar.add_cascade(label='Monitor', menu=MenuVerb, underline=0)

    def _del_monitor_buf(self):
        for k in self.tab_list.keys():
            self.tab_list[k].del_mon_buf()

    def _increase_textsize(self):
        for k in self.tab_list.keys():
            self.tab_list[k].increase_textsize()

    def _decrease_textsize(self):
        for k in self.tab_list.keys():
            self.tab_list[k].decrease_textsize()

    def dB_mon_tasker(self):
        try:
            ind = self._tabControl_prim_ports.index(self._tabControl_prim_ports.select())
        except TclError:
            return False
        else:
            if ind in self.tab_list.keys():
                self.tab_list[ind].tab_tasker()
                return True
        return False


    def destroy_win(self):
        """Hand the shown frames back to the port buffers, then deregister and destroy."""
        tabs = getattr(self, 'tab_list', {})      # not built yet if __init__ failed
        for k in tabs.keys():
            tabs[k].close_tab()
        super().destroy_win()

    def _close(self):           # old close name, kept as alias (CLOSE_METHODS)
        self.destroy_win()
