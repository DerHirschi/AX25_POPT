import time
import socket
import struct
import tkinter as tk
from tkinter import ttk, messagebox

from cfg.constant import COLOR_MAP
from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab


class DebugFrame(ttk.Frame):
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

        gen_frame = ttk.LabelFrame(paned, text=self._getTabStr('frame_generator'))
        paned.add(gen_frame, weight=1)

        gf = ttk.Frame(gen_frame, padding=10)
        gf.pack(fill=tk.BOTH, expand=True)
        gf.grid_columnconfigure(1, weight=1)

        fields = {}
        row = 0
        for label, key, default in [
            (self._getTabStr('source'), 'src', 'N0CALL'),
            (self._getTabStr('destination'), 'dst', 'BEACON'),
            ('PID', 'pid', '0xCF'),
            ('Port', 'port', '0'),
            (self._getTabStr('payload_hex'), 'payload', ''),
        ]:
            ttk.Label(gf, text=label).grid(row=row, column=0, sticky='w', padx=(0, 5), pady=3)
            var = tk.StringVar(value=default)
            ttk.Entry(gf, textvariable=var, width=40).grid(row=row, column=1, sticky='ew', pady=3)
            fields[key] = var
            row += 1

        btn_frame = ttk.Frame(gf)
        btn_frame.grid(row=row, column=0, columnspan=2, pady=10)

        def _send_frame():
            try:
                pid_hex = fields['pid'].get().strip()
                pid_int = int(pid_hex, 0)
                payload_hex = fields['payload'].get().replace(' ', '')
                payload = bytes.fromhex(payload_hex) if payload_hex else b''
                frame = {
                    'from_call_str': fields['src'].get().upper(),
                    'to_call_str': fields['dst'].get().upper(),
                    'pid_hex': hex(pid_int),
                    'payload': payload,
                }
                port = int(fields['port'].get())
                self._routing_engine.handle_rx_frame(frame, port)
                self._parent_win._log_debug(f"Frame sent: {fields['src'].get()} -> {fields['dst'].get()} PID={pid_hex} port={port}")
            except Exception as ex:
                messagebox.showerror('Error', str(ex))

        ttk.Button(btn_frame, text=self._getTabStr('send_frame'), command=_send_frame).pack(side=tk.LEFT, padx=5)

        route_frame = ttk.LabelFrame(paned, text=self._getTabStr('route_query'))
        paned.add(route_frame, weight=1)

        rf = ttk.Frame(route_frame, padding=10)
        rf.pack(fill=tk.BOTH, expand=True)
        rf.grid_columnconfigure(1, weight=1)

        ttk.Label(rf, text=self._getTabStr('destination')).grid(row=0, column=0, sticky='w', padx=(0, 5), pady=3)
        self._query_var = tk.StringVar()
        ttk.Entry(rf, textvariable=self._query_var, width=30).grid(row=0, column=1, sticky='w', pady=3)

        self._query_result = tk.Text(rf, height=5, width=60, state=tk.DISABLED)
        self._query_result.grid(row=1, column=0, columnspan=2, pady=5, sticky='ew')

        qbtn_frame = ttk.Frame(rf)
        qbtn_frame.grid(row=2, column=0, columnspan=2, pady=5)

        def _query_route():
            dest = self._query_var.get().strip().upper()
            if not dest:
                return
            result = self._routing_engine.get_best_route(dest)
            self._query_result.configure(state=tk.NORMAL)
            self._query_result.delete(1.0, tk.END)
            if result:
                for k, v in result.items():
                    self._query_result.insert(tk.END, f"  {k}: {v}\n")
            else:
                self._query_result.insert(tk.END, f"  {self._getTabStr('no_route')}: {dest}\n")
            self._query_result.configure(state=tk.DISABLED)

        ttk.Button(qbtn_frame, text=self._getTabStr('query_route'), command=_query_route).pack(side=tk.LEFT, padx=5)

        def _query_ip():
            ip_str = self._query_var.get().strip()
            if not ip_str:
                return
            try:
                raw = socket.inet_aton(ip_str)
                dest_int = struct.unpack('!I', raw)[0]
            except OSError:
                messagebox.showerror('Error', self._getTabStr('invalid_ip'))
                return
            routes = self._routing_engine.get_ip_routes()
            best = None
            best_mask = 0
            for route in routes:
                net_str = route.get('network', '')
                if '/' in net_str:
                    net_ip, net_mask = net_str.split('/')
                    try:
                        net_mask = int(net_mask)
                        raw_net = socket.inet_aton(net_ip)
                        net_int = struct.unpack('!I', raw_net)[0]
                        if (dest_int & (0xFFFFFFFF << (32 - net_mask))) == net_int:
                            if net_mask > best_mask:
                                best = route
                                best_mask = net_mask
                    except (OSError, ValueError):
                        pass
            self._query_result.configure(state=tk.NORMAL)
            self._query_result.delete(1.0, tk.END)
            if best:
                self._query_result.insert(tk.END, f"  {self._getTabStr('best_ip_route')}:\n")
                for k, v in best.items():
                    self._query_result.insert(tk.END, f"  {k}: {v}\n")
            else:
                self._query_result.insert(tk.END, f"  {self._getTabStr('no_route')}: {ip_str}\n")
            self._query_result.configure(state=tk.DISABLED)

        ttk.Button(qbtn_frame, text=self._getTabStr('query_ip'), command=_query_ip).pack(side=tk.LEFT, padx=5)

        log_frame = ttk.LabelFrame(paned, text=self._getTabStr('debug_log'))
        paned.add(log_frame, weight=1)

        lf = ttk.Frame(log_frame, padding=5)
        lf.pack(fill=tk.BOTH, expand=True)
        self._log_text = tk.Text(lf, height=6, width=80, state=tk.DISABLED,
                                  bg='#1a1a1a', fg='#00ff00', font=('Courier', 9))
        log_scroll = ttk.Scrollbar(lf, orient=tk.VERTICAL, command=self._log_text.yview)
        self._log_text.configure(yscrollcommand=log_scroll.set)
        self._log_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        log_scroll.pack(side=tk.RIGHT, fill=tk.Y)

    def _log_debug(self, msg):
        self._log_text.configure(state=tk.NORMAL)
        self._log_text.insert(tk.END, f"[{time.strftime('%H:%M:%S')}] {msg}\n")
        self._log_text.see(tk.END)
        self._log_text.configure(state=tk.DISABLED)
