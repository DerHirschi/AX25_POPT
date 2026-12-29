import cli  # noqa: F401
"""DEV-Meshtastic M6/MC: port settings of a MESHTASTIC / MESHCORE port – Tk-free model and the tab (xvfb)."""
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from ax25.ax25_ports.mesh.config import FIXED_PORT_PARAMS, getNew_mesh_cfg
from cfg.constant import CLI_TYP_SYSOP
from cfg.default_config import getNew_port_cfg
from gui.settings.port_settings import model, mesh_model
from tests.display_ok import display_ok

STATIONS = ['MD1MSH', 'MD2XYZ']


def port_cfg(pid, typ, parm, **kw):
    cfg = getNew_port_cfg()
    cfg.update(parm_PortNr=pid, parm_PortName=f'P{pid}', parm_PortTyp=typ, parm_PortParm=parm)
    cfg.update(kw)
    return cfg


def roundtrip(cfg, change=None, mesh_change=None):
    form = model.form_from_cfg(cfg, 'linux', STATIONS)
    form.update(change or {})
    form['mesh'].update(mesh_change or {})
    return model.collect(cfg, form, None, STATIONS)


class TestMeshModel(unittest.TestCase):
    def test_type_known_to_model(self):
        self.assertEqual(model.kind_of('MESHTASTIC'), 'mesh')
        self.assertEqual(model.groups_of('MESHTASTIC'), {'conn', 'param2', 'mesh', 'stations', 'colors'})
        self.assertEqual(model.PARAM_LABELS['mesh'], ('mesh_target', 'pset_tcp_port'))

    def test_every_label_key_is_in_a_table(self):
        from cfg.string_tab import STR_TABLE
        from cfg.string_tab_meshtastic import STR_TABLE_MESHTASTIC
        keys = list(mesh_model.PARAM_LABELS) + list(mesh_model.FIELD_LABELS.values())
        keys += [f'mesh_{k}' for k in mesh_model.FLAGS]
        self.assertEqual([k for k in keys if k not in STR_TABLE and k not in STR_TABLE_MESHTASTIC], [])

    def test_connection_values(self):
        self.assertEqual(model.connection_values('mesh', port_cfg(1, 'KISSTCP', ('192.0.2.10', 8001))),
                         ('', '4403'))
        self.assertEqual(model.connection_values('mesh', port_cfg(1, 'MESHTASTIC', ('192.0.2.11', 10093))),
                         ('192.0.2.11', '10093'))

    def test_roundtrip_unchanged(self):
        cfg = port_cfg(3, 'MESHTASTIC', ('192.0.2.11', 10093), parm_StationCalls=['MD1MSH'],
                       parm_meshtastic=dict(getNew_mesh_cfg(), hop_limit=5, bridge_nodes={'!0000abcd': 'MD2XYZ'}))
        cfg.update(FIXED_PORT_PARAMS)
        new, errors = roundtrip(cfg)
        self.assertEqual(errors, [])
        self.assertEqual(new['parm_meshtastic']['hop_limit'], 5)
        self.assertEqual(new['parm_meshtastic']['bridge_nodes'], {'!0000abcd': 'MD2XYZ'})
        self.assertEqual(new['parm_PortParm'], ('192.0.2.11', 10093))
        self.assertEqual(new['parm_StationCalls'], ['MD1MSH'])
        self.assertFalse(model.needs_reinit(cfg, new))

    def test_from_other_type(self):
        cfg = port_cfg(3, 'KISSTCP', ('192.0.2.10', 8001))
        new, errors = roundtrip(cfg, dict(choice='MESHTASTIC', param1='192.0.2.12', param2='4403'))
        self.assertEqual(errors, [])
        self.assertEqual(new['parm_PortTyp'], 'MESHTASTIC')
        for key, value in FIXED_PORT_PARAMS.items():
            self.assertEqual(new[key], value)
        self.assertEqual(new['parm_meshtastic'], dict(getNew_mesh_cfg()))

    def test_meshcore_kind(self):
        self.assertEqual(model.kind_of('MESHCORE'), 'meshcore')
        self.assertEqual(model.groups_of('MESHCORE'), {'conn', 'param2', 'mesh', 'stations', 'colors'})
        self.assertEqual(model.connection_values('meshcore', port_cfg(1, 'MESHTASTIC', ('192.0.2.11', 4403))),
                         ('', '5000'))
        self.assertEqual(model.connection_values('meshcore', port_cfg(1, 'MESHCORE', ('192.0.2.11', 10095))),
                         ('192.0.2.11', '10095'))

    def test_meshcore_from_meshtastic(self):
        cfg = port_cfg(3, 'MESHTASTIC', ('192.0.2.10', 4403), parm_meshtastic=dict(bridge_converse=True))
        new, errors = roundtrip(cfg, dict(choice='MESHCORE', param1='192.0.2.12', param2=''),
                                dict(channel_index='2'))
        self.assertEqual(errors, [])
        self.assertEqual(new['parm_PortTyp'], 'MESHCORE')
        self.assertEqual(new['parm_PortParm'], ('192.0.2.12', 5000))
        self.assertEqual(new['parm_meshcore']['channel_index'], 2)
        self.assertFalse(new['parm_meshcore']['bridge_converse'])
        self.assertEqual(new['parm_PacLen'], 146)                             # R18 S4
        self.assertEqual(mesh_model.fixed_hint('meshcore'), 'PacLen 146, MaxFrame 1')
        self.assertEqual(new['parm_meshtastic'], cfg['parm_meshtastic'])   # other backend untouched
        again = model.form_from_cfg(new, 'linux', STATIONS)['mesh']
        self.assertEqual(again['channel_index'], '2')

    def test_serial(self):
        cfg = port_cfg(3, 'MESHTASTIC', ('192.0.2.10', 4403))
        new, errors = roundtrip(cfg, dict(param1='/dev/ttyFAKE0', param2='kein port'), dict(conn='serial'))
        self.assertEqual(errors, [])
        self.assertEqual(new['parm_PortParm'], ('/dev/ttyFAKE0', 0))
        self.assertEqual(new['parm_meshtastic']['conn'], 'serial')

    def test_errors(self):
        cfg = port_cfg(3, 'MESHTASTIC', ('192.0.2.10', 4403))
        _new, errors = roundtrip(cfg, dict(param1='', param2='99999'),
                                 dict(hop_limit='9', tx_gap='x', bridge_nodes='!0000abcd MD2XYZ\nunsinn\n'))
        fields = {(field, key) for field, key, _args in errors}
        self.assertIn(('hop_limit', 'mesh_err_range'), fields)
        self.assertIn(('tx_gap', 'mesh_err_number'), fields)
        self.assertIn(('bridge_nodes', 'mesh_err_nodes'), fields)
        self.assertIn(('param1', 'mesh_err_target'), fields)
        _new, errors = roundtrip(cfg, dict(param2='99999'))
        self.assertEqual([(f, k) for f, k, _a in errors], [('param2', 'mesh_err_tcp_port')])

    def test_parse_nodes(self):
        nodes, bad = mesh_model.parse_nodes('# comment\n!0000ABCD md2xyz\n!0000beef=MD3ABC\n!zz MD1\n\nx y z')
        self.assertEqual(nodes, {'!0000abcd': 'MD2XYZ', '!0000beef': 'MD3ABC'})
        self.assertEqual(bad, [4, 6])
        self.assertEqual(mesh_model.nodes_text(nodes), '!0000abcd MD2XYZ\n!0000beef MD3ABC')

    def test_parse_nodes_needs_a_callsign(self):
        """ Lückenprüfung Meshtastic L3: a line the bridge could never use is an error in the dialog """
        text = ('!0000abcd MD1ABC-7\n!0000abce MDÄ1X\n!0000abcf MD1ABC-16\n!0000abd0 TEST\n'
                '!0000abd1 1234\n!0000abd2 md2xyz-15')
        nodes, bad = mesh_model.parse_nodes(text)
        self.assertEqual(nodes, {'!0000abcd': 'MD1ABC-7', '!0000abd2': 'MD2XYZ-15'})
        self.assertEqual(bad, [2, 3, 4, 5])

    def test_decimal_comma(self):
        cfg = port_cfg(3, 'MESHTASTIC', ('192.0.2.10', 4403))
        new, errors = roundtrip(cfg, mesh_change=dict(tx_gap='2,5'))
        self.assertEqual((errors, new['parm_meshtastic']['tx_gap']), ([], 2.5))

    def test_status_values(self):
        self.assertIsNone(mesh_model.status_values(None))
        port = SimpleNamespace(mesh_status=lambda: dict(state='connected', my_id='!0000a001', rx_ax25=2, rx_text=1,
                                                        tx=4, rx_drop=0, tx_drop=1, tx_dropped=1))
        self.assertEqual(mesh_model.status_values(port), ('connected', '!0000a001', 3, 4, 0, 2))

    def test_strings_complete(self):
        from cfg.string_tab import STR_TABLE
        import re
        used = set()
        for path in ('gui/settings/port_settings/mesh_views.py', 'gui/settings/port_settings/mesh_model.py'):
            with open(path, encoding='utf-8') as file:
                used |= set(re.findall(r"'(mesh_[a-z_]+)'", file.read()))
        used |= {f'mesh_{key}' for key in mesh_model.LIMIT_KEYS}
        used -= {'mesh_model'}
        missing = sorted(key for key in used if key not in STR_TABLE)
        self.assertEqual(missing, [])
        self.assertTrue(all(len(STR_TABLE[key]) == 11 for key in used))


class TestMeshPortTab(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not display_ok():
            raise unittest.SkipTest('no display (use xvfb-run)')
        import tkinter as tk
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def setUp(self):
        from cfg.popt_config import POPT_CFG
        self.cfg_patch = patch.dict(POPT_CFG._config, {
            'stat_cfgs': dict(MD1MSH=dict(stat_parm_cli=CLI_TYP_SYSOP)),
            'port_cfgs': {0: port_cfg(0, 'KISSTCP', ('192.0.2.10', 10094), parm_StationCalls=['MD1MSH'])},
        })
        self.cfg_patch.start()
        self.live = {}
        # R56: the tab reaches the core over the facade (settings.port_live on a stub core, tests/settings_fake.py)
        import cfg.settings_ui_port  # noqa: F401
        from settings_fake import settings_owner
        self.main = settings_owner(port_manager=SimpleNamespace(ax25_ports=self.live, get_multi_ch_master_ports=lambda: {},
                                                                get_dualPort_primary_PH=lambda port_id: None),
                                   get_mcast_server=lambda: None)
        self.main.style_name = 'default'
        self.main.switch_mcast_chb = lambda *a: None
        from tkinter import ttk
        from gui.settings.guiPortSettings import PortSetTab
        self.nb = ttk.Notebook(self.root)
        self.setting = POPT_CFG._config['port_cfgs'][0]
        self.tab = PortSetTab(self.main, self.setting, self.nb, 0)
        self.nb.add(self.tab.tab, text='Port 0')

    def tearDown(self):
        self.tab.destroy_win()
        self.nb.destroy()
        self.cfg_patch.stop()

    def switch_to_mesh(self):
        self.tab._type_var.set('MESHTASTIC')
        self.tab._on_type_change()
        self.assertIsNotNone(self.tab._mesh_view)

    def test_type_change_and_save(self):
        self.switch_to_mesh()
        self.tab._vars['param1'].set('192.0.2.20')
        # the tab keeps the old widget values on a type change (reported to DEV-Telnet): set the port by hand
        self.tab._vars['param2'].set('4403')
        view = self.tab._mesh_view
        view._vars['hop_limit'].set('2')
        view._vars['bridge_console'].set(True)
        view._nodes_text.insert('1.0', '!0000abcd MD2XYZ')
        self.assertTrue(self.tab.set_vars_to_cfg(), self.tab.error_lines())
        mesh = self.setting['parm_meshtastic']
        self.assertEqual((mesh['hop_limit'], mesh['bridge_console'], mesh['bridge_nodes']),
                         (2, True, {'!0000abcd': 'MD2XYZ'}))
        self.assertEqual(self.setting['parm_PortParm'], ('192.0.2.20', 4403))
        self.assertEqual(self.setting['parm_PacLen'], FIXED_PORT_PARAMS['parm_PacLen'])
        self.assertTrue(self.tab.need_reinit())

    def test_meshcore_view_hides_unused_fields(self):
        self.tab._type_var.set('MESHCORE')
        self.tab._on_type_change()
        view = self.tab._mesh_view
        self.assertIsNotNone(view)
        for key in mesh_model.MESHCORE_HIDDEN:
            self.assertNotIn(key, view._vars)
        self.tab._vars['param1'].set('192.0.2.21')
        self.tab._vars['param2'].set('5000')
        view._vars['bridge_console'].set(True)
        self.assertTrue(self.tab.set_vars_to_cfg(), self.tab.error_lines())
        self.assertEqual(self.setting['parm_PortTyp'], 'MESHCORE')
        self.assertTrue(self.setting['parm_meshcore']['bridge_console'])
        self.assertEqual(self.setting['parm_PortParm'], ('192.0.2.21', 5000))

    def test_library_hint_from_the_core(self):
        """ R59 CONFIG-93: whether the packages are there is the core's answer (mesh.library), not the GUI's Python """
        import core.mesh_ui_port  # noqa: F401  (registers mesh.library)
        self.switch_to_mesh()
        view = self.tab._mesh_view
        hint = view._library_hint
        missing = (False, "python package 'meshtastic' not installed")
        with patch('ax25.ax25_ports.mesh.link.library_available', return_value=missing):
            view._vars['driver'].set(mesh_model.DRIVER_LIBRARY)
            view._update_library_hint()
        self.assertIn('meshtastic_install', hint.cget('text'))
        self.assertIn('mesh.library', [name for name, _a in self.main.ui_client.queries])
        with patch('ax25.ax25_ports.mesh.link.library_available', return_value=(True, '')):
            view._update_library_hint()
        self.assertEqual(hint.cget('text'), '')                            # counter-check: installed
        with patch('ax25.ax25_ports.mesh.link.library_available', return_value=missing), \
                patch('gui.settings.port_settings.mesh_views.core_link.query', return_value=None):
            view._update_library_hint()
        self.assertEqual(hint.cget('text'), '')                            # no core: nothing to say about it

    def test_errors_shown(self):
        self.switch_to_mesh()
        self.tab._vars['param1'].set('')
        self.tab._mesh_view._vars['hop_limit'].set('99')
        self.assertFalse(self.tab.set_vars_to_cfg())
        lines = self.tab.error_lines()
        self.assertEqual(len(lines), 2, lines)
        self.assertEqual(self.setting['parm_PortTyp'], 'KISSTCP')

    def test_values_survive_type_round_trip_and_status_timer_stops(self):
        self.switch_to_mesh()
        self.tab._mesh_view._vars['channel_index'].set('3')
        self.tab._type_var.set('KISSTCP')
        self.tab._on_type_change()
        self.assertIsNone(self.tab._mesh_view)
        self.tab._type_var.set('MESHTASTIC')
        self.tab._on_type_change()
        self.assertEqual(self.tab._mesh_view._vars['channel_index'].get(), '3')
        view = self.tab._mesh_view
        self.assertIsNotNone(view._after)
        self.tab.destroy_win()
        self.assertIsNone(view._after)

    def test_live_status(self):
        self.live[0] = SimpleNamespace(port_id=0, device_is_running=True, get_dualPort_primary=lambda: None,
                                       mesh_status=lambda: dict(state='connected', my_id='!0000a001'))
        self.switch_to_mesh()
        self.assertIn('connected', self.tab._mesh_view._status.cget('text'))


if __name__ == '__main__':
    unittest.main()
