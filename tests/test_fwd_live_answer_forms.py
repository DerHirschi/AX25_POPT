""" Weiterconnect: answer lines of real nodes from a live capture (42 h, pseudonymised by whitelist, counts kept).

    Every line has the kind the coordination gave it by hand: 'connect', 'back' (reconnected / returned to),
    'end' (failure, unknown, needs port number ...) or 'progress' (setup, trying, Downlink @). The test checks that
    fwd_connect reads each line as that kind and as nothing else, and that a connect / back line yields its target.
    KNOWN lists the forms that the code does not read yet (findings GCV-108, GCV-111, GCV-112); the fix removes them.
"""
import json
import os
import re
import unittest

from ax25.ax25_l3 import fwd_connect as f

FIXTURE = os.path.join(os.path.dirname(__file__), 'fixtures', 'fwd_live_answer_forms_anon.json')

KNOWN = ()          # GCV-108, GCV-111, GCV-112 fixed (DEV-Core)
# 'Returned to Node ' cut at the frame end: GCV-112 C fixed by dropping it (no hop named, read as nothing; the
# coordination's choice 'ohne Ziel verwerfen'); the row keeps its hand kind 'back'
CUT_BACK = re.compile(r'^returned to node\s*$', re.I)
KNOWN_TARGET = ()


def known(line, table=KNOWN):
    for fund, rx in table:
        if rx.search(line):
            return fund
    return None


def read_as(line: str):
    b = line.encode('ascii')
    kinds = []
    if f.is_end_answer(b):
        kinds.append('end')
    a = f.parse_answer(b)
    if a:
        kinds.append('back' if a[0] else 'connect')
    elif f._BACK.match(b):
        kinds.append('back')
    if f.is_progress_line(b):
        kinds.append('progress')
    return kinds


class TestLiveAnswerForms(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(FIXTURE, encoding='ascii') as fh:
            cls.rows = json.load(fh)['zeilen']

    def test_fixture_is_pseudonymised(self):
        text = json.dumps(self.rows)
        self.assertGreater(len(self.rows), 150)
        self.assertNotRegex(text, r'192\.168\.|\b(?:[A-Z]{1,2}\d[A-Z]{1,3})\b(?<!MD5[A-Z]{3})(?<!MD5[A-Z]{2})')

    def test_each_line_read_as_its_kind(self):
        for line, kind, count in self.rows:
            fund = known(line)
            with self.subTest(line=line, kind=kind, count=count):
                got = read_as(line)
                if CUT_BACK.match(line):
                    self.assertEqual(got, [], 'GCV-112 C: a cut back line names no hop')
                    continue
                if fund:
                    self.assertNotEqual(got, [kind], '%s seems fixed: remove it from KNOWN' % fund)
                    continue
                self.assertEqual(got, [kind])

    def test_connect_and_back_lines_name_a_target(self):
        for line, kind, _count in self.rows:
            if kind not in ('connect', 'back') or known(line) or CUT_BACK.match(line):
                continue
            if known(line, KNOWN_TARGET):
                m = f._BACK.match(line.encode('ascii'))
                self.assertTrue(m is None or m.group('dest') == b'Node', 'GCV-112 seems fixed: remove it from KNOWN_TARGET')
                continue
            with self.subTest(line=line):
                a = f.parse_answer(line.encode('ascii'))
                m = f._BACK.match(line.encode('ascii'))
                dest = a[1] if a else m.group('dest').decode()
                self.assertRegex(dest, r'^(?:[A-Za-z0-9\-]+:)?(?:MD5[A-Z]{2}N|md5[a-z]{2}n)(?:-\d{1,2})?$')


if __name__ == '__main__':
    unittest.main()
