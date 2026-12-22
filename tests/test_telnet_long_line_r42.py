"""
Telnet bug hunt R42 (KOORDINATION, real clients): a very long input line.

Before: the line editor cut every MAX_LINE_LEN bytes into a line of its own, each with its own line end.
- online: 'ECHO' plus 5000 characters ran the echo and then four pieces as commands ('Invalid command'; a piece
  that starts with a command word would run it - also after a SYS login);
- login: one pasted 5000 character call cost several login attempts at once ('Invalid callsign' x2, then
  'Too many failed logins. Bye.').
Now a long line stays one line: cut to MAX_LINE_LEN, the rest up to the line end dropped, the user is told once.
Example values only (calls MD1xxx, loopback).
"""
import unittest

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from ax25.ax25_ports.telnet.telnet_proto import LineEditor, MAX_LINE_LEN
from tests import test_telnet_dauerbetrieb as dauer


class TestEditor(unittest.TestCase):
    def test_long_line_is_one_line(self):
        ed = LineEditor()
        lines = ed.feed(b'ECHO ' + b'L' * 5000 + b'Z\r\nP\r\n')
        self.assertEqual(len(lines), 2)
        self.assertEqual(len(lines[0]), MAX_LINE_LEN)
        self.assertTrue(lines[0].startswith(b'ECHO L'))
        self.assertEqual(lines[1], b'P')
        self.assertEqual(ed.take_cut(), 1)
        self.assertEqual(ed.take_cut(), 0)

    def test_cut_over_several_chunks_and_line_ends(self):
        for eol in (b'\r', b'\n', b'\r\n', b'\r\x00'):
            with self.subTest(eol=eol):
                ed = LineEditor()
                lines = []
                for _ in range(10):
                    lines += ed.feed(b'x' * 700)
                lines += ed.feed(eol + b'next' + eol)
                self.assertEqual([len(line) for line in lines], [MAX_LINE_LEN, 4])
                self.assertEqual(ed.take_cut(), 1)

    def test_backspace_after_the_cut_does_not_reopen_the_line(self):
        ed = LineEditor(max_len=4)
        self.assertEqual(ed.feed(b'abcdef\x08\x08\x08\x08\x08gh\r'), [b'abcd'])


class _Stack(dauer._Stack):
    def runTest(self):
        pass


class TestRealStack(unittest.TestCase):
    def setUp(self):
        self.stack = _Stack()
        self.stack.setUp()
        self.addCleanup(self.stack.tearDown)

    def test_long_command_line_runs_once(self):
        c = self.stack.login(dauer.USERS[0])
        try:
            c.send(b'ECHO ' + b'L' * 5000 + b'Z\r\n')
            self.assertIsNotNone(c.read_until(b'cut to', timeout=10))
            c.send(b'ECHO after\r\n')
            got = c.read_until(b'after', timeout=10)
            self.assertIsNotNone(got, 'session still works')
            self.assertNotIn(b'Invalid command', got)
            self.assertNotIn(b'not known', got)
        finally:
            c.close()

    def test_long_call_costs_one_attempt(self):
        c = dauer.Client(self.stack.addr)
        try:
            self.assertIsNotNone(c.read_until(b'Call: ', timeout=5))
            c.send(b'M' * 5000 + b'\r\n')
            got = c.read_until(b'Call: ', timeout=10)
            self.assertIsNotNone(got)
            c.send(dauer.USERS[1].lower().encode() + b'\r\n')
            got = c.read_until(b')>', timeout=10)
            self.assertIsNotNone(got, 'login after the long call still possible')
            self.assertNotIn(b'Too many failed logins', got)
        finally:
            c.close()


if __name__ == '__main__':
    unittest.main()
