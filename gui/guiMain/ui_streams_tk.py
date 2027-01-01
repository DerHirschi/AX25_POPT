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
A12 / PRIO 169 (SKIZZE_P169 v2.6, CORE>GUI-65): at its first QSO read the reader asks qso.history_index once (the
ended connections the core still holds: ch_id, uid, gen, call, last, dropped) and waits for it before the first QSO
reads; a resume does not ask again. Those channels are read from 0 as well, the newest first; their first read is
handed out only when it is complete, with one SYS line after the entries of each ended connection
('— history until HH:MM (call) —') and one before them when the ring dropped older ones. history_progress() gives
the status bar 'n/m channels'. A core without the query, or a refusal (the network allows it to admin only): no
history, as before.
KOORDINATION (user decision, A12): the GUI starts empty and takes the QSO of every channel from the core it is
connected to, local or remote - the remote GUI shows what the local one would. When the index came, the reader
empties every channel's QSO once (gui.qso_from_core(), before the first entries) and from_core is True: the GUI
keeps no copy of its own (gui_channel_vars output_win, saved before and shown again at the next start).
A12 remote monitor (KOORDINATION>GUI-2-178, the user's decision; core 2281a4adb): over the net the query 'monitor'
and mon_new are the admin's. A remote login without it (operator, viewer: not in its query list, or a lasting
'needs role' refusal) locks the monitor here - nothing asked (before: one refusal per round), mon_locked says why
(the window shows it once); a new login with the query opens it again. Entries the core's ring dropped (full) are
counted in mon_lost (the window shows a line, no error).
Tk-free logic, Python >= 3.8.
"""
import logging

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from gui.guiMain.ask_again import AskAgain
from gui.guiMain.ui_access import busy_channels, core_query_async, core_query_why, login_offers, mirror_of

MAX_PAGES = 20
START_PER_ROUND = 3     # channels whose read starts in one round (async); the others the next round
MON = 'mon'             # the key of the monitor stream
HIST = 'qso.history_index'
# the own call (colour tag TX-/RX-<call>) and the encoding of a QSO entry's connection (KOORDINATION, user: fetched
# entries in the colours of the live ones); the core puts them into each entry and into history_index (CORE>GUI)
F_MY_CALL, F_ENC = 'my_call', 'enc'
H_NONE, H_ASKING, H_DONE = '', 'asking', 'done'
MON_ADMIN_ONLY = 'admin only'   # mon_locked: the login has no monitor (remote operator / viewer)


class StreamReader:
    def __init__(self, gui):
        self._gui = gui
        self.mon_seq = 0
        self.qso_seq = {}               # ch_id -> last seq read
        self._mon_started = False
        self._qso_started = False
        self.closed = {}                # ch_id -> chan.mine version it was refused at (G2, PRIO 108)
        # GCV-79 (live: ~190 failed qso reads a minute): a channel whose read failed waits, growing (ask_again)
        self._qso_again = {}            # ch_id -> AskAgain
        self.refused = ''               # why the last _read had no answer
        self._flight = {}               # key (MON or ch_id) -> pages asked so far of the read on its way
        self._ready = {}                # key -> [entries] come, not handed out yet
        self._failed = {}               # key -> why its read had no answer (handed to the next call)
        self._sync = False              # no query_async: the old way
        self._hist_state = H_NONE       # A12: qso.history_index not asked / on its way / came (or refused)
        self._hist = {}                 # ch_id -> [ended connections of the channel, oldest first]
        self._hist_rank = {}            # ch_id -> 0 for the newest ended connection, 1, ...
        self._hist_open = set()         # history channels whose first read has not been handed out yet
        self._hist_want = set()         # history channels not started yet
        self.hist_total = 0
        self.from_core = False          # the core gives the QSO history: the GUI keeps no own copy of it
        self.mon_locked = ''            # A12: why this login has no monitor ('' = open)
        self._mon_lock_key = None       # the login the lock belongs to (its query list object)
        self.mon_lost = 0               # A12: entries the core's ring dropped, not shown yet (the window takes it)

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
            self._dropped(name, key, res)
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
        self._dropped(name, key, res)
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

    def _dropped(self, name, key, res):
        """ entries the ring dropped (full): the monitor counts them for its line (A12: shown, no error) """
        try:
            lost = int(res.get('dropped') or 0)
        except (TypeError, ValueError):
            lost = 0
        if lost <= 0:
            return
        if key == MON:
            self.mon_lost += lost       # shown in the monitor (A12): no warning
        log_throttled(logger, logging.INFO if key == MON else logging.WARNING, ('ui_stream_dropped', key),
                      f"GUI: {name} stream {key}: {lost} entries lost (ring full)")

    def _seq_of(self, key) -> int:
        return self.mon_seq if key == MON else self.qso_seq.get(key, 0)

    def _set_seq(self, key, seq: int):
        if key == MON:
            self.mon_seq = seq
        else:
            self.qso_seq[key] = seq

    # ------------------------------------------------------------------ monitor
    def _login_key(self):
        """ the remote login's query list (a new login: a new object), None locally """
        from gui.guiMain import ui_access
        client = ui_access._MAIN_CLIENT[0] if ui_access._MAIN_CLIENT else None
        names = getattr(client, 'query_names', None)
        return names if isinstance(names, (frozenset, set)) else None

    def _mon_lock(self) -> bool:
        """ A12: True while this login has no monitor (nothing is asked); a new login decides again """
        key = self._login_key()
        if self.mon_locked and key is not self._mon_lock_key:
            self.mon_locked, self._mon_lock_key = '', None      # another login: asked again from the start
            self._mon_started, self.mon_seq = False, 0
        if not self.mon_locked and login_offers('monitor') is False:
            self.mon_locked, self._mon_lock_key = MON_ADMIN_ONLY, key
        return bool(self.mon_locked)

    def monitor_confs(self) -> list:
        col = self._collector()
        if self._mon_lock():
            self._ready.pop(MON, None)
            self._failed.pop(MON, None)
            if col is not None:
                col.mon_pending = False
            return []
        entries = self._ready.pop(MON, None)
        if entries is not None:
            self._mon_started = True
        if MON in self._failed:
            why = self._failed.pop(MON)
            if _closes(why):                        # A12: the role - locked until another login
                self.mon_locked, self._mon_lock_key = MON_ADMIN_ONLY, self._login_key()
                return self._confs(entries or [])
            if col is not None:
                col.mon_pending = True              # try again next round
        want = not self._mon_started or col is None or col.mon_pending or col.streams_lost
        if want and MON not in self._flight:
            if col is not None:
                col.mon_pending = False
            if not self._start('monitor', MON, self.mon_seq):
                got, self.mon_seq = self._read('monitor', MON, self.mon_seq)
                if got is None and _closes(self.refused):
                    self.mon_locked, self._mon_lock_key = MON_ADMIN_ONLY, self._login_key()
                elif got is None:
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
        if self._hist_state != H_DONE:
            self._ask_history()
            if self._hist_state == H_ASKING:
                return {}                   # the first reads wait for the index (one round trip)
        if not self._qso_started or col is None or col.streams_lost:
            chans = set(self.qso_seq) | set(busy_channels(self._gui)) | ({1} if not self._qso_started else set())
            if col is not None:
                col.streams_lost = False
                chans |= col.qso_pending
        else:
            chans = set(col.qso_pending)
        chans |= self._hist_want
        out = {}
        keep = set()
        mine = self._mine_version()
        chans |= {ch for ch, seen in self.closed.items() if seen != mine}    # chan.mine changed: ask them again
        for ch_id in [k for k in self._ready if k != MON]:
            if ch_id in self._hist_open and ch_id in self._flight:
                continue                    # a history channel's first read comes out whole (its lines in place)
            got = self._ready.pop(ch_id)
            self.closed.pop(ch_id, None)
            self._qso_again.pop(ch_id, None)        # an answer: asked at once again
            got = self._history_done(ch_id, got)
            if got:
                out[ch_id] = got
        for ch_id in [k for k in self._failed if k != MON]:
            self.refused = self._failed.pop(ch_id)
            if _closes(self.refused):
                self._hist_open.discard(ch_id)
                self._close(ch_id, mine)
            else:
                keep.add(ch_id)             # a timeout or a lost line: asked again once its wait is over
                self._qso_again.setdefault(ch_id, AskAgain()).failed()
        now = int(getattr(self._gui, 'channel_index', 0) or 0)
        started = 0
        rank = self._hist_rank
        for ch_id in sorted(chans, key=lambda ch: (ch != now, rank.get(ch, len(rank)), ch)):
            # the window's channel first, then the newest ended histories, then the others
            if not ch_id:
                continue
            if ch_id in hold or ch_id in self._flight:
                keep.add(ch_id)             # on its way: its new entries are asked after it came
                continue
            again = self._qso_again.get(ch_id)
            if again is not None and not again.due():
                keep.add(ch_id)             # GCV-79: failed before - not each round again
                continue
            if self.closed.get(ch_id, mine + 1) == mine:
                self._hist_want.discard(ch_id)
                self._hist_open.discard(ch_id)
                continue                    # refused for this chan.mine answer: not asked again before it changes
            if not self._sync:
                if started >= START_PER_ROUND:
                    keep.add(ch_id)
                    continue
                if self._start('qso', ch_id, self.qso_seq.get(ch_id, 0), ch_id=ch_id):
                    started += 1
                    self._hist_want.discard(ch_id)
                    continue
            entries, seq = self._read('qso', ch_id, self.qso_seq.get(ch_id, 0), ch_id=ch_id)
            if entries is None:
                if _closes(self.refused):
                    self._hist_want.discard(ch_id)
                    self._hist_open.discard(ch_id)
                    self._close(ch_id, mine)
                    continue
                keep.add(ch_id)
                self._qso_again.setdefault(ch_id, AskAgain()).failed()
                continue
            self._hist_want.discard(ch_id)
            self.closed.pop(ch_id, None)
            self._qso_again.pop(ch_id, None)
            self.qso_seq[ch_id] = seq
            entries = self._history_done(ch_id, entries)
            if entries:
                out[ch_id] = out.get(ch_id, []) + entries
        self._qso_started = True
        if col is not None:
            col.qso_pending = keep
        return out

    # ------------------------------------------------------------------ A12: histories of ended connections
    def _ask_history(self):
        if self._hist_state != H_NONE:
            return
        if not self._sync and self._collector() is not None:
            self._hist_state = H_ASKING
            if core_query_async(self._gui, HIST, self._history_came):
                return
            self._sync = True
        res, why = core_query_why(self._gui, HIST)
        self._history_came(isinstance(res, list), why, res)

    def _history_came(self, ok, why, res):
        self._hist_state = H_DONE
        if not ok or not isinstance(res, list):
            # a core before A12 ('unknown query') or a role below admin over the network: no history, as before
            logger.debug(f"GUI: QSO history not read: {why!r}")
            return
        self.from_core = True
        start = getattr(self._gui, 'qso_from_core', None)
        if callable(start):
            start()                         # empty first: the core's rings hold the history now (no doubles)
        items = {}
        for item in res:
            try:
                ch_id = int(item['ch_id'])
                one = {'uid': str(item.get('uid', '') or ''), 'gen': item.get('gen'),
                       'call': str(item.get('call', '') or ''), 'last': float(item.get('last') or 0),
                       'dropped': max(0, int(item.get('dropped') or 0))}
                for field in (F_MY_CALL, F_ENC):
                    if isinstance(item.get(field), str):
                        one[field] = item[field]
            except (KeyError, TypeError, ValueError, AttributeError) as ex:
                log_throttled(logger, logging.WARNING, 'ui_stream_hist_item',
                              f"GUI: QSO history: entry skipped: {ex!r}")
                continue
            if ch_id > 0 and one['uid']:
                items.setdefault(ch_id, []).append(one)
        for got in items.values():
            got.sort(key=lambda one: one['last'])
        newest = sorted(items, key=lambda ch: -items[ch][-1]['last'])
        self._hist = items
        self._hist_rank = {ch: n for n, ch in enumerate(newest)}
        self._hist_open = set(items) - set(self.qso_seq)
        self._hist_want = set(self._hist_open)
        self.hist_total = len(self._hist_open)

    def _history_done(self, ch_id, entries):
        """ the first read of a history channel: its SYS lines in place; other channels, later reads: as they came """
        if ch_id not in self._hist_open:
            return entries
        self._hist_open.discard(ch_id)
        return with_history(list(entries or ()), self._hist.get(ch_id, ()), self._text)

    def history_progress(self):
        """ (loaded, total) while the remote GUI loads histories; None when there is nothing to show """
        if self._hist_state == H_ASKING:
            return 0, 0
        if not self._hist_open or not self.hist_total:
            return None
        return self.hist_total - len(self._hist_open), self.hist_total

    def _text(self, key, *args) -> str:
        from cfg.popt_config import POPT_CFG
        from fnc.str_fnc import get_strTab
        return get_strTab(key, POPT_CFG.get_guiCFG_language()).format(*args)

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


def with_history(entries: list, ended, text) -> list:
    """ the entries of a channel's first read with one SYS line after the last entry of each ended connection and,
    when the ring dropped older ones, one before the first; text(key, *args) gives the line in the GUI's language """
    import time
    inserts = []
    for one in ended:
        uid, gen = one['uid'], one.get('gen')
        last = None
        for n, entry in enumerate(entries):
            if entry.get('uid') == uid and (gen is None or entry.get('gen', gen) == gen):
                last = n
                for field in (F_MY_CALL, F_ENC):        # the colours of the live entries: the core's index knows
                    if field in one and field not in entry:     # the station of the ended connection
                        entries[n] = entry = dict(entry, **{field: one[field]})
        if last is None:
            continue                    # nothing of it left in the ring
        stamp = time.strftime('%H:%M', time.localtime(one['last'])) if one['last'] else '--:--'
        inserts.append((last + 1, {'dir': 'SYS', 'uid': uid, 'gen': gen, 'time': one['last'],
                                   'text': text('qso_hist_sep', stamp, one['call'] or '?')}))
    for pos, line in sorted(inserts, key=lambda x: -x[0]):
        entries.insert(pos, line)
    dropped = sum(one.get('dropped', 0) for one in ended)
    if dropped and entries:
        first = entries[0]
        entries.insert(0, {'dir': 'SYS', 'uid': first.get('uid', ''), 'gen': first.get('gen'),
                           'time': first.get('time'), 'text': text('qso_hist_dropped', dropped)})
    return entries
