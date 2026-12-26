import cli  # noqa: F401  (import order: avoids circular imports)
"""
A configuration import keeps the remote GUI listener web.gui wholly local (SECURITY>KOORDINATION-405 S2, R67), and
brings no key it does not know (SECURITY>KOORDINATION-408, R68).

Found by DEV-Security: IMPORT_LOCAL_PATHS['web'] (cfg/cfg_transfer.py) named for web.gui only the bind, port and TLS
keys, so a foreign file could raise its limits - idle_s, max_s, keepalive, max_gui, max_unauth, max_conn,
max_conn_ip, login_deadline_s, max_body. Now every key of the factory area stays local, 'enabled' aside: a file
may switch the listener off, never on (tests/test_cfg_import_listeners_r66.py). Counter-checks: --local at the
console takes the file, and the browser areas still take their limits from a file.
"""
import copy
import unittest

from cfg import cfg_transfer as T
from cfg.popt_config import Main_CFG
from cfg import web_cfg
from cfg.web_cfg import GUI_AREA, GUI_RANGES, getNew_web_area_cfg, normalize_web_area_cfg
from cfg_tmpdir import TmpDataDirMixin

LIMITS = ('idle_s', 'max_s', 'keepalive', 'max_gui', 'max_unauth', 'max_conn', 'max_conn_ip', 'login_deadline_s',
          'max_body')
# raised, but inside the ranges of cfg/web_cfg.py (GUI_RANGES: max_conn 1..32, max_conn_ip 1..16 since R68), so the
# normalizer keeps them and only the import rule decides
RAISED = dict(idle_s=7200, max_s=3 * 24 * 3600, keepalive=7200.0, max_gui=8, max_unauth=8, max_conn=30,
              max_conn_ip=15, login_deadline_s=59.0, max_body=200 * 1024)


class _Base(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.cfg = Main_CFG()
        web = self.cfg.get_web_cfg()
        web[GUI_AREA] = normalize_web_area_cfg(GUI_AREA, {})
        self.cfg.set_web_cfg(web)


class TestWebGuiLimitsLocal(_Base):

    def doc(self, area=GUI_AREA):
        doc = T.build_export(self.cfg, sections=['web'], strip_addresses=False)
        doc['sections']['web']['web'].setdefault(area, {}).update(RAISED)
        return doc

    def test_raised_values_are_a_change(self):     # the probe really differs from the local values
        local = self.cfg.get_web_cfg()[GUI_AREA]
        self.assertEqual([k for k in LIMITS if RAISED[k] == local[k]], [])
        self.assertEqual(normalize_web_area_cfg(GUI_AREA, dict(local, **RAISED))[LIMITS[0]], RAISED[LIMITS[0]])

    def test_import_changes_no_limit(self):
        before = copy.deepcopy(self.cfg.get_web_cfg()[GUI_AREA])
        preview = T.preview_import(self.cfg, self.doc())
        for key in LIMITS:
            self.assertIn(f'web.gui.{key}', preview['web']['kept_local'])
        T.apply_import(self.cfg, self.doc(), backup=False)
        self.assertEqual(self.cfg.get_web_cfg()[GUI_AREA], before)

    def test_every_key_but_enabled_is_local(self):     # a new key of the area is covered at once
        paths = {p[1] for p in T.IMPORT_LOCAL_PATHS['web'] if p[0] == GUI_AREA}
        self.assertEqual(paths, set(getNew_web_area_cfg(GUI_AREA)) - {'enabled'})

    def test_without_local_area_the_file_brings_no_limit(self):
        web = self.cfg.get_web_cfg()
        web.pop(GUI_AREA)
        self.cfg.set_web_cfg(web)
        T.apply_import(self.cfg, self.doc(), backup=False)
        gui = self.cfg.get_web_cfg().get(GUI_AREA) or normalize_web_area_cfg(GUI_AREA, {})
        factory = normalize_web_area_cfg(GUI_AREA, {})
        self.assertEqual({k: gui[k] for k in LIMITS}, {k: factory[k] for k in LIMITS})
        self.assertIs(gui['enabled'], False)

    def test_local_import_takes_them(self):        # counter-check: --local at the console takes the file
        T.apply_import(self.cfg, self.doc(), backup=False, local=True)
        gui = self.cfg.get_web_cfg()[GUI_AREA]
        self.assertEqual({k: gui[k] for k in LIMITS}, RAISED)

    def test_raised_values_inside_the_gui_ranges(self):
        for key, (lo, hi) in GUI_RANGES.items():
            if key in RAISED:
                self.assertTrue(lo <= RAISED[key] <= hi, (key, RAISED[key], (lo, hi)))

    def test_local_import_above_the_range_is_capped_and_said(self):    # --local: the limit, one INFO line
        web_cfg._clamp_said.clear()
        self.addCleanup(web_cfg._clamp_said.clear)
        doc = self.doc()
        doc['sections']['web']['web'][GUI_AREA].update(max_conn=200, max_conn_ip=60)
        with self.assertLogs('PoPT', 'INFO') as logs:
            T.apply_import(self.cfg, doc, backup=False, local=True)
            gui = self.cfg.get_web_cfg()[GUI_AREA]
        self.assertEqual((gui['max_conn'], gui['max_conn_ip']),
                         (GUI_RANGES['max_conn'][1], GUI_RANGES['max_conn_ip'][1]))
        said = [r.getMessage() for r in logs.records if 'above the limit' in r.getMessage()]
        self.assertEqual(len([m for m in said if 'max_conn 200' in m]), 1)
        self.assertEqual(len([m for m in said if 'max_conn_ip 60' in m]), 1)

    def test_browser_area_takes_its_limits(self):  # counter-check: only web.gui is wholly local
        T.apply_import(self.cfg, self.doc('bbs'), backup=False)
        bbs = self.cfg.get_web_cfg()['bbs']
        self.assertEqual((bbs['max_conn'], bbs['max_conn_ip']), (RAISED['max_conn'], RAISED['max_conn_ip']))



class TestWebGuiUnknownKeys(_Base):
    """ SECURITY>KOORDINATION-408 (R68 KANN): a key web.gui does not know comes not in with a foreign file; a local
    one stays. Counter-checks: --local takes it, a browser area keeps it as before. """

    def set_local_gui(self, **values):
        web = self.cfg.get_web_cfg()
        web[GUI_AREA].update(values)
        self.cfg.set_web_cfg(web)

    def unknown_doc(self, area=GUI_AREA, **values):
        doc = T.build_export(self.cfg, sections=['web'], strip_addresses=False)
        doc['sections']['web']['web'].setdefault(area, {}).update(values)
        return doc

    def test_unknown_key_dropped(self):
        doc = self.unknown_doc(future_limit=9999, max_streams=50)
        self.assertIn('web.gui.future_limit', T.preview_import(self.cfg, doc)['web']['kept_local'])
        T.apply_import(self.cfg, self.unknown_doc(future_limit=9999, max_streams=50), backup=False)
        gui = self.cfg.get_web_cfg()[GUI_AREA]
        self.assertNotIn('future_limit', gui)
        self.assertNotIn('max_streams', gui)

    def test_local_unknown_key_stays(self):
        self.set_local_gui(future_limit=3)
        T.apply_import(self.cfg, self.unknown_doc(future_limit=9999), backup=False)
        self.assertEqual(self.cfg.get_web_cfg()[GUI_AREA]['future_limit'], 3)
        T.apply_import(self.cfg, T.build_export(self.cfg, sections=['web'], strip_addresses=False), backup=False)
        self.assertEqual(self.cfg.get_web_cfg()[GUI_AREA]['future_limit'], 3)      # file without it: stays

    def test_local_unknown_key_put_back_when_the_file_lacks_it(self):   # SECURITY>PLAN-WIZARD-4
        self.set_local_gui(future_limit=3)
        for mode in (T.MODE_REPLACE, T.MODE_MERGE):
            with self.subTest(mode=mode):
                doc = T.build_export(self.cfg, sections=['web'], strip_addresses=False)
                doc['sections']['web']['web'][GUI_AREA].pop('future_limit')
                self.assertNotIn('future_limit', doc['sections']['web']['web'][GUI_AREA])
                T.apply_import(self.cfg, doc, modes={'web': mode}, backup=False)
                self.assertEqual(self.cfg.get_web_cfg()[GUI_AREA]['future_limit'], 3)

    def test_local_import_lacking_it_drops_it(self):       # counter-check: --local takes the file as it is
        self.set_local_gui(future_limit=3)
        doc = T.build_export(self.cfg, sections=['web'], strip_addresses=False)
        doc['sections']['web']['web'][GUI_AREA].pop('future_limit')
        T.apply_import(self.cfg, doc, modes={'web': T.MODE_REPLACE}, backup=False, local=True)
        self.assertNotIn('future_limit', self.cfg.get_web_cfg()[GUI_AREA])

    def test_local_import_takes_unknown(self):     # counter-check
        T.apply_import(self.cfg, self.unknown_doc(future_limit=9999), backup=False, local=True)
        self.assertEqual(self.cfg.get_web_cfg()[GUI_AREA]['future_limit'], 9999)

    def test_browser_area_keeps_unknown(self):     # counter-check: only web.gui
        T.apply_import(self.cfg, self.unknown_doc('bbs', future_limit=9999), backup=False)
        self.assertEqual(self.cfg.get_web_cfg()['bbs']['future_limit'], 9999)

    def test_bad_values_never_raise(self):
        from cfg import cfg_transfer
        for old, new in ((None, {'gui': {'x': 1}}), ({'gui': 'x'}, {'gui': {'x': 1}}), ({}, {'gui': None}), ({}, [])):
            kept = []
            cfg_transfer._web_gui_unknown_dropped(old, new, kept)
            self.assertNotIn('x', (new.get('gui') or {}) if isinstance(new, dict) else {})


if __name__ == '__main__':
    unittest.main()
