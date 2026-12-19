import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""GUI-27: DX alarm settings in the MH window - port check boxes use the real port ids, typed values
count, the 'no port' hint, the activate switch works like the side frame switch."""
import unittest
from types import SimpleNamespace

from gui.guiMH import dx_alarm_model as dm
from gui.guiMH.guiMH import MHWin


class _Var:
    def __init__(self, value=None):
        self.value = value

    def get(self):
        return self.value

    def set(self, value):
        self.value = value


class TestModel(unittest.TestCase):
    def test_parse_int_field(self):
        self.assertEqual(dm.parse_int_field('12', 0, 365), 12)
        self.assertEqual(dm.parse_int_field(' 400 ', 0, 365), 365)
        self.assertEqual(dm.parse_int_field('-3', 0, 365), 0)
        self.assertIsNone(dm.parse_int_field('', 0, 365))
        self.assertIsNone(dm.parse_int_field('1a', 0, 365))

    def test_alarm_ports_real_ids(self):
        self.assertEqual(dm.alarm_ports({0: False, 2: True, 5: True}), [2, 5])
        self.assertEqual(dm.alarm_ports({}), [])


class TestMHSettings(unittest.TestCase):
    def make(self, ports=(0, 2, 5), alarm_ports=()):
        mh = SimpleNamespace(parm_alarm_ports=list(alarm_ports), parm_distance_alarm=50, parm_lastseen_alarm=1,
                             parm_new_call_alarm=False)
        hint = SimpleNamespace(text=None)
        hint.configure = lambda text: setattr(hint, 'text', text)
        fake = SimpleNamespace(_alarm_ports={p: _Var(False) for p in ports}, get_mh=lambda: mh,
                               _no_port_hint=hint, _getTabStr=lambda k: k,
                               _alarm_distance_var=_Var('50'), _alarm_seenSince_var=_Var('1'))
        fake._show_port_hint = lambda: MHWin._show_port_hint(fake)
        return fake, mh

    def test_checkbox_sets_real_port_id(self):
        fake, mh = self.make()
        fake._alarm_ports[2].set(True)                 # second box = port 2 (was stored as port 1)
        MHWin._set_alarm_ports(fake)
        self.assertEqual(mh.parm_alarm_ports, [2])
        self.assertEqual(fake._no_port_hint.text, '')
        fake._alarm_ports[2].set(False)
        MHWin._set_alarm_ports(fake)
        self.assertEqual(mh.parm_alarm_ports, [])
        self.assertEqual(fake._no_port_hint.text, 'dxa_no_port')

    def test_typed_values(self):
        fake, mh = self.make()
        fake._alarm_distance_var.set('120')
        MHWin._set_alarm_distance(fake, None)          # as from <KeyRelease>
        self.assertEqual(mh.parm_distance_alarm, 120)
        fake._alarm_distance_var.set('12x')            # while typing: unchanged
        MHWin._set_alarm_distance(fake, None)
        self.assertEqual(mh.parm_distance_alarm, 120)
        fake._alarm_seenSince_var.set('999')
        MHWin._set_alarm_last_seen(fake, None)
        self.assertEqual(mh.parm_lastseen_alarm, 365)


if __name__ == '__main__':
    unittest.main()
