"""
S2 facade of the BBS (core/ui_port/REGISTRIEREN.md), KOORDINATION>BBS-116: the BBS settings window
(gui/bbs_gui/bbs_settings) without the live BBS object. Each name is one BBS method; the rules stay there.

Read (admin: partner addresses and settings of the box):
    query   bbs.mid                  (slow: DB)        the current message number (BBS.get_bid)
    query   bbs.partner_states       (memory)          {call: {state, mode, next_try, last_ok, last_err, queued_pn,
                                                       queued_bl}} (BBS.get_partner_states, never blocks)
    query   bbs.suggestions          (slow: DB)        partner suggestions, PRIO 58c (BBS.get_partner_suggestions)
    query   bbs.fwdneg_drafts        (memory)          finished FWDNEG negotiations (BBS.get_fwdneg_drafts)
    query   bbs.passive_stats        (memory)          {rx_*/drop_*: int} counters of the passive forward
                                                       (PassiveForward.stats, R62b; at most STATS_MAX_KEYS)
    query   bbs.import_state         (memory)          {folder, file, last}: the mail import folder on the PoPT computer
                                                       and the last import (bbs_mail_import.import_state, R66); the
                                                       folder also while the BBS is off (fixed path, cfg.constant)
Write (admin, job_done; result where the window needs the answer):
    command bbs.cfg_apply(cfg)       slow, result      {ok, errors [[field, text key, value]], note}: BBS.apply_cfg,
                                                       without a running BBS bbs_cfg_check.apply_offline (saved,
                                                       takes effect after a restart); note '' / 'bbs_apply_pending' /
                                                       'bbs_apply_offline'
    command bbs.mid_set(mid)         slow              BBS.set_bid
    command bbs.suggestion_state(kind, subject, state)  slow, result  bool (BBS.set_suggestion_state)
    command bbs.fwdneg_drop(call)    result            bool (BBS.drop_fwdneg_draft)
    command bbs.fwdneg_start(call, kind, code, port_id)  slow, result  [ok, text] (BBS.fwdneg_start: connects)
    command bbs.fwdneg_code(call)    result            the one-time code for the other sysop (BBS.fwdneg_issue_code),
                                                       only to the asking window, never logged here
PRIO 158 (reachability profile, SECURITY>BBS-98):
    query   bbs.reach_profile(call, way)  (memory)     the profile of one partner (BBS.reach_profile): times and
                                                       counts only, no address
    command bbs.reach_apply(call, suggestion)  result        [ok, reason]: the CURRENT suggestion taken over (the core
                                                       computes the window anew, the client names it by its key, not secret)
    command bbs.reach_decline(call, suggestion)  result      bool: the suggestion quiet for 91 days
B39 (bbs_forward.md 3.27, the fixed route of the message center = the call / BBS rule of one partner):
    query   bbs.man_routes           (memory)          [{kind 'call'|'bbs', value, partner, alt_path}]
    command bbs.man_route_set(kind, value, partner)  slow, result  {ok, errors, moved_from}: the value only at this
                                                       partner, saved over BBS.apply_cfg
    command bbs.man_route_del(kind, value)  slow, result  {ok, errors, removed_from}
Answers are plain (tuples as lists, times as epoch, other objects as text). Everything local only (a network
admin reaches local_only names, N172). Tk-free.
NETX (bbs_netx.md 3.2, 6.4; classes and net_admin SECURITY>BBS-133; all admin, local only, audit):
    query   bbs.netx_state           (memory)          {box, partners [{call, keys, popt, version, sendable, kinds,
                                                       throttle}], reader, sender}: switches and counts, no address
    command bbs.netx_set(call, name, value)  slow, result  {ok, errors}: one NETX switch of a partner (call) or of
                                                       the box (call ''); step-up when a sharing switch goes on
    command bbs.netx_send_now(call)  slow, result      int: whole runs sent (at most one a UTC day per kind)
"""
from bbs.bbs_ui_port_center import plain_out
from core.ui_port.commands import command
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import query

OFF = 'BBS is off'
CALL_MAX = 12
TEXT_MAX = 64
CODE_MAX = 64
CFG_MAX_KEYS = 200              # top level keys of a BBS config (it has about 60)
SUGGEST_KINDS = ('direct', 'second', 'partner_bad')     # = partner_model.SUGGEST_ACTIONS
SUGGEST_STATES = ('declined', 'accepted')
FWDNEG_KINDS = ('AUTH', 'CODE')
MID_MAX = 2 ** 31 - 1
STATS_MAX_KEYS = 32            # counters of the passive forward (it has about 12)


def _bbs(core):
    get_bbs = getattr(core, 'get_bbs', None)
    bbs = get_bbs() if callable(get_bbs) else None
    if bbs is None:
        raise JobFailed(OFF)
    return bbs


def _call(value: str) -> str:
    call = str(value or '').strip().upper()
    if not call or len(call) > CALL_MAX or not call.isascii() or not all(c.isalnum() or c == '-' for c in call):
        raise ValueError('call: 1-12 letters, digits or -')
    return call


def _text(name: str, value: str, limit: int = TEXT_MAX) -> str:
    value = str(value or '')
    if len(value) > limit:
        raise ValueError(f'{name}: at most {limit} characters')
    return value


# ---------------------------------------------------------------------------------------------------- read
@query('bbs.mid', role='admin', local_only=True, slow=True)
def _mid(core):
    """ the current message number of the box (MID/BID counter) """
    return int(_bbs(core).get_bid() or 0)


@query('bbs.partner_states', role='admin', local_only=True)
def _partner_states(core):
    """ {call: {state, mode, next_try, last_ok, last_err, queued_pn, queued_bl}} of the forward partners
        (memory only, never blocks); {} without a running BBS """
    get_bbs = getattr(core, 'get_bbs', None)
    bbs = get_bbs() if callable(get_bbs) else None
    if bbs is None:
        return {}
    return plain_out(bbs.get_partner_states() or {})


@query('bbs.passive_stats', role='admin', local_only=True)
def _passive_stats(core):
    """ the counters of the passive forward (rx_* taken, drop_* dropped): memory only, the counters have their own
        lock; only int values of rx_/drop_ keys, at most STATS_MAX_KEYS (R62b BBS-146) """
    from bbs.bbs_passive_fwd import PassiveForward
    out = {}
    for key, val in sorted((PassiveForward.stats() or {}).items()):
        if len(out) >= STATS_MAX_KEYS:
            break
        if isinstance(key, str) and key.startswith(('rx_', 'drop_')) and len(key) <= TEXT_MAX \
                and isinstance(val, int) and not isinstance(val, bool):
            out[key] = val
    return out


@query('bbs.import_state', role='admin', local_only=True, with_client=True)
def _import_state(core, client=None):
    """ the mail import folder and the last import. KOORDINATION>BBS-230: a remote admin reads it too, but never
    the absolute folder of the PoPT computer: 'folder' '***' (masked: nothing to open on the remote computer),
    'remote' True, the fixed folder relative to the PoPT directory in 'shown'. Unknown client or no client: remote (fail closed) """
    from bbs.bbs_mail_import import import_state
    from cfg.constant import CFG_bbs_import_path
    get_bbs = getattr(core, 'get_bbs', None)
    bbs = get_bbs() if callable(get_bbs) else None
    out = dict(bbs.import_state() if bbs is not None else import_state())
    if _remote_client(core, client):
        out.update(folder='***', shown=CFG_bbs_import_path, remote=True)
    return plain_out(out)


def _remote_client(core, client) -> bool:
    try:
        from core.ui_port import net_chan
        rec = net_chan.client_rec(core, client)
    except Exception:       # noqa: BLE001 - fail closed
        return True
    return rec is None or getattr(rec, 'origin', '') != 'local'


@query('bbs.suggestions', role='admin', local_only=True, slow=True)
def _suggestions(core):
    """ the partner suggestions (PRIO 58c): only a list, nothing is saved and no connection is made """
    return plain_out(list(_bbs(core).get_partner_suggestions() or ()))


@query('bbs.fwdneg_drafts', role='admin', local_only=True)
def _fwdneg_drafts(core):
    """ the finished FWDNEG negotiations waiting for the sysop (drafts, never stored as partners) """
    return plain_out(list(_bbs(core).get_fwdneg_drafts() or ()))


@query('bbs.fwdneg_status', role='admin', local_only=True)
def _fwdneg_status(core):
    """ PRIO 127 a F2 (bbs_netx.md 3.1): {running [{call, side, state, seconds}], results [{call, side, result,
        time}] (the last per call and side, at most 50), auth_tries {call: wrong accesses today}, transcripts
        [{call, side, result, time, lines}] (F6: the last 10 runs, NEG AUTH / CODE and the challenge masked)} """
    return plain_out(dict(_bbs(core).get_fwdneg_status() or {}))


# ---------------------------------------------------------------------------------------------------- write
def _errors(errors) -> list:
    out = []
    for err in errors or ():
        field, key, value = (tuple(err) + ('', '', ''))[:3]
        out.append([str(field), str(key), plain_out(value)])
    return out


def keep_redacted(cfg: dict, stored: dict = None) -> dict:
    """ From the net the window holds '***' where cfg.get gave the remote GUI a secret or an address (leaks.redact:
        sf_pw_type, axip_add, axip_no_addr_strict of the forward partners). The mark means: unchanged - the stored
        value at the same place, put back before the checks (else every remote save of a box with a partner was
        refused, R72).
        A mark without a stored value: ValueError (cfg_port.RedactedLeft). Local clients send what they mean """
    from core.ui_port.commands import current_origin
    if current_origin() != 'net':
        return cfg
    from core.ui_port.cfg_port import _keep_redacted
    if stored is None:
        from cfg.popt_config import POPT_CFG
        stored = POPT_CFG.get_BBS_cfg()
    return _keep_redacted(dict(cfg), dict(stored or {}), 'bbs_main')


def cfg_items(args, popt_cfg=None) -> list:
    """ [(area, old, new)] of bbs.cfg_apply(cfg) for net_admin.FACADE_ITEMS (R72): old the stored bbs_main, new the
        window's settings with '***' resolved as the command does from the net (keep_redacted) - so the cfg.set
        rules see the real change (a partner's axip_add: step-up and notice; sf_pw_type: step-up). A mark without
        a stored value stays: the command refuses it anyway. TypeError for a cfg the command refuses too """
    cfg = args.get('cfg') if isinstance(args, dict) else None
    if not isinstance(cfg, dict):
        raise TypeError('cfg: a dict')
    if popt_cfg is None:
        from cfg.popt_config import POPT_CFG as popt_cfg
    stored = popt_cfg.get_BBS_cfg()
    from core.ui_port.cfg_port import _keep_redacted
    try:
        new = _keep_redacted(dict(cfg), dict(stored or {}), 'bbs_main')
    except ValueError:      # RedactedLeft: nothing is written; the rest of the change is still looked at
        new = cfg
    return [('bbs_main', stored, new)]


@command('bbs.cfg_apply', role='admin', slow=True, local_only=True, result=True, key='',
         args={'cfg': dict})
def _cfg_apply(core, cfg):
    """ checks the BBS settings of the window and saves them (one save path, BS1b): {ok, errors, note} """
    if len(cfg) > CFG_MAX_KEYS:
        raise ValueError(f'cfg: at most {CFG_MAX_KEYS} keys')
    try:
        cfg = keep_redacted(cfg)
    except ValueError as ex:            # cfg_port.RedactedLeft: a mark without a stored value - nothing is written
        raise JobFailed(str(ex)) from None
    get_bbs = getattr(core, 'get_bbs', None)
    bbs = get_bbs() if callable(get_bbs) else None
    if bbs is not None:
        ok, errors, pending = bbs.apply_cfg(cfg)
        note = 'bbs_apply_pending' if ok and pending else ''
    else:
        from bbs import bbs_cfg_check
        ok, errors, _pending = bbs_cfg_check.apply_offline(cfg)
        note = 'bbs_apply_offline' if ok else ''
    return {'ok': bool(ok), 'errors': _errors(errors), 'note': note}


@command('bbs.mid_set', role='admin', slow=True, local_only=True, key='', args={'mid': int})
def _mid_set(core, mid):
    """ sets the message number of the box (the sysop confirmed it) """
    if not 0 <= mid <= MID_MAX:
        raise ValueError(f'mid: 0 - {MID_MAX}')
    _bbs(core).set_bid(mid)


@command('bbs.suggestion_state', role='admin', slow=True, local_only=True, result=True, key='subject',
         args={'kind': str, 'subject': str, 'state': str})
def _suggestion_state(core, kind, subject, state):
    """ a partner suggestion declined (quiet for 3 months) or accepted (after the window was saved): bool """
    if kind not in SUGGEST_KINDS:
        raise ValueError(f'kind: one of {SUGGEST_KINDS}')
    if state not in SUGGEST_STATES:
        raise ValueError(f'state: one of {SUGGEST_STATES}')
    return bool(_bbs(core).set_suggestion_state(kind, _text('subject', subject), state))


@command('bbs.fwdneg_drop', role='admin', local_only=True, result=True, args={'call': str})
def _fwdneg_drop(core, call):
    """ drops a FWDNEG draft (taken as partner and saved, or rejected): bool """
    return bool(_bbs(core).drop_fwdneg_draft(_call(call)))


@command('bbs.fwdneg_start', role='admin', slow=True, local_only=True, result=True,
         args={'call': str, 'kind': (str, 'AUTH'), 'code': (str, ''), 'port_id': (int, -1)})
def _fwdneg_start(core, call, kind, code, port_id):
    """ connects to call and negotiates the forward (AUTH: our S&F password, CODE: the other sysop's one-time
        code): [ok, text] """
    if kind not in FWDNEG_KINDS:
        raise ValueError(f'kind: one of {FWDNEG_KINDS}')
    if not -1 <= port_id <= 255:
        raise ValueError('port_id: -1 - 255')
    ok, text = (tuple(_bbs(core).fwdneg_start(_call(call), kind, _text('code', code, CODE_MAX), port_id) or ())
                + (False, ''))[:2]
    return [bool(ok), str(text or '')]


@command('bbs.fwdneg_code', role='admin', local_only=True, result=True, args={'call': str},
         secret_result=True)     # 421: a one-time code - never to the network (until secret_read)
def _fwdneg_code(core, call):
    """ a one-time code for the sysop of the other box ('' if none): only in the answer to this window """
    return str(_bbs(core).fwdneg_issue_code(_call(call)) or '')


# PRIO 158: reachability profile of a forward partner -> a call window suggestion (bbs/bbs_fwd_reach.py)
REACH_WAYS = ('', 'a', 'r', 'n')
REACH_KEY_MAX = 64


def _reach_key(key) -> str:
    key = str(key or '')
    if not 0 < len(key) <= REACH_KEY_MAX or not key.isascii() or not key.isprintable():
        raise ValueError(f'suggestion: 1-{REACH_KEY_MAX} printable characters')
    return key


THEMES_VALUE_MAX = 64 * 1024     # bytes of the bl_themes value of the dialog (SECURITY>BBS-101 SOLL 2)


@query('bbs.themes_preview', role='admin', local_only=True, args={'themes': (dict, {})})
def _themes_preview(core, themes):
    """ PRIO 163: the theme dialog - the assignment of an unsaved bl_themes value ({} = no themes) with the counts
        of the box (BBS.themes_preview). Read only: saving is bbs.cfg_apply. Too big a value: refused, not cut """
    import json
    try:
        size = len(json.dumps(themes, ensure_ascii=False).encode('utf-8'))
    except (TypeError, ValueError):
        raise JobFailed('bbs_err_themes_form')
    if size > THEMES_VALUE_MAX:
        raise JobFailed('bbs_err_themes_many')
    return _bbs(core).themes_preview(themes or None)


@query('bbs.themes_parse', role='admin', local_only=True, args={'text': str})
def _themes_parse(core, text):
    """ PRIO 163 step 2: the text of an FBB THEMES.SYS (read by the client on ITS computer) -> a bl_themes value for
        the dialog with hints (bbs_themes.themes_parse). Parses only: no path, nothing written; works with the BBS
        off too (pure) """
    from bbs.bbs_themes import themes_parse
    return themes_parse(text)


@query('bbs.reach_profile', role='admin', local_only=True, args={'call': str, 'way': (str, '')})
def _reach_profile(core, call, way):
    """ {call, way, grid {n, k} 7x24, hours, reached, since, suggestion, conn_window, adopted, probe}; {} unknown """
    if way not in REACH_WAYS:
        raise ValueError(f'way: one of {REACH_WAYS}')
    return plain_out(_bbs(core).reach_profile(_call(call), way))


@command('bbs.reach_apply', role='admin', slow=True, local_only=True, result=True, args={'call': str, 'suggestion': str})
def _reach_apply(core, call, suggestion):
    """ [ok, reason]: the current suggestion of call taken over as its call window, weekly probe on """
    ok, reason = _bbs(core).reach_apply(_call(call), _reach_key(suggestion))
    core.ui_events.publish('bbs_changed', what='partners')
    return [bool(ok), str(reason)]


@command('bbs.reach_decline', role='admin', local_only=True, result=True, args={'call': str, 'suggestion': str})
def _reach_decline(core, call, suggestion):
    """ bool: the current suggestion of call quiet for 91 days """
    return bool(_bbs(core).reach_decline(_call(call), _reach_key(suggestion)))


# B39 (bbs_forward.md 3.27): the fixed route of the message center
def _route_args(kind, value):
    from bbs import bbs_man_route
    if kind not in bbs_man_route.KINDS:
        raise ValueError('kind: call or bbs')
    if len(str(value or '')) > CALL_MAX:
        raise ValueError(f'value: at most {CALL_MAX} characters')


@query('bbs.man_routes', role='admin', local_only=True)
def _man_routes(core):
    """ [{kind 'call'|'bbs', value, partner, alt_path}]: the fixed routes (the call / BBS rules of the partners) """
    return plain_out(_bbs(core).man_routes())


@command('bbs.man_route_set', role='admin', slow=True, local_only=True, result=True, key='value',
         args={'kind': str, 'value': str, 'partner': str})
def _man_route_set(core, kind, value, partner):
    """ {ok, errors, moved_from}: the value only at this partner (out of the same list of the others), saved """
    from bbs.bbs_man_route import RouteError
    _route_args(kind, value)
    try:
        ok, errors, moved = _bbs(core).man_route_set(kind, value, _call(partner))
    except RouteError as ex:
        raise JobFailed(f'man_route: {ex}') from None
    return {'ok': ok, 'errors': _errors(errors), 'moved_from': list(moved)}


@command('bbs.man_route_del', role='admin', slow=True, local_only=True, result=True, key='value',
         args={'kind': str, 'value': str})
def _man_route_del(core, kind, value):
    """ {ok, errors, removed_from}: the value out of the call / BBS rules of every partner, saved """
    from bbs.bbs_man_route import RouteError
    _route_args(kind, value)
    try:
        ok, errors, removed = _bbs(core).man_route_del(kind, value)
    except RouteError as ex:
        raise JobFailed(f'man_route: {ex}') from None
    return {'ok': ok, 'errors': _errors(errors), 'removed_from': list(removed)}


# NETX (bbs_netx.md 3.2, 6.4; SECURITY>BBS-133): Q/C admin, local only; netx_set asks a step-up when a sharing
# switch goes on (net_admin.STEP_UP_IF), netx_send_now is SELF_CHECKED
@query('bbs.netx_state', role='admin', local_only=True)
def _netx_state(core):
    """ the NETX switches of the box and the partners, the send state and the reader / sender counts """
    return plain_out(_bbs(core).netx_state())


@command('bbs.netx_set', role='admin', slow=True, local_only=True, result=True, key='name',
         args={'call': str, 'name': str, 'value': object})
def _netx_set(core, call, name, value):
    """ {ok, errors}: one NETX switch (a partner key with call, a box key with call '') """
    call = _call(call) if call else ''
    try:
        ok, errors = _bbs(core).netx_set(call, str(name), value)
    except ValueError as ex:
        raise JobFailed(f'netx_set: {ex}') from None
    return {'ok': ok, 'errors': _errors(errors)}


@command('bbs.route_auto_undo', role='admin', slow=True, local_only=False, result=True, key='id', args={'id': int})
def _route_auto_undo(core, id):     # noqa: A002 - the name of the argument on the wire
    """ {ok, state, error}: one automatic change of NETX stage 2 undone (bbs_netx.md 3.6.2; C:admin:net,
        KOORDINATION>BBS-587 F3, audited as bbs_route_auto_undo) """
    if isinstance(id, bool) or not isinstance(id, int) or id <= 0:
        raise JobFailed('route_auto_undo: id')
    return plain_out(_bbs(core).route_auto_undo(id))


@command('bbs.netx_send_now', role='admin', slow=True, local_only=True, result=True, key='call',
         args={'call': str})
def _netx_send_now(core, call):
    """ int: the whole runs sent now to this PoPT partner (the kinds on, at most one a UTC day per kind) """
    return int(_bbs(core).netx_send_now(_call(call)))
