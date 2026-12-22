"""Protocol tests on air: online compression COMP (SP //COMP and TOP #HUF#) over the channel model funk_cb_2212
(order of DEV-Koordination 22.12., group 2; COMP from feature/comp bc5d1609 on).

Two real AX25Conn link ends with the real COMP hooks of AX25Conn (_get_payload_fm_tx_buffer, _process_recv_data,
_is_tx_buffer, as tests/test_comp_conn_hooks.py) on the shared half duplex medium with collisions, foreign traffic,
hidden stations and the answer delay of the profile. Checked: the text arrives complete and unchanged both ways,
both ends are on, the switch-on survives lost and repeated frames, and the air time per payload byte is lower than
the same run without compression (key figure). Skipped where ax25.ax25_comp.conn_comp is missing.
Seeded. POPT_FUNK_LANG=1: more seeds and variants. Calls MD<n>xxx, invented.
"""
import os
import random
import re
import unittest
from types import SimpleNamespace

from tests.funk_sim import FunkSim, AppConn
from ax25.ax25_l3 import ax25Connection
from ax25.ax25_l3.ax25Connection import AX25Conn

try:
    from ax25.ax25_comp.conn_comp import ConnComp
except ImportError:         # tree without COMP
    ConnComp = None

LANG = os.environ.get('POPT_FUNK_LANG', '') not in ('', '0')
SEEDS = list(range(1, 9)) if LANG else [1, 2]
VARIANTS = [dict(hoeren='alle', fremd='zeitplan'), dict(hoeren='versteckt', fremd='zeitplan')]
if LANG:
    VARIANTS += [dict(hoeren='digi', fremd='zeitplan'), dict(hoeren='alle', fremd='poisson')]
WORK_MAX_S = 4 * 3600.0
SID = b'[PoPT-1.0-C$]'
# control lines the QSO window shows as they are (SP //COMP 1, TOP #HUF:ON# / #HUF:1#): not user text
CONTROL = re.compile(rb'\r?(?://COMP [01]|//comp [01]|#HUF:[A-Z0-9]+#)\r')

_RUNS = {}


class CompAppConn(AppConn):
    """ AppConn with the COMP hooks of AX25Conn; the peer offered //COMP in its SID """

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.comp = ConnComp(notice=lambda text: self._event(f'comp:{text}'),
                             clock=lambda: ax25Connection.time.time())
        self.comp.peer_offers(SID)
        self._prp_remote = SimpleNamespace(prp_tx_buffer=SimpleNamespace(get_payload_fm_tx_buffer=self._read))
        self._is_tx_buffer = lambda: (self.comp.tx_waiting() or bool(self._tx_buf_l3) or
                                      (not self.comp.holding() and bool(self.tx_raw)))
        self.tx_buf_rawData = None

    def _read(self, n, raw_buf=None):
        data = bytearray(self.tx_raw[:n])
        del self.tx_raw[:n]
        return data

    _get_payload_fm_tx_buffer = AX25Conn._get_payload_fm_tx_buffer

    def _pipe_rx(self, data):
        return False


def _text(n, seed):
    r = random.Random(seed)
    words = [b'Hallo', b'hier', b'ist', b'MD1AAA', b'mit', b'einem', b'Test', b'der', b'Kompression', b'im', b'QSO',
             b'Wetter', b'heute', b'Packet', b'Radio', b'73']
    out = bytearray()
    i = 0
    while len(out) < n:
        out += r.choice(words) + (b'\r' if i % 11 == 10 else b' ')
        i += 1
    return bytes(out[:n])


def _strip(data):
    return CONTROL.sub(b'', bytes(data))


def run(family, kw, seed, n=3000):
    """ family 'sp' | 'top' | '' (no compression, the reference) """
    key = (family, tuple(sorted(kw.items())), seed, n)
    if key in _RUNS:
        return _RUNS[key]
    da, db = _text(n, seed), _text(n // 2, seed + 50)
    out = dict(ok={}, figures={})
    with FunkSim(seed=seed, conn_cls=CompAppConn, **kw) as s:
        out['ok']['verbunden'] = s.connect()
        a, b = s.a.conn, s.b.conn
        t0 = s.clock.now
        if family:
            msg = a.comp.start(family)
            out['ok']['start'] = msg == ''
            # the switch first (SP: the control line; TOP: the answer of the peer), then the text
            s.run_until(lambda: a.comp.snapshot()['state'] == 'on' and b.comp.snapshot()['state'] == 'on', 1800)
        a.send_data(da)
        b.send_data(db)
        done = s.run_until(lambda: _strip(b.rx_data) == da and _strip(a.rx_data) == db, WORK_MAX_S)
        out['ok']['daten'] = done
        out['detail'] = f'A->B {len(_strip(b.rx_data))}/{len(da)}, B->A {len(_strip(a.rx_data))}/{len(db)}, ' \
                        f'states {a.comp.snapshot()["state"]}/{b.comp.snapshot()["state"]}'
        if family:
            sa, sb = a.comp.snapshot(), b.comp.snapshot()
            out['ok']['an'] = sa['state'] == 'on' and sb['state'] == 'on'
            out['ok']['gepackt'] = sa['tx_comp'] < sa['tx_raw']
            out['comp'] = dict(a_raw=sa['tx_raw'], a_comp=sa['tx_comp'], b_raw=sb['tx_raw'], b_comp=sb['tx_comp'])
        a.conn_disco()
        out['ok']['ende'] = s.run_until(lambda: a.closed and b.closed, 900)
        out['figures'] = s.figures(len(da) + len(db), t0)
    _RUNS[key] = out
    return out


@unittest.skipIf(ConnComp is None, 'COMP (ax25.ax25_comp.conn_comp) not in this tree')
class TestCompOnAir(unittest.TestCase):

    def each(self, known=()):
        for kw in VARIANTS:
            for seed in SEEDS:
                if (kw.get('hoeren'), kw.get('fremd'), seed) not in known:
                    yield kw, seed

    def _check(self, family):
        # COMP-F1 pins TOP through the digi, seed 4 (long run), in its own test below
        known = [('digi', 'zeitplan', 4)] if family == 'top' else ()
        for kw, seed in self.each(known):
            with self.subTest(family=family, seed=seed, **kw):
                res = run(family, kw, seed)
                bad = [k for k, v in res['ok'].items() if not v]
                self.assertEqual(bad, [], f"{res['detail']} {res['figures']}")

    def test_sp_text_both_ways(self):
        self._check('sp')

    def test_top_text_both_ways(self):
        self._check('top')

    @unittest.skipUnless(LANG, 'long run only (POPT_FUNK_LANG=1): about 4 h virtual time')
    @unittest.expectedFailure   # TESTWACHE 22.12. (COMP-F1): A gives the TOP switch up after ASK_TIMEOUT (60 s,
    # counted from the hand-over to L2) while #HUF:1# is still on the digi; B is on already and unpacks A's plain
    # text as Huffman (A->B 5086 byte for 3000, states err/on, r41 204fffb3)
    def test_top_through_the_digi_both_ends_agree(self):
        res = run('top', dict(hoeren='digi', fremd='zeitplan'), 4)
        bad = [k for k, v in res['ok'].items() if not v]
        self.assertEqual(bad, [], f"{res['detail']} {res['figures']}")

    def test_compression_saves_air_time(self):
        """ key figure: air time (A + B keyed) per payload byte with SP and TOP, mean over all runs, below the mean
            of the same runs without COMP (one run alone depends too much on collisions and repetitions) """
        runs = list(self.each())
        ref = sum(run('', kw, seed)['figures']['sendezeit_je_nutzbyte_ms'] for kw, seed in runs) / len(runs)
        for family in ('sp', 'top'):
            with self.subTest(family=family):
                got = sum(run(family, kw, seed)['figures']['sendezeit_je_nutzbyte_ms'] for kw, seed in runs) / len(runs)
                self.assertLess(got, ref * 0.95, f'{family}: {got:.1f} ms per byte, without COMP {ref:.1f}')

if __name__ == '__main__':
    unittest.main()
