import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
C <call> [via] <digi> ... [port] of the node CLI against TNN 1.79 (TNN check 2026-12-22, DEV-CLI):
'via' optional and abbreviable, never a digi; a word that is no call is refused, never dropped
(that connected straight instead of over the digi); at most 8 digis with our own station; port by
number or name; bad calls never raise (MD3-XY-1) and are ASCII only (umlauts).
"""
import unittest
from types import SimpleNamespace

from cli_fake import make_cli
from cli.cli_main.cliMain import call_ok


class Base(unittest.TestCase):
    def setUp(self):
        self.c, self.sent = make_cli('NODE', call='MD2USR')
        self.calls = []
        handler = self.c._port_handler
        handler.get_all_ports.return_value = {0: SimpleNamespace(portname='70cm_1200'),
                                              1: SimpleNamespace(portname='2m')}

        def new_conn(**kw):
            self.calls.append(kw)
            return False, 'test'
        handler.connection_manager.new_outgoing_connection.side_effect = new_conn
        self.c._connection.port_id = 0
        self.c._connection.my_call_str = 'MD1NODE'
        self.c._connection.my_call = 'MD1NODE'
        self.c.cli_exec(b'\r')            # first line: connect text and prompt

    def con(self, line):
        self.calls.clear()
        self.sent.clear()
        self.c.cli_exec(line.encode() + b'\r')
        return b''.join(self.sent).decode('utf-8', 'replace')

    def path(self, line):
        out = self.con(line)
        self.assertEqual(len(self.calls), 1, (line, out))
        kw = self.calls[0]
        return kw['dest_call'], kw['via_calls'], kw['port_id']


class TestVia(Base):
    def test_via_word_is_no_digi(self):
        for word in ('via', 'VIA', 'vi', 'v'):
            self.assertEqual(self.path(f'C MD3XYZ {word} MD4AAA'), ('MD3XYZ', ['MD4AAA'], -1), word)
        self.assertEqual(self.path('C MD3XYZ MD4AAA MD5BBB'), ('MD3XYZ', ['MD4AAA', 'MD5BBB'], -1))
        self.assertEqual(self.path('C MD3XYZ via'), ('MD3XYZ', [], -1))
        self.assertEqual(self.path('C MD3XYZ via MD4AAA,MD5BBB'), ('MD3XYZ', ['MD4AAA', 'MD5BBB'], -1))

    def test_bad_digi_refused_not_dropped(self):
        for line, word in (('C MD3XYZ MD4AAA-99', 'MD4AAA-99'), ('C MD3XYZ via MD4-A-1', 'MD4-A-1'),
                           ('C MD3XYZ 70cm_9600', '70CM_9600'), ('C MD3XYZ MDÄAA', 'MDÄAA')):
            out = self.con(line)
            self.assertEqual(self.calls, [], line)
            self.assertIn(f'Not a valid digi or port: {word}', out, line)

    def test_at_most_8_digis_with_our_station(self):
        digis = ' '.join(f'MD{n}AAA' for n in range(1, 8))
        self.assertEqual(len(self.path(f'C MD9XYZ {digis}')[1]), 7)
        out = self.con(f'C MD9XYZ {digis} MD8AAA')
        self.assertEqual(self.calls, [])
        self.assertIn('Too many digis: at most 8', out)


class TestPortAndCall(Base):
    def test_port_by_number_and_name(self):
        self.assertEqual(self.path('C MD3XYZ 1'), ('MD3XYZ', [], 1))
        self.assertEqual(self.path('C MD3XYZ 2M'), ('MD3XYZ', [], 1))
        self.assertEqual(self.path('C MD3XYZ via MD4AAA 70CM_1200'), ('MD3XYZ', ['MD4AAA'], 0))

    def test_bad_destination_never_raises(self):
        for line in ('C MD3-XY-1', 'C MDÄXYZ', 'C MD3XYZ-16', 'C -12'):
            out = self.con(line)
            self.assertEqual(self.calls, [], line)
            self.assertIn('Invalid destination call', out, line)

    def test_call_ok(self):
        for call in ('MD3XYZ', 'MD3XYZ-15', 'CQ'):
            self.assertTrue(call_ok(call), call)
        for call in ('', 'MD3-XY-1', 'MDÄXY', 'MD3XYZ-16', 'MD3XYZ-', '-1', 'M', 'MD3XYZA', None):
            self.assertFalse(call_ok(call), call)


if __name__ == '__main__':
    unittest.main()
