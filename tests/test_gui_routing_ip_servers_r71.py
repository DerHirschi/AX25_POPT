import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""PRIO 105 R71 (gap audit, KOORDINATION): Routing > Configuration > IP, section 'Servers over NET/ROM IP' - a switch
and a port for pop3, nntp, smtp, web.bbs and telnet.<id> of every TELNET port, the allowed sender nets, the plain
text warning and the popt0 hint (root). Saved with the draft (routing.config_apply = RoutingAdmin.apply_config); an
untouched section leaves the draft byte-identical; a bad port or net blocks saving. Addresses RFC 5737 / 10.x."""
import copy
import os
import pickle
import unittest
from unittest.mock import MagicMock, patch

from core.routing.ip.ip_config import normalize_ip_cfg
from gui.routing import ip_servers_model as ism
from tests.display_ok import display_ok

PORTS = {0: dict(parm_PortTyp='KISSTCP', parm_PortName='VHF'), 3: dict(parm_PortTyp='TELNET', parm_PortName='TN'),
         5: dict(parm_PortTyp='telnet', parm_PortName='')}


class TestModel(unittest.TestCase):
    def test_rows_order_and_telnet(self):
        self.assertEqual([n for n, _l in ism.rows(PORTS, {})],
                         ['pop3', 'nntp', 'smtp', 'web.bbs', 'ftp', 'telnet.3', 'telnet.5'])     # ftp: PRIO 145
        self.assertEqual(dict(ism.rows(PORTS, {}))['telnet.3'], 'Telnet 3')
        self.assertEqual((ism.telnet_name(PORTS, 'telnet.3'), ism.telnet_name(PORTS, 'pop3')), ('TN', ''))
        # a telnet server of the config whose port is gone stays shown; never web.gui / web.sys
        names = [n for n, _l in ism.rows({}, {'telnet.7': {'on': True}, 'web.gui': {'on': True}})]
        self.assertEqual(names, ['pop3', 'nntp', 'smtp', 'web.bbs', 'ftp', 'telnet.7'])
        self.assertEqual([n for n, _l in ism.rows(MagicMock(), None)][:len(ism.ORDER)], list(ism.ORDER))

    def test_collect_untouched_and_changed(self):
        servers = {'pop3': {'on': True, 'port': 1110}, 'nntp': {'on': False, 'port': 0}}
        names = [n for n, _l in ism.rows(PORTS, servers)]
        form = ism.form_of(servers, names)
        self.assertEqual(form['pop3'], (True, '1110'))
        new, bad = ism.collect(servers, form)
        self.assertEqual((new, bad), (servers, []))          # untouched: as stored, nothing added
        form['smtp'] = (True, '2525')
        form['pop3'] = (False, '1110')
        new, bad = ism.collect(servers, form)
        self.assertEqual(new, {'pop3': {'on': False, 'port': 1110}, 'nntp': {'on': False, 'port': 0},
                               'smtp': {'on': True, 'port': 2525}})
        self.assertEqual(normalize_ip_cfg(dict(servers=new))['servers'], new)
        for text in ('x', '65536', '-1', ''):
            form['smtp'] = (True, text)
            self.assertEqual(ism.collect(servers, form)[1], ['smtp'], text)

    def test_nets(self):
        self.assertEqual(ism.parse_nets('10.91.4.7/24, 192.0.2.0/28;10.91.4.0/24'),
                         (['10.91.4.0/24', '192.0.2.0/28'], []))
        self.assertEqual(ism.parse_nets(''), ([], []))
        self.assertEqual(ism.parse_nets('10.1.2.3 999.1.1.1/8')[1], ['10.1.2.3', '999.1.1.1/8'])
        self.assertEqual(ism.parse_nets(' '.join(f'10.{i}.0.0/16' for i in range(33)))[1], ['> 32'])
        self.assertEqual(ism.nets_text(['10.91.4.0/24', '192.0.2.0/28']), '10.91.4.0/24, 192.0.2.0/28')

    def test_texts_eleven_languages(self):
        from cfg.string_tab_routing import STR_TABLE_ROUTING
        for key in ('rt_ip_servers', 'rt_ip_srv_port', 'rt_lbl_ip_allowed_nets', 'rt_ip_servers_warn',
                    'rt_hint_ip_servers', 'rt_tip_ip_srv_on', 'rt_tip_ip_srv_port', 'rt_tip_ip_allowed_nets',
                    'rt_ip_servers_invalid'):
            row = STR_TABLE_ROUTING[key]
            self.assertEqual(len(row), 11, key)
            self.assertTrue(all(row), key)
        self.assertTrue(all('popt0' in t and 'root' in t for t in STR_TABLE_ROUTING['rt_hint_ip_servers']))
        self.assertTrue(all('sysop' in t.lower() for t in STR_TABLE_ROUTING['rt_hint_ip_servers']))   # Security KANN 2
        self.assertTrue(all('{keys}' in t for t in STR_TABLE_ROUTING['rt_ip_servers_invalid']))


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestSection(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import tkinter as tk
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def build(self, servers=None, nets=None):
        import tkinter as tk
        from core.routing.config import normalize_routing_cfg
        from gui.routing.tab_config import ConfigTab
        cfg = normalize_routing_cfg({})
        cfg['ip']['servers'] = dict(servers or {})
        cfg['ip']['allowed_nets'] = list(nets or [])
        mirror = MagicMock()
        mirror.get_routing_cfg.return_value = copy.deepcopy(cfg)
        mirror.get_port_CFGs.return_value = PORTS
        mirror.get_stat_CFGs.return_value = {}
        mirror.get_port_CFG_fm_id.return_value = {}
        p = patch('gui.routing.tab_config.mirror_of', return_value=mirror)
        p.start()
        self.addCleanup(p.stop)
        window = MagicMock()
        window.port_choices.return_value = {}
        window.own_station_calls = lambda: ['MD5ABC']
        top = tk.Toplevel(self.root)
        self.addCleanup(top.destroy)
        tab = ConfigTab(top, window)
        tab.pack()
        top.update()
        return tab, cfg

    def test_untouched_draft_byte_identical(self):
        tab, cfg = self.build({'pop3': {'on': True, 'port': 1110}}, ['10.91.4.0/24'])
        draft = tab._collect()
        self.assertEqual(pickle.dumps(draft['ip']['servers']), pickle.dumps(cfg['ip']['servers']))
        self.assertEqual(draft['ip']['allowed_nets'], ['10.91.4.0/24'])
        self.assertEqual(tab._srv_nets.get(), '10.91.4.0/24')
        self.assertEqual(set(tab._srv_vars), {'pop3', 'nntp', 'smtp', 'web.bbs', 'ftp', 'telnet.3', 'telnet.5'})
        self.assertEqual(tab._srv_warn.winfo_manager(), 'grid')      # the warning is always shown

    def test_switch_port_nets_into_the_draft(self):
        tab, _cfg = self.build()
        on, port = tab._srv_vars['telnet.3']
        on.set(True)
        port.set('2323')
        tab._srv_nets.set('192.0.2.0/28')
        draft = tab._collect()
        self.assertEqual(draft['ip']['servers'], {'telnet.3': {'on': True, 'port': 2323}})
        self.assertEqual(draft['ip']['allowed_nets'], ['192.0.2.0/28'])

    def test_bad_value_blocks_saving(self):
        from fnc.str_fnc import get_strTab
        tab, _cfg = self.build()
        tab._srv_vars['smtp'][0].set(True)
        tab._srv_vars['smtp'][1].set('99999')
        tab._run_check()
        self.assertIn('disabled', tab._save_btn.state())
        self.assertIn('SMTP', tab._check.get('1.0', 'end'))
        self.assertEqual(tab._collect()['ip']['servers'], {})       # the stored values stay in the draft
        tab._win.command.reset_mock()
        tab._save()
        tab._win.command.assert_not_called()
        tab._srv_vars['smtp'][1].set('2525')
        tab._srv_nets.set('10.1.2.3')
        tab._run_check()
        self.assertIn('disabled', tab._save_btn.state())
        tab._srv_nets.set('10.1.2.0/24')
        tab._run_check()
        self.assertNotIn(get_strTab('rt_ip_servers_invalid', 0).split(':')[0], tab._check.get('1.0', 'end'))



@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestFitWithTelnetPorts(unittest.TestCase):
    """ the routing fit test has no TELNET port: here three (seven servers; from TELNET_DENSE_FROM the telnet ports
    in a row of their own, four a row, 'Tel <id>' - KOORDINATION (d)), all languages, 1280x720 / 1536x810, normal
    fonts. KNOWN LIMIT (KOORDINATION, GUI>KOORDINATION-446 answer (a)): 3+ TELNET ports AND 10 % wider fonts - one
    language (RU on ws) 17 px too high at 1280x720; without telnet ports and with up to two the routing fit test
    covers 10 % wider fonts as well (test_gui_routing_fit) """

    def test_fits(self):
        import tkinter as tk
        import tkinter.font as tkfont
        from cfg.constant import LANG_IND
        from gui.gui_classes import guiCL_fit
        from tests.test_gui_routing_fit import SIZES, TestRoutingFits
        ports = {i: dict(parm_PortTyp='TELNET', parm_PortName=f'TN{i}') for i in (2, 3, 4)}
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        builder = TestRoutingFits('test_fits')
        builder.root = root
        builder.addCleanup = self.addCleanup
        from gui.routing.tab_config import ConfigTab
        real = __import__('gui.guiMain.ui_access', fromlist=['mirror_of']).mirror_of
        rows = []
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        try:
            for scale in (1.0,):           # 1.1: the known limit above
                if scale != 1.0:
                    guiCL_fit.scale_fonts(root, scale)
                for lang in range(len(LANG_IND)):
                    def mirror(window):
                        m = real(window)
                        wrapped = MagicMock(wraps=m)
                        wrapped.get_port_CFGs.return_value = ports
                        wrapped.get_routing_cfg.side_effect = m.get_routing_cfg
                        return wrapped
                    with patch('gui.routing.tab_network.POPT_CFG.get_guiCFG_language', return_value=lang), \
                            patch('gui.routing.tab_config.mirror_of', mirror):
                        for width, height in SIZES:
                            top, tab = builder.build(ConfigTab, width, height)
                            self.assertIn('telnet.4', tab._srv_vars)
                            texts = [w.cget('text') for w in tab._srv_tel.winfo_children()
                                     if w.winfo_class() == 'TCheckbutton']
                            self.assertEqual(texts, ['Tel 2', 'Tel 3', 'Tel 4'])
                            for path in guiCL_fit.each_tab(top):
                                rows += [(scale, lang, width, path, r) for r in guiCL_fit.overflow(top)]
                            top.destroy()
        finally:
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)
        self.assertEqual(rows, [])

if __name__ == '__main__':
    unittest.main()
