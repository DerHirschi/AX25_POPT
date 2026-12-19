import tkinter as tk
from tkinter import ttk

from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from gui.guiToplevelBase import PoPTToplevel


class KeyBindsHelp(PoPTToplevel):
    def __init__(self, main_win):
        self._lang = POPT_CFG.get_guiCFG_language()
        # settings slot 'keybinds' (open_settings_window): no manager_attr, see destroy_win
        super().__init__(main_win, title=get_strTab('key_title', self._lang), size=(600, 280),
                         offset=(0, 0), resizable=(False, False))
        self.main_cl    = main_win
        ##########################
        main_f = ttk.Frame(self)
        main_f.pack(fill=tk.BOTH, expand=True)
        ##########################
        # OK
        ok_bt = ttk.Button(main_f,
                          text="Ok",
                          width=6,
                          command=self.destroy_win)
        ok_bt.place(x=20, y=self.win_height - 50)

        ttk.Label(main_f, text=self._getTabStr('key_esc')).place(x=50, y=10)
        ttk.Label(main_f, text=self._getTabStr('key_altc')).place(x=50, y=30)
        ttk.Label(main_f, text=self._getTabStr('key_altd')).place(x=50, y=50)
        ttk.Label(main_f, text=self._getTabStr('key_f')).place(x=50, y=70)
        ttk.Label(main_f, text=self._getTabStr('key_f12')).place(x=50, y=90)
        ttk.Label(main_f, text=self._getTabStr('key_strgplus')).place(x=50, y=110)
        ttk.Label(main_f, text=self._getTabStr('key_strgminus')).place(x=50, y=130)
        ttk.Label(main_f, text=self._getTabStr('key_shiftf')).place(x=50, y=150)
        # tk.Label(self, text='STRG + Pfeil(Links) > Textfenster verkleinern').place(x=50, y=150)
        # tk.Label(self, text='STRG + Pfeil(Rechts) > Textfenster vergrößern').place(x=50, y=170)

    def destroy_win(self):
        self.destroy()
        self.main_cl.toplevel_manager.settings_win = None

    def tasker(self):
        pass
