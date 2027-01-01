"""
S2 facade of the route audit reports to other sysops (PRIO 89 B, core/ui_port/REGISTRIEREN.md;
core/route_audit/sysop_report.py). For the button 'Report to sysop …' of the remote GUI.

    query   routeaudit.report_preview(scope='all')     admin  {'value': [report] or None, 'pending': bool}
            report: {box, lang, to, subject, text, n, ids, last (epoch of the last report or None)}
            scope 'all' or the id of one suggestion (the marked row). pending True: the suggestions are being
            computed in the hub thread; the event stats_ready(kind='suggestions', provider='') follows.
    command routeaudit.report_send(boxes, scope='all')  admin, slow  sends the reports of these boxes (after the
            confirmation in the GUI) as PN to SYSOP@box; JobFailed if the suggestions are not ready, there is no
            BBS, or a report was not taken.
    report_send refuses (the whole call) while a box got a report less than MANUAL_GAP_S ago - also when only_ids
    splits one report into several (SECURITY>NETROM-21 K1).
    Both take only_ids (optional, R58): at most ONLY_IDS_MAX ids of open suggestions, the report is built of
    these only; one unknown id refuses the whole call. Without only_ids as before.
    command routeaudit.hide(id, days=HIDE_DAYS) / routeaudit.unhide(id)   admin  hide an open suggestion for days
            days (1..HIDE_DAYS_MAX) or show a hidden one again; stored (route_audit_cfg hidden), logged; the id
            must be one of the current suggestions.
    command routeaudit.resolve(id) / routeaudit.unresolve(id)   admin  KOORDINATION>BBS-296: mark an open or hidden
            suggestion resolved (no time limit: back only with an incident newer than the mark or a new basis,
            engine.is_resolved) or take the mark back; stored (route_audit_cfg resolved), logged.

Only the open suggestions (hidden ones are never reported). Everything local_only (S3: DEV-Security).
Tk-free, Python >= 3.8.
"""
import logging
import time

from core.route_audit import sysop_report as sr
from core.statistics.stats_ui_port import lookup
from core.ui_port.commands import command
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import query

logger = logging.getLogger('PoPT')

KIND = 'suggestions'
ONLY_IDS_MAX = 50
MANUAL_GAP_S = sr.AUTO_CHECK_S      # 1 h: a box gets at most one report by hand in this time (the automatic run
                                    # checks as often and sends at most every report_days days)
HIDE_DAYS_MAX = 365
SCOPE_MAX = 200
BOXES_MAX = 200


def _scope(scope: str):
    if not scope or len(scope) > SCOPE_MAX:
        raise ValueError(f'scope: all or a suggestion id of at most {SCOPE_MAX} characters')
    return None if scope == 'all' else {scope}


def _context(core):
    get = getattr(core, 'get_statistics', None)
    hub = get() if callable(get) else None
    if hub is None:
        raise JobFailed('no statistics')
    bbs = core.get_bbs() if callable(getattr(core, 'get_bbs', None)) else None
    get_udb = getattr(core, 'get_userDB', None)
    return hub, bbs, (get_udb() if callable(get_udb) else None)


def _only_ids(only_ids):
    """ the checked shape of only_ids (None: not given) """
    if only_ids is None:
        return None
    if not 0 < len(only_ids) <= ONLY_IDS_MAX or \
            not all(isinstance(i, str) and 0 < len(i) <= SCOPE_MAX for i in only_ids):
        raise ValueError(f'only_ids: 1..{ONLY_IDS_MAX} suggestion ids of at most {SCOPE_MAX} characters')
    return set(only_ids)


def _reports(core, scope, only_ids=None):
    """ (reports or None if the suggestions are not computed yet, pending, bbs); only_ids that are not all open
    suggestions: ValueError """
    only = _scope(scope)
    ids = _only_ids(only_ids)
    _hub, bbs, userdb = _context(core)
    value, pending = lookup(core, KIND, '', {})
    if not isinstance(value, dict):
        return None, pending, bbs
    if ids is not None:
        unknown = ids - {getattr(sug, 'id', None) for sug in value.get('open') or []}
        if unknown:
            raise ValueError(f'only_ids: {len(unknown)} id(s) not among the open suggestions')
        only = ids if only is None else only & ids
    reports = sr.add_routes(bbs, sr.build(value.get('open') or [], sr.own_call(bbs), sr.userdb_lang(userdb),
                                          only_ids=only))
    return reports, pending, bbs


def _store(core):
    store = getattr(core, 'route_audit_report_store', None)     # tests put their own store here
    return store if store is not None else sr.default_store()


@query('routeaudit.report_preview', role='admin', local_only=True,
       args={'scope': (str, 'all'), 'only_ids': (list, None)})
def _preview(core, scope, only_ids=None):
    """ the reports per box as the dialog shows them: {value: [report] or None, pending} """
    reports, pending, _bbs = _reports(core, scope, only_ids)
    if reports is None:
        return {'value': None, 'pending': pending}
    store = _store(core)
    out = []
    for rep in reports:
        last = store.last(rep['box'])
        out.append({'box': rep['box'], 'lang': rep['lang'], 'to': rep['to'], 'subject': rep['subject'],
                    'text': rep['text'], 'n': rep['n'], 'ids': list(rep['ids']),
                    'last': float(last[0]) if last else None, 'route_ok': sr.sendable(rep),
                    'via': rep['route']['partner'], 'route_reason': rep['route']['reason']})
    return {'value': out, 'pending': pending}


@command('routeaudit.report_send', role='admin', slow=True, local_only=True,
         args={'boxes': list, 'scope': (str, 'all'), 'only_ids': (list, None)}, key='')
def _send(core, boxes, scope, only_ids=None):
    """ sends the reports of these boxes as PN to SYSOP@box (the GUI asked for confirmation first) """
    if not boxes or len(boxes) > BOXES_MAX or not all(isinstance(b, str) and 0 < len(b) <= 12 for b in boxes):
        raise ValueError(f'boxes: 1..{BOXES_MAX} calls')
    want = {b.strip().upper() for b in boxes}
    reports, _pending, bbs = _reports(core, scope, only_ids)
    if reports is None:
        raise JobFailed('suggestions not ready, try again')
    if not sr.own_call(bbs):
        raise JobFailed('no BBS')
    chosen = [r for r in reports if r['box'] in want]
    if not chosen:
        raise JobFailed('no report for these boxes')
    store, now = _store(core), time.time()
    recent = []
    for rep in chosen:
        last = store.last(rep['box'])
        if last and now - float(last[0]) < MANUAL_GAP_S:
            recent.append(rep['box'])
    if recent:
        raise JobFailed(f'recently sent, wait {int(MANUAL_GAP_S // 60)} min: {", ".join(sorted(recent))}')
    done = sr.send_all(bbs, chosen, store, 'remote')
    failed = [box for box, res in done if not res.get('ok')]
    if failed:
        raise JobFailed(f'not sent: {", ".join(failed)}')


# ---- hiding suggestions (R58, NETROM-128 B2) ---------------------------------------------------------------------
def _engine(core):
    from core.route_audit.engine import get_engine
    hub = _context(core)[0]
    return get_engine(hub)


def _suggestion(engine, sid, hidden=False, among=None):
    """ the current suggestion sid among the open (hidden False), the hidden ones or the lists named in among,
        else ValueError """
    if not isinstance(sid, str) or not 0 < len(sid) <= SCOPE_MAX:
        raise ValueError(f'id: a suggestion id of at most {SCOPE_MAX} characters')
    among = tuple(among or ('hidden' if hidden else 'open',))
    found = engine.suggestions(with_hidden=True, with_resolved=True)
    for key in among:
        for sug in found.get(key) or []:
            if getattr(sug, 'id', None) == sid:
                return sug
    raise ValueError(f'id: not among the {" / ".join(among)} suggestions')


@command('routeaudit.hide', role='admin', local_only=True, args={'id': str, 'days': (int, 30)}, key='id')
def _hide(core, id, days=30):         # noqa: A002 (the facade argument name)
    """ hide an open suggestion for days days (or until its basis changes) """
    if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= HIDE_DAYS_MAX:
        raise ValueError(f'days: 1..{HIDE_DAYS_MAX}')
    engine = _engine(core)
    sug = _suggestion(engine, id, hidden=False)
    if not engine.hide(sug, days):
        raise JobFailed('not hidden')
    logger.info(f'Route audit: suggestion {sug.id} hidden for {days} day(s) (facade)')


@command('routeaudit.unhide', role='admin', local_only=True, args={'id': str}, key='id')
def _unhide(core, id):                # noqa: A002 (the facade argument name)
    """ show a hidden suggestion again """
    engine = _engine(core)
    sug = _suggestion(engine, id, hidden=True)
    if not engine.unhide(sug.id):
        raise JobFailed('not hidden')
    logger.info(f'Route audit: suggestion {sug.id} shown again (facade)')


# ---- resolved suggestions (KOORDINATION>BBS-296, user) -----------------------------------------------------------
@command('routeaudit.resolve', role='admin', local_only=True, args={'id': str}, key='id')
def _resolve(core, id):               # noqa: A002 (the facade argument name)
    """ mark an open or hidden suggestion resolved: away without a time limit, back with a newer incident """
    engine = _engine(core)
    sug = _suggestion(engine, id, among=('open', 'hidden'))
    if not engine.resolve(sug):
        raise JobFailed('not resolved')
    logger.info(f'Route audit: suggestion {sug.id} marked resolved (facade)')


@command('routeaudit.unresolve', role='admin', local_only=True, args={'id': str}, key='id')
def _unresolve(core, id):             # noqa: A002 (the facade argument name)
    """ take the mark resolved back """
    engine = _engine(core)
    sug = _suggestion(engine, id, among=('resolved',))
    if not engine.unresolve(sug.id):
        raise JobFailed('not resolved')
    logger.info(f'Route audit: suggestion {sug.id} no longer resolved (facade)')
