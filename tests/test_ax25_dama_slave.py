"""
PLAN_PROTOKOLL P7a: DAMA slave - which master is ours (DEV-AX25 8.11.1/2, N14/N21).
P7b: DamaSlavePortMixin - while a master is active, our frames go only after his poll.
"""
import time
import unittest
from types import SimpleNamespace

import cli  # noqa: F401  (import order: circular imports in PoPT)
from ax25.ax25_l2.ax25dec_enc import AX25Frame
from ax25.ax25_ports.dama_slave import (DamaSlave, DamaSlavePortMixin, dama_cfg_from_port,
                                        normalize_dama_slave_cfg)

OWN = ('MD1AAA', 'MD1AAA-2')


def conf(src, dst='MD7XYZ', flag='UI', cmd=True, pf=False, dama=True):
    out = dict(from_call_str=src, to_call_str=dst, ctl_flag=flag, ctl_cmd=cmd, ctl_pf=pf)
    if dama:
        out['dama'] = True
    return out


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class TestCfg(unittest.TestCase):
    def test_normalize(self):
        cfg = normalize_dama_slave_cfg(dict(dama_slave_mode='AUTO', dama_masters='md9dig, MD8NOD-1 md9dig',
                                            dama_min_frames=0, dama_lost_s='x', dama_back_s=True))
        self.assertEqual((cfg['dama_slave_mode'], cfg['dama_masters'], cfg['dama_min_frames'], cfg['dama_lost_s'],
                          cfg['dama_back_s']), ('auto', ['MD9DIG', 'MD8NOD-1'], 1, 120.0, 300.0))
        self.assertEqual(normalize_dama_slave_cfg(None)['dama_slave_mode'], 'off')
        self.assertEqual(normalize_dama_slave_cfg(dict(dama_slave_mode='always'))['dama_slave_mode'], 'off')


class TestMasterChoice(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()

    def slave(self, mode='fixed', masters=('MD9DIG',), **kw):
        cfg = dict(dama_slave_mode=mode, dama_masters=list(masters))
        cfg.update(kw)
        return DamaSlave(cfg, own_calls=OWN, clock=self.clock)

    def feed(self, slave, *confs, step=5.0):
        res = []
        for c in confs:
            self.clock.now += step
            res.append(slave.rx_frame(c))
        return res

    def test_off_by_default(self):
        slave = DamaSlave(None, own_calls=OWN, clock=self.clock)
        self.feed(slave, conf('MD9DIG', 'MD1AAA', 'RR', pf=True), *[conf('MD9DIG')] * 5)
        self.assertIsNone(slave.master())

    def test_listening_alone_never_counts(self):
        """ over-reach: many DAMA frames of a master that never addressed us """
        slave = self.slave()
        self.feed(slave, *[conf('MD9DIG')] * 10)
        self.assertIsNone(slave.master())
        self.assertEqual(slave.snapshot()['heard'][0]['reason'], 'no answer to us')

    def test_taken_with_proof_and_activity(self):
        slave = self.slave()
        self.feed(slave, conf('MD9DIG', 'MD1AAA-2', 'UA', cmd=False, pf=True))      # answers our SABM
        self.assertIsNone(slave.master())                                           # 1 frame only
        self.feed(slave, conf('MD9DIG'), conf('MD9DIG'))
        self.assertEqual(slave.master(), 'MD9DIG')
        self.assertTrue(slave.active())

    def test_poll(self):
        slave = self.slave()
        self.feed(slave, conf('MD9DIG', 'MD1AAA', 'RR', pf=True), conf('MD9DIG'), conf('MD9DIG'))
        self.assertEqual(slave.master(), 'MD9DIG')
        self.assertEqual(self.feed(slave, conf('MD9DIG', 'MD1AAA', 'RR', cmd=True, pf=True),
                                   conf('MD9DIG', 'MD1AAA', 'RR', cmd=False, pf=True),
                                   conf('MD9DIG', 'MD7XYZ', 'RR', cmd=True, pf=True)), [True, False, False])
        self.assertEqual(slave.snapshot()['polls_rx'], 1)

    def test_without_dama_bit_nothing(self):
        slave = self.slave()
        self.feed(slave, *[conf('MD9DIG', 'MD1AAA', 'RR', pf=True, dama=False)] * 5)
        self.assertEqual(slave.snapshot()['heard'], [])

    def test_fixed_rejects_unknown_auto_takes(self):
        frames = [conf('MD5FAR', 'MD1AAA', 'I'), conf('MD5FAR'), conf('MD5FAR')]
        fixed = self.slave()
        self.feed(fixed, *frames)
        self.assertIsNone(fixed.master())
        self.assertEqual(fixed.snapshot()['heard'][0]['reason'], 'not in the master list')
        auto = self.slave('auto')
        self.feed(auto, *frames)
        self.assertEqual(auto.master(), 'MD5FAR')

    def test_loss_and_next_master(self):
        slave = self.slave(masters=('MD9DIG', 'MD8NOD'))
        self.feed(slave, conf('MD9DIG', 'MD1AAA', 'RR'), conf('MD9DIG'), conf('MD9DIG'),
                  conf('MD8NOD', 'MD1AAA', 'RR'), conf('MD8NOD'), conf('MD8NOD'))
        self.assertEqual(slave.master(), 'MD9DIG')
        for _ in range(30):                                     # MD9DIG silent for 150 s, MD8NOD goes on
            self.feed(slave, conf('MD8NOD', 'MD1AAA', 'RR'))
        self.assertEqual(slave.master(), 'MD8NOD')
        self.clock.now += 200                                   # all silent -> CSMA
        self.assertIsNone(slave.master())

    def test_hysteresis_back_to_preferred(self):
        slave = self.slave(masters=('MD9DIG', 'MD8NOD'), dama_back_s=60)
        for _ in range(3):
            self.feed(slave, conf('MD8NOD', 'MD1AAA', 'RR'))
        self.assertEqual(slave.master(), 'MD8NOD')
        for i in range(20):                                     # the preferred one comes (back)
            self.feed(slave, conf('MD9DIG', 'MD1AAA', 'RR'), conf('MD8NOD', 'MD1AAA', 'RR'), step=2.5)
            if i < 10:
                self.assertEqual(slave.master(), 'MD8NOD', i)   # < 60 s met: stay
        self.assertEqual(slave.master(), 'MD9DIG')
        self.assertEqual([e[2] for e in slave.events], ['MD8NOD', 'MD9DIG'])

    def test_candidates_bounded(self):
        slave = self.slave('auto')
        self.feed(slave, *[conf(f'MD{i % 10}X{i:02d}') for i in range(80)], step=0.1)
        self.assertLessEqual(len(slave.snapshot()['heard']), 50)


def _addr(call, c=False, last=False, dama=False):
    """ address field; dama: source SSID with bit 0x20 cleared (DAMA master) """
    rbits = 0x40 if dama else 0x60
    return bytes(ord(ch) << 1 for ch in call.ljust(6)) + bytes([(0x80 if c else 0) | rbits | (1 if last else 0)])


def _master_frame(ctl, to='MD1AAA', cmd=True):
    frame = AX25Frame()
    frame.decode_ax25frame(_addr(to, c=cmd) + _addr('MD9DIG', c=not cmd, last=True, dama=True) + bytes([ctl]))
    return frame


class FakePort(DamaSlavePortMixin):
    def __init__(self, **port_cfg):
        self._port_cfg = port_cfg
        self._dama_init(own_calls=('MD1AAA',))


def _frames(*flags):
    return [SimpleNamespace(ctl_byte=SimpleNamespace(flag=f)) for f in flags]


class TestPortHooks(unittest.TestCase):

    def active_port(self):
        port = FakePort(parm_dama_slave_mode='fixed', parm_dama_masters=['MD9DIG'])
        for ctl in (0x73, 0x01, 0x21):                       # UA, RR, RR to us (responses)
            port._dama_rx(_master_frame(ctl, cmd=False))
        self.assertEqual(port._dama_master(), 'MD9DIG')
        return port

    def _via_frame(self, via, repeated=True):
        """ RR command with P from the caller MD3CCC to us via a digi, no DAMA bit (digi link of a master) """
        frame = AX25Frame()
        frame.decode_ax25frame(_addr('MD1AAA', c=True) + _addr('MD3CCC') + _addr(via, c=repeated, last=True)
                               + bytes([0x11]))
        return frame

    def test_poll_via_master_digi(self):
        """ P11b review 3b: the master polls digi links without the DAMA bit; P to us via master* is a poll """
        port = self.active_port()
        self.assertFalse(port._dama_others_may_send())
        port._dama_rx(self._via_frame('MD9DIG'))
        self.assertTrue(port._dama_others_may_send())

    def test_via_other_digi_or_not_repeated_no_poll(self):
        port = self.active_port()
        port._dama_rx(self._via_frame('MD8DIG'))
        port._dama_rx(self._via_frame('MD9DIG', repeated=False))
        self.assertFalse(port._dama_others_may_send())
        self.assertEqual(port.dama_snapshot()['polls_rx'], 0)

    def test_repeated_rx_errors_logged_once(self):
        """ DEV-Logs D1 (R26): a broken frame every time gives one throttled warning """
        class SlaveRxBroken(Exception):
            pass

        def broken(*_a, **_kw):
            raise SlaveRxBroken('x')
        port = self.active_port()
        port._dama.rx_frame = broken
        with self.assertLogs('ax25.ax25_ports.dama_slave', 'WARNING') as logs:
            for _ in range(20):
                port._dama_rx(_master_frame(0x11))
        self.assertEqual(len([r for r in logs.output if 'DAMA slave RX' in r]), 1)

    def test_port_defaults_match_model(self):
        from cfg.default_config import getNew_port_cfg
        cfg = dama_cfg_from_port(getNew_port_cfg())
        self.assertEqual(cfg, normalize_dama_slave_cfg({}))
        self.assertEqual(cfg['dama_slave_mode'], 'off')

    def test_cfg_from_port(self):
        cfg = dama_cfg_from_port(dict(parm_dama_slave_mode='auto', parm_dama_lost_s=30, parm_other=1))
        self.assertEqual((cfg['dama_slave_mode'], cfg['dama_lost_s']), ('auto', 30.0))

    def test_off_sends_everything(self):
        port = FakePort()
        self.assertIsNone(port._dama)
        port._dama_rx(_master_frame(0x11))
        self.assertTrue(port._dama_may_send(SimpleNamespace(uid='MD1AAA:MD9DIG', t1=0), _frames('I')))
        self.assertTrue(port._dama_others_may_send())
        self.assertIsNone(port.dama_snapshot())

    def test_dama_bit_read_by_codec(self):
        self.assertTrue(_master_frame(0x11).dama_hint)

    def test_held_until_poll(self):
        port = self.active_port()
        conn = SimpleNamespace(uid='MD1AAA:MD9DIG', t1=time.time() + 0.1)
        self.assertFalse(port._dama_may_send(conn, _frames('I', 'I')))
        self.assertGreater(conn.t1, time.time() + 0.5)        # T1 rests
        self.assertFalse(port._dama_others_may_send())
        port._dama_rx(_master_frame(0x11))                      # RR command with P to us: poll
        self.assertTrue(port._dama_others_may_send())
        other = SimpleNamespace(uid='MD1AAA:MD5OTH', t1=0)
        self.assertFalse(port._dama_may_send(other, _frames('I')))   # poll was for the link to the master
        self.assertTrue(port._dama_may_send(conn, _frames('RR', 'I')))
        self.assertFalse(port._dama_may_send(conn, _frames('I')))     # one answer per poll
        self.assertEqual(port.dama_snapshot()['held'], 3)

    def test_setup_by_csma(self):
        port = self.active_port()
        conn = SimpleNamespace(uid='MD1AAA:MD9DIG', t1=0)
        self.assertTrue(port._dama_may_send(conn, _frames('SABM')))
        self.assertTrue(port._dama_may_send(conn, _frames('DISC')))
        self.assertFalse(port._dama_may_send(conn, _frames('DISC', 'I')))

    def test_not_for_port_group_members(self):
        """ DEV-AX25 (B-0255): DAMA not released for port group members yet: off, shown as blocked """
        port = self.active_port()
        port.port_group = object()
        self.assertIsNone(port._dama_master())
        self.assertTrue(port._dama_may_send(SimpleNamespace(uid='MD1AAA:MD9DIG', t1=0), _frames('I')))
        self.assertEqual(port.dama_snapshot()['blocked'], 'port group (not checked yet)')

    def test_rx_error_does_not_end_the_port(self):
        port = self.active_port()

        def boom(conf):
            raise ValueError('broken')
        port._dama.rx_frame = boom
        with self.assertLogs('ax25.ax25_ports.dama_slave', 'WARNING'):
            port._dama_rx(_master_frame(0x11))

    def test_poll_window_runs_out(self):
        port = self.active_port()
        port._dama_rx(_master_frame(0x11))
        port._dama_polled['MD1AAA:MD9DIG'] -= 2.0
        port._dama_any_poll -= 2.0
        self.assertFalse(port._dama_may_send(SimpleNamespace(uid='MD1AAA:MD9DIG', t1=0), _frames('I')))
        self.assertFalse(port._dama_others_may_send())


class TestKissAccess(unittest.TestCase):
    """ P7d: KISS persistence 255 / slot 0 while a master is active, the port values again afterwards """

    def test_frames(self):
        from ax25.ax25_l2.ax25Kiss import Kiss
        self.assertEqual(Kiss({}).access_frames(255, 0), bytes.fromhex('C002FFC0C00300C0'))
        self.assertEqual(Kiss({'parm_kiss_channel': 1}).access_frames(192, 30),
                         bytes.fromhex('C012DBDCC0C0131EC0'))            # 0xC0 escaped, channel 1
        self.assertEqual(Kiss({'parm_set_kiss_param': False}).access_frames(255, 0), b'')

    def test_on_change_only_and_back(self):
        clock = Clock()
        port = FakePort(parm_dama_slave_mode='fixed', parm_dama_masters=['MD9DIG'], parm_kiss_Pers=64,
                        parm_kiss_Slot=10)
        port._dama._clock = clock
        sent = []
        port.set_kiss_access = lambda pers, slot: sent.append((pers, slot)) or True
        port._dama_master()
        self.assertEqual(sent, [])                              # no master: nothing sent
        for ctl in (0x73, 0x01, 0x21):
            clock.now += 1
            port._dama_rx(_master_frame(ctl, cmd=False))
        for _ in range(3):
            port._dama_master()
        self.assertEqual(sent, [(255, 0)])
        clock.now += 200                                        # master lost
        port._dama_master()
        port._dama_master()
        self.assertEqual(sent, [(255, 0), (64, 10)])
        self.assertEqual([e[3] for e in port._dama.events if e[1] == 'kiss'], ['pers 255 slot 0', 'pers 64 slot 10'])

    def test_setter_error_does_not_end_the_port(self):
        port = FakePort(parm_dama_slave_mode='fixed', parm_dama_masters=['MD9DIG'])

        def boom(pers, slot):
            raise OSError('gone')
        port.set_kiss_access = boom
        with self.assertLogs('ax25.ax25_ports.dama_slave', 'WARNING'):
            port._dama_access(True)
        self.assertIn('(not sent)', port._dama.events[-1][3])


class _TxFrame:
    def __init__(self, flag):
        self.ctl_byte = SimpleNamespace(flag=flag)

    def encode_ax25frame(self):
        pass


class TestAX25PortHook(unittest.TestCase):
    """ the hooks in AX25Port: _tx_connection_buf / _tx_handler hold back, a poll lets the link go """

    def port(self, **cfg):
        from ax25.ax25_ports.ax25Port import AX25Port
        port = AX25Port.__new__(AX25Port)      # no device, no thread
        port._port_cfg = dict(cfg)
        port.port_id = 0
        port._group_hold = []
        port.sent = []
        port.tx = lambda frame: port.sent.append(frame.ctl_byte.flag)
        port._tx_pipe_buf = lambda: port.sent.append('pipe') and False
        port._tx_UI_buf = lambda: False
        port._tx_digi_buf = lambda: False
        port._tx_rxecho_buf = lambda: False
        port.connections = {}
        port._dama_init(own_calls=('MD1AAA',))
        conn = SimpleNamespace(uid='MD1AAA:MD9DIG', t1=0, t2=0, digi_call='', REJ_is_set=False,
                               tx_buf_ctl=[], tx_buf_2send=[_TxFrame('I'), _TxFrame('I')])
        port.connections[conn.uid] = conn
        return port, conn

    def test_off_unchanged(self):
        port, conn = self.port()
        self.assertTrue(port._tx_handler())
        self.assertEqual(port.sent, ['I', 'I'])

    def test_slave_holds_until_poll(self):
        port, conn = self.port(parm_dama_slave_mode='fixed', parm_dama_masters=['MD9DIG'])
        for ctl in (0x73, 0x01, 0x21):
            port._dama_rx(_master_frame(ctl, cmd=False))
        self.assertFalse(port._tx_handler())
        self.assertEqual((port.sent, len(conn.tx_buf_2send)), ([], 2))       # nothing lost, pipe etc. not asked
        port._dama_rx(_master_frame(0x31))                                     # RR1 command with P: poll
        self.assertTrue(port._tx_handler())
        self.assertEqual(port.sent, ['I', 'I'])

    def test_poll_on_link_of_other_call(self):
        """ to_call is not a station call (link/alias), but the connection exists: still our poll """
        port, conn = self.port(parm_dama_slave_mode='fixed', parm_dama_masters=['MD9DIG'])
        port._dama.own_calls = set()
        for ctl in (0x73, 0x01, 0x21):
            port._dama_rx(_master_frame(ctl, cmd=False))
        self.assertEqual(port._dama_master(), 'MD9DIG')
        port._dama_rx(_master_frame(0x31))
        self.assertTrue(port._tx_handler())


if __name__ == '__main__':
    unittest.main()
