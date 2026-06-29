import time
import tkinter as tk
from tkinter import ttk

from cfg.constant import COLOR_MAP
from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab


class DashboardFrame(ttk.Frame):
    COLORS = {
        'green': '#18cf00',
        'yellow': '#dec104',
        'red': '#e30e0e',
        'gray': '#808080',
        'cyan': '#00bcd4',
        'white': '#ffffff',
    }

    def __init__(self, master, routing_engine, parent_win):
        super().__init__(master)
        self._routing_engine = routing_engine
        self._parent_win = parent_win
        fg, bg = COLOR_MAP.get(parent_win.style_name, ('#000000', '#d9d9d9'))
        self._bg = bg
        self._fg = fg
        self._getTabStr = lambda sk: get_strTab(sk, POPT_CFG.get_guiCFG_language())

        self._build_ui()

    def _build_ui(self):
        main = ttk.Frame(self, padding=10)
        main.pack(fill=tk.BOTH, expand=True)
        main.grid_columnconfigure(0, weight=1)
        main.grid_columnconfigure(1, weight=1)

        self._status_text = tk.Text(main, height=10, width=50, bg=self._bg, fg=self._fg,
                                     relief=tk.FLAT, font=('Courier', 10))
        self._status_text.grid(row=0, column=0, columnspan=2, sticky='nsew', pady=(0, 10))

        for name, hex_color in self.COLORS.items():
            self._status_text.tag_configure(name, foreground=hex_color)
        self._status_text.tag_configure('bold', font=('Courier', 10, 'bold'))
        self._status_text.configure(state=tk.DISABLED)

        stats_frame = ttk.LabelFrame(main, text=self._getTabStr('statistic'))
        stats_frame.grid(row=1, column=0, sticky='nsew', padx=(0, 5))
        stats_frame.grid_columnconfigure(0, weight=1)
        stats_frame.grid_columnconfigure(1, weight=1)

        self._stat_labels = {}
        stat_fields = [
            ('frames_rx', 'Frames RX'),
            ('frames_tx', 'Frames TX'),
            ('frames_dropped', 'Dropped'),
            ('routes_bridged', 'Bridged'),
            ('ip_forwarded', 'IP Fwd'),
            ('linkcheck_sent', 'LChk TX'),
        ]
        for i, (key, label) in enumerate(stat_fields):
            row, col = divmod(i, 2)
            lbl = ttk.Label(stats_frame, text=f"{label}:")
            lbl.grid(row=row, column=col * 2, sticky='w', padx=5, pady=1)
            val = ttk.Label(stats_frame, text='0')
            val.grid(row=row, column=col * 2 + 1, sticky='e', padx=5, pady=1)
            self._stat_labels[key] = val

        proto_frame = ttk.LabelFrame(main, text=self._getTabStr('protocols'))
        proto_frame.grid(row=1, column=1, sticky='nsew', padx=(5, 0))
        proto_frame.grid_columnconfigure(0, weight=1)

        mini_frame = ttk.Frame(self)
        mini_frame.pack(fill=tk.X, padx=10, pady=(0, 10))
        ttk.Label(mini_frame, text=self._getTabStr('mh_list')).pack(side=tk.LEFT, padx=(0, 5))
        self._mh_count_label = ttk.Label(mini_frame, text='0', foreground=self.COLORS['gray'])
        self._mh_count_label.pack(side=tk.LEFT, padx=5)
        ttk.Label(mini_frame, text='|').pack(side=tk.LEFT, padx=5)
        ttk.Label(mini_frame, text=self._getTabStr('local_links')).pack(side=tk.LEFT, padx=(0, 5))
        self._ll_count_label = ttk.Label(mini_frame, text='0', foreground=self.COLORS['gray'])
        self._ll_count_label.pack(side=tk.LEFT, padx=5)
        ttk.Label(mini_frame, text='|').pack(side=tk.LEFT, padx=5)
        ttk.Label(mini_frame, text='ARP').pack(side=tk.LEFT, padx=(0, 5))
        self._arp_count_label = ttk.Label(mini_frame, text='0', foreground=self.COLORS['gray'])
        self._arp_count_label.pack(side=tk.LEFT, padx=5)
        ttk.Label(mini_frame, text='|').pack(side=tk.LEFT, padx=5)
        ttk.Label(mini_frame, text='IP').pack(side=tk.LEFT, padx=(0, 5))
        self._ip_count_label = ttk.Label(mini_frame, text='0', foreground=self.COLORS['gray'])
        self._ip_count_label.pack(side=tk.LEFT, padx=5)

        self._refresh()

    def _build_status_box(self, title, items):
        width = 56
        top = '┌' + '─' * width + '┐'
        hdr = '│ ' + title.center(width - 2) + ' │'
        sep = '│' + '─' * width + '│'
        lines = [top, hdr, sep]
        for key, val, color in items:
            line = f"{key}: {val}"
            lines.append((line[:width].ljust(width), color))
        bot = '└' + '─' * width + '┘'
        lines.append(bot)
        return lines

    def _refresh(self):
        if not self._routing_engine:
            return
        status = self._routing_engine.get_status()
        stats = status.get('stats', {})
        running = status.get('running', False)
        ipr = status.get('ip_routing', {})

        self._status_text.configure(state=tk.NORMAL)
        self._status_text.delete(1.0, tk.END)

        eng_color = 'green' if running else 'red'
        eng_status = 'RUNNING' if running else 'STOPPED'
        items = [
            ('Engine', eng_status, eng_color),
            ('Frames RX/TX', f"{stats.get('frames_rx', 0)} / {stats.get('frames_tx', 0)}", 'cyan'),
            ('Dropped/Errors', f"{stats.get('frames_dropped', 0)} / {stats.get('errors', 0)}",
             'red' if stats.get('errors', 0) > 0 else 'gray'),
            ('Bridged/Filtered', f"{stats.get('routes_bridged', 0)} / {stats.get('routes_filtered', 0)}", 'cyan'),
            ('IP Routing', 'ON' if ipr.get('enabled', False) else 'OFF',
             'green' if ipr.get('enabled', False) else 'gray'),
            ('IP Fwd/ARP', f"{stats.get('ip_forwarded', 0)} / {stats.get('ip_arp_sent', 0)}", 'cyan'),
            ('LinkCheck', f"TX: {stats.get('linkcheck_sent', 0)} | TO: {stats.get('linkcheck_timeout', 0)}",
             'yellow' if stats.get('linkcheck_timeout', 0) > 0 else 'green'),
        ]
        proto_list = status.get('protocols', {})
        for pname, pstat in proto_list.items():
            if isinstance(pstat, dict):
                enabled = pstat.get('enabled', False)
                color = 'green' if enabled else 'gray'
                items.append((pname, 'ON' if enabled else 'OFF', color))

        for line_data in self._build_status_box('Routing Status', items):
            if isinstance(line_data, tuple):
                line, color = line_data
                self._status_text.insert(tk.END, line + '\n', color)
            else:
                self._status_text.insert(tk.END, line_data + '\n', 'white')
        self._status_text.configure(state=tk.DISABLED)

        for key, lbl in self._stat_labels.items():
            lbl.configure(text=str(stats.get(key, 0)))

        mh_count = 0
        ll_count = 0
        if hasattr(self._routing_engine, 'filter'):
            mh_count = len(self._routing_engine.filter.get_mh_list())
            ll_count = len(self._routing_engine.filter.get_local_links())
        arp_count = len(ipr.get('arp_cache', []))
        ip_count = len(ipr.get('routes', []))

        self._mh_count_label.configure(text=str(mh_count),
                                       foreground=self.COLORS['green'] if mh_count > 0 else self.COLORS['gray'])
        self._ll_count_label.configure(text=str(ll_count),
                                       foreground=self.COLORS['green'] if ll_count > 0 else self.COLORS['gray'])
        self._arp_count_label.configure(text=str(arp_count),
                                        foreground=self.COLORS['green'] if arp_count > 0 else self.COLORS['gray'])
        self._ip_count_label.configure(text=str(ip_count),
                                       foreground=self.COLORS['green'] if ip_count > 0 else self.COLORS['gray'])

    def tasker(self):
        self._refresh()
