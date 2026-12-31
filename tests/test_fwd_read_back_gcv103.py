import cli  # noqa: F401
"""
GCV-103 (Jagd R83 J83-3, KOORDINATION>CORE-301, spec decision after the user rule of 31.12. 'Reconnect im
Lesefenster mit Bestaetigung'): a back / end line in the read window becomes a candidate. The node prompt of the hop
it goes to (a prompt naming its call, or its learnt prompt, as 7e) confirms it: the hop is taken off. Without it
nothing changes and the channel says 'nicht eindeutig' (log). WEITER_CONNECT 3.7.2.
"""
import time
import unittest
from unittest import mock

from ax25.ax25_l3 import ax25Connection
from fwd_connect_matrix import Link, START, TARGET, HOP2, HOP2_ALIAS


class Base(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(ax25Connection, 'LOG_BOOK')
        p.start()
        self.addCleanup(p.stop)

    @staticmethod
    def reading_link(two=False):
        link = Link()
        if two:
            link.hop(HOP2, HOP2_ALIAS)
        link.hop(TARGET)
        link.send('R 12')
        link.rx(b'line 1 of the mail\r')
        return link


class Confirmed(Base):
    def test_reconnect_and_prompt_in_one_frame(self):
        link = self.reading_link()
        link.rx(b'*** reconnected to NOA:MD2NOA\rNOA:MD2NOA} ')
        self.assertEqual(link.call(), TARGET)                   # GCV-114: the prompt's line may go on
        link.rx(b'\r')
        self.assertEqual((link.call(), link.stack()), (START, []))
        self.assertTrue(link.conn.call_by_reconnect)
        self.assertFalse(link.fwd.reading(time.time()))
        self.assertEqual(link.fwd.route_result, 'confirmed')

    def test_prompt_in_the_next_frame(self):
        link = self.reading_link()
        link.rx(b'*** reconnected to NOA:MD2NOA\r')
        self.assertEqual(link.call(), TARGET)
        link.rx(b'NOA:MD2NOA} ')
        link.rx(b'\r')
        self.assertEqual(link.call(), START)

    def test_our_line_answers_the_prompt(self):
        """ GCV-114: our next line after the prompt: its line ended, the back line is taken before our line """
        link = self.reading_link()
        link.rx(b'*** reconnected to NOA:MD2NOA\rNOA:MD2NOA} ')
        link.send('C MD5XYZ')
        self.assertEqual(link.call(), START)
        self.assertEqual(link.fwd.expect['target'], 'MD5XYZ')     # our connect on the node: expected

    def test_prompt_line_goes_on(self):
        """ GCV-114 (F2): 'NOA:MD2NOA}' cut in the mail text, the line goes on: no prompt """
        for cut in (b'NOA:MD2NOA}', b'NOA:MD2NOA} '):
            with self.subTest(cut=cut):
                link = self.reading_link()
                link.rx(b'Returned to Node NOA:MD2NOA\r' + cut)
                link.rx(b'Reconnected to MD2NOA\r')
                self.assertEqual(link.call(), TARGET)
                self.assertTrue(link.fwd.reading(time.time()))

    def test_end_line_confirmed(self):
        link = self.reading_link()
        link.rx(b'NOA:MD2NOA} Link to MD4USR lost\rNOA:MD2NOA} ')
        link.rx(b'\r')
        self.assertEqual((link.call(), link.stack()), (START, []))

    def test_back_to_a_deeper_hop(self):
        """ a call prompt with digit fields of the hop below confirms """
        link = self.reading_link(two=True)
        link.rx(b'*** reconnected to NOA:MD2NOA\rMD2NOA 12:03:44> ')
        link.rx(b'\r')
        self.assertEqual((link.call(), link.stack()), (START, []))

    def test_learnt_prompt_confirms(self):
        link = Link()
        for _ in range(2):
            link.rx(b'ok\rnode> ')              # the prompt of MD2NOA, learnt (it does not name its call)
        link.rx(b'\r')
        link.hop(TARGET)
        link.send('R 12')
        link.rx(b'*** reconnected to MD2NOA\rnode> ')
        link.rx(b'\r')
        self.assertEqual(link.call(), START)


class NotConfirmed(Base):
    def test_box_prompt_after_a_quoted_reconnect(self):
        link = self.reading_link()
        link.rx(b'*** reconnected to NOA:MD2NOA\rbye\rMD4USR> ')
        with self.assertLogs('', 'INFO') as log:
            link.rx(b'\r')
        self.assertEqual((link.call(), link.stack()), (TARGET, [START]))
        self.assertTrue(any('nicht eindeutig' in r for r in log.output), log.output)
        self.assertFalse(link.fwd.reading(time.time()))
        link.rx(b'\rNOA:MD2NOA} ')                # no candidate any more
        self.assertEqual(link.call(), TARGET)

    def test_prompt_of_another_node(self):
        link = self.reading_link()
        link.rx(b'*** reconnected to NOA:MD2NOA\rXRA:MD2NOB} ')
        self.assertEqual(link.call(), TARGET)

    def test_our_next_line_drops_it(self):
        link = self.reading_link()
        link.rx(b'*** reconnected to NOA:MD2NOA\r')
        link.send('K 12')
        link.rx(b'NOA:MD2NOA} ')
        self.assertEqual(link.call(), TARGET)

    def test_no_hop_below_no_candidate(self):
        link = self.reading_link()
        link.rx(b'*** reconnected to MD7XYZ\rMD7XYZ> ')
        self.assertEqual(link.call(), TARGET)
        self.assertIsNone(link.fwd.read_back)

    def test_end_line_of_another_call(self):
        link = self.reading_link()
        link.rx(b'Link to MD5OTH lost\rNOA:MD2NOA} ')
        self.assertEqual(link.call(), TARGET)

    def test_quote_and_frame_end_text(self):
        """ GCV-100 stays: a cut text line does not confirm (no call, not learnt) """
        link = self.reading_link()
        link.rx(b'*** reconnected to NOA:MD2NOA\rsee https:')
        self.assertEqual(link.call(), TARGET)
        self.assertTrue(link.fwd.reading(time.time()))


if __name__ == '__main__':
    unittest.main()
