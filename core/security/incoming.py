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
# R62b: the values live in the pure module core.security_modes (the GUI imports them without the package
# core.security); every old name stays here as the same object
from core.security_modes import (MODE_ALLOW, MODE_IGNORE, MODE_REJECT, MODES, DEFAULT_MODE, FAIL_MODE,  # noqa: F401
                                 PORT_STATE, _FROM_PORT_STATE, _STRICTNESS, norm_mode, port_state, is_open,
                                 import_mode)
