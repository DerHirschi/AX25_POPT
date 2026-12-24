"""
R52 fixes of the RNR courtesy (DEV-Testwache PRUEF_R52_RNR_1de4f6e43, decisions KOORDINATION; spec
doc/protokolle/AX25_RNR_HOEFLICHKEIT.md 3.1, 3.2, 3.4, 3.5):
- RNR-1: request_rnr(on, reason) / set_busy(reason, on) with swapped arguments fail with TypeError.
- RNR-2: a poll and the start or end of the courtesy in the same loop: the RNR / RR keeps the F.
- RNR-3: frames our digi repeats under a digi SSID or a digi alias do not count as foreign traffic.
- decision 2: leaving information transfer (DISC, DM, N2, own link reset) drops every busy reason, sends nothing.
- decision 3: set_busy from another thread while the port loop runs goes there as a port job.
Calls MD<n>xxx: MD1AAA own station, MD1BBB the peer, MD2DIG own digi station, MD3OTH / MD4OTH other stations.
"""
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_l3.rnr_courtesy import frame_is_ours
from ax25.ax25_ports.ax25Port import AX25Port
from tests.test_ax25_fbb_live_2212 import _frame, setUpModule, tearDownModule  # noqa: F401
from tests.test_ax25_rnr_courtesy_r43 import _Base


class TestSwappedArguments(_Base):
    """ RNR-1: the order of the code stays; a swapped call fails loudly instead of a reason named 'False' """

    def test_request_rnr_swapped(self):
        link = self.link()
        with self.assertRaises(TypeError):
            link.c.request_rnr('user', False)
        self.assertEqual(link.c.busy_reasons(), ())

    def test_set_busy_swapped(self):
        link = self.link()
        with self.assertRaises(TypeError):
            link.c.set_busy(True, 'ft')
        self.assertEqual(link.c.busy_reasons(), ())

    def test_right_order_works(self):
        link = self.link()
        link.c.request_rnr(True, 'digi')
        link.c.request_rnr(1)
        self.assertEqual(link.c.busy_reasons(), ('app', 'digi'))
        link.c.request_rnr(False, 'digi')
        link.c.request_rnr(0)
        self.assertEqual(link.c.busy_reasons(), ())


class TestFinalKept(_Base):
    """ RNR-2: the busy change replaces the S frame answer that waits; it keeps the F of that answer """

    def test_poll_then_courtesy_ends(self):
        link = self.link()
        link.run(1.0, [self.peer_i(link, 0, t=0.5)])
        self.heard_at(link, (1.5,), 2.0)
        start = len(link.out)
        link.c.handle_rx(_frame('RR', nr=0, pf=True, cmd=True))
        link.c.set_busy('courtesy', False)
        link._flush()
        sent = [(o[1], o[4], o[5]) for o in link.out[start:]]
        self.assertEqual(sent, [('RR', True, False)], 'the answer to the poll keeps its F')

    def test_poll_then_courtesy_starts(self):
        link = self.link()
        link.run(1.0, [self.peer_i(link, 0, t=0.5)])
        start = len(link.out)
        link.c.handle_rx(_frame('RR', nr=0, pf=True, cmd=True))
        link.c.courtesy_heard()
        link._flush()
        sent = [(o[1], o[4], o[5]) for o in link.out[start:]]
        self.assertEqual(sent, [('RNR', True, False)])

    def test_without_poll_no_f(self):
        link = self.link()
        link.run(1.0, [self.peer_i(link, 0, t=0.5)])
        link.run(4.0)
        start = len(link.out)
        link.c.courtesy_heard()
        link._flush()
        self.assertEqual([(o[1], o[4]) for o in link.out[start:]], [('RNR', False)])


class TestLeaveInformationTransfer(_Base):
    """ decision 2 (spec 3.5): DISC, DM, N2, own link reset - every reason goes, nothing is sent for them """

    def test_disc_of_the_peer(self):
        link = self.link()
        link.run(1.0, [self.peer_i(link, 0, t=0.5)])
        link.c.set_busy('ft', True)
        link.c.set_busy('user', True)
        self.heard_at(link, (1.5,), 2.0)
        start = len(link.out)
        link.run(3.0, [(2.5, _frame('DISC', pf=True, cmd=True))])
        self.assertEqual(link.c.busy_reasons(), ())
        self.assertFalse(link.c.is_RNR)
        self.assertNotIn('RR', [o[1] for o in link.out[start:]])
        self.assertNotIn('RNR', [o[1] for o in link.out[start:]])

    def test_n2_failure_link_given_up(self):
        link = self.link()
        link.run(1.0, [self.peer_i(link, 0, t=0.5)])
        link.c.set_busy('app', True)
        link.c.handle_link_lost()
        link.c.change_l3_state(4)               # as the state table after the DISC
        self.assertEqual(link.c.busy_reasons(), ())
        self.assertFalse(link.c.is_RNR)

    def test_own_link_reset_keeps_the_session_reasons(self):
        """ own reset (FRMR, N2 polls without final): the session goes on, only 'courtesy' goes (spec 3.5) """
        link = self.link()
        link.run(1.0, [self.peer_i(link, 0, t=0.5)])
        link.c.set_busy('app', True)
        self.heard_at(link, (1.5,), 2.0)
        self.assertEqual(link.c.busy_reasons(), ('app', 'courtesy'))
        link.c.link_reset_own(why='test')
        link.c.change_l3_state(2)               # as the state table
        self.assertEqual(link.c.busy_reasons(), ('app',))
        self.assertTrue(link.c.is_RNR)

    def test_waiting_request_dropped(self):
        link = self.link()
        link.c.set_busy('ft', True)
        link.c.__dict__.setdefault('_rnr_wish', {})['digi'] = True     # a request still waiting for the loop
        link.c.change_l3_state(4)
        link.c._rnr_now('digi')
        self.assertEqual(link.c.busy_reasons(), ())

    def test_own_reset_given_up(self):
        """ R52-RNR-4: the own reset in state 2 is given up (state 1/0): all reasons go """
        link = self.link()
        link.run(1.0, [self.peer_i(link, 0, t=0.5)])
        link.c.set_busy('app', True)
        link.c.link_reset_own(why='test')
        link.c.change_l3_state(2)
        link.c.change_l3_state(1)
        self.assertEqual(link.c.busy_reasons(), ())
        self.assertFalse(link.c.is_RNR)

    def test_reset_by_the_peer_keeps_ft(self):
        """ unchanged: the link stays in information transfer (spec 3.5 second point) """
        link = self.link()
        link.run(1.0, [self.peer_i(link, 0, t=0.5)])
        link.c.set_busy('ft', True)
        link.run(3.0, [(2.5, _frame('SABM', pf=True, cmd=True))])
        self.assertEqual(link.c.busy_reasons(), ('ft',))


class TestOtherThread(_Base):
    """ decision 3 (spec 3.1): reasons and S frame buffer only in the port thread """

    def test_gui_thread_goes_through_the_port_job(self):
        link = self.link()
        port = link.c.own_port
        jobs = []
        loop_thread = threading.Thread(target=lambda: None)
        with mock.patch.object(port, '_port_thread', create=True, new=lambda: loop_thread), \
                mock.patch.object(port, '_loop_is_running', True, create=True), \
                mock.patch.object(port, 'request_conn_task', create=True,
                                  new=lambda conn, fn, args=(), key=None: jobs.append((fn, args)) or True):
            link.c.set_RNR()
            self.assertEqual(link.c.busy_reasons(), (), 'not set in the calling thread')
            self.assertEqual(len(jobs), 1)
        fn, args = jobs[0]
        fn(*args)                                   # the port loop runs it
        self.assertEqual(link.c.busy_reasons(), ('user',))

    def test_port_thread_at_once(self):
        link = self.link()
        port = link.c.own_port
        me = threading.current_thread()
        with mock.patch.object(port, '_port_thread', create=True, new=lambda: me), \
                mock.patch.object(port, '_loop_is_running', True, create=True):
            link.c.set_busy('ft', True)
        self.assertEqual(link.c.busy_reasons(), ('ft',))


class TestOwnDigi(unittest.TestCase):
    """ RNR-3 (spec 3.2 rules 1/4): frame_is_ours asks the port's digi decision for via calls """

    @staticmethod
    def frame(vias):
        conf = {'via_calls_str_c_bit': vias}
        return SimpleNamespace(from_call=SimpleNamespace(call_str='MD3OTH'), to_call=SimpleNamespace(call_str='MD4OTH'),
                               get_frame_conf=lambda: conf)

    def test_digi_ssid_and_alias_ours(self):
        mine = {'MD2DIG-2', 'MD2ALI'}.__contains__
        self.assertTrue(frame_is_ours(self.frame([('MD2DIG-2', False)]), frozenset(), mine))
        self.assertTrue(frame_is_ours(self.frame([('MD2ALI', True)]), frozenset(), mine), 'our repeat heard back')
        self.assertFalse(frame_is_ours(self.frame([('MD5DIG', False)]), frozenset(), mine))
        self.assertFalse(frame_is_ours(self.frame([('MD2DIG-2', False)]), frozenset()), 'without the digi check')

    def test_port_digi_decision(self):
        digi_cfg = {'MD2DIG': {'digi_enabled': True, 'digi_ssids': [2], 'digi_alias': 'MD2ALI'},
                    'MD7OFF': {'digi_enabled': False, 'digi_alias': 'MD7ALI'}}
        port = SimpleNamespace(port_id=0)
        with mock.patch('ax25.ax25_ports.ax25Port.POPT_CFG') as cfg:
            cfg.get_digi_CFG.return_value = digi_cfg
            own_digi = AX25Port._courtesy_own_digi(port)
        self.assertTrue(own_digi('MD2DIG-2'))
        self.assertTrue(own_digi('MD2ALI'))
        self.assertTrue(own_digi('MD2DIG'))
        self.assertFalse(own_digi('MD2DIG-3'), 'SSID not in digi_ssids: another device of that call')
        self.assertFalse(own_digi('MD7ALI'), 'digi switched off')
        self.assertFalse(own_digi('MD5DIG'))


if __name__ == '__main__':
    unittest.main()
