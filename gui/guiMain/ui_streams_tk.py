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
Audit 122 A3 / PRIO 169 (base): the reads go without waiting (core_query_async) - the remote GUI stood a round trip
per channel and page in the Tk thread (up to MAX_PAGES x 500 entries, CtlBusy over a slow line). Per stream (the
monitor, each channel) one page on its way at most; its answer asks the next page at once ('more'), the entries are
handed out at the next call in order. A round starts at most START_PER_ROUND channels (the window's channel first);
the rest waits for the next round. A channel with a page on its way and a new qso_new is asked again after it came.
A failed page keeps the position (asked again next round); a refusal that stays closes the channel as before.
Without query_async or without a collector (its drain delivers the answers; stand-ins, the old client) the old
way: read at once.
Tk-free logic, Python >= 3.8.
"""
import logging

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from gui.guiMain.ui_access import busy_channels, core_query_async, core_query_why, mirror_of

MAX_PAGES = 20
START_PER_ROUND = 3     # channels whose read starts in one round (async); the others the next round
MON = 'mon'             # the key of the monitor stream


class StreamReader:
    def __init__(self, gui):
        self._gui = gui
        self.mon_seq = 0
        self.qso_seq = {}               # ch_id -> last seq read
        self._mon_started = False
        self._qso_started = False
        self.closed = {}                # ch_id -> chan.mine version it was refused at (G2, PRIO 108)
        self.refused = ''               # why the last _read had no answer
        self._flight = {}               # key (MON or ch_id) -> pages asked so far of the read on its way
        self._ready = {}                # key -> [entries] come, not handed out yet
        self._failed = {}               # key -> why its read had no answer (handed to the next call)
        self._sync = False              # no query_async: the old way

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

    # ------------------------------------------------------------------ async (A3)
    def _start(self, name: str, key, since: int, **args) -> bool:
        """ the read of a stream without waiting; False: no query_async here (the caller reads the old way) """
        if self._sync or self._collector() is None:
            return False                    # no collector: nobody polls the client for the answer
        self._flight[key] = 1
        ticket = core_query_async(self._gui, name, lambda ok, why, res: self._came(name, key, args, ok, why, res),
                                  since=since, **args)
        if not ticket:
            self._flight.pop(key, None)
            self._sync = True
            return False
        return True

    def _came(self, name, key, args, ok, why, res):
        if not ok or not isinstance(res, dict):
            self._flight.pop(key, None)
            self._failed[key] = why or 'no answer'
            return
        if res.get('dropped'):
            log_throttled(logger, logging.WARNING, ('ui_stream_dropped', key),
                          f"GUI: {name} stream {key}: {res['dropped']} entries lost (ring full)")
        self._ready.setdefault(key, []).extend(res.get('entries') or ())
        since = int(res.get('seq', self._seq_of(key)))
        self._set_seq(key, since)
        pages = self._flight.get(key, 1)
        if res.get('more') and pages < MAX_PAGES:
            self._flight[key] = pages + 1
            if core_query_async(self._gui, name, lambda o, w, r: self._came(name, key, args, o, w, r),
                                since=since, **args):
                return
        self._flight.pop(key, None)

    def _seq_of(self, key) -> int:
        return self.mon_seq if key == MON else self.qso_seq.get(key, 0)

    def _set_seq(self, key, seq: int):
        if key == MON:
            self.mon_seq = seq
        else:
            self.qso_seq[key] = seq

    # ------------------------------------------------------------------ monitor
    def monitor_confs(self) -> list:
        col = self._collector()
        entries = self._ready.pop(MON, None)
        if entries is not None:
            self._mon_started = True
        if MON in self._failed:
            self._failed.pop(MON)
            if col is not None:
                col.mon_pending = True              # try again next round
        want = not self._mon_started or col is None or col.mon_pending or col.streams_lost
        if want and MON not in self._flight:
            if col is not None:
                col.mon_pending = False
            if not self._start('monitor', MON, self.mon_seq):
                got, self.mon_seq = self._read('monitor', MON, self.mon_seq)
                if got is None:
                    if col is not None:
                        col.mon_pending = True      # try again next round
                else:
                    self._mon_started = True
                    entries = (entries or []) + got
        return self._confs(entries or [])

    def _confs(self, entries) -> list:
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
        for ch_id in [k for k in self._ready if k != MON]:
            got = self._ready.pop(ch_id)
            self.closed.pop(ch_id, None)
            if got:
                out[ch_id] = got
        for ch_id in [k for k in self._failed if k != MON]:
            self.refused = self._failed.pop(ch_id)
            if _closes(self.refused):
                self._close(ch_id, mine)
            else:
                keep.add(ch_id)             # a timeout or a lost line: asked again next round
        now = int(getattr(self._gui, 'channel_index', 0) or 0)
        started = 0
        for ch_id in sorted(chans, key=lambda ch: (ch != now, ch)):     # the window's channel first
            if not ch_id:
                continue
            if ch_id in hold or ch_id in self._flight:
                keep.add(ch_id)             # on its way: its new entries are asked after it came
                continue
            if self.closed.get(ch_id, mine + 1) == mine:
                continue                    # refused for this chan.mine answer: not asked again before it changes
            if not self._sync:
                if started >= START_PER_ROUND:
                    keep.add(ch_id)
                    continue
                if self._start('qso', ch_id, self.qso_seq.get(ch_id, 0), ch_id=ch_id):
                    started += 1
                    continue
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
                out[ch_id] = out.get(ch_id, []) + entries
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
