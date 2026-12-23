"""
PoPT security: the global mode for incoming connections (R43, SKIZZE_R43_EINGANGSMODUS, KOORDINATION>SECURITY-101).

    security.incoming_mode = 'allow' | 'ignore' | 'reject'      (factory: 'allow')

What the menu "Connections" and the icon of the main window set for all ports at once: take new connects (allow),
give no answer (ignore) or answer with DM (reject). Before R43 it lived only in the port manager at run time:
a port reinit, saving the port settings or a restart opened the station again without a word, and the security
center showed every port as 'open'. Now it is a setting of the security center:

- stored in the section 'security' (LOCAL_ONLY: PRP remote admin, web and import never open it; an import may only
  make it stricter, cfg_transfer);
- it outlives a restart; a mode other than 'allow' gives a WARNING at the start and a line in the situation tab;
- the port manager applies it at the release of the ports, after every port reinit and after saving the port
  settings (core/port_manager.apply_incoming_mode), never 0 by itself;
- --start-blocked (headless) and the shutdown (shutdown_disconnect) block for a moment and are never stored.

Port values (ax25Port.set_block_incoming_conn): 0 allow, 1 ignore, 2 reject (DM). The old 3 (reject with text) was
never set by anyone; a stored 3 counts as reject.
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
