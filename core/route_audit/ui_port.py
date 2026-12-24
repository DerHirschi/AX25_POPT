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

Only the open suggestions (hidden ones are never reported). Everything local_only (S3: DEV-Security).
Tk-free, Python >= 3.8.
"""
from core.route_audit import sysop_report as sr
from core.statistics.stats_ui_port import lookup
from core.ui_port.commands import command
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import query

KIND = 'suggestions'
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


def _reports(core, scope):
    """ (reports or None if the suggestions are not computed yet, pending, bbs) """
    only = _scope(scope)
    _hub, bbs, userdb = _context(core)
    value, pending = lookup(core, KIND, '', {})
    if not isinstance(value, dict):
        return None, pending, bbs
    reports = sr.add_routes(bbs, sr.build(value.get('open') or [], sr.own_call(bbs), sr.userdb_lang(userdb),
                                          only_ids=only))
    return reports, pending, bbs


def _store(core):
    store = getattr(core, 'route_audit_report_store', None)     # tests put their own store here
    return store if store is not None else sr.default_store()


@query('routeaudit.report_preview', role='admin', local_only=True, args={'scope': (str, 'all')})
def _preview(core, scope):
    """ the reports per box as the dialog shows them: {value: [report] or None, pending} """
    reports, pending, _bbs = _reports(core, scope)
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
         args={'boxes': list, 'scope': (str, 'all')}, key='')
def _send(core, boxes, scope):
    """ sends the reports of these boxes as PN to SYSOP@box (the GUI asked for confirmation first) """
    if not boxes or len(boxes) > BOXES_MAX or not all(isinstance(b, str) and 0 < len(b) <= 12 for b in boxes):
        raise ValueError(f'boxes: 1..{BOXES_MAX} calls')
    want = {b.strip().upper() for b in boxes}
    reports, _pending, bbs = _reports(core, scope)
    if reports is None:
        raise JobFailed('suggestions not ready, try again')
    if not sr.own_call(bbs):
        raise JobFailed('no BBS')
    chosen = [r for r in reports if r['box'] in want]
    if not chosen:
        raise JobFailed('no report for these boxes')
    done = sr.send_all(bbs, chosen, _store(core), 'remote')
    failed = [box for box, res in done if not res.get('ok')]
    if failed:
        raise JobFailed(f'not sent: {", ".join(failed)}')
