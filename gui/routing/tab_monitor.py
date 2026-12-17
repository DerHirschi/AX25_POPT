"""Tab 'Monitor': routing events and decoded L3/L4 frames of the interlinks (debug monitor)."""
import tkinter as tk
from tkinter import ttk

from ax25.ax25_netrom import codec
from gui.routing.common import fmt_clock

MAX_LINES = 3000


def describe(direction: str, frame: bytes) -> str:
    """One line per frame, decoded with the stateless codec."""
    try:
        if direction.endswith('UI'):
            dec = codec.decode_nodes_broadcast(frame)
            items = ' '.join(f"{e['dest_id']}:{e['dest_call']}/{e['qual']}" for e in dec['node_entries'][:12])
            return f"NODES {dec['node_id']} ({dec['entry_count']}) {items}"
        if frame[:1] == b'\xff':
            rips = codec.decode_RIF(frame)
            items = ' '.join(f"{r['rif_data'].get('call')}/h{r['rif_data'].get('hop_count')}"
                             f"/t{r['rif_data'].get('transport_time')}" for r in rips[:12])
            return f"INP RIF ({len(rips)}) {items}"
        dec = codec.decode_l3(frame)
        head = f"{dec['call_from']}>{dec['call_to']} ttl={dec['time_to_live']}"
        if dec['call_to'] == codec.L3RTT_CALL:
            if dec.get('is_broad'):
                return f"{head} BROAD ({len(dec.get('node_nb_list', {}))})"
            text = bytes(dec['information']).decode('ascii', 'replace').strip()
            return f"{head} {text[:110]}"
        opt = dec['dec_opt']
        flags = ''.join(f for f, k in (('C', 'Choke'), ('N', 'NAK'), ('M', 'More_Follows')) if opt.get(k))
        text = (f"{head} cir {dec['cir_index']:02X}/{dec['cir_ID']:02X} {opt['Opcode-Str']} "
                f"tx={dec['tx_seq']} rx={dec['rx_seq']} {flags}")
        if opt['Opcode-Value'] == codec.OP_CONNECT_REQUEST:
            text += f" wnd={dec['window_size']} {dec['user_callsign']} uplink={dec['uplink_node']}"
        elif opt['Opcode-Value'] == codec.OP_CONNECT_ACK:
            text += f" wnd={dec['window_size']}"
        elif dec['information']:
            info = bytes(dec['information'])
            text += f" len={len(info)} " + info[:60].decode('ascii', 'replace').replace('\r', '\\r')
        return text
    except Exception as ex:
        return f'?? {ex} {bytes(frame[:40]).hex()}'


class MonitorTab(ttk.Frame):
    def __init__(self, master, window):
        super().__init__(master)
        self._win = window
        top = ttk.Frame(self)
        top.pack(fill=tk.X, padx=4, pady=4)
        self._show_frames = tk.BooleanVar(value=True)
        self._show_events = tk.BooleanVar(value=True)
        self._hide_rtt = tk.BooleanVar(value=False)
        self._pause = tk.BooleanVar(value=False)
        ttk.Checkbutton(top, text='Frames', variable=self._show_frames).pack(side=tk.LEFT)
        ttk.Checkbutton(top, text='Ereignisse', variable=self._show_events).pack(side=tk.LEFT, padx=4)
        ttk.Checkbutton(top, text='L3RTT ausblenden', variable=self._hide_rtt).pack(side=tk.LEFT, padx=4)
        ttk.Checkbutton(top, text='Pause', variable=self._pause).pack(side=tk.LEFT, padx=4)
        ttk.Label(top, text='Link-Filter:').pack(side=tk.LEFT, padx=(12, 2))
        self._filter = tk.StringVar()
        ttk.Entry(top, textvariable=self._filter, width=10).pack(side=tk.LEFT)
        ttk.Button(top, text='Leeren', command=self._clear).pack(side=tk.RIGHT)
        frame = ttk.Frame(self)
        frame.pack(fill=tk.BOTH, expand=True, padx=4, pady=2)
        self._text = tk.Text(frame, wrap=tk.NONE, font=('Courier', 9))
        ysb = ttk.Scrollbar(frame, orient=tk.VERTICAL, command=self._text.yview)
        xsb = ttk.Scrollbar(frame, orient=tk.HORIZONTAL, command=self._text.xview)
        self._text.configure(yscrollcommand=ysb.set, xscrollcommand=xsb.set)
        self._text.grid(row=0, column=0, sticky='nsew')
        ysb.grid(row=0, column=1, sticky='ns')
        xsb.grid(row=1, column=0, sticky='ew')
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        self._text.tag_configure('RX', foreground='#004d99')
        self._text.tag_configure('TX', foreground='#8a2b00')
        self._text.tag_configure('EV', foreground='#2a7a2a')
        self._trace_seq = 0
        self._last_change = 0.0

    def _clear(self):
        self._text.delete('1.0', tk.END)

    def poll(self, engine, snap: dict):
        lines = []
        flt = self._filter.get().strip().upper()
        if self._show_events.get():
            for ts, kind, text in snap.get('changes', []):
                if ts <= self._last_change:
                    continue
                self._last_change = ts
                if flt and flt not in text.upper():
                    continue
                lines.append((ts, 'EV', f'{fmt_clock(ts)} ---- {kind:<7} {text}'))
        else:
            changes = snap.get('changes', [])
            if changes:
                self._last_change = changes[-1][0]
        trace = engine.get_trace(self._trace_seq)
        if trace:
            self._trace_seq = trace[-1][0]
        if self._show_frames.get():
            for _seq, ts, direction, call, port, frame in trace[-400:]:
                if flt and flt not in call:
                    continue
                text = describe(direction, frame)
                if self._hide_rtt.get() and 'L3RTT:' in text:
                    continue
                lines.append((ts, 'RX' if direction.startswith('RX') else 'TX',
                              f'{fmt_clock(ts)} {direction:<5} {call:<9} P{port} {text}'))
        if not lines or self._pause.get():
            return
        lines.sort(key=lambda item: item[0])
        at_end = self._text.yview()[1] > 0.98
        for _ts, tag, line in lines:
            self._text.insert(tk.END, line + '\n', tag)
        count = int(self._text.index('end-1c').split('.')[0])
        if count > MAX_LINES:
            self._text.delete('1.0', f'{count - MAX_LINES}.0')
        if at_end:
            self._text.see(tk.END)
