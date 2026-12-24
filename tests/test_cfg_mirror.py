"""Fern-GUI S2 1b (R53, KOORDINATION, SKIZZE_FERN_GUI §3.3): config mirror and version per area (DEV-Config).

* cfg/cfg_versions.py: every Main_CFG writer counts its areas up; announced once, after the lock.
* cfg/cfg_mirror.py: CfgMirror reads like POPT_CFG, one copy per reading call and version; writing only via cfg.set;
  read_area / apply_set for DEV-Core's cfg.get / cfg.set.
"""
import cli  # noqa: F401  (test convention: import cli first)
import ast
import logging
import os
import threading
import unittest

from cfg_tmpdir import TmpDataDirMixin
from test_popt_config_lock import config_writes, ref_members, _main_cfg_class, _decorators
from log_assert import assert_no_logs

from cfg import cfg_mirror as M
from cfg import cfg_versions as V
from cfg.log_helpers import _THROTTLE
from cfg.popt_config import Main_CFG

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(REPO, 'cfg', 'popt_config.py')


def _cls():
    with open(SRC, encoding='utf-8') as f:
        return _main_cfg_class(ast.parse(f.read()))


def _config_keys(func) -> set:
    """ constant keys of self._config[...] / self._config.get(...) in func """
    keys = set()
    for n in ast.walk(func):
        if isinstance(n, ast.Subscript) and isinstance(n.value, ast.Attribute) and n.value.attr == '_config':
            s = n.slice.value if isinstance(n.slice, getattr(ast, 'Index', ())) else n.slice    # Index: Py 3.8
            if isinstance(s, ast.Constant):
                keys.add(s.value)
        elif isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Attribute) \
                and n.func.value.attr == '_config' and n.args and isinstance(n.args[0], ast.Constant):
            keys.add(n.args[0].value)
    return keys


def _lock_free(lock) -> bool:
    """ True if another thread can take the lock now """
    got = []

    def probe():
        ok = lock.acquire(timeout=0.5)
        got.append(ok)
        if ok:
            lock.release()
    t = threading.Thread(target=probe)
    t.start()
    t.join()
    return got[0]


class Tables(unittest.TestCase):
    """ The tables follow Main_CFG: a new setter or getter without an entry makes this red. """

    def setUp(self):
        self.cls = _cls()
        self.funcs = {f.name: f for f in self.cls.body if isinstance(f, ast.FunctionDef)}
        self.members = ref_members(self.cls)

    def test_every_writer_has_areas(self):
        missing = []
        for name, func in self.funcs.items():
            if name.startswith('_') or name in M.READER_AREAS or name in M.PROPERTY_AREAS:
                continue
            if config_writes(func, self.members) and name not in V.WRITER_AREAS:
                missing.append(name)
        self.assertEqual(missing, [])

    def test_writer_table_names_are_locked_methods(self):
        """ Gegenprobe: no stale entry; only locked methods count up """
        for name in V.WRITER_AREAS:
            with self.subTest(name=name):
                self.assertIn(name, self.funcs)
                self.assertIn('_locked', _decorators(self.funcs[name]))

    def test_writer_areas_cover_the_keys_written(self):
        for name, areas in V.WRITER_AREAS.items():
            if areas is V.ARG0:
                continue
            with self.subTest(name=name):
                self.assertLessEqual(_config_keys(self.funcs[name]), set(areas))

    def test_every_reader_is_mapped(self):
        missing = [n for n in self.funcs if n.startswith(('get_', 'load_')) and n not in M.READER_AREAS
                   and n not in M.FACADE_METHODS]
        self.assertEqual(missing, [])
        props = [f.name for f in self.cls.body if isinstance(f, ast.FunctionDef) and 'property' in _decorators(f)]
        self.assertEqual(sorted(props), sorted(M.PROPERTY_AREAS))

    def test_reader_reads_only_its_area(self):
        for name, area in M.READER_AREAS.items():
            if area in (M.CONST, M.ARG0):
                continue
            with self.subTest(name=name):
                self.assertIn(name, self.funcs)
                self.assertLessEqual(_config_keys(self.funcs[name]), {area})

    def test_setters_exist(self):
        for area, setter in M.AREA_SETTERS.items():
            with self.subTest(area=area):
                self.assertIn(setter, self.funcs)
                self.assertEqual(V.WRITER_AREAS[setter][0], area)


class Versions(TmpDataDirMixin, unittest.TestCase):

    def setUp(self):
        super().setUp()
        _THROTTLE.reset('cfg_versions_listener:bad')
        self.cfg = Main_CFG()
        self.cfg.request_save = lambda: True
        self.seen = []
        self.cfg.versions.add_listener(self._listen)

    def _listen(self, area, version):
        self.seen.append((area, version, _lock_free(self.cfg._cfg_lock)))

    def test_writer_counts_its_area_only(self):
        v = self.cfg.versions
        before = v.snapshot()
        self.cfg.set_CFG_aprs_ais(self.cfg.get_CFG_aprs_ais())
        self.assertEqual(v.get('aprs_ais'), before.get('aprs_ais', 0) + 1)
        self.assertEqual(v.get('routing'), before.get('routing', 0))
        self.assertEqual(self.seen, [('aprs_ais', v.get('aprs_ais'), True)])

    def test_set_by_key_counts_the_key(self):
        self.cfg.set_CFG_by_key('pms_quote', {'on': False})
        self.cfg.set_CFG_by_key(cfg_key='pms_quote', data={'on': True})
        self.assertEqual(self.cfg.versions.get('pms_quote'), 2)

    def test_readers_do_not_count(self):
        before = self.cfg.versions.snapshot()
        self.cfg.get_CFG_by_key('routing')
        _ = self.cfg.right_level_tab
        self.cfg.get_port_CFGs()
        self.assertEqual(self.cfg.versions.snapshot(), before)
        self.assertEqual(self.seen, [])

    def test_nested_writer_announces_once_after_the_lock(self):
        """ set_web_listener calls set_web_cfg: one count per call, both announced after the outer one """
        self.cfg.set_web_listener('sys', enabled=False)
        self.assertTrue(self.seen)
        self.assertTrue(all(free for _a, _v, free in self.seen))
        self.assertEqual({a for a, _v, _f in self.seen}, {'web'})

    def test_bad_listener_never_breaks_the_writer(self):
        def bad(area, version):
            raise ValueError('boom')
        self.cfg.versions.add_listener(bad)
        with self.assertLogs('cfg.cfg_versions', logging.WARNING) as log:
            self.cfg.set_CFG_MH(self.cfg.get_CFG_MH())
        self.assertIn('boom', '\n'.join(log.output))
        self.assertEqual(self.cfg.versions.get('mh_cfg'), 1)
        self.assertEqual(len(self.seen), 1)          # the good listener still ran

    def test_epoch_differs_per_process_object(self):
        self.assertNotEqual(V.AreaVersions().epoch, V.AreaVersions().epoch)


class Mirror(TmpDataDirMixin, unittest.TestCase):

    def setUp(self):
        super().setUp()
        self.cfg = Main_CFG()
        self.cfg.request_save = lambda: True
        self.mirror = M.CfgMirror(cfg=self.cfg)

    def test_reads_like_popt_cfg(self):
        for name, args in (('get_CFG_aprs_ais', ()), ('get_port_CFGs', ()), ('get_BBS_cfg', ()),
                           ('get_CFG_by_key', ('pms_quote',)), ('get_digi_default_CFG', ()),
                           ('get_guiCFG_language', ())):
            with self.subTest(name=name):
                self.assertEqual(getattr(self.mirror, name)(*args), getattr(self.cfg, name)(*args))
        self.assertEqual(self.mirror.global_rights, self.cfg.global_rights)
        self.assertEqual(self.mirror.right_level_tab, self.cfg.right_level_tab)

    def test_one_copy_per_version(self):
        first = self.mirror.get_CFG_by_key('pms_quote')
        self.assertIsNot(first, self.cfg.get_CFG_by_key('pms_quote'))     # a copy, never the live dict
        self.assertIs(self.mirror.get_CFG_by_key('pms_quote'), first)     # no copy per read
        self.assertEqual(self.mirror.stats()['fills'], 1)
        self.cfg.set_CFG_aprs_ais(self.cfg.get_CFG_aprs_ais())            # other area: still the same copy
        self.assertIs(self.mirror.get_CFG_by_key('pms_quote'), first)
        self.cfg.set_CFG_by_key('pms_quote', {'on': False, 'max_lines': 7, 'cut_old': True})
        second = self.mirror.get_CFG_by_key('pms_quote')
        self.assertIsNot(second, first)
        self.assertEqual(second['max_lines'], 7)

    def test_arguments_have_own_copies(self):
        self.assertEqual(self.mirror.get_CFG_by_key('pms_quote'), self.cfg.get_CFG_by_key('pms_quote'))
        self.assertEqual(self.mirror.get_CFG_by_key('pms_signatures'), self.cfg.get_CFG_by_key('pms_signatures'))
        self.assertEqual(self.mirror.stats()['cached'], 2)

    def test_writing_on_the_mirror_is_refused(self):
        for name in ('set_CFG_aprs_ais', 'save_guiPARM_main', 'del_port_CFG_fm_id', 'set_something_new'):
            with self.subTest(name=name):
                with self.assertRaises(M.MirrorWriteError):
                    getattr(self.mirror, name)
        with self.assertRaises(AttributeError):
            self.mirror.dump_main_bytes     # no reading method: not offered at all

    def test_tampered_finds_in_place_changes(self):
        value = self.mirror.get_CFG_aprs_ais()
        self.mirror.get_BBS_cfg()
        self.assertEqual(self.mirror.tampered(), [])          # Gegenprobe: untouched copies
        value['changed_in_place'] = 1
        self.assertEqual(self.mirror.tampered(), [('get_CFG_aprs_ais', ())])

    def test_set_sends_cfg_set_with_the_version_read(self):
        calls = []

        class Client:
            def call(self, name, **args):
                calls.append((name, args))
                return 'job1'
        mirror = M.CfgMirror(client=Client(), cfg=self.cfg)
        value = mirror.get_CFG_by_key('pms_quote')
        self.cfg.set_CFG_by_key('pms_quote', dict(value))     # someone else changed it meanwhile
        self.assertEqual(mirror.set('pms_quote', value), 'job1')
        self.assertEqual(calls[0][0], 'cfg.set')
        self.assertEqual(calls[0][1]['area'], 'pms_quote')
        self.assertEqual(calls[0][1]['base_version'], 0)      # the version this GUI saw, not the newer one
        self.assertIsNot(calls[0][1]['value'], value)

    def test_set_without_client_is_refused(self):
        with self.assertRaises(M.MirrorWriteError):
            self.mirror.set('pms_quote', {})

    def test_gui_area_is_written_locally(self):
        parm = self.mirror.load_guiPARM_main()
        parm = dict(parm, gui_lang=2)
        self.assertIsNone(self.mirror.set('gui_main_parm', parm))
        self.assertEqual(self.cfg.get_guiCFG_language(), 2)
        self.assertEqual(self.mirror.get_guiCFG_language(), 2)
        with self.assertRaises(M.MirrorWriteError):
            self.mirror.set_gui('routing', {})

    def test_on_cfg_changed_drops_the_area(self):
        first = self.mirror.get_BBS_cfg()
        self.mirror.on_cfg_changed('bbs_main', 5)
        self.assertIsNot(self.mirror.get_BBS_cfg(), first)


class CoreSide(TmpDataDirMixin, unittest.TestCase):
    """ read_area / apply_set: what DEV-Core's cfg.get / cfg.set call """

    def setUp(self):
        super().setUp()
        self.cfg = Main_CFG()
        self.saves = []
        self.cfg.request_save = lambda: self.saves.append(1) or True

    def test_read_area(self):
        got = M.read_area('bbs_main', cfg=self.cfg)
        self.assertEqual(got['version'], 0)
        self.assertEqual(got['value'], self.cfg.get_CFG_by_key('bbs_main'))
        self.assertIsNot(got['value'], self.cfg.get_CFG_by_key('bbs_main'))
        self.assertEqual(M.read_area('no_such_area', cfg=self.cfg), {'area': 'no_such_area', 'version': 0,
                                                                     'value': None})

    def test_set_applies_normalized_counts_and_saves(self):
        seen = []
        self.cfg.versions.add_listener(lambda a, v: seen.append((a, v, _lock_free(self.cfg._cfg_lock))))
        ok, err, version = M.apply_set('pms_quote', {'on': True, 'max_lines': 999, 'cut_old': True}, 0, cfg=self.cfg)
        self.assertEqual((ok, err, version), (True, '', 1))
        self.assertEqual(self.cfg.get_CFG_by_key('pms_quote')['max_lines'], 200)
        self.assertEqual(self.saves, [1])
        self.assertEqual(seen, [('pms_quote', 1, True)])

    def test_set_uses_the_area_setter(self):
        routing = self.cfg.get_routing_cfg()
        with assert_no_logs(self, 'cfg.cfg_mirror', logging.WARNING):
            ok, err, _v = M.apply_set('routing', routing, 0, cfg=self.cfg)
        self.assertTrue(ok, err)
        self.assertEqual(self.cfg.versions.get('routing'), 1)

    def test_stale_base_version_is_refused(self):
        """ two GUIs: the second one still has version 0 """
        self.assertTrue(M.apply_set('pms_quote', {'on': False}, 0, cfg=self.cfg)[0])
        self.assertEqual(M.apply_set('pms_quote', {'on': True}, 0, cfg=self.cfg), (False, M.ERR_STALE, 1))
        self.assertFalse(self.cfg.get_CFG_by_key('pms_quote')['on'])
        self.assertEqual(self.saves, [1])

    def test_refusals(self):
        before = self.cfg.versions.snapshot()
        cases = (
            ('no_such_area', {}, (False, M.ERR_UNKNOWN, 0)),
            ('gui_main_parm', {}, (False, M.ERR_NOT_SETTABLE, 0)),
            ('cfg_schema', 9, (False, M.ERR_NOT_SETTABLE, 0)),
            ('bbs_main', ['no', 'dict'], (False, M.ERR_INVALID, 0)),
            ('first_setup', 'yes', (False, M.ERR_INVALID, 0)),
        )
        for area, value, want in cases:
            with self.subTest(area=area):
                self.assertEqual(M.apply_set(area, value, 0, cfg=self.cfg), want)
        self.assertEqual(self.saves, [])
        self.assertEqual(self.cfg.versions.snapshot(), before)

    def test_port_records(self):
        port = {'parm_PortTyp': 'KISSTCP', 'parm_PortNr': 3}
        with assert_no_logs(self, 'cfg.cfg_mirror', logging.WARNING):
            ok, err, version = M.apply_set('port_cfgs', {3: port}, 0, cfg=self.cfg)
        self.assertTrue(ok, err)
        self.assertEqual(self.cfg.get_port_CFG_fm_id(3)['parm_PortTyp'], 'KISSTCP')
        # removing a port is no cfg.set
        with self.assertLogs('cfg.cfg_mirror', logging.WARNING):
            self.assertEqual(M.apply_set('port_cfgs', {}, version, cfg=self.cfg), (False, M.ERR_INVALID, version))
        self.assertIn(3, self.cfg.get_port_CFGs())
        with self.assertLogs('cfg.cfg_mirror', logging.WARNING):
            self.assertFalse(M.apply_set('port_cfgs', {3: port, 4: {'parm_PortNr': 4}}, version, cfg=self.cfg)[0])
        self.assertNotIn(4, self.cfg.get_port_CFGs())

    def test_facade_methods_for_core(self):
        """ names agreed with DEV-Core (CORE>CONFIG-31) """
        seen = []
        areas = self.cfg.cfg_areas()
        self.assertIsInstance(areas, tuple)
        for area in ('port_cfgs', 'stat_cfgs', 'bbs_main', 'aprs_ais', 'routing', 'pms_quote', 'glb_rights'):
            self.assertIn(area, areas)
        version, value = self.cfg.get_area('pms_quote')
        self.assertEqual(value, self.cfg.get_CFG_by_key('pms_quote'))
        with self.assertRaises(ValueError):
            self.cfg.get_area('no_such_area')
        self.cfg.add_change_listener(lambda a, v: seen.append((a, v)))
        new = self.cfg.set_area('pms_quote', dict(value, max_lines=3), version)
        self.assertEqual(new, version + 1)
        self.assertEqual(seen, [('pms_quote', new)])
        self.assertEqual(self.saves, [])                 # no save: DEV-Core plans the autosave
        with self.assertRaises(M.StaleVersion):
            self.cfg.set_area('pms_quote', value, version)
        self.assertTrue(issubclass(M.StaleVersion, ValueError))
        for area, val in (('gui_main_parm', {}), ('bbs_main', []), ('no_such_area', {})):
            with self.subTest(area=area):
                with self.assertRaises(ValueError) as ctx:
                    self.cfg.set_area(area, val, 0)
                self.assertNotIsInstance(ctx.exception, M.StaleVersion)
        self.assertEqual(self.cfg.get_CFG_by_key('pms_quote')['max_lines'], 3)

    def test_mirror_and_core_together(self):
        """ GUI A sets through a client that runs apply_set; GUI B with the older copy is refused """
        cfg = self.cfg

        class Client:
            def __init__(self):
                self.results = []

            def call(self, name, **args):
                self.results.append(M.apply_set(args['area'], args['value'], args['base_version'], cfg=cfg))
                return len(self.results)
        ca, cb = Client(), Client()
        gui_a, gui_b = M.CfgMirror(client=ca, cfg=cfg), M.CfgMirror(client=cb, cfg=cfg)
        qa, qb = dict(gui_a.get_CFG_by_key('pms_quote')), dict(gui_b.get_CFG_by_key('pms_quote'))
        qa['max_lines'] = 5
        gui_a.set('pms_quote', qa)
        self.assertEqual(ca.results, [(True, '', 1)])
        self.assertEqual(gui_a.get_CFG_by_key('pms_quote')['max_lines'], 5)
        self.assertEqual(gui_b.get_CFG_by_key('pms_quote')['max_lines'], 5)     # B sees the new version
        qb['max_lines'] = 9
        gui_b._seen['pms_quote'] = 0                    # B edits the copy it read before A's change
        gui_b.set('pms_quote', qb)
        self.assertEqual(cb.results, [(False, M.ERR_STALE, 1)])
        self.assertEqual(cfg.get_CFG_by_key('pms_quote')['max_lines'], 5)


if __name__ == '__main__':
    unittest.main()
