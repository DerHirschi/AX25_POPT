"""
PRIO 120 (KOORDINATION>PLAN-AUTOMATION-57 E1, user release PRIO 120): the old forward queue window BBS_fwd_Q left the
product - its key 'pms_fwq_q' opens the BBS window on Operation > Queue (gui/guiMain/guiMain_ToplevelManager.OLD_KEYS),
where gui.bbs_gui.guiBBS_fwd_q.FwdQEmbed shows the same panel. The panel tests that drove the old window moved here:
FwdQWindow is that window as it was (own notebook, menu 'Statistic > Delete all', tasker), only for tests - every
test of the old window keeps running against the same FwdQPanel code. Not imported by the product.
"""
import tkinter as tk
from tkinter import ttk, Menu

from gui.bbs_gui.guiBBS_fwd_q import FwdQPanel, TAB_QUEUE, TAB_ROUTES, TAB_STAT

START_WIDTH, START_HEIGHT = 1430, 420
SCREEN_MARGIN = 40                  # px kept free beside the window at its start


def start_geometry(screen_w, main_x, main_y) -> tuple:
    """ (width, x, y) at the start: at most START_WIDTH, never wider than the screen less SCREEN_MARGIN, moved
        left so it stays on the screen (at the main window's place where that fits) """
    try:
        screen_w = int(screen_w)
    except (TypeError, ValueError):
        screen_w = 0
    width = min(START_WIDTH, screen_w - SCREEN_MARGIN) if screen_w > SCREEN_MARGIN else START_WIDTH
    x = max(0, min(int(main_x or 0), screen_w - width)) if screen_w else int(main_x or 0)
    return width, x, max(0, int(main_y or 0))


class FwdQWindow(FwdQPanel, tk.Toplevel):
    def __init__(self, root_win):
        tk.Toplevel.__init__(self, master=root_win.main_win)
        self._init_vars(root_win)
        ###################################
        self.title(self._getTabStr('fwd_list'))
        self.style = self._root_win.style
        # self.geometry("1250x700")
        # R66 (GUI-2>BBS-12): 1430 px wide stuck out 150 px on a 1280 screen; the content fits at 1280
        width, x, y = start_geometry(self.winfo_screenwidth(), self._root_win.main_win.winfo_x(),
                                     self._root_win.main_win.winfo_y())
        self.geometry(f"{width}x{START_HEIGHT}+{x}+{y}")
        self.protocol("WM_DELETE_WINDOW", self._close)
        self.lift()
        ##########################################################################################
        # Tab-ctl - PRIO 87 R4 (N166, user 26.12.): three tabs, switches instead of sub tabs (they grew with the
        # partners and did not fit at 1280): Queue, Routes (port and partner chosen, was one tab per port and BBS),
        # Statistic (per partner / connection history)
        root_frame   = ttk.Frame(self, borderwidth=10)
        root_frame.pack(side='top', fill='both', expand=True)
        self._make_info(root_frame)
        self._tabctl = ttk.Notebook(root_frame)
        self._tabctl.bind("<<NotebookTabChanged>>", self._on_mainTab_change)
        self._tabctl.pack(side='top', fill='both', expand=True)

        tree_frame  = ttk.Frame(self._tabctl)
        route_frame = ttk.Frame(self._tabctl)
        stat_frame  = ttk.Frame(self._tabctl)
        self._tabctl.add(tree_frame, text=self._getTabStr('fwd_list'))
        self._tabctl.add(route_frame, text=self._getTabStr('bbs_fwdw_partner'))
        self._tabctl.add(stat_frame, text=self._getTabStr('statistic'))
        self._init_panel({TAB_QUEUE: tree_frame, TAB_ROUTES: route_frame, TAB_STAT: stat_frame})
        self._init_menubar()
        setattr(self._root_win.toplevel_manager, 'BBS_fwd_q_list', self)
        self.tasker()

    ##################################################
    def _init_menubar(self):
        menubar = Menu(self, tearoff=False)
        self.config(menu=menubar)
        MenuVerb = Menu(menubar, tearoff=False)
        MenuVerb.add_command(label=self._getTabStr('del_all'), command=lambda : self._reset_fwd_statistic())
        menubar.add_cascade(label=self._getTabStr('statistic'), menu=MenuVerb, underline=0)

    def _close(self):
        self._close_panel()
        setattr(self._root_win.toplevel_manager, 'BBS_fwd_q_list', None)
        self.destroy()
