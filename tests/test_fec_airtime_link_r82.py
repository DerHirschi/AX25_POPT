"""
R82 (KOORDINATION>DIREWOLF-57, DEV-Core 29.12.): Dire Wolf's FX.25 in the air time of the port, the link and the
timing advice.

  * golden: without FEC (no tx_fec, None, 'off', 'unknown') every air time is bit for bit as before -
    AX25Conn._airtime, _t1_block_s, _k_air, _t2_full_frame_air, _t2_calc, _t2_cap, calc_irtt (IRTT, T2),
    port_group.estimate_airtime, the port's _group_airtime and _dama_m_airtime
  * per FX.25 class 16 / 32 / 64 an exact value; a frame too long for FX.25 adds 0
  * TxConfirmPortMixin.tx_fec(): read at most once per TX_FEC_TTL_S (controlled clock), a failed read is None
  * timing advice: the TXD row against the FX.25 air time, the Maxframe burst, the 'fec' row (ok, missing, unknown)
Fake ports and clocks, no Dire Wolf, MD<n>xxx.
"""
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order)
from ax25.ax25_ports import port_group, tx_confirm_port
from ax25.ax25_ports.ax25Port import AX25Port
from ax25.ax25_ports.dama_master import DamaMasterPortMixin
from ax25.ax25_ports.tx_confirm_port import TxConfirmPortMixin, TX_FEC_TTL_S
from core.ext_process import fec_airtime as fa
from core.ext_process import timing_advice as ta
from tests.test_ax25_l2_two_station_sim import SimConn

NO_FEC = (None, fa.OFF, fa.UNKNOWN)


def _old_estimate(nbytes, baud, txd_ms=0.0, tail_ms=0.0):
    """ port_group.estimate_airtime before R82, literally """
    baud = max(int(baud), 1)
    return (float(txd_ms) + float(tail_ms)) / 1000 + (max(int(nbytes), 0) + 4) * 8 * 1.1 / baud


def _extra(nbytes, block, baud=1200):
    """ the FX.25 addition by hand: tag + block - the plain frame with FCS, flags and 3 % stuffing """
    return (8 + block - (nbytes + 4) * 1.03) * 8 / baud


def _link(fec='absent', baud=1200, paclen=128, vias=0):
    c = SimConn('MD1AAA', 'MD1BBB', incoming=False, baud=baud, paclen=paclen)
    c.via_calls = [f'MD9DG{i}' for i in range(vias)]
    c.own_port = SimpleNamespace(port_id=0) if fec == 'absent' else SimpleNamespace(port_id=0, tx_fec=lambda: fec)
    c.tx_buf_unACK = {0: object(), 1: object()}
    return c


def _values(c):
    c.calc_irtt()
    return (c._airtime(80), c._airtime(80, txd=True), c._t1_block_s(), c._k_air(), c._t2_full_frame_air(),
            c._t2_calc(), c._t2_cap(), c.IRTT, c._parm_T2)


class _Port(DamaMasterPortMixin):
    def __init__(self, fec='absent'):
        self._port_cfg = {'parm_baud': 1200, 'parm_kiss_TXD': 30, 'parm_kiss_Tail': 15}
        if fec != 'absent':
            self.tx_fec = lambda: fec

    _group_airtime = AX25Port._group_airtime


class TestGolden(unittest.TestCase):
    def test_estimate_airtime_unchanged(self):
        for n, baud, txd, tail in ((0, 1200, 0, 0), (80, 1200, 300, 150), (272, 9600, 100, 0), (15, 300, 0, 50)):
            for fec in NO_FEC:
                with self.subTest(n=n, baud=baud, fec=fec):
                    self.assertEqual(port_group.estimate_airtime(n, baud, txd, tail, fec=fec),
                                     _old_estimate(n, baud, txd, tail))
            self.assertEqual(port_group.estimate_airtime(n, baud, txd, tail), _old_estimate(n, baud, txd, tail))

    def test_link_unchanged(self):
        for paclen, vias, baud in ((128, 0, 1200), (256, 2, 1200), (64, 1, 9600)):
            base = _values(_link('absent', baud, paclen, vias))
            for fec in NO_FEC:
                with self.subTest(paclen=paclen, vias=vias, fec=fec):
                    self.assertEqual(_values(_link(fec, baud, paclen, vias)), base)

    def test_port_and_dama_unchanged(self):
        frame = SimpleNamespace(data_bytes=b'x' * 80)
        base = (_Port()._group_airtime(frame), _Port()._dama_m_airtime(80))
        self.assertEqual(base, (_old_estimate(80, 1200, 300, 150), _old_estimate(80, 1200, 300, 150)))
        for fec in NO_FEC:
            with self.subTest(fec=fec):
                p = _Port(fec)
                self.assertEqual((p._group_airtime(frame), p._dama_m_airtime(80)), base)

    def test_a_failing_tx_fec_is_no_fec(self):
        def boom():
            raise RuntimeError('MD1AAA')
        c = _link('absent')
        base = _values(c)
        c.own_port.tx_fec = boom
        self.assertEqual(_values(c), base)


class TestFx25Classes(unittest.TestCase):
    def test_exact_per_class(self):
        """ an I frame of 80 bytes (PacLen 64): 144 / 160 / 192 byte blocks """
        for fec, block in ((fa.FX25_16, 144), (fa.FX25_32, 160), (fa.FX25_64, 192)):
            with self.subTest(fec=fec):
                self.assertAlmostEqual(port_group.estimate_airtime(80, 1200, 300, 150, fec=fec),
                                       _old_estimate(80, 1200, 300, 150) + _extra(80, block), places=12)
                self.assertAlmostEqual(_link(fec)._airtime(80), _old_estimate(80, 1200) + _extra(80, block),
                                       places=12)
                self.assertAlmostEqual(_Port(fec)._dama_m_airtime(80),
                                       _old_estimate(80, 1200, 300, 150) + _extra(80, block), places=12)

    def test_link_timers_grow(self):
        base, fx = _values(_link(None)), _values(_link(fa.FX25_16))
        full = 128 + 16                                     # PacLen 128 + address, control, PID
        self.assertAlmostEqual(fx[4] - base[4], _extra(full, 255), places=12)        # _t2_full_frame_air
        self.assertGreater(fx[2], base[2])                                          # _t1_block_s
        self.assertLessEqual(fx[3], base[3])                                        # _k_air: fewer frames
        self.assertAlmostEqual(fx[7] - base[7], 2 * _extra(full, 255) * 1000, places=6)   # IRTT (x2, no digi)

    def test_too_long_adds_nothing(self):
        for fec in (fa.FX25_16, fa.FX25_32, fa.FX25_64):
            with self.subTest(fec=fec):
                self.assertEqual(port_group.estimate_airtime(272, 1200, fec=fec), _old_estimate(272, 1200))
                self.assertEqual(_link(fec)._airtime(272), _old_estimate(272, 1200))


class TestTxFecCache(unittest.TestCase):
    PORT = {'parm_ext_instance': 'dw1', 'parm_kiss_channel': 0}

    def setUp(self):
        self.now = [100.0]
        self.reads = []
        self.ext = [dict(name='dw1', conf_mode='own', conf='/md1aaa/dw.conf')]
        self.conf = 'CHANNEL 0\nFX25TX 32\n'
        p = mock.patch.object(tx_confirm_port, 'time', SimpleNamespace(monotonic=lambda: self.now[0]))
        p.start()
        self.addCleanup(p.stop)
        cfg = SimpleNamespace(get_ext_process_cfg=lambda: self.ext)
        p = mock.patch('cfg.popt_config.POPT_CFG', cfg)
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch('core.ext_process.ext_ui_port._read_conf_plain', self._read)
        p.start()
        self.addCleanup(p.stop)
        self.port = TxConfirmPortMixin()
        self.port._port_cfg = dict(self.PORT)
        self.port.port_id = 1

    def _read(self, path):
        self.reads.append(path)
        return (self.conf, '') if self.conf is not None else (None, 'not found')

    def test_read_at_most_once_per_ttl(self):
        self.assertEqual(self.port.tx_fec(), fa.FX25_32)
        for _i in range(50):
            self.now[0] += 0.5
            self.assertEqual(self.port.tx_fec(), fa.FX25_32)
        self.assertEqual(len(self.reads), 1)
        self.conf = 'CHANNEL 0\nFX25TX 64\n'
        self.now[0] = 100.0 + TX_FEC_TTL_S - 0.01
        self.assertEqual(self.port.tx_fec(), fa.FX25_32, 'within the TTL: the kept value')
        self.now[0] = 100.0 + TX_FEC_TTL_S
        self.assertEqual(self.port.tx_fec(), fa.FX25_64)
        self.assertEqual(len(self.reads), 2)

    def test_failed_read_is_none_for_the_ttl(self):
        self.ext = None
        with mock.patch('core.ext_process.fec_airtime.port_fec', side_effect=RuntimeError('MD1AAA')):
            self.assertIsNone(self.port.tx_fec())
        self.now[0] += 1
        self.assertIsNone(self.port.tx_fec())
        self.assertEqual(self.reads, [])
        self.conf = None
        self.ext = [dict(name='dw1', conf_mode='own', conf='/md1aaa/dw.conf')]
        self.now[0] += TX_FEC_TTL_S
        self.assertIsNone(self.port.tx_fec(), 'conf unreadable: no correction')

    def test_port_without_instance_reads_nothing(self):
        self.port._port_cfg = {'parm_ext_instance': ''}
        self.assertIsNone(self.port.tx_fec())
        self.assertEqual(self.reads, [])


class TestTimingAdvice(unittest.TestCase):
    CFG = dict(parm_baud=1200, parm_TXD=400, parm_kiss_TXD=30, parm_kiss_Tail=15, parm_PacLen=128,
               parm_MaxFrame=3, parm_MaxFrameAuto=False, parm_T1_min=3000)

    def snap(self, fec_sent):
        """ 40 one-frame bursts of 144 bytes: TXDELAY + TXTAIL 450 ms + the air time Dire Wolf really had """
        air = ta.airtime_s(144, 1200, 1, fec_sent)
        bursts = [(float(i), 0.0, 0.45 + air, 144, 1) for i in range(40)]
        return {'bursts': bursts, 'carriers': [], 'active': 0, 'span_s': 3600.0}

    def row(self, rows, key):
        return next(r for r in rows if r['key'] == key)

    def test_txd_row_against_the_fec_air_time(self):
        rows = ta.advise(self.CFG, self.snap(fa.FX25_16), None, fa.FX25_16)
        self.assertEqual(self.row(rows, 'txd')['basis']['median'], 450.0)
        self.assertEqual(self.row(rows, 'kiss_txd')['state'], ta.STATE_OK)
        before = ta.advise(self.CFG, self.snap(fa.FX25_16), None, None)       # R81: FX.25 counted as TXDELAY
        self.assertGreater(self.row(before, 'txd')['basis']['median'], 1000)
        self.assertEqual(self.row(before, 'kiss_txd')['state'], ta.STATE_HINT)

    def test_fec_row(self):
        self.assertEqual(self.row(ta.advise(self.CFG, self.snap(fa.FX25_16), None, fa.FX25_16), 'fec')['why'],
                         'adv_why_fec_ok')
        missing = self.row(ta.advise(self.CFG, self.snap(None), None, fa.FX25_16), 'fec')
        self.assertEqual((missing['state'], missing['why']), (ta.STATE_HINT, 'adv_why_fec_missing'))
        unknown = self.row(ta.advise(self.CFG, None, None, fa.UNKNOWN), 'fec')
        self.assertEqual((unknown['state'], unknown['why'], unknown['current']),
                         (ta.STATE_HINT, 'adv_why_fec_unknown', '?'))
        for fec in (None, fa.OFF):
            self.assertEqual(self.row(ta.advise(self.CFG, None, None, fec), 'fec')['state'], ta.STATE_OK)
        few = self.row(ta.advise(self.CFG, None, None, fa.FX25_64), 'fec')
        self.assertEqual((few['state'], few['current']), (ta.STATE_NO_DATA, 'FX.25 64'))

    def test_rows_in_order_and_fec_not_automatic(self):
        rows = ta.advise(self.CFG, None, None, fa.FX25_16)
        self.assertEqual([r['key'] for r in rows], [k for k, _f, _c in ta.ROWS])
        self.assertEqual((ta.ROW_FIELD['fec'], ta.ROW_CFG['fec']), (None, None))

    def test_maxframe_burst_with_fec(self):
        links = [dict(call='MD1BBB', answers_s=[1.0] * 30, i_sent=30, repeats=0)]
        plain = self.row(ta.advise(self.CFG, None, links, None), 'maxframe')['basis']['burst_s']
        fx = self.row(ta.advise(self.CFG, None, links, fa.FX25_16), 'maxframe')['basis']['burst_s']
        self.assertGreater(fx, plain)

    def test_collect_takes_the_ports_fec(self):
        port = SimpleNamespace(_txc=None, tx_fec=lambda: fa.UNKNOWN)
        rows = ta.collect(self.CFG, port, 0.0)['rows']
        self.assertEqual(self.row(rows, 'fec')['why'], 'adv_why_fec_unknown')

        def boom():
            raise RuntimeError('x')
        rows = ta.collect(self.CFG, SimpleNamespace(_txc=None, tx_fec=boom), 0.0)['rows']
        self.assertEqual(self.row(rows, 'fec')['why'], 'adv_why_fec_none')


if __name__ == '__main__':
    unittest.main()
