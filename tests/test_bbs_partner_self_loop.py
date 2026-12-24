"""R48 (KOORDINATION>BBS-74): after node and box were merged into one PoPT, old partner entries point at this
instance itself - via = our node call, AXIP address 127.0.0.1 with our own AXIP port. The forward then runs into
our own digi and loops ('onward link failed, busy'), and the incoming partner check refuses the AXIP address.
Warned (settings check, dialog model, load-time log + one sysop PN per finding), nothing changed.
Invented calls (MD<n>xxx), RFC 5737 / loopback addresses only."""
import cli  # noqa: F401  (import order)
import unittest
from unittest import mock

from bbs import bbs_cfg_check as chk
from fnc.str_fnc import get_strTab
from gui.bbs_gui.bbs_settings import partner_model as pm

OWN = ('MD1BOX', 'MD1NOD', 'MD1NOD-7')
OWN_PORTS = {10093}
PORTS = {1: 'KISSTCP', 3: 'AXIP'}


def entry(**kw):
    base = dict(dest_call='MD6BOX', port_id=3, axip_add=('192.0.2.7', 10095), via_calls=[], fwd_mode='AUTO',
                sf_pw_type='OFF', t_o_dead_conn=5, t_o_next_conn=5)
    base.update(kw)
    return base


def keys(warns):
    return [(f, k) for f, k, _v in warns]


class TestSelfLoopWarnings(unittest.TestCase):
    def test_correct_entry_quiet(self):
        self.assertEqual(chk.self_loop_warnings(entry(), OWN, OWN_PORTS), [])
        self.assertEqual(chk.check_partner('MD6BOX', entry(), PORTS, OWN, own_ports=OWN_PORTS), ([], []))

    def test_merged_instance_entry(self):
        # the entry as found live: via our node, 127.0.0.1 with our own AXIP port
        warns = chk.self_loop_warnings(entry(via_calls=['MD1NOD'], axip_add=('127.0.0.1', 10093)), OWN, OWN_PORTS)
        self.assertEqual(keys(warns), [('via_calls', 'bbs_warn_via_own'), ('axip_add', 'bbs_warn_axip_self')])

    def test_via_own_ssid_and_base(self):
        self.assertEqual(keys(chk.self_loop_warnings(entry(via_calls=['MD1NOD-3']), OWN)),
                         [('via_calls', 'bbs_warn_via_own')])
        self.assertEqual(keys(chk.self_loop_warnings(entry(via_calls=['md1box-0']), OWN)),
                         [('via_calls', 'bbs_warn_via_own')])
        self.assertEqual(chk.self_loop_warnings(entry(via_calls=['MD2NOD']), OWN), [])

    def test_loopback_other_port_is_only_a_hint(self):
        # another program on this computer (e.g. a second box) may be a real partner
        for host in ('127.0.0.1', '127.1.2.3', 'localhost', '::1', '[::1]'):
            warns = chk.self_loop_warnings(entry(axip_add=(host, 10200)), OWN, OWN_PORTS)
            self.assertEqual(keys(warns), [('axip_add', 'bbs_warn_axip_loopback')], host)
        self.assertEqual(chk.self_loop_warnings(entry(axip_add=('192.0.2.1', 10093)), OWN, OWN_PORTS), [])

    def test_without_own_ports_loopback_hint(self):
        self.assertEqual(keys(chk.self_loop_warnings(entry(axip_add=('127.0.0.1', 10093)), OWN)),
                         [('axip_add', 'bbs_warn_axip_loopback')])

    def test_warning_never_blocks_and_nothing_changed(self):
        cfg = entry(via_calls=['MD1NOD'], axip_add=('127.0.0.1', 10093))
        before = dict(cfg)
        errors, warns = chk.check_partner('MD6BOX', cfg, PORTS, OWN, own_ports=OWN_PORTS)
        self.assertEqual(errors, [])
        self.assertEqual(len(warns), 2)
        self.assertEqual(cfg, before)

    def test_check_all_and_dialog_model(self):
        pms = {'user': 'MD1BOX', 'fwd_bbs_cfg': {'MD6BOX': entry(via_calls=['MD1NOD'])}}
        _err, warns = chk.check_all(pms, PORTS, OWN, OWN_PORTS)
        self.assertIn(('MD6BOX.via_calls', 'bbs_warn_via_own', 'MD1NOD'), warns)
        self.assertIn(('MD6BOX.via_calls', 'bbs_warn_via_own', 'MD1NOD'),
                      pm.warnings(pms, 'MD6BOX', PORTS, OWN, own_ports=OWN_PORTS))

    def test_own_axip_ports(self):
        popt = mock.Mock()
        popt.get_port_CFGs.return_value = {
            0: {'parm_PortTyp': 'AXIP', 'parm_PortParm': ('0.0.0.0', 10093)},
            1: {'parm_PortTyp': 'KISSTCP', 'parm_PortParm': ('192.0.2.5', 8001)},
            2: {'parm_PortTyp': 'AXIP', 'parm_PortParm': ('', 'x')}}
        self.assertEqual(chk.own_axip_ports(popt), {10093})

    def test_texts_in_all_languages(self):
        for key in ('bbs_warn_via_own', 'bbs_warn_axip_self', 'bbs_warn_axip_loopback'):
            for lang in range(11):
                text = get_strTab(key, lang)
                self.assertTrue(text and text != key, (key, lang))
                self.assertIn('{}', text, (key, lang))


class TestLoadCheck(unittest.TestCase):
    """ bbs_main._self_loop_check: log every time, one sysop PN per finding, nothing changed but the mark """
    def run_check(self, partners, mark=None):
        from bbs.bbs_main import BBS
        b = object.__new__(BBS)
        b._logTag = 'T: '
        b._pms_cfg = {'user': 'MD1BOX'}
        stored = {'user': 'MD1BOX', 'fwd_bbs_cfg': partners}
        b._fwd_cfg = {k: dict(v) for k, v in partners.items()}
        b.send_sysop_msg = mock.Mock()
        popt = mock.Mock()
        popt.get_stat_CFG_keys.return_value = ['MD1NOD', 'MD1BOX']
        popt.get_port_CFGs.return_value = {0: {'parm_PortTyp': 'AXIP', 'parm_PortParm': ('0.0.0.0', 10093)}}
        popt.get_BBS_cfg.return_value = stored
        with mock.patch('bbs.bbs_main.POPT_CFG', popt):
            found = b._self_loop_check()
        return b, popt, found, stored

    def test_finding_logged_and_one_pn(self):
        bad = entry(via_calls=['MD1NOD'], axip_add=('127.0.0.1', 10093))
        with self.assertLogs('PoPT', 'WARNING') as logs:
            b, popt, found, stored = self.run_check({'MD6BOX': bad})
        self.assertEqual(found, ['MD6BOX'])
        self.assertIn('MD6BOX', ''.join(logs.output))
        b.send_sysop_msg.assert_called_once()
        self.assertIn('FORWARD LOOP', b.send_sysop_msg.call_args.kwargs['topic'])
        saved = stored['fwd_bbs_cfg']['MD6BOX']
        self.assertEqual(saved['via_calls'], ['MD1NOD'])                       # nothing changed
        self.assertEqual(saved['axip_add'], ('127.0.0.1', 10093))
        self.assertTrue(saved['self_loop_hint'])
        popt.request_save.assert_called_once()
        # next start: logged again, no second PN
        with self.assertLogs('PoPT', 'WARNING'):
            b2, popt2, _f, _s = self.run_check({'MD6BOX': dict(saved)})
        b2.send_sysop_msg.assert_not_called()
        popt2.request_save.assert_not_called()

    def test_clean_entry_no_pn_no_save(self):
        b, popt, found, _stored = self.run_check({'MD6BOX': entry()})
        self.assertEqual(found, [])
        b.send_sysop_msg.assert_not_called()
        popt.request_save.assert_not_called()

    def test_repaired_entry_clears_the_mark(self):
        fixed = entry()
        fixed['self_loop_hint'] = 'via_calls=MD1NOD'
        b, popt, found, stored = self.run_check({'MD6BOX': fixed})
        self.assertEqual(stored['fwd_bbs_cfg']['MD6BOX']['self_loop_hint'], '')
        b.send_sysop_msg.assert_not_called()

    def test_runtime_field_survives_a_settings_copy(self):
        self.assertIn('self_loop_hint', chk.RUNTIME_PARTNER_FIELDS)


if __name__ == '__main__':
    unittest.main()
