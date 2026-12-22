"""
PoPT security: setup check (Security Center C3) - weak points of the own setup as notices.

Runs in the security worker once an hour (and on demand: admin.run_checks). Tk-free, no file writes. Each
check returns hints: dict(check, obj, text, text_key, args, severity, ref). A hint becomes a notice in the
area 'setup' with the key 'setup|<check>|<obj>', so it is counted, not doubled. A hint that is no longer
found is closed as done (by 'setup check') - the sysop sees it went away by itself.

Other areas add their own checks: sec.register_check(name, fnc) with fnc() -> [hint dict]; they run in the
worker thread, must be quick and must not raise (they are caught and counted).
Hints never carry secrets; hosts are shown as they are (sysop window only), never passwords or keys.
"""
import os
import stat

from core.security.config import proxy_net_wide

PERMANENT_OLD_DAYS = 180
OPEN_ADDRESSES = ('0.0.0.0', '::', '')
WHITELIST_SERVICES = ('tnc_emu', 'pipe')        # TCP services that only local programs should reach


def hint(check: str, obj: str, text: str, text_key: str = '', severity: str = 'warn', ref: str = '', **args) -> dict:
    return {'check': check, 'obj': str(obj), 'text': text, 'text_key': text_key or f'sec_hint_{check}',
            'args': args, 'severity': severity, 'ref': ref}


def check_enabled(engine, now) -> list:
    if engine.cfg.get('enabled', True):
        return []
    return [hint('off', '', 'The security system is switched off: no bans, no notices of rules.', severity='alarm',
                 ref='rule:enabled')]


def check_warn_rules_with_alerts(engine, now) -> list:
    """ A rule only warns, but it fired in the last 24 h. """
    fired = {}
    for alert in list(engine._alerts):
        if alert.get('t', 0) >= now - 86400 and alert.get('mode') == 'warn':
            fired[alert.get('rule')] = fired.get(alert.get('rule'), 0) + 1
    return [hint('warn_rule', rule, f'Rule {rule} only warns, but fired {n}x in 24 h.', severity='info',
                 ref=f'rule:{rule}', rule=rule, n=n) for rule, n in sorted(fired.items())]


def check_open_services(engine, now) -> list:
    """ TNC-EMU or Pipe server on all addresses without a whitelist: reachable from the net. """
    out = []
    whitelist = engine.cfg.get('whitelist') or {}
    for (service, port_id), info in list(engine._services.items()):
        if service not in WHITELIST_SERVICES or info.get('proto') != 'tcp':
            continue
        local = info.get('local') or ('', 0)
        host = str(local[0]) if isinstance(local, (tuple, list)) and local else ''
        if host not in OPEN_ADDRESSES:
            continue
        if (whitelist.get(service) or {}).get('enabled'):
            continue
        port = local[1] if isinstance(local, (tuple, list)) and len(local) > 1 else ''
        out.append(hint('open_service', f'{service}:{port_id}',
                        f'{service} (port {port_id}) listens on all addresses (TCP {port}) without whitelist.',
                        ref=f'service:{service}', service=service, port_id=port_id, tcp=port))
    return out


def check_proxies(engine, now) -> list:
    out = []
    for service, nets in sorted((engine.cfg.get('trusted_proxies') or {}).items()):
        for ent in nets or []:
            net = ent.get('net') if isinstance(ent, dict) else str(ent)
            if net and proxy_net_wide(net):
                out.append(hint('wide_proxy', f'{service}:{net}',
                                f'Reverse proxy entry {net} of {service} is wide: every address in it is trusted.',
                                ref='rule:trusted_proxies', service=service, net=net))
    return out


def check_protect_empty(engine, now) -> list:
    if len(engine.protect) or engine.cfg.get('protect'):
        return []
    return [hint('protect_empty', '', 'The protection list is empty: partners and the own LAN can be banned.',
                 ref='rule:protect')]


def check_old_permanent(engine, now) -> list:
    limit = now - PERMANENT_OLD_DAYS * 86400
    old = [b for b in engine.bans.list() if not b.get('until') and 0 < b.get('start', now) < limit]
    if not old:
        return []
    return [hint('old_permanent', '', f'{len(old)} permanent bans are older than {PERMANENT_OLD_DAYS} days.',
                 severity='info', ref=f"ip:{old[0].get('key', '')}", n=len(old), days=PERMANENT_OLD_DAYS)]


def check_f2b(engine, now) -> list:
    if not engine.cfg.get('f2b_log'):
        return []
    path = getattr(engine.f2b, '_path', '')
    if path and os.path.isdir(os.path.dirname(path) or '.') and os.access(os.path.dirname(path) or '.', os.W_OK):
        return []
    return [hint('f2b', '', 'fail2ban log is switched on, but its folder cannot be written.', ref='rule:f2b_log')]


def check_host_key(engine, now, path=None) -> list:
    """ data/host_mask.key (secret of mask_host) must be readable by the owner only. """
    if path is None:
        from cfg.log_helpers import HOST_KEY_FILE
        path = HOST_KEY_FILE
    try:
        mode = os.stat(path).st_mode
    except OSError:
        return []
    if not mode & (stat.S_IRWXG | stat.S_IRWXO):
        return []
    return [hint('host_key', '', f'The key file {path} can be read by other users (mode {oct(mode & 0o777)}).',
                 severity='alarm', path=path, mode=oct(mode & 0o777))]


def check_own_call_no_calls(engine, now) -> list:
    """ PRIO 61: the own call warning is on, but no own call is known - it can never warn """
    oc = engine.own_calls
    if not getattr(oc, 'warn', False) or oc.own_calls_now():
        return []
    return [hint('own_call_no_calls', '', 'The own call warning is on, but no own call is known: it cannot warn.',
                 ref='owncall:*')]


def check_own_call_known_old(engine, now) -> list:
    """ PRIO 61: 'known devices' without an end that did not come for 90 days (one hint per entry) """
    out = []
    from core.security.own_calls import KNOWN_OLD_DAYS
    for ent in engine.own_calls.known_old(now):
        obj = f"{ent['call']}|{ent['path']}"
        out.append(hint('own_call_known_old', obj, f"Known device {ent['call']} did not come for "
                        f"{KNOWN_OLD_DAYS} days. Still needed?", severity='info', ref=f'owncall:{obj}',
                        call=ent['call'], path=ent['path'] or '*', days=KNOWN_OLD_DAYS))
    return out


FIXABLE = ('off', 'host_key')        # hints with a one-click fix (after confirmation in the GUI)


def fix(engine, admin, kind: str, who: str = '') -> bool:
    """ One-click fix of a hint (user: only after confirmation). Returns True if something was done. """
    if kind == 'off':
        return not admin.update(enabled=True, who=who)
    if kind == 'host_key':
        from cfg.log_helpers import HOST_KEY_FILE
        try:
            os.chmod(HOST_KEY_FILE, 0o600)
        except OSError:
            return False
        admin._audit('sec_fix_host_key', who, path=HOST_KEY_FILE)
        return True
    return False


CHECKS = (check_enabled, check_warn_rules_with_alerts, check_open_services, check_proxies, check_protect_empty,
          check_old_permanent, check_f2b, check_host_key, check_own_call_no_calls, check_own_call_known_old)
