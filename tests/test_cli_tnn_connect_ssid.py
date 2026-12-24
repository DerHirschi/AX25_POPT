import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
Audit T10 (LUECKEN_AUDIT_R42_TEIL5): TNN 1.79mh05 handbook, like Flexnet - 'C -12' is 'C <own call>-12'.
The own call of the node is set to a valid 6 character call (MD1NOD) for the AX.25 check.
"""
import re
import unittest

from tests import test_node_conn_matrix as M


def connect(line: str):
    c = M.make_node_cli('L2', 'unknown')
    c._my_call_str = 'MD1NOD-3'
    M.start(c)
    out = M.run(c, line)
    dests = [k.kwargs.get('dest_call') for k in M.new_out(c).call_args_list]
    return out, dests


def _no_clock(out):
    # the prompt carries the time (HH:MM:SS): a second change between two connects is no difference
    return re.sub(r'\(\d\d:\d\d:\d\d\)', '(--:--:--)', out)


class TestConnectOwnCallSsid(unittest.TestCase):
    def test_minus_ssid_is_the_own_call(self):
        for line, dest in (('C -12', 'MD1NOD-12'), ('c -5', 'MD1NOD-5'), ('C -0', 'MD1NOD'),
                           ('C -15', 'MD1NOD-15')):
            with self.subTest(line=line):
                self.assertEqual(connect(line)[1], [dest])

    def test_same_as_written_out(self):
        self.assertEqual(connect('C -12')[1], connect('C MD1NOD-12')[1])

    def test_no_ssid_stays_a_bad_call(self):
        bad = _no_clock(connect('C =')[0])
        for line in ('C -16', 'C -1x', 'C -', 'C --1', 'C -123'):
            with self.subTest(line=line):
                out, dests = connect(line)
                self.assertEqual(dests, [])
                self.assertEqual(_no_clock(out), bad)


if __name__ == '__main__':
    unittest.main()
