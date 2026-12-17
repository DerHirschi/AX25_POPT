"""
Routing window (menu Tools > NetRom/Routing).

The GUI never touches routing state directly: it reads a snapshot of the
routing engine once per second (after() polling, no blocking) and sends
actions to the engine's event queue.
"""
import tkinter as tk
from tkinter import ttk, messagebox

from cfg.popt_config import POPT_CFG
from gui.routing.tab_circuits import CircuitsTab
from gui.routing.tab_config import ConfigTab
from gui.routing.tab_links import LinksTab
from gui.routing.tab_monitor import MonitorTab
from gui.routing.tab_nodes import NodesTab

POLL_MS = 1000


class RoutingWindow:
    def __init__(self, gui_root, popt_handler):
        self._gui_root = gui_root
        self._popt = popt_handler
        self._engine = popt_handler.get_routing_engine()
        main_win = gui_root.main_win
        self._window = tk.Toplevel(main_win)
        self._window.title('Routing – NET/ROM / INP')
        self._window.geometry(f'1250x720+{main_win.winfo_x()}+{main_win.winfo_y()}')
        self._window.protocol('WM_DELETE_WINDOW', self.close)
        self._nb = ttk.Notebook(self._window)
        self._nb.pack(fill=tk.BOTH, expand=True)
        self.links = LinksTab(self._nb, self)
        self.nodes = NodesTab(self._nb, self)
        self.circuits = CircuitsTab(self._nb, self)
        self.monitor = MonitorTab(self._nb, self)
        self.config = ConfigTab(self._nb, self)
        self._nb.add(self.links, text='Links / Routen')
        self._nb.add(self.nodes, text='Ziele (DEST)')
        self._nb.add(self.circuits, text='Circuits (L4)')
        self._nb.add(self.monitor, text='Monitor')
        self._nb.add(self.config, text='Konfiguration')
        self._after_id = None
        self.is_destroyed = False
        gui_root.toplevel_manager.routingTab_win = self
        self._poll()

    # ---- polling --------------------------------------------------------------
    def _poll(self):
        try:
            if self._engine is not None:
                snap = self._engine.snapshot()
                current = self._nb.index('current')
                # only the visible tab is redrawn, the monitor always collects
                if current == 0:
                    self.links.update_snapshot(snap)
                elif current == 1:
                    self.nodes.update_snapshot(snap)
                elif current == 2:
                    self.circuits.update_snapshot(snap)
                self.monitor.poll(self._engine, snap)
        except tk.TclError:
            return
        if self.is_destroyed:
            return
        self._after_id = self._window.after(POLL_MS, self._poll)

    # ---- actions ------------------------------------------------------------------
    def engine_call(self, action: str, arg1, arg2):
        if self._engine is not None:
            self._engine.post('gui', action, arg1, arg2)

    def engine_reload(self):
        if self._engine is not None:
            self._engine.reload_config()

    @staticmethod
    def own_station_calls() -> list:
        return sorted(POPT_CFG.get_stat_CFGs().keys())

    def l4_connect(self, own_call: str, dest: str):
        if self._engine is None:
            return
        session, msg = self._engine.l4_connect(own_call, dest)
        if session is None:
            messagebox.showerror('NET/ROM', msg, parent=self._window)
            return
        try:
            self._gui_root.switch_channel(session.ch_index)
        except Exception:
            pass

    # ---- window ---------------------------------------------------------------------
    def lift(self):
        self._window.lift()

    def add_win_gc(self, win):
        """Child dialogs are released through guiMain's window GC (Tk thread)."""
        self._gui_root.add_win_gc(win)

    def close(self):
        if self.is_destroyed:
            return
        self.is_destroyed = True
        if self._after_id is not None:
            try:
                self._window.after_cancel(self._after_id)
            except tk.TclError:
                pass
            self._after_id = None
        self._gui_root.toplevel_manager.routingTab_win = None
        try:
            self._window.destroy()
        except tk.TclError:
            pass
        # last reference (incl. Tk variables) is dropped by guiMain's win_gc in the Tk thread
        self._gui_root.add_win_gc(self)

    def destroy(self):
        self.close()

    def destroy_win(self):
        self.close()

    @staticmethod
    def all_dead() -> bool:
        return True     # no own threads
