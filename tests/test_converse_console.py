"""N118 converse window, engine and facade part: admins, fixed channel operators, kick, PING now and
the sysop commands of the window (console). No PoPT, no network; callsigns invented (MD<n>xxx)."""
import unittest
from unittest.mock import patch, MagicMock

from cfg.converse_cfg import normalize_converse_cfg
from test_converse_hosts import Clock, Net, User, engine


class Proven(User):
    """ a login with a proven call (AX.25, no telnet guest): the admin list may apply """

    def __init__(self, engine, call, channel=0, sysop=False):
        self.engine = engine
        self.sent = []
        self.ok = engine.login(self, call, self.sent.append, channel=channel, sysop=sysop, may_admin=True)


class _Two(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.net = Net()
        self.a = engine('md1nod', self.clock)
        self.b = engine('md2nod', self.clock)
        self.ida, self.idb = self.net.link(self.a, self.b)
        self.ua = Proven(self.a, 'MD1AAA')
        self.ub = User(self.b, 'MD2BBB')
        self.net.pump()
        self.ua.out(), self.ub.out()
        self.net.wire.clear()

    def wire_from(self, host) -> str:
        return b''.join(d for h, d in self.net.wire if h == host).decode('latin-1')


class TestRoles(_Two):

    def test_admin_gets_operator_rights_and_loses_them(self):
        self.a.set_roles(admins=['md1aaa-7'])
        self.ua.say('/ban call md9xyz')
        self.assertNotIn('Unknown command', self.ua.out())
        self.assertIsNotNone(self.a.guard.banned('call', 'md9xyz', self.clock()))
        self.a.set_roles(admins=[])
        self.ua.say('/bans')
        self.assertIn('Unknown command', self.ua.out())

    def test_admin_only_with_proven_call(self):
        """ SECURITY>CONVERSE-12 MUSS 1: a bridge, web user or telnet guest with an admin's call never gets
        the rights, neither at login nor when the list changes """
        self.a.set_roles(admins=['md1ccc', 'md1ddd'])
        claimed = User(self.a, 'MD1CCC')                    # login without may_admin (bridge, web, guest)
        self.assertFalse(self.a.find_login('md1ccc').sysop)
        claimed.say('/ban call md9xyz')
        self.assertIn('Unknown command', claimed.out())
        self.assertIsNone(self.a.guard.banned('call', 'md9xyz', self.clock()))
        self.a.set_roles(admins=['md1ccc', 'md1ddd', 'md1eee'])     # a change of the list lifts nobody unproven
        self.assertFalse(self.a.find_login('md1ccc').sysop)
        proven = Proven(self.a, 'MD1DDD')
        self.assertTrue(self.a.find_login('md1ddd').sysop)
        claimed.out(), proven.out()

    def test_admin_at_login_and_node_sysop_stays(self):
        self.a.set_roles(admins=['MD1CCC'])
        c = Proven(self.a, 'MD1CCC-2')
        s = User(self.a, 'MD1SYS', sysop=True)
        self.a.set_roles(admins=[])
        self.assertFalse(self.a.find_login('md1ccc').sysop)
        self.assertTrue(self.a.find_login('md1sys').sysop)
        c.out(), s.out()

    def test_remote_operator_gives_no_rights_here(self):
        self.b.set_roles(admins=['md2bbb'])
        self.assertFalse(self.a._is_admin('md2bbb'))

    def test_fixed_channel_operator_needs_a_proven_call(self):
        """ SECURITY R42 diff check MUSS 1: the call of a fixed chanop only claimed (bridge, AXIP, telnet
        guest) gives no +o and no OPER to the host links """
        self.a.set_roles(chanops=[('MD1CCC', 5)])
        first = User(self.a, 'MD1DDD', channel=5)
        self.net.pump()
        self.net.wire.clear()
        c = User(self.a, 'MD1CCC', channel=5)              # may_admin False: claimed only
        self.net.pump()
        self.assertFalse(self.a.find_login('md1ccc').channels[5])
        self.assertNotIn('OPER conversd 5 md1ccc', self.wire_from('md1nod'))
        for u in (first, c):
            u.out()

    def test_fixed_channel_operator(self):
        self.a.set_roles(chanops=[('MD1CCC', 5)])
        first = User(self.a, 'MD1DDD', channel=5)          # first on 5: op anyway
        self.net.pump()
        self.net.wire.clear()
        c = Proven(self.a, 'MD1CCC', channel=5)
        self.net.pump()
        self.assertTrue(self.a.find_login('md1ccc').channels[5])
        self.assertIn('OPER conversd 5 md1ccc', self.wire_from('md1nod'))
        d = User(self.a, 'MD1EEE', channel=5)              # not on the list: no op
        self.assertFalse(self.a.find_login('md1eee').channels[5])
        # also with /join
        self.ua.say('/join 5')
        self.assertFalse(self.a.find_login('md1aaa').channels[5])
        self.a.set_roles(chanops=[('md1aaa', 6)])
        self.ua.say('/join 6')
        self.ua.say('/join 7')
        e = User(self.a, 'MD1FFF', channel=6)
        self.assertTrue(self.a.find_login('md1aaa').channels[6])
        for u in (first, c, d, e):
            u.out()

    def test_invalid_roles_are_dropped(self):
        self.a.set_roles(admins=['', None, 'md1aaa'], chanops=[('md1bbb', 'x'), ('md1bbb', -1), 7, ('md1bbb', 3)])
        self.assertEqual((self.a.admins, self.a.chanops), ({'md1aaa'}, {('md1bbb', 3)}))


class TestAudit(_Two):
    """ SECURITY>CONVERSE-12 SOLL 1: /wall and /restart of an operator into the security audit, without text """

    def test_wall_and_restart_audited(self):
        calls = []
        self.a.audit_hook = lambda action, who, **detail: calls.append((action, who, detail))
        self.a.restart_hook = lambda: (True, 'restarted')
        s = User(self.a, 'MD1SYS', sysop=True)
        s.say('/wall Wartung um 20 Uhr')
        s.say('/restart')
        self.assertEqual([c[:2] for c in calls], [('conv_wall', 'md1sys'), ('conv_restart', 'md1sys')])
        self.assertEqual(calls[0][2]['length'], len('Wartung um 20 Uhr'))
        self.assertNotIn('Wartung', repr(calls))                  # never the user text
        # a broken audit does not stop the command
        self.a.audit_hook = lambda *a, **k: (_ for _ in ()).throw(RuntimeError('audit down'))
        self.ua.out()
        with self.assertLogs('PoPT', 'WARNING'):
            s.say('/wall zweite')
        self.assertIn('zweite', self.ua.out())
        s.out()


class TestKickAndPing(_Two):

    def test_kick_local_user(self):
        c = User(self.a, 'MD1CCC')
        self.net.pump()
        self.net.wire.clear()
        c.out(), self.ua.out()
        handle = self.a.kick('md1ccc-2', 'too loud', by='md1sys')
        self.net.pump()
        self.assertIs(handle, c)
        self.assertIn('You were removed from the convers by md1sys: too loud.', c.out())
        self.assertIsNone(self.a.find_login('md1ccc'))
        self.assertIn('md1ccc@md1nod left channel 0', self.ua.out())
        self.assertIn('USER md1ccc md1nod', self.wire_from('md1nod'))
        self.assertIn('/kick md1sys too loud', self.wire_from('md1nod'))
        self.assertFalse(c.say('hello'))                    # the frontend leaves at the next line

    def test_kick_never_a_remote_user(self):
        self.assertIsNone(self.a.kick('md2bbb'))
        self.assertIsNone(self.a.kick('md9zzz'))

    def test_ping_now_and_pong_time(self):
        self.assertEqual(self.a.link_items()[0]['pong_time'], 0.0)
        self.clock.t += 30
        self.assertTrue(self.a.link_ping(self.ida))
        self.assertIn('PING', self.wire_from('md1nod'))
        self.net.pump()
        self.assertEqual(self.a.link_items()[0]['pong_time'], self.clock.t)
        self.assertFalse(self.a.link_ping('no-such-link'))


class TestConsole(_Two):

    def setUp(self):
        super().setUp()
        self.ua.say('/join 5')
        self.ub.say('/join 5')
        self.net.pump()
        self.ua.out(), self.ub.out()
        self.net.wire.clear()

    def test_topic_mode_and_say(self):
        ok, reply = self.a.console('MD1SYS', 'topic 5 Testthema')
        self.net.pump()
        self.assertTrue(ok)
        self.assertIn('Channel topic set on channel 5', reply)
        self.assertEqual(self.a._channels[5].topic, 'Testthema')
        self.assertIn('TOPI', self.wire_from('md1nod'))
        ok, reply = self.a.console('MD1SYS', 'mode 5 +t')
        self.net.pump()
        self.assertIn('t', self.b._channels[5].flags)
        ok, _ = self.a.console('MD1SYS', 'say 5 Achtung, Wartung')
        self.net.pump()
        self.assertIn('<md1sys>: Achtung, Wartung', self.ub.out())
        self.assertIn('<md1sys>: Achtung, Wartung', self.ua.out())
        self.assertNotIn('md1sys', self.a.find_user('md1aaa') and ''.join(
            u['name'] for u in self.a.snapshot()['users']))

    def test_op_from_console(self):
        self.a.console('MD1SYS', 'mode 5 +o md1aaa')
        self.net.pump()
        self.assertTrue(self.a.find_login('md1aaa').channels[5])
        self.assertIn('OPER md1sys 5 md1aaa', self.wire_from('md1nod'))

    def test_invite_from_console(self):
        """ R72 (GUI-2, command line of the window): the console operator joined no channel, _c_invite answered
        "You have not joined channel 5" and nobody got the invitation """
        uc = User(self.a, 'MD1CCC')                 # on this host, not in channel 5
        ud = User(self.b, 'MD2DDD')                 # on the other host
        self.net.pump()
        uc.out(), ud.out()
        members = self.a.count_users(5)
        ok, reply = self.a.console('MD1SYS', 'invite md1ccc 5')
        self.assertTrue(ok)
        self.assertIn('Invitation sent to md1ccc', reply)
        self.assertIn('Please join convers channel 5', uc.out())
        self.assertEqual(self.a.find_login('md1ccc').invitation, 5)
        ok, reply = self.a.console('MD1SYS', 'invite md2ddd 5')
        self.net.pump()
        self.assertIn('Invitation sent to md2ddd@md2nod', reply)
        self.assertIn('Please join convers channel 5', ud.out())
        # the operator stays no user and no member of the channel
        self.assertIsNone(self.a.find_login('md1sys'))
        self.assertNotIn('md1sys', [u['name'] for u in self.a.snapshot()['users']])
        self.assertEqual(self.a.count_users(5), members)

    def test_invite_refused(self):
        uc = User(self.a, 'MD1CCC')
        uc.out()
        for line in ('invite md1ccc', 'invite md1ccc 99', 'invite md1ccc x', 'invite', 'invite md1ccc 5 6'):
            with self.subTest(line=line):
                self.assertFalse(self.a.console('MD1SYS', line)[0])
        self.assertEqual(uc.out(), '')
        self.assertNotEqual(self.a.find_login('md1ccc').invitation, 5)

    def test_refused(self):
        self.assertFalse(self.a.console('MD1SYS', 'quit')[0])
        self.assertFalse(self.a.console('MD1SYS', 'hostname evil')[0])
        self.assertFalse(self.a.console('MD1SYS', 'topic 99 x')[0])     # no such channel
        self.assertFalse(self.a.console('MD1SYS', 'say 5')[0])
        self.assertIsNone(self.a.find_login('md1sys'))


class TestConfig(unittest.TestCase):

    def test_normalize(self):
        c = normalize_converse_cfg({'admins': ['md2bbb-3', 'MD2BBB', 'x!y', 5, '12'],
                                    'chanops': [{'call': 'md3ccc', 'channel': 5}, {'call': 'md3ccc', 'channel': 5},
                                                {'call': 'bad call', 'channel': 1},
                                                {'call': 'MD4DDD', 'channel': True}, 'x']})
        self.assertEqual(c['admins'], ['MD2BBB'])
        self.assertEqual(c['chanops'], [{'call': 'MD3CCC', 'channel': 5}])
        self.assertEqual(normalize_converse_cfg({})['admins'], [])


class TestFacade(unittest.TestCase):

    def setUp(self):
        patcher = patch('cli.cli_main.cliMain.DefaultCLI.__init__', lambda self, conn: None)
        patcher.start()
        self.addCleanup(patcher.stop)
        from cli.LocalConverse import LocalConverse
        self.store = {'cfg': normalize_converse_cfg({})}
        cfg_mock = MagicMock()
        cfg_mock.get_converse_cfg.side_effect = lambda: dict(self.store['cfg'])
        cfg_mock.set_converse_cfg.side_effect = lambda c: self.store.__setitem__('cfg', normalize_converse_cfg(c))
        p2 = patch('cfg.popt_config.POPT_CFG', cfg_mock)
        p2.start()
        self.addCleanup(p2.stop)
        self.sec = MagicMock()
        p3 = patch('core.security.get_security', return_value=self.sec)
        p3.start()
        self.addCleanup(p3.stop)
        handler = MagicMock()
        handler.get_routing_engine.return_value = MagicMock(node_call='MD1NOD')
        self.lc = LocalConverse(handler, clock=Clock())

    def test_set_roles_stores_activates_and_audits(self):
        ok, _ = self.lc.set_roles(admins=['md2bbb-1'], chanops=[{'call': 'md3ccc', 'channel': 5}], who='MD1SYS')
        self.assertTrue(ok)
        self.assertEqual(self.store['cfg']['admins'], ['MD2BBB'])
        self.assertEqual(self.lc.roles()['chanops'], [{'call': 'MD3CCC', 'channel': 5}])
        self.assertEqual(self.lc.engine.admins, {'md2bbb'})
        actions = [c.args[1] for c in self.sec.audit.call_args_list]
        self.assertEqual(actions, ['admin_add', 'chanop_add'])
        self.lc.set_roles(admins=[], who='MD1SYS')
        self.assertEqual(self.lc.engine.admins, set())
        self.assertEqual(self.sec.audit.call_args_list[-1].args[1], 'admin_del')

    def test_guard_rules_setter(self):
        """ Testwache A24: rate limits and filters had no way in but a JSON import """
        self.lc.ban_set('call', 'md9xyz', who='MD1SYS')
        ok, _ = self.lc.set_guard_rules(rates={'rate_user': 25, 'rate_window': 20},
                                        filters=[{'kind': 'word', 'value': 'spamwort'}], who='MD1SYS')
        self.assertTrue(ok)
        guard = self.store['cfg']['guard']
        self.assertEqual((guard['rate_user'], guard['rate_window']), (25, 20))
        self.assertEqual([f['value'] for f in guard['filters']], ['spamwort'])
        self.assertEqual([b['value'] for b in guard['bans']], ['md9xyz'])        # bans kept
        state = self.lc.guard_state()['cfg']
        self.assertEqual((state['rate_user'], len(state['filters'])), (25, 1))  # active at once
        self.assertEqual(self.sec.audit.call_args_list[-1].args[1], 'conv_guard')
        # refused as a whole, nothing stored
        for kw, why in (({'rates': {'rate_user': 5000}}, 'rate_user 0..2000'),
                        ({'rates': {'rate_user': True}}, 'rate_user 0..2000'),
                        ({'rates': {'nope': 1}}, 'unknown nope'),
                        ({'filters': [{'kind': 'word', 'value': 'ok'}, {'kind': 'regex', 'value': '(a+)+'}]},
                         'invalid filter 2')):
            self.assertEqual(self.lc.set_guard_rules(who='MD1SYS', **kw), (False, why))
        self.assertEqual(self.store['cfg']['guard']['rate_user'], 25)
        self.assertEqual(self.lc.set_guard_rules(rates={'rate_user': 25}), (True, 'unchanged'))
        self.assertTrue(self.lc.set_guard_rules(filters=[])[0])
        self.assertEqual(self.store['cfg']['guard']['filters'], [])

    def test_admin_by_call_only_over_ax25(self):
        """ KOORDINATION 22.12.: the admin list by call alone only over AX.25/NET/ROM; over Telnet (virtual
        port) only with the verified SYS login; admin_needs_sys on: always only with SYS; errors: never """
        lc, conn = self.lc, object()
        with patch.object(type(lc), '_ax25_for_sure', return_value=True):
            self.assertEqual([lc._may_admin(conn, p, s) for p, s in ((True, False), (False, False), (False, True))],
                             [True, False, False])
        with patch.object(type(lc), '_ax25_for_sure', return_value=False):          # Telnet, TNC2 emulation, intern
            self.assertEqual([lc._may_admin(conn, True, s) for s in (False, True)], [False, True])
        self.assertTrue(lc.set_admin_needs_sys(True, who='MD1SYS')[0])
        self.assertTrue(lc.admin_needs_sys())
        self.assertIs(self.store['cfg']['admin_needs_sys'], True)
        self.assertEqual(self.sec.audit.call_args_list[-1].args[1], 'admin_needs_sys_on')
        with patch.object(type(lc), '_ax25_for_sure', return_value=True):
            self.assertEqual([lc._may_admin(conn, True, s) for s in (False, True)], [False, True])
        with patch.object(type(lc), '_ax25_for_sure', side_effect=RuntimeError('x')):
            lc.set_admin_needs_sys(False)
            self.assertFalse(lc._may_admin(conn, True, False))               # fail closed

    def test_unclear_way_is_no_ax25_for_the_admin_question(self):
        """ SECURITY>CONVERSE-14 NIT: unclear port = not AX.25 (only SYS), while _on_air keeps 'on the air' """
        from types import SimpleNamespace as NS
        lc = self.lc
        radio = NS()                                    # like AX25Port: no is_virtual_port of its own
        telnet = NS(is_virtual_port=True)
        lc._port_handler = MagicMock()
        cfg = {1: {'parm_PortTyp': 'KISSTCP'}, 2: {'parm_PortTyp': 'TELNET'}, 3: {}, 4: {'parm_PortTyp': 'KISSSER'},
               5: {'parm_PortTyp': 'MESHTASTIC'}, 6: {'parm_PortTyp': 'AXIP'}, 7: {'parm_PortTyp': 'NOSUCH'}}
        ports = {1: radio, 2: telnet, 3: radio, 4: NS(is_virtual_port=False), 5: NS(is_virtual_port=False),
                 6: radio, 7: radio}
        lc._port_handler.get_port_by_index.side_effect = lambda i: ports.get(i)
        from cfg.popt_config import POPT_CFG
        POPT_CFG.get_port_CFG_fm_id.side_effect = lambda i: cfg.get(i)
        cases = {'netrom without circuit': (NS(net_label='NET/ROM', port_id=1), False),
                 'radio port': (NS(port_id=1), True),
                 'telnet port': (NS(port_id=2), False),
                 'no type in config': (NS(port_id=3), False),
                 'serial radio port': (NS(port_id=4), True),
                 'meshtastic': (NS(port_id=5), False),
                 'axip': (NS(port_id=6), False),
                 'unknown type': (NS(port_id=7), False),
                 'unknown port': (NS(port_id=9), False),
                 'no port_id': (NS(), False),
                 'port_id not int': (NS(port_id='1'), False)}
        for name, (conn, want) in cases.items():
            self.assertIs(lc._ax25_for_sure(conn), want, name)
        self.assertTrue(lc._on_air(NS()))                                   # radio boundary: unclear = on air
        lc._port_handler.get_port_by_index.side_effect = RuntimeError('reinit')
        self.assertFalse(lc._ax25_for_sure(NS(port_id=1)))
        POPT_CFG.get_port_CFG_fm_id.side_effect = RuntimeError('cfg')
        lc._port_handler.get_port_by_index.side_effect = lambda i: ports.get(i)
        self.assertFalse(lc._ax25_for_sure(NS(port_id=1)))

    def test_netrom_admin_only_via_a_radio_neighbour(self):
        """ Bug hunt 22.12.: the NET/ROM user call is written by the origin node. By call alone only when the
        neighbour the circuit's frames came from (circuit.rx_peer) is linked on an AX.25 radio port; a
        neighbour over AXIP, no neighbour, an outgoing circuit or any error: only with SYS.
        Review of d0b7b405: the route back to the claimed origin node (l3node) is no proof - a CONREQ over
        an AXIP neighbour may name an origin node whose best route is on a radio port. """
        import threading
        from types import SimpleNamespace as NS
        lc = self.lc
        cfg = {0: {'parm_PortTyp': 'KISSSER'}, 1: {'parm_PortTyp': 'KISSTCP'}, 6: {'parm_PortTyp': 'AXIP'}}
        lc._port_handler = MagicMock()
        lc._port_handler.get_port_by_index.side_effect = lambda i: NS() if i in cfg else None
        from cfg.popt_config import POPT_CFG
        POPT_CFG.get_port_CFG_fm_id.side_effect = lambda i: cfg.get(i)
        radio, axip = NS(port_id=1), NS(port_id=6)
        routes = {'MD2NOD': radio, 'MD3NOD': axip}              # best routes back to the origin nodes
        db = NS(lock=threading.RLock(), iscall=lambda call, *a, **k: (None, routes.get(call), 0))
        lc._port_handler.get_routing_engine.return_value = NS(db=db)

        def session(l3node, rx_peer, port_id=0, outgoing=False):
            return NS(net_label='NET/ROM', port_id=port_id,
                      circuit=NS(l3node=l3node, rx_peer=rx_peer, outgoing=outgoing))
        cases = {'radio neighbour': (session('MD2NOD', radio), True),
                 'neighbour over AXIP': (session('MD3NOD', axip), False),
                 'over AXIP, origin claims a node with a radio route': (session('MD2NOD', axip), False),
                 'unknown neighbour, port 0 fallback': (session('MD9XXX', None, port_id=0), False),
                 'no rx_peer': (session('MD2NOD', None), False),
                 'outgoing circuit': (session('MD2NOD', radio, outgoing=True), False),
                 'no circuit': (NS(net_label='NET/ROM', port_id=0), False)}
        for name, (conn, want) in cases.items():
            self.assertIs(lc._ax25_for_sure(conn), want, name)
        attack = session('MD2NOD', axip)
        self.assertFalse(lc._may_admin(attack, True, False))         # AXIP neighbour: no admin ...
        self.assertTrue(lc._may_admin(attack, True, True))           # ... unless SYS
        class BrokenCircuit:
            outgoing = False

            @property
            def rx_peer(self):
                raise RuntimeError('circuit gone')
        self.assertFalse(lc._ax25_for_sure(NS(net_label='NET/ROM', port_id=0, circuit=BrokenCircuit())))

    def test_needs_sys_switch_lowers_logged_in_admins(self):
        lc = self.lc
        lc.set_roles(admins=['md2bbb'], who='MD1SYS')
        sent = []
        lc.engine.login('h1', 'MD2BBB', sent.append, may_admin=True)
        self.assertTrue(lc.engine.find_login('md2bbb').sysop)
        lc.set_admin_needs_sys(True, who='MD1SYS')
        self.assertFalse(lc.engine.find_login('md2bbb').sysop)
        lc.set_admin_needs_sys(False, who='MD1SYS')
        self.assertFalse(lc.engine.find_login('md2bbb').sysop)            # back only with a new login

    def test_kick_and_ping_unknown(self):
        self.assertEqual(self.lc.kick_user('md9zzz', who='MD1SYS'), (False, 'no such local user'))
        self.assertEqual(self.lc.ping_link('nope'), (False, 'no such partner'))


if __name__ == '__main__':
    unittest.main()
