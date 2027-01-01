"""
TESTWACHE-213 M6 (KOORDINATION>CORE-311/316): the order of the texts (TESTWACHE-206) with box mail reading on.

The order matrix (tests/tw_order, instances U and N, AXIP over the test relay) with PacLen 60 on both: U connects
the node N, N sends a PoPT box list of 30 rows (as a box would, in frames of 60), then U ends the link. Checked by the
matrix (ways.Session.check): the stream in order and once, the line equals the stream, the QSO window (local and
remote) holds the same text, the status lines once, the end line last. Box mail reading is on (the default) and the
list is taken: the store of U holds its 30 rows (data/userdata/<call>/boxmail/<box>/index.json). The yardstick is the
handbook, as in test_tw_order_replay ("Systemnachrichten"; box mails: the list is remembered, nothing in the QSO
changes). Forms mock and delay.
"""
import glob
import json
import os
import unittest

from tests.tw_order import harness as H
from tests.tw_order.ways import IDENT, P, Session

RULE = '===== ==== ====== ====== ====== ====== ====/==== ======'
N_ROWS = 30


def popt_row(nr, flag, size, to, bbs, frm, date, title):
    # cliBOX.py _cmd_box_lm (as tests/test_boxmail_core.popt_row)
    return (f"{str(nr).ljust(5)} {flag.ljust(4)} {str(size).ljust(6)} {to.ljust(6)}@{bbs.ljust(6)} "
            f"{frm.ljust(6)} {date} {title}")[:79]


ROWS = [popt_row(500 + i, 'B', 100 + i, 'ALL', 'DEU', 'MD4ORD', '1231/%04d' % (1000 + i), 'M6 row %02d' % i)
        for i in range(N_ROWS)]
LIST = '\r'.join(['', 'Msg#  TSLD Byte   To    @ BBS   From   Dat./Time Head', RULE] + ROWS + ['']) + '\r'


class _Order:
    form = None

    @classmethod
    def setUpClass(cls):
        cls.net = H.Net(form=cls.form, with_z=False, port_extra=dict(parm_PacLen=60))
        try:
            cls.net.start()
        except Exception:
            cls.net.close()
            raise

    @classmethod
    def tearDownClass(cls):
        cls.net.close()

    def store_rows(self) -> dict:
        found = glob.glob(os.path.join(self.net.base, 'U', '**', 'boxmail', H.NODE, 'index.json'), recursive=True)
        if not found:
            return {}
        with open(found[0], encoding='utf-8') as fh:
            return json.load(fh).get('rows', {})

    def test_list_in_frames_of_60_keeps_the_order(self):
        s = Session(self, self.net, 3)
        s.connect([IDENT, 'CTX-N line two', P(H.NODE)])
        marks = ['M6 row %02d' % i for i in range(N_ROWS)]
        self.net.n.cmd('send', peer=H.USER, text=LIST)
        s.expect(marks, budget=60.0)
        got = H.wait_for(lambda: (lambda r: r if len(r) >= N_ROWS else None)(self.store_rows()), 30.0, 0.5)
        self.net.u.cmd('disc', uid=s.uid)
        s.wait_end()
        s.check(once=tuple(marks))
        self.assertEqual(sorted(int(k) for k in (got or {})), list(range(500, 500 + N_ROWS)),
                         'box mail reading took the list')


class TestOrderBoxmail_mock(_Order, unittest.TestCase):
    form = 'mock'


class TestOrderBoxmail_delay(_Order, unittest.TestCase):
    form = 'delay'


if __name__ == '__main__':
    unittest.main()
