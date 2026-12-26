"""
    PoPT - station monitor model (PRIO 65 D4a, sketch DEV-Logs/berichte/SKIZZE_PRIO65_D4_STATIONSMONITOR.md).

    Tk-free part of the station monitor window (DEV-GUI builds the window, D4b-d):

        model = StationMonitorModel('MD1XYZ')
        model.feed(mon_buff)            # every monitor tick, the raw frames before port switches / main filter
        for frame in model.take_new():  # frame dicts, formatted by the window with monitor_frame_inp()
            ...
        model.set_types('IS')           # frame type choice: 'all', 'IS', 'U' or a list like ['I', 'REJ']
        model.shown()                   # all kept frames that pass the choice (redraw after a change)

        side_text(snapshot)             # text of the side panel (snapshot: answer of station.snapshot or None)

    GUI-194 (R62): the window reads the facade (station.snapshot, station.dump). R65 S2: the helper threads
    SnapshotPoller and save_station_dump, which took a core handler, are gone (the dump file is written by the
    core, core/ui_port/station_port).

    The ring keeps at most RING_MAX frames of the station. A kept frame is a shallow copy without the port
    configuration (only port number and name stay, as port_conf {'parm_PortNr', 'parm_PortName'}), so four
    windows stay small. Pause stops take_new() only; the ring and the frames waiting for the display go on
    (the waiting ones are capped by RING_MAX too).
"""
import re
from collections import deque

from gui.guiMain.mon_filter_model import MonitorFilter, CTL_TYPES

RING_MAX = 2000             # frames per window
TAKE_MAX = 500              # frames per take_new() (one display tick)
MAX_WINDOWS = 4             # open station monitors at the same time (register in the ToplevelManager)
TYPE_CHOICES = {'all': (), 'IS': ('I', 'S'), 'U': ('U', 'UI')}
_CALL_CLEAN = re.compile(r'[^A-Z0-9-]')
_PORT_KEEP = ('parm_PortNr', 'parm_PortName')


def clean_call(call) -> str:
    """ upper case, only A-Z 0-9 and '-' (no filter wildcards, safe in a file name), at most 12 characters """
    return _CALL_CLEAN.sub('', str(call or '').upper())[:12]


def slim_frame(frame: dict) -> dict:
    """ shallow copy of a monitor frame without the port configuration (port number and name stay) """
    out = dict(frame)
    port_conf = frame.get('port_conf') or {}
    out['port_conf'] = {key: port_conf[key] for key in _PORT_KEEP if key in port_conf}
    return out


class StationMonitorModel:
    def __init__(self, call: str, ring_max: int = RING_MAX):
        self.call = clean_call(call)
        if not self.call:
            raise ValueError('station monitor: no call')
        self._calls = MonitorFilter({'enabled': True,
                                     'calls': {'mode': 'show', 'patterns': [self.call],
                                               'fields': ['from', 'to', 'via']}})
        self._ring = deque(maxlen=max(1, int(ring_max)))
        self._new = deque(maxlen=max(1, int(ring_max)))
        self._types = MonitorFilter(None)       # inactive: every frame type
        self.types = 'all'
        self.paused = False
        self.received = 0                       # frames of the station since open / clear

    # ---------------------------------------------------------------- input (GUI tasker)
    def feed(self, frames) -> int:
        """ takes the frames of this station from a monitor batch; returns how many """
        n = 0
        for frame in frames or ():
            if not isinstance(frame, dict) or not self._calls.match(frame):
                continue
            kept = slim_frame(frame)
            self._ring.append(kept)
            self._new.append(kept)
            n += 1
        self.received += n
        return n

    # ---------------------------------------------------------------- output (window)
    def take_new(self, max_n: int = TAKE_MAX) -> list:
        """ frames for the display since the last call that pass the type choice; [] while paused """
        if self.paused:
            return []
        out = []
        while self._new and len(out) < max_n:
            frame = self._new.popleft()
            if self._types.match(frame):
                out.append(frame)
        return out

    def shown(self) -> list:
        """ all kept frames that pass the type choice (redraw after set_types / clear of the widget) """
        self._new.clear()
        return [f for f in list(self._ring) if self._types.match(f)]

    def set_types(self, choice) -> str:
        """ 'all', 'IS', 'U' or a list of frame types (CTL_TYPES, 'S', 'U'); returns the choice kept """
        if isinstance(choice, str) and choice in TYPE_CHOICES:
            types, name = TYPE_CHOICES[choice], choice
        else:
            wanted = {str(t).upper() for t in (choice or ())}
            types = tuple(t for t in ('S', 'U') + CTL_TYPES if t in wanted)
            name = list(types) if types else 'all'
        self._types = MonitorFilter({'enabled': bool(types), 'ctl': {'mode': 'show', 'types': list(types)}})
        self.types = name
        return name

    def set_paused(self, paused: bool):
        self.paused = bool(paused)

    def clear(self):
        self._ring.clear()
        self._new.clear()
        self.received = 0

    def __len__(self):
        return len(self._ring)


# -------------------------------------------------------------------- side panel
def _rest(value, unit: str = 's') -> str:
    if value in (None, '?'):
        return '?'
    return f'{value} {unit}'


def _duration(seconds) -> str:
    try:
        seconds = int(seconds)
    except (TypeError, ValueError):
        return '?'
    hours, rest = divmod(max(0, seconds), 3600)
    return f'{hours:02d}:{rest // 60:02d}:{rest % 60:02d}'


def side_blocks(snap) -> list:
    """ one text block per link of the station; [] without a snapshot or without links """
    if not isinstance(snap, dict):
        return []
    blocks = []
    for c in snap.get('conns', []) or []:
        g = c.get
        blocks.append('\n'.join((
            f"Ch {g('ch', '?')}  Port {g('port', '?')}  {g('state_name', '?')}",
            f"{g('my', '?')} > {g('to', '?')}" + (f" via {g('digi')}" if g('digi') else ''),
            f"VS {g('vs', '?')}  VR {g('vr', '?')}  UnAck {g('unack', '?')}/{g('maxframe', '?')}",
            f"2Send {g('tx_2send', '?')}  TxRaw {g('tx_raw_bytes', '?')} B",
            f"T1 {_rest(g('t1_s'))}  T3 {_rest(g('t3_s'))}",
            f"N2 {g('n2', '?')}/{g('n2_max', '?')}  IRTT {g('irtt', '?')} ms",
            f"TX {g('tx_bytes', '?')} B / RX {g('rx_bytes', '?')} B",
            f"up {_duration(g('up_s'))}",
        )))
    return blocks


def side_text(snap) -> str:
    """ side panel text: the blocks, or a short note without links """
    if not isinstance(snap, dict):
        return '…'
    blocks = side_blocks(snap)
    return '\n\n'.join(blocks) if blocks else '-'
