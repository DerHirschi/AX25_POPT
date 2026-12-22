import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
R41 3a (DEV-Koordination): the port refuses an outgoing path with a digi twice (DEV-AX25 bbebe7e9,
ax25/ax25_l2/ax25_path.duplicate_digi, AX25Port.outgoing_path). The CLI command C says so in the user's language
instead of '*** Link Busy' and does not try the connect; our own station counts in the path when the user
connects on from this connection. The error value 'dup_digi' of the connection manager (DEV-Core) gives the
same refusal. Until bbebe7e9 is in the base, the two functions are stand-ins written after its spec (same
call and SSID, SSID 0 = none, case and a trailing '*' do not count). Invented calls.
"""
import importlib
import sys
import types
import unittest
from unittest.mock import MagicMock, patch

from cli.cli_main import cliMain
from cli_fake import LANG_EN, make_cli

try:
    importlib.import_module('ax25.ax25_l2.ax25_path')
    from ax25.ax25_ports.ax25Port import AX25Port
    REAL = hasattr(AX25Port, 'outgoing_path')
except ImportError:
    REAL = False


def _norm(call) -> str:
    call = str(call).strip().upper().rstrip('*')
    return call[:-2] if call.endswith('-0') else call


def _fake_duplicate_digi(via_calls) -> str:
    seen = set()
    for via in via_calls or ():
        call = _norm(via)
        if call in seen:
            return call
        seen.add(call)
    return ''


def _fake_outgoing_path(link_conn, via_calls) -> list:
    vias = list(via_calls or [])
    if link_conn:
        vias = [f'{link_conn.my_call}-{link_conn.port_id}' if link_conn.port_id else link_conn.my_call_str] + vias
    return vias


class TestConnectDuplicateDigi(unittest.TestCase):
    def setUp(self):
        if not REAL:
            mod = types.ModuleType('ax25.ax25_l2.ax25_path')
            mod.duplicate_digi = _fake_duplicate_digi
            p = patch.dict(sys.modules, {'ax25.ax25_l2.ax25_path': mod})
            p.start()
            self.addCleanup(p.stop)
            from ax25.ax25_ports.ax25Port import AX25Port as Port
            p = patch.object(Port, 'outgoing_path', staticmethod(_fake_outgoing_path), create=True)
            p.start()
            self.addCleanup(p.stop)

    def connect(self, *words, result=(None, 'busy'), lang=LANG_EN):
        c, _sent = make_cli('NODE', lang=lang)
        c.is_unproven_guest = lambda: False
        c._connection.my_call = 'MD1NOD'
        c._connection.my_call_str = 'MD1NOD'
        c._connection.port_id = 2
        c._port_handler = MagicMock()
        c._port_handler.get_all_ports.return_value = {0: object(), 2: object()}
        cm = c._port_handler.connection_manager
        cm.new_outgoing_connection = MagicMock(return_value=result)
        c.change_cli_state = MagicMock()
        c._parameter = [w.encode() for w in words]
        return c._cmd_connect(exclusive=True), cm.new_outgoing_connection

    def test_same_digi_twice_is_refused_with_its_call(self):
        out, nc = self.connect('MD2ABC', 'MD9DIG', 'md9dig')
        self.assertIn('Path refused: digi MD9DIG is in the path twice.', out)
        self.assertNotIn('Busy', out)
        nc.assert_not_called()

    def test_our_own_station_counts(self):
        """ the user connects on via our node again: MD1NOD-2 is in front already """
        out, nc = self.connect('MD2ABC', 'MD1NOD-2', '0')
        self.assertIn('MD1NOD-2', out)
        nc.assert_not_called()

    def test_ssid_makes_another_station(self):
        out, nc = self.connect('MD2ABC', 'MD9DIG', 'MD9DIG-1')
        nc.assert_called_once()
        self.assertIn('Link Busy', out)

    def test_ssid_zero_is_no_ssid(self):
        out, nc = self.connect('MD2ABC', 'MD9DIG-0', 'MD9DIG')
        self.assertIn('MD9DIG', out)
        nc.assert_not_called()

    def test_german(self):
        out, _nc = self.connect('MD2ABC', 'MD9DIG', 'MD9DIG', lang=0)
        self.assertIn('Pfad abgelehnt: Digi MD9DIG steht doppelt im Weg.', out)

    def test_error_value_of_the_connection_manager(self):
        """ DEV-Core 301281e1: (False, 'Error: Duplicate digi <call>'), checked with startswith """
        self.assertEqual(cliMain.ERR_DUP_DIGI, 'Error: Duplicate digi')
        out, nc = self.connect('MD2ABC', 'MD9DIG', result=(False, 'Error: Duplicate digi MD7XYZ-3'))
        nc.assert_called_once()
        self.assertIn('Path refused: digi MD7XYZ-3 is in the path twice.', out)
        self.assertNotIn('Busy', out)
        out, _nc = self.connect('MD2ABC', 'MD9DIG', result=(False, 'Error: Duplicate digi'))
        self.assertIn('Path refused: a digi is in the path twice.', out)
        out, _nc = self.connect('MD2ABC', 'MD9DIG', result=(False, 'Error: Duplicate digi <x>\r'))
        self.assertIn('Path refused: a digi is in the path twice.', out)        # no call: never echoed

    def test_check_failing_is_no_refusal(self):
        """ without the check (older base, error): the connect is tried, the port refuses itself """
        with patch('ax25.ax25_ports.ax25Port.AX25Port.outgoing_path', side_effect=RuntimeError('x'), create=True):
            out, nc = self.connect('MD2ABC', 'MD9DIG', 'MD9DIG')
        nc.assert_called_once()

    def test_every_language_has_both_texts(self):
        from cfg.string_tab import STR_TABLE
        for key in ('cli_dup_digi', 'cli_dup_digi_any'):
            texts = STR_TABLE[key]
            self.assertEqual(len(texts), 11, key)
            self.assertTrue(all(t.strip() for t in texts), key)
        self.assertTrue(all('{}' in t for t in STR_TABLE['cli_dup_digi']))
        self.assertEqual(len(set(STR_TABLE['cli_dup_digi'])), 11)


if __name__ == '__main__':
    unittest.main()
