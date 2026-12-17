"""Tab 'Traffic' (Diagnostics, Phase 7): routing traffic (overhead and payload) per port and
link, the occupied bandwidth of every port and the last 60 minutes as a bar chart.

Data: snapshot part 'traffic' (core/routing/traffic.py). Counting costs no radio traffic.
Overhead = NODES, INP, L3RTT, NRR, L4 control, ARP, FlexNet; payload = L4 INFO and IP."""
import time
import tkinter as tk
from tkinter import ttk

from cfg.popt_config import POPT_CFG
from core.routing.traffic import KINDS
from fnc.str_fnc import get_strTab
from gui.routing.common import SortableTree, fmt_bytes, palette, theme_background, is_dark

PORT_COLUMNS = [('port', 'rt_col_port', 50, tk.CENTER), ('name', 'rt_col_name', 110),
                ('baud', 'rt_col_baud', 60, tk.E), ('load', 'rt_col_load_last', 80, tk.E),
                ('avg', 'rt_col_load_avg', 80, tk.E), ('max', 'rt_col_load_max', 80, tk.E),
                ('share', 'rt_col_routing_share', 90, tk.E), ('over', 'rt_col_overhead_rxtx', 130, tk.E),
                ('pay', 'rt_col_payload_rxtx', 130, tk.E)]
PEER_COLUMNS = ([('call', 'rt_col_link', 90), ('port', 'rt_col_port', 45, tk.CENTER),
                 ('over', 'rt_col_overhead_rxtx', 120, tk.E), ('pay', 'rt_col_payload_rxtx', 120, tk.E)] +
                [(kind, f'rt_kind_{kind}', 95, tk.E) for kind in KINDS])


def fmt_pct(value) -> str:
    return '-' if value is None else f'{value:.1f} %'


def fmt_pair(pair) -> str:
    return f'{fmt_bytes(pair[0])} / {fmt_bytes(pair[1])}'


class TrafficTab(ttk.Frame):
    parts = ('traffic',)

    def __init__(self, master, window):
        super().__init__(master)
        self._getTabStr = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())
        s = self._getTabStr
        self._win = window
        self._snap = {}
        info = ttk.Frame(self)
        info.pack(fill=tk.X, padx=4, pady=(4, 0))
        self._info = ttk.Label(info, text='')
        self._info.pack(side=tk.LEFT)
        ttk.Label(info, text=s('rt_hint_traffic')).pack(side=tk.RIGHT)
        pane = ttk.PanedWindow(self, orient=tk.VERTICAL)
        pane.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)
        ports = ttk.LabelFrame(pane, text=s('rt_traffic_ports'))
        self.ports = SortableTree(ports, PORT_COLUMNS, height=3)
        self.ports.pack(fill=tk.BOTH, expand=True)
        self.ports.tree.bind('<<TreeviewSelect>>', lambda _e: self._draw())
        chart = ttk.LabelFrame(pane, text=s('rt_traffic_chart'))
        self._canvas = tk.Canvas(chart, height=150, highlightthickness=0)
        if theme_background(self):
            self._canvas.configure(background=theme_background(self))
        self._canvas.pack(fill=tk.BOTH, expand=True)
        self._canvas.bind('<Configure>', lambda _e: self._draw())
        peers = ttk.LabelFrame(pane, text=s('rt_traffic_links'))
        self.peers = SortableTree(peers, PEER_COLUMNS, height=5)
        self.peers.pack(fill=tk.BOTH, expand=True)
        pane.add(ports, weight=1)
        pane.add(chart, weight=2)
        pane.add(peers, weight=2)

    def update_snapshot(self, snap):
        s = self._getTabStr
        traffic = snap.get('traffic') or {}
        self._snap = traffic
        minutes = int(traffic.get('minutes', 0))
        totals = traffic.get('totals', {})
        over = [sum(v[d] for k, v in totals.items() if k not in ('l4data', 'ip')) for d in (0, 1)]
        pay = [sum(v[d] for k, v in totals.items() if k in ('l4data', 'ip')) for d in (0, 1)]
        self._info.configure(text=s('rt_traffic_info').format(
            minutes=minutes, since=time.strftime('%d.%m. %H:%M', time.localtime(traffic.get('started', 0)))
            if traffic.get('started') else '-', over=fmt_pair(over), pay=fmt_pair(pay)))
        rows = []
        for port in traffic.get('ports', []):
            tag = 'wait' if (port.get('load_max') or 0) >= 70 else 'up'
            rows.append((str(port['port_id']), (
                port['port_id'], port['name'], port['baud'] or '-', fmt_pct(port['load_last']),
                fmt_pct(port['load_avg']), fmt_pct(port['load_max']), fmt_pct(port['routing_share']),
                fmt_pair(port['overhead']), fmt_pair(port['payload'])), (tag,)))
        self.ports.set_rows(rows)
        if rows and not self.ports.selected():
            # prefer a port with a baud rate (radio): its load is drawn into the chart
            radio = [str(p['port_id']) for p in traffic.get('ports', []) if p.get('baud')]
            self.ports.tree.selection_set(radio[0] if radio else rows[0][0])
        prow = []
        for peer in traffic.get('peers', []):
            kinds = peer['kinds']
            prow.append((f"{peer['call']}|{peer['port_id']}", (
                peer['call'] or '-', peer['port_id'], fmt_pair(peer['overhead']), fmt_pair(peer['payload'])) +
                tuple(fmt_pair(kinds[k]) if k in kinds else '' for k in KINDS), ()))
        self.peers.set_rows(prow)
        self._draw()

    # ------------------------------------------------------------------ chart
    def _draw(self):
        canvas = self._canvas
        canvas.delete('all')
        series = list(self._snap.get('series', []))
        width = max(200, canvas.winfo_width())
        height = max(100, canvas.winfo_height())
        colors = palette(self)
        text = '#d0d0d0' if is_dark(self) else '#303030'
        grid = '#555555' if is_dark(self) else '#c8c8c8'
        s = self._getTabStr
        if not series:
            canvas.create_text(width // 2, height // 2, text=s('rt_traffic_no_data'), fill=text)
            return
        left, right, top, bottom = 58, 52, 22, 20
        plot_w = width - left - right
        plot_h = height - top - bottom
        iid = self.ports.selected()
        port_id = int(iid) if iid and iid.lstrip('-').isdigit() else None
        port = next((p for p in self._snap.get('ports', []) if p['port_id'] == port_id), None)
        values = [(b['over_rx'] + b['over_tx'], b['pay_rx'] + b['pay_tx']) for b in series]
        peak = max(1, max(o + p for o, p in values))
        slot = plot_w / 60.0
        bar = max(1.0, slot * 0.7)
        start = 60 - len(values)
        canvas.create_line(left, top + plot_h, left + plot_w, top + plot_h, fill=grid)
        for frac in (0.5, 1.0):
            y = top + plot_h - plot_h * frac
            canvas.create_line(left, y, left + plot_w, y, fill=grid, dash=(2, 3))
            canvas.create_text(left - 4, y, text=fmt_bytes(int(peak * frac)), anchor='e', fill=text,
                               font=('TkDefaultFont', 8))
        for index, (over, pay) in enumerate(values):
            x = left + (start + index) * slot + (slot - bar) / 2
            y_over = top + plot_h - plot_h * over / peak
            y_pay = y_over - plot_h * pay / peak
            if over:
                canvas.create_rectangle(x, y_over, x + bar, top + plot_h, fill=colors['wait'], width=0)
            if pay:
                canvas.create_rectangle(x, y_pay, x + bar, y_over, fill=colors['static'], width=0)
        # occupied bandwidth of the selected port as a line (right axis, %)
        if port is not None and port.get('baud'):
            loads = []
            for index, bucket in enumerate(series):
                size = sum(bucket['ports'].get(port_id, (0, 0)) if isinstance(bucket['ports'], dict) else (0, 0))
                pct = min(100.0, size * 8 * 100.0 / (port['baud'] * 60.0))
                x = left + (start + index) * slot + slot / 2
                loads.append((x, top + plot_h - plot_h * pct / 100.0))
            if len(loads) > 1:
                canvas.create_line(*[c for xy in loads for c in xy], fill=colors['own'], width=2)
            for pct in (50, 100):
                y = top + plot_h - plot_h * pct / 100.0
                canvas.create_text(left + plot_w + 4, y, text=f'{pct} %', anchor='w', fill=colors['own'],
                                   font=('TkDefaultFont', 8))
        canvas.create_text(left, height - 4, text='-60 min', anchor='sw', fill=text, font=('TkDefaultFont', 8))
        canvas.create_text(left + plot_w, height - 4, text=s('rt_traffic_now'), anchor='se', fill=text,
                           font=('TkDefaultFont', 8))
        # legend
        x = left
        for color, key in ((colors['wait'], 'rt_traffic_overhead'), (colors['static'], 'rt_traffic_payload'),
                           (colors['own'], 'rt_traffic_port_load')):
            if key == 'rt_traffic_port_load' and (port is None or not port.get('baud')):
                continue
            canvas.create_rectangle(x, 6, x + 10, 16, fill=color, width=0)
            label = s(key) if key != 'rt_traffic_port_load' else s(key).format(port=port['name'])
            item = canvas.create_text(x + 14, 11, text=label, anchor='w', fill=text)
            x = canvas.bbox(item)[2] + 16
