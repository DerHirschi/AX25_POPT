"""
NETX sender of the kinds routes and links (doc/protokolle/bbs_netx.md 2.1, 3.2, 3.2.1, 5.1, 6.1; R82,
KOORDINATION>BBS-255).

Per PoPT partner with netx and the kind on (bbs_cfg_compat.netx_on):
* interval run: daily (R83, KOORDINATION>BBS-302), weekly (Monday) or monthly (first Monday of the month) at 03:30
  local time plus a random offset of 0-30 min, given once per partner and kept (the same offset every day); a whole run of each kind on, at most once per slot. A kind switched
  on waits for its next slot ('send now' sends at once).
* change update (3.2.1, global switch netx_change_update): rows changed against what was sent last -> after the
  quiet time, at most one a UTC day, never when an interval run is due within 24 h (ChangeThrottle). With 'daily'
  the next run is always within 24 h: there is NO change update at all - on purpose, the daily run carries it. A delta is
  built against the last whole run (delta=<its seq>, its snapshot), a delta bigger than half goes whole. A change
  that went back sends nothing.
* send now: one whole run of each kind on, at most one a UTC day per partner and kind.
Each run gets a new own seq (SeqStore.next_seq, stored before the mail is built; none at zzzz). The rows are cut
into parts of at most 6 KiB / 200 lines (bbs_netx.build), at most 8; then trunc=1. Before a part goes out the
whole text is checked with mask_ips (6.1): a hit drops the run and logs a WARNING.
3.2.3 (variant A): Sender.wp_part(call) -> a WP part or None; its lines go before the block of part 1 of the run
(then one empty line), as many as keep the mail under bbs_netx.MAIL_MAX (the rest waits behind the WP cursor). The
part is told take(n) once part 1 is queued, separate() when not one line fits (then WP goes alone).

    SendState(folder, persist)          per partner: offset, per kind last whole seq/time/snapshot, sent snapshot,
                                        throttle, send-now day (netx_send.json, 0600, atomic)
    Sender(state, seq_store, own_head, clock)
        .step(partners, rows_of, key_of, send, change_on, quiet_min, now) -> number of runs sent
        .send_now(call, kinds, rows_of, key_of, send, now) -> number of runs sent
    partners: [(call, pcfg)]; rows_of(kind) -> (rows, trunc); key_of(call) -> bytes or None;
    send(call, kind, seq, part, n, text) -> bool (the BBS queues the PN)
Kind udb (3.7, R83 A6): in the interval slot of the partner (no change update, no WP part), when the hook
Sender.udb_parts(call, since) gives (texts, rev_to) - the UDS1 parts of the user DB since the cursor, Base64 - each
part is one NETX block of kind udb without rows, the UDS1 text after END (bbs_netx.build tail), parts i/n of one
seq. The cursor (per partner 'udb': {ts, rev, seq of the last run}) moves to rev_to once every part is queued; None (nothing new, not a
sync partner, no reader at the partner) only marks the slot as done. 'send now' sends it too (once a UTC day).
No Tk, no DB. Calls and values only from bbs_netx_change (the positive list of 2.2).
"""
import copy
import json
import os
import random
import threading
import time

from bbs import bbs_netx
from bbs import bbs_netx_change as nc
from bbs.bbs_cfg_compat import netx_on, new_key
from cfg.logger_config import BBS_LOG

KINDS = ('routes', 'links')
UDB = 'udb'                     # its own run (3.7): never in KINDS (rows, snapshots, change update)
FILE_NAME = 'netx_send.json'
FILE_MODE = 0o600
SLOT = (3, 30)                  # 03:30 local
SPREAD_S = 1800                 # + 0-30 min per partner
DAY = 86400
PARTNERS_MAX = 500
LOG_TAG = 'BBS NETX send: '


# ---------------------------------------------------------------- schedule
def _slot_at(y, m, d, offset: int) -> float:
    return time.mktime((y, m, d, SLOT[0], SLOT[1], 0, 0, 0, -1)) + offset


def _is_slot_day(interval: str, tm) -> bool:
    if interval == 'daily':
        return True                 # every day 03:30 + the partner's offset (no change update: see the head)
    return tm.tm_wday == 0 and (interval != 'monthly' or tm.tm_mday <= 7)


def last_slot(interval: str, now: float, offset: int = 0):
    """ the newest slot <= now (local time), None when none in the last 40 days (cannot happen) """
    for back in range(0, 41):
        tm = time.localtime(now - back * DAY)
        if _is_slot_day(interval, tm):
            at = _slot_at(tm.tm_year, tm.tm_mon, tm.tm_mday, offset)
            if at <= now:
                return at
    return None


def next_slot(interval: str, now: float, offset: int = 0):
    for ahead in range(0, 41):
        tm = time.localtime(now + ahead * DAY)
        if _is_slot_day(interval, tm):
            at = _slot_at(tm.tm_year, tm.tm_mon, tm.tm_mday, offset)
            if at > now:
                return at
    return None


# ---------------------------------------------------------------- parts
def split(head: dict, rows, key=None, parts_max: int = bbs_netx.PARTS_MAX):
    """ -> (texts, trunc): the block rows cut into parts that build; over parts_max parts the rest is left out and
        every part carries trunc=1. A run without rows is one part. """
    rows = list(rows or ())
    size_head = dict(head, part=f'1/{parts_max}', trunc='1')
    chunks, cur = [], []
    for row in rows:
        try:
            bbs_netx.build(size_head, cur + [row], key=key)
            cur.append(row)
            continue
        except ValueError:
            if not cur:
                raise                       # one row alone never fits: the caller's error
        chunks.append(cur)
        cur = [row]
        if len(chunks) >= parts_max:
            cur = None
            break
    trunc = cur is None or bool(head.get('trunc') == '1')
    if cur:
        chunks.append(cur)
    if not chunks:
        chunks = [[]]
    chunks = chunks[:parts_max]
    n = len(chunks)
    out = []
    for i, chunk in enumerate(chunks, 1):
        h = dict(head)
        h.pop('trunc', None)
        if n > 1:
            h['part'] = f'{i}/{n}'
        if trunc:
            h['trunc'] = '1'
        out.append(bbs_netx.build(h, chunk, key=key))
    return out, trunc


def join_wp(lines, block: str) -> str:
    """ 3.2.3: the WP lines, one empty line, the block """
    return '\n'.join(lines) + '\n\n' + block


def has_ip(text: str) -> bool:
    from core.notify.targets import mask_ips
    return mask_ips(text) != text


# ---------------------------------------------------------------- state
def _new_partner() -> dict:
    return {'offset': random.randint(0, SPREAD_S), 'kinds': {}, 'throttle': {}, 'now_day': {}, 'seen': {}}


def _kind_ok(st) -> bool:
    return isinstance(st, dict) and all(k in ('whole_seq', 'whole_ts', 'snap', 'sent') for k in st) \
        and (st.get('whole_seq') is None or (isinstance(st.get('whole_seq'), int)
                                             and not isinstance(st.get('whole_seq'), bool)
                                             and 0 < st['whole_seq'] <= bbs_netx.SEQ_MAX)) \
        and isinstance(st.get('whole_ts', 0), (int, float)) and not isinstance(st.get('whole_ts', 0), bool) \
        and all(st.get(k) is None or (isinstance(st[k], dict) and all(isinstance(v, list) for v in st[k].values()))
                for k in ('snap', 'sent'))


def _udb_ok(st) -> bool:
    seq = st.get('seq') if isinstance(st, dict) else None
    if seq is not None and (not isinstance(seq, int) or isinstance(seq, bool) or not 0 < seq <= bbs_netx.SEQ_MAX):
        return False
    return isinstance(st, dict) and set(st) <= {'ts', 'rev', 'seq'} \
        and isinstance(st.get('ts', 0), (int, float)) and not isinstance(st.get('ts', 0), bool) \
        and isinstance(st.get('rev', 0), int) and not isinstance(st.get('rev', 0), bool) and st.get('rev', 0) >= 0


def _clean(raw) -> dict:
    """ the file as it must be, ValueError otherwise (then a fresh state: a whole run repairs everything) """
    if not isinstance(raw, dict) or raw.get('v') != 1 or not isinstance(raw.get('partners'), dict):
        raise ValueError('form')
    out = {}
    for call, ent in raw['partners'].items():
        if not (isinstance(call, str) and bbs_netx.CALL_RE.match(call) and isinstance(ent, dict)):
            raise ValueError('partner')
        off = ent.get('offset')
        if not isinstance(off, int) or isinstance(off, bool) or not 0 <= off <= SPREAD_S:
            raise ValueError('offset')
        kinds = ent.get('kinds')
        if not isinstance(kinds, dict) or any(k not in KINDS or not _kind_ok(v) for k, v in kinds.items()):
            raise ValueError('kinds')
        now_day = ent.get('now_day')
        if not isinstance(now_day, dict) or any(k not in KINDS + (UDB,) or not isinstance(v, str)
                                                for k, v in now_day.items()):
            raise ValueError('now_day')
        udb = ent.get('udb')
        if udb is not None and not _udb_ok(udb):
            raise ValueError('udb')
        seen = ent.get('seen', {})
        if not isinstance(seen, dict) or any(k not in KINDS or not isinstance(v, dict) for k, v in seen.items()):
            raise ValueError('seen')
        out[call] = {'offset': off, 'kinds': copy.deepcopy(kinds), 'now_day': dict(now_day),
                     **({'udb': dict(udb)} if udb is not None else {}),
                     'seen': copy.deepcopy(seen),
                     'throttle': dict(ent.get('throttle')) if isinstance(ent.get('throttle'), dict) else {}}
    if len(out) > PARTNERS_MAX:
        raise ValueError('partners')
    return out


class SendState:
    def __init__(self, folder: str, persist: bool = True):
        self._path = os.path.join(folder, FILE_NAME)
        self._persist = persist
        self._lock = threading.Lock()
        self._data = {}
        if persist:
            self._load()

    def _load(self):
        try:
            with open(self._path, encoding='utf-8') as f:
                self._data = _clean(json.load(f))
        except FileNotFoundError:
            self._data = {}
        except (OSError, ValueError) as ex:
            BBS_LOG.warning(LOG_TAG + f'{FILE_NAME} not read ({type(ex).__name__}): next runs are whole')
            self._data = {}

    def partner(self, call: str) -> dict:
        """ the (mutable) entry of a partner; the caller holds no lock (one cron thread) """
        with self._lock:
            ent = self._data.get(call)
            if ent is None:
                ent = self._data[call] = _new_partner()
            return ent

    def keep_only(self, calls):
        with self._lock:
            for call in [c for c in self._data if c not in set(calls)]:
                del self._data[call]

    def get(self, call: str) -> dict:
        with self._lock:
            return copy.deepcopy(self._data.get(call) or {})

    def save(self) -> bool:
        if not self._persist:
            return True
        with self._lock:
            text = json.dumps({'v': 1, 'partners': self._data}, sort_keys=True)
        tmp = self._path + '.tmp'
        try:
            os.makedirs(os.path.dirname(self._path) or '.', exist_ok=True)
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, FILE_MODE)
            with os.fdopen(fd, 'w', encoding='utf-8') as f:
                f.write(text)
            os.chmod(tmp, FILE_MODE)
            os.replace(tmp, self._path)
            return True
        except OSError as ex:
            BBS_LOG.error(LOG_TAG + f'{FILE_NAME} not written: {ex!r}')
            try:
                os.remove(tmp)
            except OSError:
                pass                        # nothing left to clean up: the old file stays as it was
            return False


# ---------------------------------------------------------------- sender
class Sender:
    def __init__(self, state: SendState, seq_store, own_head: dict, clock=time.time):
        """ own_head: {call, bbs, sw} of this box """
        self._state = state
        self._seq = seq_store
        self._own = dict(own_head)
        self._clock = clock
        self.counts = {'whole': 0, 'delta': 0, 'went_back': 0, 'ip_dropped': 0, 'no_seq': 0, 'not_queued': 0,
                       'wp_joined': 0, 'wp_alone': 0, 'udb': 0, 'udb_none': 0}
        self.wp_part = None             # fn(call) -> WP part (lines, take(n), separate()) or None (3.2.3)
        self.udb_parts = None           # fn(call, since) -> ([UDS1 text, ...], rev_to) or None (3.7)

    def state(self, call: str) -> dict:
        """ a copy of the send state of one partner (bbs.netx_state), {} if none """
        return self._state.get(call)

    # ------------------------------------------------------------ one run
    def _run(self, call, kind, rows, trunc, key, send, delta=None) -> int:
        """ one run with a new seq -> its seq, 0 when it did not go out """
        seq = self._seq.next_seq()
        if seq is None:
            self.counts['no_seq'] += 1
            BBS_LOG.error(LOG_TAG + 'no further seq (zzzz or the seq file not written): NETX stops')
            return 0
        head = dict(self._own, kind=kind, seq=bbs_netx.seq36(seq), gen=bbs_netx.gen_text(self._clock()))
        if trunc:
            head['trunc'] = '1'
        if delta is not None:
            head['delta'] = bbs_netx.seq36(delta)
        texts, _cut = split(head, rows, key)
        if any(has_ip(t) for t in texts):
            self.counts['ip_dropped'] += 1
            BBS_LOG.warning(LOG_TAG + f'{kind} to {call}: an IP address in the run, not sent (6.1)')
            return 0
        part, n_wp = self._wp_of(call, texts[0])
        if n_wp:
            texts[0] = join_wp(part.lines[:n_wp], texts[0])
        for i, text in enumerate(texts, 1):
            if not send(call, kind, seq, i, len(texts), text):
                self.counts['not_queued'] += 1
                return 0
            if i == 1 and n_wp:             # 3.2.3: the WP cursor moves once part 1 is queued
                self.counts['wp_joined'] += 1
                self._wp_call(part.take, n_wp)
        self.counts['delta' if delta is not None else 'whole'] += 1
        return seq

    def _wp_of(self, call, first: str):
        """ (WP part, lines that fit beside part 1) - (None, 0) without one; not one fits: WP goes alone """
        if not callable(self.wp_part):
            return None, 0
        part = self._wp_call(self.wp_part, call)
        lines = list(getattr(part, 'lines', None) or ()) if part is not None else []
        if not lines:
            return None, 0
        n_wp = len(lines)
        while n_wp and len(join_wp(lines[:n_wp], first)) > bbs_netx.MAIL_MAX:
            n_wp -= 1
        if not n_wp:
            self.counts['wp_alone'] += 1
            self._wp_call(part.separate)
        return part, n_wp

    @staticmethod
    def _wp_call(fnc, *args):
        """ WP is the user DB's: its error never stops the NETX run """
        try:
            return fnc(*args)
        except Exception as ex:     # noqa: BLE001 - the run goes without WP lines
            BBS_LOG.error(LOG_TAG + f'WP part: {ex!r}')
            return None

    def _whole(self, call, ent, kind, got, key, send, now) -> bool:
        rows, trunc = got
        seq = self._run(call, kind, nc.encode(kind, rows), trunc, key, send)
        if not seq:
            return False
        snap = nc.snapshot(kind, rows)
        ent['kinds'][kind] = {'whole_seq': seq, 'whole_ts': now, 'snap': snap, 'sent': snap}
        return True

    # ------------------------------------------------------------ udb (3.7)
    def _udb_run(self, call, ent, key, send, now) -> int:
        """ one udb run to call: 1 when it went out, 0 otherwise; the slot counts as done unless a part was not
            queued or no seq was left (then the run stays due) """
        st = ent.setdefault('udb', {'ts': 0, 'rev': 0})
        got = None
        if callable(self.udb_parts):
            try:
                got = self.udb_parts(call, int(st.get('rev', 0)))
            except Exception as ex:     # noqa: BLE001 - the user DB's error never stops the NETX step
                BBS_LOG.error(LOG_TAG + f'udb to {call}: {ex!r}')
                got = None
        texts, rev_to = got if got else ([], None)
        texts = [str(t) for t in (texts or ())][:bbs_netx.PARTS_MAX]
        if not texts:
            self.counts['udb_none'] += 1
            st['ts'] = now
            return 0
        seq = self._seq.next_seq()
        if seq is None:
            self.counts['no_seq'] += 1
            BBS_LOG.error(LOG_TAG + 'no further seq (zzzz or the seq file not written): NETX stops')
            return 0
        head = dict(self._own, kind=UDB, seq=bbs_netx.seq36(seq), gen=bbs_netx.gen_text(self._clock()))
        n = len(texts)
        try:
            blocks = [bbs_netx.build(dict(head, **({'part': f'{i}/{n}'} if n > 1 else {})), (), key=key, tail=t)
                      for i, t in enumerate(texts, 1)]
        except ValueError as ex:
            BBS_LOG.error(LOG_TAG + f'udb to {call}: a part does not build ({ex})')
            st['ts'] = now
            return 0
        if any(has_ip(b.split(bbs_netx.END, 1)[0]) for b in blocks):     # 6.1: the head; the tail is Base64
            self.counts['ip_dropped'] += 1
            BBS_LOG.warning(LOG_TAG + f'udb to {call}: an IP address in the run, not sent (6.1)')
            st['ts'] = now
            return 0
        for i, text in enumerate(blocks, 1):
            if not send(call, UDB, seq, i, n, text):
                self.counts['not_queued'] += 1
                return 0
        st['ts'], st['seq'] = now, seq
        if isinstance(rev_to, int) and not isinstance(rev_to, bool) and rev_to >= 0:
            st['rev'] = max(int(st.get('rev', 0)), rev_to)
        self.counts['udb'] += 1
        return 1

    # ------------------------------------------------------------ cron
    def step(self, partners, rows_of, key_of, send, change_on: bool = True, quiet_min: int = nc.QUIET_DEFAULT,
             now: float = None) -> int:
        now = self._clock() if now is None else float(now)
        cache, sent = {}, 0

        def rows(kind):
            if kind not in cache:
                cache[kind] = rows_of(kind)
            return cache[kind]

        for call, pcfg in partners:
            kinds = [k for k in KINDS if netx_on(pcfg, k)]
            udb = netx_on(pcfg, UDB)
            if not kinds and not udb:
                continue
            ent = self._state.partner(call)
            interval = new_key(pcfg, 'netx_interval')
            slot = last_slot(interval, now, ent['offset'])
            if udb:
                ust = ent.setdefault('udb', {'ts': now, 'rev': 0})     # switched on: waits for its next slot
                if slot is not None and ust['ts'] < slot:
                    sent += self._udb_run(call, ent, key_of(call), send, now)
            if not kinds:
                continue
            throttle = nc.ChangeThrottle.from_dict(ent.get('throttle'), quiet_min, now=now)
            for k in kinds:                 # 3.2: a kind switched on waits for its next slot (or 'send now')
                ent['kinds'].setdefault(k, {'whole_seq': None, 'whole_ts': now, 'snap': None, 'sent': None})
            whole_due = [k for k in kinds if slot is not None and ent['kinds'][k]['whole_ts'] < slot]
            key = key_of(call)
            if whole_due:
                for kind in whole_due:
                    sent += self._whole(call, ent, kind, rows(kind), key, send, now)
                throttle.whole_run_sent()
                ent['throttle'] = throttle.to_dict()
                continue
            if not change_on:
                continue
            snaps = {k: nc.snapshot(k, rows(k)[0]) for k in kinds}
            changed = [k for k in kinds if snaps[k] != ent['kinds'].get(k, {}).get('sent')]
            seen = ent.setdefault('seen', {})
            if changed and any(seen.get(k) != snaps[k] for k in changed):
                throttle.note_change(now)   # a further change: the quiet time starts again
            for k in kinds:
                seen[k] = snaps[k]
            if not changed and throttle.last_change is not None:
                throttle.went_back()        # nothing differs from what was sent: nothing waits
                self.counts['went_back'] += 1
            if changed and throttle.state(now, next_slot(interval, now, ent['offset'])) == 'due':
                any_sent = False
                for kind in changed:
                    one = self._change(call, ent, kind, rows(kind), key, send, now)
                    any_sent = any_sent or one
                    sent += one
                if any_sent:
                    throttle.sent(now)
            ent['throttle'] = throttle.to_dict()
        self._state.save()
        return sent

    def _change(self, call, ent, kind, got, key, send, now) -> bool:
        rows, trunc = got
        st = ent['kinds'].get(kind) or {}
        how, block = nc.plan(kind, rows, st.get('snap'), st.get('whole_seq'))
        if how == 'none':
            if st.get('sent') == nc.snapshot(kind, rows):
                return False
            how = 'whole'                   # back to the base after a delta: the whole (small) run says so
        if how == 'whole':
            return self._whole(call, ent, kind, got, key, send, now)
        if not self._run(call, kind, block, trunc, key, send, delta=st['whole_seq']):
            return False
        st['sent'] = nc.snapshot(kind, rows)       # the base (whole_seq, snap) stays: the next delta builds on it
        return True

    def send_now(self, call: str, pcfg, rows_of, key_of, send, now: float = None) -> int:
        """ the sysop's 'send now': one whole run of each kind on, at most one a UTC day per kind """
        now = self._clock() if now is None else float(now)
        day = time.strftime('%Y-%m-%d', time.gmtime(now))
        ent, sent = self._state.partner(call), 0
        key = key_of(call)
        for kind in [k for k in KINDS if netx_on(pcfg, k)]:
            if ent['now_day'].get(kind) == day:
                continue
            if self._whole(call, ent, kind, rows_of(kind), key, send, now):
                ent['now_day'][kind] = day
                sent += 1
        if netx_on(pcfg, UDB) and ent['now_day'].get(UDB) != day:
            if self._udb_run(call, ent, key, send, now):
                ent['now_day'][UDB] = day
                sent += 1
        self._state.save()
        return sent
