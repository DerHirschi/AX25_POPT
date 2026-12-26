""" R63 (KOORDINATION>PRP): monitor_frame_inp, cli_monitor_frame_inp and aprs_dec take the distances and the PACSAT
line from the caller instead of loading USER_DB / POPT_CFG / the FT config. The output stays byte for byte what
ece799b1e gave (tests/mon_identity_golden.json, frames and patches in tests/mon_identity_cases.py); since R69 the main
monitor's APRS block has a SYMBOL line (user wish: the symbol image sits there, mon/aprs_pos/full):

    core path   dist_fn=USER_DB.get_distance, pacsat_fn=pacsat_text, own_loc from POPT_CFG
    window path the core puts 'dist' / 'pb' into the monitor entry (streams) and the dual port side; the window
                renders with the own locator of its config mirror and never touches USER_DB or the FT config """
import cli  # noqa: F401  (import order: avoids circular imports)
import json
import os
import unittest
from unittest import mock

from tests import mon_identity_cases as C
from ax25.ax25_util import ax25monitor as M
from ax25aprs import aprs_dec as A
from core.ui_port import dualport, streams
from ax25.ax25_ft.pacsat.pb_rx import monitor_text

GOLDEN = json.load(open(os.path.join(os.path.dirname(__file__), 'mon_identity_golden.json'), encoding='utf-8'))


def _core_db():
    """ USER_DB and the FT config as the core sees them (fake distances, PACSAT monitor on) """
    from UserDB.UserDBmain import USER_DB
    return (mock.patch.object(USER_DB, 'get_distance', side_effect=C.fake_distance),
            mock.patch('ax25.ax25_ft.ft_rx_guard.load_ft_cfg', return_value=C.ft_cfg_on()))


def _no_source():
    """ the window side: any read of USER_DB or the FT config fails the test """
    from UserDB.UserDBmain import USER_DB
    boom = AssertionError('the window must not load data')
    return (mock.patch.object(USER_DB, 'get_distance', side_effect=boom),
            mock.patch('ax25.ax25_ft.ft_rx_guard.load_ft_cfg', side_effect=boom))


class _Patched(unittest.TestCase):
    def patch(self, patches):
        for p in patches:
            p.start()
            self.addCleanup(p.stop)


class TestGoldenFrames(unittest.TestCase):
    def test_the_frames_are_the_golden_ones(self):
        self.assertEqual({k: v.hex() for k, v in C.raw_frames().items()}, GOLDEN['raw'])


class TestCorePath(_Patched):
    def setUp(self):
        self.patch(_core_db())
        from UserDB.UserDBmain import USER_DB
        self.dist = USER_DB.get_distance

    def test_monitor_frame_inp(self):
        for name, raw in C.raw_frames().items():
            for cname, cfg in C.CONFS.items():
                with self.subTest(f'{name}/{cname}'):
                    out = M.monitor_frame_inp(C.frame_conf(raw), dict(cfg, port_name='P1', own_loc=C.OWN_LOC),
                                              dist_fn=self.dist, pacsat_fn=monitor_text)
                    self.assertEqual(out, GOLDEN['mon'][f'{name}/{cname}'])

    def test_cli_monitor_frame_inp(self):
        for name, raw in C.raw_frames().items():
            with self.subTest(name):
                out = M.cli_monitor_frame_inp(C.frame_conf(raw), dict(port_name='RX:1', distance=True,
                                                                      decoding='Auto'),
                                              dist_fn=self.dist, pacsat_fn=monitor_text)
                self.assertEqual(out, GOLDEN['cli'][name])

    def test_aprs_mon(self):
        for name in GOLDEN['aprs_mon']:
            with self.subTest(name):
                pack = A.parse_aprs_fm_ax25frame(C.frame_conf(C.raw_frames()[name]))
                pack['rx_time'] = C.RX_TIME
                self.assertEqual(A.format_aprs_f_aprs_mon(pack, C.OWN_LOC, dist_fn=self.dist),
                                 GOLDEN['aprs_mon'][name])

    def test_prp_facade_renders_with_the_core_data(self):
        """ prp.mon_text: the core caller hands in USER_DB, the own locator and the PACSAT line """
        from prp import prp_ui_port_admin as P
        from cfg.popt_config import POPT_CFG
        cfg = dict(C.CONFS['full'])
        with mock.patch.object(POPT_CFG, 'get_guiCFG_locator', return_value=C.OWN_LOC):
            for name in ('aprs_pos', 'i_text', 'pacsat'):
                conf = dict(C.frame_conf(C.raw_frames()[name]), port=1)
                with self.subTest(name):
                    self.assertEqual(P._mon_render(conf, cfg).replace('P:1 ', 'P1 ', 1),
                                     GOLDEN['mon'][f'{name}/full'][:P.MON_TEXT_MAX])


class TestWindowPath(_Patched):
    def _entries(self):
        """ core side: the monitor entries of the stream and the dual port sides (USER_DB, FT config there) """
        self.patch(_core_db())
        st = streams.Streams()
        st.mon_on = True
        sides = {}
        for name, raw in C.raw_frames().items():
            conf = dict(C.frame_conf(raw), port=1, tx=False, ax25_raw=raw)
            st.feed_monitor(conf)
            sides[name] = dualport.compact_side({'tx': False, 'ax25frame': conf, 'frame_rawData': raw})
        entries = dict(zip(C.raw_frames(), st.mon.read(0)['entries']))
        mock.patch.stopall()
        return entries, sides

    def test_stream_and_dual_port_render_as_before(self):
        entries, sides = self._entries()
        self.patch(_no_source())
        for name in C.raw_frames():
            for cname, cfg in C.CONFS.items():
                want = GOLDEN['mon'][f'{name}/{cname}']
                conf = dict(cfg, port_name='P1', own_loc=C.OWN_LOC)
                with self.subTest(f'stream {name}/{cname}'):
                    self.assertEqual(M.monitor_frame_inp(streams.decode_mon(entries[name]), dict(conf)), want)
                with self.subTest(f'dualport {name}/{cname}'):
                    self.assertEqual(M.monitor_frame_inp(dualport.decode_side(sides[name]), dict(conf)), want)

    def test_entries_are_plain_data(self):
        entries, sides = self._entries()
        self.assertEqual(json.loads(json.dumps(entries)), entries)
        self.assertEqual(json.loads(json.dumps(sides)), sides)
        self.assertEqual(entries['no_dist']['dist'], {})
        self.assertEqual(entries['i_text']['dist'], {'MD1AAA': 151.6, 'MD4BBB': 12.4})
        self.assertEqual(entries['i_text']['pb'], '')
        self.assertTrue(entries['pacsat']['pb'])

    def test_mon_format_takes_the_mirror_locator(self):
        from gui.guiMain import mon_format
        entries, _sides = self._entries()
        self.patch(_no_source())
        frames = [dict(streams.decode_mon(entries['aprs_pos']), port_conf={'parm_PortName': 'P1'})]
        conf = mon_format.mon_conf_from(**C.CONFS['full'], own_loc=C.OWN_LOC)
        text, _spans = mon_format.format_batch(frames, conf)
        from fnc.str_fnc import tk_filter_bad_chars
        self.assertEqual(text, tk_filter_bad_chars(GOLDEN['mon']['aprs_pos/full']))

    def test_counter_check_other_distances_differ(self):
        """ the test sees the distances: other numbers from the core give another text """
        entries, _sides = self._entries()
        ent = dict(entries['i_text'], dist={'MD1AAA': 99.0})
        out = M.monitor_frame_inp(streams.decode_mon(ent), dict(C.CONFS['full'], port_name='P1'))
        self.assertNotEqual(out, GOLDEN['mon']['i_text/full'])
        self.assertIn('MD1AAA(99 km)', out)

    def test_broken_dist_shows_no_distance(self):
        conf = dict(C.frame_conf(C.raw_frames()['i_text']), mon_dist={'MD1AAA': 'x', 'MD4BBB': None})
        out = M.monitor_frame_inp(conf, dict(C.CONFS['full'], port_name='P1'))
        self.assertNotIn(' km)', out)

    def test_db_error_gives_no_distances(self):
        from UserDB.UserDBmain import USER_DB
        with mock.patch.object(USER_DB, 'get_distance', side_effect=RuntimeError('db')):
            self.assertEqual(dualport.mon_distances(C.frame_conf(C.raw_frames()['i_text'])), {})


class TestNoDataSource(unittest.TestCase):
    def test_modules_load_nothing(self):
        import inspect
        for mod in (M, A):
            src = inspect.getsource(mod)
            with self.subTest(mod.__name__):
                for name in ('USER_DB', 'POPT_CFG', 'UserDBmain', 'popt_config', 'pb_rx', 'load_ft_cfg'):
                    self.assertNotIn(f'import {name}', src)
                    self.assertNotIn(f'{name}.get', src)


if __name__ == '__main__':
    unittest.main()
