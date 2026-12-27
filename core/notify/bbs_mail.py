"""
Notification target 'pr_mail': a local personal BBS mail (type P) to the sysop or another call
(user order R31/R32 over DEV-Koordination). Off by default.

The mail goes in over the BBS's own way for local system PNs (queue_system_pn, written by the BBS
main cron: no database access from the notify thread, no own writing way into the DB).
The mail stays in this BBS (never forwarded), but it can be read on the air: the target counts as external, so the hub
sends no detail unless 'details' is on, and IP addresses never leave in plain text (mask_ips,
here once more as a second line of defence). Notifications about mail itself (pms_mail,
pms_fwd) are never sent as mail: no mail -> notification -> mail loop.

Target config (POPT_CFG 'notify' -> targets -> 'pr_mail'):
    enabled     on/off (default off)
    call        receivers, up to CALLS_MAX local calls separated by comma or blank ('MD1ABC, MD2XYZ');
                '' = the sysop call of the BBS settings
    details, categories   as for every target
Tk-free.
"""

from cfg.logger_config import logger
from cfg.notify_cfg import CALLS_MAX, split_calls, sysop_of, valid_call  # noqa: F401  (split_calls, valid_call moved there, CONFIG-95)
from core.notify.targets import NotifyTarget, mask_ips

MIN_GAP_S   = 30.0          # at most one mail per 30 s; the hub groups equal events before (window_s)
SUBJECT_MAX = 79            # BBS subject limit (send_user_pn)
SUBJECT_PREFIX = 'PoPT: '
SKIP_CATEGORIES = frozenset(('pms_mail', 'pms_fwd'))

_bbs_provider = None


def set_bbs_provider(fnc):
    """ fnc() -> the running BBS or None (core/notify/__init__.create_notify: popt_core.get_bbs) """
    global _bbs_provider
    _bbs_provider = fnc


def _bbs():
    if _bbs_provider is None:
        return None
    try:
        return _bbs_provider()
    except Exception as ex:         # the BBS is closing: the hub retries later
        logger.debug(f"Notify: pr_mail: BBS: {ex!r}")
        return None


def sysop_call() -> str:
    try:
        from cfg.popt_config import POPT_CFG
        return sysop_of(POPT_CFG.get_BBS_cfg())
    except Exception as ex:         # no BBS settings yet: the target reports 'no receiver call'
        logger.debug(f"Notify: pr_mail: sysop call: {ex!r}")
        return ''


def build_mail(text: str):
    """ text of the hub -> (subject, body). First line = subject, no IP in either. """
    text = mask_ips(str(text or '')).replace('\r', '\n')
    lines = [line.strip() for line in text.split('\n')]
    first = next((line for line in lines if line), '') or '-'
    subject = (SUBJECT_PREFIX + first)[:SUBJECT_MAX]
    body = '\n'.join(lines).strip() + '\n\n-- \nPoPT (Settings > Notifications)\n'
    return subject, body


class PrMailTarget(NotifyTarget):
    min_gap_s = MIN_GAP_S
    local     = False                   # readable on the air: details only masked, only when on
    skip_categories = SKIP_CATEGORIES
    waiting_problems = frozenset(('BBS not running',))   # at the start Notify runs before the BBS: the mail waits

    def receivers(self) -> list:
        calls = split_calls(self.cfg.get('call', ''))
        if not calls:
            calls = split_calls(sysop_call())
        return calls[:CALLS_MAX]

    def problem(self) -> str:
        calls = self.receivers()
        if not calls:
            return 'no receiver call'
        if not all(valid_call(call) for call in calls):
            return 'receiver call not valid'
        bbs = _bbs()
        if bbs is None:
            return 'BBS not running'
        if not hasattr(bbs, 'queue_system_pn'):
            return 'BBS cannot take system mail'
        return ''

    def send(self, text: str) -> bool:
        bbs = _bbs()
        calls = self.receivers()
        if bbs is None or not calls:
            return False
        subject, body = build_mail(text)
        sent = [bool(bbs.queue_system_pn(call, subject, body)) for call in calls]
        # True when at least one receiver got it: a retry would give the others a second copy
        return any(sent)
