"""
What a PRP link looks like from outside, without Tk: is it a PRP station of the station list, and in which state.
Used by the PRP admin window (gui/prp/admin/admin_window.py) and by the S2 queries prp.chan / prp.stations
(prp/prp_ui_port.py), so both decide the same way. Moved here from the admin window 24.12. (KOORDINATION>PRP-57).

Python >= 3.8.
"""
from cfg.constant import SERVICE_CH_START
from prp.prp_remote import PRPremote


def _ident_typ(ident) -> str:
    return str(getattr(ident, 'typ', '') or '')


def controls_remote(prp) -> bool:
    """
    Gehört diese Verbindung in die Stationsliste? Gesteuert wird immer von einer Sysop-Station aus.
    Maßgeblich ist die Kennung der Gegenstation - aus dem PRP-Handshake, sonst die, die sie beim
    Connect geschickt hat (CLI). Richtung und eigene CLI-Kennung täuschen beim Loopback.
    - Gegenstation ist keine Sysop-Station (Node ...): wir steuern sie -> zeigen
    - Gegenstation ist Sysop: nur zeigen, wenn wir selbst Sysop sind (Loopback MD2SAW > MD2SAW-1)
    - Gegenstation unbekannt (kein PoPT erkannt): nur zeigen, wenn wir Sysop sind
    """
    cli = getattr(prp, 'cli', None)
    get_own = getattr(cli, 'get_own_stat_identy', None)
    try:
        own_typ = _ident_typ(get_own()) if callable(get_own) else ''
    except (AttributeError, TypeError, ValueError):
        own_typ = ''
    try:
        remote = prp.prp_state_manager.get_remote('stat_identy')
    except AttributeError:
        remote = None
    rem_typ = _ident_typ(remote) or _ident_typ(getattr(cli, 'stat_identifier', None))
    if rem_typ:
        return rem_typ != 'SYSOP' or own_typ == 'SYSOP'
    return own_typ == 'SYSOP'


def user_channel(conn) -> bool:
    """ Only user channels 1 .. SERVICE_CH_START - 1; service channels (forward, node internal ...) never
        (user wish R41). Unknown channel -> no. """
    try:
        ch = int(getattr(conn, 'ch_index', 0))
    except (TypeError, ValueError):
        return False
    return 0 < ch < SERVICE_CH_START


def prp_capable(prp) -> bool:
    """ The station speaks PRP: handshake done or running, or its identity (handshake, else the one it sent at
        connect via the CLI) is PoPT. Errors -> no. """
    try:
        if prp.is_handshake or prp.prp_handshake.is_pending:
            return True
    except AttributeError:
        pass        # PRP stub without handshake state: decide by the identity below
    try:
        remote = prp.prp_state_manager.get_remote('stat_identy')
    except AttributeError:
        remote = None
    if remote is None:
        remote = getattr(getattr(prp, 'cli', None), 'stat_identifier', None)
    return str(getattr(remote, 'software', '') or '').startswith('PoPT')


def station_state(prp) -> str:
    """ 'none' (no handshake), 'handshake' (PRP up, not logged in at the remote) or 'admin' (logged in) """
    if not prp.is_handshake:
        return 'none'
    if prp.get_rem_state_by_key('login_ok'):
        return 'admin'
    return 'handshake'


def link_prp(conn):
    """ the PRPremote of a connection, None for none or a stub (NetRom L4 has one without admin) """
    prp = getattr(conn, 'prp', None)
    return prp if isinstance(prp, PRPremote) else None


def is_station(conn, prp) -> bool:
    """ the link belongs in the station list: a user channel, a station we control, speaking PRP """
    return controls_remote(prp) and user_channel(conn) and prp_capable(prp)
