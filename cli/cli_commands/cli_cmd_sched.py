"""
CLI command SCHED: the planner (schedule/planner.py, DEV-Scheduler) seen from the CLI (SKIZZE_SCHEDULER §5.2, S5).

    SCHED                         next 10 runs
    SCHED N [n] [kind]            next n runs (kind: BAKE APRS FWD MAIL REGEL JOB MBAKE CMD)
    SCHED H [n] [kind] [OK|SKIP|ERR]   history, newest first
    SCHED I <nr|eid>              details of one entry with its last runs
    SCHED T <nr> [J|N]            run now (sends on air): without J/N only the question
    SCHED S <nr> [1H..168H|1D..30D|MORGEN]   suspend (no duration: until resumed)
    SCHED R <nr>                  resume

<nr> is the number in the last SCHED / SCHED N list of this session; I also takes an eid.
Rights (§5.4, DEV-Rechte): reading needs sysop_right('sched_view'), T/S/R sysop_right('sched_admin') and
without the SYS login a proven call (RECHTE>CLI-4); both are given by the SYS login, ex works nobody else. Before SYS the command is hidden (CLI_SYSOP_ONLY_CMDS).
A CLI session counts as remote for the planner (by='cli:<CALL>'): T asks check_remote_trigger first (send brake,
gates), CMD entries are refused there. Rows and texts come from the pl_ texts
of DEV-Scheduler (schedule/plan_view.py, the Tk-free model of the planner window; gui/ is never imported:
gui/__init__.py loads matplotlib with TkAgg). Lines stay within 79 columns, 7-bit marks only.
"""
import logging
import time

from cli.cli_help.registry import ACCESS_SYSOP, DENY_ALL, CliCmd
from cli.cli_modulBase import CliModulBase
from schedule import plan_view as m      # Tk-free model of the planner window (DEV-Scheduler)

logger = logging.getLogger(__name__)

WIDTH = 79
LIST_DEFAULT = 10
LIST_MAX = 50
HIST_DEFAULT = 10
HIST_MAX = 100
RECENT = 5
SUSPEND_MAX_H = 168
SUSPEND_MAX_D = 30
RIGHT_VIEW = 'sched_view'
RIGHT_ADMIN = 'sched_admin'
# CLI kind names -> planner kinds (schedule/planner.py KIND_*)
KIND_NAMES = {'BAKE': 'BEACON', 'BEACON': 'BEACON', 'APRS': 'APRS-BEACON', 'FWD': 'FWD', 'MAIL': 'MAIL',
              'REGEL': 'RULE', 'RULE': 'RULE', 'JOB': 'JOB', 'MBAKE': 'MAIL-BEACON', 'MAILBEACON': 'MAIL-BEACON',
              'CMD': 'CMD', 'BEFEHL': 'CMD'}
RESULT_NAMES = {'OK': 'ok', 'SKIP': 'skipped', 'ERR': 'error'}
TOMORROW = ('MORGEN', 'TOMORROW')


def _num(word: str, lo: int, hi: int):
    """ ASCII digits only (never '²'), lo..hi; else None """
    if not word or len(word) > 4 or not all('0' <= ch <= '9' for ch in word):
        return None
    n = int(word)
    return n if lo <= n <= hi else None


def _cut(text, width: int) -> str:
    text = ' '.join(str(text or '').split())
    return text if len(text) <= width else text[:max(0, width - 1)] + '~'


def _clean(text) -> str:
    """ no control characters; the GUI marks as 7-bit: '!' for the warning sign, '-' for the dash """
    text = str(text or '').replace('⚠', '!').replace(m.DASH, '-')
    return ''.join(ch for ch in text if ch.isprintable())


def _line(text) -> str:
    """ a whole output line: cleaned and cut to WIDTH, inner padding kept """
    text = _clean(text).rstrip()
    return text if len(text) <= WIDTH else text[:WIDTH - 1] + '~'


def suspend_until(word: str, now: float):
    """ 'nH' / 'nD' / MORGEN -> epoch; '' -> None (until resumed); invalid -> False """
    word = (word or '').upper()
    if not word:
        return None
    if word in TOMORROW:
        return m.suspend_until('tomorrow', now)
    if word[-1:] == 'H':
        n = _num(word[:-1], 1, SUSPEND_MAX_H)
        return now + n * 3600 if n else False
    if word[-1:] == 'D':
        n = _num(word[:-1], 1, SUSPEND_MAX_D)
        return now + n * 86400 if n else False
    return False


class CliCmdSched(CliModulBase):
    CLI_CMDS = (
        CliCmd('SCHED', 2, 'cmd_sched', short='Planner: next runs, history, run/suspend [N|H|I|T|S|R]',
               area='sysop', access=ACCESS_SYSOP, deny=(DENY_ALL,)),
    )

    def __init__(self, cli_main):
        super().__init__(cli_main)
        self._last = []         # eids of the last SCHED / SCHED N list (nr - 1 = index)

    # ------------------------------------------------------------ helpers
    def _t(self, key: str, *values) -> str:
        text = self._getTabStr_CLI(key)
        return text.format(*values) if values else text

    def _out(self, lines) -> str:
        return '\r' + ''.join(_line(line) + '\r' for line in lines)

    def _msg(self, key: str, *values) -> str:
        return self._out([' # ' + self._t(key, *values)])

    def _args(self) -> list:
        enc = self._get_encoding()[0]
        words = []
        for el in self._parameter:
            if isinstance(el, bytes):
                el = el.decode(enc, 'ignore')
            words += str(el).split()
        return words[:6]

    def _right(self, right: str) -> bool:
        check = getattr(self._cliMain, 'sysop_right', None)
        if not callable(check):
            return False
        try:
            return check(right) is True
        except Exception as ex:             # fail closed
            logger.debug(f'{self._logTag}SCHED right {right}: {type(ex).__name__}')
            return False

    def _admin(self) -> bool:
        """ T/S/R: the SYS login, or the right sched_admin for a proven call only (RECHTE>CLI-4, like the held
            BBS mails, cliBOX._hold_right; F-RM1: no unproven way). Fail closed. """
        if not self._right(RIGHT_ADMIN):
            return False
        try:
            if getattr(self._cliMain._BaycomAuth_srv, 'is_auth', False) is True:
                return True
            return self._cliMain.call_unproven() is False
        except Exception as ex:
            logger.debug(f'{self._logTag}SCHED admin check: {type(ex).__name__}')
            return False

    def _planner(self):
        try:
            tasker = self._popt_handler.get_scheduled_tasker()
            get = getattr(tasker, 'get_planner', None)
            return get() if callable(get) else None
        except Exception as ex:
            logger.debug(f'{self._logTag}SCHED no planner: {type(ex).__name__}')
            return None

    def _by(self) -> str:
        return 'cli:' + str(self._to_call_str or '').upper()

    def _now(self, planner) -> float:
        clock = getattr(planner, '_clock', None)
        return clock() if callable(clock) else time.time()

    def _usage(self) -> str:
        return self._msg('cli_sched_usage')

    def _eid(self, word: str):
        """ <nr> of the last list -> eid; None when there is no such row """
        n = _num(word, 1, LIST_MAX)
        if n is None or n > len(self._last):
            return None
        return self._last[n - 1]

    # ------------------------------------------------------------ command
    def cmd_sched(self):
        if not self._right(RIGHT_VIEW):
            return self._msg('cli_sched_right', RIGHT_VIEW)
        planner = self._planner()
        if planner is None:
            return self._msg('cli_sched_none')
        words = self._args()
        sub = words[0].upper() if words else ''
        rest = words[1:]
        if not words:
            return self._upcoming(planner, LIST_DEFAULT, None)
        if sub == 'N':
            return self._cmd_n(planner, rest)
        if sub == 'H':
            return self._cmd_h(planner, rest)
        if sub == 'I' and len(rest) == 1:
            return self._detail(planner, rest[0])
        if sub in ('T', 'S', 'R'):
            if not self._admin():
                return self._msg('cli_sched_right', RIGHT_ADMIN)
            if sub == 'T' and len(rest) in (1, 2):
                return self._trigger(planner, rest[0], rest[1].upper() if len(rest) == 2 else '')
            if sub == 'S' and len(rest) in (1, 2):
                return self._suspend(planner, rest[0], rest[1] if len(rest) == 2 else '')
            if sub == 'R' and len(rest) == 1:
                return self._resume(planner, rest[0])
        return self._usage()

    def _filters(self, words, allow_result: bool):
        """ [n] [kind] [result] in any order -> (n, kinds, results) or None """
        n, kinds, results = None, None, None
        for w in words:
            up = w.upper()
            if n is None and all('0' <= ch <= '9' for ch in up):
                n = _num(up, 1, HIST_MAX if allow_result else LIST_MAX)
                if n is None:
                    return None
            elif kinds is None and up in KIND_NAMES:
                kinds = [KIND_NAMES[up]]
            elif allow_result and results is None and up in RESULT_NAMES:
                results = [RESULT_NAMES[up]]
            else:
                return None
        return n, kinds, results

    def _cmd_n(self, planner, words) -> str:
        f = self._filters(words, False)
        if f is None:
            return self._usage()
        return self._upcoming(planner, f[0] or LIST_DEFAULT, f[1])

    def _cmd_h(self, planner, words) -> str:
        f = self._filters(words, True)
        if f is None:
            return self._usage()
        n, kinds, results = f
        recs = planner.history(limit=n or HIST_DEFAULT, kinds=kinds, results=results)
        now = self._now(planner)
        lines = [' # ' + self._t('pl_history')]
        if not recs:
            return self._out(lines + [' ' + self._t('pl_empty_hist')])
        for row in m.history_rows(recs, now, self._getTabStr_CLI):
            when, kind, title, result, reason = row['values']
            lines.append(f' {_cut(when, 15):<15} {_cut(kind, 10):<10} {_cut(title, 20):<20} '
                         f'{_cut(result, 11):<11} {reason}')
        return self._out(lines)

    def _upcoming(self, planner, n: int, kinds) -> str:
        now = self._now(planner)
        entries = planner.upcoming(n, kinds=kinds, now=now, include_disabled=True)
        self._last = [e['eid'] for e in entries]
        lines = [' # ' + self._t('pl_upcoming')]
        if not entries:
            return self._out(lines + [' ' + self._t('cli_sched_empty')])
        lines.append(f"{'Nr':>3} {_cut(self._t('pl_col_time'), 12):<12} {_cut(self._t('pl_col_in'), 11):<11} "
                     f"{_cut(self._t('pl_col_kind'), 10):<10} {_cut(self._t('pl_col_title'), 24):<24} "
                     f"{self._t('pl_col_state')}")
        for nr, row in enumerate(m.upcoming_rows(entries, now, self._getTabStr_CLI), 1):
            when, in_s, kind, title, target, _rule, state = row['values']
            what = ' / '.join(x for x in (title, target) if x)
            lines.append(f'{nr:>3} {_cut(when, 12):<12} {_cut(in_s, 11):<11} {_cut(kind, 10):<10} '
                         f'{_cut(what, 24):<24} {state}')
        return self._out(lines)

    def _entry(self, planner, word: str):
        eid = self._eid(word)
        if eid is None and not all('0' <= ch <= '9' for ch in word):
            eid = word                      # I also takes an eid
        return planner.entry(eid) if eid is not None else None

    def _detail(self, planner, word: str) -> str:
        e = self._entry(planner, word)
        if e is None:
            return self._msg('cli_sched_nr', _cut(_clean(word), 20))
        now = self._now(planner)
        tab = self._getTabStr_CLI
        target = ' / '.join(x for x in (e.get('target') or '', m.ports_text(e.get('port_ids'))) if x) or m.DASH
        nxt = m.fmt_time(e.get('next_due'), now)
        if e.get('in_s') is not None:
            nxt += '  (' + m.fmt_in(e.get('in_s'), tab) + ')'
        last = m.fmt_time(e.get('last_run'), now, seconds=True)
        if e.get('last_result'):
            last += '  ' + m.result_text(e.get('last_result'), tab)
        counts = ', '.join(f"{m.result_text(r, tab)} {e.get(k, 0)}" for r, k in
                           (('ok', 'run_count'), ('skipped', 'skip_count'), ('error', 'error_count')))
        rows = ((self._t('pl_col_title'), e.get('title') or e.get('eid')),
                (self._t('pl_col_kind'), m.kind_text(e.get('kind', ''), tab)),
                (self._t('pl_col_target'), target),
                (self._t('pl_col_rule'), e.get('rule_text') or m.DASH),
                (self._t('cli_sched_next'), nxt),
                (self._t('pl_col_state'), m.state_text(e, now, tab)),
                (self._t('cli_sched_last'), last),
                (self._t('pl_col_result'), counts),
                ('ID', e.get('eid')))
        lines = [f' {_cut(label, 16):<16} {value}' for label, value in rows]
        recent = e.get('recent') or []
        if recent:
            lines.append(' # ' + self._t('pl_history'))
            for row in m.history_rows(recent[:RECENT], now, tab):
                when, _kind, _title, result, reason = row['values']
                lines.append(f'   {_cut(when, 15):<15} {_cut(result, 12):<12} {reason}')
        return self._out(lines)

    def _row_entry(self, planner, word: str):
        eid = self._eid(word)
        return (eid, planner.entry(eid)) if eid is not None else (None, None)

    def _refused(self, reason: str) -> str:
        text = m.reason_text(reason, self._getTabStr_CLI) or m.DASH
        return self._out([' # ' + self._t('pl_cmd_refused').format(reason=text)])

    def _trigger(self, planner, word: str, confirm: str) -> str:
        eid, e = self._row_entry(planner, word)
        if e is None:
            return self._msg('cli_sched_nr', _cut(_clean(word), 20))
        if confirm not in ('', 'J', 'Y', 'N'):
            return self._usage()
        if not m.can_trigger(e):
            return self._refused('observe_only' if e.get('mode') != 'run' else 'disabled')
        if confirm == 'N':
            return self._msg('cli_sched_kept')
        if not confirm:
            question = m.trigger_question(e, self._getTabStr_CLI).split('\n')
            return self._out([' ' + q for q in question if q.strip()] + [' # ' + self._t('cli_sched_confirm', word)])
        ok, reason, _retry = planner.check_remote_trigger(eid, self._by())
        if not ok:
            return self._refused(reason)
        ok, reason = planner.trigger_now(eid, by=self._by())
        logger.info(f'{self._logTag}SCHED T {eid} by {self._to_call_str}: {ok} {reason}')
        if not ok:
            return self._refused(reason)
        if reason == 'queued':
            return self._out([' # ' + self._t('pl_cmd_queued')])
        return self._msg('cli_sched_done', e.get('title') or eid)

    def _suspend(self, planner, word: str, duration: str) -> str:
        eid, e = self._row_entry(planner, word)
        if e is None:
            return self._msg('cli_sched_nr', _cut(_clean(word), 20))
        now = self._now(planner)
        until = suspend_until(duration, now)
        if until is False:
            return self._usage()
        if not m.can_suspend(e):
            return self._refused('observe_only' if e.get('mode') != 'run' else
                                 ('suspended' if e.get('suspended_until') is not None else 'disabled'))
        ok, reason = planner.suspend(eid, until, by=self._by())
        logger.info(f'{self._logTag}SCHED S {eid} by {self._to_call_str}: {ok} {reason}')
        if not ok:
            return self._refused(reason)
        when = self._t('pl_susp_inf') if until is None else m.fmt_time(until, now)
        return self._msg('cli_sched_suspended', e.get('title') or eid, when)

    def _resume(self, planner, word: str) -> str:
        eid, e = self._row_entry(planner, word)
        if e is None:
            return self._msg('cli_sched_nr', _cut(_clean(word), 20))
        if not m.can_resume(e):
            if e.get('mode') != 'run':
                return self._refused('observe_only')
            return self._msg('cli_sched_not_suspended', e.get('title') or eid)
        ok, reason = planner.resume(eid, by=self._by())
        logger.info(f'{self._logTag}SCHED R {eid} by {self._to_call_str}: {ok} {reason}')
        if not ok:
            return self._refused(reason)
        return self._msg('cli_sched_resumed', e.get('title') or eid)
