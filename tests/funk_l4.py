"""
NET/ROM layer 4 on air: two real RoutingEngines (core/routing/engine.py) talk over the layer 2 link of the radio
channel model (tests/funk_sim.FunkSim), the circuits end in real NetRomL4Session objects (ax25/ax25_netrom/
l4_session.py) with their file transfer, BBS forward and receive paths.

Run without threads on the virtual clock of FunkSim: every step drains the engine queue (as the worker does),
runs l4.fast_service, once a virtual second the L3/L4 timers (as test_routing_sim.run_seconds, a part of
engine._second_tick), then dispatch_sessions (core task) and the cron of every session.
Replaced: the PoPT core (user DB, connection manager, GUI: mocks; the peer is known as admin with PRP auto login), the link manager's link reset (only counted in
link_resets, the L2 link stays), the CLI of the sessions (a recorder), PRP of
the sessions unless prp=True (_DummyPRP), NODES broadcasts (handed to the other engine at once, not
on air: the link carries the L3/L4 frames, the broadcasts are rare). Calls MD<n>xxx, invented.
Not a test module itself.
"""
import importlib
from types import SimpleNamespace
from unittest import mock

from tests.funk_sim import FunkSim, TimeProxy, CALL_A, CALL_B
from ax25.ax25_l3.ax25Pid8 import Pid8Reassembler

TIME_MODULES = ('core.routing.engine', 'core.routing.routing_db', 'core.routing.link_manager',
                'core.routing.traffic', 'core.routing.locks', 'core.routing.l3_heard', 'core.routing.history',
                'core.routing.auto_route', 'core.routing.link_fault', 'core.routing.local_measure',
                'ax25.ax25_netrom.l4', 'ax25.ax25_netrom.l4_session', 'ax25.ax25_netrom.netrom_l3',
                'ax25.ax25_netrom.nrr')
# PRP over the circuit (prp=True): its timers on the virtual clock too, or a run depends on the host's speed
PRP_TIME_MODULES = ('prp.prp_protocol_handler', 'prp.prp_auth_handler', 'prp.prp_handshake_handler',
                    'prp.prp_rx_budget', 'prp.prp_remote_monitor', 'prp.prp_l3.prp_transport_layer',
                    'prp.prp_l3.prp_tx_scheduler', 'prp.prp_admin.prpAdmin_client', 'prp.prp_admin.port_guard')


PRP_GEHEIM_SHA256 = __import__('hashlib').sha256(b'geheim').hexdigest()     # N169 (prp_pw_sha256)


class _Cli:
    """ the CLI of a session: records what reaches it """

    def __init__(self):
        self.got = bytearray()

    def cli_exec(self, inp=b''):
        self.got += bytes(inp)
        return b''

    @staticmethod
    def get_own_stat_identy():
        """ the station identity PRP reads for its handshake (a PoPT station with PRP admin) """
        from cli.cliStationIdent import get_station_id_obj
        from prp.prp_const import PRP_VER_ADM_SIG
        return get_station_id_obj('{PoPT-' + PRP_VER_ADM_SIG + '-4}')

    @staticmethod
    def call_unproven():
        """ the peer's call is proven (KOORDINATION-379: else no PRP auto login) """
        return False

    def __getattr__(self, name):
        if name.startswith('__'):
            raise AttributeError(name)
        return mock.MagicMock(name=f'cli.{name}')


def _popt(engine_box, sessions):
    # PRP: the peer is known with the level admin, its password and PRP auto login (as test_prp_netrom_l4)
    user = mock.MagicMock(Encoding='UTF-8', Language=0, blocked=False, sys_pw_autologin=False, rights='admin',
                          auth_password='geheim', prp_pw_sha256=PRP_GEHEIM_SHA256, prp_auto_login=True)
    popt = mock.MagicMock()
    popt.connection_manager = SimpleNamespace(
        l4_sessions=sessions, insert_new_connection_PH=lambda **kw: None, accept_new_connection=lambda s: None,
        end_connection=lambda s: None, update_conn_history=lambda *a, **k: None, del_link=lambda uid: None)
    popt.userDB = SimpleNamespace(get_entry=lambda call, add_new=True: user)
    popt.get_routing_engine = lambda: engine_box[0]
    popt.get_gui = lambda: None
    return popt


L4_TIMEOUT_S = 900             # the engines' L4 no-activity timeout in the model (param 'timeout')


class FunkL4:
    """
    A (node MD1AAA) and B (node MD2BBB) as NET/ROM neighbours of the given type over FunkSim.
      l4 = FunkL4(sim); l4.up(); a, b = l4.connect()      a: our session (outgoing), b: B's incoming session
    on_incoming(session) is called when B's session is made (before its first data).
    """

    def __init__(self, sim: FunkSim, typ=None, prp=False):
        from core.routing.constants import INP, DEFAULT_PARAMS
        from core.routing.engine import RoutingEngine
        from core.routing.routing_db import Peer
        from ax25.ax25_netrom.l4_session import NetRomL4Session, _DummyPRP
        self.sim = sim
        typ = INP if typ is None else typ
        self.sessions = {}
        self.on_incoming = None
        self._patches = []
        for name in TIME_MODULES + (PRP_TIME_MODULES if prp else ()):
            try:
                mod = importlib.import_module(name)
            except ImportError:
                continue
            if hasattr(mod, 'time'):
                self._patches.append(mock.patch.object(mod, 'time', TimeProxy(sim.clock)))
        self._patches.append(mock.patch.object(NetRomL4Session, '_init_cli', lambda s: setattr(s, 'cli', _Cli())))
        if not prp:
            self._patches.append(mock.patch.object(NetRomL4Session, '_init_prp', lambda s: _DummyPRP()))
        for p in self._patches:
            p.start()
        self.engines = {}
        for call, alias, other in ((CALL_A, 'NODA', CALL_B), (CALL_B, 'NODB', CALL_A)):
            box = [None]
            eng = RoutingEngine(popt_handler=_popt(box, self.sessions))
            box[0] = eng
            eng.enabled = True
            eng.node_call = call
            eng.alias = alias
            # L4 no-activity timeout ('Timeout', TNN ininat, factory 3600 s) short in the model: a half-open circuit
            # after a link reset (NR-F7) is TNN-like until it runs out; the runs check that it does
            eng.params = dict(DEFAULT_PARAMS, broadcast=1, infocast=1, timeout=L4_TIMEOUT_S)
            eng.db.set_peers([Peer(dict(call=other, port_id=0, typ=typ))])
            eng.tic10 = lambda: int(sim.clock.now * 100)
            eng.l4._rand = __import__('random').Random(sim.seed * 31 + len(self.engines))    # circuit ids: seeded
            self.engines[call] = eng
        ea, eb = self.engines[CALL_A], self.engines[CALL_B]
        for me, other in ((ea, eb), (eb, ea)):
            me.send_nodes_ui = (lambda me_, other_: lambda peer, payload, to_peer=False: self._nodes_ui(
                me_, other_, payload))(me, other)
            orig = me._new_incoming_session

            def incoming(cir, key=None, orig=orig):
                orig(cir, key)
                session = getattr(cir, 'session', None)
                if session is not None:
                    self._adopt(session)
                    if self.on_incoming:
                        self.on_incoming(session)
            me._new_incoming_session = incoming
            # the link manager resets the L2 link (L3RTT timeout, route check) as in PoPT: disconnect() queues
            # conn_disco() for its core task (the first call waits while the TX buffer is full, the next one a
            # second later is the hard disco), the link goes down, the engine's link manager sets up a new one
            # (connect -> a new SABM of this station), then link up and a new L3RTT (DEV-NetRom NETROM>TESTWACHE-11).
            # Before only counted: an engine waiting for its reset stood still (no new L3RTT, no route)
            orig_disc = me.links.disconnect

            def disconnect(peer, *a, orig_disc=orig_disc, call=me.node_call, **kw):
                self.link_resets.append((round(sim.clock.now - 1000.0, 1), call, getattr(peer, 'call', peer)))
                return orig_disc(peer, *a, **kw)
            me.links.disconnect = disconnect
            orig_reset = me.links.reset

            def reset(peer, *a, orig_reset=orig_reset, call=me.node_call, **kw):
                # K8: the L3RTT reset ends the link at once (routes gone, hard disco when data waits)
                self.link_resets.append((round(sim.clock.now - 1000.0, 1), call, getattr(peer, 'call', peer)))
                return orig_reset(peer, *a, **kw)
            me.links.reset = reset
            me.links._connect = (lambda st: lambda peer: self._model_connect(st))(sim.a if me is ea else sim.b)
        self._second = 0
        self._next_sec = sim.clock.now + 1.0
        self.a_session = None
        self.rx = {}            # session uid -> every byte the session got from its circuit
        self.ends = {}          # session uid -> (virtual second, reason) of on_netrom_disconnect
        self.link_resets = []   # (virtual second, engine, peer) link resets the engines asked for
        self.link_downs = []    # (virtual second, station) the L2 link went down for the engine
        self.link_ups = []      # (virtual second, station) the L2 link handed to the engine
        self._handed = {}       # station name -> the conn handed to its engine
        self._live = False      # the link managers work once up() handed the first link

    @staticmethod
    def _nodes_ui(me, other, payload):
        peer = other.db.find_peer(me.node_call, 0)
        if peer is not None:
            other.l3.rx_ui_broadcast(peer, bytes(payload))

    def _adopt(self, session):
        self.sessions[session.uid] = session
        self.rx[session.uid] = bytearray()
        orig = session.receive_netrom_data
        orig_end = session.on_netrom_disconnect

        def rx(data, link_done=False):
            self.rx[session.uid] += bytes(data)
            return orig(data, link_done=link_done)

        def end(reason=''):
            self.ends.setdefault(session.uid, (round(self.sim.clock.now - 1000.0, 1), reason))
            return orig_end(reason)
        session.receive_netrom_data = rx
        session.on_netrom_disconnect = end

    def close(self):
        for p in self._patches:
            p.stop()

    # -- the engines' share of a simulation step
    def pump(self):
        now = self.sim.clock.now
        for eng in self.engines.values():
            while not eng._q.empty():
                eng._handle_timed(eng._q.get_nowait())
            eng.l4.fast_service()
        sec = now >= self._next_sec
        if sec:
            self._next_sec += 1.0
            self._second += 1
            for eng in self.engines.values():
                eng.l3.l3rtt_service()
                eng.flex.service()
                eng.l4.second_tick()
                if self._second % 10 == 0:
                    for peer in eng.db.peers:
                        eng.l3.brosrv10(peer)
                if self._second % 60 == 0:
                    eng.l3.broadcast_bake()
                    eng.l3.obs_tick()
        if self._live:
            self._links(tick=sec)
        for eng in self.engines.values():
            eng.dispatch_sessions()
        for s in list(self.sessions.values()):
            s.cron()

    def run_until(self, cond, max_s=3600.0):
        end = self.sim.clock.now + max_s
        while not cond():
            if self.sim.clock.now >= end:
                return False
            self.sim.step()
            self.pump()
        return True

    def run_for(self, seconds):
        end = self.sim.clock.now + seconds
        self.run_until(lambda: self.sim.clock.now >= end, seconds + 1)

    # -- set up
    def up(self, max_s=900.0):
        """ L2 link A-B, both ends handed to their engine as interlink; until A knows B as a node and B has a route
            back to A. Only A -> B was waited for before: with the L2 jitter (R42) A's NODES reached B later, B knew A
            without a route and dropped the CONACK / the CONREQ (as TNN); A repeated only after T1 / T3 (DEV-NetRom,
            NETROM>TESTWACHE-7/8) """
        sim = self.sim
        if not sim.connect(max_s):
            return False
        for st in (sim.a, sim.b):
            self._hand(st)
        self._live = True
        ea, eb = self.engines[CALL_A], self.engines[CALL_B]
        return self.run_until(lambda: ea.db.find_node(CALL_B) is not None
                              and ea.db.find_best(CALL_B)[1] is not None
                              and eb.db.find_best(CALL_A)[1] is not None, max_s)

    # -- the L2 links of the engines (link manager and connection manager of PoPT)
    def _hand(self, st):
        c = st.conn
        c._l3_pid8 = Pid8Reassembler()
        eng = self.engines[st.call]
        c.set_l3_link(eng) if hasattr(c, 'set_l3_link') else setattr(c, 'l3_link', eng)
        eng.on_l3_link_up(c)
        self._handed[st.name] = c
        self.link_ups.append((round(self.sim.clock.now - 1000.0, 1), st.name))

    def _model_connect(self, st):
        """ the link manager's connect: a new outgoing link of this station (SABM), unless one is under way """
        c = st.conn
        if c is not None and not c.closed and c.l3_state_id >= 2:
            return
        st.conn = None
        st.make_conn(incoming=False)

    def _links(self, tick):
        for st in (self.sim.a, self.sim.b):
            eng = self.engines[st.call]
            handed = self._handed.get(st.name)
            if handed is not None and (handed.closed or handed.l3_state_id in (0, 1)):
                self._handed[st.name] = None
                eng.on_l3_link_down(handed)
                self.link_downs.append((round(self.sim.clock.now - 1000.0, 1), st.name))
            c = st.conn
            if c is not None and c.closed:
                st.conn = None          # a new SABM of the peer makes a new link (Station.rx)
            elif c is not None and c is not handed and c.l3_state_id == 5 and self._handed.get(st.name) is None:
                self._hand(st)
        for eng in self.engines.values():
            if tick:
                eng.links.tick()
            eng.links.core_task()

    def connect(self, max_s=900.0):
        """ A's operator opens an L4 circuit to node B: (A's session, B's session) or (None, None) """
        ea = self.engines[CALL_A]
        session, msg = ea.l4_connect(own_call='MD1AAA-1', dest=CALL_B)
        if session is None:
            raise AssertionError(msg)
        self._adopt(session)
        self.a_session = session
        ok = self.run_until(lambda: self.b_session() is not None and session.circuit is not None
                            and session.circuit.state == 2, max_s)
        return (session, self.b_session()) if ok else (None, None)

    def b_session(self):
        for s in reversed(list(self.sessions.values())):      # the newest (a new circuit after a link reset)
            if s is not self.a_session and s.my_call_str.split('-')[0] == CALL_B:
                return s
        return None

    def circuits(self):
        return {call: len(eng.l4.active()) for call, eng in self.engines.items()}
