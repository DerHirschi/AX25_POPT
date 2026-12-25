import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
""" KOORDINATION>USERDB-72 (R58): the pure parts the User-DB window imports without the core.
UserDB/userdb_fields.py (field lists, limits, telnet modes of the facade) and UserDB/peer_params_model.py (record
semantics) are split from userdb_ui_port / peer_params; the old modules keep every name, the values stay equal to
their source (telnet_auth). """
import unittest

from UserDB import peer_params, peer_params_model, userdb_fields, userdb_ui_port


class TestUserDbFields(unittest.TestCase):
    def test_facade_uses_the_same_lists(self):
        for name in ('CALL_MAX', 'TEXT_MAX', 'FIELD_MAX', 'SYS_PW_MAX', 'CALLS_MAX', 'ENTRY_FIELDS', 'SET_FIELDS',
                     'ONE_LINE_FIELDS', 'PAC_LEN_RANGE', 'MAX_PAC_RANGE', 'TN_ACCESS_MODES'):
            self.assertIs(getattr(userdb_ui_port, name), getattr(userdb_fields, name), name)

    def test_telnet_modes_are_the_ones_of_telnet_auth(self):
        from ax25.ax25_ports.telnet import telnet_auth as ta
        self.assertEqual(userdb_fields.TN_ACCESS_MODES, ta.TN_ACCESS_MODES)
        for name in ('TN_ACCESS_OFF', 'TN_ACCESS_PASSWORD', 'TN_ACCESS_CALL'):
            self.assertEqual(getattr(userdb_fields, name), getattr(ta, name), name)
        for mode in ta.TN_ACCESS_MODES + ('', None, 'PASSWORD', 'other', 3):
            self.assertEqual(userdb_fields.normalize_access(mode), ta.normalize_access(mode), repr(mode))

    def test_facade_refuses_an_unknown_telnet_mode(self):
        from test_ui_port_s2_facade import fake_core
        from core.ui_port.commands import COMMANDS
        with self.assertRaises(ValueError):
            COMMANDS['userdb.telnet_access_set'].fnc(fake_core(), call='MD1ABC', mode='PASSWORD', password='')

    def test_window_model_takes_the_facade_values(self):
        from gui.UserDB import telnet_access_model as tm
        self.assertIs(tm.TN_ACCESS_MODES, userdb_fields.TN_ACCESS_MODES)
        self.assertEqual(tm.normalize_access('x'), 'off')


class TestPeerParamsModel(unittest.TestCase):
    def test_store_module_keeps_every_name(self):
        public = [n for n in vars(peer_params_model) if not n.startswith('__')
                  and n not in ('json', 'math', 'time') and (not n.startswith('_') or n in ('_int', '_num'))]
        self.assertIn('display_rows', public)
        for name in public:
            self.assertIs(getattr(peer_params, name), getattr(peer_params_model, name), name)

    def test_view_reads_the_model(self):
        from UserDB import peer_params_view as pv
        self.assertIs(pv.pp, peer_params_model)
        rec = peer_params_model.empty_record('MD1ABC', 1, now=1000.0)
        self.assertEqual([r['param'] for r in peer_params_model.display_rows(rec)][:4], list(peer_params.PARAMS))


if __name__ == '__main__':
    unittest.main()
