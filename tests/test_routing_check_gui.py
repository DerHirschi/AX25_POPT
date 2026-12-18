"""Tk-free parts of the tab 'Route check' (gui/routing/check_model.py): the probation state
of the core, state texts with lock end / probation / verification, collecting the limits."""
import time
import unittest

from core.routing.config import CHECK_LIMITS, CHECK_SWITCHES
from gui.routing import check_model as cm
from gui.routing.topology import CHECK_EDGE


def get(key):
    texts = {'rt_check_dead_until': 'blocked until {time}', 'rt_check_probation_until': 'prob x{factor} {time}',
             'rt_check_suspect_verify': 'verify {time}'}
    return texts.get(key, key)


NOW = time.mktime((2026, 12, 18, 14, 0, 0, 0, 0, -1))


def pair(**kw):
    base = dict(dest='DEST', nbr='NBR', state='ok', blocked=False, level=0, factor=0, probes=0, until=0.0,
                step_since=0.0, step_until=0.0, events=[])
    base.update(kw)
    return base


class TestCheckModel(unittest.TestCase):
    def test_probation_is_shown_without_error(self):
        p = pair(state='probation', factor=4, step_until=NOW + 600)
        self.assertEqual(cm.state_tag(p), 'probation')
        check = dict(cfg=dict(probation_step=10))
        # x4 step ends 14:10, then the x2 step: probation over at 14:20
        self.assertEqual(cm.state_text(get, p, check, now=NOW), 'prob x4 14:20')
        self.assertEqual(cm.state_text(get, pair(state='probation', factor=2), {}, now=NOW), 'rt_check_probation')
        self.assertEqual(CHECK_EDGE['probation'], 'probation')

    def test_unknown_state_does_not_crash(self):
        self.assertEqual(cm.state_tag(pair(state='future')), 'wait')
        self.assertEqual(cm.state_text(get, pair(state='future')), 'future')

    def test_dead_texts(self):
        self.assertEqual(cm.state_text(get, pair(state='dead')), 'rt_check_dead_ignored')
        self.assertEqual(cm.until_of(pair(state='dead', until=NOW + 60), {}), 0.0)    # ignored: no lock
        self.assertEqual(cm.state_text(get, pair(state='dead', blocked=True, until=NOW + 3600), now=NOW),
                         'blocked until 15:00')
        self.assertEqual(cm.state_text(get, pair(state='dead', blocked=True, until=NOW + 3600, level=2), now=NOW),
                         'blocked until 15:00 (4×)')
        self.assertEqual(cm.state_text(get, pair(state='dead', blocked=True)), 'rt_check_dead_blocked')
        # another day: with the date
        self.assertEqual(cm.fmt_until(NOW + 86400, NOW), '19.12. 14:00')

    def test_suspect_with_verification(self):
        check = dict(verify=[dict(dest='DEST', nbr='NBR', due=NOW + 300)])
        self.assertEqual(cm.state_text(get, pair(state='suspect'), check, now=NOW), 'verify 14:05')
        self.assertEqual(cm.until_of(pair(state='suspect'), check), NOW + 300)
        self.assertEqual(cm.state_text(get, pair(state='suspect'), {}, now=NOW), 'rt_check_suspect')

    def test_manual_wins(self):
        p = pair(state='dead', blocked=True, until=NOW, manual=True)
        self.assertEqual((cm.state_text(get, p), cm.state_tag(p), cm.until_of(p, {})),
                         ('rt_check_manual', 'static', 0.0))

    def test_probation_end(self):
        self.assertEqual(cm.probation_end(pair(factor=16, step_until=1000.0), 10), 1000.0 + 3 * 600)
        self.assertEqual(cm.probation_end(pair(factor=2, step_until=1000.0), 10), 1000.0)
        self.assertEqual(cm.probation_end(pair(factor=4), 10), 0.0)

    def test_collect_new_limits(self):
        numbers, bad = cm.collect_limits(dict(probation_factor='8', probation_step=' 5 ', backoff_max='2880'),
                                         cm.LOCK_LIMITS)
        self.assertEqual((numbers, bad), (dict(probation_factor=8, probation_step=5, backoff_max=2880), ''))
        self.assertEqual(cm.collect_limits(dict(probation_factor='17'), ['probation_factor']), ({}, 'probation_factor'))
        self.assertEqual(cm.collect_limits(dict(backoff_max='x'), ['backoff_max']), ({}, 'backoff_max'))

    def test_widgets_cover_the_core_keys(self):
        self.assertEqual(set(cm.LIMITS) | set(cm.LOCK_LIMITS), set(CHECK_LIMITS))
        self.assertEqual(set(cm.SWITCHES) | set(cm.LOCK_SWITCHES), set(CHECK_SWITCHES))

    def test_texts_exist_in_every_language(self):
        from cfg.string_tab_routing import STR_TABLE_ROUTING as tab
        keys = ['rt_col_until', 'rt_check_lock', 'rt_check_lock_hint', 'rt_check_probation', 'rt_check_help',
                'rt_check_probation_until', 'rt_check_dead_until', 'rt_check_suspect_verify',
                'rt_check_detail_lock', 'rt_st_check_probation', 'rt_check_tip_effect']
        keys += [f'rt_check_sw_{k}' for k in cm.LOCK_SWITCHES] + [f'rt_check_tip_{k}' for k in cm.LOCK_SWITCHES]
        keys += [f'rt_check_lim_{k}' for k in cm.LOCK_LIMITS] + [f'rt_check_tip_{k}' for k in cm.LOCK_LIMITS]
        for key in keys:
            self.assertEqual(len(tab[key]), 11, key)


class TestCheckSave(unittest.TestCase):
    def test_new_keys_are_stored(self):
        from unittest.mock import MagicMock
        from core.routing.admin import RoutingAdmin
        from tests.test_routing_config_check import draft, FakeCfg
        eng = MagicMock()
        eng.popt = None
        cfg = FakeCfg(draft())
        admin = RoutingAdmin(eng)
        admin._cfg = lambda: cfg
        numbers, _bad = cm.collect_limits(dict(probation_factor='2', probation_step='30', backoff_max='600'),
                                          cm.LOCK_LIMITS)
        admin.check_set(verify=False, backoff=False, **numbers)
        stored = cfg.routing['check']
        self.assertEqual((stored['verify'], stored['backoff'], stored['probation_factor'],
                          stored['probation_step'], stored['backoff_max']), (False, False, 2, 30, 600))


if __name__ == '__main__':
    unittest.main()
