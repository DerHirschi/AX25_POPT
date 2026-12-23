import weakref
import tkinter as tk
from tkinter import ttk, TclError, Menu

from ax25.ax25_util.ax25monitor import monitor_frame_inp
from cfg.constant import FONT, PARAM_MAX_MON_LEN
from cfg.popt_config import POPT_CFG
from fnc.str_fnc import tk_filter_bad_chars, get_strTab
from gui.gui_classes.guiCL_autoscroll import AutoScroll
from gui.gui_classes.autoscroll_model import count_lines
from gui.guiToplevelBase import PoPTToplevel

DP_MAX_LINES = PARAM_MAX_MON_LEN    # lines per text widget (like the main monitor)
DP_MAX_BUF = 2000                   # frame pairs kept for redrawing after the tab was closed
# R46: frame pairs formatted per tick (0.25 s). A tab that was not shown collects up to GROUP_MON_MAX pairs in the
# port; formatting all of them at the tab switch froze the GUI - the rest follows in the next ticks
DP_CHUNK = 300
# With take() (port group D1-5) the port no longer keeps what the window has read: the frame pairs of a closed
# tab wait here (GUI side, per primary port) and come back when the monitor is opened again (KOORDINATION>GUI-67).
# Stored with a reference to the port object: a port created anew under the same number (reinit, new config)
# does not get the old port's frames (review R17).
_HISTORY: dict = {}         # port_id -> (port reference, frame pairs)


def _port_ref(port):
    try:
        return weakref.ref(port)
    except TypeError:
        return id(port)


def _same_port(ref, port) -> bool:
    if isinstance(ref, weakref.ref):
        return ref() is port
    return ref == id(port)


def keep_history(port, entries: list):
    _HISTORY[getattr(port, 'port_id', None)] = (_port_ref(port), list(entries))


def take_history(port) -> list:
    """ The kept frame pairs of this very port object (once); [] for a new port under the same number """
    ref, entries = _HISTORY.pop(getattr(port, 'port_id', None), (None, []))
    return list(entries) if ref is not None and _same_port(ref, port) else []


class DP_MonitorTab(ttk.Frame):
    def __init__(self, root_win, port):
        ttk.Frame.__init__(self, root_win)
        self.pack(fill=tk.BOTH, expand=True)
        self._text_size     = POPT_CFG.get_guiCFG_text_size()
        self._port          = port
        self._port_mon_buf  = []
        self._restore       = take_history(port) if self._takes() else []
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
                                      font=(FONT, self._text_size),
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
                                     font=(FONT, self._text_size),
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
        self._primPort_text.configure(font=(FONT, self._text_size), )
        self._secPort_text.configure(font=(FONT, self._text_size), )

    def decrease_textsize(self):
        self._text_size -= 1
        self._text_size = max(self._text_size, 3)
        self._primPort_text.configure(font=(FONT, self._text_size), )
        self._secPort_text.configure(font=(FONT, self._text_size), )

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
        if not self._port.check_dualPort():
            return []
        take = getattr(self._port, 'dualPort_monitor_take', None)
        if callable(take):      # port group D1-5: thread-safe, nothing lost between read and reset
            tmp = self._restore + list(take())
            self._restore = []
        else:                   # older port without the lock
            tmp = list(self._port.dualPort_monitor_buf)
            self._port.dualPort_monitor_buf = self._port.dualPort_monitor_buf[len(tmp):]
        self._port_mon_buf += tmp
        if len(self._port_mon_buf) > DP_MAX_BUF:
            del self._port_mon_buf[:-DP_MAX_BUF]
        return tmp

    def del_mon_buf(self):
        clear = getattr(self._port, 'dualPort_monitor_clear', None)
        if callable(clear):
            clear()
            self._restore = []
            _HISTORY.pop(getattr(self._port, 'port_id', None), None)
        else:
            self._port.dualPort_monitor_buf = []
        self._port_mon_buf = []
        self._pending = []
        self._primPort_text.configure(state='normal')
        self._primPort_text.delete('1.0', tk.END)
        self._primPort_text.configure(state='disabled')
        self._secPort_text.configure(state='normal')
        self._secPort_text.delete('1.0', tk.END)
        self._secPort_text.configure(state='disabled')

    def _init_text_fm_buf(self):
        if not self._port.check_dualPort():
            return
        # each pair takes at least one line: older pairs than the last DP_MAX_LINES would be cut at once anyway
        mon_buf = (self._pending + self._get_mon_buf())[-DP_MAX_LINES:]
        self._pending = mon_buf[DP_CHUNK:]
        mon_buf = mon_buf[:DP_CHUNK]
        prim_port_cfg = POPT_CFG.get_port_CFG_fm_id(self._port.dualPort_primaryPort.port_id)
        # prim_port_cfg = self._port.dualPort_primaryPort.port_cfg
        sec_port_cfg = POPT_CFG.get_port_CFG_fm_id(self._port.dualPort_secondaryPort.port_id)
        # sec_port_cfg = self._port.dualPort_secondaryPort.port_cfg
        scroll = False
        mon_conf = {
            "port_name": '',
            "distance" : False, # TODO
            "aprs_dec" : bool(self._aprs_dec_var.get()),
            "nr_dec"   : False, # TODO
            "hex_out"  : False, # TODO
            "decoding" : 'Auto',# TODO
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

    def _takes(self) -> bool:
        return callable(getattr(self._port, 'dualPort_monitor_take', None))

    def close_tab(self):
        if self._takes():       # never write the port's list from the GUI thread (D1-5): keep the history here
            keep_history(self._port, self._port_mon_buf[-DP_MAX_BUF:])
            return
        self._port.dualPort_monitor_buf = self._port_mon_buf + self._port.dualPort_monitor_buf

    def tab_tasker(self):
        self._init_text_fm_buf()


class DualPort_Monitor(PoPTToplevel):
    def __init__(self, root_win):
        self._popt_handler = root_win.get_PH_mainGUI()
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

        all_prim_Ports = self._popt_handler.port_manager.get_all_dualPorts_primary()
        i = 0
        for port_id in all_prim_Ports.keys():
            port = all_prim_Ports.get(port_id, None)
            if port:
                tab = DP_MonitorTab(self._tabControl_prim_ports, port, )
                self.tab_list[i] = tab
                port_lable_text = 'Port {}'.format(port.port_id)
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
