import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""GUI-27: DX alarm settings in the MH window - port check boxes use the real port ids, typed values
count, the 'no port' hint, the activate switch works like the side frame switch."""
import unittest
from unittest import mock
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


class TestUnits(unittest.TestCase):
    """GUI-27: distance column and distance setting follow cfg/units.py; stored values stay km."""
    def test_display_distance(self):
        self.assertEqual(dm.display_distance(412, 'metric'), '412')
        self.assertEqual(dm.display_distance(412, 'imperial'), '256')
        self.assertEqual(dm.display_distance('n/a', 'imperial'), 'n/a')
        self.assertEqual(dm.display_distance(0, 'metric'), 'n/a')      # <= 0: unknown (DEV-Statistik)
        self.assertEqual(dm.display_distance(-1, 'imperial'), 'n/a')

    def test_alarm_row_unit(self):
        row = dm.alarm_row({'call_str': 'MD1TES', 'dist': 100}, None, lambda k: k, lambda t: '', 'imperial')
        self.assertEqual(row[5], '62')

    def test_distance_setting_km(self):
        self.assertEqual(dm.distance_setting_km('120', 50, 'metric'), 120)
        self.assertEqual(dm.distance_setting_km('100', 50, 'imperial'), 161)
        self.assertIsNone(dm.distance_setting_km('31', 50, 'imperial'))      # shown value: no km -> mi -> km drift
        self.assertIsNone(dm.distance_setting_km('', 50, 'imperial'))
        self.assertEqual(dm.distance_setting_km('0', 50, 'imperial'), 0)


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
        fake._apply_alarm_cfg = lambda cfg: MHWin._apply_alarm_cfg(fake, cfg)
        fake._alarm_loaded = lambda: MHWin._alarm_loaded(fake)     # GUI-2-155: an MHList without facade - loaded
        fake._get_vars = lambda: fake.reloaded.append(True)
        fake.reloaded = []
        return fake, mh

    def test_uses_set_alarm_cfg_and_reloads_on_reject(self):
        fake, mh = self.make()
        calls = []
        mh.set_alarm_cfg = lambda cfg: calls.append(cfg) or cfg.get('parm_lastseen_alarm', 0) < 100
        fake._alarm_seenSince_var.set('7')
        MHWin._set_alarm_last_seen(fake, None)
        self.assertEqual(calls, [{'parm_lastseen_alarm': 7}])
        self.assertEqual(fake.reloaded, [])
        fake._alarm_seenSince_var.set('200')                   # core rejects -> field shows stored value
        MHWin._set_alarm_last_seen(fake, None)
        self.assertEqual(fake.reloaded, [True])
        fake._alarm_ports[5].set(True)
        MHWin._set_alarm_ports(fake)
        self.assertEqual(calls[-1], {'parm_alarm_ports': [5]})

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

    def test_auto_reset_and_direct_only(self):
        """STATISTIK-9 (A5/A6): through set_alarm_cfg; a core without the keys gets nothing."""
        fake, mh = self.make()
        fake._alarm_autoReset_var = _Var('30')
        fake._alarm_directOnly_var = _Var(False)
        fake._has_alarm_keys = lambda: MHWin._has_alarm_keys(fake)
        MHWin._set_alarm_auto_reset(fake, None)          # old core: no keys, nothing written
        MHWin._set_alarm_direct_only(fake, None)
        self.assertFalse(hasattr(mh, 'parm_alarm_auto_reset_min'))
        calls = []
        mh.parm_alarm_auto_reset_min, mh.parm_distance_direct_only = 10, True
        mh.set_alarm_cfg = lambda cfg: calls.append(cfg) or True
        MHWin._set_alarm_auto_reset(fake, None)
        MHWin._set_alarm_direct_only(fake, None)
        self.assertEqual(calls, [{'parm_alarm_auto_reset_min': 30}, {'parm_distance_direct_only': False}])

    def test_typed_values(self):
        fake, mh = self.make()
        fake._alarm_distance_var.set('120')
        with mock.patch.object(dm, 'to_display_distance', lambda km, cfg=None: km), \
                mock.patch.object(dm, 'from_display_distance', lambda v, cfg=None: v):
            MHWin._set_alarm_distance(fake, None)      # as from <KeyRelease> (metric)
        self.assertEqual(mh.parm_distance_alarm, 120)
        fake._alarm_distance_var.set('12x')            # while typing: unchanged
        MHWin._set_alarm_distance(fake, None)
        self.assertEqual(mh.parm_distance_alarm, 120)
        fake._alarm_seenSince_var.set('999')
        MHWin._set_alarm_last_seen(fake, None)
        self.assertEqual(mh.parm_lastseen_alarm, 365)


class TestLiveUpdate(unittest.TestCase):
    """GUI-27: the DX tab refreshes every 2 s, but rebuilds the table only when the history changed -
    also when the bounded history is full (same count, new newest entry)."""
    def test_rebuild_only_on_change(self):
        his = {'k1': {'call_str': 'MD1TES', 'port_id': 1}, 'k2': {'call_str': 'MD2XYZ', 'port_id': 1}}
        mh = SimpleNamespace(get_dx_alarm_perma_his=lambda: dict(his), mh_get_data_fm_call=lambda c, p: None,
                             get_sort_mh_entry=lambda: {})      # Fern-S2: rows from one mh.list read
        built = []
        fake = SimpleNamespace(get_mh=lambda: mh, _port_filter_var=_Var(''), _old_alarm_his_len=None,
                               _alarm_tree_data=[], _getTabStr=lambda k: k)
        fake._format_alarm_tree_data = lambda force: MHWin._format_alarm_tree_data(fake, force)
        fake._update_alarm_tree = lambda: built.append([r[0][0] for r in fake._alarm_tree_data])
        MHWin._update_dx_his(fake)
        MHWin._update_dx_his(fake)                                 # unchanged: no rebuild
        self.assertEqual(built, [['MD2XYZ', 'MD1TES']])
        del his['k1']
        his['k3'] = {'call_str': 'TEST01', 'port_id': 2}          # full history: same count, new entry
        MHWin._update_dx_his(fake)
        self.assertEqual(built[-1], ['TEST01', 'MD2XYZ'])
        MHWin._update_dx_his(fake, force_update=True)
        self.assertEqual(len(built), 3)

if __name__ == '__main__':
    unittest.main()
