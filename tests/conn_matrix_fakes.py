"""
Shared fakes for the connection matrices (node: tests/test_node_conn_matrix.py, DEV-Plan-Protokoll;
CLI: tests/test_cli_conn_matrix.py, DEV-Plan-Headless).

A live fault (21.12.) showed that tests which only vary the call miss faults of the WAY a station comes in:
a routing neighbour that calls in as a person got no C-text on any way. These helpers build one real CLI
per (way, role) on a fake connection whose way-specific attributes are set explicitly (no MagicMock
default for anything the CLI, the rights or the C-text check might read), plus a real RoutingEngine/DB with
a neighbour, a foreign node and a local station, so the node commands and the C-text check see real data.

Ways reaching a CLI (WAYS): L2 direct, L2 over a digipeater, AXIP, incoming NET/ROM L4 circuit, Telnet.
Ways that must NOT reach a CLI are listed in NO_CLI_WAYS (routing link, L4 transit); tests check them on
the real classes.

Roles (ROLES): a plain user, a routing neighbour calling in as a person (its call is in engine.db.peers),
a foreign node (known destination, not a neighbour), a converse host (host_links of the converse config)
and the sysop (SYS login).

Calls are free inventions (MD<n>xxx), IPs from RFC 5737.
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import time
from types import SimpleNamespace
from unittest import mock

from core.routing.constants import DEFAULT_PARAMS, INP, LOCAL
from core.routing.engine import RoutingEngine
from core.routing.routing_db import Peer

NODE_CALL = 'MD1NOD'          # our node call (routing engine)
NODE_ALIAS = 'POPTNO'
STATION = 'MD1NOD'            # station with the NODE CLI (same call as the node, like TNN)
LOCAL_CALL = 'MD1BOX'         # own local station (L entry)
DIGI = 'MD9DIG'               # foreign digipeater in the way
AXIP_ADDR = ('192.0.2.17', 10093)

CALLS = dict(
    user='MD5USR',
    neighbour='MD2NBR',       # routing neighbour (db.peers)
    foreign_node='MD3FRN',    # known node, reached over the neighbour, not a neighbour itself
    conv_host='MD4CNV',       # converse host link (POPT_CFG converse host_links)
    sysop='MD6SYS',
)
ROLES = tuple(CALLS)

WAYS = ('l2', 'digi', 'axip', 'l4_in', 'telnet')
NO_CLI_WAYS = ('routing_link', 'l4_transit')

TELNET_PORT_ID = 5


def tnn_like_engine():
    """Real RoutingEngine/DB: neighbour MD2NBR (INP, link up) that reports MD3FRN, local station MD1BOX."""
    eng = RoutingEngine(popt_handler=None)
    eng.enabled = True
    eng.node_call = NODE_CALL
    eng.alias = NODE_ALIAS
    eng.params = dict(DEFAULT_PARAMS)
    nbr = Peer(dict(call=CALLS['neighbour'], alias='NBR', port_id=0, typ=INP))
    box = Peer(dict(call=LOCAL_CALL, alias='BOX', port_id=0, typ=LOCAL))
    eng.db.set_peers([nbr, box])
    nbr._apply_type(INP)
    nbr.conn = object()
    nbr.link_state = 'up'
    nbr.quality = 2
    nbr.my_quality = nbr.his_quality = 20
    nbr.contime = time.time() - 600
    for peer, call, alias, qual in ((nbr, CALLS['neighbour'], 'NBR', 20), (nbr, CALLS['foreign_node'], 'FRN', 40),
                                    (box, LOCAL_CALL, 'BOX', 10)):
        node = eng.db.add_route(peer, call, qual)
        node.alias = alias
        eng.db.update_lt(peer, call, 1)
    return eng


def user_entry(call='', add_new=True):
    """UserDB entry as the CLI reads it (no C-text of its own, language EN)."""
    return SimpleNamespace(Encoding='UTF-8', software_str='', CText='', Language=1, cli_sidestop=0, sys_pw='',
                           sys_pw_parm=[], TYP='', Name='x', bbs_newUser=False, LOC='', last_conn=None,
                           sys_pw_autologin=False)


class FakePort:
    """own_port of the connection. Radio/AXIP: no port filter; Telnet: guest check and port filter."""

    def __init__(self, port_id, handler, telnet=False, guest=False):
        self.port_id = port_id
        self.popt_handler = handler
        self.telnet = telnet
        self._guest = guest
        self.link_port_allowed = self._link_port_allowed if telnet else None

    def is_guest_user(self, conn):
        return bool(self.telnet and self._guest)

    def _link_port_allowed(self, port_id, conn=None):
        # like TelnetPort.link_port_allowed: never back onto the telnet port, guests nowhere
        return port_id != self.port_id and not self._guest


def make_handler(engine=None, conv_hosts=()):
    """Port handler: real routing engine, user DB with plain entries, recorded onward connects."""
    handler = mock.MagicMock()
    handler.get_routing_engine.return_value = engine
    handler.userDB = SimpleNamespace(get_entry=user_entry)
    handler.get_bbs.return_value.get_pms_cfg.return_value = {'user': 'MD1BBS', 'regio': 'TEST'}
    handler.connection_manager.new_outgoing_connection.return_value = (object(), '\r*** Link setup\r')
    handler.conv_hosts = list(conv_hosts)
    return handler


def make_conn(way, role, handler, guest=False):
    """Fake connection of `role` coming in on `way`. Every attribute the CLI, the rights check or the
    C-text check reads is set explicitly; the rest stays a MagicMock (send_data is recorded in conn.sent)."""
    if way not in WAYS:
        raise ValueError(way)
    call = CALLS[role]
    conn = mock.MagicMock()
    conn.sent = []
    conn.send_data.side_effect = lambda data, use_prp=False: conn.sent.append(bytes(data))
    conn.get_stat_cfg = {'stat_parm_Call': STATION, 'stat_parm_cli': 'NODE'}
    conn.my_call_str = STATION
    conn.to_call_str = call
    conn.uid = f'{call}:{STATION}'
    conn.ch_index = 1
    conn.cli_type = 'NODE'
    conn.is_link = False
    conn.is_link_remote = False
    conn.l3_link = None
    conn.bbs_connection = False
    conn.ft_obj = None
    conn.pipe = None
    conn.is_incoming_conn = True
    conn.requested_call = ''
    conn.fixed_rights_level = ''
    conn.is_local_link = lambda: False
    conn.via_calls = []
    conn.axip_add = ('', 0)
    conn.circuit = None
    conn.noty_bell = False
    conn.is_tx_buff_empty = lambda: True
    conn.user_db_ent = user_entry(call)
    conn.way = way
    if way == 'l2':
        conn.port_id = 0
    elif way == 'digi':
        conn.port_id = 0
        conn.via_calls = [DIGI]
    elif way == 'axip':
        conn.port_id = 1
        conn.axip_add = AXIP_ADDR
    elif way == 'l4_in':
        conn.port_id = 0
        conn.via_calls = [call]                         # like engine._new_incoming_session: [origin node]
        conn.circuit = SimpleNamespace(state=2, origin_node=call)
    elif way == 'telnet':
        conn.port_id = TELNET_PORT_ID
        if guest:
            conn.fixed_rights_level = 'telnet_guest'     # TelnetPort._rx_new_conn_handler
    conn.own_port = FakePort(conn.port_id, handler, telnet=(way == 'telnet'), guest=guest)
    return conn


def converse_cfg(conv_hosts=()):
    """Converse config with host links for the given calls."""
    from cfg.popt_config import POPT_CFG
    base = dict(POPT_CFG.get_converse_cfg() or {})
    base['host_links'] = [dict(call=c, name=c.lower(), mode='accept', port_id=-1) for c in conv_hosts]
    return base


def make_node_cli(way, role, engine=None, guest=False, prompt='', ctext='C-TEXT OF MD1NOD', btext='BYE-TEXT',
                  itext='INFO-TEXT'):
    """Real NodeCLI for (way, role). Station texts come from the fake file loader ('ctx', 'btx', 'itx').
    Returns the CLI; the connection is cli.conn, everything sent is cli.conn.sent."""
    from cli.cli_frontends.cliNODE import NodeCLI
    engine = engine if engine is not None else tnn_like_engine()
    handler = make_handler(engine, conv_hosts=[CALLS['conv_host']])
    engine.popt = handler
    conn = make_conn(way, role, handler, guest=guest)
    conn.get_stat_cfg['stat_parm_prompt'] = prompt
    texts = {'ctx': ctext, 'btx': btext, 'itx': itext}

    def load(self, filename):
        return texts.get(filename.rsplit('.', 1)[-1], '')

    with mock.patch('cli.cli_main.cliMain.DefaultCLI.load_fm_file', load), \
            mock.patch('cfg.popt_config.POPT_CFG.get_converse_cfg',
                       return_value=converse_cfg([CALLS['conv_host']])):
        node_cli = NodeCLI(conn)
    node_cli._BaycomAuth_srv._is_auth = (role == 'sysop')
    node_cli._encoding = ('UTF-8', 'ignore')
    node_cli.conn = conn
    node_cli.engine = engine
    node_cli.handler = handler
    node_cli._matrix_load = load
    return node_cli


def sent_text(conn) -> str:
    return b''.join(conn.sent).decode('UTF-8', 'replace')
