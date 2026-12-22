"""Test helpers: one strict fake connection per way into PoPT (connection matrices of CLI and BBS).

Owner DEV-Plan-Headless (tests/test_cli_conn_matrix.py); shared with the BBS matrix (DEV-Plan-Wizard).

FakeConn has exactly the attributes the real connection of that way has (set below): an attribute the
code under test reads that this way does not have raises AttributeError, never a truthy MagicMock. So a
check on l3_link, uid, circuit, via_calls ... sees the value of the real way.
Values: RFC 5737 addresses, ports from 10093, calls MD<n>xxx.
"""
from types import SimpleNamespace
from unittest.mock import MagicMock

from UserDB.rights_manager import TELNET_GUEST_LEVEL

NODE_CALL = 'MD1NODE'        # own station = routing node call (engine.node_call)
STATION_CALL = 'MD1ABC'      # a second own call that is not the node call

# ---- ports (port_id); ids as a station would number them
PORT_RADIO, PORT_RADIO2, PORT_AXIP, PORT_TELNET, PORT_LOCAL, PORT_NETROM = 1, 2, 3, 5, 7, 9

# ---- callers: role -> UserDB values
NEIGHBOUR = 'MD2NB'          # routing peer call on PORT_RADIO (db.peers)
CONV_HOST = 'MD3CNV'         # converse.host_links
ROLES = {
    'unknown':   dict(call='MD2USR', name='', sys_pw=''),
    'userdb':    dict(call='MD2DEF', name='Anna', sys_pw=''),
    'neighbour': dict(call=NEIGHBOUR, name='Nils', sys_pw=''),
    'convhost':  dict(call=CONV_HOST, name='', sys_pw=''),
    'own2':      dict(call='MD1NODE-2', name='Own', sys_pw=''),
    'sysop':     dict(call='MD1SYS', name='Sys', sys_pw='x' * 80),
}

# ---- ways: attributes of the real connection of that way
_L2 = dict(via_calls=[], axip_add=('', 0), digi_call='', is_digi=False)
WAYS = {
    # L2 on the radio port of the routing neighbour (KISS)
    'L2':       dict(_L2, port_id=PORT_RADIO, uid='P1-MD2'),
    # L2 on a second radio port (the neighbour is not a peer there)
    'L2_P2':    dict(_L2, port_id=PORT_RADIO2, uid='P2-MD2'),
    'L2_DIGI':  dict(_L2, port_id=PORT_RADIO, uid='P1-MD2D', via_calls=['MD3DIG']),
    'AXIP':     dict(_L2, port_id=PORT_AXIP, uid='P3-MD2', axip_add=('192.0.2.10', 10093)),
    # incoming NET/ROM L4 (NetRomL4Session): origin call = caller, carried by another node (MD4NB-7)
    'L4':       dict(port_id=PORT_NETROM, uid='NR-1-0001', via_calls=[], axip_add=('', 0), via_call='MD4NB-7',
                     circuit=SimpleNamespace(l2_neighbour='MD4NB-7'), cli_uplink=False, downlink=False,
                     dest_alias=''),
    # local link between own stations (core/routing/local_link.py)
    'LOCAL':    dict(port_id=PORT_LOCAL, uid='LL-1-0001', via_calls=[], axip_add=('', 0)),
    'TELNET':   dict(port_id=PORT_TELNET, uid='P5-TN1', via_calls=[], axip_add=('', 0), fixed_rights_level=''),
    'TN_GUEST': dict(port_id=PORT_TELNET, uid='P5-TN2', via_calls=[], axip_add=('', 0),
                     fixed_rights_level=TELNET_GUEST_LEVEL),
}


class FakeConn:
    """ Strict incoming connection of `way` from the caller of `role` to `my_call`.
        engine: False = no routing engine; peers: (call, port_id) of the routing neighbours;
        host_links: entries of converse.host_links; bbs: the object get_bbs() returns. """
    def __init__(self, way: str, role: str, cli_typ: str = 'NODE', my_call: str = NODE_CALL, bbs=None,
                 peers=((NEIGHBOUR, PORT_RADIO),), host_links=({'call': CONV_HOST, 'name': 'cv'},),
                 engine=True, stat_call: str = NODE_CALL):
        r = ROLES[role]
        self.way, self.role = way, role
        self.my_call_str = my_call
        self.my_call = my_call.split('-')[0]
        self.to_call_str = r['call']
        self.get_stat_cfg = {'stat_parm_Call': stat_call, 'stat_parm_Name': 'Opa', 'stat_parm_cli': cli_typ}
        self.is_link = False
        self.LINK_Connection = None
        self.l3_link = None
        self.bbs_connection = False
        self.is_incoming_conn = True
        self._incoming_conn = True
        self.stat_cfg_borrowed = False
        self.cli_remote = True
        self.user_db_ent = SimpleNamespace(
            Encoding='UTF-8', software_str='', CText='', Language=0, cli_sidestop=0, sys_pw=r['sys_pw'],
            sys_pw_parm=[], sys_pw_autologin=bool(r['sys_pw']), TYP='', Name=r['name'], QTH='', LOC='',
            bbs_newUser=False, PRmail='MD1BBS', last_edit='')
        self.sent = []
        self.prp = SimpleNamespace(handshakes=[])      # PRP of the connection (handshake after the ident)
        self.prp.init_prp_handshake = self.prp.handshakes.append
        for key, value in WAYS[way].items():
            setattr(self, key, value)
        handler = MagicMock()
        routing = SimpleNamespace(node_call=NODE_CALL, db=SimpleNamespace(
            peers=[SimpleNamespace(call=c, port_id=p, enabled=True) for c, p in peers]))
        handler.get_routing_engine.return_value = routing if engine else None
        handler.get_bbs.return_value = bbs
        handler.get_all_connections.return_value = {}
        self.own_port = SimpleNamespace(port_id=self.port_id, popt_handler=handler)
        if way == 'TN_GUEST':
            self.own_port.is_guest_user = lambda conn: True
        self.host_links = [dict(link) for link in host_links]

    def send_data(self, data, use_prp=False):
        self.sent.append(bytes(data))

    def text(self) -> str:
        return b''.join(self.sent).decode('UTF-8', 'ignore')
