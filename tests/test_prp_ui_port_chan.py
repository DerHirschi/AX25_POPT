"""
R56 step 2b (KOORDINATION>PRP-58, option b of 25.12.): what the side bar and the monitor tab read through the facade,
against real PRPremote pairs (tests/test_prp_ui_port._Step1):

    prp.chan_states     every PRP link of a user channel, 'listed' says whether the station list takes it
    prp.chan_handshake  the manual handshake of the side bar - user channel only, not twice, throttled
    prp.state_update    own_only: the own states, nothing sent
    prp.mon_lines       the remote monitor frames of the link (prp/prp_mon_ring.py), no AXIP address
Calls MD<n>xxx, RFC 5737 addresses.
"""
import datetime
import unittest

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
import prp.prp_ui_port as P
import prp.prp_ui_port_admin as A
from core.ui_port import COMMANDS, QUERIES
from core.ui_port.jobs import JobFailed
from core.ui_port.plain import thaw
from core.ui_port.streams import unpack
from prp.prp_mon_ring import MonRing
from tests.test_prp_ui_port import _Step1


class _Chan(_Step1):
    def setUp(self):
        super().setUp()
        snap = QUERIES['prp.chan_states']
        self.addCleanup(setattr, snap, 'refresh_s', snap.refresh_s)
        snap.refresh_s = 0.0
        self.addCleanup(P._CHAN_HS.clear)
        self.uid = str(self.a.prp.uid)

    def chan_rows(self):
        from test_ui_port_s2_facade import tasker_round
        tasker_round(self.core)
        return thaw(self.client('admin').query('prp.chan_states'))


class TestChanStates(_Chan):
    def test_every_link_of_a_user_channel(self):
        rows = self.chan_rows()
        self.assertEqual(set(rows), {'1', '2'}, 'both sides: the side bar shows any PRP link')
        row = rows['1']
        self.assertEqual((row['uid'], row['listed'], row['handshake'], row['hs_pending']),
                         (self.uid, True, False, False))
        self.assertIn('cli_esc', row['own'])
        self.assertNotIn('admin_ok', row, 'no admin client made for the side bar')
        self.assertFalse(rows['2']['listed'], 'the node side controls nothing: not in the station list')

    def test_service_channel_left_out(self):
        from cfg.constant import SERVICE_CH_START
        self.a.ch_index = SERVICE_CH_START
        self.assertNotIn('1', self.chan_rows())

    def test_role(self):
        self.assertEqual((QUERIES['prp.chan_states'].role, QUERIES['prp.chan_states'].local_only), ('admin', True))


class TestChanHandshake(_Chan):
    def test_starts_the_handshake_not_twice(self):
        self.assertTrue(self.run_cmd('prp.chan_handshake', role='operator')['ok'])
        self.pump()
        self.assertTrue(self.a.prp.is_handshake)
        P._CHAN_HS.clear()
        with self.assertRaises(JobFailed) as ctx:
            P._chan_handshake(self.core, None, 1, self.uid)
        self.assertIn('done or running', str(ctx.exception))

    def test_throttle(self):
        P._CHAN_HS[1] = __import__('time').monotonic()
        with self.assertRaises(JobFailed) as ctx:
            P._chan_handshake(self.core, None, 1, self.uid)
        self.assertIn('wait', str(ctx.exception))
        self.assertFalse(self.a.prp.is_handshake_pending, 'nothing started')
        P._CHAN_HS[1] -= P.CHAN_HS_MIN_S
        P._chan_handshake(self.core, None, 1, self.uid)
        self.assertTrue(self.a.prp.is_handshake_pending or self.a.prp.is_handshake)

    def test_refused(self):
        from cfg.constant import SERVICE_CH_START
        with self.assertRaises(JobFailed):
            P._chan_handshake(self.core, None, 1, 'MD9XXX-other')                 # station changed
        with self.assertRaises(JobFailed):
            P._chan_handshake(self.core, None, 7, self.uid)                       # no PRP there
        with self.assertRaises(ValueError):
            P._chan_handshake(self.core, None, -1, self.uid)
        for ch in (0, SERVICE_CH_START, SERVICE_CH_START + 5):
            self.core.conns[ch] = self.a
            with self.subTest(ch=ch), self.assertRaises(JobFailed) as ctx:
                P._chan_handshake(self.core, None, ch, self.uid)
            self.assertIn('user channel', str(ctx.exception))
            del self.core.conns[ch]
        self.a.ch_index = SERVICE_CH_START
        with self.assertRaises(JobFailed) as ctx:
            P._chan_handshake(self.core, None, 1, self.uid)
        self.assertIn('user channel', str(ctx.exception))
        self.assertEqual(P._CHAN_HS, {}, 'a refusal does not count against the throttle')

    def test_unlisted_link_takes_the_handshake_only(self):
        """ KOORDINATION option b: the node side (not in the station list) - handshake yes, nothing else """
        b_ch, b_uid = int(self.b.ch_index), str(self.b.prp.uid)
        P._chan_handshake(self.core, None, b_ch, b_uid)
        self.assertTrue(self.b.prp.is_handshake_pending or self.b.prp.is_handshake)
        with self.assertRaises(JobFailed):
            P._target(self.core, b_ch, b_uid)                                 # the other commands: refused

    def test_no_login_after_it(self):
        """ SECURITY 25.12.: the handshake only - an auto login configured for the call does not follow """
        self.a.prp._rights.get_prp_auto_login = lambda call: True
        P._chan_handshake(self.core, None, 1, self.uid)
        self.pump(20)
        self.assertTrue(self.a.prp.is_handshake)
        self.assertFalse(self.a.prp.get_rem_state_by_key('login_ok'), 'no login')
        self.assertFalse(self.a.prp.no_auto_login_once, 'only for that handshake')

    def test_admin_handshake_keeps_its_auto_login(self):
        self.a.prp._rights.get_prp_auto_login = lambda call: True
        self.assertTrue(self.run_cmd('prp.handshake', role='operator')['ok'])
        self.pump(20)
        self.assertTrue(self.a.prp.get_rem_state_by_key('login_ok'), 'counter-check: the login does follow')

    def test_role(self):
        cmd = COMMANDS['prp.chan_handshake']
        self.assertEqual((cmd.role, cmd.local_only), ('operator', True))


class TestOwnOnly(_Chan):
    def test_own_states_set_nothing_sent(self):
        self.handshake()
        sent = []
        self.a.prp.send_remote_state_update = lambda upd: sent.append(upd) or True
        self.assertTrue(self.run_cmd('prp.state_update', updates={'cli_esc': False}, own_only=True)['ok'])
        self.assertIs(self.a.prp.get_own_states.get('cli_esc'), False)
        self.assertEqual(sent, [])
        self.assertFalse(self.run_cmd('prp.state_update', updates={'rem_mon_port': 99}, own_only=True)['ok'],
                         'the rules of the values hold here too')


def _frame(n, **extra):
    return dict({'from_call_str': 'MD3ABC', 'to_call_str': f'MD4X{n % 10}', 'payload': b'hello %d' % n,
                 'rx_time': datetime.datetime(2026, 12, 25, 0, 0, n % 60), 'port': 1, 'tx': False,
                 'axip_add': ('192.0.2.7', 10093), 'n': n}, **extra)    # no PRP: the decoder sets no prp_mon


class TestMonRing(unittest.TestCase):
    def test_bounded_and_ordered(self):
        ring = MonRing(maxlen=5)
        for n in range(8):
            ring.append({'n': n})
        ring.append('not a frame')
        self.assertEqual(len(ring), 5)
        seq, items = ring.after(0, 10)
        self.assertEqual((seq, [c['n'] for _s, c in items]), (8, [3, 4, 5, 6, 7]))
        self.assertEqual([c['n'] for _s, c in ring.after(6, 10)[1]], [6, 7])
        self.assertEqual([c['n'] for _s, c in ring.last(2)[1]], [6, 7])
        self.assertEqual(ring.last(0)[1], [])


class TestMonLines(_Chan):
    def test_frames_after_seq_in_parts(self):
        ring = self.a.prp.mon_ring
        for n in range(A.MON_LINES_MAX + 7):
            ring.append(_frame(n))
        first = thaw(A._mon_lines(self.core, 1, self.uid, 0, 0))
        self.assertTrue(first['more'])
        frames = [unpack(f) for f in first['frames']]
        self.assertEqual(len(frames), A.MON_LINES_MAX)
        self.assertEqual(frames[0]['payload'], b'hello 0')
        self.assertIsInstance(frames[0]['rx_time'], datetime.datetime)
        self.assertNotIn('axip_add', frames[0], 'no AXIP address leaves the core')
        self.assertNotIn('192.0.2.7', repr(first))
        rest = thaw(A._mon_lines(self.core, 1, self.uid, first['seq'], 0))
        self.assertFalse(rest['more'])
        self.assertEqual([unpack(f)['n'] for f in rest['frames']], list(range(A.MON_LINES_MAX, A.MON_LINES_MAX + 7)))
        last = thaw(A._mon_lines(self.core, 1, self.uid, 0, 3))
        self.assertEqual([unpack(f)['n'] for f in last['frames']], [A.MON_LINES_MAX + 4, A.MON_LINES_MAX + 5,
                                                                     A.MON_LINES_MAX + 6])
        self.assertEqual(last['seq'], rest['seq'])

    def test_fed_by_the_prp_rx_path(self):
        self.a.prp.prp_mon_feed(_frame(1))
        self.assertEqual(len(self.a.prp.mon_ring), 1)

    def test_not_plain_field_left_out(self):
        self.a.prp.mon_ring.append(_frame(1, odd=object()))
        frame = unpack(thaw(A._mon_lines(self.core, 1, self.uid, 0, 0))['frames'][0])
        self.assertNotIn('odd', frame)
        self.assertEqual(frame['n'], 1)

    def test_refused(self):
        with self.assertRaises(ValueError):
            A._mon_lines(self.core, 1, self.uid, 0, A.MON_LAST_MAX + 1)
        with self.assertRaises(JobFailed):
            A._mon_lines(self.core, 1, 'MD9XXX-other', 0, 0)
        self.assertEqual((QUERIES['prp.mon_lines'].role, QUERIES['prp.mon_lines'].local_only), ('admin', True))


def setUpModule():
    """ PRP-137: every core round of these tests builds every due snapshot - with the round's REFRESH_BUDGET_S
    (0.1 s) a slow host left the newest one for the next round and the test read the old state (flake) """
    from unittest import mock as budget_mock
    patch = budget_mock.patch('core.ui_port.queries.REFRESH_BUDGET_S', 60.0)
    patch.start()
    unittest.addModuleCleanup(patch.stop)


if __name__ == '__main__':
    unittest.main()
