"""R62 (DEV-TNC, KOORDINATION>TNC-32): host mode codes and tap directions in tnc_emu.host_const, the AXIP dupe
default in axip_dupe_const. The old modules keep every name as the same object. The TNC terminal window imports
hostmode (block codec): importing it creates no port, no thread and no POPT_CFG.
"""
import unittest

from tests.test_ax25_ports_lazy_r59 import run

CODES = ('C_OK', 'C_MSG', 'C_ERR', 'C_STATUS', 'C_MON_HEAD', 'C_MON_HEAD_INFO', 'C_MON_INFO', 'C_CONN_INFO')
POPT_PACKAGES = ("ax25", "cfg", "core", "UserDB", "fnc", "cli", "classes", "bbs", "gui")
INIT_LOADS = ['ax25', 'ax25.ax25_ports', 'ax25.ax25_ports.tnc_emu', 'fnc', 'fnc.os_fnc']    # package __init__


def _import_state(mod):
    """ PoPT modules and threads after importing mod in a fresh interpreter """
    return run(f'import threading\nimport {mod}\nprint(json.dumps(dict(mods=sorted(m for m in sys.modules '
               f'if m.split(".")[0] in {POPT_PACKAGES!r}), threads=threading.active_count())))')


class TestSameObjects(unittest.TestCase):
    def test_host_codes_and_directions(self):
        from ax25.ax25_ports.tnc_emu import host_const, hostmode, hosttap
        for name in CODES:
            self.assertIs(getattr(hostmode, name), getattr(host_const, name), name)
        self.assertEqual([getattr(host_const, n) for n in CODES], list(range(8)))
        self.assertIs(hosttap.IN, host_const.IN)
        self.assertIs(hosttap.OUT, host_const.OUT)
        self.assertEqual((host_const.IN, host_const.OUT), ('in', 'out'))

    def test_axip_dupe_default(self):
        from ax25.ax25_ports import axip_dupe, axip_dupe_const
        self.assertIs(axip_dupe.AXIP_I_DUPE_DEFAULT_S, axip_dupe_const.AXIP_I_DUPE_DEFAULT_S)


class TestImportCreatesNothing(unittest.TestCase):
    def test_const_modules(self):
        for mod, own in (('ax25.ax25_ports.tnc_emu.host_const', ['ax25.ax25_ports.tnc_emu.host_const']),
                         ('ax25.ax25_ports.axip_dupe_const', ['ax25.ax25_ports.axip_dupe_const'])):
            state = _import_state(mod)
            self.assertEqual(sorted(set(state['mods']) - set(INIT_LOADS)), own, mod)
            self.assertEqual(state['threads'], 1, mod)

    def test_hostmode_codec(self):
        state = _import_state('ax25.ax25_ports.tnc_emu.hostmode')
        self.assertEqual(sorted(set(state['mods']) - set(INIT_LOADS)),
                         ['ax25.ax25_ports.tnc_emu.host_const', 'ax25.ax25_ports.tnc_emu.hostmode',
                          'ax25.ax25_ports.tnc_emu.tf_text'])
        self.assertEqual(state['threads'], 1)                       # no thread
        self.assertFalse([m for m in state['mods'] if m.startswith(('cfg.', 'core'))])   # no POPT_CFG, no port

    def test_host_trace_without_tap(self):
        state = _import_state('gui.tnc_term.host_trace')
        self.assertNotIn('ax25.ax25_ports.tnc_emu.hosttap', state['mods'])
        self.assertEqual(state['threads'], 1)


if __name__ == '__main__':
    unittest.main()
