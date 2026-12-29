"""
R82 (KOORDINATION>DIREWOLF-57): the FX.25 air time of core/ext_process/fec_airtime.py against a real Dire Wolf
(integration test, ws2 via suite.sh; skipped without Dire Wolf / ALSA). The simulated radio channel of
tests/direwolf_live.py (real sending time, audio held back like a sound card), loopback only, nothing on the air.

Per FX.25 0 / 16 / 32 / 64 (command line -X n) one instance sends UI frames of several lengths over KISS; its
'-d o' lines give 'PTT 0 = 1' / 'PTT 0 = 0'. The median duration with FX.25 minus the one without is the measured
extra air time; it must match extra_s() within TOL_S. The table goes to stderr (the record of the measurement).
Calls MD<n>xxx.
"""
import statistics
import sys
import time
import unittest

from core.ext_process import direwolf_gen as dwg
from core.ext_process import dw_version
from core.ext_process import fec_airtime as fa
from core.ext_process.direwolf_gen import DW_TX_CONFIRM_ARGS
from tests.direwolf_live import DireWolfNet, HAS_AIR, NO_AIR
from tests.test_direwolf_live_net import KissClient, ui_frame

FAST_ACCESS = b'\xc0\x01\x1e\xc0\xc0\x02\xff\xc0\xc0\x03\x00\xc0\xc0\x04\x02\xc0'   # TXD 300 ms, P 255, slot 0
INFO_LENS = (0, 64, 128, 160, 200)     # UI info bytes; the frame is 16 more (2 calls, control, PID)
REPEATS = 3
TOL_S = 0.08                           # PTT lines read by a thread, the audio pipe holds ~46 ms
BAUD = 1200


def _durations(check: int, info_lens=INFO_LENS, args=None) -> dict:
    """ info length -> PTT durations (s) of REPEATS UI frames, sent one at a time """
    # '-X n' (channel 0): Dire Wolf 1.6 knows no FX25TX line in the conf (1.7 changelog: per channel since 1.7) and
    # ignores it without a word - measured on ws2 (1.6): the same PTT time with and without the line
    fx = tuple(args) if args is not None else (('-X', str(check)) if check else ())
    net = DireWolfNet(calls=('MD1FEC', 'MD2FEC'), extra_args=tuple(DW_TX_CONFIRM_ARGS) + fx)
    try:
        dw = net.dw[0]
        kiss = KissClient(dw.kiss_port)
        try:
            kiss.sock.sendall(FAST_ACCESS)
            out = {'version': next((ln for ln in dw.snapshot() if ln.startswith('Dire Wolf version')), '?')}
            for n in info_lens:
                for i in range(REPEATS):
                    mark = dw.mark()
                    kiss.send(ui_frame('MD9TST', 'MD1FEC', bytes([65 + i]) * n))
                    if not dw.wait_for('PTT 0 = 0', timeout=15.0, since=mark):
                        raise AssertionError(f'no PTT off: {dw.snapshot()[-8:]}')
                    lines, times = dw.snapshot(), list(dw.times)
                    on = next(t for ln, t in zip(lines[mark:], times[mark:]) if ln.startswith('PTT 0 = 1'))
                    off = next(t for ln, t in zip(lines[mark:], times[mark:]) if ln.startswith('PTT 0 = 0'))
                    out.setdefault(n, []).append(off - on)
                    time.sleep(0.3)
            return out
        finally:
            kiss.close()
    finally:
        net.close()


@unittest.skipUnless(HAS_AIR, NO_AIR)
class TestFx25AirTime(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dur = {check: _durations(check) for check in (0, 16, 32, 64)}

    def test_extra_air_time_matches(self):
        rows, bad = [], []
        for check in (16, 32, 64):
            for n in INFO_LENS:
                frame = 16 + n
                measured = statistics.median(self.dur[check][n]) - statistics.median(self.dur[0][n])
                want = fa.extra_s(frame, BAUD, ('fx25', check))
                rows.append((check, frame, round(statistics.median(self.dur[0][n]), 3),
                             round(statistics.median(self.dur[check][n]), 3), round(measured, 3), round(want, 3)))
                if abs(measured - want) > TOL_S:
                    bad.append(rows[-1])
        print('\n[fec]', self.dur[0]['version'], file=sys.stderr)
        print('[fec] check frame plain_s fec_s measured_extra_s computed_extra_s', file=sys.stderr)
        for r in rows:
            print('[fec]', *r, file=sys.stderr)
        self.assertEqual(bad, [], 'measured extra air time off the table by more than TOL_S')


    def test_generated_instance_sends_fx25(self):
        """ R82: what the generator gives for gen.fx25tx 16 (fec_argv) makes this Dire Wolf send FX.25, whatever its
            version; its version line is read """
        inst = dict(dwg.new_instance_cfg(name='dw1', exe='/usr/bin/direwolf', conf='/x/dw.conf'), conf_mode='popt',
                    gen=dict(dwg.new_gen(mycall='MD1FEC'), fx25tx=16), kiss_port=10093)
        got = _durations(16, (64,), dwg.fec_argv(inst))
        self.assertIsNotNone(dw_version.parse(self.dur[0]['version']), self.dur[0]['version'])
        measured = statistics.median(got[64]) - statistics.median(self.dur[0][64])
        self.assertAlmostEqual(measured, fa.extra_s(80, BAUD, fa.FX25_16), delta=TOL_S)


if __name__ == '__main__':
    unittest.main()
