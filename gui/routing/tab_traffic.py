"""Tab 'Traffic' (Diagnostics, Phase 7): routing traffic (overhead and payload) per port and
link, the occupied bandwidth of every port and the last 60 minutes as a bar chart: all ports
together, one port (with its whole AX.25 traffic and load) or one link; chosen in the box above
the chart or by a click on a row of the port or link table.

Data: snapshot part 'traffic' (core/routing/traffic.py). Counting costs no radio traffic.
Overhead = NODES, INP, L3RTT, NRR, L4 control, ARP, FlexNet; payload = L4 INFO and IP."""
import time
import tkinter as tk
from tkinter import ttk

from cfg.popt_config import POPT_CFG
from core.routing.traffic import KINDS
from fnc.str_fnc import get_strTab
from gui.routing.common import SortableTree, fmt_bytes, palette, theme_background, is_dark
import fnc.date_fmt as date_fmt  # PRIO 184 (rest d): the date format of the GUI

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
        self._info.pack(anchor='w')
        ttk.Label(info, text=s('rt_hint_traffic')).pack(anchor='w')
        pane = ttk.PanedWindow(self, orient=tk.VERTICAL)
        pane.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)
        ports = ttk.LabelFrame(pane, text=s('rt_traffic_ports'))
        self.ports = SortableTree(ports, PORT_COLUMNS, height=3)
        self.ports.pack(fill=tk.BOTH, expand=True)
        self.ports.tree.bind('<<TreeviewSelect>>', lambda _e: self._view_from_table(self.ports, 'port'))
        chart = ttk.LabelFrame(pane, text=s('rt_traffic_chart'))
        sel = ttk.Frame(chart)
        sel.pack(fill=tk.X, padx=2, pady=(2, 0))
        ttk.Label(sel, text=s('rt_traffic_view') + ':').pack(side=tk.LEFT)
        self._view = ('all', None)          # ('all', None) | ('port', port_id) | ('link', call)
        self._views = {}                    # combobox text -> view
        self._view_box = ttk.Combobox(sel, state='readonly', width=30)
        self._view_box.pack(side=tk.LEFT, padx=4)
        self._view_box.bind('<<ComboboxSelected>>', lambda _e: self._view_from_box())
        self._canvas = tk.Canvas(chart, height=150, highlightthickness=0)
        if theme_background(self):
            self._canvas.configure(background=theme_background(self))
        self._canvas.pack(fill=tk.BOTH, expand=True)
        self._canvas.bind('<Configure>', lambda _e: self._draw())
        peers = ttk.LabelFrame(pane, text=s('rt_traffic_links'))
        self.peers = SortableTree(peers, PEER_COLUMNS, height=5)
        self.peers.pack(fill=tk.BOTH, expand=True)
        self.peers.tree.bind('<<TreeviewSelect>>', lambda _e: self._view_from_table(self.peers, 'link'))
        self.peers.row_menu(self.peers.call_entries(window, 'call'))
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
            minutes=minutes, since=date_fmt.strftime('%d.%m. %H:%M', time.localtime(traffic.get('started', 0)))
            if traffic.get('started') else '-', over=fmt_pair(over), pay=fmt_pair(pay)))
        rows = []
        for port in traffic.get('ports', []):
            tag = 'wait' if (port.get('load_max') or 0) >= 70 else 'up'
            rows.append((str(port['port_id']), (
                port['port_id'], port['name'], port['baud'] or '-', fmt_pct(port['load_last']),
                fmt_pct(port['load_avg']), fmt_pct(port['load_max']), fmt_pct(port['routing_share']),
                fmt_pair(port['overhead']), fmt_pair(port['payload'])), (tag,)))
        self.ports.set_rows(rows)
        prow = []
        for peer in traffic.get('peers', []):
            kinds = peer['kinds']
            prow.append((f"{peer['call']}|{peer['port_id']}", (
                peer['call'] or '-', peer['port_id'], fmt_pair(peer['overhead']), fmt_pair(peer['payload'])) +
                tuple(fmt_pair(kinds[k]) if k in kinds else '' for k in KINDS), ()))
        self.peers.set_rows(prow)
        self._fill_views(traffic)
        self._draw()

    # ------------------------------------------------------------------ chart selection
    def _fill_views(self, traffic: dict):
        s = self._getTabStr
        views = {s('rt_traffic_all'): ('all', None)}
        for port in traffic.get('ports', []):
            views[s('rt_traffic_view_port').format(port=port['port_id'], name=port['name'])] = ('port', port['port_id'])
        for call in sorted({p['call'] for p in traffic.get('peers', []) if p['call']}):
            views[s('rt_traffic_view_link').format(call=call)] = ('link', call)
        if views != self._views:
            self._views = views
            self._view_box.configure(values=list(views))
        if self._view not in views.values():
            self._view = ('all', None)
        self._view_box.set(next(text for text, view in views.items() if view == self._view))

    def _view_from_box(self):
        self._view = self._views.get(self._view_box.get(), ('all', None))
        for table in (self.ports, self.peers):          # the tables no longer match the chart
            table.tree.selection_remove(*table.tree.selection())
        self._draw()

    def _view_from_table(self, table, kind: str):
        iid = table.selected()
        if not iid:
            if self.ports.selected() or self.peers.selected() or self._view == ('all', None):
                return
            self._view = ('all', None)  # nothing selected any more (GUI-50): back to all traffic
        elif kind == 'port':
            self._view = ('port', int(iid)) if iid.lstrip('-').isdigit() else ('all', None)
        else:
            self._view = ('link', iid.split('|', 1)[0]) if iid.split('|', 1)[0] else ('all', None)
        self._fill_views(self._snap)
        self._draw()

    def _values(self, series: list) -> list:
        """Per minute (overhead, payload, AX.25 bytes or None) of the selected view."""
        kind, key = self._view
        result = []
        for bucket in series:
            ports = bucket['ports'] if isinstance(bucket.get('ports'), dict) else {}
            if kind == 'all':
                result.append((bucket['over_rx'] + bucket['over_tx'], bucket['pay_rx'] + bucket['pay_tx'],
                               sum(sum(v) for v in ports.values()) if ports else None))
                continue
            data = (bucket.get('by_port') if kind == 'port' else bucket.get('by_peer')) or {}
            entry = data.get(key, (0, 0, 0, 0))
            ax25 = (sum(ports[key]) if key in ports else None) if kind == 'port' else None
            result.append((entry[0] + entry[1], entry[2] + entry[3], ax25))
        return result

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
        port_id = self._view[1] if self._view[0] == 'port' else None
        port = next((p for p in self._snap.get('ports', []) if p['port_id'] == port_id), None)
        values = self._values(series)
        peak = max(1, max(max(o + p, a or 0) for o, p, a in values))
        has_ax25 = any(a is not None for _o, _p, a in values)
        slot = plot_w / 60.0
        bar = max(1.0, slot * 0.7)
        start = 60 - len(values)
        canvas.create_line(left, top + plot_h, left + plot_w, top + plot_h, fill=grid)
        for frac in (0.5, 1.0):
            y = top + plot_h - plot_h * frac
            canvas.create_line(left, y, left + plot_w, y, fill=grid, dash=(2, 3))
            canvas.create_text(left - 4, y, text=fmt_bytes(int(peak * frac)), anchor='e', fill=text,
                               font=('TkDefaultFont', 8))
        for index, (over, pay, ax25) in enumerate(values):
            x = left + (start + index) * slot + (slot - bar) / 2
            if ax25:                    # whole AX.25 traffic as frame, routing inside
                canvas.create_rectangle(x, top + plot_h - plot_h * ax25 / peak, x + bar, top + plot_h,
                                        outline=text, width=1)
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
                           ('', 'rt_traffic_ax25'), (colors['own'], 'rt_traffic_port_load')):
            if key == 'rt_traffic_port_load' and (port is None or not port.get('baud')):
                continue
            if key == 'rt_traffic_ax25' and not has_ax25:
                continue
            if color:
                canvas.create_rectangle(x, 6, x + 10, 16, fill=color, width=0)
            else:
                canvas.create_rectangle(x, 6, x + 10, 16, outline=text, width=1)
            label = s(key) if key != 'rt_traffic_port_load' else s(key).format(port=port['name'])
            item = canvas.create_text(x + 14, 11, text=label, anchor='w', fill=text)
            x = canvas.bbox(item)[2] + 16
