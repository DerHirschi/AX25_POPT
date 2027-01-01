"""
S2 (Fern-GUI): roles of a user interface and which events each role may receive (security review
SECURITY>KOORDINATION-250 M1).

    ROLES = ('viewer', 'operator', 'admin')      lowest first; the local GUI is always admin
    rank(role)                                   0..2, ValueError for an unknown role
    KIND_ROLE[kind]                              lowest role that receives an event kind over a client's subscription

KIND_ROLE is an allow-list: a kind missing here never reaches a client's subscription (only the Tk collector and
other in-process subscribers without a client see it). A new event kind needs an explicit decision here; the test
lists every kind of events.KINDS.

Tk-free, standard library only (Python >= 3.8).
"""
ROLES = ('viewer', 'operator', 'admin')

# lowest role per event kind for a client's subscription (allow-list)
KIND_ROLE = {
    'alarm': 'viewer',
    'channel_changed': 'viewer',
    'livepath': 'viewer',
    'port_block_hit': 'viewer',
    'job_done': 'viewer',               # only of the client's own jobs (events.Subscription._wants)
    'snapshot_changed': 'viewer',
    'aprs_ais_changed': 'viewer',
    # GCV-30 (KOORDINATION>CORE-GCV30 31.12.): the APRS packets in the APRS wire form (events.WIRE_KINDS); the
    # monitor, the trees and the node table are what every station on the frequency hears
    'aprs_monitor': 'viewer',
    'aprs_tree': 'viewer',
    'aprs_tab': 'viewer',
    'aprs_msg': 'operator',             # messages and acks for the message window (aprs.msg_pool is operator)
    'sysmsg': 'operator',               # QSO lines carry what was said
    'prp': 'admin',                     # remote monitor and PRP answers of another station
    'cfg_changed': 'admin',             # names config areas (cfg.* is local only anyway)
    'qso_new': 'operator',              # channel and sequence number only (qso() itself is operator)
    'pre_changed': 'operator',          # A12: channel, rev, writer id, sent - the text only via pre.get (net_chan)
    'mon_new': 'admin',                 # A12 (KOORDINATION>CORE-271): the monitor is admin only from the net
    'port_cfg_applied': 'admin',        # answer to port.* (admin, local only)
    'bbs_attach_changed': 'operator',
    'bbs_changed': 'operator',          # forward partners and their state (calls)
    'bbs_msg_saved': 'operator',   # the snapshots behind it carry calls of senders
    'stats_ready': 'operator',          # names a statistic only; stats.cached itself is operator
    'boxmail_changed': 'operator',      # own call and box call; boxmail.* itself is operator
    'charset_auto': 'operator',         # GCV-55: a station call and its charset (userdb data: operator)
    'peer_ansi': 'operator',            # R82: a channel's peer shows ANSI (its own channels only, net_chan)
    'text_variant': 'operator',         # PRIO 184 (rest b1): own call and a variant name (text.variants: operator)
    'cmd_log': 'admin',                 # PRIO 184 (rest c): who sent which command (cmdlog.page is admin as well)
    'notify_waiting': 'admin',          # S3.4b: a count only; notify.popup_take itself is admin and local only
}
# kinds of KIND_ROLE that never go over the network, whatever the role (the command behind them is local only)
NET_NEVER = frozenset({
    'notify_waiting',
})
# kinds only for a client the registry issued with origin 'local' (the window in this process), any role:
# its autosave (KOORDINATION>CORE-62 point 3). Never over the network
LOCAL_KINDS = frozenset({
    'save_all',
    'station_dump_done',                # station.dump: a file path on this computer (station.dump is local only)
})
NET_ADMIN_KINDS = frozenset({'save_all'})              # LOCAL_KINDS a network admin gets too (S4)
REMOTE_SYSTEM_KINDS = frozenset({'station_dump_done'})  # ... only with gui.remote_system (S4)
NOT_FOR_CLIENTS = frozenset({
    'resync',                           # comes from the bus itself, to every subscription
})


def rank(role) -> int:
    try:
        return ROLES.index(str(role))
    except ValueError:
        raise ValueError(f'unknown role {role!r}') from None


def may_receive(role, kind: str, origin: str = 'net') -> bool:
    """ origin: as the client registry issued it (never what a caller says) """
    if kind in LOCAL_KINDS:
        rank(role)
        if origin == 'local':
            return True
        # S4 (SECURITY>CORE-70 M5): save_all also to a network admin; station_dump_done (a path on the core's
        # computer) only while gui.remote_system is on
        if rank(role) < rank('admin'):
            return False
        if kind in REMOTE_SYSTEM_KINDS:
            from core.ui_port.net_admin import remote_system_on
            return remote_system_on()
        return kind in NET_ADMIN_KINDS
    need = KIND_ROLE.get(kind)
    if need is None or (kind in NET_NEVER and origin != 'local'):
        return False
    return rank(role) >= rank(need)
