"""
Link holder of the current channel (main window menu). R56: read from the core's channel_detail query and set
with chan.linkholder over the main window's client - no live connection object (gui/settings/core_link.py).
"""
import tkinter as tk
from tkinter import ttk, messagebox

from cfg.bundled import bundled
from cfg.constant import COLOR_MAP
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from gui.gui_classes.guiCL_tooltip import Tooltip
from gui.settings import core_link
from gui.guiMain.chan_refusal import chan_call


class LinkHolderSettings(tk.Toplevel):
    def __init__(self, root):
        tk.Toplevel.__init__(self, master=root.main_win)
        self.root_win = root
        self.root_win.toplevel_manager.settings_win = self
        self.win_height = 245
        self.win_width = 850
        self.style = self.root_win.style
        self._getTabStr    = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())
        self._get_colorMap = lambda: COLOR_MAP.get(root.style_name, ('black', '#d9d9d9'))
        self.title(self._getTabStr('linkholder'))
        self.geometry("{}x{}".format(self.win_width, self.win_height))
        self.geometry(f"{self.win_width}x"
                      f"{self.win_height}+"
                      f"{self.root_win.main_win.winfo_x()}+"
                      f"{self.root_win.main_win.winfo_y()}")
        self.protocol("WM_DELETE_WINDOW", self.destroy_win)
        self.resizable(True, True)
        try:
            self.iconbitmap(bundled('favicon.ico'))
        except tk.TclError:
            try:
                self.iconphoto(False, tk.PhotoImage(file=bundled('popt.png')))
            except Exception as ex:
                logger.warning(ex)
        self.lift()
        ######################################
        main_f = ttk.Frame(self)
        main_f.pack(fill=tk.BOTH, expand=True)
        ######################################
        # OK, Save, Cancel
        ok_bt = ttk.Button(main_f,
                          text=self._getTabStr('OK'),
                          # font=("TkFixedFont", 15),
                          # bg="green",
                          #height=1,
                          width=6,
                          command=self.ok_btn_cmd)


        cancel_bt = ttk.Button(main_f,
                              text=self._getTabStr('cancel'),
                              # font=("TkFixedFont", 15),
                              # bg="green",
                              #height=1,
                              width=8,
                              command=self.destroy_win)
        ok_bt.place(x=20, y=self.win_height - 50)
        cancel_bt.place(x=self.win_width - 120, y=self.win_height - 50)

        # On/OFF Checkbox
        _x = 20
        _y = 20
        self.l_holder_chk_var = tk.BooleanVar(self)
        self.l_holder_chk = ttk.Checkbutton(main_f,
                                           text=self._getTabStr('activate'),
                                           variable=self.l_holder_chk_var
                                           )

        self.l_holder_chk.place(x=_x, y=_y)
        # KOORDINATION R73: when it stays silent - a tooltip, no new line in the window (user N198)
        Tooltip(self.l_holder_chk, lambda: self._getTabStr('linkholder_when_tip'), focus=False)

        # Intervall
        x = 320
        y = 20
        label = ttk.Label(main_f, text=f"{self._getTabStr('intervall')} (Min):")
        self.intervall_var = tk.IntVar()
        self.intervall_var.set(30)
        val = []
        for n in range(125):
            if n and not n % 5:
                val.append(str(n))

        self.intervall = ttk.Combobox(main_f,
                                         width=4,
                                         textvariable=self.intervall_var,
                                         values=val,
                                         )
        label.place(x=x, y=y)
        self.intervall.place(x=x + 180, y=y)

        # Text
        x = 20
        y = 60
        fg, bg = self._get_colorMap()
        self.text = tk.Text(main_f,
                            width=80,
                            height=5,
                            fg=fg,
                            bg=bg,
                            highlightthickness=0,
                            )
        self.text.place(x=x, y=y)

        try:
            self._ch_id = int(getattr(self.root_win, 'channel_index', 0) or 0)
        except (TypeError, ValueError):
            self._ch_id = 0
        # link holder on/text/interval: the channel's detail row (channel_detail; None without a connection)
        state = core_link.query(self.root_win, 'channel_detail', ch_id=self._ch_id) if self._ch_id else None
        self._connected = isinstance(state, dict)
        if not self._connected:
            self.intervall.configure(state='disabled')
            self.text.configure(state='disabled')
            self.l_holder_chk.configure(state='disabled')
        else:
            self.text.insert(tk.INSERT, str(state.get('link_holder_text') or ''))     # '\r' -> '\n' by the core
            self.intervall_var.set(state.get('link_holder_min') or 0)
            self.l_holder_chk_var.set(bool(state.get('link_holder_on')))

    def ok_btn_cmd(self):
        if self._connected:
            on = bool(self.l_holder_chk_var.get())
            try:
                minutes = int(self.intervall_var.get())
            except (ValueError, tk.TclError):
                minutes = 0                 # not a number: the interval stays as it is
            # an emptied field is the default line break (KOORDINATION R72, user): dev sent nothing then, and
            # text=None kept the connection's old text
            text = self.text.get('1.0', tk.END)[:-1] or '\r'
            # the core sets it on the connection ('\n' -> '\r'); on: the first text goes out in its next round
            # a refusal when it runs (below admin: not one's own connection) comes as a line in the channel's QSO
            job = 0
            if core_link.connected(self.root_win):
                job = chan_call(core_link.owner_of(self.root_win), 'chan.linkholder', ch_id=self._ch_id, on=on,
                                interval_min=max(0, minutes), text=text)
            if not job:         # R71 #6: refused (an operator from afar) or no core - the switch stays as it was
                messagebox.showwarning(self._getTabStr('linkholder'),
                                       self._getTabStr('cfg_settings_refused').format('chan.linkholder'),
                                       parent=self)
                return
            self.root_win.link_holder_var.set(on)
        self.destroy_win()

    def destroy_win(self):
        self.destroy()
        self.root_win.toplevel_manager.settings_win = None

    def tasker(self):
        pass
