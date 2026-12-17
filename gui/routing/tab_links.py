"""Tab 'Links / Routen': TNN-like state of every configured link (TNN commands L + R)."""
import tkinter as tk
from tkinter import ttk

from gui.routing.common import SortableTree, fmt_ms, fmt_age

COLUMNS = [
    ('call', 'Alias:Call', 140),
    ('typ', 'Typ soll/ist', 80, tk.CENTER),
    ('port', 'Port', 55, tk.CENTER),
    ('state', 'Status', 85, tk.CENTER),
    ('routes', 'Dst/Rou', 65, tk.CENTER),
    ('srtt', 'L3SRTT ms (mein/sein)', 140, tk.CENTER),
    ('qual', 'Qualität', 70, tk.CENTER),
    ('maxt', 'MaxT ms', 65, tk.CENTER),
    ('since', 'Contime', 80, tk.CENTER),
    ('soft', 'Software', 70, tk.CENTER),
    ('rx', 'RX Fr/L3/Nodes/RTT', 140, tk.CENTER),
    ('tx', 'TX Fr/L3/Nodes/RTT', 140, tk.CENTER),
    ('err', 'Fehler/Resets', 85, tk.CENTER),
    ('info', 'Info / letzte Meldung', 220),
]

STATE_TEXT = {'up': 'conn.', 'down': 'disc.', 'connecting': 'Aufbau', 'static': 'statisch'}


class LinksTab(ttk.Frame):
    def __init__(self, master, window):
        super().__init__(master)
        self._win = window
        top = ttk.Frame(self)
        top.pack(fill=tk.X, padx=4, pady=4)
        self._status = ttk.Label(top, text='')
        self._status.pack(side=tk.LEFT)
        ttk.Button(top, text='Link trennen', command=self._disconnect).pack(side=tk.RIGHT, padx=2)
        ttk.Button(top, text='Messung jetzt (L3RTT)', command=self._measure).pack(side=tk.RIGHT, padx=2)
        self.table = SortableTree(self, COLUMNS, height=12)
        self.table.pack(fill=tk.BOTH, expand=True, padx=4)
        detail = ttk.LabelFrame(self, text='Details')
        detail.pack(fill=tk.BOTH, padx=4, pady=4)
        self._detail = tk.Text(detail, height=9, wrap=tk.NONE, font=('Courier', 9))
        self._detail.pack(fill=tk.BOTH, expand=True)
        self.table.tree.bind('<<TreeviewSelect>>', lambda _e: self._show_detail())
        self._snap = {}

    def update_snapshot(self, snap: dict):
        self._snap = snap
        status = snap.get('status', {})
        self._status.configure(text=f"Node: {status.get('alias', '')}:{status.get('node_call', '-')}   "
                                    f"Status: {status.get('status', '')}   "
                                    f"Links: {len(snap.get('peers', []))}   Ziele: {len(snap.get('nodes', []))}   "
                                    f"Circuits: {len(snap.get('circuits', []))}")
        dst_count = {}
        for node in snap.get('nodes', []):
            if node['best_peer']:
                dst_count[node['best_peer']] = dst_count.get(node['best_peer'], 0) + 1
        rows = []
        for peer in snap.get('peers', []):
            st = peer['stats']
            if not peer['enabled']:
                tag = 'off'
            elif peer['link_state'] in ('up', 'static'):
                tag = 'up'
            elif peer['link_state'] == 'connecting':
                tag = 'wait'
            else:
                tag = 'down'
            alias = (('#' if peer['hidden'] and not peer['alias'].startswith('#') else '') + peer['alias'])
            typ = peer['soll_typ'] if peer['soll_typ'] == peer['typ'] else f"{peer['soll_typ']}/{peer['typ']}"
            info = peer['last_error'] or peer['info']
            if peer['soll_typ'] == 'F' and not peer['last_error']:
                ssid_low = peer['call'].partition('-')[2] or '0'
                info = f"SSID {ssid_low}-{peer.get('ssid_high', 0)}  {peer.get('version') or ''}  {info}".strip()
            rows.append((self._iid(peer), (
                f"{alias}:{peer['call']}" if alias else peer['call'],
                typ,
                'intern' if peer['internal'] else peer['port_id'],
                STATE_TEXT.get(peer['link_state'], peer['link_state']) if peer['enabled'] else 'aus',
                f"{dst_count.get(peer['call'], 0)}/{peer['num_routes']}",
                f"{fmt_ms(peer['my_quality'])}/{fmt_ms(peer['his_quality'])}",
                fmt_ms(peer['quality']),
                peer['maxtime'] * 10 if peer['maxtime'] else 0,
                fmt_age(peer['contime']) if peer['link_state'] == 'up' and not peer['internal'] else '',
                peer['version'],
                f"{st['rx_frames']}/{st['rx_l3']}/{st['rx_nodes']}/{st['rx_rtt']}",
                f"{st['tx_frames']}/{st['tx_l3']}/{st['tx_nodes']}/{st['tx_rtt']}",
                f"{st['errors']}/{st['resets']}",
                info,
            ), (tag,)))
        self.table.set_rows(rows)
        self._show_detail()

    @staticmethod
    def _iid(peer) -> str:
        return f"{peer['call']}|{peer['port_id']}"

    def _selected_peer(self):
        iid = self.table.selected()
        for peer in self._snap.get('peers', []):
            if self._iid(peer) == iid:
                return peer
        return None

    def _show_detail(self):
        peer = self._selected_peer()
        self._detail.delete('1.0', tk.END)
        if peer is None:
            return
        lines = [
            f"Link {peer['call']}  Alias {peer['alias'] or '-'}  Typ soll {peer['soll_typ']} ({peer['type_name']}) "
            f"ist {peer['typ']}  Port {peer['port_id']}  Digis {' '.join(peer['digis']) or '-'}",
            f"AXIP {peer['axip'][0] or '(MH/UserDB)'}:{peer['axip'][1] or ''}  Geheim {peer['hidden']}  "
            f"Aktiv {peer['enabled']}  L2-Verbindung {peer['conn_uid'] or '-'}",
            f"Status {peer['link_state']} seit {fmt_age(peer['last_change'])}  "
            f"Qualität {fmt_ms(peer['quality'])} ms  mein SRTT {fmt_ms(peer['my_quality'])} ms  "
            f"sein SRTT {fmt_ms(peer['his_quality'])} ms  letzte RTT {fmt_ms(peer['last_rtt'])} ms",
            f"Software {peer['version'] or '-'}  MaxTime {peer['maxtime']}  Routen {peer['num_routes']}"
            + (f"  Link bei Bedarf (L3 ruhig {peer.get('l3_idle', 0)} s)" if peer.get('on_demand') else ''),
            'Statistik: ' + '  '.join(f'{k}={v}' for k, v in peer['stats'].items()),
            f"Letzte Meldung: {peer['last_error'] or '-'}",
        ]
        routes = []
        for node in self._snap.get('nodes', []):
            for route in node['routes']:
                if route['peer'] == peer['call'] and route['port_id'] == peer['port_id']:
                    routes.append(f"  {node['alias'] + ':' if node['alias'] else ''}{node['call']:<9} "
                                  f"q={fmt_ms(route['route_quality'])}ms gesamt={fmt_ms(route['quality'])}ms "
                                  f"hops={route['lt']} timeout={route['timeout']}min gemeldet={route['reported']}")
        lines.append(f'Ziele über diesen Link ({len(routes)}):')
        lines += routes
        self._detail.insert(tk.END, '\n'.join(lines))

    def _measure(self):
        peer = self._selected_peer()
        if peer:
            self._win.engine_call('measure', peer['call'], peer['port_id'])

    def _disconnect(self):
        peer = self._selected_peer()
        if peer:
            self._win.engine_call('disconnect', peer['call'], peer['port_id'])
