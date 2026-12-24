"""Main window (sketch accepted by the user 22.12.): protocol details that fold out under the upper status bar.

The upper bar itself stays as it was; a small arrow at its left end opens three rows with the values a sysop
looks for when a link is slow: timers with their limits, sequence numbers, window, packet length, round trip,
protocol, port, digipeaters, bytes and compression. Closed (the default) they take no room. Only values the
connection really has are shown - nothing is estimated.

rows(station, tr) is Tk-free (tests); DetailsPane draws them; comp_snapshot(conn) is the one way the GUI reads the
compression state (DEV-FileTransfer: CompLink.snapshot(), not attached to a connection yet - then None).
"""
import time
import tkinter as tk

from cfg.constant import FONT_STAT_BAR
from gui.guiMain.frames.statusbar_compact import STAT_BAR_SIZE

DETAILS_ENABLED_KEY = 'gui_parm_ax25_details'     # user 22.12.: extended status bar on/off (default on)

VALUE_FONT = 'DejaVu Sans Mono'     # Tk falls back to the default monospace font when it is missing
ROWS, PAIRS = 3, 5


def comp_snapshot(conn):
    """ the compression state of a connection as DEV-FileTransfer's CompLink.snapshot() gives it, or None """
    for name in ('comp_link', '_comp_link', 'comp'):
        link = getattr(conn, name, None)
        snap = getattr(link, 'snapshot', None)
        if callable(snap):
            try:
                value = snap()
            except Exception:       # a broken link object must not stop the status bar
                return None
            return value if isinstance(value, dict) else None
    return None


# channel button mark per compression state (sketch 22.12., DEV-FileTransfer GUI-11/12): (text, background)
COMP_MARKS = {
    'on':  ('\u21c5\u25cf', '#0b6b2a'),     # both directions compressed
    'tx':  ('\u21c5\u25d0', '#0b6b2a'),     # one direction only
    'rx':  ('\u21c5\u25d0', '#0b6b2a'),
    'ask': ('\u21c5?', '#8a6d00'),            # being agreed
    'err': ('\u21c5!', '#b00020'),
}
PEER_CAN_MARK = ('\u21c5', '#8f969c')         # off, the peer could: a pale hint, nothing is switched on


def comp_mark(snap):
    """ (text, background) of the mark in a channel button, or None (no compression, no hint) """
    if not snap:
        return None
    state = snap.get('state', 'off')
    if state == 'off':
        return PEER_CAN_MARK if snap.get('peer_can') else None
    return COMP_MARKS.get(state)


def _rest(deadline, now) -> str:
    if not deadline:
        return '-'
    return str(max(0, int(deadline - now)))


def _kb(n) -> str:
    try:
        n = int(n)
    except (TypeError, ValueError):
        return '-'
    return f'{n}' if n < 1024 else f'{n / 1024:.1f}k'


def comp_text(snap, tr) -> str:
    if not snap:
        return '-'
    state = snap.get('state', 'off')
    if state == 'off':
        return tr('gtab_ax25d_comp_peer') if snap.get('peer_can') else tr('gtab_ax25d_off')
    if state == 'on':
        pct = snap.get('saved_pct')
        return tr('gtab_ax25d_on') + (f' {pct} %' if pct not in (None, '') else '')
    if state in ('tx', 'rx'):
        return f"{tr('gtab_ax25d_on')} {state.upper()}"       # one direction only
    if state == 'ask':
        # TOP request: may wait minutes since feature/comp-ask-wait; 'slow' (R42 snapshot): waiting over 60 s
        return tr('gtab_ax25d_comp_wait') + (' >60 s' if snap.get('slow') else '')
    if state == 'err':
        return tr('gtab_ax25d_comp_err')
    return str(state)


def rows(station, tr, now=None) -> list:
    """ [[(label, value) * PAIRS] * ROWS] of a connection; tr(key) gives the label text """
    now = time.time() if now is None else now
    port_cfg = getattr(station, 'get_port_cfg', {}) or {}
    t2 = getattr(station, 'get_param_T2', 0) or 0
    t2_auto = ' A' if port_cfg.get('parm_T2_auto', True) else ''
    t3_parm = getattr(station, '_parm_T3', None)
    t3 = _rest(getattr(station, 't3', 0), now) + (f' / {int(t3_parm)} s' if t3_parm else ' s')
    rtt = getattr(station, 'RTT_Timer', None)
    rtt_text = '{:.1f} / {:.1f} s'.format(getattr(rtt, 'rtt_last', 0.0), getattr(rtt, 'rtt_average', 0.0)) \
        if rtt is not None else '-'
    maxframe = getattr(station, 'parm_MaxFrame', '-')
    if getattr(station, 'parm_MaxFrameAuto', False):
        maxframe = f'{maxframe} A'
    modulo = getattr(station, 'modulo', 8)
    via = [str(c) for c in (getattr(station, 'via_calls', None) or [])]
    port = getattr(station, 'port_id', '-')
    port_name = getattr(station, 'port_name', '')
    return [
        [(tr('gtab_ax25d_t1'), _rest(getattr(station, 't1', 0), now) + ' s'),
         (tr('gtab_ax25d_t2'), f'{int(t2 * 1000)} ms{t2_auto}'),
         (tr('gtab_ax25d_t3'), t3),
         (tr('gtab_ax25d_n2'), f"{getattr(station, 'n2', 0)} / {getattr(station, 'parm_N2', '-')}"),
         (tr('gtab_ax25d_rtt'), rtt_text)],
        [(tr('gtab_ax25d_vsvr'), f"{getattr(station, 'vs', 0)} / {getattr(station, 'vr', 0)}"),
         (tr('gtab_ax25d_unack'), f"{getattr(station, 'get_unACK_buff_len', 0)} / {maxframe}"),
         (tr('gtab_ax25d_paclen'), str(getattr(station, 'parm_PacLen', '-'))),
         (tr('gtab_ax25d_txbuf'), _kb(getattr(station, 'get_tx_buff_len', None))),
         (tr('gtab_ax25d_bytes'), f"{_kb(getattr(station, 'tx_byte_count', 0))} / "
                                  f"{_kb(getattr(station, 'rx_byte_count', 0))}")],
        [(tr('gtab_ax25d_proto'), 'AX.25 mod 128' if modulo == 128 else 'AX.25'),
         (tr('gtab_ax25d_port'), f'{port} {port_name}'.strip()),
         (tr('gtab_ax25d_digis'), ' '.join(via) if via else tr('gtab_ax25d_direct')),
         (tr('gtab_ax25d_comp'), comp_text(comp_snapshot(station), tr)),
         ('', '')],
    ]


def station_of(state, chan=None):
    """ S2: the attributes rows() reads, from a row of the snapshot channel_states (and the channels row: port);
    None without a connection """
    if not state:
        return None
    from types import SimpleNamespace
    comp = state.get('comp')
    return SimpleNamespace(
        get_port_cfg={'parm_T2_auto': bool(state.get('t2_auto', True))},
        get_param_T2=(state.get('t2_ms', 0) or 0) / 1000.0,
        _parm_T3=state.get('t3_parm') or None, t1=state.get('t1_at', 0.0), t3=state.get('t3_at', 0.0),
        RTT_Timer=SimpleNamespace(rtt_last=state.get('rtt_last', 0.0), rtt_average=state.get('rtt_avg', 0.0)),
        parm_MaxFrame=state.get('max_frame', '-'), parm_MaxFrameAuto=bool(state.get('max_frame_auto')),
        modulo=state.get('modulo', 8), via_calls=list(state.get('via') or ()),
        port_id=(chan or {}).get('port_id', '-'), port_name=(chan or {}).get('port_name', ''),
        n2=state.get('n2', 0), parm_N2=state.get('n2_max', '-'), vs=state.get('vs', 0), vr=state.get('vr', 0),
        get_unACK_buff_len=state.get('unack', 0), parm_PacLen=state.get('pac_len', '-'),
        get_tx_buff_len=state.get('tx_buff'), tx_byte_count=state.get('tx_bytes', 0),
        rx_byte_count=state.get('rx_bytes', 0),
        comp_link=SimpleNamespace(snapshot=lambda: dict(comp)) if comp else None)


class DetailsPane(tk.Frame):
    """ the three rows; built closed, shown by the status bar's arrow """
    def __init__(self, parent, tr, fg, bg, label_fg):
        super().__init__(parent, bg=bg)
        self._tr = tr
        self._labels, self._values = [], []
        for r in range(ROWS):
            for c in range(PAIRS):
                lab = tk.Label(self, text='', bg=bg, fg=label_fg, font=(FONT_STAT_BAR, STAT_BAR_SIZE - 1), pady=0)
                val = tk.Label(self, text='', bg=bg, fg=fg, font=(VALUE_FONT, STAT_BAR_SIZE - 1), pady=0,
                               anchor='w')
                lab.grid(row=r, column=2 * c, sticky='e', padx=(6, 2))
                val.grid(row=r, column=2 * c + 1, sticky='w')
                self._labels.append(lab)
                self._values.append(val)
        for c in range(2 * PAIRS):
            self.grid_columnconfigure(c, weight=1 if c % 2 else 0)

    def show(self, station):
        flat = [pair for row in rows(station, self._tr) for pair in row] if station is not None \
            else [('', '')] * (ROWS * PAIRS)
        for (text, value), lab, val in zip(flat, self._labels, self._values):
            if lab.cget('text') != text:
                lab.configure(text=text)
            if val.cget('text') != value:
                val.configure(text=value)

    def colors(self, fg, bg, label_fg):
        self.configure(bg=bg)
        for lab in self._labels:
            lab.configure(bg=bg, fg=label_fg)
        for val in self._values:
            val.configure(bg=bg, fg=fg)
