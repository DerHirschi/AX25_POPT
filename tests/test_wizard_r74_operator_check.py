"""
R74 PRIO 108 (setup check, berichte/SKIZZE_PRUEFREGELN_PRIO108_109.md Q1-Q6): remote GUI accounts with the role
operator (UserDB gui_role) work QSOs only on stations of their base call on a port, type USER or NO-CLI
(core.ui_port.net_chan - the check takes the same normalizer, SECURITY>CORE-106 SOLL 3 a).

  op_no_station  no station of the account's call on any port          WARN  station
  op_type        stations on ports, none USER/NO-CLI                    WARN  station
  op_reads_all   it reads every incoming QSO on these stations          INFO  remote GUI
  op_gui_off     the remote GUI off                                     INFO  remote GUI
  op_no_connect  gui.remote_system not True: no connect from the net    INFO  remote GUI
Q2 dropped (the account is the base call), Q6 dropped (wz_ck_rgui_no_tls).
"""
import unittest
from types import SimpleNamespace
from unittest import mock

from core.wizard import setup_check as sc

STATIONS = {'MD1ABC': {'stat_parm_cli': 'USER'}, 'MD1ABC-8': {'stat_parm_cli': 'BOX'},
            'MD2ABC-3': {'stat_parm_cli': 'NODE'}, 'MD4ABC': {'stat_parm_cli': 'USER'}}
PORTS = {0: {'parm_StationCalls': ['MD1ABC', 'MD1ABC-8', 'MD2ABC-3']}}
GUI_ON = {'gui': {'enabled': True, 'remote_system': True}}


def _ck(ops, stations=STATIONS, ports=PORTS, web=GUI_ON):
    return [(f.text_key, f.args, f.fix, f.area) for f in sc._check_operator(stations, ports, web, ops)]


class TestRules(unittest.TestCase):
    def test_works(self):
        self.assertEqual(_ck(['MD1ABC']), [('wz_ck_op_reads_all', ('MD1ABC',), 'remote_gui', 'web')])

    def test_no_operators_no_words(self):
        for ops in (None, []):
            self.assertEqual(_ck(ops, web={'gui': {'enabled': False}}), [])

    def test_q1_no_station_on_a_port(self):
        # MD3ABC has nothing, MD4ABC a station but on no port
        self.assertEqual(_ck(['MD3ABC', 'MD4ABC']),
                         [('wz_ck_op_no_station', ('MD3ABC, MD4ABC',), 'settings', 'station')])

    def test_q1_ssid_counts_base(self):
        # MD2ABC-3 is a station of MD2ABC (exact with SSID on the port): no Q1, but Q4
        out = _ck(['MD2ABC'])
        self.assertEqual(out, [('wz_ck_op_type', ('MD2ABC',), 'settings', 'station')])

    def test_q4_counter(self):
        st = dict(STATIONS, **{'MD2ABC-3': {'stat_parm_cli': 'NO-CLI'}})
        self.assertEqual([k for k, *_ in _ck(['MD2ABC'], stations=st)], ['wz_ck_op_reads_all'])
        st = dict(STATIONS, **{'MD2ABC-3': {}})        # no type: NO-CLI as in the core
        self.assertEqual([k for k, *_ in _ck(['MD2ABC'], stations=st)], ['wz_ck_op_reads_all'])

    def test_port_call_not_a_station(self):
        ports = {0: {'parm_StationCalls': ['MD5ABC']}}          # on the port but no station config
        self.assertEqual([k for k, *_ in _ck(['MD5ABC'], ports=ports)], ['wz_ck_op_no_station'])

    def test_q5(self):
        self.assertIn(('wz_ck_op_gui_off', (), 'remote_gui', 'web'),
                      _ck(['MD1ABC'], web={'gui': {'enabled': False, 'remote_system': True}}))
        out = _ck(['MD1ABC'], web={'gui': {'enabled': True, 'remote_system': 'yes'}})
        self.assertIn(('wz_ck_op_no_connect', (), 'remote_gui', 'web'), out)
        self.assertNotIn('wz_ck_op_gui_off', [k for k, *_ in out])
        self.assertEqual(len(_ck(['MD1ABC'], web=None)), 1)         # not known: only reads_all

    def test_q5_only_for_working_accounts(self):
        self.assertEqual([k for k, *_ in _ck(['MD3ABC'], web={'gui': {'enabled': False}})],
                         ['wz_ck_op_no_station'])

    def test_listed(self):
        ops = ['MD3ABC', 'MD5ABC', 'MD6ABC', 'MD7ABC']
        self.assertEqual(_ck(ops)[0][1], ('MD3ABC, MD5ABC, MD6ABC (+1)',))

    def test_without_net_chan_silent(self):
        with mock.patch.dict('sys.modules', {'core.ui_port.net_chan': None}):
            self.assertEqual(_ck(['MD3ABC']), [])

    def test_through_check_setup(self):
        out = sc.check_setup(STATIONS, PORTS, [], '', web_cfg=GUI_ON, operators=['MD3ABC'])
        self.assertIn('wz_ck_op_no_station', [f.text_key for f in out])


class _Entry:
    def __init__(self, role, pw='h'):
        self.gui_role, self.gui_pw_hash = role, pw


class TestFacts(unittest.TestCase):
    def _facts(self, db):
        def role_of(call, _db):
            e = db.get(call)
            return e.gui_role if e and e.gui_pw_hash else ''
        with mock.patch('UserDB.UserDBmain.USER_DB', SimpleNamespace(db=db)), \
                mock.patch('UserDB.rights_manager.gui_role_of', side_effect=role_of):
            return sc.operator_facts()

    def test_only_operators_base_calls(self):
        db = {'MD1ABC': _Entry('operator'), 'MD2ABC': _Entry('admin'), 'MD3ABC': _Entry('operator', pw=None),
              'MD4ABC-7': _Entry('operator'), 'MD5ABC': _Entry('viewer'), 'MD6ABC': _Entry('operator')}
        self.assertEqual(self._facts(db), ['MD1ABC', 'MD6ABC'])

    def test_real_gui_role_of(self):
        from UserDB import rights_manager
        db = SimpleNamespace(db={'MD1ABC': 1}, get_entry=lambda call, add_new=False: (
            SimpleNamespace(gui_role='operator', gui_pw_hash='h') if call == 'MD1ABC' else None))
        with mock.patch('UserDB.UserDBmain.USER_DB', db), \
                mock.patch.object(rights_manager, 'blocked_reason', return_value=''):
            self.assertEqual(sc.operator_facts(), ['MD1ABC'])

    def test_error_none(self):
        with mock.patch('UserDB.rights_manager.gui_role_of', side_effect=RuntimeError('x')), \
                mock.patch('UserDB.UserDBmain.USER_DB', SimpleNamespace(db={'MD1ABC': 1})):
            self.assertIsNone(sc.operator_facts())

    def test_check_popt_cfg_reads_them(self):
        with mock.patch.object(sc, 'operator_facts', return_value=['MD9ABC']) as of:
            out = sc.check_popt_cfg()
        of.assert_called_once()
        self.assertIn('wz_ck_op_no_station', [f.text_key for f in out])


class TestSameRuleAsTheCore(unittest.TestCase):
    """ the check names what net_chan.connect_refusal / net_chan_refusal take: USER/NO-CLI, exact calls """

    def test_types(self):
        from core.ui_port import net_chan
        self.assertEqual(net_chan.USER_CLI_TYPES, frozenset({'USER', 'NO-CLI'}))
        self.assertEqual(net_chan.exact_call('md1abc-0'), 'MD1ABC')


class TestTexts(unittest.TestCase):
    KEYS = ('wz_ck_op_no_station', 'wz_ck_op_type', 'wz_ck_op_reads_all', 'wz_ck_op_gui_off', 'wz_ck_op_no_connect')

    def test_eleven_languages(self):
        from cfg.string_tab_wizard import STR_TABLE_WIZARD
        for key in self.KEYS:
            texts = STR_TABLE_WIZARD[key]
            self.assertEqual(len(texts), 11, key)
            self.assertEqual(len(set(texts)), 11, key)
            for nr, text in enumerate(texts):
                self.assertLessEqual(len(text.format('MD1ABC')), 120, (key, nr))


if __name__ == '__main__':
    unittest.main()
