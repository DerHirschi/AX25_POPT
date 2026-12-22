"""Block A (KOORDINATION>BBS-44): time windows per forward partner, bbs/bbs_fwd_window.py and its use in bbs_main.
conn_window: no automatic call outside; pn_window / bl_window: the type is not offered outside; default always.
Local time like the scheduler. Invented calls only."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import datetime
import logging
import unittest
from unittest.mock import MagicMock, patch

from bbs import bbs_fwd_window as fw
from bbs.bbs_main import BBS
from cfg.default_config import getNew_BBS_cfg, getNew_BBS_FWD_cfg
from schedule.popt_sched import PoPTSchedule, getNew_schedule_config


def ts(day, hour, minute=0):
    """ local time on 2026-12-<day> (21 = Monday) """
    return datetime.datetime(2026, 12, day, hour, minute).timestamp()


NIGHT = {'window_from': '22:00', 'window_to': '06:00', 'window_days': []}


class Window(unittest.TestCase):
    def test_default_and_bad_is_always(self):
        for win in (None, {}, fw.new_window(), {'window_from': 'x', 'window_to': '06:00'}, 'nonsense'):
            with self.subTest(win=win):
                self.assertTrue(fw.is_open(win, ts(21, 12)))
                self.assertIsNone(fw.next_open(win, ts(21, 12)))

    def test_night_over_midnight(self):
        self.assertFalse(fw.is_open(NIGHT, ts(21, 12)))
        self.assertTrue(fw.is_open(NIGHT, ts(21, 23)))
        self.assertTrue(fw.is_open(NIGHT, ts(22, 5, 59)))
        self.assertFalse(fw.is_open(NIGHT, ts(22, 6)))
        self.assertEqual(fw.next_open(NIGHT, ts(21, 12)), ts(21, 22))

    def test_days(self):
        weekend = dict(NIGHT, window_days=[5, 6])             # Sat/Sun nights
        self.assertFalse(fw.is_open(weekend, ts(25, 23)))     # Friday
        self.assertTrue(fw.is_open(weekend, ts(26, 23)))      # Saturday
        self.assertTrue(fw.is_open(weekend, ts(28, 3)))       # Monday 3:00 belongs to Sunday's night
        self.assertEqual(fw.next_open(weekend, ts(21, 12)), ts(26, 22))
        only_days = {'window_from': '', 'window_to': '', 'window_days': [2]}
        self.assertTrue(fw.is_open(only_days, ts(23, 1)))     # Wednesday, whole day
        self.assertFalse(fw.is_open(only_days, ts(24, 1)))
        self.assertEqual(fw.next_open(only_days, ts(24, 1)), ts(30, 0))

    def test_norm(self):
        self.assertEqual(fw.norm({'window_from': '2:5', 'window_to': '6:00'})[1], 'bbs_err_window')
        self.assertEqual(fw.norm({'window_from': '2:05', 'window_to': '6:00', 'window_days': ['6', 0, 0]}),
                         ({'window_from': '02:05', 'window_to': '06:00', 'window_days': [0, 6]}, ''))
        self.assertEqual(fw.norm({'window_from': '22:00', 'window_to': ''})[1], 'bbs_err_window')
        self.assertEqual(fw.norm(dict(NIGHT, window_days=[7]))[1], 'bbs_err_window_days')
        self.assertEqual(fw.norm(dict(NIGHT, window_days=list(range(7))))[0]['window_days'], [])
        self.assertEqual(fw.text(dict(NIGHT, window_days=[0, 4])), '22:00-06:00 MO,FR')
        self.assertEqual(fw.text(None), '')

    def test_types(self):
        cfg = {'bl_window': NIGHT}
        self.assertTrue(fw.type_open(cfg, 'P', ts(21, 12)))
        self.assertFalse(fw.type_open(cfg, 'B', ts(21, 12)))
        self.assertTrue(fw.type_open(cfg, 'B', ts(21, 23)))
        self.assertTrue(fw.conn_open(cfg, ts(21, 12)))
        self.assertEqual(fw.state(cfg, ts(21, 12)), {'conn_window': None, 'pn_window': None,
                                                     'bl_window': ts(21, 22)})

    def test_schedule_skips_outside_the_call_window(self):
        sched = getNew_schedule_config(intervall=30)
        merged = fw.with_conn_window(sched, {'conn_window': NIGHT})
        self.assertNotIn('window_from', sched)                # stored config not changed
        plan = PoPTSchedule(merged)
        with patch('schedule.popt_sched.datetime') as dt:
            dt.now.return_value = datetime.datetime(2026, 12, 21, 12)
            self.assertFalse(plan.is_active())
            dt.now.return_value = datetime.datetime(2026, 12, 21, 23)
            self.assertTrue(plan.is_active())
        self.assertEqual(fw.with_conn_window(sched, {}), sched)
        days = fw.with_conn_window(sched, {'conn_window': {'window_days': [1]}})
        self.assertEqual((days['window_from'], days['window_to'], days['window_days']), ('00:00', '00:00', [1]))


class Box(unittest.TestCase):
    def setUp(self):
        logging.getLogger('PoPT').disabled = True
        self.addCleanup(setattr, logging.getLogger('PoPT'), 'disabled', False)
        self.bbs = BBS.__new__(BBS)
        self.bbs._logTag = 'BBS-Test: '
        self.bbs._pms_cfg = dict(getNew_BBS_cfg(), user='MD1BBS', auto_conn=True)   # A-F2 main switch on
        self.bbs._fwd_cfg = {'MD2BBS': dict(getNew_BBS_FWD_cfg(), dest_call='MD2BBS', port_id=0)}
        self.bbs._fwd_connections = []
        self.bbs._fwd_ports = {0: {'block_fwd_tasks': [], 'block_byte_c': 0}}
        self.bbs._fwd_port_cfg = {}
        self.bbs._fwd_BBS_q = {'MD2BBS': {'bbs_fwd_q': {
            'P1': dict(typ='P', flag='F', bytes_to_send=10), 'B1': dict(typ='B', flag='F', bytes_to_send=10)},
            'bbs_fwd_next_q': [], 'bbs_fwd_timeout': 0}}
        self.bbs._fwd_stop = {}
        self.bbs._port_handler = MagicMock()
        self.bbs.is_fwd_enabled = MagicMock(return_value=True)
        self.bbs._is_block_limit = MagicMock(return_value=False)
        self.cfg = self.bbs._fwd_cfg['MD2BBS']

    def at(self, when):
        return patch('bbs.bbs_main.time.time', return_value=when), patch('bbs.bbs_fwd_window.time.time',
                                                                          return_value=when)

    def run_at(self, when, fnc, *args, **kw):
        p1, p2 = self.at(when)
        with p1, p2:
            return fnc(*args, **kw)

    def test_stale_next_q_released_when_the_type_window_closes(self):
        """ a next queue built while the PN window was open (call failed, next queue kept) must not offer the PN
            after the window closed, also not to a partner that calls; its bytes go back """
        q = self.bbs._fwd_BBS_q['MD2BBS']
        self.cfg['pn_window'] = NIGHT
        self.assertEqual(self.run_at(ts(21, 23), self.bbs._process_bbs_next_fwd_q, 'MD2BBS'), ['P1', 'B1'])
        self.assertEqual(self.bbs._fwd_ports[0]['block_byte_c'], 20)
        nq = self.run_at(ts(22, 12), self.bbs._process_bbs_next_fwd_q, 'MD2BBS')    # next day, window closed
        self.assertEqual(nq, ['B1'])
        self.assertEqual((q['bbs_fwd_q']['P1']['flag'], q['bbs_fwd_q']['B1']['flag']), ('F', '$'))
        self.assertEqual(self.bbs._fwd_ports[0]['block_byte_c'], 10)
        self.assertEqual(self.run_at(ts(22, 23), self.bbs._process_bbs_next_fwd_q, 'MD2BBS'), ['B1', 'P1'])

    def test_stale_next_q_gives_no_call(self):
        q = self.bbs._fwd_BBS_q['MD2BBS']
        self.cfg['pn_window'] = NIGHT
        q['bbs_fwd_q'].pop('B1')
        self.run_at(ts(21, 23), self.bbs._process_bbs_next_fwd_q, 'MD2BBS')
        self.assertEqual(q['bbs_fwd_next_q'], ['P1'])
        self.run_at(ts(22, 12), self.bbs._check_new_port_task)                     # only the stale PN: no task
        self.assertEqual(self.bbs._fwd_ports[0]['block_fwd_tasks'], [])

    def test_queue_no_call_outside_and_call_inside(self):
        self.cfg['conn_window'] = NIGHT
        self.run_at(ts(21, 12), self.bbs._check_new_port_task)
        self.assertEqual(self.bbs._fwd_ports[0]['block_fwd_tasks'], [])
        self.assertEqual(self.bbs._fwd_BBS_q['MD2BBS']['bbs_fwd_next_q'], [])      # nothing marked '$'
        self.assertEqual(self.bbs.window_wait_since('MD2BBS'), ts(21, 12))
        self.bbs._fwd_ports[0]['block_fwd_tasks'] = ['MD2BBS']                    # a task from before
        self.bbs.note_fwd_error = MagicMock()
        self.run_at(ts(21, 12), self.bbs._exec_fwdQ_task)
        self.bbs._port_handler.start_SchedTask_man.assert_not_called()
        self.bbs.note_fwd_error.assert_not_called()                               # waiting is no error
        self.assertEqual(self.bbs._fwd_BBS_q['MD2BBS']['bbs_fwd_timeout'], 0)     # and no retry pause
        self.assertEqual(self.bbs._fwd_ports[0]['block_fwd_tasks'], ['MD2BBS'])    # kept for later
        self.run_at(ts(21, 23), self.bbs._exec_fwdQ_task)
        self.bbs._port_handler.start_SchedTask_man.assert_called_once()

    def test_type_window_filters_the_offer(self):
        self.cfg['bl_window'] = NIGHT
        q = self.run_at(ts(21, 12), self.bbs._process_bbs_next_fwd_q, 'MD2BBS')
        self.assertEqual(q, ['P1'])
        self.assertEqual(self.bbs._fwd_BBS_q['MD2BBS']['bbs_fwd_q']['B1']['flag'], 'F')    # stays queued
        self.assertIsNotNone(self.bbs.window_wait_since('MD2BBS'))
        self.bbs._fwd_BBS_q['MD2BBS']['bbs_fwd_next_q'] = []
        q = self.run_at(ts(21, 23), self.bbs._process_bbs_next_fwd_q, 'MD2BBS')
        self.assertEqual(q, ['B1'])
        self.assertIsNone(self.bbs.window_wait_since('MD2BBS'))

    def test_type_window_without_pn_prio(self):
        self.cfg['pn_prio'] = False
        self.cfg['pn_window'] = NIGHT
        q = self.run_at(ts(21, 12), self.bbs._process_bbs_next_fwd_q, 'MD2BBS')
        self.assertEqual(q, ['B1'])

    def test_warning_after_24_h(self):
        self.cfg['conn_window'] = {'window_from': '22:00', 'window_to': '23:00', 'window_days': [6]}
        with patch('bbs.bbs_main.BBS_LOG') as log:
            self.run_at(ts(21, 12), self.bbs._check_new_port_task)
            self.run_at(ts(22, 11), self.bbs._check_new_port_task)
            log.warning.assert_not_called()
            self.run_at(ts(22, 12), self.bbs._check_new_port_task)
            self.run_at(ts(22, 13), self.bbs._check_new_port_task)
            self.assertEqual(log.warning.call_count, 1)

    def test_start_autofwd_and_sysop(self):
        self.cfg['conn_window'] = NIGHT
        self.assertIsNone(self.run_at(ts(21, 12), self.bbs.start_autoFwd, 'MD2BBS'))
        self.bbs._port_handler.start_SchedTask_man.assert_not_called()
        self.bbs._st = MagicMock()
        self.bbs._status_snap = None
        self.assertTrue(self.run_at(ts(21, 12), self.bbs.fwd_now, 'MD2BBS'))      # the sysop's click goes out
        self.bbs._port_handler.start_SchedTask_man.assert_called_once()

    def test_beacon_blocker(self):
        self.cfg['fwd_on_beacon'] = True
        self.cfg['conn_window'] = NIGHT
        self.bbs._get_port_connections = MagicMock(return_value=[])
        self.bbs.is_fwd_stopping = MagicMock(return_value=False)
        self.bbs._st = MagicMock()
        self.bbs._st.return_value.is_blocked.return_value = False
        self.assertEqual(self.run_at(ts(21, 12), self.bbs._beacon_fwd_blocker, 'MD2BBS'), 'outside the call window')
        self.assertEqual(self.run_at(ts(21, 23), self.bbs._beacon_fwd_blocker, 'MD2BBS'), '')

    def test_s0_schedule_uses_noconnect_and_window(self):
        self.cfg.update(reverseFWD=True, scheduler_cfg=getNew_schedule_config(intervall=30), conn_window=NIGHT)
        self.bbs._set_pms_fwd_schedule()
        sched = self.bbs._port_handler.insert_SchedTask.call_args[0][0]
        self.assertEqual((sched['repeat_min'], sched['window_from'], sched['window_to']), (30, '22:00', '06:00'))
        self.cfg['noConnect'] = True                                               # S0: was ignored before
        self.bbs._set_pms_fwd_schedule()
        self.assertEqual(self.bbs._port_handler.insert_SchedTask.call_args[0][0], {})

    def test_a_f2_main_switch_outgoing_calls(self):
        self.bbs._pms_cfg['auto_conn'] = False
        self.bbs._fwd_ports[0]['block_fwd_tasks'] = ['MD2BBS']
        self.bbs.note_fwd_error = MagicMock()
        self.run_at(ts(21, 12), self.bbs._exec_fwdQ_task)
        self.assertIsNone(self.run_at(ts(21, 12), self.bbs.start_autoFwd, 'MD2BBS'))
        self.bbs._port_handler.start_SchedTask_man.assert_not_called()
        self.bbs.note_fwd_error.assert_not_called()
        self.cfg.update(reverseFWD=True, scheduler_cfg=getNew_schedule_config(intervall=30))
        self.bbs._set_pms_fwd_schedule()
        self.assertEqual(self.bbs._port_handler.insert_SchedTask.call_args[0][0], {})
        self.cfg['fwd_on_beacon'] = True
        self.assertEqual(self.bbs._beacon_fwd_blocker('MD2BBS'), 'outgoing calls off')
        self.bbs._st = MagicMock()
        self.bbs._status_snap = None
        self.assertTrue(self.run_at(ts(21, 12), self.bbs.fwd_now, 'MD2BBS'))      # the sysop still can
        self.bbs._st.return_value.is_blocked.return_value = False
        self.bbs._pms_cfg['auto_conn'] = True
        self.run_at(ts(21, 12), self.bbs._exec_fwdQ_task)
        self.assertEqual(self.bbs._port_handler.start_SchedTask_man.call_count, 2)

    def test_partner_states_show_the_window(self):
        self.cfg['bl_window'] = NIGHT
        self.bbs.get_status_snapshot = MagicMock(return_value={'partners': [
            dict(call='MD2BBS', state='idle', q_pn=1, q_bl=1)]})
        st = self.run_at(ts(21, 12), self.bbs.get_partner_states)['MD2BBS']
        self.assertEqual(st['window'], {'conn_window': None, 'pn_window': None, 'bl_window': ts(21, 22)})
        self.assertIsNone(st['window_wait'])


class Model(unittest.TestCase):
    """ routing_model for DEV-GUI (Block A S2) and the texts """

    def test_read_collect_check(self):
        from gui.bbs_gui.bbs_settings import routing_model as rm
        cfg = {'fwd_bbs_cfg': {'MD2BBS': {'bl_window': NIGHT}}}
        wins = rm.windows_from_cfg(cfg, 'md2bbs')
        self.assertEqual((wins['bl_window'], wins['conn_window']), (NIGHT, fw.new_window()))
        self.assertNotIn('bl_window', rm.form_from_cfg(cfg, 'MD2BBS'))          # windows without the fields
        new, errors = rm.collect(cfg, 'MD2BBS', {'conn_window': {'window_from': '1:00', 'window_to': '4:30'}})
        self.assertEqual((new['fwd_bbs_cfg']['MD2BBS']['conn_window'], errors),
                         ({'window_from': '01:00', 'window_to': '04:30', 'window_days': []}, []))
        new, errors = rm.collect(cfg, 'MD2BBS', {'bl_window': {'window_from': '25:00', 'window_to': '04:30'}})
        self.assertEqual([e[:2] for e in errors], [('MD2BBS.bl_window', 'bbs_err_window')])
        self.assertEqual(new['fwd_bbs_cfg']['MD2BBS']['bl_window'], NIGHT)      # old value kept
        self.assertEqual(rm.check_window(NIGHT), (NIGHT, ''))
        self.assertEqual((rm.window_text(NIGHT), rm.window_text(None)), ('22:00-06:00', ''))
        self.assertEqual(rm.check_window({'window_from': '', 'window_to': '', 'window_days': []})[1], '')
        states = rm.field_states({'pn_fwd': False, 'bl_fwd': True})
        self.assertEqual((states['pn_window'], states['bl_window'], states['conn_window']), (False, True, True))

    def test_texts(self):
        from cfg.string_tab_bbs import STR_TABLE_BBS
        for key in ('bbs_lbl_conn_window', 'bbs_lbl_pn_window', 'bbs_lbl_bl_window', 'bbs_lbl_window_from',
                    'bbs_lbl_window_to', 'bbs_lbl_window_days', 'bbs_tip_fwd_window', 'bbs_err_window',
                    'bbs_err_window_days', 'bbs_window_always', 'bbs_window_wait', 'bbs_window_old'):
            with self.subTest(key=key):
                row = STR_TABLE_BBS[key]
                self.assertEqual(len(row), 11)
                self.assertGreaterEqual(len(set(row[2:])), 7)
                self.assertEqual({t.count('{}') for t in row}, {row[0].count('{}')})


class NextQOverBlockLimit(unittest.TestCase):
    """ TESTBBS>BBS-46 F2: a PN bigger than send_limit made the call, but the session offered nothing (only FF)
        until the block timer was reset: the second look at the next queue saw the limit and returned [] """

    at, run_at = Box.at, Box.run_at

    def setUp(self):
        Box.setUp(self)
        del self.bbs._is_block_limit                         # the real one: send_limit 1 kB
        self.bbs._fwd_port_cfg = {0: {'send_limit': 1}}
        q = self.bbs._fwd_BBS_q['MD2BBS']['bbs_fwd_q']
        q.pop('B1')
        q['P1'].update(bytes_to_send=25_000, fwd_header='P MD3USR MD2BBS MD4ABC P1 25000', bin_mode=True)

    def test_queued_mail_offered_in_the_session(self):
        self.assertEqual(self.run_at(ts(21, 12), self.bbs._process_bbs_next_fwd_q, 'MD2BBS'), ['P1'])
        self.assertTrue(self.bbs._is_block_limit(0))
        hdr, bids = self.run_at(ts(21, 12), self.bbs.get_bbs_next_fwd_header_fm_next_q, 'MD2BBS', False)
        self.assertEqual((hdr, bids), (b'FB P MD3USR MD2BBS MD4ABC P1 25000\r', ['P1']))

    def test_nothing_new_over_the_limit(self):
        q = self.bbs._fwd_BBS_q['MD2BBS']['bbs_fwd_q']
        self.run_at(ts(21, 12), self.bbs._process_bbs_next_fwd_q, 'MD2BBS')
        q['P2'] = dict(typ='P', flag='F', bytes_to_send=10)
        self.assertEqual(self.run_at(ts(21, 12), self.bbs._process_bbs_next_fwd_q, 'MD2BBS'), ['P1'])
        self.assertEqual(q['P2']['flag'], 'F')


if __name__ == '__main__':
    unittest.main()
