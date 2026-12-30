import cli  # noqa: F401  (import order: avoids circular imports)
"""
R83 (DEV-Web review W2-1, KOORDINATION decision P100): web.sys.net - which sources reach the System-Web (W3-2) - is
set only at the core's computer: net_admin refuses any change of it from the network (cfg.set, cfg.set_many,
cfg.patch: CORE_ONLY, also with gui.remote_system), and a config import keeps the local value
(IMPORT_LOCAL_PATHS). web.sys.sys_actions stays as it is (from the net with the existing step-up, warning and
audit). Values invented.
"""
import copy
import unittest

from cfg import cfg_transfer as T
from core.ui_port import net_admin as N

WEB = {'gui': {'enabled': False}, 'sys': {'enabled': True, 'host': '127.0.0.1', 'port': 10093, 'sys_actions': False}}


def web(**sys_cfg):
    out = copy.deepcopy(WEB)
    out['sys'].update(sys_cfg)
    return out


class WebSysNetTest(unittest.TestCase):
    def test_changed(self):
        self.assertFalse(N.web_sys_net_changed(WEB, copy.deepcopy(WEB)))
        self.assertFalse(N.web_sys_net_changed(web(net='home'), web(net='home', port=10094)))
        for old, new in ((WEB, web(net='home')), (web(net='home'), WEB), (web(net='home'), web(net='public')),
                         (WEB, {'gui': {}, 'sys': 'x'})):
            with self.subTest(old=old['sys'].get('net'), new=new['sys']):
                self.assertTrue(N.web_sys_net_changed(old, new))

    def test_area_rule_core_only(self):
        self.assertEqual(N.area_rule('web', WEB, web(net='public')), N.CORE_ONLY_TEXT)
        self.assertEqual(N.area_rule('web', web(net='home'), web(net='home')), '')
        self.assertNotEqual(N.area_rule('web', WEB, web(sys_actions=True)), N.CORE_ONLY_TEXT)    # unchanged way

    def test_cfg_item_rule(self):
        self.assertEqual(N._cfg_item_rule('web', WEB, web(net='public')), N.CORE_ONLY_TEXT)

    def test_import_keeps_it_local(self):
        self.assertIn(('sys', 'net'), T.IMPORT_LOCAL_PATHS['web'])


if __name__ == '__main__':
    unittest.main()
