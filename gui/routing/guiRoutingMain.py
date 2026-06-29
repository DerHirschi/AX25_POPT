import tkinter as tk
from tkinter import ttk

from cfg.constant import COLOR_MAP
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab

from gui.routing.guiRoutingDashboard import DashboardFrame
from gui.routing.guiRoutingGraph import GraphFrame
from gui.routing.guiRoutingIP import IpArpFrame
from gui.routing.guiRoutingDebug import DebugFrame


class RoutingMain(tk.Toplevel):
    def __init__(self, root_win):
        tk.Toplevel.__init__(self, master=root_win.main_win)
        self._root_win = root_win
        self._popt_handler = root_win.get_PH_mainGUI()
        self._routing_engine = self._popt_handler.get_routing_engine()

        self.style_name = root_win.style_name
        fg, bg = COLOR_MAP.get(self.style_name, ('#000000', '#d9d9d9'))
        self._fg = fg
        self._bg = bg
        self._getTabStr = lambda sk: get_strTab(sk, POPT_CFG.get_guiCFG_language())

        self.title("Routing Monitor")
        win_w, win_h = 1000, 700
        self.geometry(f"{win_w}x{win_h}+{root_win.main_win.winfo_x()}+{root_win.main_win.winfo_y()}")
        self.protocol("WM_DELETE_WINDOW", self._destroy_win)
        self.resizable(True, True)

        root_win.toplevel_manager.routingTab_win = self

        self._frame_refs = {}
        self._build_ui()

    def _build_ui(self):
        main = ttk.Frame(self)
        main.pack(fill=tk.BOTH, expand=True)

        self._notebook = ttk.Notebook(main)
        self._notebook.pack(fill=tk.BOTH, expand=True, padx=5, pady=5)

        tab_config = [
            ('dashboard', self._getTabStr('dashboard'), DashboardFrame),
            ('graph', self._getTabStr('network_graph'), GraphFrame),
            ('ip_arp', 'IP / ARP', IpArpFrame),
            ('debug', self._getTabStr('debug'), DebugFrame),
        ]

        for key, label, frame_cls in tab_config:
            frame = frame_cls(self._notebook, self._routing_engine, self)
            self._notebook.add(frame, text=label.ljust(14))
            self._frame_refs[key] = frame

    def _get_frame_ref(self, key):
        return self._frame_refs.get(key)

    def _log_debug(self, msg):
        dbg = self._frame_refs.get('debug')
        if dbg and hasattr(dbg, '_log_debug'):
            dbg._log_debug(msg)

    def _refresh(self):
        if not self._routing_engine:
            return
        for key, frame in self._frame_refs.items():
            if hasattr(frame, 'tasker'):
                try:
                    frame.tasker()
                except Exception as ex:
                    logger.warning(f"RoutingMain tasker error in {key}: {ex}")

    def tasker(self):
        self._refresh()

    def close(self):
        self._destroy_win()

    def _destroy_win(self):
        if hasattr(self, '_frame_refs'):
            for key, frame in self._frame_refs.items():
                if hasattr(frame, 'destroy'):
                    try:
                        frame.destroy()
                    except Exception:
                        pass
        self._root_win.toplevel_manager.routingTab_win = None
        try:
            self.destroy()
        except Exception:
            pass
