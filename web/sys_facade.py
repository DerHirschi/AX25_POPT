"""
Read facade of System-Web (SYS-Web stage A: read only).

The web layer never touches core objects itself: every section here reads the running core, copies fixed
fields into plain dicts/lists and returns them. An error in a section gives None ("not available") for that
section only - never partial data, never an exception into the request (B-0318: fail closed, one throttled
ERROR line per section and error class, no calls, addresses or text from the network in it).

Addresses are never shown in plain text: ban targets, event sources and the log tail go through
cfg.log_helpers.mask_host / core.notify.targets.mask_ips (same masks as in the logs of this station).

Nothing here writes. Actions (stage B) come only after DEV-Security, with their own route and audit.
"""
import hashlib
import hmac
import logging
import os
import platform
import re
import sys
import time
from datetime import datetime

from cfg.log_helpers import log_throttled, mask_host, safe_text
from cfg.logger_config import logger

LIST_MAX = 500              # rows of one list
EVENTS_MAX = 50             # security events / bans shown
BAN_REF_LEN = 16            # hex chars of a ban id / fp (B4)
UNBAN_SOURCE = 'auto'       # B4: only bans of this source can be lifted from the web (SECURITY>WEB-39)
LOG_LINES = 500             # lines of the log tail
LOG_TAIL_BYTES = 256 * 1024
LOG_LINE_MAX = 400
MH_HOUR = 3600
SECTIONS = ('overview', 'ports', 'conns', 'mh', 'accounts', 'security', 'rules', 'rights', 'log')
SECTION_ROLES = {'rights': 'admin'}         # least GUI role per section; the rest: every role (RECHTE>WEB-1 L-W1)
ROLE_RANK = {'viewer': 0, 'operator': 1, 'admin': 2}
# BBS sysop area (stage A, read): GET /api/bbs/<part>, data only from bbs/bbs_web_sysop.BbsSysopRead (DEV-BBS),
# roles from its ROLES table; it replaces the old section 'bbs' (WEB>BBS-13)
BBS_PARTS = ('overview', 'partners', 'queue', 'hold', 'mail', 'bulletin')
RIGHTS_FLAGS = ('remote_locked', 'remote_access_allowed', 'login_required_for_extended')
RIGHTS_CALL_FIELDS = ('rights', 'custom_no_login', 'custom_with_login', 'custom_all', 'blocked', 'prp_pw', 'tn_mode',
                      'tn_pw', 'gui_role', 'gui_pw')
RIGHTS_BOOL_FIELDS = ('custom_all', 'blocked', 'prp_pw', 'tn_pw', 'gui_pw')
RULE_ACTIONS_MAX = 10       # action types shown per rule
WAIT_CALL_RE = re.compile(r'[A-Z0-9]{1,6}(-[0-9]{1,2})?\Z')     # C3: a call of a login wait
WAIT_SERVICE_RE = re.compile(r'[a-z0-9_]{1,20}\Z')
RULE_PLAIN_ACTIONS = ('var', 'text_variant', 'dx_mode')     # C1: with the radio actions, operator may switch off
RULE_COMMAND_ROLES = ('admin', 'operator')     # see the RULE FIRE command of a CLI rule (decision Koordination 22.12.)


def _ts(value):
    """ datetime / epoch -> epoch seconds (int) or None """
    if isinstance(value, datetime):
        try:
            return int(value.timestamp())
        except (OverflowError, OSError, ValueError):
            return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return int(value)
    return None


def _num(value) -> int:
    return int(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else 0


def _txt(value, max_len: int = 40) -> str:
    return safe_text(value if value is not None else '', max_len)


def _call(value, max_len: int = 12) -> str:
    """ Call/address field: printable ASCII only, everything else '?' (BBS>WEB-10, as the webmail) """
    from web.text import addr_text
    return addr_text(value)[:max_len]


def _mask_ips(text: str) -> str:
    from core.notify.targets import mask_ips
    return mask_ips(text)


# SECURITY N4 (before stage B): the log view masks DNS names as well. A dotted name whose last label is letters;
# file names (server.py, popt.log) stay. Over-masking (a dotted Python name) is accepted: fail closed.
_HOST_RE = re.compile(r'(?<![\w/\\.-])((?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+([a-z][a-z-]{0,61}[a-z]))(?![\w-])',
                      re.IGNORECASE)
_FILE_EXT = frozenset(('py', 'pyc', 'txt', 'log', 'json', 'cfg', 'ini', 'conf', 'html', 'htm', 'js', 'css', 'md',
                       'pkl', 'db', 'sqlite', 'gz', 'zip', 'tar', 'xml', 'yml', 'yaml', 'pem', 'crt', 'key', 'so',
                       'sh', 'wav', 'mp3', 'ogg', 'png', 'jpg', 'gif', 'ico', 'svg', 'bak', 'tmp', 'csv', 'exe', 'dll'))
_SYSTEM_TEXTS = None


def _system_texts() -> tuple:
    """ Texts that tell about this computer: host name, kernel/platform, Python, paths (N4). Longest first. """
    global _SYSTEM_TEXTS
    if _SYSTEM_TEXTS is None:
        found = set()
        for get in (platform.platform, platform.release, platform.version, platform.node, os.getcwd,
                    lambda: os.path.expanduser('~'), lambda: sys.version.split()[0], lambda: sys.executable,
                    lambda: sys.prefix):
            try:
                text = str(get() or '').strip()
            except Exception:
                continue
            if len(text) >= 3 and text not in ('/', '/usr', '/root'):
                found.add(text)
        _SYSTEM_TEXTS = tuple(sorted(found, key=len, reverse=True))
    return _SYSTEM_TEXTS


def mask_log_line(text: str) -> str:
    """ One line of the log view: IPs and DNS names masked (mask_host), texts about this computer replaced (N4) """
    for known in _system_texts():
        text = text.replace(known, '…')
    text = _HOST_RE.sub(lambda m: m.group(0) if m.group(2).lower() in _FILE_EXT else mask_host(m.group(1)), text)
    return _mask_ips(text)


class SysFacade:
    """ popt_core: the running core (getters get_all_ports, get_all_connections, get_mh, get_security,
    get_stat_timer); accounts: web.auth.UserDBAccounts (list_accounts); log_path: callable -> path of the main
    log file. Everything injectable for tests. """

    def __init__(self, popt_core=None, accounts=None, log_path=None, port_cfg=None, clock=time.time, rule_api=None,
                 bbs_read=None, rights_source=None):
        self.core = popt_core
        self._bbs_read = bbs_read       # tests; else bbs.bbs_web_sysop.BbsSysopRead (DEV-BBS)
        self._rights_source = rights_source     # tests; else UserDB.rights_manager.rights_overview (DEV-Rechte)
        self._rule_api = rule_api       # tests; else automation.rule_api.RuleApi on core.get_automation
        self._acc_src = accounts
        self._ban_key = os.urandom(16)  # ban ids/fps: opaque to the page, not reversible to an address (B4)
        self._log_path = log_path or _main_log_path
        self._port_cfg = port_cfg or _port_cfg
        self._clock = clock

    # ------------------------------------------------------------------ helpers
    def _get(self, name):
        fn = getattr(self.core, name, None) if self.core is not None else None
        if not callable(fn):
            raise LookupError(name)
        return fn()

    @staticmethod
    def allowed(name: str, role: str) -> bool:
        """ May a session with GUI role role read the section? Unknown role: no section with a least role. """
        need = SECTION_ROLES.get(name)
        return need is None or ROLE_RANK.get(role, -1) >= ROLE_RANK[need]

    def sections_for(self, role: str) -> list:
        return [name for name in SECTIONS if self.allowed(name, role)]

    # ------------------------------------------------------------------ BBS sysop area (DEV-BBS read facade)
    def _bbs_reader(self):
        if self._bbs_read is None:
            from bbs.bbs_web_sysop import BbsSysopRead          # ImportError: the area is not available
            self._bbs_read = BbsSysopRead(lambda: self._get('get_bbs'))
        return self._bbs_read

    @staticmethod
    def bbs_role(part: str) -> str:
        """ least GUI role to read part, from the ROLES table of the facade; '' = unknown (400) """
        try:
            from bbs.bbs_web_sysop import ROLES
        except ImportError:
            return 'viewer'                                     # area not there: answers 'not available'
        role = ROLES.get((part, 'read'), '')
        return role if role in ROLE_RANK else ''

    def bbs(self, part: str, args: dict = None):
        """ One part of the BBS area as dict, or None (not available). args: checked by api_sys. """
        args = args or {}
        try:
            read = self._bbs_reader()
            if part == 'overview':
                return read.overview()
            if part == 'partners':
                return read.partners()
            if part == 'queue':
                return read.queue(args.get('partner', ''))
            if part == 'hold':
                return read.hold()
            if part == 'mail':
                return read.mail(args.get('typ', ''), args.get('before'), args.get('subject', ''),
                                 args.get('to_call', ''))
            if part == 'bulletin':
                return read.bulletin(args.get('mid'))
        except Exception as ex:
            log_throttled(logger, logging.ERROR, ('web_sys_bbs', part, ex.__class__.__name__),
                          f'Web sys: BBS {part} not available ({ex.__class__.__name__})')
        return None

    def bbs_hold_release(self, bids, by_call: str) -> list:
        """ Stage B2 (KOORDINATION R43, F3): release held mails through the hold facade of DEV-BBS (bbs/bbs_hold.py,
        the same way as BOX, GUI and node). The DB changes only mails still held and writes pms_hold_log (who, way
        WEB) in the same transaction. -> the BIDs really released. Errors are raised: the action gate answers 500
        and audits 'failed', never a half state reported as done. """
        from bbs.bbs_hold import ACT_RELEASE, VIA_WEB
        hold = self._get('get_bbs').get_hold()
        return list(hold.apply(list(bids), ACT_RELEASE, by_call, VIA_WEB) or [])

    def bbs_mail_trash(self, bids, by_call: str) -> list:
        """ Stage B3 (KOORDINATION R43, F2): incoming mails to the trash (flag DL, the row stays) through the trash
        facade of DEV-BBS (bbs/bbs_trash.py); the DB writes pms_hold_log (trash, who, way WEB). Never a final
        delete. -> the BIDs really moved. Errors are raised (gate: 500, audit 'failed'). """
        from bbs.bbs_trash import ACT_TRASH, VIA_WEB
        trash = self._get('get_bbs').get_mail_trash()
        return list(trash.apply(list(bids), ACT_TRASH, by_call, VIA_WEB) or [])

    def section(self, name: str, role: str = ''):
        """ One section as dict, or None if it is not available (logged, throttled). role: the GUI role of the
        session; only 'rules' uses it (no role given = the narrowest view). """
        if name not in SECTIONS:
            return None
        try:
            if name == 'rules':
                return self._rules(role)
            return getattr(self, '_' + name)()
        except Exception as ex:
            log_throttled(logger, logging.ERROR, ('web_sys', name, ex.__class__.__name__),
                          f'Web sys: section {name} not available ({ex.__class__.__name__})')
            return None

    # ------------------------------------------------------------------ sections
    def _ports(self):
        ports = self._get('get_all_ports') or {}
        mh = self._get('get_mh')        # method (CORE>WEB-3); the old name is a property on PoPTCore
        counters = mh.get_port_byte_counters() if mh is not None else {}
        rows = []
        for port_id in sorted(ports, key=lambda p: _num(p)):
            port = ports[port_id]
            cfg = self._port_cfg(port_id) or {}
            baud = _num(cfg.get('parm_baud', 1200)) or 1200
            rx, tx, rx_f, tx_f = (tuple(counters.get(port_id, ())) + (0, 0, 0, 0))[:4]
            conns = getattr(port, 'connections', None) or {}
            try:
                load = [round(float(v), 1) for v in mh.get_bandwidth(port_id, baud)][:60] if mh is not None else []
            except Exception:
                load = []           # no curve, the row stays
            rows.append({
                'id': _num(port_id),
                'name': _txt(getattr(port, 'portname', '') or cfg.get('parm_PortName', ''), 20),
                'type': _txt(getattr(port, 'port_typ', '') or cfg.get('parm_PortTyp', ''), 20),
                'running': bool(getattr(port, 'device_is_running', False)),
                'conns': len([c for c in list(conns.values()) if c is not None]),
                'rx': _num(rx), 'tx': _num(tx), 'rx_frames': _num(rx_f), 'tx_frames': _num(tx_f),
                'baud': baud,
                'load': list(reversed(load)),       # oldest first, 10 s buckets
            })
        return {'items': rows[:LIST_MAX]}

    def _conns(self):
        conns = self._get('get_all_connections') or {}
        now = self._clock()
        rows = []
        for ch in sorted(conns, key=lambda c: _num(c)):
            conn = conns[ch]
            if conn is None:
                continue
            start = _ts(getattr(conn, 'time_start', None))
            rows.append({
                'ch': _num(ch),
                'port': _num(getattr(conn, 'port_id', -1)),
                'own': _call(getattr(conn, 'my_call_str', '')),
                'peer': _call(getattr(conn, 'to_call_str', '')),
                'kind': 'link' if getattr(conn, 'is_link', False) else 'user',
                'since': start,
                'age': int(now - start) if start else None,
                'rx': _num(getattr(conn, 'rx_byte_count', 0)),
                'tx': _num(getattr(conn, 'tx_byte_count', 0)),
            })
        return {'items': rows[:LIST_MAX]}

    def _mh(self):
        mh = self._get('get_mh')        # method (CORE>WEB-3); the old name is a property on PoPTCore
        ports = self._get('get_all_ports') or {}
        rows = []
        for port_id in ports:
            for call, ent in list((mh.get_mh_db_by_port(port_id) or {}).items()):
                route = getattr(ent, 'route', None) or []
                rows.append({
                    'call': _call(getattr(ent, 'own_call', '') or call),
                    'port': _num(port_id),
                    'last': _ts(getattr(ent, 'last_seen', None)),
                    'packets': _num(getattr(ent, 'pac_n', 0)),
                    'via': _call(' '.join(str(r) for r in list(route)[:8]), 80),
                    'loc': _call(getattr(ent, 'locator', ''), 8),
                })
        rows.sort(key=lambda r: r['last'] or 0, reverse=True)
        return {'items': rows[:LIST_MAX], 'total': len(rows)}

    def _rights(self):
        """ Rights of this station, read only, admin (RECHTE>WEB-1 L-W1): UserDB.rights_manager.rights_overview
        (DEV-Rechte: never a password, hash or IP; pw fields are bool). Only the known fields pass. """
        source = self._rights_source
        if source is None:
            from UserDB.rights_manager import rights_overview as source
        raw = source() or {}
        if not isinstance(raw, dict):
            raise TypeError('rights overview')
        levels = []
        for lv in list(raw.get('levels') or [])[:LIST_MAX]:
            if isinstance(lv, dict):
                levels.append({'name': _txt(lv.get('name'), 20), 'no_login': _num(lv.get('no_login')),
                               'with_login': _num(lv.get('with_login')), 'all': lv.get('all') is True,
                               'protected': lv.get('protected') is True})
        calls = []
        raw_calls = [c for c in list(raw.get('calls') or []) if isinstance(c, dict)]
        for entry in raw_calls[:LIST_MAX]:
            row = {'call': _call(entry.get('call'))}
            for key in RIGHTS_CALL_FIELDS:
                value = entry.get(key)
                if key in RIGHTS_BOOL_FIELDS:
                    row[key] = value is True
                elif key in ('custom_no_login', 'custom_with_login'):
                    row[key] = _num(value)
                else:
                    row[key] = _txt(value, 20)
            calls.append(row)
        out = {key: raw.get(key) is True for key in RIGHTS_FLAGS}
        out.update({'default_level': _txt(raw.get('default_level'), 20), 'levels': levels,
                    'block_list': [_call(c) for c in list(raw.get('block_list') or [])[:LIST_MAX]],
                    'calls': calls, 'more': max(0, len(raw_calls) - LIST_MAX)})
        return out

    def _rules(self, role: str = ''):
        """ Automation rules, view only (PLAN-AUTOMATION>WEB-1 W1, stage A): what the planner list shows - name,
        on/off, imported, builtin, trigger and action types, radio, active, the short text and the rules the last
        load refused. Never action texts, targets or beacon keys: only list_rules() and describe() of rule_api,
        whose texts DEV-Plan-Automation keeps free of them (their test). """
        from automation.rule_api import describe, fingerprint
        hide = role not in RULE_COMMAND_ROLES      # viewer, or unknown: without the command of CLI rules

        def short(rule):
            if not hide:
                return describe(rule, 'de')
            try:
                return describe(rule, 'de', hide_command=True)
            except TypeError:       # rule_api before 3f93557f: no short text rather than the command
                return ''
        api = self._rules_api()
        refused = {}
        for r in list(api.rejected() or [])[:LIST_MAX]:
            if isinstance(r, dict):
                refused.setdefault(_txt(r.get('id'), 40), _txt(r.get('reason'), 120))
        rows = []
        for rule in list(api.list_rules() or [])[:LIST_MAX]:
            rid = _txt(rule.get('id'), 40)
            # PLAN-AUTOMATION>WEB-4: a stored rule the core refused carries the reason ('' = runs); an older
            # rule_api without the field: the reason from rejected() - a refused rule never shows as running
            why = rule.get('rejected') if 'rejected' in rule else refused.get(rid, '')
            full = api.get_rule(rule.get('id'))
            rows.append({
                'id': rid, 'name': _txt(rule.get('name'), 60),
                'enabled': rule.get('enabled') is True, 'imported': rule.get('imported') is True,
                'builtin': rule.get('builtin') is True, 'radio': rule.get('radio') is True,
                'active': rule.get('active') is True, 'trigger': _txt(rule.get('trigger'), 20),
                'actions': [_txt(a, 20) for a in list(rule.get('actions') or [])[:RULE_ACTIONS_MAX]],
                'text': _mask_ips(_txt(short(full), 120)),
                'rejected': _mask_ips(_txt(why or '', 120)),
                'fp': fingerprint(full) if self._rule_switchable(rule, rid) else None,     # C1: rule_off
                'guarded': rule_guarded(full),             # C1: only admin with sudo switches it off (WEB-41)
            })
        listed = {r['id'] for r in rows}
        rejected = [{'id': rid, 'reason': _mask_ips(why)} for rid, why in refused.items() if rid not in listed]
        return {'items': rows, 'rejected': rejected}

    def _rules_api(self):
        if self._rule_api is not None:
            return self._rule_api
        from automation.rule_api import RuleApi
        get_manager = getattr(self.core, 'get_automation', None) if self.core is not None else None
        if not callable(get_manager):
            raise LookupError('get_automation')
        return RuleApi(get_manager=get_manager)

    @staticmethod
    def _rule_switchable(rule, rid) -> bool:
        """ C1: an own rule that is on - a builtin one never (rule_api refuses it too); an id the page cannot send
        back whole (cut by _txt) gets no fp either """
        return (rule.get('enabled') is True and rule.get('builtin') is not True
                and isinstance(rule.get('id'), str) and rule.get('id') == rid and rid != '')

    def rule_fps(self):
        """ Stage C1: {id: (fp, guarded)} of the rules the web may switch off (as section 'rules' shows them);
        None if the automation is not there (the action gives 409, nothing happens) """
        try:
            from automation.rule_api import fingerprint
            api = self._rules_api()
            out = {}
            for rule in list(api.list_rules() or [])[:LIST_MAX]:
                rid = _txt(rule.get('id'), 40)
                if self._rule_switchable(rule, rid):
                    full = api.get_rule(rid)
                    out[rid] = (fingerprint(full), rule_guarded(full))
            return out
        except Exception as ex:
            log_throttled(logger, logging.ERROR, ('web_sys_rule_fps', ex.__class__.__name__),
                          f'Web sys: rules not available ({ex.__class__.__name__})')
            return None

    def rule_off(self, rule_id: str, fp: str, by_call: str) -> dict:
        """ Stage C1 (A7): switch one own rule off through rule_api (which checks fp again under its lock, stores,
        audits rule_set with who and reloads the manager). -> {'ok', 'reason'}; errors are raised (gate: 500). """
        res = self._rules_api().switch_off(rule_id, who='WEB ' + by_call, expect=fp)
        return {'ok': bool(res.get('ok')), 'reason': str(res.get('reason') or '')}

    def _has_gui_role(self, call) -> bool:
        """ C2 (SECURITY>WEB-42 MUSS 1): an account with a System-Web role is the same user DB entry as that
        sysop's login - never changed from the web. Not readable counts as set (fail closed). """
        try:
            accounts = self._acc_src
            if accounts is None:
                from web.auth import UserDBAccounts
                accounts = UserDBAccounts()
            acc = accounts.lookup(call)
            return acc is None or bool(getattr(acc, 'role', 'x'))
        except Exception:
            return True                                 # fail closed: no fp, the row cannot be chosen

    def account_fps(self):
        """ Stage C2: {call: (fp, state)} of the BBS web accounts as section 'accounts' shows them; None if the
        accounts are not there (the action gives 409, nothing happens) """
        try:
            return {_call(acc.get('call')): (account_fp(acc), _txt(acc.get('state'), 10))
                    for acc in self._accounts_list()[:LIST_MAX] if not self._has_gui_role(acc.get('call'))}
        except Exception as ex:
            log_throttled(logger, logging.ERROR, ('web_sys_acc_fps', ex.__class__.__name__),
                          f'Web sys: accounts not available ({ex.__class__.__name__})')
            return None

    @staticmethod
    def account_down(call: str, state: str, by_call: str) -> str:
        """ Stage C2 (A5, downwards only): a BBS web account to limited or off through the registrations of the
        running BBS web (web.register.get_active: 'off' ends the account's web sessions at once; audit
        web_sysop_state with by). Never the local module of the GUI tab (its test keeps web paths out). No PN,
        nothing on air. -> '' done, 'not_running' (BBS web off: nothing changed), 'refused' (Registrations said no).
        Errors are raised (gate: 500). """
        from web import register
        active = register.get_active()
        if active is None:
            return 'not_running'
        return '' if active.sysop_set_state(call, state, by='WEB ' + by_call) is True else 'refused'

    def _accounts_list(self) -> list:
        accounts = self._acc_src
        if accounts is None:
            from web.auth import UserDBAccounts
            accounts = UserDBAccounts()
        return accounts.list_accounts()

    def _accounts(self):
        rows = []
        for acc in self._accounts_list()[:LIST_MAX]:
            sysweb = self._has_gui_role(acc.get('call'))
            rows.append({'call': _call(acc.get('call')), 'state': _txt(acc.get('state'), 10),
                         'pw_set': _txt(acc.get('pw_set'), 20), 'blocked': bool(acc.get('blocked')),
                         'sysweb': sysweb, 'fp': None if sysweb else account_fp(acc)})   # C2: web_account_down
        return {'items': rows}

    def _security(self):
        sec = self._get('get_security')
        snap = sec.snapshot() if sec is not None else None
        if not isinstance(snap, dict) or not snap:
            raise LookupError('security snapshot')
        st = snap.get('status') or {}
        now = self._clock()
        bans = []
        for ban in list(snap.get('bans') or [])[:EVENTS_MAX]:
            until = ban.get('until')
            bid, fp = self._ban_ref(ban)
            bans.append({'target': mask_host(ban.get('key', '')), 'net': bool(ban.get('is_net')),
                         'since': _ts(ban.get('start')), 'until': _ts(until) if until else None,
                         'count': _num(ban.get('count')), 'reason': _txt(ban.get('reason'), 60),
                         'id': bid, 'fp': fp})
        events = []
        for ev in list(snap.get('events') or [])[-EVENTS_MAX:]:
            events.append({'t': _ts(ev.get('t')), 'service': _txt(ev.get('service'), 20),
                           'kind': _txt(ev.get('kind'), 30), 'source': mask_host(ev.get('ip', ''))})
        events.reverse()
        day = [h for h in list(snap.get('hours') or []) if _num(h.get('t')) > now - 86400]
        login_fail_24h = sum(_num(n) for h in day for k, n in (h.get('events') or {}).items()
                             if 'login_fail' in str(k))
        waits = []
        for w in list(snap.get('login_waits') or [])[:EVENTS_MAX]:
            if isinstance(w, dict):
                row = login_wait_row(w)
                row.update(fails=_num(w.get('fails')), left=_num(w.get('left')))
                waits.append(row)
        return {
            'waits': waits,                                             # C3: login_unlock
            'running': bool(st.get('running')), 'enabled': bool(st.get('enabled')),
            'bans': _num(st.get('bans', len(bans))), 'login_fail_24h': login_fail_24h,
            'login_waits': len(snap.get('login_waits') or []),
            'notices_open': _num(st.get('notices_open')),
            'items': bans, 'events': events,
        }

    def _ban_ref(self, ban) -> tuple:
        """ (id, fp) of one ban row, (None, None) unless the security system set it itself: id names the ban (address and start), fp also its end, reason and count -
        a ban extended or hit again meanwhile has a new fp. Keyed with a secret of this process: the page cannot
        learn the address from them (it only sees mask_host). """
        def mac(*parts):
            text = '\x1f'.join(str(one) for one in parts).encode('utf-8', 'replace')
            return hmac.new(self._ban_key, text, hashlib.sha256).hexdigest()[:BAN_REF_LEN]
        if ban.get('source') != UNBAN_SOURCE:
            return None, None           # a manual ban only at the device (SECURITY>WEB-39 MUSS 1, fail closed)
        key, start = ban.get('key', ''), ban.get('start')
        return mac('id', key, start), mac('fp', key, start, ban.get('until'), ban.get('reason'), ban.get('count'))

    def ban_rows(self):
        """ Stage B4: the bans the page shows (same EVENTS_MAX rows as section 'security') as
        {id: (fp, key)}; None if the security system is not there (the action gives 409, nothing happens). """
        try:
            sec = self._get('get_security')
            snap = sec.snapshot() if sec is not None else None
            if not isinstance(snap, dict):
                return None
            rows = {}
            for ban in list(snap.get('bans') or [])[:EVENTS_MAX]:
                key = ban.get('key', '')
                bid, fp = self._ban_ref(ban)
                if bid is not None and isinstance(key, str) and key:
                    rows[bid] = (fp, key)
            return rows
        except Exception as ex:
            log_throttled(logger, logging.ERROR, ('web_sys_bans', ex.__class__.__name__),
                          f'Web sys: bans not available ({ex.__class__.__name__})')
            return None

    def security_unban(self, key: str, by_call: str) -> bool:
        """ Stage B4 (A3): lift one ban through the security system (core.security.api.unban, which writes the
        audit 'sec_unban' with who). Errors are raised (gate: 500, audit 'failed'). """
        sec = self._get('get_security')
        return bool(sec.unban(key, source='web', who='WEB ' + by_call))

    def login_wait_fps(self):
        """ Stage C3: {(service, call): fp} of the login waits the page shows; None if the security system is not
        there (the action gives 409, nothing happens) """
        try:
            sec = self._get('get_security')
            snap = sec.snapshot() if sec is not None else None
            if not isinstance(snap, dict):
                return None
            out = {}
            for w in list(snap.get('login_waits') or [])[:EVENTS_MAX]:
                row = login_wait_row(w) if isinstance(w, dict) else None
                if row is not None and row['fp']:
                    out[(row['service'], row['call'])] = row['fp']
            return out
        except Exception as ex:
            log_throttled(logger, logging.ERROR, ('web_sys_waits', ex.__class__.__name__),
                          f'Web sys: login waits not available ({ex.__class__.__name__})')
            return None

    def login_unlock(self, service: str, call: str, by_call: str) -> bool:
        """ Stage C3: lift the login wait of a call through the security system (core.security.admin.login_unlock,
        which audits login_unlock with who; LoginGuard or a lock provider such as the BBS call lock). Errors are
        raised (gate: 500). """
        sec = self._get('get_security')
        return sec.admin.login_unlock(service, call, source='WEB ' + by_call) is True

    def _log(self):
        path = self._log_path()
        if not path:
            raise LookupError('log file')
        with open(path, 'rb') as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - LOG_TAIL_BYTES))
            raw = f.read(LOG_TAIL_BYTES)
        lines = raw.decode('utf-8', 'replace').splitlines()
        if size > LOG_TAIL_BYTES and lines:
            lines = lines[1:]           # first line is cut
        rows = []
        for line in lines[-LOG_LINES:]:
            level = ''
            for name in ('CRITICAL', 'ERROR', 'WARNING', 'INFO', 'DEBUG'):
                if f' {name} ' in line[:60]:
                    level = name
                    break
            rows.append({'level': level, 'text': mask_log_line(safe_text(line, LOG_LINE_MAX))})
        return {'items': rows}

    def _overview(self):
        from core.headless_status import collect_status
        st = collect_status(self.core)
        start = _ts(self._get('get_stat_timer'))
        now = self._clock()
        mh = self.section('mh')
        accounts = self.section('accounts')
        sec = self.section('security')
        bbs = self.bbs('overview')
        return {
            'uptime': int(now - start) if start else None,
            'ports_running': _num(st.get('ports_running')), 'ports': _num(st.get('ports')),
            'conns': _num(st.get('connections')), 'threads': _num(st.get('threads')),
            'rss_mb': st.get('rss_mb') if isinstance(st.get('rss_mb'), int) else None,
            'mh_1h': None if mh is None else len([r for r in mh['items'] if (r['last'] or 0) > now - MH_HOUR]),
            'accounts_waiting': None if accounts is None else
            len([a for a in accounts['items'] if a['state'] in ('pending', 'limited')]),
            'bans': None if sec is None else sec['bans'],
            'forward_waiting': None if not isinstance(bbs, dict) else _num(bbs.get('queue')),
            'forward_errors': None if not isinstance(bbs, dict) else _num(bbs.get('errors')),
            'events': [] if sec is None else sec['events'][:10],
        }


def rule_guarded(rule) -> bool:
    """ C1 (SECURITY>WEB-41 MUSS 1): a rule that is alarm or protection - a sysop message, an MQTT publish, a GPIO
    output - or has an action this list does not know (fail closed) is switched off only by admin with sudo.
    Radio actions, var, text_variant and dx_mode only lessen what the station does: operator. """
    from automation.rules import RADIO_ACTIONS
    plain = set(RADIO_ACTIONS) | set(RULE_PLAIN_ACTIONS)
    acts = rule.get('actions') if isinstance(rule, dict) else None
    if not isinstance(acts, list) or not acts:
        return True
    return not all(isinstance(a, dict) and a.get('type') in plain for a in acts)


def login_wait_row(w) -> dict:
    """ C3: one login wait as the page sees it. Only a call (letters, digits, '-') gets an fp: anything else in
    the call field - an address of a lock provider, say - is masked and cannot be chosen (fail closed). """
    service, call = _txt(w.get('service'), 20), str(w.get('call', ''))
    ok = bool(WAIT_CALL_RE.match(call)) and bool(WAIT_SERVICE_RE.match(service))
    fp = ''
    if ok:
        text = '\x1f'.join((service, call, str(w.get('fails', ''))))
        fp = hashlib.sha256(text.encode('utf-8', 'replace')).hexdigest()[:16]
    return {'service': service, 'call': call if ok else mask_host(call), 'fp': fp}


def account_fp(acc) -> str:
    """ C2: 16 hex chars over what the accounts row shows (call, state, password date, blocked): a row changed
    meanwhile is never switched blind. Nothing secret in it. """
    text = '\x1f'.join(str(acc.get(k, '')) for k in ('call', 'state', 'pw_set', 'blocked'))
    return hashlib.sha256(text.encode('utf-8', 'replace')).hexdigest()[:16]


def _main_log_path() -> str:
    from cfg.logger_config import main_log_handler
    return getattr(main_log_handler, 'baseFilename', '') or ''


def _port_cfg(port_id) -> dict:
    from cfg.popt_config import POPT_CFG
    return POPT_CFG.get_port_CFG_fm_id(port_id)
