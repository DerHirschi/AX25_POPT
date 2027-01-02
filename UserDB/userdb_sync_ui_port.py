"""
S2 facade of the user DB sync UDS1 (S3c, PRIO 91/92, plan DEV-UserDB PLAN_UDS1_S3 section 3). All names local only,
role admin: syncing writes public user DB fields after a preview, and the partner list holds HMAC keys.

    query   udbsync.partners()                 [{call, cap, enabled, key_set, key_expected, cursor, state,
                                                     link, error, last_fetch, last_offer, reviews}] - never a key
    command udbsync.partner_set(call, cap, enabled)   a new partner is never an own call (uds_err_own)
    command udbsync.partner_remove(call)       partner, key, cursor and its open previews go
    command udbsync.key_new(call)              a new random key; the ONE time it is handed out (job_done.result
                                                   {key}), for the exchange outside the radio
    command udbsync.key_set(call, key)         32..64 hex characters; answers nothing
    command udbsync.key_clear(call)
    command udbsync.fetch(call, full=False)    REQ to the linked partner (PRP OPT 29)
    command udbsync.offer(call, full=False)    our changes since the last offer (full: all) to the partner
    query   udbsync.link(call)                 {partner, enabled, cap, key_set, key_expected, link, state, error,
                                                   cursor} of one partner (PRIO 92 window); an invalid or unknown
                                                   call answers partner '' - never a key
    query   udbsync.status()                   {keys_load_failed}
    query   udbsync.reviews(partner=None)      open previews [{id, partner, kind, n, summary, skipped, ts}], only
                                                   those of partner if given (an invalid call: none)
    query   udbsync.review(id, offset=0)       {items, total, more, gone}: REVIEW_PAGE rows of a preview (gone:
                                                   applied, dropped or unknown)
    command udbsync.apply(id, selected=None)   applies the chosen rows (indexes; None = all), result {changed}
    command udbsync.discard(id)

Errors: JobFailed with the error key (cfg/string_tab_userdb uds_*). Every command leaves one audit line
(service userdb, action sync_<name>; fetch, offer, apply, discard from the hub) with the partner call and counts, never a key or a value. Tk-free.
"""
import logging

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from core.ui_port.commands import command
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import query

REVIEW_PAGE = 200
TEXT_MAX = 256                  # = uds1.MAX_VALUE: a value as the codec takes it
SELECT_MAX = 5000               # = session.REVIEW_RECORDS_MAX ... indexes of one apply
ID_MAX = 10 ** 9
ERROR_MAX = 20                  # link error as the window shows it (SECURITY>USERDB-31)


def _hub(core):
    from UserDB.sync.hub import get_hub
    return get_hub(core)


def _audit(action: str, call: str, **detail):
    try:
        from core.security import get_security
        sec = get_security()
        if sec is not None:
            sec.audit('userdb', f'sync_{action}', call=call, by='ui', **detail)
    except Exception as ex:
        log_throttled(logger, logging.WARNING, ('uds_audit', type(ex).__name__),
                      f"User-DB sync: audit failed ({type(ex).__name__})")


def _call(value) -> str:
    from UserDB.sync.keys import KeyError_, norm_call
    try:
        return norm_call(value)
    except KeyError_:
        raise JobFailed('uds_err_call')


def _keys_op(fnc, *args):
    from UserDB.sync.keys import KeyError_
    try:
        return fnc(*args)
    except KeyError_ as ex:
        raise JobFailed({'call': 'uds_err_call', 'key': 'uds_err_key', 'cap': 'uds_err_cap', 'full': 'uds_err_full',
                         'not-partner': 'uds_not_partner', 'save': 'uds_err_save'}.get(ex.reason, 'uds_err_call'))


def _text(value) -> str:
    text = str(value if value is not None else '')
    return ''.join(ch for ch in text if ch >= ' ' and not '\x7f' <= ch <= '\x9f')[:TEXT_MAX]


@query('udbsync.partners', role='admin', local_only=True)
def _partners(core):
    """ the registered partners with their cursor and link state - never a key """
    hub = _hub(core)
    open_ = {}
    for rev in hub.reviews():
        open_[rev['partner']] = open_.get(rev['partner'], 0) + 1
    out = []
    for p in hub.partners.list():
        row = _with_link(hub, p)
        row.update({k: int(v) for k, v in hub.state.times(p['call']).items()})
        row['reviews'] = int(open_.get(p['call'], 0))
        out.append(row)
    return out


def _with_link(hub, p: dict) -> dict:
    link = hub.link_state(p['call'])
    return dict(p, cursor=int(hub.state.cursor(p['call'])), state=link['state'], link=link['link'],
                error=_text(link['error'])[:ERROR_MAX], next_full=int(link.get('next_full') or 0))


def _own_at_link(hub, call) -> str:
    """ the own call at the partner's link ('' without one), a call only """
    own = str(hub.link_state(call).get('own') or '').upper()
    from UserDB.sync import uds1
    return own if uds1.valid_call(own) else ''


def _login_there(hub, call):
    """ R83-2 D3: True/False = we are / are not logged in at the partner (PRP), None = not known """
    login = hub.link_state(call).get('login')
    return login if isinstance(login, bool) else None


def _soft_call(value) -> str:
    """ the normalized call, '' if it is none (queries answer empty instead of failing; SECURITY>USERDB-31) """
    from UserDB.sync.keys import KeyError_, norm_call
    try:
        return norm_call(value)
    except KeyError_:
        return ''


NO_LINK = {'partner': '', 'enabled': False, 'cap': '', 'key_set': False, 'key_expected': False, 'link': False,
           'state': 'idle', 'error': '', 'own': '', 'cursor': 0, 'next_full': 0, 'peer_full': 0, 'login': None}


@query('udbsync.link', role='admin', local_only=True, args={'call': str})
def _link(core, call):
    """ one partner as the sync window shows it (PRIO 92): partner '' when the call is invalid or no partner """
    call = _soft_call(call)
    hub = _hub(core)
    info = hub.partners.get(call) if call else {}
    if not info:
        return dict(NO_LINK)
    row = _with_link(hub, info)
    return {'partner': row['call'], 'enabled': bool(row['enabled']), 'cap': str(row['cap']),
            'key_set': bool(row['key_set']), 'key_expected': bool(row['key_expected']), 'link': bool(row['link']),
            'state': str(row['state']), 'error': row['error'], 'cursor': row['cursor'],
            'own': _own_at_link(hub, call),      # R83-1 B8: the own call at the link, for the not-partner text
            'next_full': row['next_full'],       # unix time of the next full fetch, 0 = now (Nachtest B1)
            'peer_full': int(hub.link_state(call).get('peer_full') or 0),   # the partner's, from NAK rate (R66 H1)
            'login': _login_there(hub, call)}    # R83-2 D3: our PRP login there (None = unknown)


@command('udbsync.partner_set', role='admin', local_only=True,
         args={'call': str, 'cap': (str, 'W'), 'enabled': (bool, True), 'mail_direct': (int, -1)})
def _partner_set(core, call, cap, enabled, mail_direct=-1):
    """ registers or changes a partner (rank cap of its data, on/off); never an own call (fail closed).
        mail_direct (PRIO 122 S4): 1 = UDS1 parts by mail applied without a preview - only validly signed ones
        (SECURITY>USERDB-61 MUSS 2), 0 = off, -1 = kept """
    hub = _hub(core)
    call = _call(call)
    if not hub.partners.get(call):
        own = hub._own_bases(call)
        if own is None or call.split('-')[0] in own:
            raise JobFailed('uds_err_own')
    direct = None if mail_direct not in (0, 1) else bool(mail_direct)
    call = _keys_op(hub.partners.set_partner, call, cap, enabled, direct)
    _audit('partner_set', call, cap=cap, enabled=bool(enabled), mail_direct=-1 if direct is None else int(direct))


@command('udbsync.partner_remove', role='admin', local_only=True, args={'call': str})
def _partner_remove(core, call):
    """ removes the partner, its key and its cursor """
    call = _call(call)
    hub = _hub(core)
    if not _keys_op(hub.partners.remove, call):
        raise JobFailed('uds_not_partner')
    hub.state.reset(call)
    dropped = hub.forget_partner(call)               # previews (USERDB-34 SOLL 1) and link state (rate brake) go
    _audit('partner_remove', call, reviews=dropped)


@command('udbsync.key_new', role='admin', local_only=True, slow=True, result=True, args={'call': str},
         secret_result=True)     # 421: the key itself - never to the network (until secret_read)
def _key_new(core, call):
    """ a new random key for the partner: {key} - shown once to be given to the partner's sysop outside the radio """
    call = _call(call)
    key = _keys_op(_hub(core).partners.new_key, call)
    _audit('key_new', call)
    return {'key': key}


@command('udbsync.key_set', role='admin', local_only=True, args={'call': str, 'key': str})
def _key_set(core, call, key):
    """ stores the key the partner's sysop gave; from now on its signature is mandatory """
    call = _keys_op(_hub(core).partners.set_key, _call(call), key)
    _audit('key_set', call)


@command('udbsync.key_clear', role='admin', local_only=True, args={'call': str})
def _key_clear(core, call):
    """ removes the key on purpose (no signature expected any more) """
    call = _call(call)
    if not _keys_op(_hub(core).partners.clear_key, call):
        raise JobFailed('uds_not_partner')
    _audit('key_clear', call)


@command('udbsync.fetch', role='admin', local_only=True, args={'call': str, 'full': (bool, False)})
def _fetch(core, call, full):
    """ fetches the partner's changes since our cursor (full: everything, at most once an hour) into a preview """
    error = _hub(core).fetch(_call(call), full=bool(full))
    if error:
        raise JobFailed(error)


@command('udbsync.offer', role='admin', local_only=True, result=True, args={'call': str, 'full': (bool, False)})
def _offer(core, call, full):
    """ offers our changes since the last offer to the partner (it reviews them there); full: everything again
        (the partner set up its user DB anew). {} or {warning} """
    from UserDB.sync.session import E_OFFER_UNSAVED
    error = _hub(core).offer(_call(call), full=bool(full))
    if error == E_OFFER_UNSAVED:                            # sent: no failure, the window says it
        return {'warning': E_OFFER_UNSAVED}
    if error:
        raise JobFailed(error)
    return {}


@query('udbsync.status', role='admin', local_only=True)
def _status(core):
    """ {keys_load_failed, udb_get_enabled}: the partner/key file was broken at start (moved aside; partners
        registered since then expect a key) - the window shows it; the UDB GET switch (PRIO 122 S1) """
    from ax25.ax25_ft.ft_udb import udb_get_enabled
    return {'keys_load_failed': bool(getattr(_hub(core).partners, 'load_failed', False)),
            'udb_get_enabled': udb_get_enabled()}


@query('udbsync.axip_publish', role='admin', local_only=True)
def _axip_publish(core):
    """ PRIO 122 S2: {own: [base calls], published: {call: 'host:port'}} - field A of the own calls only """
    from UserDB.sync import axip_pub
    from UserDB.sync.session import OwnCallsUnknown
    db = _hub(core).db
    try:
        own = _own_bases()
    except OwnCallsUnknown:
        own = []
    out = {}
    for call in own:
        ent = db.get_entry(call, add_new=False)
        value = getattr(ent, axip_pub.ATT, '') if ent is not None else ''
        if isinstance(value, str) and value:
            out[call] = value
    return {'own': own, 'published': out}


def _own_bases() -> list:
    from UserDB.sync.hub import _own_calls
    return list(dict.fromkeys(c.split('-', 1)[0] for c in _own_calls()))


@command('udbsync.axip_publish_set', role='admin', local_only=True, args={'call': str, 'addr': str})
def _axip_publish_set(core, call, addr):
    """ PRIO 122 S2 (bbs_netx.md 2.5, N7): opt-in - the AXIP address (host:port, public) of an OWN call that goes
        to sync partners in its own record; '' takes it back (the clearing travels as a tombstone) """
    from UserDB.sync import axip_pub
    from UserDB.sync.session import OwnCallsUnknown
    base = str(call or '').strip().upper().split('-', 1)[0]
    try:
        own = _own_bases()
    except OwnCallsUnknown:
        raise JobFailed('uds_own_unknown')
    if base not in own:
        raise JobFailed('uds_axip_not_own')
    value = ''
    if str(addr or '').strip():
        value = axip_pub.check(str(addr))
        if value is None:
            raise JobFailed('uds_axip_invalid')
    db = _hub(core).db
    db.update(base, {axip_pub.KEY: value}, 'M', create=bool(value))
    if str(getattr(db.get_entry(base, add_new=False), axip_pub.ATT, '') or '') != value:
        raise JobFailed('uds_axip_invalid')
    _audit('axip_publish_set', base, on=bool(value))        # never the address in the audit


@command('udbsync.get_enabled_set', role='admin', local_only=True, args={'on': bool})
def _get_enabled_set(core, on):
    """ PRIO 122 S1: the UDB GET switch, moved here from the BBS settings (key bbs_main.udb_get_enabled stays;
        bbs_cfg_check keeps it as a runtime field, so a BBS settings save never sets it back) """
    from cfg.popt_config import POPT_CFG
    bbs = core.get_bbs() if core is not None and hasattr(core, 'get_bbs') else None
    lock = getattr(type(bbs), '_APPLY_LOCK', None) if bbs is not None else None

    def write():
        cfg = POPT_CFG.get_BBS_cfg()
        cfg['udb_get_enabled'] = bool(on)
        POPT_CFG.set_BBS_cfg(cfg)
        own = getattr(bbs, '_pms_cfg', None) if bbs is not None else None
        if isinstance(own, dict):
            own['udb_get_enabled'] = bool(on)   # the BBS's own copy (it writes it back at times) - no reinit
    if lock is not None:
        with lock:
            write()
    else:
        write()
    POPT_CFG.request_save()
    _audit('get_enabled_set', '', on=bool(on))


@query('udbsync.reviews', role='admin', local_only=True, args={'partner': (str, None)})
def _reviews(core, partner):
    """ the open previews: [{id, partner, kind (fetch/offer), n, summary {action: count}, skipped, ts}]; partner
        given: only its own (an invalid call: none) """
    revs = _hub(core).reviews()
    if partner is None:
        return revs
    call = _soft_call(partner)
    return [r for r in revs if call and r.get('partner') == call]


def _id(value) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 < value <= ID_MAX:
        raise JobFailed('uds_no_review')
    return value


@query('udbsync.review', role='admin', local_only=True, args={'id': int, 'offset': (int, 0)})
def _review(core, id, offset):          # noqa: A002 (the facade's argument name)
    """ {items, total, more}: rows [call, field, value, old value, source, old source, action, new entry] of a
        preview from offset, at most REVIEW_PAGE; texts at most TEXT_MAX without control characters """
    rev = _hub(core).review(id) if isinstance(id, int) and not isinstance(id, bool) else None
    if rev is None:
        return {'items': [], 'total': 0, 'more': False, 'gone': True}      # applied, dropped or never there
    if not 0 <= offset <= len(rev.items):
        raise JobFailed('uds_no_review')
    page = rev.items[offset:offset + REVIEW_PAGE]
    return {'items': [[_text(it.call), _text(it.key), _text(it.value), _text(it.old_value), _text(it.src),
                       _text(it.old_src), _text(it.action), bool(it.new_entry)] for it in page],
            'total': len(rev.items), 'more': offset + len(page) < len(rev.items), 'gone': False}


@command('udbsync.apply', role='admin', local_only=True, result=True,
         args={'id': int, 'selected': (list, None)})
def _apply(core, id, selected):         # noqa: A002
    """ applies the chosen rows (indexes of review(); None = all of them) - the rank rule is checked again; a
        fetch preview then moves the cursor. {changed} """
    rid = _id(id)
    if selected is not None:
        if len(selected) > SELECT_MAX or any(isinstance(i, bool) or not isinstance(i, int) for i in selected):
            raise ValueError('selected')
    from UserDB.sync.session import E_CURSOR_UNSAVED
    error, changed = _hub(core).apply(rid, selected)        # the hub writes the audit line (sync_apply)
    if error == E_CURSOR_UNSAVED:                           # applied: no failure, the window says it (SOLL 3)
        return {'changed': changed, 'warning': E_CURSOR_UNSAVED}
    if error:
        raise JobFailed(error)
    return {'changed': changed, 'warning': ''}


@command('udbsync.discard', role='admin', local_only=True, args={'id': int})
def _discard(core, id):                 # noqa: A002
    """ drops a preview """
    if not _hub(core).discard(_id(id)):                     # the hub writes the audit line (sync_discard)
        raise JobFailed('uds_no_review')
