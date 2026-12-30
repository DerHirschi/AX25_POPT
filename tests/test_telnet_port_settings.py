import cli  # noqa: F401
"""DEV-Telnet T5: port settings – Tk-free model (all port types) and the rebuilt port tab."""
import os
import time
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from tests.display_ok import display_ok

try:      # Tk objects freed in the main thread (else a later test's thread frees them and hangs, RECHTE>TELNET-5)
    import tk_main_thread_gc  # noqa: F401
except ImportError:                  # tests/ not on sys.path (plain python -m unittest from the root)
    from tests import tk_main_thread_gc  # noqa: F401

from ax25.ax25_ports.telnet.config import FIXED_PORT_PARAMS, TELNET_LIMITS
from cfg.constant import CLI_TYP_NODE, CLI_TYP_SYSOP
from cfg.default_config import getNew_port_cfg
from gui.settings.port_settings import model

STATIONS = ['TEST1', 'TEST2', 'TEST3']


def port_cfg(pid, typ, parm, **kw):
    cfg = getNew_port_cfg()
    cfg.update(parm_PortNr=pid, parm_PortName=f'P{pid}', parm_PortTyp=typ, parm_PortParm=parm)
    cfg.update(kw)
    return cfg


def roundtrip(cfg, station_list=True, port_cfg_of=None, platform='linux'):
    form = model.form_from_cfg(cfg, platform, STATIONS, station_list)
    return model.collect(cfg, form, port_cfg_of, STATIONS)


def get(key):
    return key


class TestTypes(unittest.TestCase):
    def test_choices_and_kinds(self):
        choices = model.type_choices(['KISSTCP', 'AXIP', 'TELNET'], [0, 12], 3)
        self.assertEqual(choices[-3:], ['Multiport(Master-Port): 0', 'Multiport(Master-Port): 12',
                                        'Multiport(Slave): 3'])
        self.assertEqual(model.kind_of('Multiport(Master-Port): 12'), 'master')
        self.assertEqual(model.kind_of('Multiport(Slave): 3'), 'slave')
        self.assertEqual(model.kind_of('AGWPE-TCP'), 'tcp')
        self.assertEqual(model.kind_of('TELNET'), 'telnet')
        self.assertEqual(model.kind_of(''), 'none')

    def test_parse_multiport_any_id_length(self):
        # the old GUI used [-2:], which broke for other prefixes / ids
        self.assertEqual(model.parse_multiport('Multiport(Master-Port): 5'), 5)
        self.assertEqual(model.parse_multiport('Multiport(Master-Port): 123'), 123)
        self.assertEqual(model.parse_multiport('Multiport(Slave): 7'), 7)
        self.assertIsNone(model.parse_multiport('KISSTCP'))
        self.assertIsNone(model.parse_multiport('Multiport(Slave): x'))

    def test_groups(self):
        self.assertIn('serial', model.groups_of('KISSSER'))
        self.assertNotIn('serial', model.groups_of('KISSTCP'))
        self.assertIn('mcast', model.groups_of('AXIP'))
        self.assertNotIn('kiss', model.groups_of('AXIP'))
        self.assertNotIn('kiss', model.groups_of('AGWPE-TCP'))
        self.assertIn('kiss', model.groups_of('TNC-EMU-TCP-SRV'))
        self.assertIn('kiss', model.groups_of('Multiport(Slave): 1'))
        telnet = model.groups_of('TELNET')
        self.assertIn('telnet', telnet)
        self.assertNotIn('ax25', telnet)
        self.assertNotIn('stations', telnet)


class TestCollectLikeOldGui(unittest.TestCase):
    """ Load + save without changes gives the same config as the old guiPortSettings.py
    (checked 2026-12-19 with both GUIs on the same 10 ports, see DEV-Telnet STATUS). """

    def assertUnchanged(self, cfg, new, errors, **changed):
        self.assertEqual(errors, [])
        expected = dict(cfg)
        expected.update(changed)
        self.assertEqual(new, expected)
        self.assertEqual(type(new['parm_PortParm']), tuple)

    def test_kiss_tcp(self):
        cfg = port_cfg(0, 'KISSTCP', ('192.0.2.10', 10094), parm_StationCalls=['TEST1', 'TEST2'],
                       parm_TXD=250, parm_T2_auto=False, parm_T2=1500)
        self.assertUnchanged(cfg, *roundtrip(cfg))

    def test_serial(self):
        cfg = port_cfg(1, 'KISSSER', ('/dev/ttyUSB0', 9600), parm_serial_dtr=False, parm_StationCalls=['TEST2'])
        self.assertUnchanged(cfg, *roundtrip(cfg))

    def test_serial_defaults_per_platform(self):
        cfg = port_cfg(1, 'KISSSER', ('', 0))
        self.assertEqual(model.form_from_cfg(cfg, 'linux')['param1'], '/dev/ttyS1')
        self.assertEqual(model.form_from_cfg(cfg, 'windows')['param1'], 'COM1')
        self.assertEqual(model.form_from_cfg(cfg, 'macos')['param1'], '/dev/tty.')

    def test_axip_baud_and_kiss_off(self):
        cfg = port_cfg(2, 'AXIP', ('0.0.0.0', 10093), parm_axip_Multicast=True, parm_baud=9600)
        self.assertUnchanged(cfg, *roundtrip(cfg), parm_kiss_is_on=False, parm_baud=115200)

    def test_kernel_saves_port_zero(self):
        cfg = port_cfg(3, 'AX25KERNEL', ('ax0', 7))
        self.assertUnchanged(cfg, *roundtrip(cfg), parm_PortParm=('ax0', 0))

    def test_tnc_emu_and_agwpe(self):
        cfg = port_cfg(4, 'TNC-EMU-TCP-SRV', ('0.0.0.0', 10095), parm_MaxFrame=5, parm_MaxFrameAuto=False)
        self.assertUnchanged(cfg, *roundtrip(cfg))
        cfg = port_cfg(5, 'AGWPE-TCP', ('192.0.2.11', 10096), parm_PacLen=128)
        self.assertUnchanged(cfg, *roundtrip(cfg), parm_kiss_is_on=False)

    def test_multiport_slave_like_before(self):
        cfg = port_cfg(6, 'KISSTCP', ('192.0.2.10', 10094), parm_kiss_multi_master=0)
        master = port_cfg(0, 'KISSSER', ('/dev/ttyUSB0', 9600))
        new, errors = roundtrip(cfg, port_cfg_of=lambda pid: master)
        # type and device come from the master (the old GUI saved ('', 0), see test below)
        self.assertUnchanged(cfg, new, errors, parm_PortParm=('/dev/ttyUSB0', 9600), parm_PortTyp='KISSSER')

    def test_kiss_serial_slave_keeps_master_device_open(self):
        """T1 (r3): a KISSSER multiport slave saved by the port settings must not close the master's serial
        device on start. KISSSerial.__init__ runs init() also for slaves; with PortParm ('', 0) that failed
        and close_device() closed the master's device (the slave's self.device)."""
        from ax25.ax25_ports.ax25Port_KISS import KISSSerial
        from cfg.popt_config import POPT_CFG
        master_cfg = port_cfg(0, 'KISSSER', ('/dev/ttyFAKE0', 9600), parm_kiss_multi_ch=True)
        existing = port_cfg(1, 'KISSSER', ('', 0), parm_kiss_multi_ch=True, parm_kiss_multi_master=0)
        slave_cfg, errors = roundtrip(existing, port_cfg_of=lambda pid: master_cfg)    # save unchanged
        self.assertEqual(errors, [])
        master_dev = MagicMock(name='master_serial')
        master = MagicMock(device_is_running=True, ende=False, device=master_dev)
        handler = MagicMock(is_running=True)
        handler.get_port_by_index.return_value = master

        def fake_serial(port, baud, **kw):
            if not port:
                raise OSError('could not open port')
            return MagicMock(name='own_serial')

        with patch.dict(POPT_CFG._config, {'port_cfgs': {0: master_cfg, 1: slave_cfg}}), \
                patch('ax25.ax25_ports.ax25Port_KISS.serial.Serial', side_effect=fake_serial), \
                patch('ax25.ax25_ports.ax25Port_KISS.time.sleep'):
            slave = KISSSerial(1, handler)
        self.assertFalse(master_dev.close.called)
        self.assertTrue(slave.device_is_running)
        self.assertEqual(slave.multi_ch_tnc.multi_ch_master_port, master)
        self.assertEqual(slave_cfg['parm_PortParm'], ('/dev/ttyFAKE0', 9600))

    def test_multiport_master_choice(self):
        cfg = port_cfg(8, 'KISSTCP', ('192.0.2.12', 10094))
        form = model.form_from_cfg(cfg, 'linux', STATIONS)
        form['choice'] = model.master_choice(0)
        new, errors = model.collect(cfg, form, lambda pid: port_cfg(0, 'TNC-EMU-TCP-SRV', ('', 0)), STATIONS)
        self.assertEqual(errors, [])
        self.assertEqual((new['parm_kiss_multi_master'], new['parm_PortTyp'], new['parm_kiss_is_on']),
                         (0, 'TNC-EMU-TCP-SRV', True))

    def test_serial_timer_baud_is_saved_not_serial_baud(self):
        """T9 (review): KISSSER saves the timer baud (parm_baud), the serial baud stays in PortParm.
        Old GUI: the field showed PortParm[1] while building, but _update_port_parameter() at the end of
        __init__ (old guiPortSettings.py:443 -> :650) put parm_baud back -> saved parm_baud unchanged."""
        cfg = port_cfg(1, 'KISSSER', ('/dev/ttyUSB0', 9600), parm_baud=1200)
        form = model.form_from_cfg(cfg, 'linux', STATIONS)
        self.assertEqual((form['param2'], form['baud']), ('9600', '1200'))
        self.assertUnchanged(cfg, *roundtrip(cfg))

    def test_back_from_saved_telnet_gets_defaults(self):
        """T10: a saved Telnet port changed to a radio type does not keep PacLen 256, MaxFrame 7, TXD 0 ..."""
        cfg = port_cfg(7, 'TELNET', ('0.0.0.0', 4719), parm_StationCalls=['TEST1'],
                       parm_telnet={'station': 'TEST1'})
        cfg.update(FIXED_PORT_PARAMS)
        form = model.form_from_cfg(cfg, 'linux', STATIONS)
        form['choice'] = 'KISSTCP'
        model.leave_telnet(form, cfg)
        new, errors = model.collect(cfg, form, None, STATIONS)
        self.assertEqual(errors, [])
        defaults = getNew_port_cfg()
        for key in ('parm_PacLen', 'parm_MaxFrame', 'parm_MaxFrameAuto', 'parm_TXD', 'parm_baud', 'parm_T2_auto',
                    'parm_kiss_TXD', 'parm_kiss_Tail'):
            self.assertEqual(new[key], defaults[key], key)
        self.assertTrue(new['parm_kiss_is_on'])
        # an unsaved round trip keeps what the user had
        radio = port_cfg(0, 'KISSTCP', ('h', 1), parm_PacLen=128, parm_TXD=250)
        form = model.form_from_cfg(radio, 'linux', STATIONS)
        model.leave_telnet(form, radio)
        self.assertEqual((form['paclen'], form['txd']), ('128', '250'))

    def test_dual_port_secondary_saves_no_stations(self):
        cfg = port_cfg(9, 'KISSTCP', ('192.0.2.13', 10094), parm_StationCalls=['TEST3'])
        self.assertUnchanged(cfg, *roundtrip(cfg, station_list=False), parm_StationCalls=[])

    def test_stations_in_station_order(self):
        cfg = port_cfg(0, 'KISSTCP', ('h', 1))
        form = model.form_from_cfg(cfg, 'linux', STATIONS)
        form['stations'] = ['TEST3', 'TEST1', 'GONE']
        new, _errors = model.collect(cfg, form, None, STATIONS)
        self.assertEqual(new['parm_StationCalls'], ['TEST1', 'TEST3'])

    def test_new_port_without_type(self):
        cfg = getNew_port_cfg()
        cfg['parm_PortNr'] = 4
        new, errors = roundtrip(cfg)
        self.assertEqual(errors, [])
        self.assertEqual(new['parm_PortParm'], ('', 0))


class TestDualPortStations(unittest.TestCase):
    """ T1 (r3): the Dual-Port secondary saves no station calls on purpose (manual, chapter "Dual Port":
    the station settings of the primary port apply). Frames received on the secondary are evaluated by
    the primary port (its rx_handler, its station calls); RX echoes and doubly received frames are
    filtered. This test pins that evaluation, so the empty list stays harmless. """

    def ports(self):
        from ax25.ax25_ports.ax25Port import AX25Port
        primary = MagicMock()
        secondary = MagicMock(dualPort_cfg={'primary_port': 0, 'secondary_port': 1},
                              dualPort_primaryPort=primary, dualPort_secondaryPort=MagicMock())
        # filters of the port group (DEV-AX25 D1): tests/test_ax25_port_group.py
        secondary.port_group.rx_in.return_value = 'new'
        rx = lambda frame: AX25Port._rx_dualPort_handler(secondary, frame)
        return primary, secondary, rx

    @staticmethod
    def frame(data: bytes):
        return MagicMock(data_bytes=data, get_frame_conf=MagicMock(return_value={}))

    def test_secondary_frames_go_to_primary(self):
        primary, secondary, rx = self.ports()
        frame = self.frame(b'to MD1ABC')
        self.assertTrue(rx(frame))                              # handled, the secondary itself does nothing
        # the primary processes it in its own thread (port group queue, DEV-AX25 D1-4)
        primary._group_rx_queue.append.assert_called_once_with(frame)
        secondary.rx_handler.assert_not_called()

    def test_double_rx_and_echo_filtered(self):
        primary, secondary, rx = self.ports()
        secondary.port_group.rx_in.return_value = 'copy'
        self.assertTrue(rx(self.frame(b'heard on both')))       # already received by the primary
        secondary.port_group.rx_in.return_value = 'echo'
        self.assertTrue(rx(self.frame(b'own tx')))              # RX echo of our own TX
        primary.rx_handler.assert_not_called()
        primary._group_rx_queue.append.assert_not_called()

    def test_without_dual_config_the_port_works_alone(self):
        from ax25.ax25_ports.ax25Port import AX25Port
        port = MagicMock(dualPort_cfg={}, port_group=None)
        self.assertFalse(AX25Port._rx_dualPort_handler(port, self.frame(b'x')))


class TestErrors(unittest.TestCase):
    def test_invalid_numbers_are_errors_not_exceptions(self):
        cfg = port_cfg(0, 'KISSTCP', ('h', 10094))
        form = model.form_from_cfg(cfg, 'linux', STATIONS)
        form.update(baud='12x', t3='', n2='-1', paclen='300', txd='a', param2='80a', t2_auto=False, t2='q')
        new, errors = model.collect(cfg, form, None, STATIONS)
        fields = {field: error for field, error, _args in errors}
        self.assertEqual(fields, dict(baud='tn_err_number', t3='tn_err_number', n2='tn_err_number',
                                      paclen='tn_err_range', txd='tn_err_number', param2='tn_err_number',
                                      t2='tn_err_number'))
        self.assertIn(('paclen', 'tn_err_range', (30, 256)), errors)

    def test_t2_ignored_when_auto(self):
        cfg = port_cfg(0, 'KISSTCP', ('h', 10094), parm_T2=1234)
        form = model.form_from_cfg(cfg, 'linux', STATIONS)
        form.update(t2_auto=True, t2='')
        new, errors = model.collect(cfg, form, None, STATIONS)
        self.assertEqual(errors, [])
        self.assertEqual(new['parm_T2'], 1234)

    def test_needs_reinit(self):
        old = port_cfg(0, 'KISSTCP', ('h', 1))
        self.assertFalse(model.needs_reinit(old, dict(old)))
        self.assertTrue(model.needs_reinit(old, dict(old, parm_T3=1)))
        self.assertTrue(model.needs_reinit(old, dict(old, parm_new=1)))


class TestTelnetModel(unittest.TestCase):
    def test_telnet_roundtrip_fixed_params_and_station(self):
        cfg = port_cfg(7, 'TELNET', ('127.0.0.1', 4720), parm_StationCalls=['TEST2', 'TEST1'],
                       parm_telnet=dict(station='TEST1', banner='Hi', max_sessions=5, link_ports=[0, 2]))
        new, errors = roundtrip(cfg)
        self.assertEqual(errors, [])
        self.assertEqual(new['parm_PortParm'], ('127.0.0.1', 4720))
        for key, value in FIXED_PORT_PARAMS.items():
            self.assertEqual(new[key], value, key)
        self.assertEqual(new['parm_StationCalls'], ['TEST1'])
        self.assertEqual(new['parm_telnet']['max_sessions'], 5)
        self.assertEqual(new['parm_telnet']['link_ports'], [0, 2])
        self.assertEqual(new['parm_telnet']['banner'], 'Hi')

    def test_new_telnet_port_defaults(self):
        form = model.form_from_cfg(port_cfg(7, 'TELNET', ('', 0)), 'linux', STATIONS)
        self.assertEqual((form['param1'], form['param2']), ('0.0.0.0', '4719'))
        self.assertTrue(form['telnet']['link_all'])

    def test_telnet_errors(self):
        cfg = port_cfg(7, 'TELNET', ('0.0.0.0', 70000))
        form = model.form_from_cfg(cfg, 'linux', STATIONS)
        form['telnet'].update(max_per_ip='0', idle_timeout='x', station='')
        _new, errors = model.collect(cfg, form, None, STATIONS)
        self.assertIn(('param2', 'tn_err_range', (1, 65535)), errors)
        self.assertIn(('max_per_ip', 'tn_err_range', TELNET_LIMITS['max_per_ip'][1:]), errors)
        self.assertIn(('idle_timeout', 'tn_err_number', ()), errors)
        self.assertIn(('station', 'tn_err_station', ()), errors)

    def test_link_all_and_some(self):
        form = model.telnet_form({'link_ports': 'all', 'station': 'X'})
        form.update(link_all=False, link_ports=[3, 1])
        cfg, _errors = model.telnet_collect(form)
        self.assertEqual(cfg['link_ports'], [1, 3])
        form['link_all'] = True
        cfg, _errors = model.telnet_collect(form)
        self.assertEqual(cfg['link_ports'], 'all')

    def test_guest_ports_default_none_and_warning(self):
        """T6: guests / access mode 'call' get no radio port by default; the GUI warns once they get one."""
        form = model.telnet_form({'station': 'X'})
        self.assertEqual(form['guest_ports'], [])
        self.assertEqual(model.guest_hint(form), ('off', 'tn_guest_hint_none', ()))
        form.update(guest_ports=[2, 1])
        cfg, _errors = model.telnet_collect(form)
        self.assertEqual(cfg['guest_link_ports'], [1, 2])
        self.assertEqual(model.guest_hint(form), ('wait', 'tn_guest_hint_some', ('1, 2',)))
        form.update(link_all=False, link_ports=[2])                 # only ports allowed for all users count
        self.assertEqual(model.guest_hint(form), ('wait', 'tn_guest_hint_some', ('2',)))
        form.update(link_ports=[3])
        self.assertEqual(model.guest_hint(form)[0], 'off')
        self.assertEqual(model.telnet_form(cfg)['guest_ports'], [1, 2])

    def test_node_stations_and_link_choices(self):
        stats = dict(A=dict(stat_parm_cli=CLI_TYP_NODE), B=dict(stat_parm_cli=CLI_TYP_SYSOP), C=dict(stat_parm_cli=CLI_TYP_NODE))
        self.assertEqual(model.node_stations(stats), ['A', 'C'])
        ports = {0: port_cfg(0, 'KISSTCP', ('', 0)), 1: port_cfg(1, 'TELNET', ('', 0)),
                 2: port_cfg(2, 'AXIP', ('', 0), parm_PortName=''), 3: port_cfg(3, 'TELNET', ('', 0))}
        self.assertEqual(model.link_port_choices(ports, 1), [(0, '0  P0 (KISSTCP)'), (2, '2  (AXIP)')])

    def test_bind_hint_and_port_state(self):
        self.assertEqual(model.bind_hint('0.0.0.0'), ('wait', 'tn_hint_bind_all'))
        self.assertEqual(model.bind_hint(''), ('wait', 'tn_hint_bind_all'))
        self.assertEqual(model.bind_hint('127.0.0.1'), ('up', 'tn_hint_bind_local'))
        self.assertEqual(model.bind_hint('192.0.2.1'), ('off', 'tn_hint_bind_addr'))
        self.assertEqual(model.port_state(None, True), ('off', 'pset_state_new'))
        self.assertEqual(model.port_state(None), ('down', 'pset_state_not_init'))
        self.assertEqual(model.port_state(SimpleNamespace(device_is_running=True)), ('up', 'pset_state_running'))
        self.assertEqual(model.port_state(SimpleNamespace(device_is_running=False)),
                         ('down', 'pset_state_not_running'))

    def test_rows(self):
        now = 10_000.0
        rows = model.session_rows([dict(call='B', ip='192.0.2.1', since=now - 3725, rx=5, tx=6),
                                   dict(call='A', ip='192.0.2.2', since=0)], now)
        self.assertEqual([r[0] for r in rows], ['A', 'B'])
        self.assertEqual(rows[1][3], '1:02:05')
        self.assertEqual(rows[0][2:4], ('-', '-'))
        entries = [dict(t=1, k='login_fail', c='X', ip='192.0.2.9', d=dict(reason='bad_pw')),
                   dict(t=2, k='rejected', ip='192.0.2.9', d=dict(reason='probe:ssh')),
                   dict(t=3, k='logout', c='X', d=dict(dur=65, rx=1, tx=2)),
                   dict(t=4, k='login_ok', c='X', d=dict(mode='guest'))]
        rows = model.log_rows(lambda k: k + '{}{}{}' if k == 'tn_log_logout' else k + ('{}' if k == 'tn_rs_probe' else ''),
                              entries)
        self.assertEqual([r[1] for r in rows], ['tn_ev_login_ok', 'tn_ev_logout', 'tn_ev_rejected', 'tn_ev_login_fail'])
        self.assertEqual(rows[0][4], 'guest')
        self.assertEqual(rows[1][4], 'tn_log_logout0:01:0512')
        self.assertEqual(rows[2][4], 'tn_rs_probessh')
        self.assertEqual(rows[3][4], 'tn_rs_bad_pw')
        self.assertEqual(rows[3][5], 'down')
        self.assertEqual(rows[2][2], '-')
        self.assertEqual(len(model.log_rows(get, entries * 10, limit=5)), 5)

    def test_every_dynamic_key_is_in_the_table(self):
        from cfg.string_tab_telnet import STR_TABLE_TELNET
        keys = [f'tn_lim_{k}' for k in TELNET_LIMITS] + [f'tn_{k}' for k in model.TELNET_FLAGS]
        keys += list(model.EVENT_KEYS.values()) + list(model.REASON_KEYS.values()) + list(model.MODE_KEYS.values())
        # Labels of other plug-in kinds live in their own tables (mesh: test_meshtastic_settings,
        # intern: string_tab_tnc2emu / test_intern_port).
        keys += list(model.LIMIT_UNITS.values()) + [k for kind, pair in model.PARAM_LABELS.items()
                                                    if kind not in ('mesh', 'meshcore', 'intern') for k in pair if k]
        keys = [k for k in keys if k != 'address']
        self.assertEqual([k for k in keys if k not in STR_TABLE_TELNET], [])


class FakePort:
    def __init__(self, pid, running=True):
        self.port_id = pid
        self.device_is_running = running

    def get_dualPort_primary(self):
        return None

    def get_telnet_sessions(self):
        return [dict(call='TEST99', ip='192.0.2.50', since=time.time() - 60, rx=1, tx=2)]


class TestPortTab(unittest.TestCase):
    """ The rebuilt tab (Tk): save, errors, type change to TELNET, timers stop on destroy. """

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
            'stat_cfgs': dict(TEST1=dict(stat_parm_cli=CLI_TYP_NODE), TEST2=dict(stat_parm_cli=CLI_TYP_SYSOP)),
            'port_cfgs': {0: port_cfg(0, 'KISSTCP', ('192.0.2.10', 10094), parm_StationCalls=['TEST2'])},
        })
        self.cfg_patch.start()
        self.ports = {0: FakePort(0)}
        # R56: the tab reaches the core over the facade (settings.port_live on a stub core, tests/settings_fake.py)
        import cfg.settings_ui_port  # noqa: F401
        import core.telnet_ui_port  # noqa: F401  (telnet.access_log of the log tab, CONFIG-95 F3)
        from settings_fake import settings_owner
        self.main = settings_owner(port_manager=SimpleNamespace(ax25_ports=self.ports, get_multi_ch_master_ports=lambda: {},
                                                                get_dualPort_primary_PH=lambda port_id: None),
                                   get_mcast_server=lambda: None)
        self.main.style_name = 'default'
        self.main.switch_mcast_chb = lambda *a: None
        from tkinter import ttk
        self.nb = ttk.Notebook(self.root)
        from gui.settings.guiPortSettings import PortSetTab
        self.setting = POPT_CFG._config['port_cfgs'][0]
        self.tab = PortSetTab(self.main, self.setting, self.nb, 0)
        self.nb.add(self.tab.tab, text='Port 0')

    def tearDown(self):
        self.nb.destroy()
        self.cfg_patch.stop()

    def test_save_unchanged_no_reinit(self):
        before = dict(self.setting)
        self.assertTrue(self.tab.set_vars_to_cfg())
        self.assertEqual(self.setting, before)
        self.assertFalse(self.tab.need_reinit())

    def test_invalid_input_keeps_config(self):
        before = dict(self.setting)
        self.tab._vars['t3'].set('abc')
        self.assertFalse(self.tab.set_vars_to_cfg())
        self.assertEqual(self.setting, before)
        self.assertEqual(len(self.tab.error_lines()), 1)
        self.assertIn('✕', self.tab._error_label.cget('text'))

    def test_type_change_shows_the_values_of_the_new_type(self):
        """ MESHTASTIC>TELNET-2: _on_type_change set param1/param2 for the new type, then _build_body synced the
        old widget values back over them. An edited, unsaved TCP port must not survive the switch. """
        from gui.settings.port_settings import model
        self.setting['parm_PortParm'] = ('', 0)                 # nothing saved: the type's defaults show
        self.tab._vars['param1'].set('192.0.2.77')
        self.tab._vars['param2'].set('10095')
        self.tab._type_var.set('TELNET')
        self.tab._on_type_change()
        expected = model.connection_values('telnet', self.setting)
        self.assertEqual((self.tab._vars['param1'].get(), self.tab._vars['param2'].get()), expected)
        self.assertEqual(expected[1], str(model.DEFAULT_TCP_PORT))

    def test_guest_column_and_hint(self):
        """T6 in the tab: column "guests too" per port, hint with symbol + sentence."""
        from cfg.popt_config import POPT_CFG
        POPT_CFG._config['port_cfgs'][1] = port_cfg(1, 'AXIP', ('0.0.0.0', 10093))
        self.tab._type_var.set('TELNET')
        self.tab._on_type_change()
        self.assertEqual(sorted(self.tab._guest_vars), [1])                     # never the port itself
        self.assertTrue(self.tab._guest_hint.cget('text').startswith('○ '))
        self.tab._guest_vars[1].set(True)
        self.tab._link_mode_changed()
        self.assertIn('▲', self.tab._guest_hint.cget('text'))
        self.tab._vars['tn_link_all'].set(False)
        self.tab._link_mode_changed()
        self.assertEqual(str(self.tab._guest_boxes[1].cget('state')), 'disabled')    # port not allowed at all
        self.tab._link_vars[1].set(True)
        self.tab._link_mode_changed()
        self.tab._vars['tn_station'].set('TEST1')
        self.tab._vars['param2'].set('4719')
        self.assertTrue(self.tab.set_vars_to_cfg(), self.tab.error_lines())
        self.assertEqual(self.setting['parm_telnet']['guest_link_ports'], [1])
        self.assertEqual(self.setting['parm_telnet']['link_ports'], [1])

    def test_telnet_and_back_in_tab(self):
        """T10 in the tab: unsaved round trip keeps the values, after saving as TELNET the defaults come back."""
        self.tab._vars['paclen'].set('128')
        self.tab._type_var.set('TELNET')
        self.tab._on_type_change()
        self.tab._type_var.set('KISSTCP')
        self.tab._on_type_change()
        self.assertEqual(self.tab._vars['paclen'].get(), '128')
        self.tab._type_var.set('TELNET')
        self.tab._on_type_change()
        self.tab._vars['tn_station'].set('TEST1')
        self.tab._vars['param2'].set('4719')
        self.assertTrue(self.tab.set_vars_to_cfg(), self.tab.error_lines())
        self.assertEqual(self.setting['parm_PacLen'], 256)
        self.tab._type_var.set('KISSTCP')
        self.tab._on_type_change()
        self.assertEqual(self.tab._vars['paclen'].get(), str(getNew_port_cfg()['parm_PacLen']))
        self.assertTrue(self.tab.set_vars_to_cfg(), self.tab.error_lines())
        self.assertEqual(self.setting['parm_MaxFrame'], getNew_port_cfg()['parm_MaxFrame'])
        self.assertEqual(self.setting['parm_kiss_TXD'], getNew_port_cfg()['parm_kiss_TXD'])

    def test_many_ports_scroll(self):
        """Fixed notebook height: more than 5 radio ports -> the port list scrolls instead of being cut off."""
        from cfg.popt_config import POPT_CFG
        for pid in range(1, 9):
            POPT_CFG._config['port_cfgs'][pid] = port_cfg(pid, 'AXIP', ('0.0.0.0', 10093 + pid))
        self.tab._type_var.set('TELNET')
        self.tab._on_type_change()
        self.assertEqual(sorted(self.tab._guest_vars), list(range(1, 9)))
        self.assertEqual(self.tab._port_canvas.winfo_class(), 'Canvas')

    def test_change_to_telnet(self):
        self.tab._type_var.set('TELNET')
        self.tab._on_type_change()
        self.assertEqual(self.tab._vars['param1'].get(), '192.0.2.10')     # like the old GUI: from the config
        self.tab._vars['param1'].set('127.0.0.1')
        self.tab._vars['param2'].set('4719')
        self.tab._vars['tn_station'].set('TEST1')
        self.tab._vars['tn_max_sessions'].set('7')
        self.tab._banner_text.insert('1.0', 'Moin')
        self.assertTrue(self.tab.set_vars_to_cfg(), self.tab.error_lines())
        self.assertTrue(self.tab.need_reinit())
        self.assertEqual(self.setting['parm_PortTyp'], 'TELNET')
        self.assertEqual(self.setting['parm_PortParm'], ('127.0.0.1', 4719))
        self.assertEqual(self.setting['parm_StationCalls'], ['TEST1'])
        self.assertEqual(self.setting['parm_telnet']['max_sessions'], 7)
        self.assertEqual(self.setting['parm_telnet']['banner'], 'Moin')
        self.assertEqual(self.setting['parm_PacLen'], 256)
        # sessions view shows the live port and the count in the tab title
        self.root.update()
        self.assertEqual(len(self.tab._telnet_views[0]._tree.get_children()), 1)
        self.assertIn('1', self.tab._inner.tab(2, 'text'))
        # the log tab asks the core (telnet.access_log), it reads no log itself
        from settings_fake import answer_jobs
        log_view = self.tab._telnet_views[1]
        self.assertEqual([a for n, a in self.main.ui_client.queries if n == 'telnet.access_log'][-1],
                         dict(port_id=0, match='', fail_only=False, days=0))
        answer_jobs(self.main)
        self.assertFalse(log_view._loading)
        log_view._load_file()
        self.assertEqual([a for n, a in self.main.ui_client.queries if n == 'telnet.access_log'][-1]['days'], 30)
        answer_jobs(self.main)
        views = list(self.tab._telnet_views)
        self.nb.destroy()
        self.assertTrue(all(not view._alive for view in views))


if __name__ == '__main__':
    unittest.main()
