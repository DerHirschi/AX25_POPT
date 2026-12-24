import tkinter as tk
from tkinter import ttk

from cfg.bundled import bundled
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab


class BBS_delRuleWinCC(tk.Toplevel):
    def __init__(self, root_win, selected_k: str):
        tk.Toplevel.__init__(self, master=root_win)
        self._logTag = "BBS_del_CC_RuleWin> "
        win_width = 450
        win_height = 120
        self.style = root_win.style
        self.geometry(f"{win_width}x"
                      f"{win_height}+"
                      f"{root_win.winfo_x()}+"
                      f"{root_win.winfo_y()}")
        self.protocol("WM_DELETE_WINDOW", self.destroy_win)
        self.attributes("-topmost", True)
        self.resizable(False, False)
        try:
            self.iconbitmap(bundled('favicon.ico'))
        except tk.TclError:
            try:
                self.iconphoto(False, tk.PhotoImage(file=bundled('popt.png')))
            except Exception as ex:
                logger.warning(ex)
        self.lift()
        #######################
        main_f = ttk.Frame(self)
        main_f.pack(fill=tk.BOTH, expand=True)
        #######################
        self._lang          = POPT_CFG.get_guiCFG_language()
        self._getTabStr     = lambda str_k: get_strTab(str_k, self._lang)
        self._root_win      = root_win
        self._root_win.add_win = self
        self.title(f"{self._getTabStr('delete')} CC")
        ##################################################
        self._selected: str = selected_k
        self._cc_tab: dict  = self._root_win.get_root_pms_cfg().get('cc_tab', {})
        cc_list             = list(self._cc_tab.get(selected_k, ['']))
        if not cc_list:
            cc_list = ['']
        ##################################################
        self._cc_var        = tk.StringVar(self, value=cc_list[0])

        ##################################################
        m_frame = ttk.Frame(main_f)
        m_frame.pack(side=tk.TOP, expand=True, fill=tk.BOTH, padx=15, pady=7)
        com_box = ttk.Combobox(m_frame, textvariable=self._cc_var, width=20)
        com_box['values'] = cc_list
        com_box.pack()

        ###########################################
        # BTN
        btn_frame = ttk.Frame(m_frame, height=50)
        btn_frame.pack(expand=False, fill=tk.X, padx=10, pady=10)
        save_btn  = ttk.Button(btn_frame, text=self._getTabStr('delete'), command=self._selete_btn)
        abort_btn = ttk.Button(btn_frame, text=self._getTabStr('cancel'), command=self._abort_btn)
        save_btn.pack( side=tk.LEFT)
        abort_btn.pack(side=tk.RIGHT, anchor=tk.E)

    def _selete_btn(self):
        cc      = self._cc_var.get()
        cc_list = self._cc_tab.get(self._selected, [])
        if cc in cc_list:
            cc_list.remove(cc)
            if not cc_list:
                del self._cc_tab[self._selected]
            else:
                self._cc_tab[self._selected] = cc_list

        if hasattr(self._root_win, 'update_tabs'):
            self._root_win.update_tabs()
        self.destroy_win()

    def _abort_btn(self):
        self.destroy_win()

    def destroy_win(self):
        if hasattr(self._root_win, 'lift'):
            self._root_win.lift()
        self._root_win.add_win = None
        self.destroy()