"""
The MH window's view of the MH list through the S2 facade (Fern-S2 order 8 a-f/h, KOORDINATION>GUI-2-62; names and
fields from DEV-Statistik, STATISTIK>GUI-2-4/5, ax25/ax25_util/mh_ui_port.py).

FacadeMH offers what gui/guiMH/guiMH.py, its station alarm fields, the connect history feed and the enhanced path
plot use of MHList - get_sort_mh_entry, is_dx_alarm_f_call, proto_label, the parm_* alarm settings, set_alarm_cfg,
get_dx_alarm_perma_his, mh_get_data_fm_call, get_conn_hist_seq, conn_hist_store_state, the resets, MH_db and
get_netplan_data - and asks mh.* instead:

    mh.list (pages of LIST_MAX)    the MH entries as MHEnt (times as datetime, as the window formats them)
    mh.axip (admin)                AXIP address and fail counter; refused: the AXIP columns stay empty
    mh.alarm_cfg / set_alarm_cfg   the parm_* attributes; a set is applied here at once and undone when the
                                   job_done says it failed (then on_refused() lets the window show the stored values)
    mh.dx_alarm_history, mh.station, mh.conn_hist (stream), mh.reset, mh.paths, mh.netplan

Reads are cached for CACHE_S: the window asks the same list for its table and its map in one refresh. A refused
or failed query reads as an empty list (logged once). Tk-free, Python >= 3.8.

PRIO 98 (200 ms bar, R68, WARTESTELLEN_R67 #4): the window refreshes every 2 s and waited each time for mh.list,
mh.axip and dama.ports (13 + 13 + 11 rounds in the smoke). With an owner (the MH window gives its main window)
these three are kept in a QueryCache: the first read waits, later reads give the last answer and renew it over
query_async. A failed renewal keeps the last answer and is logged once here (not again by the cache); it is sent
again after REFRESH_MAX_S - a refused mh.axip (no admin) costs one round per 15 s instead of one per refresh.
After a reset (invalidate) the next read asks for the new list again. A15 (N165, R83): no read waits any more - the
first one gives the default and on_rounds() tells the window when the answer came (mh.alarm_cfg likewise, the
window's tasker shows it).

R69 (V2): with an owner the connect history is kept here, too (ConnHistMirror): get_conn_hist_seq answers from it
at once and asks mh.conn_hist for what is new over query_async, page after page (on_hist() then lets the window
show it). Reading all 4000 entries had held the Tk thread 100-170 ms at each opening, filter change or reset.
"""
import datetime
import logging
import time
from collections import OrderedDict
from collections.abc import Mapping

from cfg.logger_config import logger
from gui.gui_classes.ui_subscribe import subscribe_or_none
from gui.guiMain.ask_again import AskAgain
from gui.guiMH import rxq_column

LIST_MAX = 250              # rows per page of mh.list (core: at most 1000). F6 (GUI-246): a 1000 row page took
                            # ~0.16 s in one core round (in the Tk thread) - over the 0.05 s budget of its fast
                            # jobs (core/ui_port/jobs.FAST_BUDGET_S); 250 rows fit, the pages go over the rounds
ROWS_MAX = 5000             # rows read in all (map and table; the table shows MH_MAX_ROWS)
CACHE_S = 1.0
ANY_PORT = -1
# with an owner: kept and renewed without waiting; A15 (N165, R83): the first read waits neither (the default, then
# on_rounds() when the answer came) - at 200 ms the four first reads had frozen the opening ~1.7 s
ROUND_NAMES = ('mh.list', 'mh.axip', 'dama.ports', 'mh.dx_alarm_history')
# A15: the kept lists a reset (mh.reset what=) changes; one not here: all of them
RESET_NAMES = {'main': ('mh.list', 'mh.axip'), 'dx_alarm': ('mh.dx_alarm_history',), 'dx_history': (),
               'conn_hist': ()}
QUIET = ('dama.ports',)     # refused (role) or not there: no marks, nothing logged (PRIO 46)
# the alarm settings until mh.alarm_cfg answered (no core, refused): the start values of MHList (ax25MHList.py)
ALARM_DEFAULTS = {'parm_new_call_alarm': False, 'parm_distance_alarm': 50, 'parm_lastseen_alarm': 1,
                  'parm_alarm_ports': [], 'parm_alarm_auto_reset_min': 10, 'parm_distance_direct_only': True,
                  'parm_rare_alarm': True, 'parm_rare_days': 2, 'parm_rare_window': 30, 'parm_unknown_alarm': False,
                  'alarm_white': [], 'alarm_black': [], 'parm_alarm_per_call_h': 6, 'parm_alarm_flood_h': 20}


def _time(epoch):
    if isinstance(epoch, (int, float)) and not isinstance(epoch, bool) and epoch > 0:
        try:
            return datetime.datetime.fromtimestamp(epoch)
        except (OverflowError, OSError, ValueError):
            return None
    return None


class MHEnt:
    """ one MH entry as the window reads it (attributes of MyHeard plus the row fields of mh.list) """

    def __init__(self, row: dict, axip=None):
        self.row = dict(row)
        self.own_call = str(row.get('call') or '')
        self.port_id = int(row.get('port_id') or 0)
        self.port = str(row.get('port') or '')
        self.pac_n = int(row.get('pac_n') or 0)
        self.rej_n = int(row.get('rej_n') or 0)
        self.route = [str(d) for d in row.get('route') or []]
        self.first_seen = _time(row.get('first_seen'))
        self.last_seen = _time(row.get('last_seen'))
        self.proto = str(row.get('proto') or '')
        self.dx_alarm = bool(row.get('dx_alarm'))
        self.locator = str(row.get('locator') or '')
        dist = row.get('distance', -1)
        self.distance = dist if isinstance(dist, (int, float)) else -1
        self.typ = str(row.get('typ') or '')
        self.qth = str(row.get('qth') or '')
        symbol = row.get('aprs_symbol') or []
        self.aprs_symbol = tuple(symbol) if len(symbol) == 2 else None
        self.lat = row.get('lat')
        self.lon = row.get('lon')
        self.all_routes = [list(r) for r in row.get('all_routes') or []]
        self.last_dest = str(row.get('last_dest') or '')
        tos = row.get('to_calls') or []
        if isinstance(tos, dict):       # mh.by_port: {to_call: {route_text: epoch}} (path plot)
            self.to_calls = {str(to): {str(r): _time(t) for r, t in (routes or {}).items()}
                             for to, routes in tos.items() if isinstance(routes, dict)}
        else:                           # mh.station: calls only
            self.to_calls = list(tos)
        addr, fail = axip if axip else (('', 0), 0)
        self.axip_add = (str(addr[0]), _int(addr[1]))      # a redacted port ('*', remote GUI without plain): 0
        self.axip_fail = _int(fail)
        # PRIO 162: the cell 'Signal' of mh.list ('' without a value), its sort (stage, level) or None, grey/old
        self.rxq_cell = str(row.get('rxq_cell') or '')
        srt = row.get('rxq_sort')
        self.rxq_sort = tuple(srt) if isinstance(srt, (list, tuple)) and len(srt) == 2 else None
        self.rxq_old = bool(row.get('rxq_old'))


def _int(value) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def conn_hist_seq(ask, since: int = 0) -> tuple:
    """ (gen, next seq, entries, store) of the connect history stream mh.conn_hist, read until 'more' is False;
        ask(name, **args) -> the answer, None if refused or not answered (store None then) """
    from core.ui_port.streams import unpack
    entries, gen, seq, store = [], 0, int(since), None
    for _ in range(100):
        part = ask('mh.conn_hist', since=seq)
        if not isinstance(part, dict):
            break
        if entries and part.get('gen') != gen:       # reset while reading: from the start
            entries, seq = [], 0
            gen = part.get('gen')
            continue
        gen, seq = part.get('gen'), int(part.get('seq') or seq)
        entries += [unpack(e) for e in part.get('entries') or []]
        store = unpack(part.get('store') or {})
        if not part.get('more'):
            break
    return gen, seq, entries, store


class ConnHistSource:
    """ what ConnHistFeed.poll reads (get_conn_hist_seq) over the query mh.conn_hist - the side bar's connect
        history (GUI-177); ask(name, **args) as for conn_hist_seq.
        Audit 122 B1 (KOORDINATION>GUI-261): with a mirror (ConnHistMirror, hist_mirror) it answers from it at once
        and the new entries come without waiting - before, every tasker round of the side bar read mh.conn_hist
        blocking, up to 100 pages (remote GUI: one network round trip each, 'slowest=side_frame 0.15 s' live). The
        blocking read only while the mirror cannot ask (no client: disabled). """

    def __init__(self, ask, mirror=None):
        self._ask = ask
        self._mirror = mirror

    def get_conn_hist_seq(self, since: int = 0):
        mirror = self._mirror
        if mirror is not None:
            answer = mirror.read(since)
            if not mirror.disabled:
                return answer
        return conn_hist_seq(self._ask, since)[:3]

    def close(self):
        if self._mirror is not None:
            self._mirror.close()


class ConnHistMirror:
    """ R69 (V2): the connect history on the window side, read from mh.conn_hist without waiting. read(since) answers
        (gen, next seq, entries from since) at once from what came so far and asks for anything new (one query at a
        time, the next page as soon as one comes); a new gen (reset) reads again from 0. Keeps the newest keep
        entries. ask_async(name, args, done) -> ticket, 0 if it cannot (then disabled: the caller reads the old way);
        done(ok, error, value). on_new() after new entries or a new gen. Tk thread, Tk-free. """

    def __init__(self, ask_async, cancel, keep: int = ROWS_MAX, on_failed=None):
        self._ask_async, self._cancel, self._keep = ask_async, cancel, max(1, int(keep))
        self._on_failed = on_failed
        self.gen = None
        self.store = None
        self.disabled = False
        self.on_new = None
        self._entries = []
        self._start = 0             # seq of _entries[0]
        self._next = 0              # seq to ask from
        self._ticket = 0

    def read(self, since: int = 0) -> tuple:
        self._kick()
        start = max(0, int(since) - self._start)
        return self.gen, self._start + len(self._entries), self._entries[start:]

    def close(self):
        if isinstance(self._ticket, int) and self._ticket:
            self._cancel(self._ticket)
        self._ticket = 0

    def _kick(self):
        if self._ticket or self.disabled:
            return
        since, asking = self._next, object()
        self._ticket = asking       # an answer given at once (inside ask_async) clears it
        ticket = self._ask_async('mh.conn_hist', {'since': since}, lambda *a: self._answer(since, *a))
        if self._ticket is asking:
            self._ticket = ticket
            self.disabled = not ticket

    def _answer(self, since, ok, error='', value=None):
        from core.ui_port.streams import unpack
        self._ticket = 0
        if not ok or not isinstance(value, Mapping):
            if callable(self._on_failed):
                self._on_failed('mh.conn_hist', error)
            return                  # asked again at the next read
        gen, nxt = value.get('gen'), int(value.get('seq') or 0)
        entries = [unpack(e) for e in value.get('entries') or []]
        if gen != self.gen:
            self.gen, self._entries, self._start, self._next = gen, [], 0, 0
            if since:               # a reset while reading on: these seq numbers are of the new list - from 0
                self._changed()
                self._kick()
                return
        first = nxt - len(entries)
        if not self._entries or first != self._start + len(self._entries):
            self._entries, self._start = [], first          # the first answer, or entries dropped meanwhile
        self._entries += entries
        self._next = nxt
        cut = len(self._entries) - self._keep
        if cut > 0:
            del self._entries[:cut]
            self._start += cut
        if value.get('store') is not None:
            self.store = unpack(value.get('store'))
        if value.get('more'):
            self._kick()            # the next page at once
        if entries or not since:
            self._changed()

    def _changed(self):
        if callable(self.on_new):
            self.on_new()


def hist_mirror(owner, keep: int = ROWS_MAX, on_failed=None) -> ConnHistMirror:
    """ a ConnHistMirror asking over ui_access.core_query_async for owner (the MH window, the side bar) """
    from core.ui_port.plain import thaw
    from gui.guiMain import ui_access

    def ask_async(name, args, done):
        def answer(ok, error='', value=None):
            done(ok, error, thaw(value) if ok else None)
        answer.logs_failure = on_failed is not None     # P131: on_failed logs it, the async gate not
        return ui_access.core_query_async(owner, name, answer, **args)
    return ConnHistMirror(ask_async, lambda ticket: ui_access.core_query_cancel(owner, ticket), keep=keep,
                          on_failed=on_failed)


HIST_PAGE = 250             # mh.conn_hist_page: entries per page (mh_ui_port.HIST_PAGE_MAX)


class ConnHistPager:
    """ V1 (R70): the connect history older than the memory of the core, from its database over the query
        mh.conn_hist_page, a page at a time: load(done) asks for the next page (before_id 0 = below memory, then
        'next') and gives done(entries newest first) in the Tk thread; nothing while a page is on its way or once
        'more' was False. A refused or failed query is asked again after a growing wait (on_failed(error), logged by
        the facade; NETMAP-LEER R73: before it ended the older pages for good). reset(): from
        the newest page again, an answer on its way is dropped. ask_async(args, done) -> ticket (0: cannot): the
        facade names the query itself in its ui_access.core_query_async call (a slow query, R69 Testwache). Tk-free """

    def __init__(self, ask_async, cancel, limit: int = HIST_PAGE, on_failed=None):
        self._ask_async, self._cancel, self._limit = ask_async, cancel, int(limit)
        self._on_failed = on_failed
        self._next = 0
        self.more = True
        self._ticket = 0
        self._round = 0             # reset() counts on: an older answer is not for this list
        from gui.guiMain.ask_again import AskAgain
        self._again = AskAgain()

    @property
    def busy(self) -> bool:
        return bool(self._ticket)

    def load(self, done) -> bool:
        if self._ticket or not self.more or not self._again.due():
            return False
        rnd, asking = self._round, object()
        self._ticket = asking       # an answer given at once (inside ask_async) clears it
        ticket = self._ask_async({'before_id': self._next, 'limit': self._limit},
                                 lambda *a: self._answer(rnd, done, *a))
        if self._ticket is asking:
            self._ticket = ticket
            if not ticket:
                self.more = False   # no async query (no client): nothing older
        return bool(ticket)

    def _answer(self, rnd, done, ok, error='', value=None):
        from core.ui_port.streams import unpack
        if rnd != self._round:
            return
        self._ticket = 0
        if not ok or not isinstance(value, Mapping):
            self._again.failed()    # unknown, not 'nothing older': the next load after the wait
            if callable(self._on_failed):
                self._on_failed(error)
            return
        self._again.answered()
        entries = [unpack(e) for e in value.get('entries') or []]
        nxt = value.get('next')
        self.more = bool(value.get('more')) and isinstance(nxt, int) and not isinstance(nxt, bool) and nxt > 0
        if self.more:
            self._next = nxt
        done(entries)

    def reset(self):
        self.close()
        self._round += 1
        self._next, self.more = 0, True

    def close(self):
        if isinstance(self._ticket, int) and self._ticket:
            self._cancel(self._ticket)
        self._ticket = 0


class FacadeMH:
    """ MHList stand-in for the MH window (Tk thread) """

    def __init__(self, ui, clock=time.monotonic, owner=None):
        self._ui = ui
        self._clock = clock
        self._cache = {}            # key -> (time, value)
        self._failed = set()
        self._round_seen = set()    # A15: (name, args) with a first answer of the round cache
        self._rounds = self._round_cache(owner, clock) if ui is not None and owner is not None else None
        self._cfg = dict(ALARM_DEFAULTS)
        # TW-176/2 (R82): the defaults are only a stand-in - until mh.alarm_cfg answered they are never shown as the
        # real values nor saved (a save would overwrite the stored ones); asked again with a growing wait (R73)
        self.alarm_loaded = False
        self._alarm_again = AskAgain(clock=clock)
        self._cfg_jobs = {}         # job id -> the settings before the set
        self._hist_store = {}
        self._hist = self._hist_mirror(owner) if ui is not None and owner is not None else None   # R69 (V2)
        self._older = self._older_pager(owner) if ui is not None and owner is not None else None  # V1 (R70)
        self.on_refused = None      # callable(): a set of the alarm settings failed (window: show stored values)
        self.on_rounds = None       # A15: callable(): an answer of mh.list / mh.axip / dama.ports / dx history came
        self._owner = owner
        self._alarm_ticket = 0      # A15: mh.alarm_cfg on its way (query_async)
        # R66 (GUI-2 bug hunt): a closed client raised RuntimeError here and the MH window did not open
        self._sub = subscribe_or_none(ui, self._on_event, {'job_done'}, 'mh_window')
        self.reload_alarm_cfg()

    # ------------------------------------------------------------ reading
    def _round_cache(self, owner, clock):
        """ PRIO 98 (R68): mh.list, mh.axip and dama.ports per round (see the module text) """
        from core.ui_port.plain import thaw
        from gui.guiMain import ui_access
        from gui.guiMain.ui_query_cache import QueryCache

        from gui.guiMain.ui_query_cache import args_key

        def ask_async(name, args, done):
            key = (name, args_key(args))

            def answer(ok, error='', value=None):
                if ok:
                    self._failed.discard(name)
                    done(True, '', thaw(value))     # plain dicts and lists, kept once
                    if key not in self._round_seen:     # A15: a first answer - the window reads again at once;
                        self._round_seen.add(key)       # a renewal shows with the next refresh (no extra rounds)
                        self._round_answered()
                else:
                    self._log_failed(name, error)   # no done: the last answer stays, sent again after REFRESH_MAX_S
            answer.logs_failure = True              # P131: _log_failed writes the line, the async gate not
            return ui_access.core_query_async(owner, name, answer, **args)
        return QueryCache(lambda name, default, **args: self._ask_now(name, default, **args), ask_async,
                          lambda ticket: ui_access.core_query_cancel(owner, ticket), clock=clock, max_age_s=CACHE_S,
                          first_async=True)

    def _round_answered(self):
        """ A15: an answer of the round cache came - the short cache forgets what it read without it, the window
        reads again (on_rounds) """
        self._cache.clear()
        cb = self.on_rounds
        if callable(cb):
            try:
                cb()
            except Exception as ex:     # noqa: BLE001 - a closed window: nothing to show
                logger.debug(f"MH window: on_rounds: {ex!r}")

    def _hist_mirror(self, owner):
        return hist_mirror(owner, on_failed=self._log_failed)

    def _older_pager(self, owner):
        from cfg.log_helpers import log_throttled
        from core.ui_port.plain import thaw
        from gui.guiMain import ui_access

        def ask_async(args, done):          # a slow query: only over core_query_async (never synchronously)
            return ui_access.core_query_async(owner, 'mh.conn_hist_page', lambda ok, error='', value=None: done(
                ok, error, thaw(value) if ok else None), **args)

        def failed(error):
            log_throttled(logger, logging.WARNING, ('mh_conn_hist_page',), f"MH window: older connect history: {error}")
        return ConnHistPager(ask_async, lambda ticket: ui_access.core_query_cancel(owner, ticket), on_failed=failed)

    def conn_hist_older(self, done) -> bool:
        """ V1 (R70): the next older page of the connect history from the database - done(entries newest first)
            later in the Tk thread; False when nothing is asked (one on its way, none older, no client) """
        return self._older.load(done) if self._older is not None else False

    def conn_hist_older_more(self) -> bool:
        """ more can come from the database (or a page is on its way) """
        return self._older is not None and (self._older.more or self._older.busy)

    def conn_hist_older_reset(self):
        """ the window's list starts again (filter, reset, new list): older pages from the newest again """
        if self._older is not None:
            self._older.reset()

    @property
    def on_hist(self):
        return self._hist.on_new if self._hist is not None else None

    @on_hist.setter
    def on_hist(self, fnc):
        """ callable(): new connect history entries came (R69, V2) """
        if self._hist is not None:
            self._hist.on_new = fnc

    def _ask(self, name, default, **args):
        if self._rounds is not None and name in ROUND_NAMES:
            return self._rounds.get(name, default, **args)
        return self._ask_now(name, default, **args)

    def _ask_now(self, name, default, **args):
        if self._ui is None:
            return default
        try:
            value = self._ui.query(name, **args)
        except Exception as ex:     # noqa: BLE001 - refused (role), not there, core gone: empty
            self._log_failed(name, ex)
            return default
        self._failed.discard(name)
        return value

    def _log_failed(self, name, error):
        if name not in self._failed:
            self._failed.add(name)
            if name not in QUIET:
                logger.warning(f"MH window: {name}: {error}")

    def dama_ports(self) -> list:
        """ the rows of dama.ports (PRIO 46 marks), [] refused or without core """
        rows = self._ask('dama.ports', None)
        return list(rows) if isinstance(rows, (list, tuple)) else []

    def _cached(self, key, fnc):
        now = self._clock()
        hit = self._cache.get(key)
        if hit is not None and now - hit[0] < CACHE_S:
            return hit[1]
        value = fnc()
        self._cache[key] = (now, value)
        return value

    def invalidate(self, keep: bool = False, names=None):
        """ keep False (an own reset): the kept lists (of names, all with None) go, the next read asks for the
        new ones (A15: without waiting) and their first answer is shown at once. keep True (A15, the window shown
        again): the kept lists stay shown and are renewed now without waiting (the next refresh shows them) """
        self._cache.clear()
        if self._rounds is None:
            return
        for name in (names if names is not None else (None,)):
            if keep:
                self._rounds.invalidate(name)
            else:
                self._rounds.drop(name)
        if not keep:
            self._round_seen.clear()

    def _pages(self, name, **args) -> list:
        rows, offset = [], 0
        while len(rows) < ROWS_MAX:
            page = self._ask(name, None, offset=offset, limit=LIST_MAX, **args)
            if not isinstance(page, Mapping):
                break
            got = list(page.get('rows') or [])
            rows += got
            # TW-P147-1: the core cuts a page by bytes and says where the next one starts (None: the end); an older
            # core without 'next': by the rows
            nxt = page.get('next', offset + len(got))
            if not got or not isinstance(nxt, int) or isinstance(nxt, bool) or nxt <= offset \
                    or nxt >= int(page.get('total') or 0):
                break
            offset = nxt
        return rows[:ROWS_MAX]

    def _axip(self) -> dict:
        """ {(call, port_id): ((host, port), fail)}; admin only - refused: {} (AXIP columns empty) """
        def read():
            out = {}
            for ent in self._ask('mh.axip', None) or []:
                try:
                    out[(str(ent['call']), int(ent['port_id']))] = (tuple(ent['addr']), int(ent.get('fail') or 0))
                except (KeyError, TypeError, ValueError):
                    continue
            return out
        return self._cached(('axip',), read)

    def get_sort_mh_entry(self, flag_str: str = 'last', reverse: bool = False) -> dict:
        def read():
            axip = self._axip()
            local = flag_str == rxq_column.SORT_FLAG        # PRIO 162: the core sorts no 'Signal' - sorted here
            ents = [MHEnt(row, axip.get((str(row.get('call')), int(row.get('port_id') or 0))))
                    for row in self._pages('mh.list', sort='last' if local else flag_str, reverse=bool(reverse))]
            if local:
                ents = rxq_column.sort_entries(ents, reverse=bool(reverse))
            return OrderedDict(enumerate(ents))
        return self._cached(('list', flag_str, bool(reverse)), read)

    def is_dx_alarm_f_call(self, call: str) -> bool:
        for ent in self.get_sort_mh_entry().values():
            if ent.own_call == call and ent.dx_alarm:
                return True
        return False

    @staticmethod
    def proto_label(ent) -> str:
        return getattr(ent, 'proto', '')

    def mh_get_data_fm_call(self, call: str, port_id: int = ANY_PORT):
        if not call:
            return None
        row = self._cached(('station', call, port_id),
                           lambda: self._ask('mh.station', None, call=str(call), port_id=int(port_id)))
        return MHEnt(row) if isinstance(row, dict) else None

    def get_dx_alarm_perma_his(self) -> dict:
        """ {key: entry} oldest first, as MHList (entries unpacked: ts as datetime) """
        from core.ui_port.streams import unpack
        out = OrderedDict()
        for i, raw in enumerate(self._ask('mh.dx_alarm_history', []) or []):
            ent = unpack(raw)
            if isinstance(ent, dict):
                out[ent.get('key') or i] = ent
        return out

    def get_mh_db_by_port(self, port_id: int) -> dict:
        """ {call: MHEnt} of one port with last_dest and to_calls routes (classic path plot: mh.by_port) """
        return {str(r.get('call')): MHEnt(r) for r in self._pages('mh.by_port', port_id=int(port_id))}

    @property
    def MH_db(self) -> dict:      # noqa: N802 - the name of MHList
        """ {port_id: {call: MHEnt}} of the stations with a route (enhanced path plot: mh.paths) """
        out = {}
        for row in self._pages('mh.paths'):
            out.setdefault(int(row.get('port_id') or 0), {})[str(row.get('call'))] = MHEnt(row)
        return out

    def get_netplan_data(self) -> dict:
        data = self._ask('mh.netplan', {}) or {}
        out = {}
        for pid, nodes in data.items():
            try:
                out[int(pid)] = {str(n): [list(p) for p in paths or []] for n, paths in (nodes or {}).items()}
            except (TypeError, ValueError):
                continue
        return out

    # ------------------------------------------------------------ connect history (ConnHistFeed.poll)
    def get_conn_hist_seq(self, since: int = 0):
        """ (gen, next seq, entries) as MHList: from the mirror at once (R69, V2; what is new comes later), else
            reads the stream until 'more' is False """
        if self._hist is not None:
            answer = self._hist.read(since)
            if not self._hist.disabled:
                if self._hist.store is not None:
                    self._hist_store = self._hist.store
                return answer
        gen, seq, entries, store = conn_hist_seq(lambda name, **args: self._ask(name, None, **args), since)
        if store is not None:
            self._hist_store = store
        return gen, seq, entries

    def conn_hist_store_state(self) -> dict:
        return dict(self._hist_store)

    # ------------------------------------------------------------ alarm settings
    def reload_alarm_cfg(self) -> bool:
        """ mh.alarm_cfg: True when the real values are here. Without an answer (busy, refused, no core) the
            stand-in values stay, alarm_loaded stays False and the next alarm_cfg_ready() after the wait asks again """
        from core.ui_port.streams import unpack

        def take(cfg) -> bool:
            if isinstance(cfg, Mapping):
                self._cfg = dict(ALARM_DEFAULTS, **unpack(cfg))
                self.alarm_loaded = True
                self._alarm_again.answered()
                return True
            self._alarm_again.failed()
            return False
        if self._alarm_ticket:
            return False                # its answer is on the way
        if self._ui is not None and self._owner is not None:
            # A15 (N165, R83): asked without waiting - the window's tasker shows the values when they came
            from gui.guiMain import ui_access

            def done(ok, error='', value=None):
                self._alarm_ticket = 0
                if not ok:
                    self._log_failed('mh.alarm_cfg', error)
                take(value if ok else None)
            done.logs_failure = True
            ticket = ui_access.core_query_async(self._owner, 'mh.alarm_cfg', done)
            if ticket:
                self._alarm_ticket = int(ticket)
                return False
        return take(self._ask('mh.alarm_cfg', None))

    def alarm_cfg_ready(self) -> bool:
        """ the real alarm values are loaded; if not, asks again once the wait is over (the window's tasker) """
        if self.alarm_loaded:
            return True
        if not self._alarm_again.due():
            return False
        return self.reload_alarm_cfg()

    def __getattr__(self, name):
        if name.startswith(('parm_', 'alarm_')):
            cfg = self.__dict__.get('_cfg') or {}
            if name in cfg:
                return cfg[name]
        raise AttributeError(name)

    def get_alarm_cfg(self) -> dict:
        return dict(self._cfg)

    def set_alarm_cfg(self, cfg: dict) -> bool:
        """ mh.set_alarm_cfg (admin): shown at once, undone if the core refuses it (on_refused) """
        if self._ui is None:
            return False
        if not self.alarm_loaded:
            # TW-176/2: the values shown are not the stored ones - a save would overwrite them
            logger.warning("MH window: alarm settings not loaded yet, not saved")
            return False
        before = dict(self._cfg)
        try:
            job = self._ui.call('mh.set_alarm_cfg', cfg=dict(cfg))
        except Exception as ex:     # noqa: BLE001 - CommandRefused (no admin): nothing changed
            logger.warning(f"MH window: alarm settings: {ex}")
            return False
        self._cfg.update(cfg)
        self._cfg_jobs[job] = before
        return True

    # ------------------------------------------------------------ resets (admin)
    def _reset(self, what: str) -> bool:
        if self._ui is None:
            return False
        try:
            self._ui.call('mh.reset', what=what)
        except Exception as ex:     # noqa: BLE001 - CommandRefused (no admin)
            logger.warning(f"MH window: reset {what}: {ex}")
            return False
        # A15 (N165, R83): only the reset list goes (empty at once, its new answer without waiting); the others
        # stay shown - closing the window resets the DX alarms, the reopened MH list was empty until its answer
        self.invalidate(names=RESET_NAMES.get(what))
        return True

    def reset_mainMH(self):         # noqa: N802 - names of MHList
        return self._reset('main')

    def reset_dxHistory(self):      # noqa: N802
        return self._reset('dx_history')

    def reset_dx_alarm_his(self):
        return self._reset('dx_alarm')

    def reset_conn_hist(self):
        return self._reset('conn_hist')

    # ------------------------------------------------------------ events (Tk thread)
    def drain(self):
        # R69 (leak check): always - the subscription gets job_done of every job of the GUI's client (other
        # windows, too); read only while an alarm setting was on the way, they piled up to the queue's limit
        if self._sub is not None:
            self._sub.drain()

    def _on_event(self, kind, fields):
        before = self._cfg_jobs.pop(fields.get('id'), None)
        if before is None or fields.get('ok'):
            return
        logger.warning(f"MH window: alarm settings not taken: {fields.get('error')}")
        self._cfg = before
        self.reload_alarm_cfg()
        if callable(self.on_refused):
            self.on_refused()

    def close(self):
        if self._alarm_ticket and self._owner is not None:
            from gui.guiMain import ui_access
            ui_access.core_query_cancel(self._owner, self._alarm_ticket)     # A15: a late answer finds nothing
        self._alarm_ticket = 0
        self.on_rounds = None
        if self._rounds is not None:
            self._rounds.close()        # PRIO 98 (R68): renewals on the way cancelled
        if self._hist is not None:
            self._hist.close()
        if self._older is not None:
            self._older.close()
        if self._sub is not None:
            self._ui.unsubscribe(self._sub)
            self._sub = None
