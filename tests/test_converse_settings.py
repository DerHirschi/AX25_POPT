import cli  # noqa: F401  (import order: avoids circular imports)
"""
Settings tab "Converse" (DEV-Converse, PRIO 9): Tk-free model and the tab under xvfb.
Made-up values only: callsigns MD<n>xxx, no network.
"""
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from cfg.converse_cfg import getNew_converse_cfg
from cfg.popt_config import Main_CFG
from cfg.string_tab import STR_TABLE
from cfg.string_tab_converse import STR_TABLE_CONVERSE
from cfg_tmpdir import TmpDataDirMixin
from gui.settings import converse_model as M
from tests.display_ok import display_ok

PORT_IDS = [0, 2]


def partner(**kw):
    entry = {'name': 'md2nod', 'call': 'MD2NOD', 'mode': 'l2', 'port_id': 0, 'via': [], 'enabled': True,
             'host': ''}
    entry.update(kw)
    return entry


class ModelTest(unittest.TestCase):
    def test_form_from_cfg_normalizes(self):
        form = M.form_from_cfg({'host_links': [partner(), {'call': 'bad call!'}], 'rate_lines': 999})
        self.assertEqual(form['rate_lines'], 200)
        self.assertFalse(form['host_enabled'])                          # off by default
        self.assertEqual([l['name'] for l in form['links']], ['md2nod'])

    def test_parse_main(self):
        texts = {'rate_lines': '20', 'rate_window': '10', 'host_ssid': '3', 'hostname': ' MyHost ',
                 'host_enabled': True, 'trace': False}
        values, errors = M.parse_main(texts)
        self.assertEqual(errors, [])
        self.assertEqual((values['hostname'], values['host_ssid'], values['host_enabled']), ('myhost', 3, True))
        values, errors = M.parse_main(dict(texts, hostname='', host_ssid='16', rate_lines='x'))
        self.assertEqual(values['hostname'], '')                        # '' = node call
        self.assertEqual(sorted(e[0] for e in errors), ['host_ssid', 'rate_lines'])
        self.assertEqual(errors[0][1:], ('cv_err_range', (0, 200)))
        _values, errors = M.parse_main(dict(texts, hostname='1234'))     # no letter
        self.assertEqual(errors, [('hostname', 'cv_err_hostname', ())])

    def test_parse_partner(self):
        entry, errors = M.parse_partner('', 'md2nod-3', 'l2', 0, 'md5dig, MD6DIG-1', True, PORT_IDS)
        self.assertEqual(errors, [])
        self.assertEqual(entry, {'name': 'md2nod', 'call': 'MD2NOD-3', 'mode': 'l2', 'port_id': 0,
                                 'via': ['MD5DIG', 'MD6DIG-1'], 'enabled': True, 'host': ''})
        entry, errors = M.parse_partner('', 'md2nod', 'l2', 0, '', True, PORT_IDS, host=' MD9 ')
        self.assertEqual((errors, entry['host']), ([], 'md9'))
        self.assertEqual(M.parse_partner('', 'md2nod', 'l2', 0, '', True, PORT_IDS, host='m d')[1][0][0], 'host')
        entry, errors = M.parse_partner('Other', 'MD3NOD', 'accept', None, 'MD5DIG', False, PORT_IDS)
        self.assertEqual((entry['name'], entry['port_id'], entry['via'], entry['enabled']),
                         ('other', -1, [], False))                      # digis only when calling
        cases = (
            (('', 'bad!', 'l2', 0, ''), 'call'),
            (('na me', 'MD2NOD', 'l2', 0, ''), 'name'),
            (('', 'MD2NOD', 'l2', 0, 'X! Y'), 'via'),
            (('', 'MD2NOD', 'l2', 0, ' '.join('MD%dDIG' % i for i in range(1, 9))), 'via'),
            (('', 'MD2NOD', 'l2', 1, ''), 'port'),                      # port 1 is not a radio port
            (('', 'MD2NOD', 'l2', None, ''), 'port'),
            (('', 'MD2NOD', 'xx', 0, ''), 'mode'),
        )
        for args, field in cases:
            entry, errors = M.parse_partner(*args, True, PORT_IDS)
            self.assertIsNone(entry, args)
            self.assertIn(field, [e[0] for e in errors], args)

    def test_parse_tcp_partner(self):
        """ PRIO 56 S1: mode 'tcp' with address, fallback way and radio boundary """
        entry, errors = M.parse_partner('bb1', '', 'tcp', None, '', True, PORT_IDS, tcp='192.0.2.10')
        self.assertEqual(errors, [])
        self.assertEqual((entry['call'], entry['addr'], entry['tcp_port'], entry['fallback'], entry['to_radio']),
                         ('', '192.0.2.10', 3600, '', False))
        entry, errors = M.parse_partner('bb2', 'md2nod', 'tcp', 0, 'md5dig', True, PORT_IDS,
                                        tcp='[2001:db8::1]:10093', fallback='l2', to_radio=True)
        self.assertEqual(errors, [])
        self.assertEqual((entry['addr'], entry['tcp_port'], entry['fallback'], entry['via'], entry['to_radio']),
                         ('2001:db8::1', 10093, 'l2', ['MD5DIG'], True))
        self.assertEqual(M.tcp_text(entry), '[2001:db8::1]:10093')
        cases = (
            (dict(name='bb', call='', tcp='bad..name'), 'tcp'),
            (dict(name='bb', call='', tcp='192.0.2.1:70000'), 'tcp'),
            (dict(name='', call='', tcp='192.0.2.1'), 'name'),                 # no call: a name is needed
            (dict(name='bb', call='', tcp='192.0.2.1', fallback='l4'), 'call'),  # a fallback needs the call
            (dict(name='bb', call='MD2NOD', tcp='192.0.2.1', fallback='l2', port=None), 'port'),
        )
        for kw, field in cases:
            entry, errors = M.parse_partner(kw['name'], kw['call'], 'tcp', kw.get('port'), '', True, PORT_IDS,
                                            tcp=kw['tcp'], fallback=kw.get('fallback', ''))
            self.assertIsNone(entry, kw)
            self.assertIn(field, [e[0] for e in errors], kw)

    def test_set_and_remove_partner(self):
        links, errors = M.set_partner([], partner())
        self.assertEqual((len(links), errors), (1, []))
        links, errors = M.set_partner(links, partner(call='MD2NOD-5'))          # same name: replaced
        self.assertEqual([l['call'] for l in links], ['MD2NOD-5'])
        links, _ = M.set_partner(links, partner(name='md3nod', call='MD3NOD'))
        links2, errors = M.set_partner(links, partner(name='md3nod'), old_name='md2nod')   # rename onto another
        self.assertEqual(errors, [('name', 'cv_err_name_used', ('md3nod',))])
        self.assertEqual(links2, links)
        links, errors = M.set_partner(links, partner(name='md9nod'), old_name='md2nod')    # rename
        self.assertEqual([l['name'] for l in links], ['md9nod', 'md3nod'])
        full = [partner(name='md%dxx' % i, call='MD%dXX' % i) for i in range(10)]
        _links, errors = M.set_partner(full, partner(name='md9zz'))
        self.assertEqual(errors, [('name', 'cv_err_too_many', (10,))])
        self.assertEqual([l['name'] for l in M.remove_partner(links, 'md9nod')], ['md3nod'])

    def test_build_cfg_keeps_other_keys(self):
        old = dict(getNew_converse_cfg(), host_limits={'links_max': 3}, future_key='x')
        values, _ = M.parse_main({'rate_lines': '5', 'rate_window': '10', 'host_ssid': '0', 'hostname': '',
                                  'host_enabled': True, 'trace': False})
        cfg = M.build_cfg(old, values, [partner()])
        self.assertEqual((cfg['future_key'], cfg['host_limits'], cfg['rate_lines']), ('x', {'links_max': 3}, 5))
        self.assertEqual(cfg['host_links'], [partner()])
        self.assertTrue(M.same_cfg(cfg, dict(cfg)))
        self.assertFalse(M.same_cfg(cfg, old))

    def test_state_key(self):
        self.assertEqual(M.state_key(None), 'cv_state_new')
        self.assertEqual(M.state_key({'state': 'up', 'locked': False}), 'cv_state_up')
        self.assertEqual(M.state_key({'state': 'idle', 'locked': True}), 'cv_state_locked')
        self.assertEqual(M.state_key({'state': 'off', 'locked': False}), 'cv_state_off')
        self.assertEqual(M.state_key({'state': 'idle', 'locked': False}), 'cv_state_idle')
        self.assertEqual(M.state_key({'state': 'idle', 'locked': False, 'no_l4': True}), 'cv_state_no_l4')

    def test_condition_line(self):
        """ CONVERSE-27: the most severe condition first, then the oldest; how many more """
        def cond(key, severity, since, params=('md2nod',)):
            return {'key': key, 'title_key': 'cv_cond_' + key, 'params': params, 'severity': severity,
                    'since': since}
        self.assertIsNone(M.condition_line([]))
        self.assertIsNone(M.condition_line(None))
        self.assertEqual(M.condition_line([cond('learned', 'info', 1, ('a', 'b'))]),
                         ('up', 'cv_cond_learned', ('a', 'b'), 0))
        self.assertEqual(M.condition_line([cond('learned', 'info', 1), cond('down', 'warn', 9),
                                           cond('locked', 'warn', 5)]),
                         ('wait', 'cv_cond_locked', ('md2nod',), 2))
        for key in ('no_call', 'wrong_host', 'host_in_use', 'no_l4', 'locked', 'down', 'learned', 'more'):
            self.assertIn('cv_cond_' + key, STR_TABLE_CONVERSE)

    def test_master_off_and_summary(self):
        self.assertEqual(M.master_off_partners(False, [partner(), partner(enabled=False)]), 1)
        self.assertEqual(M.master_off_partners(True, [partner()]), 0)
        self.assertEqual(M.summary(None), ('off', 'cv_sum_nodata', ()))
        self.assertEqual(M.summary({'state': 'off'}), ('off', 'cv_sum_off', ()))
        self.assertEqual(M.summary({'state': 'none'}), ('off', 'cv_sum_none', ()))
        self.assertEqual(M.summary({'state': 'up', 'up': 2, 'active': 2}), ('up', 'cv_sum_up', (2, 2)))
        self.assertEqual(M.summary({'state': 'connecting', 'up': 1, 'active': 2}),
                         ('wait', 'cv_sum_connecting', (1, 2)))
        self.assertEqual(M.summary({'state': 'error', 'up': 0, 'active': 1, 'reason': 'busy'}),
                         ('down', 'cv_sum_error', (0, 1, 'busy')))

    def test_strings(self):
        for key, texts in STR_TABLE_CONVERSE.items():
            self.assertEqual(len(texts), 11, key)
            self.assertIs(STR_TABLE[key], texts)
        import re
        src = ''.join(open(os.path.join(os.path.dirname(M.__file__), f), encoding='utf-8').read()
                      for f in ('guiConverseSettings.py', 'converse_model.py'))
        used = set(re.findall(r"'(cv_[a-z0-9_]+)'", src)) - {'cv_mode_', 'cv_state_', 'cv_fallback_', 'cv_lim_'}
        used |= {'cv_lim_' + k for k in M.LIMIT_KEYS}
        used |= {'cv_mode_' + m for m in ('l2', 'l4', 'accept', 'tcp')}
        used |= {'cv_fallback_' + f for f in ('none', 'l2', 'l4')}
        self.assertEqual(sorted(used - set(STR_TABLE_CONVERSE)), [])

    def test_translations(self):
        from cfg.string_tab_converse import _DE_EN, _TR_CONVERSE
        neutral = {'converse_settings', 'cv_port_none'}          # same in every language
        self.assertEqual(sorted(set(_DE_EN) - set(_TR_CONVERSE) - neutral), [])
        for key, texts in _TR_CONVERSE.items():
            self.assertEqual(len(texts), 9, key)
            for text in texts:
                self.assertEqual(text.count('{}'), _DE_EN[key][1].count('{}'), (key, text))


class LimitsModelTest(unittest.TestCase):
    """ U7-8 (KOORDINATION>CONVERSE-46): the host link limits had no field, only the pickle and --set-cfg """

    def test_the_keys_are_those_converse_takes_over(self):
        from cli.LocalConverse import _HOST_LIMIT_KEYS
        from converse.hostcmds import HOST_LIMITS
        from cfg.converse_cfg import HOST_LIMIT_RANGES
        self.assertEqual(sorted(M.LIMIT_KEYS), sorted(_HOST_LIMIT_KEYS))
        for key in M.LIMIT_KEYS:
            low, high = HOST_LIMIT_RANGES[key]
            self.assertTrue(low <= HOST_LIMITS[key] <= high, key)

    def test_form_shows_override_or_default(self):
        form = M.form_from_cfg({'host_limits': {'dests_max': 300, 'links_max': 3}})
        self.assertEqual(form['host_limits']['dests_max'], 300)
        self.assertEqual(form['host_limits']['link_rate_lines'], M.limit_default('link_rate_lines'))
        self.assertEqual(sorted(form['host_limits']), sorted(M.LIMIT_KEYS))

    def test_parse_keeps_only_changed_values(self):
        texts = {k: str(M.limit_default(k)) for k in M.LIMIT_KEYS}
        self.assertEqual(M.parse_limits(texts), ({}, []))
        texts.update(dests_max=' 400 ', link_rate_lines='0')
        self.assertEqual(M.parse_limits(texts), ({'dests_max': 400, 'link_rate_lines': 0}, []))
        texts.update(dests_max='5', link_queue='x')
        limits, errors = M.parse_limits(texts)
        self.assertEqual(sorted(e[0] for e in errors), ['limit_dests_max', 'limit_link_queue'])
        self.assertIn(('limit_dests_max', 'cv_err_limit', ('cv_lim_dests_max', 10, 1000)), errors)

    def test_build_cfg_keeps_other_limit_keys(self):
        # R73: every key of HOST_LIMIT_RANGES is in the form now (links_max too): the form decides them all
        old = dict(getNew_converse_cfg(), host_limits={'links_max': 3, 'dests_max': 300})
        cfg = M.build_cfg(old, {'host_limits': {'remote_users_max': 900}}, [])
        self.assertEqual(cfg['host_limits'], {'remote_users_max': 900})
        # without the limits in values (old callers) the limits stay as they are
        self.assertEqual(M.build_cfg(old, {}, [])['host_limits'], {'links_max': 3, 'dests_max': 300})


class FakeConverse:
    def __init__(self):
        self.reloads = 0
        self.rows = []
        self.conds = []

    def link_rows(self):
        return list(self.rows)

    def conditions(self):
        return list(self.conds)

    def reload_cfg(self):
        self.reloads += 1

    server = {'on': False, 'bind': '', 'port': 0, 'error': ''}

    def tcp_server_state(self):
        return dict(self.server)


@unittest.skipUnless(display_ok(), 'no display (use xvfb-run)')
class TabTest(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        import tkinter as tk
        from tkinter import ttk
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.root.withdraw()
        self.cfg = Main_CFG()
        ports = {0: {'parm_PortName': 'AXIP', 'parm_PortTyp': 'AXIP'},
                 1: {'parm_PortName': 'TN', 'parm_PortTyp': 'TELNET'},
                 2: {'parm_PortName': '', 'parm_PortTyp': 'KISSSER'}}
        self._patches = [patch(name + '.POPT_CFG', self.cfg) for name in (
            'gui.settings.guiConverseSettings', 'gui.settings.settings_base')]
        self._patches.append(patch.object(self.cfg, 'get_port_CFGs', return_value=ports))
        for p in self._patches:
            p.start()
        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack()
        self.conv = FakeConverse()
        conv = self.conv
        # R56: the tab reads converse.state and sends converse.reload over the facade - the core's own handlers
        # run on the fake converse (gui_fake_client.CoreRowsClient)
        import converse.converse_ui_port  # noqa: F401  (registers converse.*)
        from gui_fake_client import CoreRowsClient
        self.client = CoreRowsClient(dict, run_commands=True, get_loConverse=lambda: conv)
        self.win = SimpleNamespace(ui_client=self.client)

    def tearDown(self):
        for p in self._patches:
            p.stop()
        self.root.destroy()
        super().tearDown()

    def _tab(self):
        from gui.settings.guiConverseSettings import ConverseSettings
        tab = ConverseSettings(self.notebook, self.win)
        self.notebook.add(tab, text='x')
        self.root.update()
        return tab

    def test_open_reads_the_state_once(self):
        """ PRIO 98: the state read for the build is shown, not asked again (each read waits in the Tk thread) """
        tab = self._tab()
        self.assertEqual([q for q in self.client.queries if q[0] == 'converse.state'], [('converse.state', {})])
        tab.destroy_win()

    def test_reads_and_reloads_over_the_facade(self):
        """ R56: state from converse.state, reload with converse.reload - no core handler in the tab """
        self.conv.rows = [{'name': 'md2nod', 'state': 'up', 'locked': False}]
        tab = self._tab()
        self.assertIn(('converse.state', {}), self.client.queries)
        self.assertFalse(hasattr(tab, '_popt_handler'))
        self.assertEqual(tab._rows(), {'md2nod': self.conv.rows[0]})
        tab._reload()
        self.assertEqual(self.client.calls, [('converse.reload', {})])
        self.assertEqual(self.conv.reloads, 1)
        tab.destroy_win()

    def test_without_core_nothing_read_or_sent(self):
        """ counter-check: a window without client shows no state and sends nothing """
        self.win = SimpleNamespace()
        tab = self._tab()
        self.assertEqual(tab._rows(), {})
        self.assertEqual(tab._server_state(), {})
        tab._reload()
        self.assertEqual(self.client.queries, [])
        self.assertEqual(self.conv.reloads, 0)
        tab.destroy_win()

    def test_ports_without_telnet(self):
        tab = self._tab()
        self.assertEqual(tab._port_ids, [0, 2])
        self.assertEqual(tab._port_texts, {0: 'Port 0: AXIP', 2: 'Port 2'})
        self.assertFalse(tab.has_changes())
        self.assertFalse(tab.save_config())
        self.assertEqual(self.conv.reloads, 0)
        tab.destroy_win()

    def test_station_choice(self):
        """ PRIO 55: list = node call + the CONV stations; '' stays '' until chosen, saved like the rest """
        stations = {'MD2CNV': {'stat_parm_cli': 'CONV'}, 'MD2NOD': {'stat_parm_cli': 'NODE'}}
        with patch.object(self.cfg, 'get_stat_CFGs_by_typ',
                          side_effect=lambda typ: {c: s for c, s in stations.items() if s['stat_parm_cli'] == typ}):
            tab = self._tab()
        self.assertEqual(tab._station.get(), tab._station_none)
        self.assertFalse(tab.has_changes())
        tab._station.set('MD2CNV')
        self.assertTrue(tab.has_changes())
        self.assertTrue(tab.save_config())
        self.assertEqual(self.cfg.get_converse_cfg()['station_call'], 'MD2CNV')
        tab._station.set(tab._station_none)
        self.assertTrue(tab.save_config())
        self.assertEqual(self.cfg.get_converse_cfg()['station_call'], '')
        tab.destroy_win()

    def test_station_choices(self):
        self.assertEqual(M.station_choices(['md3cnv', 'MD2CNV'], ''), ['MD2CNV', 'MD3CNV'])
        self.assertEqual(M.station_choices(['MD2CNV'], 'MD9OLD'), ['MD2CNV', 'MD9OLD'])     # kept, never changed

    def test_web_users_in_the_host_network(self):
        """ PRIO 42: checkbox 'web users in the host network', off by default, saved like the others """
        tab = self._tab()
        self.assertFalse(tab._web_hostnet.get())
        self.assertFalse(tab.has_changes())
        tab._web_hostnet.set(True)
        self.assertTrue(tab.has_changes())
        self.assertTrue(tab.save_config())
        self.assertTrue(self.cfg.get_converse_cfg()['web_hostnet'])
        self.assertEqual(self.conv.reloads, 1)
        self.assertFalse(tab.has_changes())
        tab.destroy_win()

    def test_partner_and_master_switch_apply_on_save(self):
        tab = self._tab()
        tab._e_call.set('md2nod-3')
        tab._e_port.set('Port 0: AXIP')
        tab._e_via.set('md5dig')
        self.assertFalse(tab._e_active.get())                           # off by default (review R21)
        tab._e_active.set(True)
        tab.set_from_editor()
        self.assertEqual(tab.errors, [])
        self.assertEqual(tab._tree.get_children(), ('md2nod',))
        self.assertEqual(tab._tree.set('md2nod', 'state'), STR_TABLE['cv_state_master_off'][tab._lang])
        self.assertEqual(self.cfg.get_converse_cfg()['host_links'], [])     # nothing before "Save"
        self.assertTrue(tab.has_changes())
        tab._host_enabled.set(True)
        tab._fill_list()
        self.assertEqual(tab._tree.set('md2nod', 'state'), STR_TABLE['cv_state_new'][tab._lang])
        self.assertTrue(tab.save_config())
        cfg = self.cfg.get_converse_cfg()
        self.assertTrue(cfg['host_enabled'])
        self.assertEqual(cfg['host_links'], [partner(call='MD2NOD-3', via=['MD5DIG'])])
        self.assertEqual(self.conv.reloads, 1)
        self.assertFalse(tab.has_changes())
        # state column from the converse
        self.conv.rows = [{'name': 'md2nod', 'state': 'up', 'locked': False}]
        tab._refresh()
        self.assertEqual(tab._tree.set('md2nod', 'state'), STR_TABLE['cv_state_up'][tab._lang])
        # edit: select, change, apply; then remove
        tab._tree.selection_set('md2nod')
        self.root.update()
        self.assertEqual(tab._e_call.get(), 'MD2NOD-3')
        tab._e_name.set('home')
        tab.set_from_editor()
        self.assertEqual(tab._tree.get_children(), ('home',))
        tab.remove_selected()
        self.assertEqual(tab._tree.get_children(), ())
        self.assertTrue(tab.save_config())
        self.assertEqual(self.cfg.get_converse_cfg()['host_links'], [])
        tab.destroy_win()

    def test_active_partner_with_master_switch_off(self):
        """ User report R23: never silent - warning, list state, question on save """
        tab = self._tab()
        self.assertEqual(tab._master_warn.cget('text'), '')
        tab._e_call.set('md2nod')
        tab._e_port.set('Port 0: AXIP')
        tab._e_active.set(True)
        tab.set_from_editor()
        self.assertIn(STR_TABLE['cv_master_off_warn'][tab._lang].format(1), tab._master_warn.cget('text'))
        self.assertEqual(tab._tree.set('md2nod', 'state'), STR_TABLE['cv_state_master_off'][tab._lang])
        asked = []
        tab._ask_master_on = lambda count: asked.append(count) or False         # "No": saved as it is
        self.assertTrue(tab.save_config())
        self.assertEqual(asked, [1])
        self.assertFalse(self.cfg.get_converse_cfg()['host_enabled'])
        self.assertTrue(self.cfg.get_converse_cfg()['host_links'][0]['enabled'])
        tab._rate_lines.set('30')
        tab._ask_master_on = lambda count: asked.append(count) or True          # "Yes": switched on
        self.assertTrue(tab.save_config())
        self.assertEqual(asked, [1, 1])
        self.assertTrue(self.cfg.get_converse_cfg()['host_enabled'])
        self.assertTrue(tab._host_enabled.get())
        self.assertEqual(tab._master_warn.cget('text'), '')
        # switch off in the form: the warning is back at once, no question for an inactive partner
        tab._host_enabled.set(False)
        tab._fill_list()
        self.assertTrue(tab._master_warn.cget('text'))
        tab.destroy_win()

    def test_l4_without_netrom_service_is_marked(self):
        """ KOORDINATION>CONVERSE-16: 'l4' offered while the NET/ROM service is missing - say so """
        self.conv.l4_available = lambda: False
        tab = self._tab()
        self.assertEqual(tab._mode_texts['l4'], STR_TABLE['cv_mode_l4_na'][tab._lang])
        tab._host_enabled.set(True)
        tab._e_call.set('md9nod')
        tab._e_mode.set(tab._mode_texts['l4'])
        tab._e_active.set(True)
        tab.set_from_editor()
        self.assertEqual(tab.errors, [])
        self.assertEqual(tab._tree.set('md9nod', 'mode'), STR_TABLE['cv_mode_l4_na'][tab._lang])
        self.conv.rows = [{'name': 'md9nod', 'state': 'idle', 'locked': False, 'no_l4': True}]
        tab._refresh()
        self.assertEqual(tab._tree.set('md9nod', 'state'), STR_TABLE['cv_state_no_l4'][tab._lang])
        tab.destroy_win()
        self.conv.l4_available = lambda: True
        tab = self._tab()
        self.assertEqual(tab._mode_texts['l4'], STR_TABLE['cv_mode_l4'][tab._lang])
        tab.destroy_win()

    def test_take_the_announced_name_over(self):
        """ KOORDINATION>CONVERSE-20/21: refused for its name - state names it, one click takes it """
        tab = self._tab()
        tab._host_enabled.set(True)
        tab._e_call.set('md9nod')
        tab._e_port.set('Port 0: AXIP')
        tab._e_host.set('md9old')
        tab.set_from_editor()
        self.assertEqual(tab._tree.set('md9nod', 'host'), 'md9old')
        self.conv.rows = [{'name': 'md9nod', 'state': 'idle', 'locked': False, 'reason': 'wrong host: md9'}]
        tab._refresh()
        self.assertEqual(tab._tree.set('md9nod', 'state'),
                         STR_TABLE['cv_state_wrong_host'][tab._lang].format('md9'))
        tab._tree.selection_set('md9nod')
        self.root.update()
        tab.take_announced_host()
        self.assertEqual(tab._links[0]['host'], 'md9')
        self.assertTrue(tab.has_changes())
        tab.clear_editor()
        self.assertEqual(tab._e_host.get(), '')
        tab._e_call.set('md8nod')
        tab._e_port.set('Port 0: AXIP')
        tab.set_from_editor()
        self.assertEqual(tab._tree.set('md8nod', 'host'), STR_TABLE['cv_host_auto'][tab._lang])
        tab.destroy_win()

    def test_click_loads_the_editor_also_with_tcl_objects(self):
        """ CONVERSE-26 (live 21.12.): a click on a partner must load the editor. Older Tk (Debian 12,
        Pi OS, GUI-80) gives Tcl_Obj items from selection(): equal to no str, so nothing was loaded. """
        tab = self._tab()
        for call in ('md2nod', 'md3nod'):
            tab.clear_editor()
            tab._e_call.set(call)
            tab._e_port.set('Port 0: AXIP')
            tab._e_host.set(call[:3] + 'x')
            tab.set_from_editor()
        tab.clear_editor()

        class TclObj:                       # like _tkinter.Tcl_Obj: str() works, == with a str does not
            def __init__(self, text):
                self.text = text

            def __str__(self):
                return self.text

            def __eq__(self, other):
                return isinstance(other, TclObj) and other.text == self.text

            __hash__ = None
        real = tab._tree.selection
        tab._tree.selection = lambda: tuple(TclObj(str(i)) for i in real())
        tab._tree.selection_set('md3nod')
        self.root.update()
        self.assertEqual((tab._e_call.get(), tab._e_name.get(), tab._e_host.get(), tab._edit_name),
                         ('MD3NOD', 'md3nod', 'md3x', 'md3nod'))
        tab.remove_selected()
        self.assertEqual([l['name'] for l in tab._links], ['md2nod'])
        # a failing load is logged, not lost on stderr
        tab._tree.selection_set('md2nod')
        self.root.update()
        tab._links = [dict(tab._links[0], mode='nonsense')]
        with self.assertLogs('', 'ERROR') as logs:
            tab._on_select()
        self.assertIn('not loaded into the editor', logs.output[0])
        tab._tree.selection = real
        tab.destroy_win()

    def test_tcp_server_fields(self):
        """ S2: server off by default, saved with address and port; a bad address is an error """
        tab = self._tab()
        self.assertFalse(tab._tcp_listen.get())
        self.assertEqual((tab._tcp_bind.get(), tab._tcp_port.get()), ('127.0.0.1', '3600'))
        tab._tcp_bind.set('server.example.net')
        self.assertFalse(tab.save_config())
        self.assertIn('tcp_bind', [e[0] for e in tab.errors])
        tab._tcp_bind.set('0.0.0.0')
        tab._tcp_port.set('70000')
        self.assertFalse(tab.save_config())
        self.assertIn('tcp_listen_port', [e[0] for e in tab.errors])
        tab._tcp_port.set('10093')
        tab._tcp_listen.set(True)
        self.assertTrue(tab.save_config())
        saved = self.cfg.get_converse_cfg()
        self.assertEqual((saved['tcp_listen'], saved['tcp_bind'], saved['tcp_listen_port']), (True, '0.0.0.0', 10093))
        # a server that cannot listen is told in the warning line
        self.conv.server = {'on': False, 'bind': '0.0.0.0', 'port': 10093, 'error': '0.0.0.0:10093: in use'}
        tab._show_status()
        self.assertIn('in use', tab._master_warn.cget('text'))
        tab.destroy_win()

    def test_accept_partner_with_tcp_address(self):
        """ S2: 'accept only' with an address = the partner may come over TCP; no call needed """
        tab = self._tab()
        tab._ask_to_radio = lambda name: False
        tab._e_name.set('bb3')
        tab._e_mode.set(tab._mode_texts['accept'])
        tab._e_tcp.set('192.0.2.12')
        tab.set_from_editor()
        self.assertEqual(tab.errors, [])
        link = tab._link_named('bb3')
        self.assertEqual((link['mode'], link['call'], link['addr']), ('accept', '', '192.0.2.12'))
        tab._e_tcp.set('')
        tab.set_from_editor()
        self.assertIn('call', [e[0] for e in tab.errors])      # without an address the call is needed
        tab.destroy_win()

    def test_tcp_partner_in_the_editor(self):
        tab = self._tab()
        asked = []
        tab._ask_to_radio = lambda name: asked.append(name) or False
        tab._e_name.set('bb1')
        tab._e_mode.set(tab._mode_texts['tcp'])
        tab._e_tcp.set('192.0.2.10:10093')
        tab._e_call.set('md2nod')
        tab._e_fallback.set(tab._fb_texts['l4'])
        tab.set_from_editor()
        self.assertEqual(tab.errors, [])
        self.assertEqual(tab._tree.set('bb1', 'port'), '192.0.2.10:10093')
        self.assertIn(tab._fb_texts['l4'], tab._tree.set('bb1', 'mode'))
        self.assertEqual(asked, ['bb1'])                       # backbone hint, never silent
        tab._e_active.set(True)
        tab.set_from_editor()
        self.assertEqual(asked, ['bb1'])                       # asked once, not on every change
        tab._host_enabled.set(True)
        tab._fill_list()
        self.assertIn('bb1', tab._master_warn.cget('text'))   # the warning line names it
        self.assertTrue(tab.save_config())
        link = self.cfg.get_converse_cfg()['host_links'][0]
        self.assertEqual((link['mode'], link['addr'], link['tcp_port'], link['fallback'], link['to_radio']),
                         ('tcp', '192.0.2.10', 10093, 'l4', False))
        tab.clear_editor()
        self.assertEqual((tab._e_tcp.get(), tab._e_to_radio.get()), ('', False))
        tab._tree.selection_set('bb1')
        self.root.update()
        self.assertEqual((tab._e_tcp.get(), tab._e_fallback.get()), ('192.0.2.10:10093', tab._fb_texts['l4']))
        tab._e_to_radio.set(True)
        tab.set_from_editor()
        tab._fill_list()
        self.assertNotIn('bb1', tab._master_warn.cget('text'))
        self.assertTrue(tab.save_config())
        self.assertTrue(self.cfg.get_converse_cfg()['host_links'][0]['to_radio'])
        # a new partner: 'yes' in the question ticks the box
        tab.clear_editor()
        tab._ask_to_radio = lambda name: True
        tab._e_name.set('bb2')
        tab._e_mode.set(tab._mode_texts['tcp'])
        tab._e_tcp.set('192.0.2.11')
        tab.set_from_editor()
        self.assertTrue(tab._e_to_radio.get())
        self.assertTrue(tab._link_named('bb2')['to_radio'])
        tab.destroy_win()

    def test_partner_list_keeps_its_height_in_the_settings_window(self):
        """ CONVERSE-26: in the settings window (notebook 580 px high, guiSettingsMain) the new rows had
        squeezed the partner list to less than one row. At least 4 partners stay visible, with the
        longer German texts and the master switch warning shown. """
        from tkinter import ttk
        self.cfg.set_guiCFG_language(0)
        self.notebook.destroy()
        self.notebook = ttk.Notebook(self.root, height=580)
        self.notebook.pack(expand=False, fill='x')
        self.root.geometry('1200x660')
        self.root.deiconify()
        tab = self._tab()
        # the 2 s state refresh runs mid-test only under load (CONFIG-81 wobble): the form alone counts here
        if tab._after_id is not None:
            tab.after_cancel(tab._after_id)
        for i in range(6):
            tab.clear_editor()
            tab._e_call.set(f'md{i}nod')
            tab._e_port.set('Port 0: AXIP')
            tab._e_active.set(True)
            tab.set_from_editor()
        tab._inner.select(1)            # user 22.12.: the partner list is on the inner tab 'Partner'
        # wait for the finished layout, not for time: until the geometry settles (at most 50 rounds)
        last = None
        for _ in range(50):
            self.root.update_idletasks()
            self.root.update()
            now = (tab._tree.winfo_height(), tuple(bool(tab._tree.bbox(i)) for i in tab._tree.get_children()))
            if now == last and now[0] > 1:
                break
            last = now
        self.assertTrue(tab._master_warn.cget('text'),
                        f'no warning: host {tab._host_enabled.get()}, links {[(k["name"], k.get("enabled")) for k in tab._links]}')
        visible = [iid for iid in tab._tree.get_children() if tab._tree.bbox(iid)]
        self.assertGreaterEqual(len(visible), 4, f'only {len(visible)} partner rows visible')
        tab.destroy_win()

    def test_conditions_in_the_warning_line(self):
        """ CONVERSE-27/25: the tab shows the problems of the running converse (and a taken over name) """
        tab = self._tab()
        tab._host_enabled.set(True)
        tab._show_master_warning()
        self.assertEqual(tab._master_warn.cget('text'), '')
        self.conv.conds = [
            {'key': 'learned:md2nod', 'title_key': 'cv_cond_learned', 'params': ('md2nod', 'musterstadt'),
             'severity': 'info', 'since': 1},
            {'key': 'wrong_host:md3nod', 'title_key': 'cv_cond_wrong_host', 'params': ('md3nod', 'md9'),
             'severity': 'warn', 'since': 2}]
        tab._show_status()
        lang = tab._lang
        self.assertTrue(tab._master_warn.cget('text').endswith(
                         STR_TABLE['cv_cond_wrong_host'][lang].format('md3nod', 'md9')
                         + STR_TABLE['cv_cond_more'][lang].format(1)))
        self.conv.conds = self.conv.conds[:1]
        tab._show_status()
        self.assertTrue(tab._master_warn.cget('text').endswith(
                         STR_TABLE['cv_cond_learned'][lang].format('md2nod', 'musterstadt')))
        tab._host_enabled.set(False)                    # the form wins: master switch off
        tab._e_call.set('md2nod')
        tab._e_port.set('Port 0: AXIP')
        tab._e_active.set(True)
        tab.set_from_editor()
        self.assertTrue(tab._master_warn.cget('text').endswith(STR_TABLE['cv_master_off_warn'][lang].format(1)))
        tab.destroy_win()

    def test_state_line(self):
        tab = self._tab()
        self.assertEqual(tab._status.cget('text').split(' ', 1)[1], STR_TABLE['cv_sum_nodata'][tab._lang])
        self.conv.host_status = lambda: {'state': 'error', 'up': 0, 'active': 1, 'reason': 'no route'}
        tab._show_status()
        self.assertIn(STR_TABLE['cv_sum_error'][tab._lang].format(0, 1, 'no route'), tab._status.cget('text'))
        tab.destroy_win()

    def test_limits_apply_on_save(self):
        """ U7-8: the limits tab writes host_limits, LocalConverse takes it over on reload """
        tab = self._tab()
        self.assertEqual(tab._limit_vars['dests_max'].get(), str(M.limit_default('dests_max')))
        self.assertFalse(tab.has_changes())
        tab._limit_vars['dests_max'].set('350')
        self.assertTrue(tab.has_changes())
        self.assertTrue(tab.save_config())
        self.assertEqual(self.cfg.get_converse_cfg()['host_limits'], {'dests_max': 350})
        self.assertEqual(self.conv.reloads, 1)
        tab._limit_vars['dests_max'].set('5')
        self.assertFalse(tab.save_config())
        self.assertEqual([e[0] for e in tab.errors], ['limit_dests_max'])
        self.assertIn(tab._get('cv_lim_dests_max'), tab._error_label.cget('text'))
        self.assertEqual(self.cfg.get_converse_cfg()['host_limits'], {'dests_max': 350})
        tab.reset_limits()
        self.assertTrue(tab.save_config())
        self.assertEqual(self.cfg.get_converse_cfg()['host_limits'], {})
        tab.destroy_win()

    def test_errors_keep_the_config(self):
        tab = self._tab()
        tab._e_call.set('bad!')
        tab.set_from_editor()
        self.assertEqual(tab.errors[0][0], 'call')
        self.assertTrue(tab._error_label.cget('text'))
        tab.clear_editor()
        self.assertEqual(tab._error_label.cget('text'), '')
        tab._hostname.set('x')
        tab._rate_lines.set('500')
        self.assertTrue(tab.has_changes())
        self.assertFalse(tab.save_config())
        self.assertEqual(sorted(e[0] for e in tab.errors), ['hostname', 'rate_lines'])
        self.assertEqual(self.cfg.get_converse_cfg(), getNew_converse_cfg())
        self.assertEqual(self.conv.reloads, 0)
        tab.destroy_win()


if __name__ == '__main__':
    unittest.main()
