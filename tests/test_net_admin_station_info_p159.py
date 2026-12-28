"""
P159 (SECURITY>KOORDINATION-716 MUSS 2, CORE>WEB-14): the area station_info over the net. What MAP shows to other
users opened wider - an access public (False -> True), a public address new or changed, a key the area does not
know - needs the step-up 'switch' and raises the notice remote_protection_off, over cfg.set and over cfg.patch;
narrowing stays free. A rule that cannot be loaded or fails counts as a widening (fail closed).
Host names under example.org, ports from 10093.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import copy
import unittest
from types import SimpleNamespace
from unittest import mock

from core.ui_port import commands, net_admin, secret_gate
from core.ui_port.commands import COMMANDS, CommandRefused

REC = SimpleNamespace(account='MD5ADM', id=7)
STORED = {'access': {'web_bbs': {'public': True, 'addr': 'bbs.example.org'},
                     'tnport_3': {'public': False, 'addr': ''}}}


def changed(**entries):
    new = copy.deepcopy(STORED)
    new['access'].update(entries)
    return new


class Case(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(net_admin, '_stored', lambda area: copy.deepcopy(STORED)
                              if area == 'station_info' else {})
        p.start()
        self.addCleanup(p.stop)

    @staticmethod
    def ways(new):
        return [(COMMANDS['cfg.set'], {'area': 'station_info', 'value': new})]

    def gate(self, cmd, args, step_up_ok=False):
        with mock.patch.object(secret_gate, 'step_up_on', return_value=True), \
                mock.patch.object(secret_gate, 'step_up_ok', return_value=step_up_ok):
            commands._step_up_gate(REC, 'net', 'admin', cmd, args)

    def assert_widening(self, cmd, args, path):
        self.assertEqual(net_admin.step_up_need(cmd, args, REC), 'switch')
        with self.assertRaises(CommandRefused) as ctx:
            self.gate(cmd, args)
        self.assertIn(secret_gate.STEP_UP_REQUIRED, str(ctx.exception))
        self.gate(cmd, args, step_up_ok=True)
        kind, text = net_admin.plan_notice(cmd, args, REC)
        self.assertEqual(kind, 'remote_protection_off')
        self.assertIn(path, text)
        self.assertNotIn('example', text)       # never the address in the notice

    def assert_free(self, cmd, args):
        self.assertEqual(net_admin.step_up_need(cmd, args, REC), '')
        self.gate(cmd, args)
        notice = net_admin.plan_notice(cmd, args, REC)
        self.assertNotEqual(notice[0] if notice else '', 'remote_protection_off')


class TestCfgSet(Case):
    def test_public_on(self):
        for cmd, args in self.ways(changed(tnport_3={'public': True, 'addr': ''})):
            self.assert_widening(cmd, args, 'station_info.access.tnport_3.public')

    def test_addr_new_or_changed(self):
        for new, path in ((changed(tnport_3={'public': False, 'addr': 'tn.example.org:10094'}),
                           'station_info.access.tnport_3.addr'),
                          (changed(web_bbs={'public': True, 'addr': 'www.example.org'}),
                           'station_info.access.web_bbs.addr')):
            for cmd, args in self.ways(new):
                with self.subTest(path=path):
                    self.assert_widening(cmd, args, path)

    def test_unknown_or_odd_form(self):
        for new, path in (({'access': {}, 'extra': True}, 'station_info.extra'),
                          (changed(web_evil={'public': False}), 'station_info.access.web_evil'),
                          (changed(web_bbs={'public': 'yes', 'addr': 'bbs.example.org'}),
                           'station_info.access.web_bbs.public'),
                          ({'access': ['web_bbs']}, 'station_info.access'),
                          ('x', 'station_info')):
            for cmd, args in self.ways(new):
                with self.subTest(new=new):
                    self.assert_widening(cmd, args, path)

    def test_narrowing_and_no_change_are_free(self):
        for new in (copy.deepcopy(STORED), {'access': {}},
                    changed(web_bbs={'public': False, 'addr': 'bbs.example.org'}),
                    changed(web_bbs={'public': True, 'addr': ''}),
                    changed(web_bbs={'public': True, 'addr': '***'})):     # the redact mark: unchanged
            for cmd, args in self.ways(new):
                with self.subTest(new=new):
                    self.assert_free(cmd, args)

    def test_rule_that_fails_is_a_widening(self):
        cmd, args = self.ways(copy.deepcopy(STORED))[0]
        with mock.patch.dict('sys.modules', {'cfg.station_info_cfg': None}):      # the import fails
            self.assertEqual(net_admin.protection_off('station_info', STORED, STORED), ['station_info'])
            self.assertEqual(net_admin.step_up_need(cmd, args, REC), 'switch')
        with mock.patch('cfg.station_info_cfg.widened', side_effect=RuntimeError):
            self.assertEqual(net_admin.protection_off('station_info', STORED, STORED), ['station_info'])

    def test_not_in_protect_off(self):
        """ CORE>WEB-14 point 2: the rule runs once on the whole area, never as a PROTECT_OFF key """
        self.assertNotIn('station_info', net_admin.PROTECT_OFF)


class TestCfgPatch(Case):
    """ a key left out of cfg.patch keeps the stored value: no widening (CORE>WEB-14 point 3) """

    def args(self, changes):
        return COMMANDS['cfg.patch'], {'area': 'station_info', 'changes': changes}

    def test_patch_public_on(self):
        cmd, args = self.args({'access.tnport_3.public': True})
        self.assert_widening(cmd, args, 'station_info.access.tnport_3.public')

    def test_patch_addr(self):
        cmd, args = self.args({'access.tnport_3.addr': 'tn.example.org:10094'})
        self.assert_widening(cmd, args, 'station_info.access.tnport_3.addr')

    def test_patch_narrowing_free(self):
        for changes in ({'access.web_bbs.public': False}, {'access.web_bbs.addr': ''},
                        {'access.tnport_3.public': False}):
            with self.subTest(changes=changes):
                self.assert_free(*self.args(changes))


if __name__ == '__main__':
    unittest.main()
