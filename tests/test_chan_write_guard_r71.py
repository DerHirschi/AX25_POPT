"""
SECURITY>CORE-86 (KOORDINATION R71): channel commands of a client below admin (unknown role: fail closed) only on
connections its own account built (built_by_client = commands.owner_key, R72) or incoming ones - never on a
service channel, never after
our SYS login (cli.sysop_priv) or while it runs (cli._sys_login). chan.send, chan.linkholder, chan.cli_remote,
chan.disconnect, chan.disconnect_all (skips), chan.set_rnr (reachable from the net below admin). Admin and the
local GUI (admin): unchanged. Invented calls MD<n>xxx.
"""
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from core.ui_port import actions as A
from core.ui_port import commands as C
from core.ui_port import comp_port as P
from core.ui_port.clients import ClientRegistry
from core.ui_port.jobs import JobFailed
from log_assert import assert_no_logs


OP = 'account:MD2OPS'       # commands.owner_key of the remote operator below


class Conn:
    def __init__(self, incoming=False, own=False, sysop=False, login_running=False):
        self.is_incoming_conn = incoming
        if own:
            self.auto_login_off = True
            self.built_by_client = OP
        self.cli = SimpleNamespace(sysop_priv=sysop, _sys_login=object() if login_running else None)
        # PRIO 108 (net_chan): an incoming connection of the net operator is one to its account call on the port
        self.my_call_str, self.port_id, self.to_call_str = 'MD2OPS-1', 0, 'MD5ABC'
        self.tx_buf_rawData, self.tx_buf_2send = SimpleNamespace(length=0), []      # nothing waits to go out
        self.sent, self.disco, self.rnr = [], 0, None
        self.cli_remote = True
        self.user_db_ent = None
        self.encoding = 'CP437'

    def send_data(self, data, use_prp=True):
        self.sent.append(data)

    def conn_disco(self):
        self.disco += 1

    def set_RNR(self):
        self.rnr = True

    def unset_RNR(self):
        self.rnr = False

    # the setters (SECURITY>CORE-94, R72)
    parm_PacLen, parm_MaxFrame, modulo = 128, 3, 8
    t2 = None

    def set_T2auto(self, on):
        self.t2 = 'auto' if on else self.t2

    def set_T2var(self, ms):
        self.t2 = ms

    def calc_irtt(self):
        pass

    def set_courtesy(self, on):
        self.courtesy = on

    comp = SimpleNamespace(start=lambda family, force=False, refuse_busy=True: '', stop=lambda: '',
                           snapshot=lambda: {'state': 'on', 'family': 'sp'})


class Base(unittest.TestCase):
    def setUp(self):
        self.conns = {
            1: Conn(own=True),                  # built by a remote operator
            2: Conn(incoming=True),             # a station called us
            3: Conn(),                          # built by admin / CLI (no mark)
            4: Conn(own=True, sysop=True),      # own, but logged in with SYS
            5: Conn(incoming=True, login_running=True),
            11: Conn(own=True),                 # service channel
        }
        self.disco_all = mock.Mock()
        self.core = SimpleNamespace(get_all_connections=lambda: self.conns, ui_clients=ClientRegistry(),
                                    connection_manager=SimpleNamespace(disco_all_Conn=self.disco_all),
                                    ui_events=None,
                                    api=SimpleNamespace(get_stat_calls_fm_port=lambda port_id: ['MD2OPS-1']))
        # the peer's CLI rights come from the UserDB: a plain user here (tests/test_net_chan_prio108 tests the rule)
        p = mock.patch('core.ui_port.net_chan._peer_level', return_value='basic')
        p.start()
        self.addCleanup(p.stop)
        from core.ui_port import net_chan
        net_chan.reset_for_tests()
        self.addCleanup(net_chan.reset_for_tests)
        reg = self.core.ui_clients
        self.op = reg.register('net', 'operator', 'MD2OPS').id
        self.admin = reg.register('net', 'admin', 'MD2ADM').id
        self.local = reg.register('local', 'admin').id
        self.sec = mock.Mock()
        p = mock.patch('core.security.get_security', return_value=self.sec)
        p.start()
        self.addCleanup(p.stop)
        C._WRITE_THROTTLE._last.clear()
        C._WRITE_THROTTLE_AUDIT._last.clear()

    ALLOWED, DENIED = (1, 2), (3, 4, 5, 11)

    def calls(self):
        return {
            'chan.send': lambda c, ch: A._chan_send(self.core, c, ch_id=ch, text='hi', encoding='', use_prp=False),
            'chan.linkholder': lambda c, ch: A._chan_linkholder(self.core, c, ch_id=ch, on=False, interval_min=0,
                                                                text=None),
            'chan.cli_remote': lambda c, ch: A._chan_cli_remote(self.core, c, ch_id=ch, on=False),
            'chan.disconnect': lambda c, ch: A._chan_disconnect(self.core, c, ch_id=ch),
            'chan.set_rnr': lambda c, ch: C._chan_set_rnr(self.core, c, ch_id=ch, on=True),
            'chan.set_t2': lambda c, ch: A._chan_set_t2(self.core, c, ch_id=ch, ms=0, auto=True),
            'chan.set_paclen': lambda c, ch: A._chan_set_paclen(self.core, c, ch_id=ch, pac_len=64),
            'chan.set_maxframe': lambda c, ch: A._chan_set_maxframe(self.core, c, ch_id=ch, max_frame=1),
            'chan.set_courtesy': lambda c, ch: A._chan_set_courtesy(self.core, c, ch_id=ch, mode='off'),
            'conn.comp_set': lambda c, ch: P._comp_set(self.core, c, ch_id=ch, on=False, family=None),
        }


class TestRule(Base):
    def test_operator_only_own_and_incoming(self):
        for name, call in self.calls().items():
            for ch in self.ALLOWED:
                with self.subTest(name, ch=ch), assert_no_logs(self, 'PoPT', 'WARNING'):
                    call(self.op, ch)
            for ch in self.DENIED:
                with self.subTest(name, ch=ch), self.assertRaises(JobFailed) as ex, self.assertLogs('PoPT'):
                    C._WRITE_THROTTLE._last.clear()
                    call(self.op, ch)
                self.assertIn(C.WRITE_DENIED, str(ex.exception))
        self.assertEqual(self.conns[3].sent, [])
        self.assertEqual(self.conns[3].disco, 0)
        self.assertIsNone(self.conns[11].rnr)
        self.assertTrue(self.conns[4].cli_remote)
        for ch in self.DENIED:                                      # the setters left them alone (CORE-94)
            conn = self.conns[ch]
            self.assertEqual((conn.parm_PacLen, conn.parm_MaxFrame, conn.t2, hasattr(conn, 'courtesy')),
                             (128, 3, None, False))
        self.assertEqual((self.conns[1].parm_PacLen, self.conns[1].parm_MaxFrame, self.conns[1].t2), (64, 1, 'auto'))

    def test_admin_and_local_gui_unchanged(self):
        for client in (self.admin, self.local):
            for name, call in self.calls().items():
                for ch in self.ALLOWED + self.DENIED:
                    with self.subTest(name, client=client, ch=ch):
                        call(client, ch)
        self.assertEqual(len(self.conns[3].sent), 2)
        self.assertEqual(self.conns[11].disco, 2)

    def test_unknown_client_fail_closed(self):
        for client in ('net999', None, ''):
            with self.subTest(client), self.assertRaises(JobFailed), self.assertLogs('PoPT'):
                C._WRITE_THROTTLE._last.clear()
                A._chan_send(self.core, client, ch_id=3, text='x', encoding='', use_prp=False)
        with self.assertRaises(JobFailed), self.assertLogs('PoPT'):        # PRIO 108: no account, no channel
            C._WRITE_THROTTLE._last.clear()
            A._chan_send(self.core, 'net999', ch_id=2, text='x', encoding='', use_prp=False)

    def test_audit_and_throttle(self):
        with self.assertLogs('PoPT', 'WARNING') as cm:
            for _ in range(3):
                with self.assertRaises(JobFailed):
                    A._chan_send(self.core, self.op, ch_id=3, text='x', encoding='', use_prp=False)
        self.assertEqual(len(cm.output), 1)
        self.assertEqual(self.sec.audit.call_count, 1)
        args, kw = self.sec.audit.call_args
        self.assertEqual(args, ('gui', 'chan_write_denied'))
        self.assertEqual((kw['call'], kw['command'], kw['channel']), ('MD2OPS', 'chan.send', 3))

    def test_disconnect_all_below_admin_skips(self):
        A._chan_disconnect_all(self.core, self.op)
        self.disco_all.assert_not_called()
        self.assertEqual({ch: c.disco for ch, c in self.conns.items()}, {1: 1, 2: 1, 3: 0, 4: 0, 5: 0, 11: 0})
        A._chan_disconnect_all(self.core, self.admin)
        self.disco_all.assert_called_once_with()

    def test_check_error_fails_closed(self):
        class Bad:
            is_incoming_conn = True

            @property
            def cli(self):
                raise RuntimeError('x')
        bad = Bad()
        self.assertEqual(C.write_refusal(bad, 1, OP), 'check failed')

    def test_auto_login_off_alone_frees_nothing(self):
        """ KANN 2 (KOORDINATION R71): only built_by_client frees; auto_login_off has other setters (the CLI) """
        conn = self.conns[3]
        conn.auto_login_off = True
        self.assertEqual(C.write_refusal(conn, 3, OP), 'not built by this client')
        conn.built_by_client = ''
        self.assertTrue(C.write_refusal(conn, 3, OP))
        conn.built_by_client = OP
        self.assertEqual(C.write_refusal(conn, 3, OP), '')

    def test_other_operator_refused(self):
        """ R72 (SECURITY>CORE-91): operator B never uses the connection operator A built; incoming stay open """
        other = self.core.ui_clients.register('net', 'operator', 'MD4OTH').id
        for name, call in self.calls().items():
            with self.subTest(name), self.assertRaises(JobFailed), self.assertLogs('PoPT'):
                C._WRITE_THROTTLE._last.clear()
                call(other, 1)
            with self.assertRaises(JobFailed), self.assertLogs('PoPT'):
                C._WRITE_THROTTLE._last.clear()
                call(other, 2)              # PRIO 108: incoming from the net only to the own account call
        self.assertEqual(self.conns[1].sent, [])
        A._chan_disconnect_all(self.core, other)
        self.assertEqual(self.conns[1].disco, 0)

    def test_same_account_after_reconnect(self):
        """ the account, not the client id: a new login of the same account keeps its connections """
        again = self.core.ui_clients.register('net', 'operator', 'md2ops').id
        self.assertNotEqual(again, self.op)
        self.assertEqual(C.owner_key(self.core, again), OP)
        A._chan_send(self.core, again, ch_id=1, text='hi', encoding='', use_prp=False)
        self.assertEqual(len(self.conns[1].sent), 1)

    def test_owner_key(self):
        loc = self.core.ui_clients.register('local', 'operator').id
        self.assertEqual(C.owner_key(self.core, loc), f'client:{loc}')     # a local client has no account
        self.assertEqual(C.owner_key(self.core, 'net999'), '')
        self.assertEqual(C.owner_key(self.core, None), '')
        self.assertFalse(C._built_by(SimpleNamespace(built_by_client=''), ''))

    def test_remote_sysop_login_closed(self):
        """ SECURITY>CORE-89 SOLL 1: the other station logged in with SYS here """
        conn = self.conns[2]
        conn.cli._BaycomAuth_srv = SimpleNamespace(is_auth=True)
        self.assertEqual(C.write_refusal(conn, 2, OP), 'remote sysop login')
        conn.cli._BaycomAuth_srv = SimpleNamespace(is_auth=False)
        self.assertEqual(C.write_refusal(conn, 2, OP), '')

    def test_rnr_both_ways(self):
        """ SECURITY>CORE-88 2: lifting a foreign RNR is refused too """
        self.conns[3].rnr = True
        with self.assertRaises(JobFailed), self.assertLogs('PoPT'):
            C._chan_set_rnr(self.core, self.op, ch_id=3, on=False)
        self.assertIs(self.conns[3].rnr, True)
        C._chan_set_rnr(self.core, self.op, ch_id=1, on=False)
        self.assertIs(self.conns[1].rnr, False)

    def test_commands_take_the_client(self):
        for name in ('chan.send', 'chan.linkholder', 'chan.cli_remote', 'chan.disconnect', 'chan.disconnect_all',
                     'chan.set_rnr'):
            self.assertTrue(C.COMMANDS[name].with_client, name)


class TestSetRnrOverTheNet(unittest.TestCase):
    """ chan.set_rnr is the one of them a remote operator reaches: the real way (NetSession -> dispatch -> job) """
    def setUp(self):
        import threading
        from core.ui_port.client import NetSession
        from tests.test_ui_port_s2_facade import Conn as FConn, Rec, fake_core
        self.tasker = __import__('tests.test_ui_port_s2_facade', fromlist=['tasker_round']).tasker_round
        own, fwd, svc, inc = FConn(3), FConn(4), FConn(11), FConn(5)
        own.is_incoming_conn = fwd.is_incoming_conn = svc.is_incoming_conn = False
        inc.is_incoming_conn = True
        fwd.cli = SimpleNamespace(sysop_priv=False, _sys_login=None)
        for c in (own, fwd, svc, inc):          # PRIO 108 (net_chan): incoming to the operator's account call
            c.my_call_str, c.port_id, c.to_call_str, c.cli_type = 'MD2OPS', 0, 'MD5ABC', 'USER'
        p = mock.patch('core.ui_port.net_chan._peer_level', return_value='basic')
        p.start()
        self.addCleanup(p.stop)
        self.conns = {3: own, 4: fwd, 11: svc, 5: inc}
        self.core = fake_core(dict(self.conns))
        self.core.api = SimpleNamespace(get_stat_calls_fm_port=lambda port_id: ['MD2OPS'])
        self.addCleanup(self.core.ui_jobs.stop, 2.0)
        self.core.ui_tasker_thread = threading.current_thread()
        self.op = NetSession(self.core, 'operator', 'MD2OPS')
        self.admin = NetSession(self.core, 'admin', 'MD2ADM')
        own.built_by_client = svc.built_by_client = C.owner_key(self.core, self.op.client_id)    # the operator's
        self.rec = Rec()
        self.op.subscribe(self.rec, kinds={'job_done'})
        self.admin.subscribe(self.rec, kinds={'job_done'})
        p = mock.patch('core.security.get_security', return_value=mock.Mock())
        p.start()
        self.addCleanup(p.stop)
        C._WRITE_THROTTLE._last.clear()
        C._WRITE_THROTTLE_AUDIT._last.clear()

    def run_job(self, client, ch, on):
        client.call('chan.set_rnr', ch_id=ch, on=on)
        self.tasker(self.core)
        return [f for k, f in self.rec.got if k == 'job_done'][-1]

    def test_operator(self):
        for ch, on in ((3, True), (3, False), (5, True)):
            with self.subTest(ch=ch, on=on):
                self.assertTrue(self.run_job(self.op, ch, on)['ok'])
        self.assertIs(self.conns[3].is_RNR, False)
        self.assertIs(self.conns[5].is_RNR, True)
        for ch in (4, 11):
            for on in (True, False):
                with self.subTest(ch=ch, on=on), self.assertLogs('PoPT', 'WARNING'):
                    C._WRITE_THROTTLE._last.clear()
                    done = self.run_job(self.op, ch, on)
                self.assertFalse(done['ok'])
        self.assertIs(self.conns[4].is_RNR, False)
        self.assertIs(self.conns[11].is_RNR, False)

    def test_refusal_reaches_the_gui_translated(self):
        """ KOORDINATION>CORE-148 5: the job_done of the refused chan.set_rnr (sent with core_call, no waiter)
        shows in the monitor of the operator's GUI, in its language - not in the GUI of another client """
        from gui.guiMain.ui_events_tk import TkUiCollector
        with self.assertLogs('PoPT', 'WARNING'):
            done = self.run_job(self.op, 4, True)
        self.assertIn(C.WRITE_DENIED, done['error'])
        for lang, want in ((0, 'Nur ein admin darf'), (1, 'Only an admin may')):
            shown = []
            gui = SimpleNamespace(ui_client=self.op, sysMsg_to_monitor=shown.append)
            collector = TkUiCollector.__new__(TkUiCollector)
            collector._gui, collector.job_waiters = gui, {}
            with mock.patch('cfg.popt_config.POPT_CFG.get_guiCFG_language', return_value=lang):
                TkUiCollector._ev_job_done(collector, dict(done))
                other = SimpleNamespace(ui_client=self.admin, sysMsg_to_monitor=shown.append)
                collector._gui = other                              # another client's GUI: nothing
                TkUiCollector._ev_job_done(collector, dict(done))
            self.assertEqual(len(shown), 1, shown)
            self.assertTrue(shown[0].startswith(want), shown)
            self.assertNotIn('only admin:', shown[0])

    def test_after_sysop_login_refused(self):
        self.conns[3].cli = SimpleNamespace(sysop_priv=True, _sys_login=None)
        with self.assertLogs('PoPT', 'WARNING'):
            self.assertFalse(self.run_job(self.op, 3, True)['ok'])

    def test_admin_everywhere(self):
        for ch in (3, 4, 11, 5):
            with self.subTest(ch=ch):
                self.assertTrue(self.run_job(self.admin, ch, True)['ok'])
        self.assertTrue(all(c.is_RNR for c in self.conns.values()))


class TestPrpAndRouting(Base):
    """ R72 F2: the PRP handshake / disconnect of a link check its owner like chan.*; F3: node links and L4
    circuits only for admin (KOORDINATION) """
    def prp(self):
        return SimpleNamespace(uid='u1', is_handshake=True, manual_handshake=mock.Mock(return_value=True),
                               cmd_disco=mock.Mock())

    def test_prp_handshake_and_disco(self):
        from prp import prp_ui_port as PU
        for ch in self.ALLOWED + self.DENIED:
            prp = self.prp()
            with self.subTest(ch=ch), mock.patch.object(PU, '_target', return_value=prp):
                for fnc in (PU._handshake, PU._disco):
                    if ch in self.DENIED:
                        with self.assertRaises(JobFailed) as ex, self.assertLogs('PoPT'):
                            C._WRITE_THROTTLE._last.clear()
                            fnc(self.core, self.op, ch_id=ch, uid='u1')
                        self.assertIn(C.WRITE_DENIED, str(ex.exception))
                    else:
                        fnc(self.core, self.op, ch_id=ch, uid='u1')
                    fnc(self.core, self.admin, ch_id=ch, uid='u1')         # admin: everywhere
                self.assertEqual(prp.manual_handshake.call_count, 1 if ch in self.DENIED else 2)

    def test_prp_chan_handshake(self):
        from prp import prp_ui_port as PU
        prp = SimpleNamespace(uid='u1')
        with mock.patch.object(PU, 'link_prp', return_value=prp), self.assertRaises(JobFailed) as ex, \
                self.assertLogs('PoPT'):
            PU._chan_handshake(self.core, self.op, ch_id=3, uid='u1')
        self.assertIn(C.WRITE_DENIED, str(ex.exception))

    def test_routing_links_admin_only(self):
        from core.ui_port import areas
        areas.load()
        for name in ('routing.disconnect', 'routing.circuit_disc'):
            self.assertEqual(C.COMMANDS[name].role, 'admin', name)


class TestNetReach(unittest.TestCase):
    """ SECURITY>CORE-88 1/4: the net below admin reaches no local_only command; of the commands on a channel only
    these reach it (a new one has to be decided here) - since PRIO 108 the QSO commands, with the rule and limits of
    core/ui_port/net_chan.py (tests/test_net_chan_prio108.py) """
    NET_CHANNEL_COMMANDS = {'chan.bell_ack', 'chan.set_rnr',
                            'chan.send', 'chan.disconnect', 'chan.disconnect_all', 'chan.linkholder', 'chan.cli_remote',
                            'chan.connect',     # PRIO 108 c: its own rule, net_chan.connect_refusal
                            # A12 / CORE-495: the shared pre-write text - sends nothing on the link; from the net
                            # below admin history._pre_check takes net_chan.net_chan_refusal (the rule of
                            # check_writable) and its own bucket (PRE_SETS_PER_MIN), channel 0 never
                            'pre.set'}
    # (the four link setters and conn.comp_set stay local only, KOORDINATION 27.12.)

    @classmethod
    def setUpClass(cls):
        import core.ui_port  # noqa: F401  registers the core's facade
        from core.ui_port import areas
        failed = {k: v for k, v in areas.load().items() if v}
        if failed:
            raise AssertionError(f'area modules not loaded: {failed}')

    def test_local_only_refused_below_admin(self):
        from core.ui_port import net_admin
        from core.ui_port.commands import CommandRefused, check
        names = [n for n, c in C.COMMANDS.items() if c.local_only and c.role != 'admin']
        self.assertIn('ui.send', names)
        self.assertIn('qso.note', names)
        for name in names:
            for role in ('viewer', 'operator'):
                with self.subTest(name, role=role), self.assertRaises(CommandRefused) as ex:
                    check('net', role, name, {})            # refused before its arguments are looked at
                text = str(ex.exception)
                self.assertTrue(net_admin.LOCAL_TEXT in text or 'needs role' in text, text)

    # a command below admin with a channel that only reads or notes (no check of the connection's owner)
    CHANNEL_READERS = frozenset({'chan.bell_ack', 'qso.note'})

    def test_channel_setters_checked(self):
        """ SECURITY>CORE-94: every command below admin that takes ch_id gets the caller (with_client) for
        check_writable - a new one must be added to the check or to CHANNEL_READERS on purpose """
        bare = {n for n, c in C.COMMANDS.items() if c.role != 'admin' and 'ch_id' in c.args and not c.with_client}
        self.assertEqual(bare, set(self.CHANNEL_READERS))

    def test_net_channel_commands_known(self):
        self.assertGreater(len(C.COMMANDS), 150)                    # the area modules are there too
        reach = {n for n, c in C.COMMANDS.items() if not c.local_only and c.role != 'admin'
                 and (n.startswith('chan.') or 'ch_id' in c.args)}
        self.assertEqual(reach, self.NET_CHANNEL_COMMANDS)
        import inspect
        from core.ui_port import conn_port
        self.assertIn('net_chan.connect_refusal(', inspect.getsource(conn_port._chan_connect))


if __name__ == '__main__':
    unittest.main()
