"""
PRIO 158 (KOORDINATION>BBS-205/206/207, sketch DEV-BBS/berichte/SKIZZE_PRIO158_ERREICHBARKEIT.md): reachability
profile of a forward partner -> a call window suggestion.

Every real connect try to a configured partner (automatic or by hand, never one held back by backoff, window or
switch) and every forward session the partner opens with us is noted as one state per partner and calendar hour
(local time, like the scheduler): 'ok' (reached at least once in that hour) or 'fail' (only failures). An 'ok'
wins over a 'fail' of the same hour, so how often PoPT tried does not bend the profile (42 tries in 3.5 h = 4 h).
The way (AXIP, radio, own node) is kept per hour, the profile can be read per way. 8 weeks are kept.

The grid is weekday x hour: n observed calendar hours, k reached. A suggestion is ONE window in the call window
format of block A (bbs_fwd_window, 'window_from'/'window_to'/'window_days', from > to runs over midnight and the
part after midnight belongs to the day the window started) - only with enough data, only for a partner that is not
reachable most of the time anyway, and only if the window is clearly better inside than outside. It is never
applied here: the sysop takes it over by a click (the facade, later the BBS window).

Pure: no Tk, no DB, no core; clock injectable. One file data/bbs/fwd_reach.json, 0600, written atomically. Per
partner one 24 character string per day: a character holds the three ways of one hour ('.' = no try; else the
letter 'A' + (axip * 9 + radio * 3 + node) - 1 with 0 = no try, 1 = failed, 2 = reached), so 256 partners x 8
weeks stay well under FILE_MAX.
"""
import datetime
import hashlib
import json
import logging
import os
import random
import tempfile
import time

from cfg.log_helpers import log_throttled
from cfg.logger_config import BBS_LOG

# thresholds (KOORDINATION>BBS-207 F6) - constants on purpose, no config
MIN_WEEKS = 3               # data from at least 3 weeks ...
MIN_HOURS = 60              # ... and at least 60 observed hours
GOOD = 0.8                  # a cell / the window inside: reached at least so often
BAD = 0.2                   # a cell / the hours outside the window: reached at most so often
NO_SUGGEST_ABOVE = 0.9      # a partner reached this often in all gets no suggestion
CELL_MIN = 2                # a grid cell needs this many observed hours to be good / bad / mixed
SIDE_MIN = 10               # inside and outside of a suggestion each need this many observed hours
KEEP_DAYS = 56              # 8 weeks
DECLINE_DAYS = 91           # a declined suggestion stays quiet 3 months (like bbs_net_data)
CALLS_MAX = 256             # partners kept (only configured partners are noted)
FILE_MAX = 2 * 1024 * 1024
SAVE_EVERY_S = 60
PROBE_EVERY_S = 7 * 86400   # the weekly probe outside an adopted window (KOORDINATION>BBS-207 F3, SECURITY>BBS-98)

WAYS = ('a', 'r', 'n')      # AXIP, radio, own node
WAY_AXIP, WAY_RADIO, WAY_NODE = WAYS
FILE_NAME = 'fwd_reach.json'
_DAYS_MAX = KEEP_DAYS + 2
_NONE, _FAIL, _OK = 0, 1, 2

CELL_GOOD, CELL_MIXED, CELL_BAD, CELL_UNKNOWN = 'good', 'mixed', 'bad', 'unknown'
NO_DATA, MOSTLY_REACHED, NO_WINDOW, DECLINED, SUGGEST = 'few_data', 'mostly_reached', 'no_window', 'declined', 'ok'


def _base(call) -> str:
    return str(call or '').strip().upper().split('-')[0][:10]


def _day_hour(ts: float) -> tuple:
    dt = datetime.datetime.fromtimestamp(ts)
    return dt.strftime('%Y%m%d'), dt.hour


def _decode(char: str) -> tuple:
    """ one hour -> (axip, radio, node) each _NONE / _FAIL / _OK """
    if not char or char == '.' or not 'A' <= char <= 'Z':
        return _NONE, _NONE, _NONE
    idx = ord(char) - ord('A') + 1
    return idx // 9, idx // 3 % 3, idx % 3


def _encode(ways: tuple) -> str:
    idx = ways[0] * 9 + ways[1] * 3 + ways[2]
    return '.' if idx == 0 else chr(ord('A') + idx - 1)


def cell_state(n: int, k: int) -> str:
    if n < CELL_MIN:
        return CELL_UNKNOWN
    quota = k / n
    if quota >= GOOD:
        return CELL_GOOD
    if quota <= BAD:
        return CELL_BAD
    return CELL_MIXED


def window_key(win: dict) -> str:
    """ a short stable key of a suggested window (decline compares it) """
    days = ''.join(str(d) for d in win.get('window_days') or ())
    return f"{win.get('window_from', '')}-{win.get('window_to', '')}-{days or 'all'}"


def apply_key(call, win: dict) -> str:
    """ the key a client sends back to take a suggestion over (SECURITY>BBS-98 MUSS 1): window + partner, checked in
        the core against the suggestion computed anew at that moment - a client never sends a window """
    wkey = window_key(win)
    digest = hashlib.sha256(f'{_base(call)}|{wkey}'.encode('ascii', 'replace')).hexdigest()[:12]
    return f'{wkey}#{digest}'


class FwdReach:
    def __init__(self, folder: str = '', clock=time.time, persist: bool = True):
        self._folder = folder
        self._clock = clock
        self._persist = bool(persist and folder)
        self._data = {}             # call -> {'h': {'YYYYMMDD': 24 chars}, 'd': {window key: until}}
        self._dirty = False
        self._saved_at = 0.0
        if self._persist:
            self._load()

    # ------------------------------------------------------------------ noting
    def note(self, call, ok: bool, way: str = WAY_RADIO, ts=None) -> bool:
        """ one real try (or a session the partner opened): ok = reached. False if not noted. """
        call = _base(call)
        way = str(way or '').lower()[:1]
        if not call or way not in WAYS:
            return False
        if call not in self._data and len(self._data) >= CALLS_MAX:
            log_throttled(BBS_LOG, logging.INFO, 'fwd_reach_full',
                          f'BBS reach: more than {CALLS_MAX} partners, {call} not noted')
            return False
        now = self._clock() if ts is None else float(ts)
        ent = self._data.setdefault(call, {'h': {}, 'd': {}})
        day, hour = _day_hour(now)
        row = ent['h'].get(day, '.' * 24)
        ways = list(_decode(row[hour]))
        pos = WAYS.index(way)
        new = max(ways[pos], _OK if ok else _FAIL)           # reached wins over failed in the same hour and way
        if new == ways[pos]:
            return True
        ways[pos] = new
        ent['h'][day] = row[:hour] + _encode(tuple(ways)) + row[hour + 1:]
        self._purge(ent, now)
        self._dirty = True
        return True

    def _purge(self, ent: dict, now: float):
        limit = _day_hour(now - KEEP_DAYS * 86400)[0]
        days = ent['h']
        for key in [k for k in days if k < limit]:
            del days[key]
        while len(days) > _DAYS_MAX:
            del days[min(days)]
        ent['d'] = {k: v for k, v in ent.get('d', {}).items() if v > now}

    def keep_only(self, calls):
        """ drop the profiles of partners that are no longer configured """
        keep = {_base(c) for c in calls or ()}
        for call in [c for c in self._data if c not in keep]:
            del self._data[call]
            self._dirty = True

    def calls(self) -> list:
        return sorted(self._data)

    # ------------------------------------------------------------------ reading
    def _cells(self, call, way=None, now=None):
        """ -> [(datetime, reached)] of the tried hours of the last KEEP_DAYS, optionally of one way """
        ent = self._data.get(_base(call))
        if not ent:
            return []
        now = self._clock() if now is None else now
        limit = now - KEEP_DAYS * 86400
        way = str(way or '').lower()[:1]
        pos = WAYS.index(way) if way in WAYS else None
        out = []
        for day, row in ent['h'].items():
            try:
                base = datetime.datetime.strptime(day, '%Y%m%d')
            except ValueError:
                continue
            for hour, char in enumerate(row[:24]):
                ways = _decode(char)
                vals = ways if pos is None else (ways[pos],)
                if not any(vals):
                    continue
                when = base.replace(hour=hour)
                if when.timestamp() + 3600 <= limit:
                    continue
                out.append((when, _OK in vals))
        return out

    def tried(self, call, start: float, end: float = None, now=None) -> tuple:
        """ (tried hours, failed hours) of call with the hour starting in [start, end), every way (NETX stage 2
            self-check, bbs_netx.md 3.6.2: a session P opened with us counts as reached) """
        now = self._clock() if now is None else now
        end = now if end is None else end
        cells = [r for w, r in self._cells(call, None, now) if start <= w.timestamp() < end]
        return len(cells), sum(1 for r in cells if not r)

    def grid(self, call, way=None, now=None) -> dict:
        """ {'n': 7x24, 'k': 7x24, 'hours': observed, 'reached': k in all, 'since': first datetime or None} """
        n = [[0] * 24 for _ in range(7)]
        k = [[0] * 24 for _ in range(7)]
        cells = self._cells(call, way, now)
        for when, reached in cells:
            n[when.weekday()][when.hour] += 1
            k[when.weekday()][when.hour] += int(reached)
        return {'n': n, 'k': k, 'hours': len(cells), 'reached': sum(int(r) for _w, r in cells),
                'since': min((w for w, _r in cells), default=None)}

    def suggest(self, call, way=None, now=None) -> dict:
        """ {'state': ok/few_data/mostly_reached/no_window/declined, 'window', 'key', 'inside', 'outside',
             'hours', 'weeks', 'quota'} - 'window' only with state ok or declined """
        now = self._clock() if now is None else now
        g = self.grid(call, way, now)
        hours = g['hours']
        weeks = 0 if g['since'] is None else int((now - g['since'].timestamp()) // (7 * 86400))
        out = {'state': NO_DATA, 'window': None, 'key': '', 'inside': None, 'outside': None, 'hours': hours,
               'weeks': weeks, 'quota': (g['reached'] / hours) if hours else None}
        if hours < MIN_HOURS or weeks < MIN_WEEKS:
            return out
        if out['quota'] >= NO_SUGGEST_ABOVE:
            out['state'] = MOSTLY_REACHED
            return out
        best = _best_window(g['n'], g['k'])
        if best is None:
            out['state'] = NO_WINDOW
            return out
        win, inside, outside = best
        until = self._data.get(_base(call), {}).get('d', {}).get(window_key(win), 0)
        out.update(window=win, key=apply_key(call, win), inside=inside, outside=outside,
                   state=DECLINED if until > now else SUGGEST)
        return out

    def check_key(self, call, key: str, now=None):
        """ the window to take over if key is the CURRENT suggestion of call (all ways), else None """
        got = self.suggest(call, now=now)
        if got['state'] != SUGGEST or not key or str(key) != got['key']:
            return None
        return dict(got['window'])

    def decline(self, call, key: str, now=None) -> bool:
        """ only the current suggestion can be declined (the same check as taking it over) """
        now = self._clock() if now is None else now
        win = self.check_key(call, key, now)
        ent = self._data.get(_base(call))
        if win is None or not ent:
            return False
        ent.setdefault('d', {})[window_key(win)] = now + DECLINE_DAYS * 86400
        self._dirty = True
        return True

    # ------------------------------------------------------------------ weekly probe (F3, SECURITY>BBS-98 MUSS 2)
    def probe_due(self, call, now=None) -> bool:
        """ True once a week per partner, also over a restart (the time is in the file); the first time is drawn
            at random within the week so not all partners are probed in the same hour. The caller asks this only
            for a partner with an adopted suggestion and keeps every other gate (switches, block, backoff, ...). """
        call = _base(call)
        if not call:
            return False
        now = self._clock() if now is None else now
        ent = self._data.get(call)
        if ent is None:
            if len(self._data) >= CALLS_MAX:
                return False
            ent = self._data[call] = {'h': {}, 'd': {}}
        nxt = ent.get('p')
        if not isinstance(nxt, (int, float)) or isinstance(nxt, bool) or nxt > now + PROBE_EVERY_S:
            ent['p'] = now + random.uniform(0, PROBE_EVERY_S)
            self._dirty = True
            return False
        return now >= nxt

    def probe_done(self, call, now=None):
        """ a probe was started: the next one not before a week """
        ent = self._data.get(_base(call))
        if ent is not None:
            ent['p'] = (self._clock() if now is None else now) + PROBE_EVERY_S
            self._dirty = True

    # ------------------------------------------------------------------ file
    def _path(self) -> str:
        return os.path.join(self._folder, FILE_NAME)

    def _load(self):
        path = self._path()
        try:
            if not os.path.isfile(path):
                return
            if os.path.getsize(path) > FILE_MAX:
                raise ValueError('file too big')
            with open(path, 'r', encoding='ascii') as f:
                raw = json.load(f)
            self._data = _clean(raw)
        except (OSError, ValueError, TypeError, AttributeError) as ex:
            # SECURITY>BBS-98 SOLL 2: never half taken over - the file is set aside, the profile starts empty
            BBS_LOG.warning(f'BBS reach: {FILE_NAME} not read, set aside as {FILE_NAME}.bad, the profile starts '
                            f'empty ({ex!r})')
            self._data = {}
            try:
                os.replace(path, path + '.bad')
            except OSError:
                pass            # cannot move it: the next save overwrites it, nothing of it was taken over

    def save(self, force: bool = False) -> bool:
        """ at most once a minute (force: at the end); False if nothing was written """
        if not self._persist or not self._dirty:
            return False
        now = self._clock()
        if not force and now - self._saved_at < SAVE_EVERY_S:
            return False
        try:
            os.makedirs(self._folder, mode=0o700, exist_ok=True)
            fd, tmp = tempfile.mkstemp(prefix='.fwd_reach.', dir=self._folder)
            try:
                if hasattr(os, 'fchmod'):
                    os.fchmod(fd, 0o600)
                with os.fdopen(fd, 'w', encoding='ascii') as f:
                    json.dump(self._data, f, separators=(',', ':'), sort_keys=True)
                os.replace(tmp, self._path())
            except BaseException:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass            # the temp file is gone already; the error that matters is raised below
                raise
        except OSError as ex:
            log_throttled(BBS_LOG, logging.WARNING, 'fwd_reach_save', f'BBS reach: {FILE_NAME} not written: {ex!r}')
            return False
        self._dirty, self._saved_at = False, now
        return True


def _clean(raw) -> dict:
    """ the file as read: only valid calls, hour keys and way strings, bounded """
    out = {}
    if not isinstance(raw, dict):
        raise ValueError('not an object')
    for call, ent in list(raw.items())[:CALLS_MAX]:
        call = _base(call)
        if not call or not call.isalnum() or not isinstance(ent, dict):
            continue
        days = {}
        for key, row in list((ent.get('h') or {}).items())[-_DAYS_MAX:]:
            if not (isinstance(key, str) and len(key) == 8 and key.isdigit() and isinstance(row, str)
                    and len(row) == 24 and all(c == '.' or 'A' <= c <= 'Z' for c in row)):
                continue
            days[key] = row
        declined = {str(k)[:40]: float(v) for k, v in list((ent.get('d') or {}).items())[:50]
                    if isinstance(v, (int, float)) and not isinstance(v, bool)}
        out[call] = {'h': days, 'd': declined}
        probe = ent.get('p')
        if isinstance(probe, (int, float)) and not isinstance(probe, bool):
            out[call]['p'] = float(probe)
    return out


def _best_window(n, k):
    """ the window with inside >= GOOD and outside <= BAD that covers the most reached hours minus failed ones
        (so a bad hour at the edge is left out even if the inside still makes 80 %), then more days, then the
        cleaner outside -> (window, inside quota, outside quota) or None """
    total_n = sum(map(sum, n))
    total_k = sum(map(sum, k))
    best, best_rank = None, None
    for length in range(1, 25):
        starts = (0,) if length == 24 else range(24)
        for start in starts:
            days, in_n, in_k = [], 0, 0
            for day in range(7):
                dn = dk = 0
                for i in range(length):
                    d, h = (day + (start + i) // 24) % 7, (start + i) % 24
                    dn, dk = dn + n[d][h], dk + k[d][h]
                if dn >= CELL_MIN and dk / dn >= GOOD:
                    days.append(day)
                    in_n, in_k = in_n + dn, in_k + dk
            if not days or (length == 24 and len(days) == 7):
                continue
            out_n, out_k = total_n - in_n, total_k - in_k
            if in_n < SIDE_MIN or out_n < SIDE_MIN or out_k / out_n > BAD:
                continue
            rank = (2 * in_k - in_n, len(days), -out_k / out_n)
            if best_rank is None or rank > best_rank:
                end = (start + length) % 24
                win = {'window_from': f'{start:02d}:00', 'window_to': f'{end:02d}:00',
                       'window_days': [] if len(days) == 7 else days}
                best, best_rank = (win, in_k / in_n, out_k / out_n), rank
    return best


# ---------------------------------------------------------------------- CLI (FWDINFO <call> REACH, agreed WEB>BBS-18)
# 7-bit, at most 79 columns, fixed short English keywords (like cli/cli_status_fmt), no address of the config
CLI_WIDTH = 79
CLI_DAYS = ('Mo', 'Tu', 'We', 'Th', 'Fr', 'Sa', 'Su')
CLI_SYM = {CELL_GOOD: '#', CELL_MIXED: '+', CELL_BAD: '.', CELL_UNKNOWN: ' '}
CLI_OUTSIDE = '~'
CLI_WAYS = {'': 'all', WAY_AXIP: 'AXIP', WAY_RADIO: 'radio', WAY_NODE: 'node'}


def window_text_en(win) -> str:
    """ '22:00-06:00 all days' / '23:00-05:00 Sa,Su' / 'Sa,Su all day' / 'always' (English, for the CLI) """
    from bbs import bbs_fwd_window
    win, _err = bbs_fwd_window.norm(win)
    if bbs_fwd_window.is_always(win):
        return 'always'
    days = ','.join(CLI_DAYS[d] for d in win['window_days']) or 'all days'
    if not win['window_from'] or win['window_from'] == win['window_to']:
        return f'{days} all day'
    return f"{win['window_from']}-{win['window_to']} {days}"


def _pct(value) -> str:
    return '-' if value is None else f'{round(value * 100):d} %'


def format_cli(prof: dict) -> list:
    """ the lines of FWDINFO <call> REACH from BBS.reach_profile (each <= CLI_WIDTH, 7-bit) """
    if not prof:
        return ['REACH: no such forward partner']
    sug = prof.get('suggestion') or {}
    n, k = prof['grid']['n'], prof['grid']['k']
    win = prof.get('conn_window')
    lines = [f"REACH {prof['call']}  way {CLI_WAYS.get(prof.get('way', ''), 'all')}  "
             f"8 weeks: {prof['hours']} h tried, {_pct(prof['reached'] / prof['hours'] if prof['hours'] else None)} "
             f"reached",
             '    ' + ''.join(f'{h:02d}  ' for h in range(0, 24, 2)).rstrip()]
    for day in range(7):
        row = []
        for hour in range(24):
            sym = CLI_SYM[cell_state(n[day][hour], k[day][hour])]
            if n[day][hour] == 0 and not _open_at(win, day, hour):
                sym = CLI_OUTSIDE
            row.append(sym + ' ')
        lines.append(f'{CLI_DAYS[day]}  ' + ''.join(row).rstrip())
    lines.append("# good  + mixed  . bad  ~ outside the call window  blank: unknown")
    lines.append(f"Call window now: {window_text_en(win)}"
                 + ('  (taken over, weekly probe on)' if prof.get('probe') else ''))
    state = sug.get('state')
    if state == SUGGEST:
        lines.append(f"Suggest: call window {window_text_en(sug['window'])} "
                     f"(inside {_pct(sug['inside'])}, outside {_pct(sug['outside'])} reached)")
        lines.append('Take over: BBS window (partner, reachability) - never automatic')
    elif state == DECLINED:
        lines.append(f"Suggestion {window_text_en(sug['window'])} declined, quiet for {DECLINE_DAYS} days")
    elif state == MOSTLY_REACHED:
        lines.append(f"No suggestion: reached {_pct(sug.get('quota'))} of the tried hours")
    elif state == NO_WINDOW:
        lines.append('No suggestion: the pattern fits no single call window')
    else:
        lines.append(f"No suggestion yet: needs {MIN_WEEKS} weeks and {MIN_HOURS} h "
                     f"(now {sug.get('weeks', 0)} weeks, {sug.get('hours', 0)} h)")
    return [line.encode('ascii', 'replace').decode('ascii')[:CLI_WIDTH] for line in lines]


def _open_at(win, day: int, hour: int) -> bool:
    """ the call window open at the middle of this weekday hour (a fixed week, local time) """
    from bbs import bbs_fwd_window
    ref = datetime.datetime(2026, 1, 5) + datetime.timedelta(days=day, hours=hour, minutes=30)   # a Monday
    return bbs_fwd_window.is_open(win, ref.timestamp())
