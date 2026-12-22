"""Protocol tests on air: Converse over NET/ROM L4 on the channel model funk_cb_2212 (order of DEV-Koordination 22.12.).

A user at node A calls node B over the radio link (real AX25Conn L2, two real RoutingEngines, real NetRomL4Sessions,
tests/funk_l4.py) and enters the converse of B (CONV, real ConverseCLI and LocalConverse). A second user sits at B
locally (a session of its own on a recording engine, as tests/test_routing_l4_converse). Checked: every line of both
users reaches the other one complete and in order, no session hangs, the converse lists the radio user while it is
in and drops it after the disconnect. Seeded; POPT_FUNK_LANG=1: more seeds and variants. Calls MD<n>xxx, invented.
"""
import random
import unittest
from unittest import mock

try:
    from tests.test_routing_l4_converse import setup as conv_setup, session as conv_session
    from cli.cli_frontends.cliConv import ConverseCLI
except ImportError:         # tree without converse over L4
    conv_setup = None
from tests.funk_sim import CALL_B
from tests.test_proto_funk_l4 import _Run, _Result, _RUNS, _desc, CLEAN, ON_AIR, SEEDS, WORK_MAX_S

LOCAL_USER = 'MD8XYZ'


def _lines(n, seed, who):
    """ n short lines (no wrap in the converse), each one unique """
    r = random.Random(seed)
    words = ['Hallo', 'Runde', 'hier', 'Wetter', 'Packet', 'Antenne', 'Kanal', 'heute', 'QRV', 'Digi', '73']
    return [f'{who}{i:02d} ' + ' '.join(r.choice(words) for _ in range(5)) for i in range(n)]


def _in_order(lines, stream: bytes):
    """ the lines that are missing or out of order in stream """
    pos, bad = 0, []
    for line in lines:
        at = stream.find(line.encode(), pos)
        if at < 0:
            bad.append(line)
        else:
            pos = at + len(line)
    return bad


def run_conv(kw, seed, n=16):
    key = ('conv', _desc(kw), seed, n)
    if key in _RUNS:
        return _RUNS[key]
    res = _Result(key)
    from_radio, from_local = _lines(n, seed, 'F'), _lines(n // 2, seed + 7, 'L')
    eng2, popt2, lc = conv_setup()
    with _Run(seed, **kw) as r:
        r.l4.engines[CALL_B].popt.get_loConverse.return_value = lc     # node B has the converse
        a, b = r.open(res)
        if a is not None:
            t0 = r.s.clock.now
            local = conv_session(popt2, LOCAL_USER)
            local.enter_converse_cli()
            b.enter_converse_cli()                  # CONV at the node prompt of B
            res.check('converse_cli', isinstance(b.cli, ConverseCLI))

            def step():
                r.watch(a)
                local.cron()
                lc.tick()

            def cond_in():
                step()
                return b'md1aaa' in lc.online_text().lower() or not r.circuit_ok(a)
            r.l4.run_until(cond_in, 600)
            res.check('online', b'md1aaa' in lc.online_text().lower(), lc.online_text()[:200])
            mark_a = len(a.rx_buf_rawData)
            eng2.sent.clear()
            a.send_data(''.join(x + '\r' for x in from_radio).encode(), gui_echo=False)
            for x in from_local:
                local.receive_netrom_data(x.encode() + b'\r')

            def missing():
                return (_in_order(from_radio, b''.join(eng2.sent)),
                        _in_order(from_local, bytes(a.rx_buf_rawData[mark_a:])))

            def cond_text():
                step()
                m_local, m_radio = missing()
                return (not m_local and not m_radio) or not r.circuit_ok(a)
            r.l4.run_until(cond_text, WORK_MAX_S)
            m_local, m_radio = missing()
            res.check('funk_an_lokal', not m_local, f'{len(m_local)}/{len(from_radio)} missing, first {m_local[:1]}')
            res.check('lokal_an_funk', not m_radio, f'{len(m_radio)}/{len(from_local)} missing, first {m_radio[:1]}')
            res.check('circuit_bleibt', r.circuit_ok(a))
            nbytes = sum(len(x) + 1 for x in from_radio + from_local)
            r.figures(res, a, nbytes, t0)
            a.conn_disco()

            def cond_end():
                step()
                return b'md1aaa' not in lc.online_text().lower()
            r.l4.run_until(cond_end, 900)
            res.check('abgemeldet', b'md1aaa' not in lc.online_text().lower(), 'radio user still in the converse')
    _RUNS[key] = res
    return res


@unittest.skipIf(conv_setup is None, 'converse over NET/ROM L4 not in this tree')
class TestConverseOverL4(unittest.TestCase):

    def assertRun(self, res):
        self.assertEqual(res.bad(), {}, f'{res.key} {res.figures}')

    def test_converse_clean_channel(self):
        for seed in SEEDS:
            with self.subTest(seed=seed):
                self.assertRun(run_conv(CLEAN, seed))

    @unittest.expectedFailure   # TESTWACHE 22.12. (NR-F1, NR-F2): seed 2: A's circuit fails before its DISREQ,
    def test_converse_on_air(self):                         # B's stays up: the radio user stays in the converse
        for kw in ON_AIR:
            for seed in SEEDS:
                with self.subTest(_desc(kw), seed=seed):
                    self.assertRun(run_conv(kw, seed))


if __name__ == '__main__':
    unittest.main()
