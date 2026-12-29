"""
PRIO 178: tests/replay/corpus.py on a made-up corpus (calls MD<n>xxx, no recording).
"""
import json
import os
import tempfile
import unittest
from unittest import mock

from replay import corpus

LINES = [
    {'t': 0.0, 'dir': 'in', 'svc': 'axudp', 'peer': 'peer0',
     'frame': {'ax25': {'src': ['MD1AAA', 0], 'dst': ['MD2BBB', 7], 'type': 'RR', 'nr': 1, 'pf': 0, 'cr': 'resp'}}},
    {'t': 0.5, 'dir': 'out', 'svc': 'telnet', 'peer': 'peer1', 'len': 40},
    {'t': 1.5, 'dir': 'out', 'svc': 'axudp', 'peer': 'peer0',
     'frame': {'ax25': {'src': ['MD2BBB', 7], 'dst': ['MD1AAA', 0], 'type': 'UI', 'pid': 240,
                        'info': {'len': 5, 'lines': [5]}}}},
]


class Corpus(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__('shutil').rmtree(self.dir, ignore_errors=True))
        self.folder = os.path.join(self.dir, 'net1')
        os.mkdir(self.folder)
        self.path = os.path.join(self.folder, 'axudp.jsonl')
        with open(self.path, 'w', encoding='utf-8') as f:
            for line in LINES[:2]:
                f.write(json.dumps(line) + '\n')
            f.write('{broken\n[1, 2]\n')
            f.write(json.dumps(LINES[2]) + '\n')
        with open(os.path.join(self.folder, 'head.json'), 'w', encoding='utf-8') as f:
            json.dump({'stations': 2}, f)

    def test_lines_filter_and_bad(self):
        lines = corpus.iter_lines(self.path)
        self.assertEqual([x['t'] for x in lines], [0.0, 0.5, 1.5])
        self.assertEqual((lines.bad, lines.read), (2, 3))
        self.assertEqual([x['t'] for x in corpus.iter_lines(self.path, svc='axudp')], [0.0, 1.5])
        self.assertEqual([x['t'] for x in corpus.iter_lines(self.path, limit=1)], [0.0])
        self.assertEqual([x['t'] for x in corpus.iter_lines(self.path, since=0.1, until=1.0)], [0.5])

    def test_call_str(self):
        self.assertEqual(corpus.call_str(['MD1AAA', 0]), 'MD1AAA')
        self.assertEqual(corpus.call_str(['MD2BBB', 7]), 'MD2BBB-7')
        self.assertEqual(corpus.call_str('MD3CCC-1'), 'MD3CCC-1')
        self.assertEqual(corpus.call_str(None), '')

    def test_dir_and_head(self):
        with mock.patch.dict(os.environ, {corpus.ENV: self.dir}):
            self.assertEqual(corpus.corpus_dir('net1'), self.folder)
            self.assertIsNone(corpus.corpus_dir('missing'))
        with mock.patch.dict(os.environ, {corpus.ENV: '~/x', 'HOME': self.dir}):
            os.mkdir(os.path.join(self.dir, 'x'))
            os.mkdir(os.path.join(self.dir, 'x', 'net2'))
            self.assertEqual(corpus.corpus_dir('net2'), os.path.join(self.dir, 'x', 'net2'))     # the tilde
        os.makedirs(os.path.join(self.dir, 'popt-ci', 'replay', 'net3'))
        env = {k: v for k, v in os.environ.items() if k not in (corpus.ENV, corpus.ENV_CI)}
        with mock.patch.dict(os.environ, dict(env, HOME=self.dir), clear=True):
            self.assertIsNone(corpus.corpus_dir('net3'))                 # without the flag not looked at
        with mock.patch.dict(os.environ, dict(env, HOME=self.dir, **{corpus.ENV_CI: '1'}), clear=True):
            self.assertEqual(corpus.corpus_dir('net3'), os.path.join(self.dir, 'popt-ci', 'replay', 'net3'))
        self.assertEqual(corpus.head(self.folder), {'stations': 2})
        self.assertEqual(corpus.head(self.dir), {})


if __name__ == '__main__':
    unittest.main()
