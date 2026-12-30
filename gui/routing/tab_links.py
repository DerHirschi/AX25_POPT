"""Tab 'Links': TNN-like state of every configured link (TNN commands L + R) and link actions."""
import time
import tkinter as tk
from tkinter import ttk, messagebox

from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from core.routing.config import getNew_link_cfg
from gui.gui_classes.guiCL_ask import ask_integer
from gui.routing.status_model import link_state
from gui.routing.auto_model import peer_auto_text, link_from_auto, km_text, source_text, lock_text, \
    link_off_from_auto, is_auto_link
from gui.routing.common import SortableTree, LogText, fmt_ms, fmt_age, peer_tag, STATE_SYMBOL
from gui.gui_classes.row_menu_model import call_from_shown
from gui.routing.link_dialog import LinkDialog
from gui.routing import locks_model
from gui.routing.node_menu import table_calls
from gui.routing import share_model
from gui.routing import stab_model
from gui.routing import linkprobe_model as lpm
from gui.guiMain.ask_again import AskAgain
from gui.gui_classes.guiCL_tooltip import CellTip, Tooltip
from gui.gui_classes.guiCL_info import info_icon

COLUMNS = [
    ('call', 'rt_col_alias_call', 140),
    ('typ', 'rt_col_type_set_is', 95, tk.CENTER),
    ('port', 'rt_col_port', 50, tk.CENTER),
    ('auto', 'rt_col_auto', 300),
    ('state', 'rt_col_state', 115, tk.CENTER),
    ('locks', 'rt_col_locks', 80, tk.CENTER),     # PRIO 10: marks of the core (E< E> T Rn Pn)
    ('stab', 'rt_col_stab', 55, tk.CENTER),       # PRIO 96 9.2: suspect reports of the hour, '↓' demoted
    ('routes', 'Dst/Rou', 70, tk.CENTER),
    ('srtt', 'rt_col_srtt', 150, tk.CENTER),
    ('qual', 'rt_col_quality', 70, tk.CENTER),
    ('maxt', 'MaxT ms', 75, tk.CENTER),
    ('since', 'Contime', 75, tk.CENTER),
    ('soft', 'rt_col_software', 70, tk.CENTER),
    ('rx', 'RX Fr/L3/Nodes/RTT', 150, tk.CENTER),
    ('tx', 'TX Fr/L3/Nodes/RTT', 150, tk.CENTER),
    ('err', 'rt_col_errors', 105, tk.CENTER),
    ('info', 'rt_col_info', 200),
]

STATE_KEYS = {'up': 'rt_state_up', 'down': 'rt_state_down', 'connecting': 'rt_state_connecting',
              'static': 'rt_state_static'}


class LinksTab(ttk.Frame):
    parts = ('peers', 'nodes', 'auto', 'locks', 'stability')

    def __init__(self, master, window):
        super().__init__(master)
        self._getTabStr = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())
        self._win = window
        s = self._getTabStr
        bar = ttk.Frame(self)
        bar.pack(fill=tk.X, padx=4, pady=4)
        ttk.Button(bar, text=s('rt_btn_measure'), command=self._measure).pack(side=tk.LEFT, padx=2)
        ttk.Button(bar, text=s('rt_btn_disconnect'), command=self._disconnect).pack(side=tk.LEFT, padx=2)
        ttk.Button(bar, text=s('rt_btn_enable_toggle'), command=self._toggle_enabled).pack(side=tk.LEFT, padx=2)
        self._qual_btn = ttk.Button(bar, text=s('rt_btn_quality'), command=self._set_quality)
        self._qual_btn.pack(side=tk.LEFT, padx=2)
        # NETROM-107: release a link locked for a shared AXIP address (with a question)
        self._unlock_btn = ttk.Button(bar, text=s('rt_btn_share_unlock'), command=self._share_unlock)
        self._unlock_btn.pack(side=tk.LEFT, padx=2)
        # PRIO 112: open link requests of the quiet probe (L-) - shown only while there are some
        self._req_btn = ttk.Button(bar, text=s('lp_btn_requests').format(n=0), command=self._open_requests)
        Tooltip(self._req_btn, s('lp_btn_requests_tip'))
        self._req_n = 0
        self._req_ticket = 0
        self._req_next = 0.0
        self._req_again = AskAgain()
        self._count = ttk.Label(bar, text='')
        self._count.pack(side=tk.RIGHT, padx=4)
        # the hint behind ⓘ: with 'Release' (NETROM-107) the row was up to 55 px too wide at 1280x720 (vps)
        info_icon(bar, s('rt_hint_measure')).pack(side=tk.LEFT, padx=8)
        # PRIO 96 9.2: one status line of the routing stability; the table has 11 rows for it (720 px)
        self._stab_line = ttk.Label(self, text='')
        self._stab_line.pack(fill=tk.X, padx=6)
        pane = ttk.PanedWindow(self, orient=tk.VERTICAL)
        pane.pack(fill=tk.BOTH, expand=True, padx=4)
        self.table = SortableTree(pane, COLUMNS, height=11)
        detail = ttk.Frame(pane)
        self._detail = LogText(detail, height=10)
        self._detail.pack(fill=tk.BOTH, expand=True)
        pane.add(self.table, weight=3)
        pane.add(detail, weight=2)
        # wraps: RU with 10 % wider fonts was 7 px too wide at 1280x720 (ws, R48 fit test); at the bottom, packed
        # before the pane: a short height squeezes the pane, not the legend (R79: RU, classic, 10 % fonts 6 px)
        ttk.Label(self, text=s('rtl_legend'), wraplength=1180, justify=tk.LEFT).pack(
            side=tk.BOTTOM, fill=tk.X, padx=6, pady=(0, 4), before=pane)
        self.table.heading_tips({'locks': s('rtl_heading_tip'), 'stab': s('rt_stab_head_tip')})
        self.lock_tip = CellTip(self.table.tree, self._lock_tip)
        self.table.tree.bind('<<TreeviewSelect>>', lambda _e: self._show_detail())
        # RM4: only what has a dialog / question (take auto link, quality); disconnect, on/off and measure stay
        # buttons (no question there)
        self.table.row_menu([('action', 'rt_btn_take_auto', lambda _iid: self._take_auto()),
                             ('action', 'rt_btn_quality', lambda _iid: self._set_quality()), ('sep',)] +
                            table_calls(window, self.table, 'call', 'port') +          # PRIO 149 stage 2
                            [('sep',), ('copy', 'rm_copy_call', 'call', call_from_shown),
                             ('copy_rows', 'rm_copy_rows')])
        self._snap = {}

    def select_item(self, iid: str):
        if self.table.tree.exists(iid):
            self.table.tree.selection_set(iid)
            self.table.tree.see(iid)

    def _axip_text(self, peer) -> str:
        """ the AXIP address of a link for the detail lines (routing.link_addresses; without it only whether one is
        configured) """
        full = getattr(self, '_addr', {}).get(f"{peer['call']}|{peer['port_id']}")
        if full is None:
            return '…' if peer.get('tunnel') else '(MH/UserDB)'
        return f"{full['host'] or '(MH/UserDB)'}:{full['port'] or ''}"

    def update_snapshot(self, snap: dict):
        s = self._getTabStr
        self._snap = snap
        fetch = getattr(self._win, 'link_addresses', None)  # admin query: AXIP address and full texts per link
        self._addr = fetch() if callable(fetch) else {}
        dst_count = {}
        for node in snap.get('nodes', []):
            if node['best_peer']:
                dst_count[node['best_peer']] = dst_count.get(node['best_peer'], 0) + 1
        rows = []
        for peer in snap.get('peers', []):
            st = peer['stats']
            tag = peer_tag(peer)
            alias = (('#' if peer['hidden'] and not peer['alias'].startswith('#') else '') + peer['alias'])
            typ = peer['soll_typ'] if peer['soll_typ'] == peer['typ'] else f"{peer['soll_typ']}/{peer['typ']}"
            full = self._addr.get(f"{peer['call']}|{peer['port_id']}", {})
            last_error = lpm.error_text(full.get('last_error', peer['last_error']), s)    # PRIO 112: noack
            info = last_error or full.get('info', peer['info'])
            if not last_error and lpm.rx_waiting(peer):
                # PRIO 112 3.5: due, but nothing of the peer heard yet - the measurement waits
                info = f"{s('lp_rx_waiting')}  {info}".strip()
            if not last_error and peer.get('inp_hint'):
                # R69 B3 (KOORDINATION>GUI-208): the neighbour speaks INP on a link that is no type I
                info = f"{s('rt_inp_hint')}  {info}".strip()
            share = share_model.state_line(peer, s)
            if peer['soll_typ'] == 'F' and not peer['last_error']:
                ssid_low = peer['call'].partition('-')[2] or '0'
                info = f"SSID {ssid_low}-{peer.get('ssid_high', 0)}  {peer.get('version') or ''}  {info}".strip()
            if not peer['enabled']:
                state = s('rt_state_off')
            elif share_model.is_locked(peer):
                state = s('rt_state_share_locked')
            elif peer.get('on_demand') and peer['link_state'] == 'down':
                state = s('rt_state_on_demand')
            else:
                state = s(STATE_KEYS.get(link_state(peer), 'rt_state_down'))
            rows.append((self._iid(peer), (
                f"{alias}:{peer['call']}" if alias else peer['call'],
                typ,
                s('rt_internal') if peer['internal'] else peer['port_id'],
                peer_auto_text(s, peer) if is_auto_link(peer, snap) else '',
                f'{STATE_SYMBOL[tag]} {state}',
                locks_model.link_codes(snap.get('locks'), peer['call']),
                stab_model.cell(snap.get('stability'), peer['call'], peer['port_id']),
                f"{dst_count.get(peer['call'], 0)}/{peer['num_routes']}",
                f"{fmt_ms(peer['my_quality'])}/{fmt_ms(peer['his_quality'])}",
                fmt_ms(peer['quality']),
                peer['maxtime'] * 10 if peer['maxtime'] else 0,
                fmt_age(peer['contime']) if peer['link_state'] == 'up' and not peer['internal'] else '',
                peer['version'],
                f"{st['rx_frames']}/{st['rx_l3']}/{st['rx_nodes']}/{st['rx_rtt']}",
                f"{st['tx_frames']}/{st['tx_l3']}/{st['tx_nodes']}/{st['tx_rtt']}",
                f"{st['errors']}/{st['resets']}",
                f'{share}  {info}'.strip() if share else info,
            ), (tag,)))
        self.table.set_rows(rows)
        self._stab_line.configure(text=stab_model.status_line(snap.get('stability'), s))
        self._count.configure(text=s('rt_links_count').format(links=len(rows), nodes=len(snap.get('nodes', []))))
        self._show_detail()

    def _lock_tip(self, iid: str, column: str) -> str:
        """ PRIO 10: tooltip of the locks cell, one line per lock with source and time; PRIO 96 9.2: the single
        counters of the 'Stab' cell """
        if column == 'stab' and iid:
            call, _sep, port_id = iid.partition('|')
            return '\n'.join(stab_model.tip_lines(self._snap.get('stability'), call, port_id, self._getTabStr))
        if column != 'locks' or not iid:
            return ''
        call = iid.split('|')[0]
        if not locks_model.link_codes(self._snap.get('locks'), call):
            return ''
        return '\n'.join(locks_model.link_lines(self._snap.get('locks'), call, self._getTabStr))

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
        s = self._getTabStr
        peer = self._selected_peer()
        if peer is None:
            self._detail.set_text(s('rt_links_select'))
            self._qual_btn.state(['disabled'])
            self._unlock_btn.state(['disabled'])
            return
        self._unlock_btn.state(['!disabled'] if share_model.is_locked(peer) else ['disabled'])
        if peer['soll_typ'] == 'N-':
            self._qual_btn.state(['!disabled'])
        else:
            self._qual_btn.state(['disabled'])
        lines = [
            s('rt_link_detail_1').format(call=peer['call'], alias=peer['alias'] or '-', soll=peer['soll_typ'],
                                         name=peer['type_name'], typ=peer['typ'], port=peer['port_id'],
                                         digis=' '.join(peer['digis']) or '-'),
            s('rt_link_detail_2').format(axip=self._axip_text(peer),
                                         hidden=s('rt_yes') if peer['hidden'] else s('rt_no'),
                                         enabled=s('rt_yes') if peer['enabled'] else s('rt_no'),
                                         conn=peer['conn_uid'] or '-'),
            s('rt_link_detail_3').format(state=s(STATE_KEYS.get(link_state(peer), 'rt_state_down')), since=fmt_age(peer['last_change']),
                                         q=fmt_ms(peer['quality']), mine=fmt_ms(peer['my_quality']),
                                         his=fmt_ms(peer['his_quality']), last=fmt_ms(peer['last_rtt'])),
        ]
        probe = lpm.detail_line(peer, s)            # PRIO 112: L- - probe state, RTT of the data, the other side
        if probe:
            lines.append(probe)
        rx = lpm.rx_line(peer, s)                   # PRIO 112 3.5: measured only after reception, last heard
        if rx:
            lines.append(rx)
        lines += [
            s('rt_link_detail_4').format(soft=peer['version'] or '-', maxt=peer['maxtime'],
                                         routes=peer['num_routes'],
                                         demand=s('rt_yes') if peer.get('on_demand') else s('rt_no'),
                                         idle=peer.get('l3_idle', 0)),
            s('rt_link_detail_export').format(calls=' '.join(peer.get('no_export_via', [])) or '-'),
        ]
        lines += share_model.detail_lines(peer, s)
        if is_auto_link(peer, self._snap):
            entry = next((a for a in (self._snap.get('auto') or {}).get('links', [])
                          if (a['call'], a['port_id']) == (peer['call'], peer['port_id'])), {})
            lines.append(s('rt_link_detail_auto').format(since=fmt_age(entry.get('since', 0)) or '-',
                                                         km=km_text(s, peer.get('auto_km')),
                                                         source=source_text(s, peer.get('auto_source', ''))))
            lines.append(s('rt_link_detail_auto_lock').format(
                locks=lock_text(s, peer) or s('rt_auto_locked_none')))
        lines += [
            s('rt_link_detail_transit').format(calls=' '.join(peer.get('no_transit_with', [])) or '-'),
            s('rt_link_detail_self_only').format(
                export=s('rt_yes') if peer.get('export_self_only') else s('rt_no'),
                transit=s('rt_yes') if peer.get('transit_self_only') else s('rt_no')),
        ]
        # PRIO 10: every lock that concerns this link, with source and time, and where it is changed
        lines.append(s('rtl_detail_title'))
        lines += ['  ' + line for line in locks_model.link_lines(self._snap.get('locks'), peer['call'], s)] \
            or ['  ' + s('rtl_none')]
        lines += [
            'Stat: ' + '  '.join(f'{k}={v}' for k, v in peer['stats'].items()),
            f"{s('rt_last_message')}: {lpm.error_text(peer['last_error'], s) or '-'}",
        ]
        if peer.get('connect_tries'):
            lines.append(s('rt_link_detail_tries').format(tries=peer['connect_tries'],
                                                         pause=peer.get('pause_left', 0)))
        routes = []
        for node in self._snap.get('nodes', []):
            for route in node['routes']:
                if route['peer'] == peer['call'] and route['port_id'] == peer['port_id']:
                    routes.append(f"  {node['alias'] + ':' if node['alias'] else ''}{node['call']:<9} "
                                  f"q={fmt_ms(route['route_quality'])}ms total={fmt_ms(route['quality'])}ms "
                                  f"hops={route['lt']} timeout={route['timeout']}min rep={route['reported']}")
        lines.append(s('rt_link_detail_dests').format(num=len(routes)))
        lines += routes
        self._detail.set_text('\n'.join(lines))

    # ---- PRIO 112: requests of the quiet link probe -------------------------------------------
    def tasker(self) -> bool:
        """ while the tab is shown: linkprobe.requests every COUNT_EVERY_S (without answer: the old count kept,
            asked again after the growing wait) """
        now = time.monotonic()
        if self._req_ticket or now < self._req_next or not self._req_again.due():
            return False
        ask_async = getattr(self._win, 'ask_async', None)   # the window's own wrapper of core_query_async
        if not callable(ask_async):
            return False
        self._req_next = now + lpm.COUNT_EVERY_S
        self._req_ticket = -1                       # sent; an answer may come before the ticket
        ticket = ask_async('linkprobe.requests', self._requests_done) or 0
        if self._req_ticket == -1:
            self._req_ticket = ticket
        return False

    def _requests_done(self, ok, _error, value):
        self._req_ticket = 0
        if not ok or not isinstance(value, (list, tuple)):
            self._req_again.failed()
            return
        self._req_again.answered()
        self.show_requests(len(value))

    def show_requests(self, count: int):
        """ the button 'Requests (n)' only while n > 0 """
        self._req_n = int(count)
        try:
            if self._req_n > 0:
                self._req_btn.configure(text=self._getTabStr('lp_btn_requests').format(n=self._req_n))
                if not self._req_btn.winfo_manager():
                    self._req_btn.pack(side=tk.LEFT, padx=2, after=self._unlock_btn)
            else:
                self._req_btn.pack_forget()
        except tk.TclError:
            pass

    def _open_requests(self):
        opener = getattr(self._win, 'open_linkprobe', None)
        if callable(opener):
            opener(requests=True)

    def _measure(self):
        peer = self._selected_peer()
        if peer:
            self._win.command('routing.measure', call=peer['call'], port_id=peer['port_id'])
            self._win.set_status(self._getTabStr('rt_done_measure').format(call=peer['call']))

    def _disconnect(self):
        peer = self._selected_peer()
        if peer:
            self._win.command('routing.disconnect', call=peer['call'], port_id=peer['port_id'])
            self._win.set_status(self._getTabStr('rt_done_disconnect').format(call=peer['call']))

    def _share_unlock(self):
        """NETROM-107: lift the lock for a shared AXIP address by hand (engine action, like ROUTING UNLOCK)"""
        s = self._getTabStr
        peer = self._selected_peer()
        if peer is None or not share_model.is_locked(peer):
            return
        if not messagebox.askyesno(s('rt_btn_share_unlock'), s('rt_share_ask_unlock').format(call=peer['call']),
                                   default='no', parent=self):
            return
        self._win.command('routing.axip_unlock', call=peer['call'], port_id=peer['port_id'])
        self._win.set_status(s('rt_done_share_unlock').format(call=peer['call']))

    def _toggle_enabled(self):
        peer = self._selected_peer()
        if peer is None or not self._win.has_routing() or peer['internal']:
            return
        if is_auto_link(peer, self._snap):      # not in the config: store it as disabled link
            self._auto_off(peer)
            return
        new = not peer['enabled']
        text = self._getTabStr('rt_done_enabled' if new else 'rt_done_disabled').format(call=peer['call'])
        self._win.command('routing.link_set', done_text=text, call=peer['call'], port_id=peer['port_id'],
                          values={'enabled': bool(new)})

    def _auto_off(self, peer):
        """Switch an automatic link off: it is stored as configured, disabled link (a configured
        link always wins, so autorouting does not take the station again). Switching it on again
        is 'Link on/off' on that configured link; deleting it in the configuration releases it."""
        s = self._getTabStr
        if not messagebox.askyesno(s('rt_btn_enable_toggle'), s('rt_ask_auto_off').format(call=peer['call']),
                                   parent=self):
            return
        self._win.command('routing.link_put', done_text=s('rt_done_auto_off').format(call=peer['call']),
                          link=dict(getNew_link_cfg(), **link_off_from_auto(peer)), orig=None)

    def _take_auto(self):
        """Automatic link -> configured link: the link dialog, prefilled with call, port and
        type; saving stores it (routing.link_put), the configured link then replaces the auto link."""
        peer = self._selected_peer()
        if peer is None or not self._win.has_routing():
            return
        if not is_auto_link(peer, self._snap):
            self._win.set_status(self._getTabStr('rt_auto_already_configured').format(call=peer['call']))
            return
        link = dict(getNew_link_cfg(), **link_from_auto(peer))
        configured = [p for p in self._snap.get('peers', []) if not is_auto_link(p, self._snap)]
        LinkDialog(self, self._win.port_choices(), link, self._store_link,
                   [dict(call=p['call'], port_id=p['port_id']) for p in configured], self._win.add_win_gc,
                   new=True, link_calls=[p['call'] for p in configured])

    def _store_link(self, _orig, link):
        if not self._win.has_routing():
            return
        self._win.command('routing.link_put', done_text=self._getTabStr('rt_done_link_saved').format(call=link['call']),
                          link=dict(link), orig=None)

    def _set_quality(self):
        """ROUTES <call> QUAL= (THENET links): runtime only, through the worker queue."""
        peer = self._selected_peer()
        if peer is None or not self._win.has_routing():
            return
        value = ask_integer(self._getTabStr('rt_btn_quality'),
                            self._getTabStr('rt_ask_quality').format(call=peer['call']),
                            minvalue=10, maxvalue=255, parent=self)
        if value is None:
            return
        self._win.command('routing.peer_l4para', call=peer['call'], port_id=peer['port_id'], quality=int(value))
        self._win.set_status(self._getTabStr('rt_done_quality').format(call=peer['call'], q=value))
