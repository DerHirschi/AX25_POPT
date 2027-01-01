import tkinter as tk
from tkinter import ttk

from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from gui.aprs import aprs_ui
from gui.guiMain.ask_again import AskAgain, after_again
from gui.aprs.guiAPRS_Monitor.tree_sort import TreeSorter
import fnc.date_fmt as date_fmt  # PRIO 184 (rest d): the date format of the GUI


class APRSmonDIGIMonTree(ttk.Frame):
    def __init__(self, parent, aprs_mon_root):
        super().__init__(parent)
        self.pack(fill='both', expand=True)
        # =================
        self._aprsMon_root = aprs_mon_root
        # =================
        self._getTabStr    = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())
        # =================
        self._port_filter_var = self._aprsMon_root.port_filter_var
        # =================
        columns = (
            'node_id',
            'port',
            'txport',
            'dir',
            'via',
            'rx_time',
            'comment',
        )
        self.digi_tree = ttk.Treeview(self, columns=columns, show='tree headings')
        self._sorter = TreeSorter(self.digi_tree)       # R47 A4
        self.digi_tree.pack(side='left', fill='both', expand=True)
        # add a scrollbar
        scrollbar = ttk.Scrollbar(self, orient='vertical', command=self.digi_tree.yview)
        self.digi_tree.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side='left', fill='y')

        self.digi_tree.heading('#0', text='Symbol')
        self.digi_tree.heading('node_id', text="ID", command=lambda: self._sorter.sort('node_id'))
        self.digi_tree.heading('port', text="RX-Port", command=lambda: self._sorter.sort('port'))
        self.digi_tree.heading('txport', text="TX-Port", command=lambda: self._sorter.sort('txport'))
        self.digi_tree.heading('dir', text="Direction", command=lambda: self._sorter.sort('dir'))
        self.digi_tree.heading('via', text="VIA", command=lambda: self._sorter.sort('via'))
        self.digi_tree.heading('rx_time', text=self._getTabStr('date_time'),
                               command=lambda: self._sorter.sort('rx_time'))
        self.digi_tree.heading('comment', text="Data", command=lambda: self._sorter.sort('comment'))

        self.digi_tree.column('#0', anchor='w', stretch=False, width=50)
        self.digi_tree.column("node_id", anchor='w', stretch=False, width=80)
        self.digi_tree.column("port", anchor='w', stretch=False, width=60)
        self.digi_tree.column("txport", anchor='w', stretch=False, width=60)
        self.digi_tree.column("dir", anchor='w', stretch=False, width=80)
        self.digi_tree.column("via", anchor='w', stretch=False, width=80)
        self.digi_tree.column("rx_time", anchor='w', stretch=False, width=80)
        self.digi_tree.column("comment", anchor='w', stretch=True, width=80)

    #############################################################
    def init_tree(self):
        """Treeview mit DIGI Monitor Daten füllen"""
        # Fern-GUI S2 order 5: the buffer over the facade (ax25aprs/aprs_ui_port.py), nothing without APRS.
        # A15 (N165, R83): asked without waiting - filled when the answer came (an older fill's answer is dropped)
        self._fill_gen = gen = getattr(self, '_fill_gen', 0) + 1
        if not hasattr(self, '_init_again'):
            self._init_again = AskAgain()       # no answer (timeout): asked again, 2 s growing to 30 s

        def show(value):
            self._init_again.answered()
            if gen != self._fill_gen or getattr(self._aprsMon_root, '_quit', False):
                return
            try:
                if not self.digi_tree.winfo_exists():
                    return
            except tk.TclError:
                return                  # the window closed meanwhile
            for pack in reversed(aprs_ui.unpacked(value) or []):
                self.digi_tree_update(pack, init=True)
        aprs_ui.ask(self._aprsMon_root, 'aprs.digi_mon', show,
                    failed=lambda: after_again(self, self._init_again, self.init_tree))

    def digi_tree_update(self, pack: dict, init=False):
        port_filter = self._port_filter_var.get()
        port_id = str(pack.get('port_id', ''))

        # Port Filter
        if port_filter:
            if port_id != str(port_filter):
                return

        node_id = pack.get('from', '')
        port = port_id
        txport = pack.get('tx_port', '')
        dire = pack.get('dir', '')
        via = pack.get('via', '') or ','.join(pack.get('path', []))

        rx_time = pack.get('rx_time', '')
        if rx_time:
            rx_time = date_fmt.strftime('%d.%m.%y %H:%M:%S', rx_time)

        comment = pack.get('raw_message_text', '') or pack.get('comment', '')
        symbol = self._aprsMon_root.get_symbol_fm_node_tab(node_id)

        self._aprsMon_root.add_to_tree(
            tree_data=(node_id, port, txport, dire, via, rx_time, comment, symbol),
            tree=self.digi_tree,
            add_to_end=init,
            auto_scroll=False,
            replace_ent=False)
