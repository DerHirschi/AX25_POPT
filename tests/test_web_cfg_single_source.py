"""The 'web' section has one source for its defaults and normalization: cfg/web_cfg.py.

web/web_cfg.py kept its own copy (defaults, ranges, clean_*) until 2.127.41; a default changed in only one
of them would have made the GUI/config and the web server disagree. Now web/web_cfg.py re-exports the
cfg functions and keeps only the listener logic (BROWSER_BLOCKED_PORTS, is_loopback, uses_tls, start_problem).
"""
import unittest

from cfg import web_cfg as cfg_web
from web import web_cfg as web_web


class TestSingleSource(unittest.TestCase):
    def test_same_objects(self):
        for name in ('AREAS', 'LOOPBACK_HOST', 'getNew_web_area_cfg', 'getNew_web_cfg', 'clean_area_cfg',
                     'clean_web_cfg'):
            self.assertIs(getattr(web_web, name), getattr(cfg_web, name), name)

    def test_no_own_copy_left(self):
        for name in ('_COMMON_DEFAULTS', '_AREA_DEFAULTS', '_RANGES', '_num'):
            self.assertFalse(hasattr(web_web, name), name)

    def test_server_sees_what_the_config_stores(self):
        raw = {'bbs': {'port': 10093, 'max_conn': 999, 'host': ' ', 'allowed_hosts': ['MD1ABC.example', 3],
                       'idle_minutes': 30.0, 'unknown_key': 1},
               'sys': {'port': '10094', 'keepalive': 20}}
        stored = cfg_web.normalize_web_cfg(raw)
        for area in cfg_web.AREAS:
            self.assertEqual(web_web.clean_area_cfg(area, raw.get(area)), stored[area], area)
            # the server cleans the stored copy again: nothing may change
            self.assertEqual(web_web.clean_area_cfg(area, stored[area]), stored[area], area)

    def test_listener_logic_stays_in_web(self):
        self.assertIn(10080, web_web.BROWSER_BLOCKED_PORTS)
        self.assertTrue(web_web.is_loopback(cfg_web.LOOPBACK_HOST))
        self.assertEqual(web_web.start_problem('bbs', web_web.getNew_web_area_cfg('bbs')), '')


if __name__ == '__main__':
    unittest.main()
