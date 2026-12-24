"""
DEV-Testwache R52, fwd_connect f300004b5 ('C MD4XXX 2', 'C MD4XXX axip': the port after the call) against
doc/protokolle/WEITER_CONNECT.md 2.3 (strict connect command:
  C | CO | CONN | CONNECT  [port number, 1-2 digits]  destination  [VIA | V digi ...]  [port number, 1-2 digits]
exactly one destination, nothing else on the line, any case) and the code contract of command_target (a port NAME
after a call, docstring and commit message of f300004b5; not in the spec text, see the report).
Calls: MD4XXX destination, MD5XXX / MD6XXX digis.
"""
import unittest

from ax25.ax25_l3.fwd_connect import command_target
from test_ax25_fwd_connect_r42 import _Base


class TestPortAfterTheCall(unittest.TestCase):

    def test_port_number_at_the_end(self):
        for line in (b'C MD4XXX 2', b'C MD4XXX 0', b'C MD4XXX 15', b'CO MD4XXX 2', b'CONN MD4XXX 2',
                     b'CONNECT MD4XXX 2', b'C MD4XXX-7 2', b'C MD4XXX  2 ', b'\tC MD4XXX 2'):
            with self.subTest(line=line):
                self.assertEqual(command_target(line), 'MD4XXX' + ('-7' if b'-7' in line else ''))

    def test_any_case(self):
        for line in (b'c md4xxx 2', b'Connect Md4xxx 2', b'c md4xxx axip', b'c md4xxx v md5xxx 2'):
            with self.subTest(line=line):
                self.assertEqual(command_target(line), 'MD4XXX')

    def test_digi_path_and_port(self):
        for line in (b'C MD4XXX V MD5XXX', b'C MD4XXX VIA MD5XXX', b'C MD4XXX V MD5XXX 2',
                     b'C MD4XXX VIA MD5XXX,MD6XXX 3', b'C MD4XXX V MD5XXX MD6XXX 3', b'C MD4XXX V MD5XXX axip'):
            with self.subTest(line=line):
                self.assertEqual(command_target(line), 'MD4XXX')

    def test_port_name_after_a_call(self):
        """ code contract f300004b5: TNN 'CONNECT MD4XXX axip', a port name of the node """
        for line in (b'C MD4XXX axip', b'C MD4XXX AXIP', b'connect MD4XXX TestBBS', b'C MD4XXX port_1'):
            with self.subTest(line=line):
                self.assertEqual(command_target(line), 'MD4XXX')

    def test_port_before_the_call_still(self):
        self.assertEqual(command_target(b'C 2 MD4XXX'), 'MD4XXX')
        self.assertEqual(command_target(b'C 2 MD4XXX V MD5XXX'), 'MD4XXX')

    def test_alias_with_port_number(self):
        self.assertEqual(command_target(b'C BOX 2'), 'BOX')
        self.assertEqual(command_target(b'C NOD:MD4XXX 2'), 'NOD:MD4XXX')


class TestNoConnectCommand(unittest.TestCase):
    """ 2.3: nothing else on the line; typos, chat, digis without VIA are no connect command """

    def test_counter_cases(self):
        for line in (b'C MD4XXX 123', b'CC MD4XXX 2', b'CX MD4XXX 2', b'C MD4XXX ok', b'C MD4XXX MD5XXX',
                     b'C MD4XXX via', b'C MD4XXX V', b'C MD4XXX V 2', b'C axip MD4XXX', b'C MD4XXX 2 MD5XXX',
                     b'C BOX axip', b'C MD4XXX axip extra', b'c u later', b'c ok 2', b'C', b'C 2',
                     b'C MD4XXX V MD5XXX ok', b'C MD4XXX \xc3 2', b'C MD4XXX 2,3'):
            with self.subTest(line=line):
                self.assertIsNone(command_target(line))

    def test_only_one_port_at_the_end(self):
        """ grammar 2.3: at most ONE port number after the destination ('nothing else on the line') """
        for line in (b'C MD4XXX 2 3', b'C MD4XXX 2 axip', b'C MD4XXX V MD5XXX 2 3', b'c md4xxx 73 88'):
            with self.subTest(line=line):
                self.assertIsNone(command_target(line))


class TestSwitchOnTheLink(_Base):
    """ the command sets the expectation, the node's answer changes the remote call (WEITER_CONNECT 3) """

    def test_number_and_name(self):
        for line in (b'C MD4XXX 2\r', b'C MD4XXX axip\r', b'c md4xxx axip\r', b'C MD4XXX V MD5XXX 2\r'):
            with self.subTest(line=line):
                self.setUp()
                self.send(line)
                self.assertTrue(self.rx(b'*** Connected to MD4XXX\r'))
                self.assertEqual(self.remote(), ('MD4XXX', ''))

    def test_tnn_answer_with_alias(self):
        self.send(b'C MD4XXX axip\r')
        self.assertTrue(self.rx(b'*** connected to BOX:MD4XXX\r'))
        self.assertEqual(self.remote(), ('MD4XXX', 'BOX'))

    def test_other_call_in_the_answer(self):
        before = self.remote()
        self.send(b'C MD4XXX 2\r')
        self.assertFalse(self.rx(b'*** Connected to MD5XXX\r'))
        self.assertEqual(self.remote(), before)

    def test_chat_line_sets_nothing(self):
        before = self.remote()
        self.send(b'C MD4XXX ok\r')
        self.assertFalse(self.rx(b'*** Connected to MD4XXX\r'))
        self.assertEqual(self.remote(), before)


if __name__ == '__main__':
    unittest.main()
