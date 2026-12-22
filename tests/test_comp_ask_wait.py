"""
COMP TOP over the digi (Testwache, long run R41 204fffb3, seed 4): B's #HUF:1# took longer than ASK_TIMEOUT
(60 s). A gave the switch up and sent plain text; B, already on, unpacked it as Huffman: 5086 wrong bytes for
3000. L2 delivered every frame once and in order. Now our #HUF:ON# waits for the answer however long it takes.
"""
import unittest

from ax25.ax25_comp.conn_comp import ConnComp
from tests import test_proto_funk_comp as funk_comp


class Station:
    def __init__(self):
        self.notes = []
        self.comp = ConnComp(notice=self.notes.append, family_default='top', clock=lambda: self.now)
        self.now = 1000.0


class TestAskWaits(unittest.TestCase):
    def test_slow_notice_once_and_text_held(self):
        st = Station()
        self.assertEqual(st.comp.start('top', force=True), '')
        self.assertTrue(st.comp.holding())
        self.assertFalse(st.comp.snapshot()['slow'])
        st.now += 120
        self.assertTrue(st.comp.holding())                      # still waiting, the text is held
        self.assertTrue(st.comp.holding())
        slow = [n for n in st.notes if 'no answer' in n]
        self.assertEqual(len(slow), 1, st.notes)
        self.assertEqual(st.comp.snapshot()['state'], 'ask')
        self.assertTrue(st.comp.snapshot()['slow'])             # R42: DEV-GUI shows 'wartet >60 s'

    def test_comp_off_gives_up(self):
        st = Station()
        st.comp.start('top', force=True)
        self.assertEqual(st.comp.stop(), '')
        self.assertFalse(st.comp.holding())
        self.assertEqual(st.comp.snapshot()['state'], 'off')
        self.assertFalse(st.comp.snapshot()['slow'])
        self.assertTrue(st.comp.tx_waiting())                   # the packed #HUF:NO# goes out first

    def test_disconnect_gives_up_like_comp_off(self):
        """ Spec finding S2 (comp.md 3.2): the disconnect during our open #HUF:ON# sends #HUF:NO# packed like
            COMP OFF. Before: nothing, and the held text went plain to a peer that may have switched on """
        link = ConnComp(family_default='top').links['top']
        link.start(force=True)
        self.assertEqual([tuple(o) for o in link.stop(before_disconnect=True)], [(b'\r#HUF:NO#\r', True)])
        self.assertEqual((link.tx, link.rx, link.pending), (False, False, ''))

    def test_disconnect_while_asking_sends_no_first(self):
        st = Station()
        st.comp.start('top', force=True)
        self.assertEqual(st.comp.stop(before_disconnect=True), '')
        self.assertFalse(st.comp.holding())                     # the held text may go now, after the #HUF:NO#
        self.assertEqual(st.comp.snapshot()['state'], 'off')
        self.assertTrue(st.comp.tx_waiting())


class TestTopOverTheDigi(unittest.TestCase):
    def test_long_run_seed_4_arrives_unchanged(self):
        res = funk_comp.run('top', dict(hoeren='digi', fremd='zeitplan'), 4)
        self.assertEqual([k for k, v in res['ok'].items() if not v], [], res['detail'])


if __name__ == '__main__':
    unittest.main()
