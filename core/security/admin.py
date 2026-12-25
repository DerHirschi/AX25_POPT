"""
PoPT security: SecurityAdmin – the one place that changes the security config (GUI and CLI).

Config changes are validated (validate_security_cfg: out of range = error, no silent clamping),
applied to the engine at once and stored in POPT_CFG['security'] (user decision 1). Writing the
main config file is handed to a short background thread (pickle of the whole config must not
block the Tk thread, a port thread or the security worker).

Automatic protection list (user decision 3): addresses of configured partners
    * routing links with an AXIP address (POPT_CFG routing 'links': axip_ip)
    * UserDB entries with an AXIP address
are resolved (host names, e.g. dyndns) in a background thread every REFRESH_SEC and given to the
engine. The MCast member list is NOT used: it is filled from received frames, an attacker would
put himself on the protection list.
"""
import copy
import logging
import threading
import time

from cfg.log_helpers import log_throttled, mask_host
from cfg.logger_config import logger
from core.security.bans import norm_ip, norm_target
from core.security.config import normalize_security_cfg, validate_security_cfg, parse_net
from core.security import port_allow as _port_allow
from core.security.incoming import MODE_ALLOW as INCOMING_ALLOW, MODES as INCOMING_MODES
from core.security.incoming import norm_mode as norm_incoming_mode
from core.security.port_allow import entry_problem, getNew_port_allow_entry, norm_entry, NO_ALLOW_TYPES
from core.security.rules import RULE_DEFS, MODES, rule_keys

REFRESH_SEC = 600
AUDIT_CHANGES = 12          # changed config paths written per audit record (C1), the rest is counted


def who_parts(who: str):
    """ 'GUI' -> ('gui', ''), 'CLI MD8TES' -> ('cli', 'MD8TES'), '' -> ('api', ''). The first word names
        where the action came from (audit 'service'), the rest is the call of the person. """
    head, _sep, rest = str(who or '').strip().partition(' ')
    return (head.lower()[:16] or 'api'), rest.strip()[:12]


def _flat(value, path='', out=None):
    """ {'rules': {'flood': {'mode': 'ban'}}} -> {'rules.flood.mode': 'ban'}; lists stay whole. """
    out = {} if out is None else out
    if isinstance(value, dict) and value:
        for key, val in value.items():
            _flat(val, f'{path}.{key}' if path else str(key), out)
    else:
        out[path] = value
    return out


def cfg_changes(old: dict, new: dict) -> list:
    """ ['path: old -> new', ...] of a config change (sorted by path). """
    a, b = _flat(old or {}), _flat(new or {})
    return [f'{path}: {a.get(path, "-")!s} -> {b.get(path, "-")!s}' for path in sorted(set(a) | set(b))
            if a.get(path) != b.get(path)]


class SecurityAdmin:
    def __init__(self, engine, cfg_get=None, cfg_set=None, cfg_save=None, partner_sources=None,
                 resolver=None):
        """ cfg_get() / cfg_set(dict) / cfg_save(): POPT_CFG access (None in tests);
        partner_sources(): [(host, note)]; resolver(host) -> ip or '' (blocking, background only). """
        self._engine = engine
        self._cfg_get = cfg_get
        self._cfg_set = cfg_set
        self._cfg_save = cfg_save
        self._partner_sources = partner_sources
        self._resolver = resolver
        self._last_ip = {}               # partner host -> last resolved address (kept over a DNS outage)
        self._lock = threading.Lock()
        self._refresh_thread = None
        self._last_refresh = 0.0
        self.partners = []          # last resolved [{'net', 'note'}]

    # ------------------------------------------------------------------ config
    def get_cfg(self) -> dict:
        return copy.deepcopy(self._engine.cfg)

    # ------------------------------------------------------------------ audit (C1)
    def _audit(self, action: str, who: str = '', **detail):
        """ Every change by a person goes to the audit channel (A5): where from, who, what. """
        origin, call = who_parts(who)
        self._engine.audit(origin, action, call=call, **detail)

    def set_cfg(self, cfg: dict, save: bool = True, who: str = '', action: str = 'sec_cfg', **detail) -> list:
        """ Apply a complete config. Returns errors [(path, msg)]; nothing changes if there are any.
            who: 'GUI', 'CLI <call>', 'PRP <call>' ... - written with the changed paths to the audit. """
        errors = validate_security_cfg(cfg)
        if errors:
            return errors
        with self._lock:
            changes = self._apply_locked(cfg)
        self._after_cfg(changes, save, who, action, detail)
        return []

    def update_cfg(self, change, save: bool = True, who: str = '', action: str = 'sec_cfg', **detail) -> tuple:
        """ R63 C (RECHTE>KOORDINATION-85): read, change and apply in one step under the lock, so a change made
            meanwhile (CLI, another window) is never lost between reading and writing. change(current copy) ->
            (cfg, extra); cfg is checked like set_cfg. Returns (errors, extra); nothing changes on errors. """
        with self._lock:
            cfg, extra = change(copy.deepcopy(self._engine.cfg))
            errors = validate_security_cfg(cfg)
            if errors:
                return errors, extra
            changes = self._apply_locked(cfg)
        self._after_cfg(changes, save, who, action, detail)
        return [], extra

    def _apply_locked(self, cfg: dict) -> list:
        """ under self._lock: normalize, apply to the engine and the stored mirror; the changed paths """
        old = self._engine.cfg
        new = normalize_security_cfg(cfg)
        changes = cfg_changes(old, new)
        self._engine.apply_cfg(new)
        if self._cfg_set is not None:
            self._cfg_set(copy.deepcopy(new))
        return changes

    def _after_cfg(self, changes: list, save: bool, who: str, action: str, detail: dict):
        if changes:
            lines = {f'c{i + 1}': text for i, text in enumerate(changes[:AUDIT_CHANGES])}
            if len(changes) > AUDIT_CHANGES:
                lines['more'] = len(changes) - AUDIT_CHANGES
            self._audit(action, who, changed=len(changes), **detail, **lines)
        if save:
            self._save_async()

    def reload_stored(self, who: str = '', action: str = 'sec_cfg_reload', **detail) -> list:
        """ R43 (config import): take the stored section security (POPT_CFG, written by someone else) into the
            running engine - never write it back (a stale engine copy would overwrite the import). Errors
            [(path, msg)]: unreadable or invalid -> the engine keeps its config. Changes go to the audit. """
        if self._cfg_get is None:
            return [('security', 'no stored config')]
        try:
            cfg = self._cfg_get()
        except Exception as ex:
            logger.error(f'Security: stored config not readable, engine keeps its config: {ex!r}')
            return [('security', 'not readable')]
        errors = validate_security_cfg(cfg) if isinstance(cfg, dict) else [('security', 'no table')]
        if errors:
            return errors
        with self._lock:
            old = self._engine.cfg
            new = normalize_security_cfg(cfg)
            changes = cfg_changes(old, new)
            self._engine.apply_cfg(new)
        if changes:
            lines = {f'c{i + 1}': text for i, text in enumerate(changes[:AUDIT_CHANGES])}
            if len(changes) > AUDIT_CHANGES:
                lines['more'] = len(changes) - AUDIT_CHANGES
            self._audit(action, who, changed=len(changes), **detail, **lines)
        return []

    def update(self, save: bool = True, who: str = '', **changes) -> list:
        cfg = self.get_cfg()
        cfg.update(changes)
        return self.set_cfg(cfg, save=save, who=who)

    def set_rule(self, rule_id: str, mode=None, count=None, window=None, pps=None, pps_window=None,
                 save: bool = True, service: str = '', who: str = '') -> list:
        """ Values of a rule; with `service` the own values of that service (A3, created if missing). """
        if rule_id not in RULE_DEFS:
            return [(f'rules.{rule_id}', 'unknown rule')]
        if mode is not None and mode not in MODES:
            return [(f'rules.{rule_id}.mode', f'one of {MODES}')]
        cfg = self.get_cfg()
        ent = cfg['rules'][rule_id]
        if service:
            ent = ent.setdefault('per_service', {}).setdefault(str(service), {})
        for key, value in (('mode', mode), ('count', count), ('window', window), ('pps', pps),
                           ('pps_window', pps_window)):
            if value is not None:
                if key in ('pps', 'pps_window') and key not in rule_keys(rule_id):
                    return [(f'rules.{rule_id}.{key}', 'not a parameter of this rule')]
                ent[key] = value
        return self.set_cfg(cfg, save=save, who=who, action='sec_rule', rule=rule_id, svc=service)

    def drop_rule_service(self, rule_id: str, service: str, save: bool = True, who: str = '') -> bool:
        """ The service uses the values of the rule again. False: it had no own values. """
        cfg = self.get_cfg()
        per = (cfg['rules'].get(rule_id) or {}).get('per_service') or {}
        if service not in per:
            return False
        del per[service]
        return not self.set_cfg(cfg, save=save, who=who, action='sec_rule', rule=rule_id, svc=service)

    def protect_add(self, net: str, note: str = '', save: bool = True, who: str = '') -> list:
        if parse_net(net) is None:
            return [('protect', f'invalid network {net!r}')]
        cfg = self.get_cfg()
        key = str(parse_net(net))
        cfg['protect'] = [e for e in cfg['protect'] if e['net'] != key] + [{'net': key, 'note': note}]
        return self.set_cfg(cfg, save=save, who=who, action='sec_protect')

    def protect_remove(self, net: str, save: bool = True, who: str = '') -> bool:
        cfg = self.get_cfg()
        net_obj = parse_net(net)
        key = str(net_obj) if net_obj is not None else str(net)
        new = [e for e in cfg['protect'] if e['net'] != key]
        if len(new) == len(cfg['protect']):
            return False
        cfg['protect'] = new
        return not self.set_cfg(cfg, save=save, who=who, action='sec_protect')

    def set_whitelist(self, service: str, enabled: bool, nets=None, save: bool = True, who: str = '') -> list:
        cfg = self.get_cfg()
        ent = cfg['whitelist'].get(service, {'enabled': False, 'nets': []})
        ent['enabled'] = bool(enabled)
        if nets is not None:
            ent['nets'] = [n if isinstance(n, dict) else {'net': n, 'note': ''} for n in nets]
        cfg['whitelist'][service] = ent
        return self.set_cfg(cfg, save=save, who=who, action='sec_whitelist', svc=service)

    def set_incoming_mode(self, mode, save: bool = True, who: str = '') -> list:
        """ R43: the global mode for incoming connects of all ports ('allow' | 'ignore' | 'reject', incoming.py).
            Errors [(path, msg)], nothing changes then. Closing (ignore/reject) is saved at once, before the call
            returns: a closed station must not come back open after a crash (Security: withdrawals synchronous);
            opening is saved in the background like every other setting. The ports follow through the applier
            of the API (SecurityAPI.set_incoming_mode). """
        if mode not in INCOMING_MODES:
            return [('incoming_mode', f'one of {INCOMING_MODES}')]
        cfg = self.get_cfg()
        old = norm_incoming_mode(cfg.get('incoming_mode'))
        cfg['incoming_mode'] = mode
        closing = mode != INCOMING_ALLOW
        errors = self.set_cfg(cfg, save=save and not closing, who=who, action='sec_incoming_mode',
                              old=old, new=mode)
        if errors or not (save and closing) or self._cfg_save is None:
            return errors
        try:
            self._cfg_save()
        except Exception as ex:
            logger.error(f'Security: saving the incoming mode {mode} failed, it holds until the next start: {ex!r}')
            return [('incoming_mode', 'not saved')]
        return []

    def port_allow_set(self, port_id, save: bool = True, who: str = '', **fields) -> list:
        """ R39: settings of the allow list of one port (on, action, calls, stations, digi, netrom; each optional).
            Returns errors [(path, msg)]; nothing changes if there are any. """
        cfg = self.get_cfg()
        key = str(port_id)
        ent = dict(cfg['port_allow'].get(key) or getNew_port_allow_entry())
        unknown = set(fields) - set(ent)
        if unknown:
            return [(f'port_allow.{key}', f'unknown settings {sorted(unknown)}')]
        if fields.get('on') is True:
            # a Telnet port has its own login and never asks the list, a port id without a port has nothing to
            # protect: switching it on there would only show a protection that is not there (TestBBS point 8)
            try:
                typ = _port_allow.port_type(port_id)
            except Exception as ex:
                logger.error(f'Security: allow list port {key}: port type not readable ({ex!r}), not switched on')
                return [(f'port_allow.{key}', 'port type not readable')]
            if not typ:
                # like BPQ (VALIDCALLS belongs to a port block): no list that protects nothing (TestBBS r39b)
                return [(f'port_allow.{key}', 'no such port')]
            if typ in NO_ALLOW_TYPES:
                return [(f'port_allow.{key}', f'no allow list on a {typ} port (own login)')]
        ent.update(fields)
        cfg['port_allow'][key] = ent
        return self.set_cfg(cfg, save=save, who=who, action='sec_port_allow', port=key)

    def port_allow_add(self, port_id, call, save: bool = True, who: str = '') -> list:
        problem = entry_problem(call)
        if problem:
            return [('call', problem)]
        ent = self.get_cfg()['port_allow'].get(str(port_id)) or getNew_port_allow_entry()
        entry = norm_entry(call)
        if entry in ent['calls']:
            return []
        return self.port_allow_set(port_id, save=save, who=who, calls=ent['calls'] + [entry])

    def port_allow_remove(self, port_id, call, save: bool = True, who: str = '') -> bool:
        ent = self.get_cfg()['port_allow'].get(str(port_id))
        entry = norm_entry(call)
        if not ent or entry not in ent['calls']:
            return False
        return not self.port_allow_set(port_id, save=save, who=who,
                                       calls=[c for c in ent['calls'] if c != entry])

    def own_call_known(self, call, path: str = '', hours: float = 0, note: str = '', save: bool = True,
                       who: str = '') -> list:
        """ O2 one-click 'known device' (A8): call [+ path, '' = every path] [for hours, 0 = for good]. The open
            own call notices it covers are done. Returns errors [(path, msg)]. """
        from core.security.own_calls import split_call, call_str, KNOWN_MAX
        parsed = split_call(call)
        if parsed is None:
            return [('call', 'not a call')]
        call = call_str(*parsed)
        path = str(path or '')[:80]
        try:
            hours = float(hours or 0)
        except (TypeError, ValueError):
            return [('hours', 'not a number')]
        if hours < 0:
            return [('hours', 'negative')]
        cfg = self.get_cfg()
        guard = dict(cfg['own_call_guard'])
        known = [k for k in guard.get('known', []) if not (k['call'] == call and k['path'] == path)]
        if len(known) >= KNOWN_MAX:
            return [('known', f'at most {KNOWN_MAX} entries')]
        until = self._engine._clock() + hours * 3600 if hours else 0.0
        known.append({'call': call, 'path': path, 'until': until, 'note': str(note or '')[:80]})
        guard['known'] = known
        cfg['own_call_guard'] = guard
        errors = self.set_cfg(cfg, save=save, who=who, action='sec_own_call_known', own_call=call, path=path or '*',
                              hours=hours)
        if not errors:
            prefix = f'own_call|{call}|' + (path if path else '')
            ids = [n['id'] for n in self._engine.notices.list(states=('open', 'seen'), limit=500)
                   if n.get('area') == 'own_call' and (n.get('key') == prefix if path else
                                                       str(n.get('key', '')).startswith(prefix))]
            if ids:
                self._engine.notices.set_state(ids, 'done', who=who)
        return errors

    def own_call_known_remove(self, call, path: str = '', save: bool = True, who: str = '') -> bool:
        from core.security.own_calls import split_call, call_str
        parsed = split_call(call)
        if parsed is None:
            return False
        call, path = call_str(*parsed), str(path or '')[:80]
        cfg = self.get_cfg()
        guard = dict(cfg['own_call_guard'])
        known = [k for k in guard.get('known', []) if not (k['call'] == call and k['path'] == path)]
        if len(known) == len(guard.get('known', [])):
            return False
        guard['known'] = known
        cfg['own_call_guard'] = guard
        return not self.set_cfg(cfg, save=save, who=who, action='sec_own_call_known_del', own_call=call,
                                path=path or '*')

    def _save_async(self):
        if self._cfg_save is None:
            return

        def _run():
            try:
                self._cfg_save()
            except Exception as ex:
                logger.error(f'Security: saving the config failed: {ex}')

        threading.Thread(target=_run, name='PoPT-SecurityCfgSave', daemon=True).start()

    # ------------------------------------------------------------------ bans (delegated, with checks)
    def ban(self, target, duration=None, reason='', note='', source='manual', force: bool = False, who: str = ''):
        """ Manual ban. A protected address needs force=True (GUI asks, CLI needs '!').
        Returns (ban_dict | None, error_text). """
        key, net = norm_target(target)
        if not key:
            return None, 'invalid address'
        if not force:
            if net is None and self._engine.is_protected(key):
                return None, f'{key} is protected (routing partner, UserDB AXIP, LAN or manual)'
            if net is not None:
                hits = self._engine.protect.overlaps(net)
                if hits:
                    more = f' (+{len(hits) - 3})' if len(hits) > 3 else ''
                    return None, f'{key} contains protected addresses: {", ".join(hits[:3])}{more}'
        ban = self._engine.ban(key, duration, reason=reason, source=source, note=note)
        if ban is not None:
            self._audit('sec_ban', who or note, target=key, until=ban.get('until', 0), reason=reason,
                        forced=bool(force))
        return ban, ''

    def unban(self, target, source='manual', who: str = '') -> bool:
        done = self._engine.unban(target, source=source)
        if done:
            self._audit('sec_unban', who, target=str(target))
        return done

    def login_unlock(self, service: str, call: str, source: str = 'manual') -> bool:
        """ Lift the login wait of a call (sysop). False: the call had no failed logins.
            source: who did it ('GUI', 'CLI <call>'); the waiting call goes to the detail. """
        done = self._engine.unlock_login(service, call)    # LoginGuard or a lock provider (BBS call lock)
        if done:
            self._audit('login_unlock', source, svc=service, target=str(call)[:12], source=source)
        return done

    def fix_hint(self, kind: str, who: str = '', obj: str = '') -> bool:
        """ One-click fix of a setup hint (C3; the GUI asks first). Runs the check again after it. obj: the object
            of the hint (its notice key 'setup|<kind>|<obj>'; mail_key_mode: the mail service) """
        from core.security import setup_check
        done = setup_check.fix(self._engine, self, kind, who, obj)
        if done:
            self._engine.run_checks()
        return done

    def run_checks(self) -> int:
        """ Setup check now (GUI button, tests). Returns the number of hints. """
        return self._engine.run_checks()

    def notice_state(self, ids, state: str, who: str = '') -> list:
        """ Acknowledge notices (C2): 'seen', 'done' or 'open' again. Audited. Returns changed ids. """
        done = self._engine.notices.set_state(list(ids), state, who)
        if done:
            self._audit(f'notice_{state}', who, ids=','.join(str(i) for i in done[:40]), n=len(done))
        return done

    def reset_history(self, target, who: str = '') -> bool:
        done = self._engine.bans.reset_history(target)
        if done:
            self._audit('sec_reset_history', who, target=str(target))
        return done

    def set_ban_note(self, target, note: str, who: str = '') -> bool:
        done = self._engine.bans.set_note(target, note)
        if done:
            self._audit('sec_ban_note', who, target=str(target), note=note)
        return done

    def block_call(self, call, state=1, ports='all', duration=None, reason='', source='manual', note='',
                   who: str = ''):
        done = self._engine.block_call(call, state, ports, duration, reason, source, note)
        if done:
            self._audit('sec_call_block', who or note, target=str(call)[:12], state=state,
                        ports=','.join(str(p) for p in done), duration=duration or 0, reason=reason)
        return done

    def unblock_call(self, call, ports='all', source='manual', who: str = ''):
        done = self._engine.unblock_call(call, ports, source)
        if done:
            self._audit('sec_call_unblock', who, target=str(call)[:12], ports=','.join(str(p) for p in done))
        return done

    # ------------------------------------------------------------------ auto protection list
    def refresh_partners(self, force: bool = False):
        """ Start the background resolve of partner addresses (at most every REFRESH_SEC). """
        if self._partner_sources is None:
            return
        if not force and time.time() - self._last_refresh < REFRESH_SEC:
            return
        if self._refresh_thread is not None and self._refresh_thread.is_alive():
            return
        self._last_refresh = time.time()
        self._refresh_thread = threading.Thread(target=self._refresh, name='PoPT-SecurityPartners', daemon=True)
        self._refresh_thread.start()

    def _refresh(self):
        try:
            sources = list(self._partner_sources() or [])
        except Exception as ex:
            logger.error(f'Security: partner sources: {ex}')
            return
        entries, seen, last_ip = [], set(), {}
        for host, note in sources:
            host = str(host or '').strip()
            if not host:
                continue
            ip = norm_ip(host)
            if not ip and self._resolver is not None:
                try:
                    ip = norm_ip(self._resolver(host) or '')
                except Exception:
                    ip = ''
                if ip:
                    last_ip[host] = ip
                elif host in self._last_ip:
                    # DNS outage: keep the last known address, the partner stays protected (CLEANUP>SECURITY-5)
                    ip = self._last_ip[host]
                    last_ip[host] = ip
                    log_throttled(logger, logging.WARNING, ('sec_partner_dns', mask_host(host)),
                                  f'Security: partner {mask_host(host)} not resolved, keeping its last address')
            if ip and ip not in seen:
                seen.add(ip)
                entries.append({'net': ip, 'note': f'{note} ({host})' if host != ip else note})
        self._last_ip = last_ip          # only hosts that are still sources (bounded)
        changed = entries != getattr(self, 'partners', None)
        self.partners = entries
        self._engine.set_auto_protect(entries)
        # every 10 min: INFO only when the list changed (LOGS S5)
        (logger.info if changed else logger.debug)(f'Security: protection list: {len(entries)} known partners')


def partner_sources_from_popt(popt_cfg, user_db):
    """ Factory: partner_sources() for the running PoPT (routing links + UserDB AXIP entries). """
    def _sources():
        ret = []
        try:
            for link in popt_cfg.get_routing_cfg().get('links', []) or []:
                if link.get('axip_ip'):
                    ret.append((link['axip_ip'], f"link {link.get('call', '')}"))
        except Exception as ex:
            logger.debug(f'Security: routing links: {ex}')
        try:
            for call, ent in list(getattr(user_db, 'db', {}).items()):
                axip = getattr(ent, 'AXIP', ('', 0)) or ('', 0)
                if axip and axip[0]:
                    ret.append((axip[0], f'UserDB {call}'))
        except Exception as ex:
            logger.debug(f'Security: UserDB AXIP: {ex}')
        return ret
    return _sources
