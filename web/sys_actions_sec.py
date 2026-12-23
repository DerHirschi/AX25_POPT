"""
System-Web stage B: actions of the security section (KOORDINATION R46; plan A3 of berichte SKIZZE_SYSWEB_STUFE_B).
Admin only, with sudo, a question and audit, off by default through web.sys.sys_actions. They run through the
ActionGate of web/sys_actions.py and only through the security system (core.security.api), nothing goes on air.

B4 POST /api/act/sec_unban  {"target": "<id>", "fp": "<fp>"}  -> {"ok": true, "unbanned": true|false}
- The page never sees an address (mask_host only). id and fp come with each row of GET /api/sys/security
  (SysFacade._ban_ref: keyed hashes, the key is a secret of this process); id names the ban (address, start),
  fp also its end, reason and count.
- Only bans the security system set itself (source 'auto', SECURITY>WEB-39 MUSS 1): a manual ban is a decision
  of the sysop at the device; its row has no id/fp (no button) and the gate does not find it (409).
- One ban per call. The gate reads the bans again: a ban lifted, run out, extended or hit again meanwhile, or
  not among the EVENTS_MAX rows the page shows, gives 409 and nothing happens.
- sudo: lifting a ban lets an address in again - the password at most SUDO_WINDOW old.
- run: SysFacade.security_unban -> security.unban(key, source='web', who='WEB <call>'); the security system
  writes its own audit 'sec_unban'. A ban that ended between check and run gives unbanned: false, not an error.
"""
import re

from cfg.log_helpers import mask_host
from web.sys_actions import Action

NAME_UNBAN = 'sec_unban'
_REF_RE = re.compile(r'[0-9a-f]{16}\Z')


def _clean_ref(raw):
    return raw if isinstance(raw, str) and _REF_RE.match(raw) else None


def unban_action(facade) -> Action:
    def row(target):
        rows = facade.ban_rows()
        return None if rows is None else rows.get(target)

    def fp(target):
        found = row(target)
        return None if found is None else found[0]

    def run(target, ctx):
        found = row(target)
        if found is None:
            return {'unbanned': False}          # ended between check and run
        return {'unbanned': facade.security_unban(found[1], ctx['user'])}

    def show(target):
        found = row(target)
        return 'ban ' + (mask_host(found[1]) if found is not None else target)

    return Action(NAME_UNBAN, 'admin', run, _clean_ref, fp, sudo=True, show=show)


def register(registry, facade):
    registry.register(unban_action(facade))             # B4 (R46, plan A3)
