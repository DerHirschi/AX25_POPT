"""
N132 (user 26.12., anonymised): onward connect over a BPQ node that reports it TNN-like. The exact sequence:
    c md3nod
    MD1GW:MD1SAW> Interlink setup (AXIP) ...
    *** Connected to MD3NET:MD3NOD
    RaspBerry PILIN-BPQ / Monitor Listen 1 / <C>ONNECT <B>YE ... / >
The channel's remote becomes MD3NOD with the alias MD3NET, only after our own C command; the progress line does
not use the expectation up; the same lines as foreign monitor text change nothing.
"""
import unittest

from test_ax25_fwd_connect_r42 import _Base

PROGRESS = b'MD1GW:MD1SAW> Interlink setup (AXIP) ...\r'
ANSWER = b'*** Connected to MD3NET:MD3NOD\r'
BANNER = b'RaspBerry PILIN-BPQ\rMonitor Listen 1\r<C>ONNECT <B>YE <I>NFO <R>OUTES <P>ORTS <MH>EARD\r>\r'


class TestBpqOnward(_Base):
    def test_user_sequence_takes_alias_and_call(self):
        self.send(b'c md3nod\r')
        self.rx(PROGRESS)
        self.assertTrue(self.rx(ANSWER))
        self.rx(BANNER)
        self.assertEqual(self.remote(), ('MD3NOD', 'MD3NET'))
        self.assertEqual(self.log_book.info.call_count, 1)

    def test_all_in_one_frame(self):
        self.send(b'c md3nod\r')
        self.assertTrue(self.rx(PROGRESS + ANSWER + BANNER))
        self.assertEqual(self.remote(), ('MD3NOD', 'MD3NET'))

    def test_without_our_connect_nothing(self):
        self.rx(PROGRESS + ANSWER + BANNER)
        self.assertEqual(self.remote(), ('MD6NOD', ''))

    def test_foreign_monitor_text_nothing(self):
        self.send(b'c md3nod\r')
        self.rx(b'fm MD7XXX to MD8YYY ctl I00^ pid F0\r' + ANSWER)          # inside monitor output
        self.rx(b'*** Connected to MD5OTH\r')                              # another call than typed
        self.assertEqual(self.remote(), ('MD6NOD', ''))

    def test_second_answer_after_use_changes_nothing(self):
        self.send(b'c md3nod\r')
        self.rx(PROGRESS + ANSWER)
        self.rx(b'*** Connected to MD5OTH:MD5XXX\r')
        self.assertEqual(self.remote(), ('MD3NOD', 'MD3NET'))


if __name__ == '__main__':
    unittest.main()
