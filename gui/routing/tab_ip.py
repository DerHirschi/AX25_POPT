"""Area 'IP': IP routes (automatic/static, source), ARP, INP announcements with the reason of
rejection, MIB and PoPT counters, drops and events, kernel interface (status and setup
hint) and PING. All values come from IpService.snapshot() in the published snapshot."""
import getpass
import ipaddress
import sys
import tkinter as tk
from tkinter import ttk

from cfg.popt_config import POPT_CFG
from core.routing.ip.ip_codec import ip2int
from fnc.str_fnc import get_strTab
from gui.routing.common import SortableTree, LogText, fmt_clock, fmt_bytes
from gui.routing.node_menu import table_calls
from gui.gui_classes.row_menu_model import call_from_shown
from gui.guiMain.ui_access import mirror_of

ROUTE_COLUMNS = [('dest', 'rt_col_dest', 130), ('iface', 'rt_col_iface', 80, tk.CENTER),
                 ('gw', 'Gateway', 110), ('metric', 'Metric', 55, tk.CENTER),
                 ('kind', 'rt_col_kind', 80, tk.CENTER), ('source', 'rt_col_source', 100)]
ARP_COLUMNS = [('ip', 'IP', 110), ('iface', 'rt_col_iface', 80, tk.CENTER), ('call', 'Call', 90),
               ('digis', 'Digis', 100), ('mode', 'Mode', 50, tk.CENTER), ('pub', 'Publish', 60, tk.CENTER),
               ('timer', 'Timer', 60, tk.CENTER), ('kind', 'rt_col_kind', 80, tk.CENTER)]
ANN_COLUMNS = [('call', 'Node', 100), ('ip', 'rt_col_announced', 130), ('state', 'rt_col_state', 90, tk.CENTER),
               ('shared', 'rt_col_shared_with', 200), ('reason', 'rt_col_reason', 300)]
COUNTER_COLUMNS = [('name', 'rt_col_counter', 200), ('value', 'rt_col_value', 100, tk.E)]
ARP_MODES = ('DG', 'DG', 'VC')


class _IpPage(ttk.Frame):
    parts = ('ip',)

    def __init__(self, master, window):
        super().__init__(master)
        self._getTabStr = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())
        self._win = window


class RoutesPage(_IpPage):
    def __init__(self, master, window):
        super().__init__(master, window)
        self._info = ttk.Label(self, text='')
        self._info.pack(anchor='w', padx=4, pady=4)
        self.table = SortableTree(self, ROUTE_COLUMNS, height=16)
        self.table.row_menu([('copy', 'rt_copy_ip', 'dest'), ('copy', 'rt_copy_gw', 'gw'),
                             ('copy_rows', 'rm_copy_rows')])
        self.table.pack(fill=tk.BOTH, expand=True, padx=4)

    def update_snapshot(self, snap):
        s = self._getTabStr
        ip = snap.get('ip', {})
        routes = ip.get('routes', [])
        self._info.configure(text=s('rt_ip_routes_info').format(
            my_ip=ip.get('my_ip') or '-', autoipr=ip.get('autoipr', ''), num=len(routes),
            auto=sum(1 for r in routes if r.get('auto'))))
        self.table.set_rows([(f"{r['dest']}/{r['bits']}", (
            f"{r['dest']}/{r['bits']}", r['iface'], r['gateway'] or '-', r['metric'],
            s('rt_auto') if r.get('auto') else s('rt_static'), r.get('source') or ''),
            ('up' if r.get('auto') else 'static',)) for r in routes])


class ArpPage(_IpPage):
    def __init__(self, master, window):
        super().__init__(master, window)
        self.table = SortableTree(self, ARP_COLUMNS, height=16)
        self.table.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)
        self.on_ping = None             # set by IpTabs: ping(ip text)
        self.table.row_menu([('action', 'rt_btn_ping', self._ping), ('sep',)] +
                            table_calls(window, self.table) +                           # PRIO 149 stage 2
                            [('sep',), ('copy', 'rt_copy_ip', 'ip'), ('copy', 'rm_copy_call', 'call'),
                             ('copy_rows', 'rm_copy_rows')])

    def _ping(self, iid: str):
        if self.on_ping is not None:
            self.on_ping(iid.split('@', 1)[0])

    def update_snapshot(self, snap):
        s = self._getTabStr
        self.table.set_rows([(f"{a['ip']}@{a['iface']}", (
            a['ip'], a['iface'], a['call'], ' '.join(a.get('digis', [])), ARP_MODES[int(a.get('mode', 0)) % 3],
            '+' if a.get('publish') else '', a.get('timer', ''), s('rt_auto') if a.get('auto') else s('rt_static')),
            ('up' if a.get('auto') else 'static',)) for a in snap.get('ip', {}).get('arp', [])])


class AnnouncementsPage(_IpPage):
    def __init__(self, master, window):
        super().__init__(master, window)
        ttk.Label(self, text=self._getTabStr('rt_hint_announcements'), wraplength=900,
                  justify=tk.LEFT).pack(anchor='w', padx=4, pady=4)
        self.table = SortableTree(self, ANN_COLUMNS, height=14)
        self.table.row_menu(table_calls(window, self.table) + [('sep',),                # PRIO 149 stage 2
                             ('copy', 'rm_copy_call', 'call', call_from_shown), ('copy', 'rt_copy_ip', 'ip'),
                             ('copy_rows', 'rm_copy_rows')])
        self.table.pack(fill=tk.BOTH, expand=True, padx=4)

    def update_snapshot(self, snap):
        s = self._getTabStr
        ip = snap.get('ip', {})
        rows = []
        for item in ip.get('announcements', []):
            used, standby = item.get('used'), item.get('standby')
            state = s('rt_used') if used else (s('rt_ip_standby') if standby else s('rt_rejected'))
            tag = 'up' if used else ('wait' if standby else 'down')
            rows.append((item['call'], (item['call'], item['ip'], state, ' '.join(item.get('shared_with', [])),
                                        item.get('reason', '')), (tag,)))
        self.table.set_rows(rows)


class CountersPage(_IpPage):
    def __init__(self, master, window):
        super().__init__(master, window)
        s = self._getTabStr
        pane = ttk.PanedWindow(self, orient=tk.HORIZONTAL)
        pane.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)
        left = ttk.Frame(pane)
        ttk.Label(left, text=s('rt_ip_mib')).pack(anchor='w')
        self.mib = SortableTree(left, COUNTER_COLUMNS, height=12)
        self.mib.pack(fill=tk.BOTH, expand=True)
        ttk.Label(left, text=s('rt_ip_popt_counters')).pack(anchor='w', pady=(6, 0))
        self.counters = SortableTree(left, COUNTER_COLUMNS, height=8)
        self.counters.pack(fill=tk.BOTH, expand=True)
        right = ttk.Frame(pane)
        ttk.Label(right, text=s('rt_ip_drops')).pack(anchor='w')
        self.drops = LogText(right, height=10, max_lines=400)
        self.drops.pack(fill=tk.BOTH, expand=True)
        ttk.Label(right, text=s('rt_ip_events')).pack(anchor='w', pady=(6, 0))
        self.events = LogText(right, height=10, max_lines=400)
        self.events.pack(fill=tk.BOTH, expand=True)
        pane.add(left, weight=1)
        pane.add(right, weight=2)

    def update_snapshot(self, snap):
        ip = snap.get('ip', {})
        self.mib.set_rows([(k, (k, v), ()) for k, v in ip.get('mib', {}).items()])
        self.counters.set_rows([(k, (k, v), ()) for k, v in sorted(ip.get('counters', {}).items())])
        self.drops.set_text('\n'.join(f"{fmt_clock(d['time'])} {d['reason']:<20} {d['text']}"
                                      for d in ip.get('drops', [])))
        self.events.set_text('\n'.join(f"{fmt_clock(e['time'])} {e['text']}" for e in ip.get('events', [])))


class KernelPage(_IpPage):
    """Status of the TUN kernel interface and the one-time root setup (ROADMAP 6.5.5)."""

    def __init__(self, master, window):
        super().__init__(master, window)
        s = self._getTabStr
        frm = ttk.Frame(self, padding=8)
        frm.pack(fill=tk.BOTH, expand=True)
        self._status = ttk.Label(frm, text='', font='TkHeadingFont')
        self._status.pack(anchor='w')
        self._detail = ttk.Label(frm, text='', justify=tk.LEFT)
        self._detail.pack(anchor='w', pady=(4, 8))
        if not sys.platform.startswith('linux'):
            ttk.Label(frm, text=s('rt_kernel_windows'), wraplength=700, justify=tk.LEFT).pack(anchor='w')
            self._setup = None
            return
        ttk.Label(frm, text=s('rt_kernel_setup_title'), wraplength=760, justify=tk.LEFT).pack(anchor='w')
        self._setup = tk.Text(frm, height=6, width=90, font='TkFixedFont', wrap=tk.NONE)
        self._setup.pack(anchor='w', fill=tk.X, pady=4)
        bar = ttk.Frame(frm)
        bar.pack(anchor='w')
        ttk.Button(bar, text=s('rt_btn_copy_commands'), command=self._copy).pack(side=tk.LEFT)
        ttk.Button(bar, text=s('rt_btn_kernel_settings'),
                   command=lambda: self._win.show('config', 'config')).pack(side=tk.LEFT, padx=6)
        ttk.Label(frm, text=s('rt_kernel_setup_note'), wraplength=760, justify=tk.LEFT).pack(anchor='w', pady=4)
        self._commands = ''

    def update_snapshot(self, snap):
        s = self._getTabStr
        ip = snap.get('ip', {})
        kernel = ip.get('kernel', {})
        cfg = (mirror_of(self._win).get_routing_cfg() or {}).get('ip', {})
        k_cfg = cfg.get('kernel', {})
        dev = kernel.get('dev') or k_cfg.get('dev', 'popt0')
        if kernel.get('active'):
            state = s('rt_kernel_active')
        elif kernel.get('error') == 'disabled' or not k_cfg.get('enabled'):
            state = s('rt_kernel_off')
        else:
            state = s('rt_kernel_unavailable')
        self._status.configure(text=f'{dev}: {state}')
        self._detail.configure(text=s('rt_kernel_detail').format(
            exists=s('rt_yes') if kernel.get('exists') else s('rt_no'),
            active=s('rt_yes') if kernel.get('active') else s('rt_no'),
            oper=kernel.get('operstate') or '-', mtu=kernel.get('mtu') or '-',
            rx=fmt_bytes(kernel.get('bytes_rx', 0)), tx=fmt_bytes(kernel.get('bytes_tx', 0)),
            error=kernel.get('error') if kernel.get('error') not in ('', 'disabled', None) else '-'))
        if self._setup is None:
            return
        try:
            user = getpass.getuser()
        except Exception:
            user = '<PoPT-user>'
        popt_ip = ip.get('my_ip', '').split('/')[0] or '<PoPT-IP>'
        host_ip = k_cfg.get('ip') or '<host-ip>'
        try:                                            # network address, e.g. 10.91.4.0/24
            net = str(ipaddress.ip_interface(ip.get('my_ip', '')).network)
        except ValueError:
            net = '<net>/<bits>'
        commands = (f'ip tuntap add dev {dev} mode tun user {user}\n'
                    f'ip addr add {host_ip} peer {popt_ip} dev {dev}\n'
                    f'ip link set {dev} mtu 236 up\n'
                    f'# {s("rt_kernel_host_route")}\n'
                    f'ip route add {net} dev {dev}\n')
        if commands != self._commands:
            self._commands = commands
            self._setup.delete('1.0', tk.END)
            self._setup.insert(tk.END, commands)

    def _copy(self):
        self.clipboard_clear()
        self.clipboard_append(self._commands)
        self._win.set_status(self._getTabStr('rt_done_copied'))


class PingPage(_IpPage):
    """TNN PING: one ICMP echo request per click (traffic on every hop)."""
    parts = ('ip', 'ping')

    def __init__(self, master, window):
        super().__init__(master, window)
        s = self._getTabStr
        bar = ttk.Frame(self)
        bar.pack(fill=tk.X, padx=4, pady=4)
        ttk.Label(bar, text=s('rt_lbl_ping_target')).pack(side=tk.LEFT)
        self._target = tk.StringVar(self)
        entry = ttk.Entry(bar, textvariable=self._target, width=18)
        entry.pack(side=tk.LEFT, padx=4)
        entry.bind('<Return>', lambda _e: self._ping())
        ttk.Button(bar, text=s('rt_btn_ping'), command=self._ping).pack(side=tk.LEFT)
        ttk.Label(bar, text=s('rt_hint_ping')).pack(side=tk.LEFT, padx=12)
        self.log = LogText(self, height=16, max_lines=500)
        self.log.pack(fill=tk.BOTH, expand=True, padx=4)
        self._seq = 0

    def update_snapshot(self, snap):
        lines = []
        for result in snap.get('ping', []):
            if result['seq'] <= self._seq:
                continue
            self._seq = result['seq']
            if result.get('requester') == 'GUI':
                lines.append((result['text'], 'up' if 'unreachable' not in result['text'] else 'down'))
        self.log.append(lines)

    def ping(self, text: str):
        """Ping from another page (ARP context menu): same as typing the address and sending."""
        self._target.set(text)
        self._ping()

    def _ping(self):
        text = self._target.get().strip()
        if not text:
            return
        try:
            ip2int(text)
        except ValueError:
            self._win.set_status(self._getTabStr('rt_err_ip').format(ip=text))
            return

        def done(token, error):
            if error is None:
                self.log.append([(self._getTabStr('rt_ping_sent' if token else 'rt_ping_no_route').format(ip=text),
                                  'off' if token else 'down')])
        self._win.command('routing.ip_ping', target=text, on_done=done)


class IpTabs(ttk.Frame):
    """Sub notebook of the IP area; delegates parts/update_snapshot to the visible page."""
    PAGES = [('routes', 'rt_ip_tab_routes', RoutesPage), ('arp', 'ARP', ArpPage),
             ('announcements', 'rt_ip_tab_announcements', AnnouncementsPage),
             ('counters', 'rt_ip_tab_counters', CountersPage), ('kernel', 'rt_ip_kernel', KernelPage),
             ('ping', 'PING', PingPage)]

    def __init__(self, master, window):
        super().__init__(master)
        self._getTabStr = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())
        self._nb = ttk.Notebook(self)
        self._nb.pack(fill=tk.BOTH, expand=True)
        self._pages = {}
        for key, title, cls in self.PAGES:
            page = cls(self._nb, window)
            self._nb.add(page, text=self._getTabStr(title) if title.startswith('rt_') else title)
            self._pages[key] = page
        self._nb.bind('<<NotebookTabChanged>>', lambda _e: setattr(self, 'dirty', True))
        self.dirty = False
        self._pages['arp'].on_ping = self._ping_from_arp

    def _ping_from_arp(self, ip_text: str):
        self.select_item('ping')
        self._pages['ping'].ping(ip_text)

    def _visible(self):
        try:
            return self._nb.nametowidget(self._nb.select())
        except (tk.TclError, KeyError):
            return None

    @property
    def parts(self):
        page = self._visible()
        return getattr(page, 'parts', ('ip',))

    def update_snapshot(self, snap):
        page = self._visible()
        if page is not None:
            page.update_snapshot(snap)

    def select_item(self, key: str):
        if key in self._pages:
            self._nb.select(self._pages[key])
