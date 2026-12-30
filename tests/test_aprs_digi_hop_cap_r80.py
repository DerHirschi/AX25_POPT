"""
Digi hop limit (R80, user decision 29.12.; doc/protokolle/aprs_digi_hops.md) and IGate rate limit off-by-one.
The replay of a live capture showed WIDE7-6 repeated as WIDE7-5. Now digi_max_hops (1..7, default 2) caps the
total hops of WIDEn-N / TRACEn-N: used = n - N; repeated only if used < limit; afterwards at most limit - used - 1
hops are left, a total above the limit is written as the limit (WIDE7-7 -> WIDE2-1). WIDE1-1 fill-in unchanged.
IGate RF->IS: at most APRS_IGATE_RATE_LIMIT lines a minute (31 got through before). Calls MD<n>xxx, fakes only.
"""
import unittest
from unittest import mock

try:
    from aprs_fakes import CfgStore, FakeHandler, aprs_cfg_patch, digi_cfg, igate_cfg, make_aprs_main
except ImportError:
    from tests.aprs_fakes import CfgStore, FakeHandler, aprs_cfg_patch, digi_cfg, igate_cfg, make_aprs_main
from ax25aprs.aprs_constant import APRS_IGATE_RATE_LIMIT
from ax25aprs.aprs_digi import capped_hop, max_hops

ME = 'MD9DIG*'


class _Digi(unittest.TestCase):
    LIMIT = None

    def setUp(self):
        kw = {} if self.LIMIT is None else dict(digi_max_hops=self.LIMIT)
        self.store = CfgStore(digi=digi_cfg(digi_ports=['0'], **kw), igate=igate_cfg(igate_ports=[]))
        p = aprs_cfg_patch(self.store)
        p.__enter__()
        self.addCleanup(p.__exit__, None, None, None)
        self.main, _ = make_aprs_main(FakeHandler(stat_calls={0: ['MD9OWN']}))
        self.digi = self.main._digi

    def path(self, path):
        return self.digi._process_path({'path': list(path)})


class DefaultTwo(_Digi):
    def test_cases(self):
        cases = [
            (['WIDE1-1'], [ME]),                                  # fill-in, direct
            (['WIDE2-2'], [ME, 'WIDE2-1']),
            (['WIDE2-1'], [ME]),
            (['MD1AAA*', 'WIDE2-1'], ['MD1AAA*', ME]),
            (['WIDE3-3'], [ME, 'WIDE2-1']),                       # total 3 > 2: written as the limit
            (['WIDE7-7'], [ME, 'WIDE2-1']),
            (['MD1AAA*', 'WIDE7-6'], ['MD1AAA*', ME]),            # the replay case: 1 used, ours is the last
            (['MD1AAA*', 'MD2BBB*', 'WIDE7-5'], None),            # 2 used: no more
            (['MD1AAA*', 'WIDE3-2'], ['MD1AAA*', ME]),
            (['TRACE3-3'], [ME, 'TRACE2-1']),
        ]
        for path, want in cases:
            new, code = self.path(path)
            self.assertEqual(new, want, (path, code))
            if want is None:
                self.assertEqual(code, 'digi_hops_cap')

    def test_default_is_two(self):
        self.store.digi.pop('digi_max_hops', None)
        self.digi.reinit()
        self.assertEqual(self.path(['WIDE3-3'])[0], [ME, 'WIDE2-1'])


class LimitOne(_Digi):
    LIMIT = 1

    def test_one_hop(self):
        self.assertEqual(self.path(['WIDE2-2'])[0], [ME])
        self.assertEqual(self.path(['MD1AAA*', 'WIDE2-1']), (None, 'digi_hops_cap'))
        self.assertEqual(self.path(['WIDE1-1'])[0], [ME])


class LimitSeven(_Digi):
    LIMIT = 7

    def test_as_before(self):
        self.assertEqual(self.path(['MD1AAA*', 'WIDE7-6'])[0], ['MD1AAA*', ME, 'WIDE7-5'])
        self.assertEqual(self.path(['WIDE3-3'])[0], [ME, 'WIDE3-2'])

    def test_reinit_takes_a_new_limit(self):
        self.store.digi['digi_max_hops'] = 2
        self.digi.reinit()
        self.assertEqual(self.path(['WIDE3-3'])[0], [ME, 'WIDE2-1'])


class Helpers(unittest.TestCase):
    def test_max_hops_bounds(self):
        self.assertEqual([max_hops(v) for v in (0, 1, 2, 7, 9, 'x', None, '3')], [1, 1, 2, 7, 7, 2, 2, 3])

    def test_capped_hop(self):
        self.assertEqual(capped_hop('WIDE2', 2, 2), ('WIDE2-1', None))
        self.assertEqual(capped_hop('WIDE5', 3, 2), (None, 'digi_hops_cap'))
        self.assertEqual(capped_hop('WIDE', 3, 2), ('WIDE-1', None))
        self.assertEqual(capped_hop('WIDE4', 4, 3), ('WIDE3-2', None))


class IgateRate(unittest.TestCase):
    def test_exactly_the_limit_a_minute(self):
        store = CfgStore(igate=igate_cfg(igate_ports=[0]))
        with aprs_cfg_patch(store):
            main, _ = make_aprs_main(FakeHandler())
            gate = main._i_gate
            with mock.patch('ax25aprs.aprs_igate.time.time', return_value=1000.0):
                allowed = sum(1 for _ in range(APRS_IGATE_RATE_LIMIT + 5) if gate._allow_tx())
            self.assertEqual(allowed, APRS_IGATE_RATE_LIMIT)
            with mock.patch('ax25aprs.aprs_igate.time.time', return_value=1060.0):
                self.assertTrue(gate._allow_tx())


class Settings(unittest.TestCase):
    def test_default_config_has_the_limit(self):
        from cfg.default_config import getNew_APRS_DIGI_cfg
        self.assertEqual(getNew_APRS_DIGI_cfg()['digi_max_hops'], 2)

    def test_settings_tab_saves_the_limit(self):
        from gui.aprs.guiAPRS_Settings import guiAPRS_Settings_Digi as mod
        tab = mod.APRSdigiSettings.__new__(mod.APRSdigiSettings)
        var = lambda v: mock.Mock(get=lambda: v)    # noqa: E731
        tab._digi_active_var = tab._digi_fillin_var = tab._digi_trace_active_var = var(True)
        tab._digi_trace_all_var = var(False)
        tab._digi_dup_time_var = var(30)
        tab._digi_max_hops_var = var(9)
        tab._digi_port_vars = {'0': var(True)}
        tab._root_win = mock.Mock()
        tab._digi_cfg = {}                          # the stored area (GCV-8: only a change is handed over)
        self.assertTrue(tab.save_config())
        area, cfg = tab._root_win.set_area_cfg.call_args[0]
        self.assertEqual((area, cfg['digi_max_hops']), ('aprs_digi', 7))

    def test_texts(self):
        from cfg.string_tab import STR_TABLE
        self.assertEqual(len(STR_TABLE['digi_max_hops']), len(STR_TABLE['digi_dup_time']))


if __name__ == '__main__':
    unittest.main()
