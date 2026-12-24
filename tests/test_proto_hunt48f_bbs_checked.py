"""Testwache hunt R48 final: suspected cases WITHOUT a finding (kept as regression checks).
SSID 0 / -0, partner with and without SSID, two entries with the same base call (partner check only), own call
as partner, via_node outgoing dest_call exact; schedule 'from - to' at the edges against the scheduler itself
(PoPTSchedule via plan_view.preview_runs), the weekday rule over midnight (documented as it is), the BBS call
window over midnight, old partner configs without the R48 keys.
Invented calls (MD<n>xxx), RFC 5737 addresses, ports 10093+n."""
import cli  # noqa: F401  (import order)
import datetime
import importlib.util
import os
import unittest
from types import SimpleNamespace as NS

from automation.rules import in_window
from bbs import bbs_cfg_check as chk
from bbs import bbs_fwd_partner as fp
from bbs import bbs_fwd_window as fw
from cfg.default_config import getNew_BBS_FWD_cfg
from gui.planner import schedule_dialog as d
from schedule import plan_view as pv
from schedule.popt_sched import getNew_schedule_config
from schedule.tasks import AutoConnTask as act

_HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location(
    'partner_model_h48fc', os.path.join(_HERE, 'gui', 'bbs_gui', 'bbs_settings', 'partner_model.py'))
pm = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pm)


def axip(call, ip='192.0.2.7', port_id=3):
    return NS(to_call_str=call, port_id=port_id, axip_add=(ip, 10093), own_port=NS(port_kind='', port_typ='AXIP'),
              is_local_link=lambda: False, is_incoming_conn=True)


AX = dict(dest_call='MD5BOX', port_id=3, axip_add=('192.0.2.7', 10093))


class TestSsidEdges(unittest.TestCase):
    def test_ssid_zero_forms(self):
        for entry in ('MD5BOX', 'MD5BOX-0', 'md5box-0 '):
            for call in ('MD5BOX', 'MD5BOX-0', 'MD5BOX-9'):
                with self.subTest(entry=entry, call=call):
                    self.assertEqual(fp.why_not_partner(dict(AX, dest_call=entry), axip(call)), '')
        self.assertEqual(fp.norm_call('MD5BOX-0'), 'MD5BOX')
        self.assertEqual(fp.base_call('md5box-15'), 'MD5BOX')

    def test_two_entries_ssid_zero_picks_the_base_entry(self):
        cfgs = {'MD5BOX': dict(AX), 'MD5BOX-8': dict(AX, dest_call='MD5BOX-8', axip_add=('192.0.2.8', 10093))}
        for call in ('MD5BOX', 'MD5BOX-0'):
            self.assertEqual(fp.partner_cfg(cfgs, call)['dest_call'], 'MD5BOX')
        self.assertEqual(fp.why_not_partner(fp.partner_cfg(cfgs, 'MD5BOX-8'), axip('MD5BOX-8')), 'AXIP address')
        self.assertTrue(fp.why_not_partner(fp.partner_cfg(cfgs, 'MD5BOX-3'), axip('MD5BOX-3')))

    def test_outgoing_never_incoming(self):
        conn = axip('MD5BOX')
        for value in (False, None, 1, 'True'):
            conn.is_incoming_conn = value
            self.assertEqual(fp.why_not_partner(dict(AX), conn), 'outgoing connection', value)

    def test_own_call_is_no_partner_entry(self):
        errors, _w = chk.check_partner('MD1BBS', dict(getNew_BBS_FWD_cfg(), dest_call='MD1BBS-3', port_id=0),
                                       {0: 'KISSSER'}, own_calls=('MD1BBS',))
        self.assertIn(('dest_call', 'bbs_err_partner_own', 'MD1BBS-3'), errors)

    def test_via_node_script_calls_dest_call_exactly(self):
        for dest, cmd in (('MD6BOX-8', 'C MD6BOX-8'), ('md6box', 'C MD6BOX'), ('MD6BOX-0', 'C MD6BOX-0')):
            self.assertEqual(act.via_node_script(dest)[0]['cmd'], cmd)


class TestOldConfig(unittest.TestCase):
    def test_entry_without_r48_keys(self):
        old = {'dest_call': 'MD5BOX', 'port_id': 3, 'axip_add': ('192.0.2.7', 10093)}
        cfg = {'user': 'MD1BBS', 'fwd_bbs_cfg': {'MD5BOX': old}}
        form = pm.form_from_cfg(cfg, 'MD5BOX')
        self.assertIs(form['fwd_via_node'], False)
        self.assertIs(form['axip_no_addr_strict'], False)
        self.assertEqual(fp.why_not_partner(dict(old), axip('MD5BOX-2')), '')
        self.assertEqual(fw.with_conn_window({}, old), {})


def runs(hours, wd=None, start=datetime.datetime(2026, 12, 22, 12, 0), interval=60, n=12):
    """ Tuesday 22.12.2026 12:00 """
    conf = getNew_schedule_config(intervall=interval, hours={h: True for h in hours},
                                  week_days={w: True for w in (wd or ())})
    return [datetime.datetime.fromtimestamp(t) for t in pv.preview_runs(conf, start.timestamp(), n=n)]


class TestScheduleRange(unittest.TestCase):
    def test_over_midnight_runs_only_inside(self):
        got = runs(d.hour_range('22', '2'))
        self.assertTrue(got)
        self.assertEqual({r.hour for r in got}, {22, 23, 0, 1})

    def test_border_minute_end_exclusive(self):
        got = runs(d.hour_range('8', '22'), interval=30, start=datetime.datetime(2026, 12, 22, 7, 0), n=29)
        self.assertEqual([(r.hour, r.minute) for r in got[:2]], [(8, 0), (8, 30)])
        self.assertEqual([(r.day, r.hour, r.minute) for r in got[-2:]], [(22, 21, 30), (23, 8, 0)])

    def test_whole_day_forms(self):
        for a, b in (('0', '24'), ('5', '5'), ('', ''), ('24', '24')):
            self.assertEqual(d.hour_range(a, b), [], (a, b))

    def test_weekday_over_midnight_is_per_hour(self):
        # documented as it is: the hour boxes know no 'night of Tuesday'; 22-2 + Tuesday = Tue 0-1 and Tue 22-23
        got = runs(d.hour_range('22', '2'), wd=('DI',), start=datetime.datetime(2026, 12, 21, 12, 0), n=4)
        self.assertEqual([(r.weekday(), r.hour) for r in got], [(1, 0), (1, 1), (1, 22), (1, 23)])
        # the BBS call window (bbs_fwd_window / in_window) counts the part after midnight to the day it started
        self.assertTrue(in_window(datetime.datetime(2026, 12, 23, 1, 0), '22:00', '02:00', [1]))
        self.assertFalse(in_window(datetime.datetime(2026, 12, 22, 1, 0), '22:00', '02:00', [1]))

    def test_call_window_with_days_only_whole_day(self):
        win = {'window_from': '', 'window_to': '', 'window_days': [1]}
        sched = fw.with_conn_window({}, {'conn_window': win})
        self.assertEqual((sched['window_from'], sched['window_to']), ('00:00', '00:00'))
        self.assertTrue(fw.is_open(win, datetime.datetime(2026, 12, 22, 0, 0).timestamp()))
        self.assertFalse(fw.is_open(win, datetime.datetime(2026, 12, 23, 0, 0).timestamp()))


if __name__ == '__main__':
    unittest.main()
