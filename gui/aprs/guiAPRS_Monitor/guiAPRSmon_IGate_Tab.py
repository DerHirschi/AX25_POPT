import tkinter as tk
from tkinter import ttk

from gui.aprs import aprs_ui
from gui.guiMain.ask_again import AskAgain, after_again
from gui.aprs.guiAPRS_Monitor.tree_sort import TreeSorter


class IGateTab:
    def __init__(self, ais_mon, parent_frame):
        self._ais_mon = ais_mon

        self._port_filter_var = ais_mon.port_filter_var

        # =========================
        columns = (
            'node_id',
            'call',
            'software',
            'msg_cnt',
            'pkt_cnt',
            'rf_cnt',
            'upl_cnt',
            'dnl_cnt',
            'last_rx',
        )

        self._tree = ttk.Treeview(parent_frame, columns=columns, show='tree headings')
        self._sorter = TreeSorter(self._tree)       # R47 A4
        self._tree.pack(side='left', fill='both', expand=True)

        scrollbar = ttk.Scrollbar(parent_frame, orient='vertical', command=self._tree.yview)
        self._tree.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side='left', fill='y')

        # =========================
        self._tree.heading('#0', text='IGate')
        self._tree.heading('node_id')
        self._tree.heading('call', text="Call", command=lambda: self._sorter.sort('call'))
        self._tree.heading('software', text="Software", command=lambda: self._sorter.sort('software'))
        self._tree.heading('msg_cnt', text="MSG", command=lambda: self._sorter.sort('msg_cnt'))
        self._tree.heading('pkt_cnt', text="PKT", command=lambda: self._sorter.sort('pkt_cnt'))
        self._tree.heading('rf_cnt', text="RF", command=lambda: self._sorter.sort('rf_cnt'))
        self._tree.heading('upl_cnt', text="UP", command=lambda: self._sorter.sort('upl_cnt'))
        self._tree.heading('dnl_cnt', text="DN", command=lambda: self._sorter.sort('dnl_cnt'))
        self._tree.heading('last_rx', text="Last RX", command=lambda: self._sorter.sort('last_rx'))

        # =========================
        self._tree.column('#0', width=50, stretch=False)
        self._tree.column('node_id', width=0, stretch=False)
        # Sum 635 px: fits the tab at 1280x720 (about 700 px), software takes the rest (TREE_FIT_R45)
        self._tree.column('call', width=90, stretch=False)
        self._tree.column('software', width=120, minwidth=80, stretch=True)
        self._tree.column('msg_cnt', width=60, stretch=False)
        self._tree.column('pkt_cnt', width=60, stretch=False)
        self._tree.column('rf_cnt', width=60, stretch=False)
        self._tree.column('upl_cnt', width=60, stretch=False)
        self._tree.column('dnl_cnt', width=60, stretch=False)
        self._tree.column('last_rx', width=75, stretch=False)

    # ==========================================================

    @property
    def tree(self):
        """ the status table (row menu, PRIO 67 stage 2) """
        return self._tree
    def init_tree(self):
        # Fern-GUI S2 order 5: the IGate status table over the facade (ax25aprs/aprs_ui_port.py).
        # A15 (N165, R83): asked without waiting - filled when the answer came
        self._fill_gen = gen = getattr(self, '_fill_gen', 0) + 1
        if not hasattr(self, '_init_again'):
            self._init_again = AskAgain()       # no answer (timeout): asked again, 2 s growing to 30 s

        def show(value):
            self._init_again.answered()
            if gen != self._fill_gen or getattr(self._ais_mon, '_quit', False):
                return
            try:
                if not self._tree.winfo_exists():
                    return
            except tk.TclError:
                return                  # the window closed meanwhile
            self._fill(aprs_ui.unpacked(value) or {})
        aprs_ui.ask(self._ais_mon, 'aprs.igates', show,
                    failed=lambda: after_again(self, self._init_again, self.init_tree))

    def _fill(self, ig_tab):
        for call, ent in dict(ig_tab).items():
            tree_data = self._format_tree_data(call, ent)
            if tree_data:
                self._ais_mon.add_to_tree(
                    tree_data,
                    tree=self._tree,
                    replace_ent=True,
                    prio=False
                )

    # ==========================================================
    def update_tree(self, call: str):
        # one entry after its event (IGate status packets: a few per hour and IGate)
        ent = aprs_ui.unpacked(aprs_ui.query(self._ais_mon, 'aprs.igate', call=call)) if call else None
        if not ent:
            return

        tree_data = self._format_tree_data(call, ent)
        if tree_data:
            self._ais_mon.add_to_tree(
                tree_data,
                tree=self._tree,
                add_to_end=False,
                replace_ent=True,
                prio=False
            )

    # ==========================================================
    @staticmethod
    def _format_tree_data(call: str, ent: dict):
        if not call:
            return ()

        last = ent.get('last', {})
        data = last.get('data', {})

        return (

            call,
            call,
            ent.get('software', ''),
            data.get('MSG_CNT', 0),
            data.get('PKT_CNT', 0),
            data.get('RF_CNT', 0),
            data.get('UPL_CNT', 0),
            data.get('DNL_CNT', 0),
            last.get('rx_time', '').strftime('%H:%M:%S') if last.get('rx_time') else '',
            ('\\', 'I')  # eigenes IGate Symbol
        )
