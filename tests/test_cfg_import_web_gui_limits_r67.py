import cli  # noqa: F401  (import order: avoids circular imports)
"""
A configuration import keeps the remote GUI listener web.gui wholly local (SECURITY>KOORDINATION-405 S2, R67).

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
from cfg.web_cfg import GUI_AREA, getNew_web_area_cfg, normalize_web_area_cfg
from cfg_tmpdir import TmpDataDirMixin

LIMITS = ('idle_s', 'max_s', 'keepalive', 'max_gui', 'max_unauth', 'max_conn', 'max_conn_ip', 'login_deadline_s',
          'max_body')
# raised, but inside the ranges of cfg/web_cfg.py, so the normalizer keeps them and only the import rule decides
RAISED = dict(idle_s=7200, max_s=3 * 24 * 3600, keepalive=7200.0, max_gui=8, max_unauth=8, max_conn=200,
              max_conn_ip=60, login_deadline_s=59.0, max_body=200 * 1024)


class TestWebGuiLimitsLocal(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.cfg = Main_CFG()
        web = self.cfg.get_web_cfg()
        web[GUI_AREA] = normalize_web_area_cfg(GUI_AREA, {})
        self.cfg.set_web_cfg(web)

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

    def test_browser_area_takes_its_limits(self):  # counter-check: only web.gui is wholly local
        T.apply_import(self.cfg, self.doc('bbs'), backup=False)
        bbs = self.cfg.get_web_cfg()['bbs']
        self.assertEqual((bbs['max_conn'], bbs['max_conn_ip']), (RAISED['max_conn'], RAISED['max_conn_ip']))


if __name__ == '__main__':
    unittest.main()
