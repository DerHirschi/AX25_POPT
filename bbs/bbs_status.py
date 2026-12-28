"""
BBS status overview (PRIO 58b, sketch SKIZZE_BBS_STATUS.md stage 1): one Tk-free model for the side frame tab
'BBS' and for the CLI 'FWDINFO STATUS'.

* BBSStatus is owned by the BBS (bbs_main). It keeps what the overview needs in memory: events (ring buffer),
  the result of the last session per partner, the sysop's forward blocks and mailbox counts. The counts are
  refreshed by the BBS worker (60 s task), never from the Tk thread.
* snapshot(bbs) builds a plain dict (JSON-able, no objects) from memory: no DB access, cheap, any thread.
* format_cli(snap, sysop) is the ASCII form (cli/cli_status_fmt.py, agreement DEV-CLI §4.2).

A forward block ('block now' in the overview) only stops outgoing forward connects to that partner until it is
released; incoming forward and the manual 'forward now' stay possible. Memory only (gone after a restart).
"""
import threading
import time
from collections import deque

from bbs.bbs_events import EventLog
from cli import cli_status_fmt as fmt

PENDING_FLAGS = ('F', 'S=', '$', 'SW')   # queue entries still to send (bbs_main.FWD_Q_PENDING is this tuple)
EVENTS_MAX = 50
PARTNERS_MAX = 50
# PRIO 58d stage 1 (measure, SKIZZE_PRIO58_AUTO_MODUS §6): per partner the last sessions; kept over a restart by
# bbs_speed_store since R70 (export_speeds / import_speeds)
SPEED_SESSIONS = 20         # median and abort rate over this many sessions
SPEED_MIN_BYTES = 2048      # a session with less (SID, FF, FQ only) says nothing about the speed
SPEED_MIN_S = 1.0

# overview states (agreement DEV-CLI / sketch §3) -> CLI symbol key (cli_status_fmt.SYM)
from bbs.bbs_status_const import (ST_IDLE, ST_WAIT, ST_OFF, ST_CONN, ST_NEGO, ST_SEND, ST_RECV,  # noqa: E402
                                  ST_DONE, ST_ERROR, ST_BLOCKED)
STATE_SYM = {ST_IDLE: 'idle', ST_WAIT: 'idle', ST_OFF: 'disabled', ST_CONN: 'setup', ST_NEGO: 'nego',
             ST_SEND: 'send', ST_RECV: 'recv', ST_DONE: 'idle', ST_ERROR: 'error', ST_BLOCKED: 'disabled'}
ACTIVE_STATES = (ST_CONN, ST_NEGO, ST_SEND, ST_RECV, ST_DONE)

# session automaton numbers (bbs_fwd_connection) -> overview state
_CONN_STATES = {0: ST_CONN, 1: ST_CONN, 20: ST_CONN, 2: ST_NEGO, 5: ST_NEGO, 3: ST_RECV, 4: ST_RECV,
                30: ST_SEND, 31: ST_SEND, 33: ST_SEND, 34: ST_SEND, 11: ST_DONE, 21: ST_DONE}

# error text of the BBS (note_fwd_error) -> short reason of the agreement
_REASONS = (('timeout', 'timeout'), ('connect', 'connect'), ('not stored', 'reject'), ('reject', 'reject'))


def conn_state(state_no) -> str:
    return _CONN_STATES.get(state_no, ST_CONN)


def short_reason(text: str) -> str:
    low = str(text or '').lower()
    for key, reason in _REASONS:
        if key in low:
            return reason
    return 'proto' if low else ''


class BBSStatus:
    def __init__(self):
        self._lock = threading.Lock()
        self._events = deque(maxlen=EVENTS_MAX)
        self._last = {}             # partner -> (ts, ok, reason)
        self._last_error = {}       # partner -> (ts, reason)
        self._blocked = set()
        self._counts = {'new': None, 'hold': None, 'reject_today': None}
        self._runs = {}             # partner -> deque of ok (bool), last SPEED_SESSIONS sessions
        self._rates = {}            # partner -> deque of bytes/s of the clean sessions with enough data
        self._fail_since = {}       # partner -> first error after its last clean session (58d: down time)
        self._last_good = {}        # partner -> end of its last clean session (PRIO 87 route audit)
        self._touched = {}          # partner -> time of its last session or error (R70: what the store keeps)
        self._speed_changed = False
        self.log = EventLog()       # PRIO 119 (b): the longer BBS event log (bbs_events), the overview events too

    # ---- fed by the BBS -------------------------------------------------------------------------------------
    def event(self, kind: str, partner: str = '', text: str = '', severity: str = 'info', now=None):
        now = time.time() if now is None else now
        with self._lock:
            self._events.append({'ts': now, 'kind': str(kind),
                                 'partner': str(partner or ''), 'text': str(text or '')[:60],
                                 'severity': severity})
        self.log.add(kind, partner, text, severity=severity, now=now, detail=kind)

    def note_error(self, partner: str, text: str, now=None):
        now = time.time() if now is None else now
        with self._lock:
            self._last_error[str(partner)] = (now, short_reason(text))
            self._touched[str(partner)] = now
            self._speed_changed = True
            self._fail_since.setdefault(str(partner), now)
        self.event('error', partner, text, 'warn', now)

    def session_end(self, partner: str, started: float, now=None, rx: int = 0, tx: int = 0):
        """ A forward session ended: failed if an error of this partner was noted since it started.
            rx/tx: bytes of the session (58d: speed from clean sessions with enough data, abort rate) """
        now = time.time() if now is None else now
        partner = str(partner or '')
        with self._lock:
            err = self._last_error.get(partner)
            ok = not (err and err[0] >= started)
            self._last[partner] = (now, ok, '' if ok else err[1])
            self._runs.setdefault(partner, deque(maxlen=SPEED_SESSIONS)).append(ok)
            self._touched[partner] = now
            self._speed_changed = True
            if ok:
                self._fail_since.pop(partner, None)
                self._last_good[partner] = now
            size, dur = int(rx or 0) + int(tx or 0), now - float(started or 0)
            if ok and size >= SPEED_MIN_BYTES and SPEED_MIN_S <= dur:
                self._rates.setdefault(partner, deque(maxlen=SPEED_SESSIONS)).append(size / dur)
        self.event('fwd_end', partner, 'ok' if ok else 'fail', 'info' if ok else 'warn', now)

    def speed(self, partner: str) -> dict:
        """ dict(bps: median bytes/s or None, measured: sessions in it, runs, aborts) of the last sessions """
        with self._lock:
            runs = list(self._runs.get(str(partner), ()))
            rates = sorted(self._rates.get(str(partner), ()))
        bps = None
        if rates:
            mid = len(rates) // 2
            bps = int(round(rates[mid] if len(rates) % 2 else (rates[mid - 1] + rates[mid]) / 2))
        return {'bps': bps, 'measured': len(rates), 'runs': len(runs), 'aborts': runs.count(False)}

    def is_down(self, partner: str, hours: float, now=None) -> bool:
        """ 58d: errors only, no clean session, for at least 'hours' (kept over a restart since R70) """
        now = time.time() if now is None else now
        with self._lock:
            since = self._fail_since.get(str(partner))
        return since is not None and now - since >= float(hours) * 3600

    def fail_since(self, partner: str):
        """ epoch of the first error after the last clean session of partner, None while it is fine """
        with self._lock:
            return self._fail_since.get(str(partner))

    def last_good(self, partner: str):
        """ epoch of the end of the last clean session of partner (kept over a restart since R70), None if none """
        with self._lock:
            return self._last_good.get(str(partner))

    def export_speeds(self, only_changed: bool = False):
        """ R70 L2: {partner: {rates, runs, fail_since, last_good, ts}} for bbs_speed_store, the partners touched
            last first, at most bbs_speed_store.PARTNERS_MAX. only_changed: None when nothing changed since the
            last export """
        from bbs.bbs_speed_store import PARTNERS_MAX
        with self._lock:
            if only_changed and not self._speed_changed:
                return None
            self._speed_changed = False
            calls = sorted(set(self._runs) | set(self._fail_since) | set(self._last_good),
                           key=lambda c: -self._touched.get(c, 0))[:PARTNERS_MAX]
            return {c: {'rates': [round(r, 1) for r in self._rates.get(c, ())],
                        'runs': [1 if ok else 0 for ok in self._runs.get(c, ())],
                        'fail_since': self._fail_since.get(c), 'last_good': self._last_good.get(c),
                        'ts': self._touched.get(c, 0)} for c in calls}

    def mark_speeds_changed(self):
        with self._lock:
            self._speed_changed = True

    def import_speeds(self, partners, now=None) -> int:
        """ R70 L2: the values of bbs_speed_store.load() at the start; a partner measured since is kept as it is.
            Entries not touched for KEEP_DAYS, or not in the form export_speeds writes, are dropped.
            -> partners taken """
        import math
        from bbs.bbs_speed_store import KEEP_DAYS, PARTNERS_MAX
        now = time.time() if now is None else now
        oldest = now - KEEP_DAYS * 86400

        def stamp(value):
            return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and \
                math.isfinite(value) and 0 < value <= now + 60 else None

        taken = 0
        rows = sorted(((str(c)[:12], e) for c, e in (partners or {}).items() if isinstance(e, dict)),
                      key=lambda row: -(stamp(row[1].get('ts')) or 0))
        with self._lock:
            for call, entry in rows[:PARTNERS_MAX]:
                ts = stamp(entry.get('ts'))
                if not call or ts is None or ts < oldest or call in self._runs or call in self._fail_since:
                    continue
                rates = [float(r) for r in entry.get('rates') or () if isinstance(r, (int, float))
                         and not isinstance(r, bool) and math.isfinite(r) and r > 0][-SPEED_SESSIONS:]
                runs = [r == 1 for r in entry.get('runs') or () if r in (0, 1) and not isinstance(r, bool)]
                if rates:
                    self._rates[call] = deque(rates, maxlen=SPEED_SESSIONS)
                if runs:
                    self._runs[call] = deque(runs[-SPEED_SESSIONS:], maxlen=SPEED_SESSIONS)
                for key, table in (('fail_since', self._fail_since), ('last_good', self._last_good)):
                    value = stamp(entry.get(key))
                    if value is not None:
                        table[call] = value
                self._touched[call] = ts
                taken += 1
        return taken

    def speeds(self) -> dict:
        with self._lock:
            calls = set(self._runs)
        return {call: self.speed(call) for call in sorted(calls)}

    def block(self, partner: str) -> bool:
        with self._lock:
            if partner in self._blocked:
                return False
            self._blocked.add(str(partner))
        self.event('block', partner, 'forward blocked by sysop', 'warn')
        return True

    def unblock(self, partner: str) -> bool:
        with self._lock:
            if partner not in self._blocked:
                return False
            self._blocked.discard(partner)
        self.event('unblock', partner, 'forward block released', 'info')
        return True

    def is_blocked(self, partner: str) -> bool:
        with self._lock:
            return partner in self._blocked

    def set_counts(self, new=None, hold=None, reject_today=None):
        """ reject_today (R70 PRIO 58 rest L5): proposals this box refused (R/E, mail_rx_rej) since local midnight (memory: since the
            start when that was later) """
        with self._lock:
            self._counts = {'new': new, 'hold': hold, 'reject_today': reject_today}

    # ---- read -----------------------------------------------------------------------------------------------
    def snapshot(self, bbs, now=None) -> dict:
        """ Plain dict for GUI and CLI. Reads only memory of the BBS (public getters), never the DB. """
        now = time.time() if now is None else now
        pms_cfg = dict(bbs.get_pms_cfg() or {})
        regio = str(pms_cfg.get('regio', '') or '')
        user = str(pms_cfg.get('user', '') or '')
        fwd_paused = bool(pms_cfg.get('fwd_paused', False))       # quick switch 'FWD active' (bbs_main)
        fwd_on = bool(pms_cfg.get('enable_fwd', True)) and not fwd_paused
        q_vars = dict(bbs.get_bbsQ_vars() or {})
        sessions = {}
        for conn in list(bbs.get_fwd_connections() or []):
            try:
                sessions[str(conn.get_dest_bbs_call())] = conn
            except Exception:      # a session in its teardown: shown as idle this round
                continue
        with self._lock:
            last = dict(self._last)
            last_error = dict(self._last_error)
            blocked = set(self._blocked)
            counts = dict(self._counts)
            events = list(self._events)
        partners = []
        q_total = 0
        for call in sorted(set(q_vars) | set(sessions)):
            qv = q_vars.get(call, {}) or {}
            cfg = dict(bbs.get_fwdCfg(call) or {})
            q_pn = q_bl = 0
            for entry in list((qv.get('bbs_fwd_q') or {}).values()):
                if str((entry or {}).get('flag', 'F')) not in PENDING_FLAGS:
                    continue                    # sent / refused: no longer in the queue
                if str((entry or {}).get('typ', '')).upper() == 'B':
                    q_bl += 1
                else:
                    q_pn += 1
            q_total += q_pn + q_bl
            timeout = float(qv.get('bbs_fwd_timeout', 0) or 0)
            errors = int(qv.get('bbs_fwd_error_c', 0) or 0)
            progress = ''
            conn = sessions.get(call)
            if conn is not None:
                state = conn_state(getattr(conn, '_state', 0))
                sent = len(getattr(conn, '_tx_msg_BIDs', []) or [])
                if sent:
                    progress = str(sent)
            elif call in blocked:
                state = ST_BLOCKED
            elif not fwd_on:
                state = ST_OFF
            elif cfg.get('noConnect', False):
                state = ST_WAIT
            elif errors and timeout > now:
                state = ST_ERROR
            else:
                state = ST_IDLE
            lst = last.get(call)
            err = last_error.get(call)
            partners.append({
                'call': call,
                'port_id': cfg.get('port_id'),
                'state': state,
                'progress': progress,
                'q_pn': q_pn,
                'q_bl': q_bl,
                'last_ts': lst[0] if lst else None,
                'last_ok': lst[1] if lst else None,
                'next_ts': timeout if (conn is None and timeout > now and call not in blocked) else None,
                'errors': errors,
                'reason': err[1] if (err and errors) else '',      # sysop only
                'speed': self.speed(call),                          # 58d
            })
        order = {ST_ERROR: 1, ST_BLOCKED: 2}
        partners.sort(key=lambda p: (0 if p['state'] in ACTIVE_STATES else order.get(p['state'], 3),
                                     -(p['q_pn'] + p['q_bl']), p['call']))
        return {
            'ts': now,
            'bbs_call': user,
            'h_addr': f'{user}.{regio}' if regio else user,
            'fwd_on': fwd_on,
            'fwd_paused': fwd_paused,
            'active': len(sessions),
            'new': counts.get('new'),
            'hold': counts.get('hold'),             # sysop only
            'reject_today': counts.get('reject_today'),     # sysop only (R70)
            'queue': q_total,
            'partners': partners[:PARTNERS_MAX],
            'more': max(0, len(partners) - PARTNERS_MAX),
            'events': events[-EVENTS_MAX:],         # sysop only
        }


def speed_text(speed) -> str:
    """ '  Speed 312 B/s (median of 14), aborts 2/20' (58d; one partner only, the table keeps its width) """
    speed = speed or {}
    bps = f"{speed['bps']} B/s (median of {speed.get('measured', 0)})" if speed.get('bps') is not None \
        else fmt.NONE_TXT
    return f"  Speed {bps}, aborts {speed.get('aborts', 0)}/{speed.get('runs', 0)}"


def format_cli(snap: dict, sysop: bool = False, partner: str = '') -> str:
    """ 'FWDINFO STATUS' (agreement DEV-CLI §4.2). Non-sysops see no hold count, no error reasons, no events. """
    if not snap:
        return 'BBS: not available\r'
    head = f"BBS {snap.get('h_addr', '')}  FWD {'on' if snap.get('fwd_on') else 'off'}"
    if snap.get('fwd_paused'):
        head += ' (paused)'
    if snap.get('new') is not None:
        head += f"  new {snap['new']}"
    if sysop and snap.get('hold') is not None:
        head += f"  hold {snap['hold']}"
    if sysop and snap.get('reject_today') is not None:
        head += f"  rej {snap['reject_today']}"
    head += f"  Q {snap.get('queue', 0)}"
    clock = fmt.fmt_clock(snap.get('ts'))
    lines = [fmt.clip(head.ljust(fmt.LINE_WIDTH - len(clock)) + clock)]
    lines.append('Partner  Port State          Q PN/BL  Last          Next      Err')
    rows = snap.get('partners', [])
    if partner:
        rows = [p for p in rows if p.get('call', '').upper() == partner.upper()]
        if not rows:
            lines.append(f'{partner.upper()}: no forward partner')
    for p in rows:
        port = f"P{p['port_id']}" if p.get('port_id') is not None else '-'
        state = f"{fmt.sym(STATE_SYM.get(p['state'], 'idle'))} {p['state']}"
        if p.get('progress'):
            state += f" {p['progress']}"
        if p.get('state') in ACTIVE_STATES:
            last = 'running'
        elif p.get('last_ts'):
            last = f"{fmt.fmt_clock(p['last_ts'])} {'ok' if p.get('last_ok') else 'fail'}"
        else:
            last = fmt.NONE_TXT
        nxt = fmt.fmt_clock(p['next_ts']) if p.get('next_ts') else fmt.NONE_TXT
        err = str(p.get('errors', 0))
        if sysop and p.get('reason'):
            err += f" {p['reason']}"
        lines.append(fmt.clip(f"{p['call']:<8} {port:<4} {state:<14} {p['q_pn']}/{p['q_bl']:<6} "
                              f"{last:<13} {nxt:<9} {err}"))
        if partner:
            lines.append(fmt.clip(speed_text(p.get('speed'))))
    if snap.get('more'):
        lines.append(f"+{snap['more']} more")
    if sysop:
        for ev in snap.get('events', [])[-5:]:
            lines.append(fmt.clip(f"{fmt.severity_prefix(ev.get('severity'))}{fmt.fmt_clock(ev.get('ts'))} "
                                  f"{ev.get('partner', '')} {ev.get('text', '')}".rstrip()))
    return '\r'.join(fmt.ascii_only(line) for line in lines) + '\r'
