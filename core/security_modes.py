"""
The global mode for incoming connections as pure values (R62b, KOORDINATION>SECURITY-146): the modes, the port
values and the rules of norm_mode / import_mode, without the package core.security (it holds the security
singleton at import). The GUI and the settings pages import them from here; core.security.incoming keeps every
name as the same object. The meaning of the modes: core/security/incoming.py. Pure: no state, no I/O, no Tk.
"""
MODE_ALLOW = 'allow'
MODE_IGNORE = 'ignore'
MODE_REJECT = 'reject'
MODES = (MODE_ALLOW, MODE_IGNORE, MODE_REJECT)
DEFAULT_MODE = MODE_ALLOW
FAIL_MODE = MODE_IGNORE         # unreadable or unknown: the station takes nothing new (B-0318)

PORT_STATE = {MODE_ALLOW: 0, MODE_IGNORE: 1, MODE_REJECT: 2}
_FROM_PORT_STATE = {0: MODE_ALLOW, 1: MODE_IGNORE, 2: MODE_REJECT, 3: MODE_REJECT}
_STRICTNESS = {MODE_ALLOW: 0, MODE_IGNORE: 1, MODE_REJECT: 1}


def norm_mode(value, missing: str = DEFAULT_MODE) -> str:
    """ A stored or given mode -> one of MODES. None / missing -> `missing`; an old port value 0..3 -> its mode;
        anything else -> FAIL_MODE (a broken value never opens the station). """
    if value is None:
        return missing
    if isinstance(value, bool):
        return FAIL_MODE
    if isinstance(value, int):
        return _FROM_PORT_STATE.get(value, FAIL_MODE)
    text = str(value).strip().lower()
    return text if text in MODES else FAIL_MODE


def port_state(mode) -> int:
    """ The value for ax25Port.set_block_incoming_conn. """
    return PORT_STATE[norm_mode(mode, missing=FAIL_MODE)]


def is_open(mode) -> bool:
    return norm_mode(mode, missing=FAIL_MODE) == MODE_ALLOW


def import_mode(local, incoming) -> str:
    """ The mode after an import: a file may close the station (allow -> ignore/reject) or switch between ignore
        and reject, never open it (ignore/reject -> allow keeps the local mode). """
    local = norm_mode(local)
    incoming = norm_mode(incoming, missing=local)
    if _STRICTNESS[incoming] < _STRICTNESS[local]:
        return local
    return incoming
