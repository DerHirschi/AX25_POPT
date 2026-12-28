"""
    PoPT - reports of the route audit to the sysops of other BBS (PRIO 89 B, spec doc/specs/route_audit_spec.txt §8).

    From the open (not hidden) BBS suggestions B1-B5 one plain text per box involved (never the own one): rule,
    path in mail flow, reason, a hint for the other sysop, since when. Language: the box's UserDB language (German
    or English, anything else English). Sent as PN to SYSOP@<box> over the normal BBS forward with the own box as
    sender, through BBS.submit_user_msg (DEV-BBS; address check, text check, store, forward).

    By hand: the suggestions window (button 'Report to sysop …', preview, send after confirmation) and the facade
    routeaudit.report_preview / report_send. Automatic: off by default (route_audit_cfg report_auto); every
    report_days days at most one report per box, only when its findings changed since the last report. Every
    send attempt goes to the log data/route_audit/sysop_reports.json ({'state': {box: [time, sig]}, 'log': [..]}).

    Core module: no Tk, Python >= 3.8. Building is pure; sending and the log do I/O (never in the Tk thread).
"""
import hashlib
import inspect
import json
import logging
import os
import textwrap
import threading
import time
from datetime import datetime, timezone

from cfg.constant import CFG_data_path
from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from cfg.route_audit_cfg import REPORT_DEFAULTS, REPORT_LIMITS
from cfg.string_tab_stat import STR_TABLE_STAT
from core.route_audit import rules as rl

RULES = ('B1', 'B2', 'B3', 'B4', 'B5')
LANG_DE, LANG_EN = 0, 1             # cfg.constant.LANG_IND
LOG_MAX = 500                       # entries kept in the log
STORE_PATH = os.path.join(CFG_data_path, 'route_audit', 'sysop_reports.json')
AUTO_CHECK_S = 3600.0               # the hub asks at most this often whether a report is due
FIRST_CHECK_S = 600.0               # first check after the start
TEXT_MAX = 32768                    # bytes; BBS WEB_MAX_BYTES, longer texts are refused (DEV-BBS check_text)
ORIGIN = 'route_audit'              # submit_user_msg origin (BBS log)
WIDTH = 79                          # line length of the report (packet mail)
MAX_ITEMS = 30                      # findings in one report (the rest: one line 'and n more')
SUBJECT_KEY = 'ra_rp_subject'


def _call(value) -> str:
    return str(value or '').strip().upper().split('-')[0]


def _hint_key(sug) -> str:
    """ the hint for the other sysop: per rule ('ra_rp_hint_b1a' ...), not the benefit for the own sysop """
    sub = sug.title_key[len('ra_s_'):] if sug.title_key.startswith('ra_s_') else sug.rule.lower()
    return f'ra_rp_hint_{sub}'


def boxes_of(sug, own: str = '') -> list:
    """ the BBS a suggestion is about, without the own box: B1a destination, B1b/B4/B5 partner, B1c the partners
        without a path, B2 the partner of the long path, B3 every box of the loop path """
    p, rp = sug.params or {}, sug.reason_params or {}
    if sug.rule == 'B3':
        calls = [c for c in str(rp.get('path', '')).split(' > ')]
    elif sug.title_key == 'ra_s_b1a':
        calls = [p.get('dest')]
    elif sug.title_key == 'ra_s_b1c':        # PRIO 125: never the destination itself (a way to itself)
        dest = _call(p.get('dest'))
        calls = [c for c in str(rp.get('via', '')).split(',') if _call(c) != dest]
    elif sug.rule == 'B2':
        calls = [p.get('via')]
    else:
        calls = [p.get('partner')]
    own = _call(own)
    out = []
    for c in calls:
        c = _call(c)
        if c and c != own and c not in out:
            out.append(c)
    return out


def text(key: str, lang: int, **params) -> str:
    texts = STR_TABLE_STAT.get(key)
    if not texts:
        return key
    raw = texts[lang] if 0 <= lang < len(texts) else texts[LANG_EN]
    try:
        return raw.format(**params)
    except (KeyError, IndexError, ValueError):
        return raw


def signature(sugs) -> str:
    """ what a report rests on: the ids and bases of its findings (a new or changed finding: a new signature) """
    raw = '|'.join(sorted(f'{s.id}:{s.basis_sig}' for s in sugs))
    return hashlib.sha1(raw.encode('utf-8', 'replace')).hexdigest()[:16]


def _stamp(ts) -> str:
    if not ts:
        return ''
    return datetime.fromtimestamp(ts, timezone.utc).strftime('%Y-%m-%d %H:%M UTC')


def _wrap(line: str, indent: str = '') -> list:
    return textwrap.wrap(line, WIDTH, initial_indent=indent, subsequent_indent=indent + '  ') or ['']


def report_text(box: str, own: str, sugs, lang: int) -> str:
    """ plain text of one report, lines of at most WIDTH characters """
    lines = [text('ra_rp_hello', lang, box=box), '']
    lines += _wrap(text('ra_rp_intro', lang, own=own, box=box)) + ['']
    for n, sug in enumerate(sugs[:MAX_ITEMS], 1):
        rp = dict(sug.reason_params or {})
        lines += _wrap(f"{n}. {text(sug.title_key, lang, **(sug.params or {}))} ({sug.rule})")
        if rp.get('path'):
            lines += _wrap(text('ra_rp_path', lang, path=rp['path']), '   ')
        lines += _wrap(text('ra_rp_reason', lang, text=text(sug.reason_key, lang, **rp)), '   ')
        lines += _wrap(text('ra_rp_hint', lang, text=text(_hint_key(sug), lang, **dict(rp, box=box))), '   ')
        if sug.since:
            lines += _wrap(text('ra_rp_since', lang, since=_stamp(sug.since)), '   ')
        lines.append('')
    if len(sugs) > MAX_ITEMS:
        lines += [text('ra_rp_more', lang, n=len(sugs) - MAX_ITEMS), '']
    lines += _wrap(text('ra_rp_outro', lang, own=own)) + ['', text('ra_rp_bye', lang, own=own)]
    return '\n'.join(lines) + '\n'


def build(suggestions, own: str, lang_of=None, only_ids=None) -> list:
    """ [{'box', 'lang', 'to', 'subject', 'text', 'ids', 'sig', 'n'}] sorted by box; suggestions: the open ones
        (hidden ones are never reported); only_ids: just these findings (the marked row) """
    own = _call(own)
    per_box = {}
    for sug in suggestions or ():
        if getattr(sug, 'kind', '') != 'bbs' or sug.rule not in RULES:
            continue
        if only_ids is not None and sug.id not in only_ids:
            continue
        for box in boxes_of(sug, own):
            per_box.setdefault(box, []).append(sug)
    out = []
    for box in sorted(per_box):
        sugs = sorted(per_box[box], key=lambda s: (rl.RISK_ORDER.get(s.risk, 9), s.rule, s.id))
        lang = LANG_EN
        if lang_of is not None:
            try:
                lang = LANG_DE if lang_of(box) == LANG_DE else LANG_EN
            except Exception:       # noqa: BLE001  UserDB of another owner: English
                lang = LANG_EN
        out.append({'box': box, 'lang': 'de' if lang == LANG_DE else 'en', 'to': f'SYSOP@{box}',
                    'subject': text(SUBJECT_KEY, lang, own=own), 'text': report_text(box, own, sugs, lang),
                    'ids': [s.id for s in sugs], 'sig': signature(sugs), 'n': len(sugs)})
    return out


def userdb_lang(userdb):
    """ lang_of for build(): the Language index of the UserDB entry (no entry: English) """
    def lang_of(call):
        ent = userdb.get_entry(call, add_new=False) if userdb is not None else None
        return int(getattr(ent, 'Language', LANG_EN)) if ent else LANG_EN
    return lang_of


class ReportStore:
    """ state {box: [time, sig]} of the last report per box and the log of every attempt (thread safe) """

    def __init__(self, path: str = STORE_PATH):
        self.path = path
        self._lock = threading.Lock()
        self._data = None

    def _load(self) -> dict:
        if self._data is None:
            data = {}
            try:
                with open(self.path, encoding='utf-8') as file:
                    data = json.load(file)
            except FileNotFoundError:
                pass            # no log yet: a new one
            except (OSError, ValueError):
                logger.warning('Route audit: sysop report log not readable, starting a new one')
            state = data.get('state') if isinstance(data, dict) else None
            log = data.get('log') if isinstance(data, dict) else None
            self._data = {'state': {str(k): list(v) for k, v in (state or {}).items()
                                    if isinstance(v, (list, tuple)) and len(v) == 2},
                          'log': [e for e in (log or []) if isinstance(e, dict)][-LOG_MAX:]}
        return self._data

    def last(self, box: str):
        """ (time, sig) of the last successful report to box, or None """
        with self._lock:
            val = self._load()['state'].get(box)
        return tuple(val) if val else None

    def log(self, n: int = 50) -> list:
        with self._lock:
            return [dict(e) for e in self._load()['log'][-n:]]

    def record(self, report: dict, result: dict, how: str, now: float):
        with self._lock:
            data = self._load()
            entry = {'time': now, 'box': report['box'], 'to': report['to'], 'n': report['n'], 'how': how,
                     'ok': bool(result.get('ok')), 'mid': result.get('mid'), 'error': result.get('error', '')}
            data['log'] = (data['log'] + [entry])[-LOG_MAX:]
            if entry['ok']:
                data['state'][report['box']] = [now, report['sig']]
            try:
                os.makedirs(os.path.dirname(self.path) or '.', exist_ok=True)
                tmp = self.path + '.tmp'
                with open(tmp, 'w', encoding='utf-8') as file:
                    json.dump(data, file)
                os.replace(tmp, self.path)
            except OSError as ex:
                log_throttled(logger, logging.WARNING, ('route_audit', 'report_log'),
                              f'Route audit: sysop report log not written: {ex!r}')


_DEFAULT_STORE = None
_DEFAULT_LOCK = threading.Lock()


def default_store() -> 'ReportStore':
    """ the one store of the process (dialog, facade and automatic run write the same file) """
    global _DEFAULT_STORE
    with _DEFAULT_LOCK:
        if _DEFAULT_STORE is None:
            _DEFAULT_STORE = ReportStore()
        return _DEFAULT_STORE


def context(hub) -> tuple:
    """ (bbs, userdb) of the core behind a hub; (None, None) without one (tests, tools) """
    popt = getattr(hub, '_popt', None)
    if popt is None:
        return None, None
    try:
        bbs = popt.get_bbs()
    except Exception:       # noqa: BLE001  no BBS in this core
        bbs = None
    get_udb = getattr(popt, 'get_userDB', None)
    try:
        userdb = get_udb() if callable(get_udb) else None
    except Exception:       # noqa: BLE001  no UserDB: reports in English
        userdb = None
    return bbs, userdb


def own_call(bbs) -> str:
    try:
        return _call((bbs.get_pms_cfg() or {}).get('user', ''))
    except Exception:       # noqa: BLE001  BBS of another owner: no own call, nothing is sent
        return ''


def sender_call(bbs) -> str:
    """ the sysop call of the station (BBS cfg 'sysop', DEV-BBS) - a reply of the other sysop reaches a person;
        without one the box call """
    fn = getattr(bbs, 'sysop_call', None)
    try:
        if callable(fn):
            return _call(fn())      # DEV-BBS: pms cfg 'sysop' if a valid call, else the box call
        cfg = bbs.get_pms_cfg() or {}
    except Exception:       # noqa: BLE001  BBS of another owner: no sender, nothing is sent
        return ''
    # older BBS without sysop_call: the same rule - the sysop call only when it is a valid call
    from bbs.bbs_submit import is_call
    sysop = str(cfg.get('sysop', '') or '').strip().upper()
    return sysop if is_call(sysop) else _call(cfg.get('user', ''))


def route(bbs, box: str) -> dict:
    """ {'ok', 'partner', 'reason', 'at_full'} of a PN to SYSOP@box from BBS.pn_route (DEV-BBS, read only):
        without a route the PN would stay in the outbox, without at_full the BBS refuses the address """
    fn = getattr(bbs, 'pn_route', None)
    if not callable(fn):
        return {'ok': False, 'partner': '', 'reason': 'pn_route missing', 'at_full': ''}
    try:
        res = fn('SYSOP', box)
        if isinstance(res, dict) and res.get('reason') == 'retry':     # partner cfg changed while reading
            res = fn('SYSOP', box)
    except Exception as ex:     # noqa: BLE001  BBS of another owner: no route, nothing is sent
        logger.warning(f'Route audit: route check for {box} failed: {ex!r}')
        return {'ok': False, 'partner': '', 'reason': type(ex).__name__, 'at_full': ''}
    res = res if isinstance(res, dict) else {}
    # reason 'local' (ok, no partner): the PN would stay here - not a route to another box
    return {'ok': bool(res.get('ok') and res.get('partner')), 'partner': str(res.get('partner') or ''),
            'reason': str(res.get('reason') or ''), 'at_full': str(res.get('at_full') or '').upper()}


def add_routes(bbs, reports) -> list:
    """ route and full address into each report ('route'; 'to' SYSOP@<full address> when known) """
    for rep in reports:
        rep['route'] = route(bbs, rep['box'])
        rep['to'] = f"SYSOP@{rep['route']['at_full'] or rep['box']}"
    return reports


def route_note(rep: dict, tr) -> str:
    """ 'via <partner>' / 'no route (reason)' / 'address unknown' for the preview; tr(key) -> text """
    r = rep.get('route') or {}
    if not r.get('at_full'):
        return tr('ra_rp_addr_unknown')
    if not r.get('ok'):
        return tr('ra_rp_no_route').format(reason=r.get('reason') or '?')
    return tr('ra_rp_via').format(partner=r.get('partner') or '?')


def sendable(rep: dict) -> bool:
    r = rep.get('route') or {}
    return bool(r.get('ok') and r.get('at_full'))


def fit(body: str, lang: str) -> str:
    """ at most TEXT_MAX bytes (UTF-8); longer: cut, '[gekürzt]' / '[shortened]' at the end """
    if len(body.encode('utf-8')) <= TEXT_MAX:
        return body
    mark = '\r' + text('ra_rp_cut', LANG_DE if lang == 'de' else LANG_EN) + '\r'
    room = TEXT_MAX - len(mark.encode('utf-8'))
    return body.encode('utf-8')[:room].decode('utf-8', 'ignore') + mark


def _accepts_origin(fn) -> bool:
    try:
        return 'origin' in inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return False


def send(bbs, own: str, report: dict) -> dict:
    """ one report as PN to SYSOP@<full address> through the BBS (DEV-BBS submit_user_msg; forward follows
        within 2 s); only with a known route and address, checked again right before -> {'ok', 'mid', 'error'}.
        own: the sender (sysop call of the station) """
    if bbs is None or not own or not callable(getattr(bbs, 'submit_user_msg', None)):
        return {'ok': False, 'mid': None, 'error': 'no BBS'}
    r = route(bbs, report['box'])
    report['route'] = r
    if not r['at_full']:
        return {'ok': False, 'mid': None, 'error': 'not sent: address unknown'}
    if not r['ok']:
        return {'ok': False, 'mid': None, 'error': f"not sent: no route ({r['reason'] or '?'})"}
    report['to'] = f"SYSOP@{r['at_full']}"
    kwargs = {'sync': False}
    if _accepts_origin(bbs.submit_user_msg):
        kwargs['origin'] = ORIGIN
    try:
        res = bbs.submit_user_msg(own, 'P', 'SYSOP', r['at_full'], report['subject'],
                                  fit(report['text'].replace('\n', '\r'), report.get('lang', 'en')), **kwargs)
    except Exception as ex:     # noqa: BLE001  the BBS of another owner: one failed report, logged
        logger.warning(f"Route audit: sysop report to {report['box']} failed: {ex!r}")
        return {'ok': False, 'mid': None, 'error': type(ex).__name__}
    res = res if isinstance(res, dict) else {}
    return {'ok': bool(res.get('ok')), 'mid': res.get('mid'), 'error': '' if res.get('ok') else
            str(res.get('text_key') or 'not sent')}


def send_all(bbs, reports, store: ReportStore, how: str, now=None) -> list:
    """ send reports, log each; -> [(box, result)] """
    sender = sender_call(bbs)
    out = []
    for report in reports:
        now_ = time.time() if now is None else now
        result = send(bbs, sender, report)
        store.record(report, result, how, now_)
        if result['ok']:
            logger.info(f"Route audit: sysop report ({report['n']} findings) to {report['to']} queued via "
                        f"{report['route']['partner']}, mail {result['mid']} ({how})")
        else:
            logger.info(f"Route audit: sysop report to {report['box']} {result['error']} ({how})")
        out.append((report['box'], result))
    return out


def report_settings(cfg) -> dict:
    out = dict(REPORT_DEFAULTS)
    raw = cfg if isinstance(cfg, dict) else {}
    if isinstance(raw.get('report_auto'), bool):
        out['report_auto'] = raw['report_auto']
    days = raw.get('report_days')
    if isinstance(days, int) and not isinstance(days, bool):
        low, high = REPORT_LIMITS['report_days']
        out['report_days'] = min(high, max(low, days))
    return out


def due(reports, store: ReportStore, days: int, now: float) -> list:
    """ the reports the automatic run sends: per box at most one per days days, only with changed findings """
    out = []
    for rep in reports:
        last = store.last(rep['box'])
        if last is not None and (now - last[0] < days * rl.DAY or last[1] == rep['sig']):
            continue
        out.append(rep)
    return out


class AutoReporter:
    """ the automatic report, asked by the hub thread (StatisticsHub._worker); cheap unless due """

    def __init__(self, store: ReportStore = None, clock=time.time):
        self.store = store or default_store()
        self._clock = clock
        self._next = clock() + FIRST_CHECK_S     # not at once: the BBS and its route data come up first

    def tick(self, hub, cfg_get, bbs_get, userdb_get=None):
        now = self._clock()
        if now < self._next:
            return []
        self._next = now + AUTO_CHECK_S
        cfg = report_settings(cfg_get())
        if not cfg['report_auto']:
            return []
        bbs = bbs_get()
        own = own_call(bbs)
        if not own:
            return []
        from core.route_audit.engine import get_engine
        res = get_engine(hub).suggestions()
        userdb = userdb_get() if userdb_get is not None else None
        reports = due(build(res.get('open') or [], own, userdb_lang(userdb)), self.store, cfg['report_days'], now)
        return send_all(bbs, reports, self.store, 'auto', now)
