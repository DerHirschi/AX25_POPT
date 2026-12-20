import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""G4: Tk-free monitor filter model (calls with wildcards/SSID, frame types, PID, show/hide, JSON)."""
import json
import unittest

from gui.guiMain.mon_filter_model import (MonitorFilter, default_config, normalize, parse_patterns, clean_pid,
                                          clean_pattern, normalize_ports_off)


def frame(fm='MD1TES', to='TEST01', via=(), ctl='I', pid='0xf0'):
    has_pid = ctl in ('I', 'UI')
    return {'from_call_str': fm, 'to_call_str': to, 'via_calls_str': list(via), 'ctl_flag': ctl,
            'ctl_pid': has_pid, 'pid_hex': pid if has_pid else '0x0', 'port': 0}


def flt(**parts):
    cfg = {'enabled': True}
    cfg.update(parts)
    return MonitorFilter(cfg)


class TestNormalize(unittest.TestCase):
    def test_default_is_off_and_json(self):
        f = MonitorFilter()
        self.assertFalse(f.active)
        self.assertTrue(f.match(frame()))
        self.assertEqual(json.loads(json.dumps(f.to_config())), default_config())

    def test_broken_values(self):
        for bad in (None, [], 'x', 5, {'calls': 'x', 'ctl': [], 'pid': None, 'enabled': 'yes'}):
            cfg = normalize(bad)
            self.assertEqual(set(cfg), set(default_config()))
        cfg = normalize({'calls': {'mode': 'weird', 'patterns': ['md1*', '', 'x y', '###', 'MD1*'],
                                   'fields': ['via', 'nope']},
                         'ctl': {'mode': 'hide', 'types': ['rr', 'ZZ', 'S']},
                         'pid': {'mode': 'show', 'pids': ['F0', '0xCF', 300, 'zz', True]}})
        self.assertEqual(cfg['calls'], {'mode': 'off', 'patterns': ['MD1*', 'XY'], 'fields': ['via']})
        self.assertEqual(cfg['ctl'], {'mode': 'hide', 'types': ['S', 'RR']})
        self.assertEqual(cfg['pid'], {'mode': 'show', 'pids': ['0xf0', '0xcf']})

    def test_roundtrip(self):
        cfg = normalize({'enabled': True, 'calls': {'mode': 'show', 'patterns': ['MD1*']}})
        self.assertEqual(normalize(json.loads(json.dumps(cfg))), cfg)

    def test_helpers(self):
        self.assertEqual(parse_patterns('md1*, TEST01-5 ;  x,,'), ['MD1*', 'TEST01-5', 'X'])
        self.assertEqual(clean_pattern('ab-123'), '')
        self.assertEqual(clean_pid(240), '0xf0')
        self.assertEqual(clean_pid('cf'), '0xcf')
        self.assertEqual(clean_pid(''), '')
        self.assertEqual(normalize_ports_off([2, '1', 'x', 2]), [1, 2])
        self.assertEqual(normalize_ports_off([1, 5], known_ports=[0, 1]), [1])
        self.assertEqual(normalize_ports_off(None), [])
        # CONFIG>GUI-7: int port ids, only 0..MAX_PORTS-1
        from cfg.constant import MAX_PORTS
        self.assertEqual(normalize_ports_off([-1, 0, MAX_PORTS - 1, MAX_PORTS, 99, True, 2.5, 3.0, '4']),
                         [0, 3, 4, MAX_PORTS - 1])

    def test_enabled_without_rules_is_inactive(self):
        self.assertFalse(flt().active)
        self.assertFalse(flt(calls={'mode': 'show', 'patterns': []}).active)
        self.assertFalse(MonitorFilter({'enabled': False, 'calls': {'mode': 'show', 'patterns': ['X']}}).active)


class TestCalls(unittest.TestCase):
    def test_ssid_optional(self):
        f = flt(calls={'mode': 'show', 'patterns': ['MD1TES']})
        self.assertTrue(f.match(frame(fm='MD1TES')))
        self.assertTrue(f.match(frame(fm='MD1TES-7')))
        self.assertTrue(f.match(frame(fm='md1tes-7')))
        self.assertFalse(f.match(frame(fm='MD1TESX', to='TEST02')))

    def test_ssid_exact(self):
        f = flt(calls={'mode': 'show', 'patterns': ['MD1TES-7']})
        self.assertTrue(f.match(frame(fm='MD1TES-7')))
        self.assertFalse(f.match(frame(fm='MD1TES', to='TEST02')))
        self.assertFalse(f.match(frame(fm='MD1TES-17', to='TEST02')))

    def test_wildcards(self):
        f = flt(calls={'mode': 'show', 'patterns': ['MD?T*']})
        self.assertTrue(f.match(frame(fm='MD1TES-3')))
        self.assertFalse(f.match(frame(fm='DB0ABC', to='TEST02')))

    def test_fields_and_via(self):
        f = flt(calls={'mode': 'show', 'patterns': ['DIGI1'], 'fields': ['via']})
        self.assertTrue(f.match(frame(via=['DIGI2', 'DIGI1'])))
        self.assertFalse(f.match(frame(fm='DIGI1')))                # from not selected
        f = flt(calls={'mode': 'show', 'patterns': ['TEST01'], 'fields': ['from']})
        self.assertFalse(f.match(frame(to='TEST01')))

    def test_hide(self):
        f = flt(calls={'mode': 'hide', 'patterns': ['MD1*']})
        self.assertFalse(f.match(frame(fm='MD1TES')))
        self.assertTrue(f.match(frame(fm='DB0ABC', to='TEST02')))


class TestCtlAndPid(unittest.TestCase):
    def test_types_and_groups(self):
        f = flt(ctl={'mode': 'show', 'types': ['I', 'UI']})
        self.assertTrue(f.match(frame(ctl='I')))
        self.assertTrue(f.match(frame(ctl='UI')))
        self.assertFalse(f.match(frame(ctl='RR')))
        f = flt(ctl={'mode': 'hide', 'types': ['S']})
        self.assertFalse(f.match(frame(ctl='RNR')))
        self.assertTrue(f.match(frame(ctl='SABM')))
        f = flt(ctl={'mode': 'show', 'types': ['U']})
        self.assertTrue(f.match(frame(ctl='DISC')))
        self.assertFalse(f.match(frame(ctl='UI')))                  # UI is its own type

    def test_pid_only_for_frames_with_pid(self):
        f = flt(pid={'mode': 'show', 'pids': ['0xcf']})
        self.assertTrue(f.match(frame(ctl='I', pid='0xcf')))
        self.assertFalse(f.match(frame(ctl='I', pid='0xf0')))
        self.assertTrue(f.match(frame(ctl='RR')))                   # no PID: not affected
        f = flt(pid={'mode': 'hide', 'pids': ['0xf0']})
        self.assertFalse(f.match(frame(ctl='UI', pid='0xf0')))

    def test_all_parts_must_pass(self):
        f = flt(calls={'mode': 'show', 'patterns': ['MD1*']}, ctl={'mode': 'hide', 'types': ['S']},
                pid={'mode': 'show', 'pids': ['0xf0']})
        self.assertTrue(f.match(frame(fm='MD1TES', ctl='I', pid='0xf0')))
        self.assertFalse(f.match(frame(fm='MD1TES', ctl='RR')))
        self.assertFalse(f.match(frame(fm='MD1TES', ctl='I', pid='0xcf')))
        self.assertFalse(f.match(frame(fm='DB0ABC', to='TEST02', ctl='I')))
        frames = [frame(fm='MD1TES'), frame(fm='DB0ABC', to='TEST02'), frame(fm='MD1TES', ctl='RR')]
        self.assertEqual(len(f.filter(frames)), 1)

    def test_summary(self):
        s = flt(pid={'mode': 'show', 'pids': ['0xcf', '0x42']}).summary()
        self.assertTrue(s['active'])
        self.assertEqual(s['pid'], ('show', ['NET/ROM', '0x42']))



class TestQuickBar(unittest.TestCase):
    """GUI-71: rules of the quick filter bar above the monitor."""

    def test_calls_show_and_hide(self):
        from gui.guiMain.mon_filter_model import quick_config, quick_calls_text
        cfg = quick_config({}, calls_text='md1*, test01  ,###')
        self.assertTrue(cfg['enabled'])
        self.assertEqual(cfg['calls'], {'mode': 'show', 'patterns': ['MD1*', 'TEST01'], 'fields': ['from', 'to', 'via']})
        self.assertEqual(quick_calls_text(cfg), 'MD1*, TEST01')
        cfg = quick_config(cfg, calls_text='-md1*')
        self.assertEqual(cfg['calls']['mode'], 'hide')
        self.assertEqual(quick_calls_text(cfg), '-MD1*')
        flt = MonitorFilter(cfg)
        self.assertFalse(flt.match({'from_call_str': 'MD1TES-7', 'to_call_str': 'TEST01', 'ctl_flag': 'I'}))
        self.assertTrue(flt.match({'from_call_str': 'MD2XYZ', 'to_call_str': 'TEST01', 'ctl_flag': 'I'}))

    def test_presets_round_trip(self):
        from gui.guiMain.mon_filter_model import QUICK_ORDER, quick_config, quick_preset
        for name in QUICK_ORDER:
            cfg = quick_config({}, preset=name)
            self.assertEqual(quick_preset(cfg), name)
            self.assertEqual(cfg['enabled'], name != 'all')
        ui = MonitorFilter(quick_config({}, preset='no_su'))
        self.assertTrue(ui.match({'ctl_flag': 'UI'}))
        self.assertTrue(ui.match({'ctl_flag': 'I'}))
        self.assertFalse(ui.match({'ctl_flag': 'RR'}))
        self.assertFalse(ui.match({'ctl_flag': 'SABM'}))

    def test_dialog_choice_is_custom_and_kept(self):
        from gui.guiMain.mon_filter_model import QUICK_CUSTOM, quick_config, quick_preset
        cfg = {'enabled': True, 'ctl': {'mode': 'show', 'types': ['RR', 'REJ']},
               'calls': {'mode': 'show', 'patterns': ['MD1*'], 'fields': ['from']},
               'pid': {'mode': 'hide', 'pids': ['0xcf']}}
        self.assertEqual(quick_preset(cfg), QUICK_CUSTOM)
        out = quick_config(cfg, calls_text='TEST01', preset=QUICK_CUSTOM)
        self.assertEqual(out['ctl'], {'mode': 'show', 'types': ['RR', 'REJ']})    # kept
        self.assertEqual(out['calls']['fields'], ['from'])                        # dialog's fields kept
        self.assertEqual(out['pid'], {'mode': 'hide', 'pids': ['0xcf']})

    def test_nothing_left_switches_off(self):
        from gui.guiMain.mon_filter_model import quick_config
        cfg = quick_config({}, calls_text='MD1*', preset='ui')
        self.assertTrue(cfg['enabled'])
        self.assertFalse(quick_config(cfg, calls_text='', preset='all')['enabled'])
        self.assertTrue(quick_config(cfg, calls_text='')['enabled'])        # UI preset still filters
        kept = quick_config(dict(cfg, enabled=False))                       # no input: no change
        self.assertFalse(kept['enabled'])


if __name__ == '__main__':
    unittest.main()
