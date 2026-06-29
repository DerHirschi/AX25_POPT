import tkinter as tk
from tkinter import ttk

from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab


class RoutingSettings(ttk.Frame):
    def __init__(self, tabctl, root_win=None):
        super().__init__(tabctl)
        self._root_win = root_win
        self._getTabStr = lambda sk: get_strTab(sk, POPT_CFG.get_guiCFG_language())
        self._build_ui()

    def _build_ui(self):
        self._notebook = ttk.Notebook(self)
        self._notebook.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)

        self._general_tab = self._build_general()
        self._protocol_tab = self._build_protocols()
        self._links_tab = self._build_links()
        self._ip_tab = self._build_ip()

        self._notebook.add(self._general_tab, text=self._getTabStr('general').ljust(12))
        self._notebook.add(self._protocol_tab, text=self._getTabStr('protocols').ljust(12))
        self._notebook.add(self._links_tab, text=self._getTabStr('links').ljust(12))
        self._notebook.add(self._ip_tab, text='IP'.ljust(12))

    def _build_general(self):
        frame = ttk.Frame(self._notebook, padding=15)
        frame.grid_columnconfigure(0, weight=1)
        frame.grid_columnconfigure(1, weight=1)

        rf = ttk.LabelFrame(frame, text=self._getTabStr('routing'))
        rf.grid(row=0, column=0, columnspan=2, sticky='ew', pady=(0, 10))
        rf.grid_columnconfigure(1, weight=1)

        self._routing_enabled = tk.BooleanVar(value=True)
        ttk.Checkbutton(rf, text=self._getTabStr('enable_routing'),
                        variable=self._routing_enabled).grid(row=0, column=0, columnspan=2, sticky='w', pady=3)

        ttk.Label(rf, text=self._getTabStr('autorouting')).grid(row=1, column=0, sticky='w', padx=(15, 5), pady=3)
        self._autorouting = tk.BooleanVar(value=True)
        ttk.Checkbutton(rf, text='', variable=self._autorouting).grid(row=1, column=1, sticky='w', pady=3)

        ttk.Label(rf, text=self._getTabStr('mh_autolink')).grid(row=2, column=0, sticky='w', padx=(15, 5), pady=3)
        self._mh_autolink = tk.BooleanVar(value=True)
        ttk.Checkbutton(rf, text='', variable=self._mh_autolink).grid(row=2, column=1, sticky='w', pady=3)

        nf = ttk.LabelFrame(frame, text=self._getTabStr('intervals'))
        nf.grid(row=1, column=0, columnspan=2, sticky='ew', pady=(0, 10))
        nf.grid_columnconfigure(1, weight=1)

        ttk.Label(nf, text=self._getTabStr('linkcheck_interval')).grid(row=0, column=0, sticky='w', padx=(0, 5), pady=3)
        self._linkcheck_int = tk.StringVar(value='60')
        ttk.Spinbox(nf, from_=10, to=600, increment=10, textvariable=self._linkcheck_int, width=10).grid(row=0, column=1, sticky='w', pady=3)

        ttk.Label(nf, text=self._getTabStr('mh_age_out')).grid(row=1, column=0, sticky='w', padx=(0, 5), pady=3)
        self._mh_age_int = tk.StringVar(value='300')
        ttk.Spinbox(nf, from_=30, to=3600, increment=30, textvariable=self._mh_age_int, width=10).grid(row=1, column=1, sticky='w', pady=3)

        af = ttk.LabelFrame(frame, text=f"MH {self._getTabStr('conditions')}")
        af.grid(row=2, column=0, columnspan=2, sticky='ew', pady=(0, 10))
        af.grid_columnconfigure(1, weight=1)

        ttk.Label(af, text=self._getTabStr('min_heard_count')).grid(row=0, column=0, sticky='w', padx=(0, 5), pady=3)
        self._min_heard = tk.StringVar(value='3')
        ttk.Spinbox(af, from_=1, to=100, textvariable=self._min_heard, width=10).grid(row=0, column=1, sticky='w', pady=3)

        ttk.Label(af, text=self._getTabStr('min_heard_window')).grid(row=1, column=0, sticky='w', padx=(0, 5), pady=3)
        self._min_window = tk.StringVar(value='3600')
        ttk.Spinbox(af, from_=60, to=86400, increment=60, textvariable=self._min_window, width=10).grid(row=1, column=1, sticky='w', pady=3)

        return frame

    def _build_protocols(self):
        frame = ttk.Frame(self._notebook, padding=15)

        rf = ttk.LabelFrame(frame, text='NET/ROM')
        rf.pack(fill=tk.X, pady=(0, 10))

        fields = {}
        for i, (label, key, default) in enumerate([
            (self._getTabStr('node_call'), 'nr_node_call', 'N0CALL-15'),
            (self._getTabStr('alias'), 'nr_alias', 'POPT'),
            ('Quality', 'nr_quality', '200'),
            ('TTL', 'nr_ttl', '5'),
            (self._getTabStr('broadcast_timer'), 'nr_brd_timer', '600'),
        ]):
            ttk.Label(rf, text=label).grid(row=i, column=0, sticky='w', padx=(0, 5), pady=2)
            var = tk.StringVar(value=default)
            ttk.Entry(rf, textvariable=var, width=15).grid(row=i, column=1, sticky='w', pady=2)
            fields[key] = var
        self._nr_fields = fields

        inp_frame = ttk.LabelFrame(frame, text='INP')
        inp_frame.pack(fill=tk.X, pady=(0, 10))

        for i, (label, key, default) in enumerate([
            ('RTT (ms)', 'inp_rtt', '5000'),
            (self._getTabStr('max_hops'), 'inp_hops', '15'),
            (self._getTabStr('poison_reverse'), 'inp_poison', '1'),
        ]):
            ttk.Label(inp_frame, text=label).grid(row=i, column=0, sticky='w', padx=(0, 5), pady=2)
            var = tk.StringVar(value=default)
            ttk.Entry(inp_frame, textvariable=var, width=10).grid(row=i, column=1, sticky='w', pady=2)
            fields['inp_' + key.split('_', 1)[1]] = var
        self._inp_fields = {k: v for k, v in fields.items() if k.startswith('inp_')}

        ff = ttk.LabelFrame(frame, text='FlexNet')
        ff.pack(fill=tk.X, pady=(0, 10))

        self._fn_enabled = tk.BooleanVar(value=True)
        ttk.Checkbutton(ff, text=self._getTabStr('enabled'),
                        variable=self._fn_enabled).grid(row=0, column=0, sticky='w', padx=5, pady=2)
        self._fn_ssid = tk.BooleanVar(value=True)
        ttk.Checkbutton(ff, text=self._getTabStr('ssid_routing'),
                        variable=self._fn_ssid).grid(row=1, column=0, sticky='w', padx=5, pady=2)

        rrf = ttk.LabelFrame(frame, text='ROSE / X.25')
        rrf.pack(fill=tk.X, pady=(0, 10))

        for i, (label, key, default) in enumerate([
            ('X.121 Address', 'rose_x121', ''),
            ('Window Size', 'rose_window', '4'),
            ('Packet Size', 'rose_packet', '256'),
        ]):
            ttk.Label(rrf, text=label).grid(row=i, column=0, sticky='w', padx=(0, 5), pady=2)
            var = tk.StringVar(value=default)
            ttk.Entry(rrf, textvariable=var, width=15).grid(row=i, column=1, sticky='w', pady=2)
            fields[key] = var

        self._proto_fields = fields
        return frame

    def _build_links(self):
        frame = ttk.Frame(self._notebook, padding=15)
        frame.grid_columnconfigure(0, weight=1)

        lf = ttk.LabelFrame(frame, text=self._getTabStr('local_links'))
        lf.grid(row=0, column=0, sticky='nsew', pady=(0, 10))
        frame.grid_rowconfigure(0, weight=1)

        self._links_tree = ttk.Treeview(lf, show='headings', height=8)
        link_scroll = ttk.Scrollbar(lf, orient=tk.VERTICAL, command=self._links_tree.yview)
        self._links_tree.configure(yscrollcommand=link_scroll.set)

        self._links_columns = [
            ('callsign', self._getTabStr('callsign'), 100),
            ('port', 'Port', 50),
            ('quality', self._getTabStr('quality'), 70),
            ('broadcast', self._getTabStr('broadcast'), 80),
            ('via', self._getTabStr('via'), 90),
        ]
        self._links_tree['columns'] = [c[0] for c in self._links_columns]
        for cid, cname, width in self._links_columns:
            self._links_tree.heading(cid, text=cname)
            self._links_tree.column(cid, width=width, anchor='w')

        self._links_tree.grid(row=0, column=0, sticky='nsew')
        link_scroll.grid(row=0, column=1, sticky='ns')
        lf.grid_columnconfigure(0, weight=1)
        lf.grid_rowconfigure(0, weight=1)

        bf = ttk.Frame(lf)
        bf.grid(row=1, column=0, columnspan=2, pady=5)
        ttk.Button(bf, text=self._getTabStr('add'), command=self._add_local_link).pack(side=tk.LEFT, padx=2)
        ttk.Button(bf, text=self._getTabStr('delete'), command=self._del_local_link).pack(side=tk.LEFT, padx=2)

        return frame

    def _build_ip(self):
        frame = ttk.Frame(self._notebook, padding=15)

        enf = ttk.LabelFrame(frame, text=self._getTabStr('enabled'))
        enf.pack(fill=tk.X, pady=(0, 10))

        self._ip_enabled = tk.BooleanVar(value=False)
        ttk.Checkbutton(enf, text=self._getTabStr('enable_ip_routing'),
                        variable=self._ip_enabled).pack(anchor='w', padx=10, pady=5)

        cf = ttk.LabelFrame(frame, text=self._getTabStr('cache'))
        cf.pack(fill=tk.X, pady=(0, 10))
        cf.grid_columnconfigure(1, weight=1)

        ttk.Label(cf, text=self._getTabStr('arp_timeout')).grid(row=0, column=0, sticky='w', padx=(0, 5), pady=3)
        self._arp_timeout = tk.StringVar(value='300')
        ttk.Spinbox(cf, from_=10, to=3600, increment=30, textvariable=self._arp_timeout, width=10).grid(row=0, column=1, sticky='w', pady=3)

        ttk.Label(cf, text=self._getTabStr('arp_limit')).grid(row=1, column=0, sticky='w', padx=(0, 5), pady=3)
        self._arp_limit = tk.StringVar(value='100')
        ttk.Spinbox(cf, from_=1, to=1000, textvariable=self._arp_limit, width=10).grid(row=1, column=1, sticky='w', pady=3)

        ttk.Label(cf, text=self._getTabStr('arp_interval')).grid(row=2, column=0, sticky='w', padx=(0, 5), pady=3)
        self._arp_interval = tk.StringVar(value='60')
        ttk.Spinbox(cf, from_=10, to=600, increment=10, textvariable=self._arp_interval, width=10).grid(row=2, column=1, sticky='w', pady=3)

        return frame

    def _add_local_link(self):
        win = tk.Toplevel(self._root_win)
        win.title(self._getTabStr('add_local_link'))
        win.geometry('300x200')
        f = ttk.Frame(win, padding=15)
        f.pack(fill=tk.BOTH, expand=True)

        fields = {}
        for i, (label, key) in enumerate([
            (self._getTabStr('callsign'), 'call'),
            ('Port', 'port'),
            (self._getTabStr('quality'), 'qual'),
        ]):
            ttk.Label(f, text=label).grid(row=i, column=0, sticky='w', pady=3)
            var = tk.StringVar()
            ttk.Entry(f, textvariable=var, width=20).grid(row=i, column=1, pady=3)
            fields[key] = var

        def _do_add():
            call = fields['call'].get().upper()
            if call:
                self._links_tree.insert('', 'end', values=(
                    call,
                    fields['port'].get() or '0',
                    fields['qual'].get() or '100',
                    self._getTabStr('yes'),
                    '',
                ))
            win.destroy()

        ttk.Button(f, text=self._getTabStr('ok'), command=_do_add).grid(row=3, column=0, columnspan=2, pady=10)

    def _del_local_link(self):
        sel = self._links_tree.selection()
        if sel:
            self._links_tree.delete(sel[0])

    def save_config(self):
        cfg = POPT_CFG.get_CFG_routing()
        old = dict(cfg)
        cfg['enabled'] = self._routing_enabled.get()
        cfg['autorouting']['enabled'] = self._autorouting.get()
        cfg['linkcheck']['interval'] = int(self._linkcheck_int.get())
        cfg['mh_list']['autolink'] = self._mh_autolink.get()
        cfg['mh_list']['age_limit'] = int(self._mh_age_int.get())
        cfg['mh_list']['min_heard_count'] = int(self._min_heard.get())
        cfg['mh_list']['min_heard_window'] = int(self._min_window.get())
        cfg['netrom']['node_call'] = self._nr_fields.get('nr_node_call', tk.StringVar()).get()
        cfg['netrom']['node_alias'] = self._nr_fields.get('nr_alias', tk.StringVar()).get()
        cfg['netrom']['default_quality'] = int(self._nr_fields.get('nr_quality', tk.StringVar(value='200')).get())
        cfg['netrom']['ttl_default'] = int(self._nr_fields.get('nr_ttl', tk.StringVar(value='5')).get())
        cfg['netrom']['broadcast_interval'] = int(self._nr_fields.get('nr_brd_timer', tk.StringVar(value='600')).get())
        cfg['netrom']['autorouting'] = self._autorouting.get()
        cfg['inp']['max_trip_time'] = int(self._inp_fields.get('inp_rtt', tk.StringVar(value='5000')).get())
        cfg['inp']['max_hops'] = int(self._inp_fields.get('inp_hops', tk.StringVar(value='15')).get())
        cfg['inp']['poison_reverse'] = bool(int(self._inp_fields.get('inp_poison', tk.StringVar(value='1')).get()))
        cfg['flexnet']['enabled'] = self._fn_enabled.get()
        cfg['flexnet']['ssid_routing'] = self._fn_ssid.get()
        cfg['rose']['x121_address'] = self._proto_fields.get('rose_x121', tk.StringVar()).get()
        cfg['rose']['window_size'] = int(self._proto_fields.get('rose_window', tk.StringVar(value='4')).get())
        cfg['rose']['packet_size'] = int(self._proto_fields.get('rose_packet', tk.StringVar(value='256')).get())
        cfg['ip_routing']['enabled'] = self._ip_enabled.get()
        cfg['ip_routing']['arp_cache_timeout'] = int(self._arp_timeout.get())
        cfg['ip_routing']['arp_cache_limit'] = int(self._arp_limit.get())
        cfg['ip_routing']['arp_request_interval'] = int(self._arp_interval.get())
        POPT_CFG.set_CFG_routing(cfg)
        return cfg != old
