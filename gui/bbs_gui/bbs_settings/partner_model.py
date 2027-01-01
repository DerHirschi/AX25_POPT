"""
BBS settings, tab "Partner" (BS3): Tk-free model of pms_cfg['fwd_bbs_cfg'] for the partner list and its editor.

Fields of the form are str/bool only. Errors come as [(f'{CALL}.{field}', string_tab_key, value)].
The rules are in bbs/bbs_cfg_check.py (check_partner); here only the form, the list and the partner actions.

- partner_calls(pms_cfg)                       -> sorted partner calls (the old 'NOCALL' placeholder is dropped)
- list_rows(pms_cfg, states)                   -> rows for the list (call, port, mode, state from get_partner_states)
- form_from_cfg(pms_cfg, call)                 -> form of one partner
- collect(pms_cfg, call, form, ports=None, own_calls=(), has_bbs_pw=None) -> (new_cfg, errors)
- warnings(pms_cfg, call, ports, own_calls, has_bbs_pw) -> warnings that don't block saving
- field_states(form, ports)                    -> {field: bool enabled} (which fields the editor greys out)
- axip_suggestion(call, userdb_axip, mh_entries, own_calls) -> AXIP address to offer for an empty host (R48)
- via_without(text, calls)                     -> the Via text without the given calls ('repair', R48 F2)
- new_partner / copy_partner / rename_partner / delete_partner -> (new_cfg, error_key or '')
- suggestion_rows(sugs)                        -> rows for the 'Suggest partners' list (PRIO 58c, see below)
- fwdneg_rows(drafts) / partner_from_draft(pms_cfg, draft) -> FWDNEG drafts (PRIO 58e, see below)

collect copies the config and changes only the fields of the editor: the routing lists (BS4 routing_model), the
schedule, the connect script and keys unknown to this version stay as they are. No password ever passes here:
has_bbs_pw(call) only answers whether the user DB holds one.
"""
import re
import copy
import ipaddress
from datetime import datetime

import bbs.bbs_cfg_check as chk             # pure (IMPORT_PURE, R62)
from bbs.bbs_cfg_compat import factory_new_partner     # pure (no imports)
from cfg.default_config import getNew_BBS_FWD_cfg

PLACEHOLDER = 'NOCALL'
TEXT_FIELDS = ('dest_call', 'regio', 'via_calls', 'axip_host', 'axip_port', 't_o_dead_conn', 't_o_next_conn',
               't_o_script')
CHOICE_FIELDS = ('port_id', 'fwd_mode', 'sf_pw_type')
# pn_fwd_alter_path: the one routing switch the old Forward tab showed (MULTICAST>BBS-5); the lists come with BS4
BOOL_FIELDS = ('reverseFWD', 'noConnect', 'fwd_only_queue', 'bin_mode', 't_o_increment', 'fwd_in_l4', 'fwd_on_beacon',
               'pn_fwd_alter_path', 'fwd_via_node',
               'axip_no_addr_strict', 'fwd_node_port')
# keys newer than the stored entries: an entry without one keeps its form when the value is the default
NEW_DEFAULTS = {'t_o_script': chk.SCRIPT_STEP_DEFAULT, 'fwd_node_port': False, 'fwd_only_queue': False}
# C9 (KOORDINATION>BBS-244/247): the dead-connection timeout per state group, one small field each ('' = t_o_dead_conn)
STATE_FIELDS = tuple(f't_o_state.{k}' for k in chk.STATE_TIMEOUT_KEYS)
FIELDS = TEXT_FIELDS + CHOICE_FIELDS + BOOL_FIELDS + STATE_FIELDS
# not copied to a new partner: set by the running BBS for one partner only
NOT_COPIED = chk.RUNTIME_PARTNER_FIELDS


def _partners(pms_cfg: dict) -> dict:
    return (pms_cfg or {}).get('fwd_bbs_cfg') or {}


def _key(call) -> str:
    return str(call or '').strip().upper().split('-')[0]


def partner_calls(pms_cfg: dict) -> list:
    return sorted(c for c, p in _partners(pms_cfg).items() if c != PLACEHOLDER and isinstance(p, dict))


def list_rows(pms_cfg: dict, states: dict = None) -> list:
    """ states: BBS.get_partner_states() -> {call: dict(state, next_try, last_err, ...)}; missing = 'off' unknown """
    rows = []
    for call in partner_calls(pms_cfg):
        pcfg = _partners(pms_cfg)[call]
        st = (states or {}).get(call) or {}
        rows.append(dict(call=call, port_id=pcfg.get('port_id'), fwd_mode=str(pcfg.get('fwd_mode', 'AUTO')),
                         state=st.get('state', ''), next_try=st.get('next_try'), last_err=st.get('last_err', '')))
    return rows


def form_from_cfg(pms_cfg: dict, call: str) -> dict:
    entry = dict(getNew_BBS_FWD_cfg())
    entry.update(_partners(pms_cfg).get(_key(call)) or {})
    addr = list(entry.get('axip_add') or ('', 0)) + ['', 0]
    form = dict(
        dest_call=str(entry.get('dest_call', '') or '') if entry.get('dest_call') != PLACEHOLDER else _key(call),
        regio=str(entry.get('regio', '') or ''),
        via_calls=' '.join(str(v) for v in (entry.get('via_calls') or [])),
        axip_host=str(addr[0] or ''),
        axip_port=str(addr[1] or '') if addr[1] else '',
        t_o_dead_conn=str(entry.get('t_o_dead_conn', 5)),
        t_o_next_conn=str(entry.get('t_o_next_conn', 5)),
        t_o_script=str(entry.get('t_o_script', chk.SCRIPT_STEP_DEFAULT)),     # KOORDINATION>BBS-84
        port_id=str(entry.get('port_id', 0)),
        fwd_mode=str(entry.get('fwd_mode', 'AUTO')).upper(),
        sf_pw_type=str(entry.get('sf_pw_type', 'OFF')).upper(),
    )
    form.update({k: bool(entry.get(k, False)) for k in BOOL_FIELDS})
    per_state = entry.get('t_o_state') if isinstance(entry.get('t_o_state'), dict) else {}
    for key in chk.STATE_TIMEOUT_KEYS:
        value = per_state.get(key)
        form[f't_o_state.{key}'] = str(value) if value not in (None, '', 0, '0') else ''
    return form


def _int(text):
    try:
        return int(str(text).strip())
    except (TypeError, ValueError):
        return None


def _entry_from_form(old: dict, form: dict) -> tuple:
    """ -> (entry, field errors that check_partner can't see because the text is no number) """
    entry = copy.deepcopy(old)
    errors = []
    if 'dest_call' in form:
        entry['dest_call'] = str(form['dest_call'] or '').strip().upper()
    if 'regio' in form:
        regio = str(form['regio'] or '').strip().upper()
        if regio:
            regio, err = chk.check_regio(regio)
            if err:
                errors.append(('regio', err, regio))
        entry['regio'] = regio
    if 'via_calls' in form:
        entry['via_calls'] = [v.upper() for v in str(form['via_calls'] or '').replace(',', ' ').split()]
    if 'axip_host' in form or 'axip_port' in form:
        old_addr = list(entry.get('axip_add') or ('', 0)) + ['', 0]
        host = str(form.get('axip_host', old_addr[0]) or '').strip()
        raw_port = str(form.get('axip_port', old_addr[1]) or '').strip()
        port = _int(raw_port) if raw_port else 0
        if port is None:
            errors.append(('axip_add', 'bbs_err_number', raw_port))
            port = 0
        entry['axip_add'] = (host, port)
    for key in ('t_o_dead_conn', 't_o_next_conn', 't_o_script'):
        if key in form:
            value = _int(form[key])
            if value is None:
                errors.append((key, 'bbs_err_number', form[key]))
            elif key in NEW_DEFAULTS and key not in entry and value == NEW_DEFAULTS[key]:
                pass                # an old entry without the key keeps its form (the default is read with it)
            else:
                entry[key] = value
    if any(f in form for f in STATE_FIELDS):
        per_state = dict(entry.get('t_o_state') or {}) if isinstance(entry.get('t_o_state'), dict) else {}
        for key in chk.STATE_TIMEOUT_KEYS:
            field = f't_o_state.{key}'
            if field not in form:
                continue
            text = str(form[field] or '').strip()
            value = _int(text) if text else 0
            if value is None:
                errors.append((field, 'bbs_err_number', form[field]))
            elif value:
                per_state[key] = value
            else:
                per_state.pop(key, None)        # empty or 0: the timeout above
        if per_state or 't_o_state' in entry:
            entry['t_o_state'] = per_state
    if 'port_id' in form:
        value = _int(form['port_id'])
        if value is None:
            errors.append(('port_id', 'bbs_err_number', form['port_id']))
        else:
            entry['port_id'] = value
    for key in ('fwd_mode', 'sf_pw_type'):
        if key in form:
            entry[key] = str(form[key] or '').strip().upper()
    for key in BOOL_FIELDS:
        if key in form:
            if key in NEW_DEFAULTS and key not in entry and bool(form[key]) == NEW_DEFAULTS[key]:
                continue
            entry[key] = bool(form[key])
    return entry, errors


def collect(pms_cfg: dict, call: str, form: dict, ports: dict = None, own_calls=(), has_bbs_pw=None) -> tuple:
    """ -> (new_cfg, errors). ports: {port_id: port type} (bbs_cfg_check.port_types); None skips the port checks
        that need it. new_cfg is a deep copy; only this partner changes. """
    key = _key(call)
    new = copy.deepcopy(pms_cfg or {})
    partners = new.setdefault('fwd_bbs_cfg', {})
    partners.pop(PLACEHOLDER, None)
    old = dict(getNew_BBS_FWD_cfg())
    old.update(partners.get(key) or {})
    entry, errors = _entry_from_form(old, form or {})
    failed = {f for f, _k, _v in errors}
    if ports is None:
        ports = {entry.get('port_id'): ''}
    rule_errors, _warn = chk.check_partner(key, entry, ports, own_calls, has_bbs_pw)
    errors += [e for e in rule_errors if e[0] not in failed]
    partners[key] = entry
    return new, [(f'{key}.{field}', err, value) for field, err, value in errors]


def warnings(pms_cfg: dict, call: str, ports: dict = None, own_calls=(), has_bbs_pw=None, own_ports=None) -> list:
    """ warnings of one partner (never block saving). own_ports: chk.own_axip_ports(popt_cfg), then an AXIP address
        on this computer with our own AXIP port is named as a loop (R48), else only as 'this computer' """
    key = _key(call)
    entry = _partners(pms_cfg).get(key) or {}
    if ports is None:
        ports = {entry.get('port_id'): ''}
    return [(f'{key}.{field}', err, value)
            for field, err, value in chk.check_partner(key, entry, ports, own_calls, has_bbs_pw, own_ports)[1]]


STALE_OPEN = ('via_calls', 'axip_host', 'axip_port', 'bin_mode')


def _has_value(value) -> bool:
    if isinstance(value, bool):
        return value
    return bool(str(value or '').strip()) and str(value).strip() != '0'


def field_states(form: dict, ports: dict = None) -> dict:
    """ {field: enabled}. W0RLI -> no bin_mode; not an AXIP port -> no AXIP address; noConnect -> no schedule and
        no connect script. via_calls stays open with noConnect (R48, user): a stale Via must be deletable.
        fwd_via_node -> no via_calls, no AXIP address (the connect script stays).
        axip_no_addr_strict (N148) only while the AXIP address is open and empty.
        H48-GUI-1 (Testwache): a field that still holds a value stays open until it is empty - an old Via or AXIP
        address must be deletable (help fwdnode cases 3/4), else its warning stays and it is saved unseen. """
    form = form or {}
    states = {f: True for f in FIELDS}
    if str(form.get('fwd_mode', 'AUTO')).upper() == 'W0RLI':
        states['bin_mode'] = False
    port = _int(form.get('port_id'))
    is_axip = str((ports or {}).get(port, '')).upper() in chk.AXIP_PORT_TYPES
    # fwd_via_node (BBS-74c): the own node makes the connect and finds the way - no Via, no AXIP address
    via_node = bool(form.get('fwd_via_node'))
    states['axip_host'] = states['axip_port'] = is_axip and not via_node
    states['via_calls'] = not via_node
    # R50 (BBS-84): the port goes to the own node only when the own node makes the connect
    states['fwd_node_port'] = via_node
    for key in STALE_OPEN:
        if not states[key] and _has_value(form.get(key)):
            states[key] = True
    # N148: only an AXIP partner without address is checked by its password; with an address it means nothing.
    # Also over the own node (fwd_via_node): the runtime takes such a partner without address, the switch is the
    # sysop's only lock there (H48F-BBS-1)
    states['axip_no_addr_strict'] = is_axip and not str(form.get('axip_host') or '').strip()
    no_conn = bool(form.get('noConnect'))
    states['schedule'] = not no_conn
    states['conn_script'] = not no_conn
    states['t_o_script'] = not no_conn          # the wait of a script step: no connect, no script (R50)
    states['fwd_only_queue'] = not no_conn or bool(form.get('fwd_only_queue'))     # B38: no call, no trigger
    return states


def no_addr_open(form: dict, states: dict) -> bool:
    """ N148: an AXIP partner without address is taken without password (factory setting) - the switch
        axip_no_addr_strict is usable and off: the editor marks it (no line, no block) """
    return bool(states.get('axip_no_addr_strict')) and not form.get('axip_no_addr_strict')


# ------------------------------------------------------------------------------------- R48 AXIP suggestion
# An incoming AXIP partner is checked by its host (bbs_fwd_partner.why_not_partner), so the editor offers one when
# the host is empty: first the user DB, then MH of the partner's port. Never offered: loopback / unspecified
# addresses (old MH entries of local tests) and MH entries heard over a digipeater (their address is the last
# hop's, e.g. a way over the own node call), and entries of an own call.
def usable_axip_host(host) -> bool:
    host = str(host or '').strip()
    if not host or chk.is_loopback(host) or host.lower() == 'localhost.localdomain':
        return False
    try:
        ip = ipaddress.ip_address(host.strip('[]'))
    except ValueError:
        return True                     # a host name: the BBS resolves it
    return not (ip.is_loopback or ip.is_unspecified)


def _axip_pair(axip) -> tuple:
    if not isinstance(axip, (list, tuple)) or not axip:
        return '', 0
    host = str(axip[0] or '').strip()
    port = _int(axip[1]) if len(axip) > 1 else 0
    return host, port if port and 0 < port < 65536 else 0


def _seen(ent) -> float:
    value = getattr(ent, 'last_seen', None)
    if isinstance(value, datetime):
        try:
            return value.timestamp()
        except (OverflowError, OSError, ValueError):
            return 0.0
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def axip_suggestion(call: str, userdb_axip=None, mh_entries=(), own_calls=()) -> dict:
    """ -> dict(host, port, source='userdb'|'mh', when=last heard (MH) or None), {} if there is none.
        mh_entries: MyHeard entries of the partner's port (any SSID of the call). """
    key = _key(call)
    own = {_key(c) for c in own_calls or () if c}
    if not key or key in own:
        return {}
    host, port = _axip_pair(userdb_axip)
    if usable_axip_host(host):
        return dict(host=host, port=port, source='userdb', when=None)
    best = None
    for ent in list(mh_entries or ()):
        if _key(getattr(ent, 'own_call', '')) != key or list(getattr(ent, 'route', None) or ()):
            continue
        host, port = _axip_pair(getattr(ent, 'axip_add', None))
        if not usable_axip_host(host):
            continue
        if best is None or _seen(ent) > _seen(best[0]):
            best = (ent, host, port)
    if best is None:
        return {}
    return dict(host=best[1], port=best[2], source='mh', when=getattr(best[0], 'last_seen', None))


def via_without(text, calls) -> str:
    """ R48 F2 'repair': the Via text without exactly the given calls (the own calls the warning names, value of
        bbs_warn_via_own); order and the other calls stay """
    drop = {str(c or '').strip().upper() for c in calls or ()}
    return ' '.join(v for v in str(text or '').replace(',', ' ').split() if v.upper() not in drop)


def new_partner(pms_cfg: dict, call: str) -> tuple:
    """ -> (new_cfg, error key or ''). Defaults of getNew_BBS_FWD_cfg, fwd_mode AUTO. """
    key = _key(call)
    _c, err = chk.check_call(key)
    if err:
        return copy.deepcopy(pms_cfg or {}), err
    if key in _partners(pms_cfg):
        return copy.deepcopy(pms_cfg or {}), 'bbs_err_partner_exists'
    new = copy.deepcopy(pms_cfg or {})
    partners = new.setdefault('fwd_bbs_cfg', {})
    partners.pop(PLACEHOLDER, None)
    entry = dict(getNew_BBS_FWD_cfg())
    for field in NOT_COPIED:
        entry.pop(field, None)
    entry.update(dest_call=key, fwd_mode='AUTO')
    factory_new_partner(entry)          # K1 (bbs_forward.md 3.23): a new partner gets the new keys written
    partners[key] = entry
    return new, ''


def copy_partner(pms_cfg: dict, src: str, call: str) -> tuple:
    """ Everything but dest_call and the runtime flags (l4_hint_sent); conn_script and schedule are copied. """
    src, key = _key(src), _key(call)
    if src not in _partners(pms_cfg):
        return copy.deepcopy(pms_cfg or {}), 'bbs_err_partner_unknown'
    new, err = new_partner(pms_cfg, key)
    if err:
        return new, err
    entry = copy.deepcopy(_partners(pms_cfg)[src])
    for field in NOT_COPIED:
        entry.pop(field, None)
    entry['dest_call'] = key
    new['fwd_bbs_cfg'][key] = entry
    return new, ''


def rename_partner(pms_cfg: dict, old: str, call: str) -> tuple:
    """ copy + delete; the runtime flags stay with the old call and go with it """
    new, err = copy_partner(pms_cfg, old, call)
    if err:
        return new, err
    return delete_partner(new, old)


def delete_partner(pms_cfg: dict, call: str) -> tuple:
    """ The BBS applies it after a running forward (apply_cfg -> pending); asking first is the editor's job. """
    key = _key(call)
    new = copy.deepcopy(pms_cfg or {})
    partners = new.get('fwd_bbs_cfg') or {}
    if key not in partners:
        return new, 'bbs_err_partner_unknown'
    del partners[key]
    return new, ''


# ---------------------------------------------------------------------------------------------- 58c suggestions
# BBS.get_partner_suggestions() (DB queries: call it from a worker, not the Tk thread) -> suggestion_rows -> list.
# Actions: 'accept' only for a direct partner: new_partner() pre-fills the editor, saving stays the sysop's click;
# BBS.set_suggestion_state(kind, subject, 'accepted') only after that save (MULTICAST>BBS-11). 'decline' ->
# set_suggestion_state(..., 'declined') (quiet for 3 months). 'later' changes nothing.
SUGGEST_ACTIONS = {'direct': ('accept', 'decline', 'later'), 'second': ('decline', 'later'),
                   'partner_bad': ('decline', 'later')}
_HOW = {'netrom': 'NET/ROM', 'mh': 'MH', 'beacon': 'MAIL', 'axip': 'AXIP', 'passive': 'FWD'}


def suggestion_rows(sugs) -> list:
    """ -> [dict(kind, subject, kind_key, info_key, info_args, actions)]; unknown kinds are left out """
    rows = []
    for h in sugs or ():
        kind, subject = str(h.get('kind', '')), str(h.get('subject', ''))
        if kind not in SUGGEST_ACTIONS or not subject:
            continue
        if kind == 'direct':
            med = h.get('med_s')
            how = _HOW.get(h.get('how', ''), str(h.get('how', '')))
            args = (h.get('n', 0), h.get('days', 0), round(100 * float(h.get('share') or 0)), h.get('hops', '-'),
                    h.get('via', ''))
            if med is None:         # no transit time known: a text without the median (MULTICAST>BBS-12)
                info_key, args = 'bbs_suggest_info_direct_nomed', args + (how,)
            else:
                info_key, args = 'bbs_suggest_info_direct', args + (int(med) // 60, how)
        elif kind == 'second':
            info_key, args = 'bbs_suggest_info_second', (h.get('n', 0), h.get('via', ''))
        else:
            reasons = set(h.get('reasons') or ())
            dup = (h.get('dup', 0), h.get('offers', 0))
            conn = (h.get('conn_err', 0), h.get('connects', 0))
            if reasons >= {'dup', 'conn'}:
                info_key, args = 'bbs_suggest_info_bad_both', dup + conn
            elif 'conn' in reasons:
                info_key, args = 'bbs_suggest_info_bad_conn', conn
            else:
                info_key, args = 'bbs_suggest_info_bad_dup', dup
        rows.append(dict(kind=kind, subject=subject, kind_key=f'bbs_suggest_kind_{kind}', info_key=info_key,
                         info_args=args, actions=SUGGEST_ACTIONS[kind]))
    return rows


# ------------------------------------------------------------------------------------------------ 58e FWDNEG
# BBS.get_fwdneg_drafts() -> fwdneg_rows -> list in the partner tab. 'take' -> partner_from_draft() pre-fills the
# editor (a new partner, or the existing one with the agreed fields); saving stays the sysop's click
# (doc/protokolle/bbs_fwdneg.md 3.3, 6.2), then BBS.drop_fwdneg_draft(call). 'reject' -> drop_fwdneg_draft only.
# The agreement never sets paths or routing lists that bypass the R: path check (6.5): PATH and the time window
# are shown, not taken.
FWDNEG_ACTIONS = ('take', 'reject')


def fwdneg_rows(drafts) -> list:
    """ -> [dict(call, side, time, info_key, info_args, path, window, actions)], newest first; bad drafts left out """
    rows = []
    for d in drafts or ():
        if not isinstance(d, dict):
            continue
        call = _key(d.get('call'))
        if not call or chk.check_call(call)[1]:
            continue
        yes = ('+', '-')
        args = (yes[0] if d.get('pn') else yes[1], yes[0] if d.get('bl') else yes[1],
                ','.join(d.get('bin') or ()) or '-', ','.join(d.get('dist_out') or ()).upper() or '*',
                ','.join(d.get('topic_out') or ()).upper() or '*', str(d.get('haddr') or '-'))
        rows.append(dict(call=call, side=str(d.get('side', '')), time=float(d.get('time') or 0),
                         info_key='bbs_fwdneg_info', info_args=args, path=list(d.get('path') or ()),
                         window=str(d.get('window') or ''), actions=FWDNEG_ACTIONS))
    return sorted(rows, key=lambda r: -r['time'])


def _regio_of(haddr: str, call: str) -> str:
    """ 'MD2BBS.#AB.DEU.EU' -> '#AB.DEU.EU' (only for the partner's own call), '' if it does not check """
    parts = str(haddr or '').strip().upper().split('.', 1)
    if len(parts) != 2 or _key(parts[0]) != call:
        return ''
    regio = parts[1]
    return regio if not chk.check_regio(regio)[1] else ''


def partner_from_draft(pms_cfg: dict, draft: dict) -> tuple:
    """ -> (new_cfg, error key or ''): the editor pre-filled from a FWDNEG draft, nothing saved. A new partner gets
        the defaults of new_partner; an existing one keeps everything but the agreed fields: pn_fwd, bl_fwd,
        bl_dist_out, bl_top_out, bin_mode, and regio only while it is empty. """
    call = _key((draft or {}).get('call'))
    if call in _partners(pms_cfg):
        new, err = copy.deepcopy(pms_cfg or {}), ''
    else:
        new, err = new_partner(pms_cfg, call)
    if err:
        return new, err
    entry = new['fwd_bbs_cfg'][call]
    entry['pn_fwd'] = bool(draft.get('pn'))
    entry['bl_fwd'] = bool(draft.get('bl'))
    entry['bl_dist_out'] = [str(x).upper() for x in draft.get('dist_out') or ()]
    entry['bl_top_out'] = [str(x).upper() for x in draft.get('topic_out') or ()]
    entry['bin_mode'] = 'B' in (draft.get('bin') or ())
    if not entry.get('regio'):
        entry['regio'] = _regio_of(draft.get('haddr'), call)
    _loc_from_draft(entry, draft, known=call in _partners(pms_cfg))
    return new, ''


LOC_SRC_FWDNEG = 'FWDNEG'
_LOC_RE = re.compile(r'^[A-R]{2}[0-9]{2}[A-X]{2}\Z')     # = bbs_fwdneg._LOC_RE (S2: gui/ imports no bbs module)


def _loc_from_draft(entry: dict, draft: dict, known: bool):
    """ T4 (bbs_netx.md 3.11.4, SECURITY>BBS-117 SOLL 3): the partner's NEG LOC goes into 'loc' with source
        FWDNEG - only for a partner configured before, never over a locator the sysop set (source not FWDNEG) """
    loc = str(draft.get('loc') or '').strip().upper()
    loc = loc if _LOC_RE.match(loc) else ''
    if not loc or not known:
        return
    if entry.get('loc') and entry.get('loc_src', '') != LOC_SRC_FWDNEG:
        return
    entry['loc'], entry['loc_src'] = loc, LOC_SRC_FWDNEG
