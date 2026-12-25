import cli  # noqa: F401
"""
R63 (SECURITY-312, KOORDINATION): an import from a file (cfg_transfer) only adds to the rights block list (union);
lifting blocks needs the explicit option block_list_remove of cfg.import (admin, like the whole import). The list
goes over the core function behind rights.block_list_set (a fake with its signature here: the function is DEV-Rechte's)
with audit_calls=False. The console (--local) is unchanged. Inventions only (MD<n>xxx).
"""
import copy
import unittest
from unittest import mock

from cfg import cfg_transfer as T
from cfg.popt_config import Main_CFG
from cfg_tmpdir import TmpDataDirMixin
from gui.settings.cfg_transfer import model
from log_assert import assert_no_logs


class FakeCore:
    """ stands for UserDB.rights_ui_port.apply_block_list: checks nothing, writes the list, remembers the call """
    def __init__(self, cfg, fail=None):
        self.cfg, self.fail, self.calls = cfg, fail, []

    def __call__(self, calls, *, origin, audit_calls=True, mode='replace'):
        self.calls.append((list(calls), origin, audit_calls, mode))
        if self.fail:
            raise self.fail
        old = list(self.cfg.global_rights.get('block_list') or [])
        if mode == 'add':
            calls = old + [c for c in calls if c not in old]
        glb = copy.deepcopy(self.cfg.global_rights)
        glb['block_list'] = list(calls)
        self.cfg.set_global_rights(glb)
        return {'calls': list(calls), 'added': [c for c in calls if c not in old],
                'removed': [c for c in old if c not in calls]}


class ImportCase(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.cfg = Main_CFG()
        self.core = FakeCore(self.cfg)
        p = mock.patch.object(T, '_block_list_core', lambda: self.core)
        p.start()
        self.addCleanup(p.stop)
        for name in ('make_backup', '_report_import', '_reload_security'):
            p = mock.patch.object(T, name, lambda *a, **k: '')
            p.start()
            self.addCleanup(p.stop)
        self.cfg.save_MAIN_CFG_to_file = lambda *a, **k: None

    def local(self, calls):
        glb = copy.deepcopy(self.cfg.global_rights)
        glb['block_list'] = list(calls)
        self.cfg.set_global_rights(glb)

    def doc(self, calls):
        doc = T.build_export(self.cfg, sections=['rights'])
        doc = T.loads_export(T.dumps_export(doc))
        doc['sections']['rights']['glb_rights']['block_list'] = list(calls)
        return doc

    def imp(self, calls, **kw):
        return T.apply_import(self.cfg, self.doc(calls), sections=['rights'], who='UI', **kw)

    def now(self):
        return list(self.cfg.global_rights.get('block_list') or [])


class TestUnion(ImportCase):
    def test_shorter_list_removes_nothing(self):
        self.local(['MD2ABC', 'MD3DEF'])
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            res = self.imp(['MD2ABC'])
        self.assertEqual(self.now(), ['MD2ABC', 'MD3DEF'])
        self.assertEqual(res['block_list'], {'added': 0, 'removed': 0})
        self.assertEqual(self.core.calls, [])                       # nothing to do: the core is not asked
        self.assertIn('glb_rights.block_list', res['kept_local'])  # the file's lifting is not taken: said so

    def test_longer_list_adds_over_the_core(self):
        self.local(['MD2ABC'])
        res = self.imp(['md4ghi', 'MD2ABC'])
        self.assertEqual(self.now(), ['MD2ABC', 'MD4GHI'])
        self.assertEqual(res['block_list'], {'added': 1, 'removed': 0})
        self.assertEqual(self.core.calls, [(['MD4GHI', 'MD2ABC'], 'cfg_import', False, 'add')])   # only the file's list, numbers-only audit
        self.assertNotIn('glb_rights.block_list', res['kept_local'])   # taken over the core: no note

    def test_remove_only_with_the_option(self):
        self.local(['MD2ABC', 'MD3DEF'])
        self.imp([])
        self.assertEqual(self.now(), ['MD2ABC', 'MD3DEF'])          # counter-check: without the option
        res = self.imp(['MD3DEF'], block_list_remove=True)
        self.assertEqual(self.now(), ['MD3DEF'])
        self.assertEqual(res['block_list'], {'added': 0, 'removed': 1})

    def test_refused_list_changes_nothing_and_names_no_call(self):
        self.local(['MD2ABC'])
        self.core.fail = ValueError('block list entry 2: no valid call')
        res = self.imp(['MD2ABC', 'X!Y'])
        self.assertEqual(self.now(), ['MD2ABC'])
        self.assertIsNone(res['block_list'])
        self.assertEqual(res['refused'], ['glb_rights.block_list: block list entry 2: no valid call'])
        self.assertNotIn('X!Y', repr(res))
        self.assertEqual(res['sections'], ['rights'])               # the rest of the section is imported

    def test_other_exception_only_by_type(self):
        self.local(['MD2ABC'])
        self.core.fail = RuntimeError('MD4GHI broke')
        res = self.imp(['MD2ABC', 'MD4GHI'])
        self.assertEqual(res['refused'], ['glb_rights.block_list: RuntimeError'])
        self.assertNotIn('MD4GHI', repr(res))

    def test_missing_core_function_is_refused(self):
        self.local(['MD2ABC'])
        with mock.patch.object(T, '_block_list_core', side_effect=ImportError('x')):
            res = self.imp(['MD2ABC', 'MD4GHI'])
        self.assertEqual(self.now(), ['MD2ABC'])
        self.assertEqual(len(res['refused']), 1)

    def test_console_local_unchanged(self):
        """ --local takes the section as a whole (after its own questions): no core call, as before """
        self.local(['MD2ABC', 'MD3DEF'])
        T.apply_import(self.cfg, self.doc(['MD2ABC']), sections=['rights'], who='CONSOLE x', local=True)
        self.assertEqual(self.core.calls, [])
        self.assertEqual(self.now(), ['MD2ABC'])

    def test_preview_numbers_only(self):
        self.local(['MD2ABC', 'MD3DEF'])
        prev = T.preview_import(self.cfg, self.doc(['MD4GHI']), sections=['rights'])['rights']
        self.assertEqual(prev['block_list'], {'added': 1, 'removed': 0})
        prev = T.preview_import(self.cfg, self.doc(['MD4GHI']), sections=['rights'], block_list_remove=True)['rights']
        self.assertEqual(prev['block_list'], {'added': 1, 'removed': 2})
        self.assertNotIn('MD4GHI', repr(prev))
        self.assertEqual(self.now(), ['MD2ABC', 'MD3DEF'])          # a preview writes nothing


class FakeSecurity:
    def __init__(self):
        self.audits = []

    def audit(self, *args, **kwargs):
        self.audits.append((args, kwargs))


class TestRealCore(TmpDataDirMixin, unittest.TestCase):
    """ the same import over the real apply_block_list (DEV-Rechte, R63 RECHTE-44): saved, numbers-only audit """
    def setUp(self):
        super().setUp()
        from UserDB import rights_ui_port as R
        self.cfg = Main_CFG()
        self.sec = FakeSecurity()
        for target, name, new in ((R, '_popt_cfg', lambda: self.cfg), (R, '_get_security', lambda core: self.sec),
                                  (T, 'make_backup', lambda *a, **k: ''), (T, '_report_import', lambda *a, **k: ''),
                                  (T, '_reload_security', lambda *a, **k: '')):
            p = mock.patch.object(target, name, new)
            p.start()
            self.addCleanup(p.stop)

    def set_local(self, calls):
        glb = copy.deepcopy(self.cfg.global_rights)
        glb['block_list'] = list(calls)
        self.cfg.set_global_rights(glb)

    def doc(self, calls):
        doc = T.loads_export(T.dumps_export(T.build_export(self.cfg, sections=['rights'])))
        doc['sections']['rights']['glb_rights']['block_list'] = list(calls)
        return doc

    def test_union_saved_and_audit_numbers_only(self):
        self.set_local(['MD2ABC'])
        res = T.apply_import(self.cfg, self.doc(['MD2ABC', 'MD4GHI', 'MD5JKL']), sections=['rights'], who='UI')
        self.assertEqual(res['refused'], [])
        self.assertEqual(self.cfg.global_rights['block_list'], ['MD2ABC', 'MD4GHI', 'MD5JKL'])
        self.assertEqual(res['block_list'], {'added': 2, 'removed': 0})
        self.assertEqual(len(self.sec.audits), 1)
        text = repr(self.sec.audits)
        for call in ('MD2ABC', 'MD4GHI', 'MD5JKL'):
            self.assertNotIn(call, text)                            # numbers, never the calls
        self.assertIn('2', text)

    def test_shorter_list_and_option(self):
        self.set_local(['MD2ABC', 'MD3DEF'])
        T.apply_import(self.cfg, self.doc(['MD2ABC']), sections=['rights'], who='UI')
        self.assertEqual(self.cfg.global_rights['block_list'], ['MD2ABC', 'MD3DEF'])
        self.assertEqual(self.sec.audits, [])                       # unchanged: no audit
        T.apply_import(self.cfg, self.doc(['MD2ABC']), sections=['rights'], who='UI', block_list_remove=True)
        self.assertEqual(self.cfg.global_rights['block_list'], ['MD2ABC'])
        self.assertEqual(len(self.sec.audits), 1)

    def test_block_set_between_read_and_write_stays(self):
        """ SECURITY>CONFIG-48 SOLL: the console blocks a call after the import has read the list here; the union is
            built by the core under the lock, so that block stays """
        from UserDB import rights_ui_port as R
        self.set_local(['MD2ABC'])
        real = R.apply_block_list

        def console_first(*args, **kwargs):
            self.set_local(['MD2ABC', 'MD6MNO'])                    # the console, between read and write
            return real(*args, **kwargs)
        with mock.patch.object(T, '_block_list_core', lambda: console_first):
            res = T.apply_import(self.cfg, self.doc(['MD2ABC', 'MD4GHI']), sections=['rights'], who='UI')
        self.assertEqual(res['refused'], [])
        self.assertEqual(sorted(self.cfg.global_rights['block_list']), ['MD2ABC', 'MD4GHI', 'MD6MNO'])

    def test_counter_check_replace_would_lose_it(self):
        """ Gegenprobe: the old way (the union computed here, mode 'replace') loses the console's block """
        from UserDB import rights_ui_port as R
        self.set_local(['MD2ABC'])
        new = T.block_list_plan(self.cfg.global_rights['block_list'], ['MD4GHI'])[0]
        self.set_local(['MD2ABC', 'MD6MNO'])
        R.apply_block_list(new, origin='cfg_import', audit_calls=False, mode='replace')
        self.assertNotIn('MD6MNO', self.cfg.global_rights['block_list'])

    def test_bad_entry_refused_by_the_core(self):
        self.set_local(['MD2ABC'])
        res = T.apply_import(self.cfg, self.doc(['MD2ABC', 'not a call']), sections=['rights'], who='UI')
        self.assertEqual(self.cfg.global_rights['block_list'], ['MD2ABC'])
        self.assertEqual(len(res['refused']), 1)
        self.assertNotIn('not a call', repr(res))
        self.assertEqual(self.sec.audits, [])


class TestPlanAndDialog(unittest.TestCase):
    def test_plan(self):
        self.assertEqual(T.block_list_plan(['MD2ABC'], ['md2abc', 'MD4GHI']), (['MD2ABC', 'MD4GHI'], ['MD4GHI'], []))
        self.assertEqual(T.block_list_plan(['MD2ABC'], [], remove=True), ([], [], ['MD2ABC']))
        self.assertEqual(T.block_list_plan(['MD2ABC'], []), (['MD2ABC'], [], []))

    def test_dialog_sends_the_option_only_when_chosen(self):
        form = model.import_form({'sections': ['rights']})
        self.assertFalse(form['block_list_remove'])
        self.assertNotIn('block_list_remove', model.preview_args('/x.json', form))
        form['block_list_remove'] = True
        self.assertTrue(model.preview_args('/x.json', form)['block_list_remove'])
        self.assertTrue(model.import_args('/x.json', form)['block_list_remove'])
        self.assertEqual(model.block_list_counts({'added': 2, 'removed': 0}), (2, 0))
        self.assertIsNone(model.block_list_counts(None))

    def test_dialog_asks_before_lifting(self):
        form = model.import_form({'sections': ['rights', 'ports']})
        rows = [{'name': 'rights', 'block_list': (0, 3)}, {'name': 'ports', 'block_list': None}]
        self.assertEqual(model.block_list_lifts(rows, form), 0)          # counter-check: option off
        form['block_list_remove'] = True
        self.assertEqual(model.block_list_lifts(rows, form), 3)
        form['selected']['rights'] = False
        self.assertEqual(model.block_list_lifts(rows, form), 0)


class TestFacade(unittest.TestCase):
    def test_admin_only(self):
        """ the option exists only in cfg.import, which needs admin; operator and the network are refused """
        import threading
        from core.ui_port import COMMANDS, CommandRefused, LocalClient, NetSession
        from test_ui_port_s2_facade import fake_core
        c = COMMANDS['cfg.import']
        self.assertEqual((c.role, c.local_only), ('admin', True))
        self.assertIn('block_list_remove', c.args)
        core = fake_core()
        self.addCleanup(core.ui_jobs.stop, 2.0)
        core.ui_tasker_thread = threading.current_thread()
        for client in (LocalClient(core, role='operator'), NetSession(core, 'admin')):
            with self.assertRaises(CommandRefused):
                client.call('cfg.import', path='x.json', dry_run=False, block_list_remove=True)


if __name__ == '__main__':
    unittest.main()
