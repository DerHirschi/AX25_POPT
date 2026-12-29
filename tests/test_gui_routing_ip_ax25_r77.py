import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""R77 (KOORDINATION>GUI-240, gap from FILETRANSFER>CORE-5): Routing > Configuration > IP > servers - the switch
'also over IP over AX.25' (routing.ip.servers[name]['ax25']) beside each port. The switch shows what the core takes
(ip_config.ax25_way: ftp off by default, an older entry without the key both ways); an untouched section leaves the
draft byte-identical; a changed switch reaches the draft and normalize_ip_cfg keeps it. Addresses RFC 5737 / 10.x."""
import os
import pickle
import unittest

from core.routing.ip.ip_config import normalize_ip_cfg
from gui.routing import ip_servers_model as ism
from test_gui_routing_ip_servers_r71 import PORTS, TestSection
from tests.display_ok import display_ok

NAMES = [n for n, _l in ism.rows(PORTS, {})]


class TestModel(unittest.TestCase):

    def test_switch_as_the_core_takes_it(self):
        ways = ism.ax25_of({'pop3': {'on': True, 'port': 1110}, 'smtp': {'on': True, 'port': 25, 'ax25': False},
                            'ftp': {'on': True, 'port': 21}}, NAMES)
        self.assertEqual((ways['pop3'], ways['smtp'], ways['ftp'], ways['nntp'], ways['telnet.3']),
                         (True, False, False, True, True))

    def test_untouched_stays_as_stored(self):
        servers = {'pop3': {'on': True, 'port': 1110}, 'ftp': {'on': True, 'port': 21, 'ax25': False}}
        new, bad = ism.collect(servers, ism.form_of(servers, NAMES), ism.ax25_of(servers, NAMES))
        self.assertEqual((pickle.dumps(new), bad), (pickle.dumps(servers), []))

    def test_switch_written(self):
        servers = {'pop3': {'on': True, 'port': 1110}, 'ftp': {'on': True, 'port': 21}}
        ways = ism.ax25_of(servers, NAMES)
        ways['pop3'], ways['ftp'] = False, True
        new, _bad = ism.collect(servers, ism.form_of(servers, NAMES), ways)
        self.assertEqual(new, {'pop3': {'on': True, 'port': 1110, 'ax25': False},
                               'ftp': {'on': True, 'port': 21, 'ax25': True}})
        self.assertEqual(normalize_ip_cfg(dict(servers=new))['servers'], new)

    def test_only_the_switch_of_a_never_used_server(self):
        form = ism.form_of({}, NAMES)
        ways = ism.ax25_of({}, NAMES)
        self.assertEqual(ism.collect({}, form, ways)[0], {})
        ways['nntp'] = False
        self.assertEqual(ism.collect({}, form, ways)[0], {'nntp': {'on': False, 'port': 0, 'ax25': False}})

    def test_without_switches_as_before(self):
        servers = {'ftp': {'on': True, 'port': 21, 'ax25': True}}
        form = ism.form_of(servers, NAMES)
        form['ftp'] = (True, '2121')
        self.assertEqual(ism.collect(servers, form)[0], {'ftp': {'on': True, 'port': 2121, 'ax25': True}})

    def test_text_eleven_languages(self):
        from cfg.string_tab_routing import STR_TABLE_ROUTING
        row = STR_TABLE_ROUTING['rt_tip_ip_srv_ax25']
        self.assertEqual(len(row), 11)
        self.assertTrue(all('AX.25' in t and 'FTP' in t for t in row))


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestWindow(TestSection):

    def test_switch_shows_the_config_and_goes_into_the_draft(self):
        tab, cfg = self.build({'pop3': {'on': True, 'port': 1110}, 'ftp': {'on': True, 'port': 21}})
        self.assertEqual(set(tab._srv_ax25), set(tab._srv_vars))
        self.assertEqual((tab._srv_ax25['pop3'].get(), tab._srv_ax25['ftp'].get()), (True, False))
        draft = tab._collect()
        self.assertEqual(pickle.dumps(draft['ip']['servers']), pickle.dumps(cfg['ip']['servers']))
        tab._srv_ax25['ftp'].set(True)
        self.assertEqual(tab._collect()['ip']['servers']['ftp'], {'on': True, 'port': 21, 'ax25': True})

    def test_switch_beside_its_port(self):
        tab, _cfg = self.build()
        var = tab._srv_ax25['smtp']
        found = []

        def walk(w):
            for c in w.winfo_children():
                if c.winfo_class() == 'TCheckbutton' and str(c.cget('variable')) == str(var):
                    found.append(c)
                walk(c)
        walk(tab)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].cget('text'), '')        # the tooltip says it: width at 1280x720
        self.assertEqual(found[0].master.winfo_children()[0].winfo_class(), 'TEntry')



for _name in [n for n in vars(TestSection) if n.startswith('test')]:
    setattr(TestWindow, _name, None)        # the inherited section tests run in test_gui_routing_ip_servers_r71


if __name__ == '__main__':
    unittest.main()
