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
    'sysmsg': 'operator',               # QSO lines carry what was said
    'prp': 'admin',                     # remote monitor and PRP answers of another station
    'cfg_changed': 'admin',             # names config areas (cfg.* is local only anyway)
}
NOT_FOR_CLIENTS = frozenset({
    'save_all',                         # the Tk window's autosave, nobody else's business
    'resync',                           # comes from the bus itself, to every subscription
    # APRS packs still carry rx_time as datetime (not plain data, no JSON): for clients only after U8d
    # (DEV-APRS, epoch seconds). Then: aprs_monitor/aprs_tree/aprs_tab viewer, aprs_msg operator
    'aprs_monitor', 'aprs_tree', 'aprs_tab', 'aprs_msg',
})


def rank(role) -> int:
    try:
        return ROLES.index(str(role))
    except ValueError:
        raise ValueError(f'unknown role {role!r}') from None


def may_receive(role, kind: str) -> bool:
    need = KIND_ROLE.get(kind)
    return need is not None and rank(role) >= rank(need)
