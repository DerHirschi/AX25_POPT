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
import threading
import time

from cfg.logger_config import logger
from core.security.bans import norm_ip, norm_target
from core.security.config import normalize_security_cfg, validate_security_cfg, parse_net
from core.security.rules import RULE_DEFS, MODES, rule_keys

REFRESH_SEC = 600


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
        self._lock = threading.Lock()
        self._refresh_thread = None
        self._last_refresh = 0.0
        self.partners = []          # last resolved [{'net', 'note'}]

    # ------------------------------------------------------------------ config
    def get_cfg(self) -> dict:
        return copy.deepcopy(self._engine.cfg)

    def set_cfg(self, cfg: dict, save: bool = True) -> list:
        """ Apply a complete config. Returns errors [(path, msg)]; nothing changes if there are any. """
        errors = validate_security_cfg(cfg)
        if errors:
            return errors
        with self._lock:
            new = normalize_security_cfg(cfg)
            self._engine.apply_cfg(new)
            if self._cfg_set is not None:
                self._cfg_set(copy.deepcopy(new))
        if save:
            self._save_async()
        return []

    def update(self, save: bool = True, **changes) -> list:
        cfg = self.get_cfg()
        cfg.update(changes)
        return self.set_cfg(cfg, save=save)

    def set_rule(self, rule_id: str, mode=None, count=None, window=None, pps=None, pps_window=None,
                 save: bool = True, service: str = '') -> list:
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
        return self.set_cfg(cfg, save=save)

    def drop_rule_service(self, rule_id: str, service: str, save: bool = True) -> bool:
        """ The service uses the values of the rule again. False: it had no own values. """
        cfg = self.get_cfg()
        per = (cfg['rules'].get(rule_id) or {}).get('per_service') or {}
        if service not in per:
            return False
        del per[service]
        return not self.set_cfg(cfg, save=save)

    def protect_add(self, net: str, note: str = '', save: bool = True) -> list:
        if parse_net(net) is None:
            return [('protect', f'invalid network {net!r}')]
        cfg = self.get_cfg()
        key = str(parse_net(net))
        cfg['protect'] = [e for e in cfg['protect'] if e['net'] != key] + [{'net': key, 'note': note}]
        return self.set_cfg(cfg, save=save)

    def protect_remove(self, net: str, save: bool = True) -> bool:
        cfg = self.get_cfg()
        net_obj = parse_net(net)
        key = str(net_obj) if net_obj is not None else str(net)
        new = [e for e in cfg['protect'] if e['net'] != key]
        if len(new) == len(cfg['protect']):
            return False
        cfg['protect'] = new
        return not self.set_cfg(cfg, save=save)

    def set_whitelist(self, service: str, enabled: bool, nets=None, save: bool = True) -> list:
        cfg = self.get_cfg()
        ent = cfg['whitelist'].get(service, {'enabled': False, 'nets': []})
        ent['enabled'] = bool(enabled)
        if nets is not None:
            ent['nets'] = [n if isinstance(n, dict) else {'net': n, 'note': ''} for n in nets]
        cfg['whitelist'][service] = ent
        return self.set_cfg(cfg, save=save)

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
    def ban(self, target, duration=None, reason='', note='', source='manual', force: bool = False):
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
        return self._engine.ban(key, duration, reason=reason, source=source, note=note), ''

    def unban(self, target, source='manual') -> bool:
        return self._engine.unban(target, source=source)

    def login_unlock(self, service: str, call: str, source: str = 'manual') -> bool:
        """ Lift the login wait of a call (sysop). False: the call had no failed logins. """
        done = self._engine.logins.unlock(service, call)
        if done:
            self._engine.audit(service, 'login_unlock', call=call, source=source)
        return done

    def reset_history(self, target) -> bool:
        return self._engine.bans.reset_history(target)

    def set_ban_note(self, target, note: str) -> bool:
        return self._engine.bans.set_note(target, note)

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
        entries, seen = [], set()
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
            if ip and ip not in seen:
                seen.add(ip)
                entries.append({'net': ip, 'note': f'{note} ({host})' if host != ip else note})
        self.partners = entries
        self._engine.set_auto_protect(entries)
        logger.info(f'Security: protection list: {len(entries)} known partners')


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
