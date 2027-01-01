"""R83 B13 (gap audit, PLAN ROUTEN_AUDIT 5.3, N73, N146): "take over …" of a route audit suggestion beyond BBS -
always as a draft in the owner's window, nothing is applied here (the user confirms there):

  * owner 'connect' (A1/A2, AX.25): the connect dialog prefilled with target, port and the suggested way; saved as a
    favourite it is the station's default way (PRIO 142) - there is no other default way in the UserDB;
  * owner 'routing' (N1/N3, NET/ROM): the routing window, tab Check, the way dest via nbr chosen (N1 names no
    neighbour: dest only) - "Lock" is pressed by the sysop (routing.check_block, admin, local only);
  * owner 'bbs': the BBS settings draft (R7, gui/bbs_gui/bbs_settings/settings_draft.py).

Tk-free: what an apply asks for, the text for the dialog, the routing selection and the jump of "go to the owner's
window" (Suggestion.target). Calls MD<n>xxx in the tests.
"""
from collections.abc import Mapping

OWNERS = ('bbs', 'connect', 'routing')
ROLE_FOR = {'bbs': ('admin',), 'connect': ('operator', 'admin'), 'routing': ('admin',)}
LOCAL_ONLY = frozenset(('routing',))        # routing.check_block is local_only: never from the remote GUI
# Suggestion.target kinds with an owner window to open ('route_audit' is this window itself)
JUMPS = ('connect', 'mh', 'routing', 'bbs_fwd', 'aprs_settings', 'aprs')


def apply_of(sug):
    """ the apply of a suggestion as a plain dict (the remote GUI's answer comes frozen: Mapping, tuples) when its
    owner is one we can take over, else None """
    apply = getattr(sug, 'apply', None) if sug is not None else None
    if not isinstance(apply, Mapping) or apply.get('owner') not in OWNERS:
        return None
    args = apply.get('args')
    if not isinstance(args, Mapping):
        return None
    args = {k: (list(v) if isinstance(v, (list, tuple)) else v) for k, v in args.items()}
    return dict(apply, args=args)


def state(apply, role: str, remote: bool) -> tuple:
    """ (ok, reason key) before the owner's own check (BBS: can_take) """
    if apply is None:
        return False, 'ra_s_take_none'
    owner = apply['owner']
    if role not in ROLE_FOR[owner]:
        return False, 'ra_s_take_admin' if ROLE_FOR[owner] == ('admin',) else 'ra_s_take_operator'
    if owner in LOCAL_ONLY and remote:
        return False, 'ra_s_take_local'
    if owner == 'connect' and not _call(apply['args'].get('target')):
        return False, 'ra_s_take_none'
    if owner == 'routing' and not _call(apply['args'].get('dest')):
        return False, 'ra_s_take_none'
    return True, ''


def _call(value) -> str:
    return ' '.join(str(value or '').upper().split())


def connect_text(args: dict) -> str:
    """ 'TARGET DIGI1 DIGI2' for gui.netmap.open.connect_dialog """
    via = [_call(c) for c in (args.get('via') or []) if _call(c) and _call(c) != '-']
    return ' '.join([_call(args.get('target'))] + via).strip()


def connect_port(args: dict) -> int:
    port = args.get('port')
    return port if isinstance(port, int) and not isinstance(port, bool) and port >= 0 else -1


def routing_select(args: dict) -> str:
    """ the row id of the check tab ('dest|nbr'), or the destination alone (N1: the sysop picks the neighbour) """
    dest, nbr = _call(args.get('dest')), _call(args.get('nbr'))
    return f'{dest}|{nbr}' if nbr else dest


def jump_of(sug):
    """ (kind, key) of "go to the owner's window", None when there is none (or it is this window) """
    target = tuple(getattr(sug, 'target', ()) or ())
    if len(target) < 1 or target[0] not in JUMPS:
        return None
    return target[0], str(target[1]) if len(target) > 1 and target[1] is not None else ''
