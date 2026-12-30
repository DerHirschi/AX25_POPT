import tkinter as tk
from tkinter import ttk

from cfg.popt_config import POPT_CFG
from cfg.logger_config import logger
from fnc.str_fnc import get_strTab
from gui.bbs_gui.bbs_settings.guiBBS_H_Settings_add_rule import BBS_addRuleWinHold


def delete_rows(rej_tab: list, iids) -> int:
    """ Removes the rows of reject_tab whose tree ids (= their index, see _update_tree) are given (BS0 F9).
        Returns how many were removed; an id that is no index is ignored. """
    if not isinstance(rej_tab, list):
        return 0
    indexes = set()
    for iid in iids or ():
        try:
            index = int(iid)
        except (TypeError, ValueError):
            logger.error(f'BBSRejectSettings: delete_rows() no row id: {iid}')
            continue
        if 0 <= index < len(rej_tab):
            indexes.add(index)
    for index in sorted(indexes, reverse=True):
        del rej_tab[index]
    return len(indexes)


class BBSRejectSettings(ttk.Frame):
    def __init__(self, tabctl, root_win):
        ttk.Frame.__init__(self, tabctl)
        self.style      = root_win.style
        self._logTag    = 'BBSRejectSettings: '
        self._root_win  = root_win
        self._getTabStr = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())
        ###################################
        # CFG
        self._pms_cfg: dict     = dict(self._root_win.get_root_pms_cfg())
        self._rej_tab: list     = self._pms_cfg.get('reject_tab', [])
        ###################################
        # Vars
        self._sort_rev          = False
        self._last_sort_col     = {}
        self._tree_data         = []
        self._selected_items    = []
        ###########################################
        ###########################################
        # Local
        btn_frame = ttk.Frame(self)
        btn_frame.pack(side=tk.TOP, fill=tk.X, expand=False)
        add_btn = ttk.Button(btn_frame,
                            text=self._getTabStr('new'),
                            command=lambda :self._add_rule_btn()
                            )
        del_btn = ttk.Button(btn_frame,
                            text=self._getTabStr('delete'),
                            command=self._del_btn
                            )
        add_btn.pack(side=tk.LEFT, padx=30, pady=15)
        del_btn.pack(side=tk.LEFT, padx=30)
        # PRIO 185 S3: the SWAP rules as a dialog behind a button (no new tab, KOORDINATION)
        self._swap_win = None
        self._swap_btn = ttk.Button(btn_frame, text=self._getTabStr('bbs_swap_btn'), command=self.open_swap)
        self._swap_btn.pack(side=tk.RIGHT, padx=30)
        ##########
        cfg_tree_frame = ttk.Frame(self)
        cfg_tree_frame.pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=7, pady=10)
        col = (
            'c1',
            'c2',
            'c3',
            'c4',
            'c5',
            'c6',
            'c7',
        )
        tree_scrollbar = ttk.Scrollbar(cfg_tree_frame)

        self._rej_tree = ttk.Treeview(
            cfg_tree_frame,
            columns=col,
            show='headings',
            yscrollcommand=tree_scrollbar.set
        )
        self._rej_tree.pack(side=tk.LEFT, expand=True, fill=tk.BOTH)
        tree_scrollbar.config(command=self._rej_tree.yview)     # BS0 F10: the bar did not move the list
        tree_scrollbar.pack(side=tk.LEFT, fill=tk.Y)

        self._rej_tree.heading('c1', text='Typ',   command=lambda: self._sort_entry('c1', self._rej_tree))
        self._rej_tree.heading('c2', text='From',  command=lambda: self._sort_entry('c2', self._rej_tree))
        self._rej_tree.heading('c3', text='Via',   command=lambda: self._sort_entry('c3', self._rej_tree))
        self._rej_tree.heading('c4', text='To',    command=lambda: self._sort_entry('c4', self._rej_tree))
        self._rej_tree.heading('c5', text='BID',   command=lambda: self._sort_entry('c5', self._rej_tree))
        self._rej_tree.heading('c6', text='MaxLg', command=lambda: self._sort_entry('c6', self._rej_tree))
        self._rej_tree.heading('c7', text='R/H',   command=lambda: self._sort_entry('c7', self._rej_tree))
        self._rej_tree.column("c1", anchor=tk.CENTER, stretch=tk.NO,  width=60)
        self._rej_tree.column("c2", anchor=tk.CENTER, stretch=tk.YES, width=120)
        self._rej_tree.column("c3", anchor=tk.CENTER, stretch=tk.YES, width=120)
        self._rej_tree.column("c4", anchor=tk.CENTER, stretch=tk.YES, width=120)
        self._rej_tree.column("c5", anchor=tk.CENTER, stretch=tk.YES, width=120)
        self._rej_tree.column("c6", anchor=tk.CENTER, stretch=tk.YES, width=120)
        self._rej_tree.column("c7", anchor=tk.CENTER, stretch=tk.NO,  width=60)
        self._rej_tree.bind('<<TreeviewSelect>>', lambda event: self._tree_select())
        self._update_tree()

    ####################################
    def update_win(self):
        self._rej_tab: list = self._pms_cfg.get('reject_tab', [])
        self._update_tree()

    ####################################
    def _update_tree(self):
        self._format_tree_data()
        for i in self._rej_tree.get_children():
            self._rej_tree.delete(i)
        for index, ret_ent in enumerate(self._tree_data):
            # BS0 F9: the row id is the index in reject_tab (a sort keeps it); delete goes by it, not by the
            # shown values (Tk turns a BID '0815' into the int 815, the rule was then 'not found')
            self._rej_tree.insert('', tk.END, iid=str(index), values=ret_ent)

    def _format_tree_data(self):
        self._tree_data = []
        # for el in [getNew_BBS_REJ_cfg()]:
        if type(self._rej_tab) != list:
            return
        for el in self._rej_tab:
            ent = []
            for k, val in el.items():
                ent.append(val)
            self._tree_data.append(ent)

    ####################################
    def open_swap(self):
        """ PRIO 185 S3: the dialog 'SWAP rules ...' on the window's config (one at a time; the window saves it
            with OK over bbs.cfg_apply) """
        if self._swap_win is not None:
            self._swap_win.lift()
            return self._swap_win
        from gui.bbs_gui.bbs_settings.guiBBS_Swap import BBSSwapDialog
        self._swap_win = BBSSwapDialog(self, self._root_win.get_root_pms_cfg(), self._getTabStr,
                                       on_close=self._swap_closed)
        return self._swap_win

    def _swap_closed(self):
        self._swap_win = None

    ####################################
    def _tree_select(self):
        self._selected_items = list(self._rej_tree.selection())

    ####################################
    def _sort_entry(self, col, tree):
        """ Source: https://stackoverflow.com/questions/1966929/tk-treeview-column-sort """
        tmp = [(tree.set(k, col), k) for k in tree.get_children('')]
        tmp.sort(reverse=self._sort_rev)
        self._sort_rev = not self._sort_rev
        self._last_sort_col[tree] = col
        for index, (val, k) in enumerate(tmp):
            tree.move(k, '', int(index))

    ####################################
    def _add_rule_btn(self):
        if hasattr(self._root_win.add_win, 'lift'):
            self._root_win.add_win.lift()
            return


        if self._root_win.add_win is not None:
            return
        BBS_addRuleWinHold(self._root_win)

    def _del_btn(self):
        removed = delete_rows(self._rej_tab, self._selected_items)
        self._selected_items = []
        if removed:
            self.update_win()

