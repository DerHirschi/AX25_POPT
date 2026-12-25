"""Tab 'Circuits': all active NET/ROM L4 circuits with sequence numbers and flow control state."""
import tkinter as tk
from tkinter import ttk

from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from gui.routing.common import SortableTree, fmt_age
from gui.gui_classes.row_menu_model import call_from_shown

COLUMNS = [
    ('cir', 'rt_col_cir', 110, tk.CENTER),
    ('dir', 'rt_col_setup', 105, tk.CENTER),    # who set the circuit up (cir['outgoing']), not the data flow
    ('state', 'rt_col_state', 65, tk.CENTER),
    ('user', 'User', 90),
    ('local', 'rt_col_local', 80),
    ('node', 'rt_col_l3_partner', 85),
    ('uplink', 'Uplink', 85),
    ('ch', 'CH', 35, tk.CENTER),
    ('win', 'rt_col_window', 55, tk.CENTER),
    ('seq', 'vs/vr/unack', 90, tk.CENTER),
    ('q', 'TXQ/OOS', 70, tk.CENTER),
    ('flow', 'rt_col_choke', 110, tk.CENTER),
    ('srtt', 'SRTT', 55, tk.CENTER),
    ('bytes', 'RX/TX Bytes', 100, tk.CENTER),
    ('err', 'Retry/NAK/Choke', 105, tk.CENTER),
    ('age', 'rt_col_duration', 70, tk.CENTER),
]


class CircuitsTab(ttk.Frame):
    parts = ('circuits',)

    def __init__(self, master, window):
        super().__init__(master)
        self._getTabStr = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())
        self._win = window
        top = ttk.Frame(self)
        top.pack(fill=tk.X, padx=4, pady=4)
        self._count = ttk.Label(top, text='')
        self._count.pack(side=tk.LEFT)
        ttk.Button(top, text=self._getTabStr('rt_btn_cir_disc'), command=self._disconnect).pack(side=tk.RIGHT)
        self.table = SortableTree(self, COLUMNS, height=16)
        self.table.row_menu([('copy', 'rt_copy_user', 'user', call_from_shown),
                             ('copy', 'rt_copy_l3_partner', 'node', call_from_shown),
                             ('copy', 'rm_copy_station', 'local', call_from_shown), ('copy_rows', 'rm_copy_rows')])
        self._setup_tip = self.table.heading_tips({'dir': lambda: self._getTabStr('rt_col_setup_tip')})
        self.table.pack(fill=tk.BOTH, expand=True, padx=4, pady=2)

    def select_item(self, iid: str):
        if self.table.tree.exists(iid):
            self.table.tree.selection_set(iid)

    def update_snapshot(self, snap: dict):
        s = self._getTabStr
        rows = []
        for cir in snap.get('circuits', []):
            st = cir['stats']
            tag = {'Conn': 'up', 'Setup': 'wait', 'DiscReq': 'wait'}.get(cir['state'], 'down')
            if cir['busy'] or cir['peer_busy']:
                tag = 'wait'
            rows.append((cir['index'], (
                f"{cir['index']:02X}/{cir['my_id']:02X} {cir['part_idx']:02X}/{cir['part_id']:02X}",
                s('rt_dir_out') if cir['outgoing'] else s('rt_dir_in'), cir['state'], cir['user_call'],
                cir['local_call'], cir['l3node'], cir['uplink'], cir['ch'] or '', cir['window'],
                f"{cir['vs']}/{cir['vr']}/{cir['unacked']}", f"{cir['txq']}/{cir['rx_os']}",
                f"{'+' if cir['busy'] else '-'}/{'+' if cir['peer_busy'] else '-'}", cir['srtt'],
                f"{st['rx_bytes']}/{st['tx_bytes']}", f"{st['retries']}/{st['naks']}/{st['chokes']}",
                fmt_age(cir['created']),
            ), (tag,)))
        self.table.set_rows(rows)
        self._count.configure(text=s('rt_cir_count').format(num=len(rows)))

    def _disconnect(self):
        iid = self.table.selected()
        if iid != '':
            self._win.command('routing.circuit_disc', circuit=int(iid))
            self._win.set_status(self._getTabStr('rt_done_cir_disc').format(cir=iid))
