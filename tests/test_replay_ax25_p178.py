"""
PRIO 178: tests/replay/ax25.py - a corpus frame back to bytes with PoPT's encoder decodes to the same fields
through the real receive check (axip_unwrap + decode_ax25frame). Made-up frames (MD<n>xxx); with the corpus
(POPT_FUNK_REPLAY_DIR) also the first lines of each folder.
"""
import os
import unittest

import cli  # noqa: F401  import order of PoPT
from ax25.ax25_l2.ax25dec_enc import AX25Frame
from ax25.ax25_ports.ax25Port_AXIP import axip_unwrap
from replay import ax25 as rax
from replay import corpus

FOLDERS = ('cb_net_72h', 'cb_net_tcp24h')
CORPUS_LINES = 50000


def decoded(raw, modulo=8):
    pack, reason = axip_unwrap(raw)
    if pack is None:
        return None, reason
    frame = AX25Frame()
    frame.decode_ax25frame(pack, modulo=modulo)
    return frame, ''


def frame(typ, **kw):
    base = dict(src=['MD1AAA', 0], dst=['MD2BBB', 3], type=typ, cr='cmd', pf=0)
    base.update(kw)
    return base


class FrameBytes(unittest.TestCase):
    def check(self, ax25):
        raw = rax.datagram({'frame': {'ax25': ax25}})
        got, reason = decoded(raw, 128 if ax25.get('mod') == 128 else 8)
        self.assertEqual(reason, '')
        self.assertEqual(got.ctl_byte.flag, ax25['type'])
        self.assertEqual((got.from_call.call_str, got.to_call.call_str),
                         (corpus.call_str(ax25['src']), corpus.call_str(ax25['dst'])))
        self.assertEqual(bool(got.ctl_byte.pf), bool(ax25.get('pf')))
        if ax25['type'] in ('I', 'RR', 'RNR', 'REJ', 'SREJ'):
            self.assertEqual(got.ctl_byte.nr, ax25['nr'])
        if ax25['type'] == 'I':
            self.assertEqual(got.ctl_byte.ns, ax25['ns'])
        return got

    def test_every_type(self):
        cases = [frame('I', nr=3, ns=5, pid=240, info={'len': 30, 'lines': [10, 20]}),
                 frame('RR', nr=7, cr='resp', pf=1), frame('RNR', nr=1), frame('REJ', nr=2, cr='resp'),
                 frame('SREJ', nr=4, cr='resp'), frame('SABM', pf=1), frame('SABME', pf=1), frame('DISC', pf=1),
                 frame('DM', cr='resp', pf=1), frame('UA', cr='resp', pf=1),
                 frame('UI', pid=240, info={'len': 5, 'lines': [5]}), frame('XID', pf=1),
                 frame('I', nr=100, ns=127, pid=240, info={'len': 3}, mod=128),
                 frame('RR', nr=120, cr='resp', mod=128)]
        for ax25 in cases:
            with self.subTest(ax25['type'], mod=ax25.get('mod')):
                self.check(ax25)

    def test_payload_form(self):
        got = self.check(frame('I', nr=0, ns=0, pid=240, info={'len': 30, 'lines': [10, 20]}))
        self.assertEqual(len(got.payload), 30)
        self.assertEqual(bytes(got.payload).count(b'\r'), 2)

    def test_netrom_without_builder_is_text(self):
        got = self.check(frame('I', nr=0, ns=1, pid=207, netrom={'kind': 'l4'}, info={'len': 8}))
        self.assertEqual(got.pid_byte.hex, rax.PID_TEXT)

    def test_digi_and_bad(self):
        got = self.check(frame('UI', pid=240, digi=[['MD3CCC', 1, 1], ['MD4DDD', 0, 0]], info={'len': 2}))
        self.assertEqual([c.call_str for c in got.via_calls], ['MD3CCC-1', 'MD4DDD'])
        bad = rax.datagram({'frame': {'bad': 'short', 'shape': {'len': 9}}})
        self.assertEqual(len(bad), 9)
        self.assertIsNone(decoded(bad)[0])
        self.assertIsNone(rax.datagram({'frame': {}}))


@unittest.skipUnless(corpus.corpus_dir(FOLDERS[0]) or corpus.corpus_dir(FOLDERS[1]),
                     f'no replay corpus (${corpus.ENV})')
class CorpusFrames(unittest.TestCase):
    def test_first_lines_decode(self):
        for name in FOLDERS:
            folder = corpus.corpus_dir(name)
            if folder is None:
                continue
            lines = corpus.iter_lines(os.path.join(folder, 'axudp.jsonl'), limit=CORPUS_LINES)
            done, failed = 0, []
            for line in lines:
                ax25 = (line.get('frame') or {}).get('ax25')
                if not ax25:
                    continue
                try:
                    got, reason = decoded(rax.datagram(line), 128 if ax25.get('mod') == 128 else 8)
                    if reason or got.ctl_byte.flag != ax25['type']:
                        failed.append((line['t'], ax25['type'], reason))
                except Exception as ex:     # noqa: BLE001  collected: the test names them
                    failed.append((line['t'], ax25.get('type'), repr(ex)[:80]))
                done += 1
            with self.subTest(name):
                self.assertGreater(done, 1000)
                self.assertEqual(failed[:10], [], f'{len(failed)} of {done} frames')
                self.assertEqual(lines.bad, 0)


if __name__ == '__main__':
    unittest.main()
