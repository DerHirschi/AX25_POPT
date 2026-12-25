"""R60 (DEV-TNC, KOORDINATION>TNC-29/30): constants of port groups and DAMA, the channel function of the multi
channel TNC and what the TNC2-EMU settings need in their own modules (port_group_const, dama_const, multi_ch_const,
tnc_emu.emu_const). The old modules keep every name
as the same object (moved, not copied); the new modules load no PoPT module, so the config schema and the GUI can
import them without the group lock, the DAMA logic or the port classes.
"""
import unittest

from tests.test_ax25_ports_lazy_r59 import run

GROUP_NAMES = ('PORTGROUP_RADIO_TYPES', 'PORTGROUP_TX_MODES', 'DISTANCE_FALLBACK_MODES', 'DEDUP_MS_DEFAULT',
               'DEDUP_MS_MIN', 'DEDUP_MS_MAX', 'ECHO_MS_DEFAULT', 'TX_GUARD_MS_MAX', 'GROUP_LIMITS', 'WARN_DOWN',
               'WARN_SILENT', 'WARN_LATE_COPY', 'WARN_LATE_ECHO')


class TestSameObjects(unittest.TestCase):
    def test_port_group(self):
        from ax25.ax25_ports import port_group, port_group_const
        for name in GROUP_NAMES:
            self.assertIs(getattr(port_group, name), getattr(port_group_const, name), name)
        self.assertEqual(port_group_const.GROUP_LIMITS['tx_guard_ms'], (0, 2000))
        self.assertFalse(hasattr(port_group_const, 'GROUP_CHANGE_LOCK'))

    def test_dama(self):
        from ax25.ax25_ports import dama_const, dama_master, dama_slave
        self.assertIs(dama_slave.RANGES, dama_const.DAMA_SLAVE_RANGES)
        self.assertIs(dama_slave._LIMITS, dama_const.DAMA_SLAVE_RANGES)
        self.assertIs(dama_slave.DAMA_SLAVE_MODES, dama_const.DAMA_SLAVE_MODES)
        self.assertIs(dama_slave.DAMA_SLAVE_DEFAULTS, dama_const.DAMA_SLAVE_DEFAULTS)
        self.assertIs(dama_master.RANGES, dama_const.DAMA_MASTER_RANGES)
        self.assertIs(dama_master._LIMITS, dama_const.DAMA_MASTER_RANGES)
        self.assertIs(dama_master.DAMA_MASTER_DEFAULTS, dama_const.DAMA_MASTER_DEFAULTS)
        self.assertEqual(dama_const.DAMA_SLAVE_MODES, ('off', 'fixed', 'auto'))
        self.assertEqual(dama_const.DAMA_MASTER_RANGES['dama_tout_s'], (0.0, 10.0))

    def test_multi_ch(self):
        from ax25.ax25_ports import ax25Port_MultiCH_TNC, multi_ch_const
        self.assertIs(ax25Port_MultiCH_TNC.used_channels, multi_ch_const.used_channels)
        cfgs = {1: {'parm_kiss_channel': 0}, 4: {'parm_kiss_multi_ch': True, 'parm_kiss_multi_master': 1,
                                                 'parm_kiss_channel': 2}}
        self.assertEqual(multi_ch_const.used_channels(cfgs, 1), {0: 1, 2: 4})

    def test_tnc2emu(self):
        from ax25.ax25_ports.tnc_emu import commands, config, emu_const, setup, transport
        for name in ('LOCAL_BINDS', 'TCP_DEFAULT_PORT', 'norm_bind', 'parse_ser_format', 'pty_available'):
            self.assertIs(getattr(transport, name), getattr(emu_const, name), name)
        self.assertIs(commands.TF_DEFAULTS, emu_const.TF_DEFAULTS)
        self.assertIs(config.TF_DEFAULTS, emu_const.TF_DEFAULTS)
        self.assertIs(setup.pty_available, emu_const.pty_available)
        self.assertEqual(emu_const.parse_ser_format('7e2'), (7, 'E', 2))
        self.assertEqual(emu_const.norm_bind(' localhost '), '127.0.0.1')

    def test_settings_side_loads_no_transport(self):
        # config and setup (port settings, console, wizard) no longer load the transports (sockets, pty, serial)
        for mod in ('ax25.ax25_ports.tnc_emu.config', 'ax25.ax25_ports.tnc_emu.setup'):
            loaded = run(f'import {mod}\nprint(json.dumps(sorted(sys.modules)))')
            self.assertNotIn('ax25.ax25_ports.tnc_emu.transport', loaded, mod)


class TestNewModulesLoadNothing(unittest.TestCase):
    def test_no_popt_module_loaded(self):
        for mod in ('ax25.ax25_ports.port_group_const', 'ax25.ax25_ports.dama_const',
                    'ax25.ax25_ports.multi_ch_const', 'ax25.ax25_ports.tnc_emu.emu_const'):
            loaded = run(f'import {mod}\nprint(json.dumps(sorted(m for m in sys.modules '
                         f'if m.split(".")[0] in ("ax25", "cfg", "core", "UserDB", "fnc", "cli", "classes"))))')
            self.assertEqual(sorted(set(loaded) - {'ax25', 'ax25.ax25_ports', 'ax25.ax25_ports.tnc_emu', 'fnc',
                                                    'fnc.os_fnc', mod}), [], mod)


if __name__ == '__main__':
    unittest.main()
