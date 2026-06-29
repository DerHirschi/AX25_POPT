import time
import tkinter as tk
from tkinter import ttk, messagebox

from cfg.constant import COLOR_MAP
from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab


class IpArpFrame(ttk.Frame):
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
        paned = ttk.PanedWindow(self, orient=tk.VERTICAL)
        paned.pack(fill=tk.BOTH, expand=True)

        ip_frame = ttk.LabelFrame(paned, text=self._getTabStr('ip_routes'))
        paned.add(ip_frame, weight=1)

        ip_btn_frame = ttk.Frame(ip_frame)
        ip_btn_frame.pack(fill=tk.X, padx=5, pady=5)
        ttk.Button(ip_btn_frame, text=self._getTabStr('add'),
                   command=self._add_ip_route).pack(side=tk.LEFT, padx=2)
        ttk.Button(ip_btn_frame, text=self._getTabStr('delete'),
                   command=self._del_ip_route).pack(side=tk.LEFT, padx=2)
        ttk.Button(ip_btn_frame, text=self._getTabStr('refresh'),
                   command=self._refresh).pack(side=tk.RIGHT, padx=2)

        self._ip_tree = ttk.Treeview(ip_frame, show='headings', height=6)
        ip_scroll_y = ttk.Scrollbar(ip_frame, orient=tk.VERTICAL, command=self._ip_tree.yview)
        ip_scroll_x = ttk.Scrollbar(ip_frame, orient=tk.HORIZONTAL, command=self._ip_tree.xview)
        self._ip_tree.configure(yscrollcommand=ip_scroll_y.set, xscrollcommand=ip_scroll_x.set)

        self._ip_columns = [
            ('network', self._getTabStr('network'), 140),
            ('via_call', self._getTabStr('via'), 90),
            ('port', 'Port', 50),
            ('metric', self._getTabStr('metric'), 60),
            ('proto', self._getTabStr('protocol'), 70),
            ('last_used', self._getTabStr('last_used'), 120),
            ('pkts', self._getTabStr('packets'), 70),
        ]
        self._ip_tree['columns'] = [c[0] for c in self._ip_columns]
        for cid, cname, width in self._ip_columns:
            self._ip_tree.heading(cid, text=cname)
            self._ip_tree.column(cid, width=width, anchor='w')

        self._ip_tree.tag_configure('active', background='#18cf00')
        self._ip_tree.tag_configure('stale', background='#dec104')
        self._ip_tree.tag_configure('inactive', background='#808080')

        self._ip_tree.grid(row=1, column=0, sticky='nsew')
        ip_scroll_y.grid(row=1, column=1, sticky='ns')
        ip_scroll_x.grid(row=2, column=0, sticky='ew')
        ip_frame.grid_rowconfigure(1, weight=1)
        ip_frame.grid_columnconfigure(0, weight=1)

        arp_frame = ttk.LabelFrame(paned, text=f"ARP {self._getTabStr('cache')}")
        paned.add(arp_frame, weight=1)

        arp_btn_frame = ttk.Frame(arp_frame)
        arp_btn_frame.pack(fill=tk.X, padx=5, pady=5)
        ttk.Button(arp_btn_frame, text=self._getTabStr('add'),
                   command=self._add_arp_entry).pack(side=tk.LEFT, padx=2)
        ttk.Button(arp_btn_frame, text=self._getTabStr('delete'),
                   command=self._del_arp_entry).pack(side=tk.LEFT, padx=2)
        ttk.Button(arp_btn_frame, text=self._getTabStr('flush'),
                   command=self._flush_arp).pack(side=tk.LEFT, padx=2)
        ttk.Button(arp_btn_frame, text=self._getTabStr('refresh'),
                   command=self._refresh).pack(side=tk.RIGHT, padx=2)

        self._arp_tree = ttk.Treeview(arp_frame, show='headings', height=6)
        arp_scroll_y = ttk.Scrollbar(arp_frame, orient=tk.VERTICAL, command=self._arp_tree.yview)
        arp_scroll_x = ttk.Scrollbar(arp_frame, orient=tk.HORIZONTAL, command=self._arp_tree.xview)
        self._arp_tree.configure(yscrollcommand=arp_scroll_y.set, xscrollcommand=arp_scroll_x.set)

        self._arp_columns = [
            ('ip', 'IP', 130),
            ('callsign', self._getTabStr('callsign'), 90),
            ('port', 'Port', 50),
            ('last_seen', self._getTabStr('last_seen'), 120),
            ('expired', self._getTabStr('status'), 60),
        ]
        self._arp_tree['columns'] = [c[0] for c in self._arp_columns]
        for cid, cname, width in self._arp_columns:
            self._arp_tree.heading(cid, text=cname)
            self._arp_tree.column(cid, width=width, anchor='w')

        self._arp_tree.tag_configure('active', background='#18cf00')
        self._arp_tree.tag_configure('expired', background='#e30e0e')
        self._arp_tree.tag_configure('aging', background='#dec104')

        self._arp_tree.grid(row=1, column=0, sticky='nsew')
        arp_scroll_y.grid(row=1, column=1, sticky='ns')
        arp_scroll_x.grid(row=2, column=0, sticky='ew')
        arp_frame.grid_rowconfigure(1, weight=1)
        arp_frame.grid_columnconfigure(0, weight=1)

        self._refresh()

    def _refresh(self):
        if not self._routing_engine:
            return

        for item in self._ip_tree.get_children():
            self._ip_tree.delete(item)
        ip_routes = self._routing_engine.get_ip_routes()
        now = time.time()
        for route in ip_routes:
            last_used = route.get('last_used', 0)
            age = now - last_used if last_used else 9999
            tag = 'active' if age < 300 else ('stale' if age < 3600 else 'inactive')
            last_str = time.strftime('%H:%M:%S', time.localtime(last_used)) if last_used else '-'
            self._ip_tree.insert('', 'end', values=(
                route.get('network', ''),
                route.get('via_call', ''),
                route.get('port', ''),
                route.get('metric', ''),
                route.get('proto', ''),
                last_str,
                route.get('packets_forwarded', 0),
            ), tags=(tag,))

        for item in self._arp_tree.get_children():
            self._arp_tree.delete(item)
        arp_cache = self._routing_engine.get_arp_cache()
        for entry in arp_cache:
            expired = entry.get('expired', False)
            last_seen = entry.get('last_seen', 0)
            age = now - last_seen if last_seen else 9999
            if expired:
                tag = 'expired'
            elif age > 240:
                tag = 'aging'
            else:
                tag = 'active'
            last_str = time.strftime('%H:%M:%S', time.localtime(last_seen)) if last_seen else '-'
            self._arp_tree.insert('', 'end', values=(
                entry.get('ip', ''),
                entry.get('callsign', ''),
                entry.get('port', ''),
                last_str,
                self._getTabStr('expired') if expired else self._getTabStr('active'),
            ), tags=(tag,))

    def _add_ip_route(self):
        win = tk.Toplevel(self._parent_win)
        win.title(self._getTabStr('add_ip_route'))
        win.geometry('350x250')
        frame = ttk.Frame(win, padding=15)
        frame.pack(fill=tk.BOTH, expand=True)

        fields = {}
        for i, (label, key) in enumerate([
            ('IP (z.B. 10.0.0.0)', 'ip'),
            ('Mask (z.B. 24)', 'mask'),
            ('Via Callsign', 'via'),
            ('Port', 'port'),
            ('Metric', 'metric'),
        ]):
            ttk.Label(frame, text=label).grid(row=i, column=0, sticky='w', pady=3)
            var = tk.StringVar(value='0' if key in ('mask', 'port', 'metric') else '')
            ttk.Entry(frame, textvariable=var, width=25).grid(row=i, column=1, pady=3)
            fields[key] = var

        def _do_add():
            try:
                self._routing_engine.add_ip_route(
                    ip=fields['ip'].get(),
                    mask=int(fields['mask'].get()),
                    via_call=fields['via'].get().upper(),
                    port=int(fields['port'].get()),
                    metric=int(fields['metric'].get()),
                )
                win.destroy()
                self._refresh()
            except Exception as ex:
                messagebox.showerror('Error', str(ex))

        ttk.Button(frame, text=self._getTabStr('ok'), command=_do_add).grid(row=5, column=0, columnspan=2, pady=10)

    def _del_ip_route(self):
        sel = self._ip_tree.selection()
        if not sel:
            return
        vals = self._ip_tree.item(sel[0], 'values')
        if len(vals) >= 2:
            network = vals[0]
            via = vals[1] if len(vals) > 1 else ''
            if '/' in network:
                ip_part, mask_part = network.split('/')
                try:
                    self._routing_engine.remove_ip_route(ip=ip_part, mask=int(mask_part), via_call=via)
                    self._refresh()
                except Exception as ex:
                    messagebox.showerror('Error', str(ex))

    def _add_arp_entry(self):
        win = tk.Toplevel(self._parent_win)
        win.title(self._getTabStr('add_arp'))
        win.geometry('300x200')
        frame = ttk.Frame(win, padding=15)
        frame.pack(fill=tk.BOTH, expand=True)

        fields = {}
        for i, (label, key) in enumerate([
            ('IP', 'ip'),
            ('Callsign', 'call'),
            ('Port', 'port'),
        ]):
            ttk.Label(frame, text=label).grid(row=i, column=0, sticky='w', pady=3)
            var = tk.StringVar()
            ttk.Entry(frame, textvariable=var, width=20).grid(row=i, column=1, pady=3)
            fields[key] = var

        def _do_add():
            try:
                self._routing_engine.add_arp_entry(
                    ip=fields['ip'].get(),
                    callsign=fields['call'].get().upper(),
                    port=int(fields['port'].get() or 0),
                )
                win.destroy()
                self._refresh()
            except Exception as ex:
                messagebox.showerror('Error', str(ex))

        ttk.Button(frame, text=self._getTabStr('ok'), command=_do_add).grid(row=3, column=0, columnspan=2, pady=10)

    def _del_arp_entry(self):
        sel = self._arp_tree.selection()
        if not sel:
            return
        vals = self._arp_tree.item(sel[0], 'values')
        if vals:
            try:
                self._routing_engine.remove_arp_entry(ip=vals[0])
                self._refresh()
            except Exception as ex:
                messagebox.showerror('Error', str(ex))

    def _flush_arp(self):
        if messagebox.askyesno(self._getTabStr('confirm'), self._getTabStr('flush_arp_confirm')):
            self._routing_engine.flush_arp_cache()
            self._refresh()
