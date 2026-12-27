"""
Fern-GUI S2 (order 3): the Tk main window reads the QSO and the monitor as streams of the UI client (DEV-Core
core/ui_port/streams.py) instead of the connections' buffers and get_monitor_data.

    reader = StreamReader(gui)
    reader.monitor_confs()          -> [frame conf as monitor_frame_inp() takes it]   (new frames, in order)
    reader.qso_entries(hold=())     -> {ch_id: [entry]}                               (new QSO entries, in order)

When to read: the U8 collector (ui_events_tk) marks qso_new / mon_new; the reader asks only then - no job per
channel and round (KOORDINATION>CORE-62 point 1). The first read of a stream switches it on in the core (from then
on the core drains the buffers itself), so the reader reads every stream once at its first call. Without a
collector (no event bus) it asks every call. 'more' is read on at once (up to MAX_PAGES a call); 'dropped' (ring
overflow) is logged throttled. A refused or failed query keeps the position: the next call tries again.
The monitor entries carry the port id only: the reader puts the port configuration back as 'port_conf' (config
mirror), as the core's frame conf had it - the port colour tags tx<n> / rx<n> and the port name of every monitor
line hang on it (2.127.80: without it every frame was tagged tx-1 / rx-1 and drawn in the monitor's red).
PRIO 108 d (G2): the remote GUI's operator reads only the QSO of its own connections. A channel the core refuses
('channel not readable', or the role) is closed here: not asked in every round (no flood of refusals in the logs),
one line in its QSO says why; it opens again when chan.mine answers differently (gui/guiMain/chan_mine.py).
Tk-free logic, Python >= 3.8.
"""
import logging

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from gui.guiMain.ui_access import busy_channels, core_query_why, mirror_of

MAX_PAGES = 20


class StreamReader:
    def __init__(self, gui):
        self._gui = gui
        self.mon_seq = 0
        self.qso_seq = {}               # ch_id -> last seq read
        self._mon_started = False
        self._qso_started = False
        self.closed = {}                # ch_id -> chan.mine version it was refused at (G2, PRIO 108)
        self.refused = ''               # why the last _read had no answer

    def _collector(self):
        return getattr(self._gui, 'ui_collector', None)

    def _read(self, name: str, key, since: int, **args):
        """ [entries] after since and the new seq; (None, since) when the query was refused or failed """
        entries = []
        self.refused = ''
        for _ in range(MAX_PAGES):
            res, why = core_query_why(self._gui, name, since=since, **args)
            if not isinstance(res, dict):
                self.refused = why
                return (entries or None), since
            if res.get('dropped'):
                log_throttled(logger, logging.WARNING, ('ui_stream_dropped', key),
                              f"GUI: {name} stream {key}: {res['dropped']} entries lost (ring full)")
            entries.extend(res.get('entries') or ())
            since = int(res.get('seq', since))
            if not res.get('more'):
                break
        return entries, since

    # ------------------------------------------------------------------ monitor
    def monitor_confs(self) -> list:
        col = self._collector()
        if self._mon_started and col is not None and not (col.mon_pending or col.streams_lost):
            return []
        if col is not None:
            col.mon_pending = False
        entries, self.mon_seq = self._read('monitor', 'mon', self.mon_seq)
        if entries is None:
            if col is not None:
                col.mon_pending = True              # try again next round
            return []
        self._mon_started = True
        from core.ui_port.streams import decode_mon
        out = []
        port_confs = {}
        for entry in entries:
            conf = decode_mon(entry)
            if conf:
                port_id = conf.get('port', -1)
                if port_id not in port_confs:
                    port_confs[port_id] = self._port_conf(port_id)
                conf['port_conf'] = dict(port_confs[port_id])
                out.append(conf)
        return out

    def _port_conf(self, port_id) -> dict:
        """ the configuration of a port from the config mirror, parm_PortNr always the port of the frame """
        try:
            got = mirror_of(self._gui).get_port_CFG_fm_id(port_id)
        except Exception as ex:     # noqa: BLE001 - a frame is shown without its port's colours rather than lost
            log_throttled(logger, logging.WARNING, ('ui_stream_port_conf', type(ex).__name__),
                          f"GUI: monitor: configuration of port {port_id} not read: {ex!r}")
            got = None
        conf = dict(got) if hasattr(got, 'keys') else {}
        conf['parm_PortNr'] = port_id
        return conf

    # ------------------------------------------------------------------ QSO
    def qso_entries(self, hold=()) -> dict:
        """ hold: channels not to read now (a file transfer runs there, as the window did before) """
        col = self._collector()
        if not self._qso_started or col is None or col.streams_lost:
            chans = set(self.qso_seq) | set(busy_channels(self._gui)) | ({1} if not self._qso_started else set())
            if col is not None:
                col.streams_lost = False
                chans |= col.qso_pending
        else:
            chans = set(col.qso_pending)
        out = {}
        keep = set()
        mine = self._mine_version()
        chans |= {ch for ch, seen in self.closed.items() if seen != mine}    # chan.mine changed: ask them again
        for ch_id in sorted(chans):
            if not ch_id:
                continue
            if ch_id in hold:
                keep.add(ch_id)
                continue
            if self.closed.get(ch_id, mine + 1) == mine:
                continue                    # refused for this chan.mine answer: not asked again before it changes
            entries, seq = self._read('qso', ch_id, self.qso_seq.get(ch_id, 0), ch_id=ch_id)
            if entries is None:
                if _closes(self.refused):
                    self._close(ch_id, mine)
                    continue
                keep.add(ch_id)
                continue
            self.closed.pop(ch_id, None)
            self.qso_seq[ch_id] = seq
            if entries:
                out[ch_id] = entries
        self._qso_started = True
        if col is not None:
            col.qso_pending = keep
        return out

    def _mine_version(self) -> int:
        from gui.guiMain.chan_mine import chan_mine_of, net_operator
        if not net_operator(self._gui):
            return 0
        mine = chan_mine_of(self._gui)
        if mine is None:
            return 0
        mine.refresh()
        return mine.version

    def _close(self, ch_id, mine):
        first = ch_id not in self.closed
        self.closed[ch_id] = mine
        if first and ch_id in busy_channels(self._gui):        # a channel without a link: nothing to say
            # the window of a channel no longer free keeps nothing of it, one line says why
            clear = getattr(getattr(self._gui, 'qso_frame', None), 'clear_channel_qso', None)
            if clear is not None:
                clear(ch_id)
            from gui.guiMain.chan_refusal import show_refusal
            show_refusal(self._gui, 'qso', ch_id, self.refused)


def _closes(why) -> bool:
    """ a refusal that stays until the channel rule answers differently: not readable for this client, or its role
    (a viewer); a timeout or a lost connection is asked again in the next round """
    from core.ui_port.net_chan import NOT_READABLE
    text = str(why or '')
    return NOT_READABLE in text or 'needs role' in text
