"""Tab 'Circuits': all active NET/ROM L4 circuits with sequence numbers and flow control state."""
import tkinter as tk
from tkinter import ttk

from gui.routing.common import SortableTree, fmt_age

COLUMNS = [
    ('cir', 'Cir mein/Partner', 110, tk.CENTER),
    ('dir', 'Richtung', 60, tk.CENTER),
    ('state', 'Status', 65, tk.CENTER),
    ('user', 'User', 90),
    ('local', 'lokal', 80),
    ('node', 'L3-Partner', 85),
    ('uplink', 'Uplink', 85),
    ('ch', 'CH', 35, tk.CENTER),
    ('win', 'Fenster', 55, tk.CENTER),
    ('seq', 'vs/vr/unack', 90, tk.CENTER),
    ('q', 'TXQ/OOS', 70, tk.CENTER),
    ('flow', 'Choke ich/Partner', 110, tk.CENTER),
    ('srtt', 'SRTT', 55, tk.CENTER),
    ('bytes', 'RX/TX Bytes', 100, tk.CENTER),
    ('err', 'Retry/NAK/Choke', 105, tk.CENTER),
    ('age', 'Dauer', 70, tk.CENTER),
]


class CircuitsTab(ttk.Frame):
    def __init__(self, master, window):
        super().__init__(master)
        self._win = window
        top = ttk.Frame(self)
        top.pack(fill=tk.X, padx=4, pady=4)
        self._count = ttk.Label(top, text='')
        self._count.pack(side=tk.LEFT)
        ttk.Button(top, text='Circuit trennen', command=self._disconnect).pack(side=tk.RIGHT)
        self.table = SortableTree(self, COLUMNS, height=16)
        self.table.pack(fill=tk.BOTH, expand=True, padx=4, pady=2)

    def update_snapshot(self, snap: dict):
        rows = []
        for cir in snap.get('circuits', []):
            st = cir['stats']
            tag = {'Conn': 'up', 'Setup': 'wait', 'DiscReq': 'wait'}.get(cir['state'], 'down')
            rows.append((cir['index'], (
                f"{cir['index']:02X}/{cir['my_id']:02X} {cir['part_idx']:02X}/{cir['part_id']:02X}",
                'aus' if cir['outgoing'] else 'ein', cir['state'], cir['user_call'], cir['local_call'],
                cir['l3node'], cir['uplink'], cir['ch'] or '', cir['window'],
                f"{cir['vs']}/{cir['vr']}/{cir['unacked']}", f"{cir['txq']}/{cir['rx_os']}",
                f"{'J' if cir['busy'] else '-'}/{'J' if cir['peer_busy'] else '-'}", cir['srtt'],
                f"{st['rx_bytes']}/{st['tx_bytes']}", f"{st['retries']}/{st['naks']}/{st['chokes']}",
                fmt_age(cir['created']),
            ), (tag,)))
        self.table.set_rows(rows)
        self._count.configure(text=f'{len(rows)} aktive Circuits (max. 200)')

    def _disconnect(self):
        iid = self.table.selected()
        if iid != '':
            self._win.engine_call('l4_disc', int(iid), 0)
