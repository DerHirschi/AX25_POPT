"""
Rights block list (glb_rights['block_list']; Lücken-Audit R42 A23): the field in the rights level editor, Tk-free.

The list blocks remote access, PRP, telnet and web/GUI login (UserDB/rights_manager.blocked_reason, also the mesh
bridge and the CLI): an entry without SSID blocks every SSID. It is NOT the AX.25 call block list of
Security > Calls (POPT_CFG['block_list'], connects per port) - both name the other one in their texts.
Rules (SECURITY>GUI-2-9): set locally only (this field), never the own calls (the sysop would lock himself out of
PRP and web), every change into the security audit (calls only).
"""
import logging
import re

from cfg.log_helpers import log_throttled
from core.wizard.checks import is_valid_call

logger = logging.getLogger(__name__)

_SPLIT = re.compile(r'[\s,;]+')


def _base(call: str) -> str:
    return call.split('-')[0]


def parse(text: str, own_calls=()) -> tuple:
    """ -> (calls, invalid, own): calls upper case, first occurrence kept; invalid = no valid call;
    own = an own call or one of its SSIDs (refused) """
    own_bases = {_base(str(c).upper()) for c in own_calls if c}
    calls, invalid, own = [], [], []
    for item in _SPLIT.split(str(text or '')):
        call = item.strip().upper()
        if not call or call in calls or call in invalid or call in own:
            continue
        if not is_valid_call(call):
            invalid.append(item.strip())
        elif _base(call) in own_bases:
            own.append(call)
        else:
            calls.append(call)
    return calls, invalid, own


def as_text(calls) -> str:
    return ', '.join(str(c).upper() for c in (calls or ()))


def diff(old, new) -> tuple:
    """ -> (added, removed) in list order """
    old = [str(c).upper() for c in (old or ())]
    new = [str(c).upper() for c in (new or ())]
    return [c for c in new if c not in old], [c for c in old if c not in new]


def audit_change(added, removed, security=None):
    """ one audit entry per change (SECURITY>GUI-2-9); never raises """
    if not added and not removed:
        return
    try:
        if security is None:
            from core.security import get_security
            security = get_security()
        security.audit('rights', 'block_list_set', added=list(added), removed=list(removed))
    except Exception as ex:     # noqa: BLE001 - the audit must never stop the editor; its loss goes to the log
        log_throttled(logger, logging.WARNING, ('rights_block_list', 'audit', type(ex).__name__),
                      f'Rights block list: change saved, security audit failed: {ex!r}')
