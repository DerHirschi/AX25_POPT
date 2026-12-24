"""
PRIO 69 S4: Tk-free model of the planner window (schedule/plan_view.py, was gui/planner/model.py) and its texts
(cfg/string_tab_planner.py). G-xx in DEV-Scheduler/berichte.
"""
import string
import unittest
from datetime import datetime

from cfg.string_tab_planner import STR_TABLE_PLANNER
from schedule import plan_view as M
from tests.log_assert import assert_no_logs
from schedule import planner as P


def tab_de(key):
    return STR_TABLE_PLANNER[key][0]


def tab_en(key):
    return STR_TABLE_PLANNER[key][1]


NOW = datetime(2026, 12, 22, 10, 0, 0).timestamp()


def entry(eid='beacon:1:MD1XXX>BEACON', **kw):
    out = dict(eid=eid, source='scheduler', kind='BEACON', title='BEACON MD1XXX>BEACON port 1', target='BEACON',
               port_ids=(1, 3), mode='run', enabled=True, next_due=NOW + 840, next_kind='due', in_s=840.0,
               rule_text='alle 10 min', suspended_until=None, last_run=None, last_result='', run_count=0,
               skip_count=0, error_count=0)
    out.update(kw)
    return out


class TextsTest(unittest.TestCase):
    def test_g01_table_complete(self):
        """ 11 languages, no empty text, the same placeholders in every language """
        for key, texts in STR_TABLE_PLANNER.items():
            self.assertEqual(len(texts), 11, key)
            self.assertTrue(all(t.strip() for t in texts), key)
            fields = [{f[1] for f in string.Formatter().parse(t) if f[1]} for t in texts]
            self.assertTrue(all(f == fields[1] for f in fields), key)

    def test_g02_every_code_has_a_text(self):
        for kind in M.KINDS:
            self.assertIn(f'pl_kind_{kind}', STR_TABLE_PLANNER)
        for res in M.RESULTS:
            self.assertIn(f'pl_res_{res}', STR_TABLE_PLANNER)
        for code in M.REASONS:
            self.assertIn(f'pl_rs_{code}', STR_TABLE_PLANNER)
        planner_reasons = {v for k, v in vars(P).items() if k.startswith('REASON_') and isinstance(v, str)}
        self.assertEqual(planner_reasons - set(M.REASONS) - {'schedule'}, set())   # every planner reason

    def test_g03_merged_into_str_table(self):
        from fnc.str_fnc import get_strTab
        self.assertEqual(get_strTab('pl_kind_BEACON', 0), 'Bake')
        self.assertEqual(get_strTab('planner_menu', 1), 'Planner')


class FormatTest(unittest.TestCase):
    def test_g04_fmt_in(self):
        self.assertEqual([M.fmt_in(s, tab_de) for s in (None, 0.4, 45, 840, 7140, 3 * 86400 + 5, -300)],
                         ['—', 'jetzt', 'in 45 s', 'in 14 min', 'in 1 h 59', 'in 3 d', 'seit 5 min'])
        self.assertEqual(M.fmt_in(3720, tab_en), 'in 1 h 02')

    def test_g05_fmt_time(self):
        self.assertEqual(M.fmt_time(NOW + 840, NOW), '10:14')
        self.assertEqual(M.fmt_time(NOW + 21, NOW, seconds=True), '10:00:21')
        self.assertEqual(M.fmt_time(datetime(2026, 12, 23, 3, 30).timestamp(), NOW), '23.12. 03:30')
        self.assertEqual(M.fmt_time(None, NOW), '—')

    def test_g06_reason_text(self):
        self.assertEqual(M.reason_text('conn_not_started', tab_de), 'Verbindung nicht aufgebaut')
        self.assertEqual(M.reason_text("exception: ValueError('x')", tab_de),
                         "Programmfehler (siehe Log): ValueError('x')")
        self.assertEqual(M.reason_text('backup: busy', tab_de), 'backup: busy')    # no code: as it is
        self.assertEqual(M.reason_text('', tab_de), '')
        self.assertEqual(M.trigger_text('manual:gui', tab_de), 'von Hand')
        self.assertEqual(M.trigger_text('rule:7', tab_en), 'rule 7')
        self.assertEqual(M.trigger_text('schedule', tab_de), '')


class RowsTest(unittest.TestCase):
    def test_g07_upcoming_rows(self):
        rows = M.upcoming_rows([
            entry(),
            entry('job:db_nightjob', kind='JOB', title='DB-Nachtjob', mode='observe', port_ids=(), target='',
                  next_due=datetime(2026, 12, 23, 3, 30).timestamp(), in_s=63000.0, rule_text='täglich 03:30'),
            entry('automail:x', kind='MAIL', title='Wetter', next_due=None, in_s=None, next_kind='impossible',
                  rule_text='30.02.'),
            entry('fwd:MD2BBS', kind='FWD', title='MD2BBS', target='MD2BBS', port_ids=(2,),
                  suspended_until=float('inf')),
        ], NOW, tab_de)
        self.assertEqual(rows[0]['values'], ('10:14', 'in 14 min', 'Bake', 'BEACON MD1XXX>BEACON port 1',
                                             'BEACON / P1,P3', 'alle 10 min', 'aktiv'))
        self.assertEqual(rows[0]['iid'], 'beacon:1:MD1XXX>BEACON')
        self.assertEqual(rows[1]['values'][0], '23.12. 03:30')
        self.assertEqual((rows[1]['values'][4], rows[1]['values'][6], rows[1]['tags']), ('', 'nur Anzeige', ('observe',)))
        self.assertEqual((rows[2]['values'][0], rows[2]['values'][6]), ('—', '⚠ kein Termin möglich'))
        self.assertIn('warn', rows[2]['tags'])
        self.assertEqual((rows[3]['values'][6], rows[3]['tags']), ('ausgesetzt', ('quiet',)))
        self.assertEqual(M.state_text(entry(suspended_until=NOW + 3600), NOW, tab_de), 'ausgesetzt bis 11:00')
        self.assertEqual(M.state_text(entry(enabled=False), NOW, tab_de), 'aus')

    def test_g08_history_rows_and_filter(self):
        recs = [dict(ts=NOW - 5, eid='fwd:MD2BBS', kind='FWD', title='MD2BBS', trigger='schedule', result='error',
                     reason='conn_not_started'),
                dict(ts=NOW - 60, eid='beacon:x', kind='BEACON', title='Bake', trigger='manual:gui', result='ok',
                     reason=''),
                dict(ts=NOW - 120, eid='beacon:x', kind='BEACON', title='Bake', trigger='schedule',
                     result='skipped', reason='beacon_switch_off')]
        rows = M.history_rows(recs, NOW, tab_de)
        self.assertEqual([r['values'] for r in rows], [
            ('09:59:55', 'Forward', 'MD2BBS', 'Fehler', 'Verbindung nicht aufgebaut'),
            ('09:59:00', 'Bake', 'Bake', 'ok', 'von Hand'),
            ('09:58:00', 'Bake', 'Bake', 'übersprungen', 'Bakenschalter aus')])
        self.assertEqual([r['tags'] for r in rows], [('error',), ('ok',), ('skipped',)])
        self.assertEqual(len({r['iid'] for r in rows}), 3)
        self.assertEqual([r['values'][2] for r in M.history_rows(recs, NOW, tab_de, 'error')], ['MD2BBS'])


class ButtonsTest(unittest.TestCase):
    def test_g09_buttons(self):
        self.assertTrue(M.can_trigger(entry()) and M.can_suspend(entry()))
        self.assertFalse(M.can_resume(entry()))
        obs = entry(mode='observe')
        self.assertFalse(M.can_trigger(obs) or M.can_suspend(obs) or M.can_resume(obs))
        self.assertFalse(M.can_trigger(entry(enabled=False)))
        self.assertFalse(M.can_trigger(None))
        sus = entry(suspended_until=float('inf'))
        self.assertTrue(M.can_resume(sus) and not M.can_suspend(sus))

    def test_g10_trigger_question(self):
        q = M.trigger_question(entry(), tab_de)
        self.assertIn('Bake: BEACON MD1XXX>BEACON port 1', q)
        self.assertIn('Port: P1,P3', q)
        self.assertIn('sendet sofort auf Funk', q)

    def test_g11_suspend_until(self):
        self.assertEqual(M.suspend_until('1h', NOW), NOW + 3600)
        self.assertEqual(M.suspend_until('tomorrow', NOW), datetime(2026, 12, 23).timestamp())
        self.assertIsNone(M.suspend_until('inf', NOW))

    def test_g12_command_note(self):
        self.assertEqual(M.command_note(True, '', tab_de), '')
        self.assertIn('Verlauf', M.command_note(True, 'queued', tab_de))
        self.assertEqual(M.command_note(False, 'observe_only', tab_de), 'Nicht ausgeführt: nur Anzeige')

    def test_g13_with_a_real_planner(self):
        """ rows straight from planner.upcoming()/history() """
        t = [NOW]
        pl = P.Planner(clock=lambda: t[0])

        class Prov:
            source = 'x'

            def entries(self):
                return [dict(eid='job:autosave', kind='JOB', title='Autosave', mode='observe', rule=None)]
        pl.register(Prov())
        pl.tick(NOW)
        pl.report('job:autosave', P.OK, '', ts=NOW - 30)
        up = M.upcoming_rows(pl.upcoming(10, include_disabled=True, now=NOW), NOW, tab_en)
        self.assertEqual(up[0]['values'][2], 'Job')
        self.assertEqual(M.history_rows(pl.history(10), NOW, tab_en)[0]['values'][3], 'ok')


class PlacementTest(unittest.TestCase):
    def test_g23_core_import_without_gui(self):
        """ CLI>SCHEDULER-4: schedule.plan_view never pulls gui/ (matplotlib TkAgg) into the CLI/headless """
        import subprocess
        import sys
        code = ("import sys, schedule.plan_view; "
                "bad = [m for m in sys.modules if m == 'gui' or m.startswith(('gui.', 'tkinter', 'matplotlib'))]; "
                "print(bad); sys.exit(1 if bad else 0)")
        res = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True, timeout=60)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

    def test_g24_old_name_still_works(self):
        from gui.planner import model
        self.assertIs(model.preview_runs, M.preview_runs)
        self.assertIs(model.SOURCE_SETTINGS, M.SOURCE_SETTINGS)


class PreviewTest(unittest.TestCase):
    """ S4c: schedule dialog preview, the same PoPTSchedule as the planner (local wall time) """
    NOW = datetime(2026, 12, 22, 2, 0, 10).timestamp()

    def conf(self, **kw):
        from schedule.popt_sched import getNew_schedule_config
        c = getNew_schedule_config()
        c.update(kw)
        return c

    def test_g14_daily_plan_five_days(self):
        runs = M.preview_runs(self.conf(hours={3: True}, minutes={0: True}, move=0), self.NOW)
        self.assertEqual([datetime.fromtimestamp(t).strftime('%d. %H:%M:%S') for t in runs],
                         ['22. 03:00:01', '23. 03:00:01', '24. 03:00:01', '25. 03:00:01', '26. 03:00:01'])
        lines = M.preview_lines(runs, self.NOW, tab_en)
        self.assertEqual(lines[0], '2026-12-22 03:00:01  (in 59 min)')

    def test_g15_offset_59_and_interval(self):
        runs = M.preview_runs(self.conf(hours={3: True}, minutes={0: True}, move=59), self.NOW, n=1)
        self.assertEqual(datetime.fromtimestamp(runs[0]).second, 59)        # S-03: :59, not switched off
        runs = M.preview_runs(self.conf(repeat_min=30), self.NOW, n=3)
        self.assertEqual([round(b - a) for a, b in zip(runs, runs[1:])], [1800, 1800])

    def test_g16_never(self):
        from schedule.popt_sched import logger
        with assert_no_logs(self, logger, 'WARNING'):
            runs = M.preview_runs(self.conf(month={2: True}, month_day={30: True}), self.NOW)
        self.assertEqual(runs, [])
        self.assertEqual(M.preview_runs(self.conf(), self.NOW), [])          # nothing selected, no interval
        self.assertEqual(M.preview_lines([], self.NOW, tab_de), ['Kein Termin möglich – so läuft die Aufgabe nie.'])


class RuleLangTest(unittest.TestCase):
    def test_g25_rule_text_language(self):
        """ CLI>SCHEDULER-5: German for lang 0, English for every other language, provider text as it is """
        from schedule.plan_rules import IntervalRule
        pl = P.Planner(clock=lambda: NOW)

        class Prov:
            source = 'test'

            def entries(self):
                return [dict(eid='beacon:1:MD1XXX>BEACON', kind='BEACON', title='MD1XXX', port_ids=(1,),
                             rule=IntervalRule(1200, lambda: NOW), action=lambda s, t: (P.OK, ''))]
        pl.register(Prov())
        pl.tick(NOW)
        e = pl.upcoming(5, now=NOW)[0]
        self.assertEqual((M.rule_text(e, 0), M.rule_text(e, 1), M.rule_text(e, 'en')),
                         ('alle 20 min', 'every 20 min', 'every 20 min'))
        self.assertEqual(M.upcoming_rows([e], NOW, tab_en, 1)[0]['values'][5], 'every 20 min')
        self.assertEqual(M.rule_text(dict(rule_text='täglich 03:30'), 3), 'täglich 03:30')


class OptionsTest(unittest.TestCase):
    def test_g26_options_round_trip(self):
        """ B11 / A25 / U11: the dialog's options into planner_cfg; other keys stay, bad sizes keep the old one """
        opts = M.options_from_cfg({'status_next': True, 'history_file_max_kb': 99999})
        self.assertEqual(opts, {'status_next': True, 'log_skips': True, 'history_file': False, 'cmd_enabled': False,
                                'history_file_max_kb': 4096, 'catchup': False, 'catchup_max_min': 10,     # + L5
                                'history_max': 500, 'burst_spread_s': 0,                                # + R43
                                'gui_refresh_s': 1})                                                    # + r53
        cfg = M.cfg_with_options({'history_max': 900, 'gate_advances': True},
                                 dict(opts, cmd_enabled=True, history_file_max_kb='abc', history_max='x'))
        self.assertEqual((cfg['history_max'], cfg['gate_advances'], cfg['cmd_enabled'], cfg['history_file_max_kb']),
                         (900, True, True, 256))                                # a bad number keeps the old one
        self.assertEqual(M.cfg_with_options({}, {'history_max': '1200'})['history_max'], 1200)
        self.assertEqual(M.cfg_with_options({}, {'history_max': 9})['history_max'], 50)
        self.assertEqual(M.cfg_with_options({}, {'history_file_max_kb': 1})['history_file_max_kb'], 16)


class FilterTest(unittest.TestCase):
    """ S4d: kind filter, system jobs, source dialog, 'clear view' """
    E = [dict(eid='beacon:1:MD1XXX>BEACON', kind='BEACON'), dict(eid='job:autosave', kind='JOB'),
         dict(eid='mailbeacon:2', kind='MAIL-BEACON')]

    def test_g17_filters(self):
        self.assertEqual([e['eid'] for e in M.filter_entries(self.E, 'all', False)],
                         ['beacon:1:MD1XXX>BEACON', 'mailbeacon:2'])            # mail beacon is not a system job
        self.assertEqual([e['eid'] for e in M.filter_entries(self.E, 'JOB', True)], ['job:autosave'])
        self.assertEqual(M.filter_entries(self.E, 'JOB', False), [])
        self.assertEqual(M.kind_filter_text('all', tab_en), 'all')
        self.assertIn('MAIL-BEACON', M.KIND_FILTERS)

    def test_g18_source_settings(self):
        self.assertEqual(M.source_settings(self.E[0]), ('all_sett', 'beacon_settings'))
        self.assertEqual(M.source_settings(self.E[2]), ('pms_all_sett', 'mail_beacon_settings'))
        self.assertIsNone(M.source_settings(self.E[1]))
        self.assertIsNone(M.source_settings(None))
        self.assertTrue(set(M.SETTINGS_CLASS) >= {w for w, _t in M.SOURCE_SETTINGS.values()})

    def test_g19_history_kind_system_since(self):
        recs = [dict(ts=NOW - 1, eid='job:autosave', kind='JOB', result=P.OK),
                dict(ts=NOW - 2, eid='beacon:1:MD1XXX>BEACON', kind='BEACON', result=P.OK),
                dict(ts=NOW - 3, eid='beacon:1:MD1XXX>BEACON', kind='BEACON', result=P.ERROR)]
        self.assertEqual(len(M.history_rows(recs, NOW, tab_en, show_system=False)), 2)
        self.assertEqual(len(M.history_rows(recs, NOW, tab_en, kind='JOB')), 1)
        self.assertEqual(len(M.history_rows(recs, NOW, tab_en, since=NOW - 2.5)), 2)

    def test_g20_texts(self):
        for key in ('pl_f_kind', 'pl_show_system', 'pl_btn_settings', 'pl_btn_clear_hist', 'pl_not_running'):
            self.assertEqual(len(STR_TABLE_PLANNER[key]), 11, key)


class StatusNextTest(unittest.TestCase):
    """ S4e: status bar text 'Next: ...' from the real planner """

    def planner(self, ticking=True):
        from schedule.plan_rules import IntervalRule
        clock = lambda: NOW                                                     # noqa: E731
        pl = P.Planner(clock=clock, is_ticking=lambda: ticking)
        action = lambda spec, trigger: (P.OK, '')                               # noqa: E731

        class Prov:
            source = 'test'

            def entries(self):
                return [dict(eid='job:autosave', kind='JOB', title='Autosave', mode='observe', rule=None),
                        dict(eid='beacon:1:MD1XXX>BEACON', kind='BEACON', title='MD1XXX', target='BEACON',
                             port_ids=(1,), rule=IntervalRule(240, clock), action=action)]
        pl.register(Prov())
        pl.tick(NOW)
        return pl

    def test_g21_next_run(self):
        text, eid = M.status_next(self.planner(), NOW, tab_en)
        self.assertEqual((text, eid), ('Next: Beacon MD1XXX in 4 min', 'beacon:1:MD1XXX>BEACON'))
        self.assertEqual(M.status_next(None, NOW, tab_en), ('', None))

    def test_g22_not_running_and_suspended(self):
        self.assertEqual(M.status_next(self.planner(ticking=False), NOW, tab_de), ('⚠ Planer läuft nicht', None))
        pl = self.planner()
        pl.suspend('beacon:1:MD1XXX>BEACON', None, 'gui')
        pl.tick(NOW)
        self.assertEqual(M.status_next(pl, NOW, tab_en), ('', None))


if __name__ == '__main__':
    unittest.main()
