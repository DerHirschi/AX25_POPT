"""
SECURITY>CORE-173 (4), MUSS: wizard.apply from a network admin goes through the area rules of cfg.set
(FACADE_ITEMS). The wizard's apply runs on a copy of the config without its live parts, backup and text files;
the areas it changed are compared with the stored ones (aprs_digi wider -> step-up 'switch' and the notice).
The dry run stores nothing. access (the User-DB itself): a step-up each time, never a dry run. An unknown wizard
or an error in the dry run: refused (fail-closed). Local: unchanged. Calls MD<n>xxx.
"""
import cli  # noqa: F401  (import order)
import unittest
from types import SimpleNamespace
from unittest import mock

import core.ui_port  # noqa: F401  (registers everything)
from cfg.popt_config import POPT_CFG
from core.ui_port import net_admin as na
from core.ui_port.commands import COMMANDS
from core.wizard import wizard_ui_port

NAME = 'wizard.apply'
REC = SimpleNamespace(account='MD5ADM')
TOKEN = 'ab12'


def setUpModule():
    from core.ui_port import areas
    areas.load()


def args(wizard='aprs', state=None):
    return {'wizard': wizard, 'state': dict(state or {}), 'lang': 0, 'token': TOKEN}


def verdict(a, origin='net'):
    entry = COMMANDS[NAME]
    return na.refusal(entry, origin, 'admin', a, REC), na.step_up_need(entry, a, REC), na.plan_notice(entry, a, REC)


class WizardApply(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(na, 'remote_system_on', return_value=False)
        p.start()
        self.addCleanup(p.stop)
        self.digi = dict(POPT_CFG.get_CFG_aprs_digi(), digi_active=False, digi_ports=[1])
        p = mock.patch.object(POPT_CFG, 'get_CFG_aprs_digi', return_value=dict(self.digi))
        p.start()
        self.addCleanup(p.stop)
        self.seen = []

    def fake(self, change):
        """ an aprs wizard apply that writes aprs_digi through its ctx cfg """
        def apply(state, ctx=None):
            self.seen.append(ctx)
            cfg = ctx['cfg']
            cfg.set_CFG_aprs_digi(dict(cfg.get_CFG_aprs_digi(), **change))
            cfg.save_MAIN_CFG_to_file()
            return []
        return mock.patch('core.wizard.aprs_wizard.apply', side_effect=apply)

    def test_dry_wizards_one_list(self):
        self.assertEqual(set(na.WIZARD_DRY), set(wizard_ui_port.DRY_WIZARDS))
        self.assertNotIn('access', wizard_ui_port.DRY_WIZARDS)
        with self.assertRaises(ValueError):
            wizard_ui_port.dry_run_areas('access', {})

    def test_in_facade_items_no_gap(self):
        self.assertIn(NAME, na.FACADE_ITEMS)
        self.assertIn(NAME, na.ARG_RULES)
        self.assertNotIn(NAME, na.KNOWN_GAPS)

    def test_wider_area_asks_step_up_and_notice(self):
        with self.fake({'digi_active': True}), mock.patch.object(na, '_stored', return_value=dict(self.digi)):
            why, need, plan = verdict(args())
        self.assertEqual((why, need), ('', 'switch'))            # not locked
        self.assertIsNotNone(plan)
        self.assertIn('aprs_digi.digi_active', plan[1])

    def test_narrower_needs_nothing(self):
        with self.fake({'digi_ports': []}), mock.patch.object(na, '_stored', return_value=dict(self.digi)):
            self.assertEqual(verdict(args())[:2], ('', ''))

    def test_dry_run_stores_nothing_and_has_no_live_parts(self):
        import copy
        import pickle
        main = type(POPT_CFG)       # on the class: a mock on the instance would be copied into the transaction
        before = pickle.dumps(copy.deepcopy(POPT_CFG._config))
        with self.fake({'digi_active': True}), \
                mock.patch.object(main, 'save_MAIN_CFG_to_file') as real_save, \
                mock.patch.object(main, 'request_save') as real_req:
            items = na.FACADE_ITEMS[NAME](args())
        self.assertEqual([i[0] for i in items], ['aprs_digi'])
        self.assertTrue(items[0][2]['digi_active'])
        for m in (real_save, real_req):
            m.assert_not_called()
        self.assertEqual(pickle.dumps(copy.deepcopy(POPT_CFG._config)), before)
        ctx = self.seen[0]
        self.assertIsNone(ctx['backup'])
        self.assertTrue(set(ctx) <= {'cfg', 'backup', 'lang', 'check_files', 'write_text', 'node'}, set(ctx))
        self.assertIsNot(ctx['cfg'], POPT_CFG)

    def test_access_step_up_without_dry_run(self):
        with mock.patch('core.wizard.access_wizard.apply') as app:
            why, need, _plan = verdict(args('access'))
        app.assert_not_called()
        self.assertEqual((why, need), ('', 'switch'))

    def test_unknown_wizard_and_dry_run_error_refused(self):
        self.assertEqual(verdict(args('nope'))[0], na.CORE_ONLY_TEXT)
        with mock.patch('core.wizard.aprs_wizard.apply', side_effect=RuntimeError('x')):
            self.assertEqual(verdict(args())[0], na.CORE_ONLY_TEXT)

    def test_local_unchanged(self):
        with mock.patch('core.wizard.aprs_wizard.apply') as app:
            self.assertEqual(verdict(args('nope'), origin='local')[0], '')
        app.assert_not_called()

    def test_real_wizards_run_dry(self):
        """ every dry wizard runs on the copy with an empty state: the stored config stays as it was, nothing is
        saved (patched on the class: a mock on the instance would be copied into the transaction) """
        import copy
        import pickle
        main = type(POPT_CFG)
        for wizard in sorted(na.WIZARD_DRY):
            before = pickle.dumps(copy.deepcopy(POPT_CFG._config))
            with self.subTest(wizard), mock.patch.object(main, 'save_MAIN_CFG_to_file') as save, \
                    mock.patch.object(main, 'request_save') as req, \
                    mock.patch.object(main, 'save_PORT_CFG_to_file') as save_p:
                try:
                    wizard_ui_port.dry_run_areas(wizard, {})
                except (KeyError, TypeError, ValueError, AttributeError, IndexError):
                    pass                # an empty state may not be enough: the real run fails the same way
                for m in (save, req, save_p):
                    m.assert_not_called()
                self.assertEqual(pickle.dumps(copy.deepcopy(POPT_CFG._config)), before)

    def test_real_aprs_wizard_dry(self):
        """ the real APRS wizard with a walked state: its areas come out of the copy, the store is unchanged """
        import copy
        import pickle
        from test_wizard_aprs import _walk
        state = _walk({'parts': ['beacon', 'igate'], 'be_comment': 'QTH Testhausen'}).state
        before = pickle.dumps(copy.deepcopy(POPT_CFG._config))
        with mock.patch.object(type(POPT_CFG), 'request_save') as req:
            changed = wizard_ui_port.dry_run_areas('aprs', state)
        req.assert_not_called()
        self.assertIn('aprs_ais', changed)
        self.assertEqual(pickle.dumps(copy.deepcopy(POPT_CFG._config)), before)
        items = na.FACADE_ITEMS[NAME](args('aprs', state))
        self.assertEqual(sorted(i[0] for i in items), sorted(changed))


if __name__ == '__main__':
    unittest.main()
