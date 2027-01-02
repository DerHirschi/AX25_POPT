"""
PRIO 163 step 1 (KOORDINATION>BBS-210/212): bulletin themes - the check of bl_themes, the factory themes, the
assignment rubric -> theme (first theme wins, exact before prefix inside a theme, @LOCAL, the default theme for the
rest), the list of unassigned rubrics (one warning per rubric, kept over a restart) and K1 (a kept box has no
themes, a new installation gets the factory themes). Invented rubrics and calls (MD<n>xxx).
"""
import json
import os
import shutil
import tempfile
import time
import unittest

from bbs import bbs_cfg_check as chk
from bbs import bbs_cfg_compat as k1
from bbs import bbs_themes as th

SAT = {'id': 'SAT', 'label': 'Satellit', 'match': ['AMSAT', 'KEPS', 'SAT*']}
DX = {'id': 'DX', 'label': '', 'match': ['DX*', 'CONTEST']}
DIV = {'id': 'DIVERS', 'label': '', 'match': []}


def cfg(*themes, default='DIVERS'):
    return {'themes': [dict(t) for t in (themes or (SAT, DX, DIV))], 'default': default}


class Norm(unittest.TestCase):
    def test_valid_and_normalised(self):
        got, errors = th.norm({'themes': [{'id': ' sat ', 'label': ' Satellit ', 'match': ['amsat', 'Sat*',
                                                                                         'AMSAT']},
                                          DIV], 'default': 'divers'})
        self.assertEqual(errors, [])
        self.assertEqual(got, {'themes': [{'id': 'SAT', 'label': 'Satellit', 'match': ['AMSAT', 'SAT*']},
                                          {'id': 'DIVERS', 'label': '', 'match': []}], 'default': 'DIVERS'})

    def test_none_and_empty_are_no_themes(self):
        for value in (None, {}, [], {'themes': [], 'default': ''}):
            self.assertEqual(th.norm(value), (None, []), value)

    def test_errors(self):
        long_list = {'themes': [{'id': f'T{n}', 'match': []} for n in range(51)], 'default': 'T0'}
        for value, key in ((['x'], 'bbs_err_themes_form'),
                           (long_list, 'bbs_err_themes_many'),
                           (cfg({'id': 'S A', 'match': []}, default='S A'), 'bbs_err_themes_id'),
                           (cfg({'id': 'X' * 13, 'match': []}), 'bbs_err_themes_id'),
                           (cfg(SAT, dict(SAT), DIV), 'bbs_err_themes_id_twice'),
                           (cfg({'id': 'A', 'label': 'x' * 25, 'match': []}, DIV), 'bbs_err_themes_label'),
                           (cfg({'id': 'A', 'label': 'a\nb', 'match': []}, DIV), 'bbs_err_themes_label'),
                           (cfg({'id': 'A', 'match': ['R'] * 65}, DIV), 'bbs_err_themes_match_many'),
                           (cfg({'id': 'A', 'match': ['S?T']}, DIV), 'bbs_err_themes_match'),
                           (cfg({'id': 'A', 'match': ['*']}, DIV), 'bbs_err_themes_match'),
                           (cfg({'id': 'A', 'match': ['S*T*']}, DIV), 'bbs_err_themes_match'),
                           (cfg({'id': 'A', 'match': ['ABCDEFGHI']}, DIV), 'bbs_err_themes_match'),
                           (cfg({'id': 'A', 'match': ['A.*']}, DIV), 'bbs_err_themes_match'),
                           (cfg(SAT, DX), 'bbs_err_themes_default')):
            with self.subTest(key=key, value=str(value)[:60]):
                got, errors = th.norm(value)
                self.assertIsNone(got)
                self.assertIn(key, [e[1] for e in errors])
                self.assertEqual({e[0] for e in errors}, {th.KEY}, 'no dotted field (the window reads a.b as a '
                                                                   'partner)')
                self.assertTrue(all(len(e[2]) <= 48 for e in errors))

    def test_error_names_the_theme(self):
        _got, errors = th.norm(cfg(SAT, {'id': 'DX', 'match': ['D X']}, DIV))
        self.assertEqual(errors, [('bl_themes', 'bbs_err_themes_match', '2 DX: D X')])

    def test_factory_is_valid_and_has_the_default(self):
        got, errors = th.norm(th.factory())
        self.assertEqual(errors, [])
        self.assertEqual(got['default'], 'DIVERS')
        self.assertEqual([t['id'] for t in got['themes']], list(th.FACTORY_IDS))
        self.assertIsNot(th.factory()['themes'], th.factory()['themes'])

    def test_factory_labels_in_every_language(self):
        from cfg.string_tab_bbs import STR_TABLE_BBS
        for tid in th.FACTORY_IDS:
            row = STR_TABLE_BBS[th.label_key(tid)]
            self.assertEqual(len(row), 11, tid)
            self.assertTrue(all(row) and all(len(t) <= th.LABEL_MAX for t in row), tid)
        for key in ('form', 'many', 'id', 'id_twice', 'label', 'match_many', 'match', 'default'):
            row = STR_TABLE_BBS[f'bbs_err_themes_{key}']
            self.assertEqual(len(row), 11, key)
            self.assertTrue(all('{}' in t for t in row), key)

    def test_label_of(self):
        text = {'bbs_theme_sat': 'Satellite'}.get
        self.assertEqual(th.label_of({'id': 'SAT', 'label': 'Sats'}, text), 'Sats')
        self.assertEqual(th.label_of({'id': 'SAT', 'label': ''}, text), 'Satellite')
        self.assertEqual(th.label_of({'id': 'SAT', 'label': ''}), 'SAT')
        self.assertEqual(th.label_of({'id': 'MYOWN', 'label': ''}, text), 'MYOWN')
        self.assertEqual(th.label_of({'id': 'DX', 'label': ''}, lambda k: 1 / 0), 'DX')
        self.assertEqual(th.label_of({'id': 'DX', 'label': ''}, lambda k: k), 'DX', 'a missing text is the key')

    def test_of_cfg(self):
        self.assertIsNone(th.of_cfg({}))
        self.assertIsNone(th.of_cfg({'bl_themes': {'themes': 'x'}}))
        self.assertEqual(th.of_cfg({'bl_themes': cfg()})['default'], 'DIVERS')


class Assign(unittest.TestCase):
    def test_first_theme_wins_exact_before_prefix(self):
        a = th.Assignment(cfg({'id': 'A', 'match': ['SAT*']}, {'id': 'B', 'match': ['SATNEWS', 'DX']},
                              {'id': 'C', 'match': ['DX*', 'SATNEWS']}, DIV))
        self.assertEqual(a.theme_of('SATNEWS'), 'A', 'the first theme, even by prefix')
        self.assertEqual(a.theme_of('dx'), 'B')
        self.assertEqual(a.theme_of('DXNEWS'), 'C')
        self.assertEqual(a.theme_of('QTC'), 'DIVERS')
        self.assertTrue(a.is_assigned('DXNEWS'))
        b = th.Assignment(cfg({'id': 'X', 'match': ['QRP', '@LOCAL']}, {'id': 'Y', 'match': ['QRP', 'TEST']}, DIV),
                          local=['TEST'])
        self.assertEqual((b.theme_of('QRP'), b.theme_of('TEST')), ('X', 'X'), 'the same rubric twice: the first')
        self.assertFalse(a.is_assigned('QTC'))

    def test_local_entry(self):
        a = th.Assignment(cfg({'id': 'LOKAL', 'match': ['@LOCAL']}, DIV), local=['test', 'POPTST'])
        self.assertEqual((a.theme_of('TEST'), a.theme_of('POPTST'), a.theme_of('OTHER')), ('LOKAL', 'LOKAL',
                                                                                          'DIVERS'))

    def test_default_may_have_rubrics_itself(self):
        a = th.Assignment(cfg(SAT, {'id': 'INFO', 'match': ['INFO']}, default='INFO'))
        self.assertEqual((a.theme_of('INFO'), a.theme_of('QTC')), ('INFO', 'INFO'))
        self.assertTrue(a.is_assigned('INFO'))
        self.assertFalse(a.is_assigned('QTC'))

    def test_no_themes(self):
        a = th.Assignment(None)
        self.assertFalse(a.on)
        self.assertEqual((a.theme_of('AMSAT'), a.is_assigned('AMSAT'), a.group({'AMSAT': 3}), a.unassigned(['X'])),
                         ('', False, [], []))

    def test_group(self):
        a = th.Assignment(cfg())
        got = a.group({'KEPS': 7, 'AMSAT': 80, 'QTC': 4, 'DXNEWS': 2, 'amsat2': 0})
        self.assertEqual(got, [
            {'id': 'SAT', 'label': 'Satellit', 'rubrics': [('AMSAT', 80), ('KEPS', 7)], 'count': 87, 'default': False},
            {'id': 'DX', 'label': '', 'rubrics': [('DXNEWS', 2)], 'count': 2, 'default': False},
            {'id': 'DIVERS', 'label': '', 'rubrics': [('AMSAT2', 0), ('QTC', 4)], 'count': 4, 'default': True}])
        self.assertEqual(a.group([('KEPS', 1)])[0]['id'], 'SAT')
        self.assertEqual(a.unassigned(['QTC', 'AMSAT', 'qtc', '']), ['QTC'])

    def test_theme_lookup(self):
        a = th.Assignment(cfg())
        self.assertEqual(a.theme('sat')['label'], 'Satellit')
        self.assertEqual(a.theme('NONE'), {})

    def test_load_500_rubrics_50_themes_64_patterns(self):
        """ the live size x10 with invented rubrics: 50 themes of 64 patterns, half of them prefixes """
        themes = [{'id': f'T{n}', 'match': [f'R{n}X{m}' if m % 2 else f'P{n}Y{m}*'[:8] for m in range(64)]}
                  for n in range(49)] + [DIV]
        a = th.Assignment(th.norm({'themes': themes, 'default': 'DIVERS'})[0])
        rubrics = {f'Q{n:04d}': n for n in range(500)}
        start = time.perf_counter()
        a.group(rubrics)
        self.assertLess(time.perf_counter() - start, 0.5)
        self.assertEqual(a.theme_of('R48X63'), 'T48')


class UnassignedList(unittest.TestCase):
    """ KOORDINATION>BBS-212: one warning per rubric, a counter, kept over a restart, one summary on switching on """
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.now = 1_800_000_000
        self.a = th.Assignment(cfg())
        self.asked = []

    def newest(self, rubric):
        self.asked.append(rubric)
        return f'{rubric}1_MD2BBS', 'MD2BBS.#HH.DEU.EU'

    def make(self):
        return th.Unassigned(self.dir, clock=lambda: self.now)

    def test_switching_on_gives_one_summary_then_one_warning_per_new_rubric(self):
        u = self.make()
        self.assertEqual(u.sync(self.a, {'AMSAT': 3, 'QTC': 2, 'XYZ': 1}, self.newest), ([], 2))
        self.assertEqual(self.asked, [], 'the summary asks the DB for nothing')
        self.assertEqual(u.sync(self.a, {'AMSAT': 3, 'QTC': 2, 'XYZ': 1}, self.newest), ([], 0))
        warn, summary = u.sync(self.a, {'QTC': 3, 'XYZ': 1, 'NEU': 1}, self.newest)
        self.assertEqual((warn, summary), ([('NEU', 'NEU1_MD2BBS', 'MD2BBS')], 0))
        self.assertEqual(u.sync(self.a, {'QTC': 4, 'XYZ': 1, 'NEU': 5}, self.newest), ([], 0), 'only counts now')
        self.assertEqual({r['rubric']: r['n'] for r in u.rows()}, {'QTC': 4, 'XYZ': 1, 'NEU': 5})

    def test_kept_over_a_restart(self):
        u = self.make()
        u.sync(self.a, {'QTC': 1}, self.newest)
        u.sync(self.a, {'QTC': 1, 'NEU': 1}, self.newest)
        self.assertTrue(u.save(force=True))
        self.assertEqual(os.stat(os.path.join(self.dir, th.FILE_NAME)).st_mode & 0o777, 0o600)
        u = self.make()
        self.assertEqual(u.sync(self.a, {'QTC': 2, 'NEU': 1}, self.newest), ([], 0), 'no warning again, no summary')
        self.assertIn('NEU', u)

    def test_assigned_or_gone_leaves_and_warns_again(self):
        u = self.make()
        u.sync(self.a, {}, self.newest)
        u.sync(self.a, {'QTC': 1, 'KEPSX': 1}, self.newest)
        a2 = th.Assignment(cfg(dict(SAT, match=['AMSAT', 'KEPS*']), DX, DIV))
        self.assertEqual(u.sync(a2, {'QTC': 1, 'KEPSX': 1}, self.newest), ([], 0))
        self.assertNotIn('KEPSX', u)
        self.assertEqual(u.sync(a2, {'KEPSX': 1}, self.newest), ([], 0))
        self.assertNotIn('QTC', u, 'no bulletin left')
        warn, _s = u.sync(a2, {'QTC': 1}, self.newest)
        self.assertEqual([w[0] for w in warn], ['QTC'], 'back without a theme: a new warning')

    def test_themes_off_clears_and_next_on_is_a_summary(self):
        u = self.make()
        u.sync(self.a, {'QTC': 1}, self.newest)
        self.assertEqual(u.sync(th.Assignment(None), {'QTC': 1}, self.newest), ([], 0))
        self.assertEqual(u.rows(), [])
        self.assertEqual(u.sync(self.a, {'QTC': 1, 'NEU': 1}, self.newest), ([], 2))

    def test_limits_and_bad_values(self):
        u = self.make()
        u.sync(self.a, {}, self.newest)
        counts = {f'R{n}': 1 for n in range(th.UNASSIGNED_MAX + 5)}
        counts.update({'A B': 1, 'ZERO': 0, '': 3})
        warn, _s = u.sync(self.a, counts, self.newest)
        self.assertEqual(len(warn), th.UNASSIGNED_MAX)
        self.assertEqual(len(u.rows()), th.UNASSIGNED_MAX)
        self.assertNotIn('ZERO', u)
        u = th.Unassigned(persist=False)
        u.sync(self.a, {}, None)
        warn, _s = u.sync(self.a, {'Q': 1}, lambda r: ('B' * 40 + '<x>', 'md2bbs\n.#HH'))
        self.assertEqual(warn, [('Q', 'B' * th.TEXT_MAX, 'MD2BBS')])
        with self.assertLogs('BBS', 'WARNING'):
            warn, _s = u.sync(self.a, {'Q': 1, 'W': 1}, lambda r: 1 / 0)
        self.assertEqual(warn, [('W', '', '')], 'the warning goes out without the bulletin')

    def test_full_list_one_summary_a_day_kept_over_a_restart(self):
        """ SECURITY>BBS-101 SOLL 1: 500 made-up rubrics of a foreign box flood neither the log nor the notes """
        u = self.make()
        u.sync(self.a, {}, self.newest)
        counts = {f'R{n}': 1 for n in range(th.UNASSIGNED_MAX + 7)}
        counts.update({'A B': 1, 'TOOLONGRUB': 1, 'ÄÖ': 2})
        warn, _s = u.sync(self.a, counts, self.newest)
        self.assertEqual((len(warn), u.over, u.invalid), (th.UNASSIGNED_MAX, 7, 3))
        self.assertEqual(len(self.asked), th.UNASSIGNED_MAX, 'no lookup for a rubric left out')
        self.assertEqual(u.full_notice(), 7)
        self.assertEqual(u.full_notice(), 0, 'once a day')
        counts['R999'] = 1
        self.assertEqual(u.sync(self.a, counts, self.newest), ([], 0), 'full: no single warning')
        self.assertEqual((u.over, u.full_notice()), (8, 0))
        u.save(force=True)
        u = self.make()
        u.sync(self.a, counts, self.newest)
        self.assertEqual(u.full_notice(), 0, 'kept over a restart')
        self.now += 86400
        self.assertEqual(u.full_notice(), 8, 'the next day again')
        kept = {r['rubric'] for r in u.rows()}
        first_out = sorted(r for r in counts if r.startswith('R') and r not in kept)[0]
        del counts['R0']
        self.assertEqual([w[0] for w in u.sync(self.a, counts, self.newest)[0]], [first_out], 'room again: a warning')
        u.sync(self.a, {'QTC': 1}, self.newest)
        self.assertEqual((u.over, u.full_notice()), (0, 0))

    def test_broken_or_too_big_file_set_aside(self):
        path = os.path.join(self.dir, th.FILE_NAME)
        for content in ('{not json', json.dumps(['x']), ' ' * (th.FILE_MAX + 1)):
            with open(path, 'w') as f:
                f.write(content)
            with self.assertLogs('BBS', 'WARNING'):
                u = self.make()
            self.assertEqual(u.rows(), [])
            self.assertTrue(os.path.exists(path + '.bad'))
            self.assertFalse(os.path.exists(path))

    def test_foreign_entries_dropped_on_load(self):
        with open(os.path.join(self.dir, th.FILE_NAME), 'w') as f:
            json.dump({'r': {'QTC': {'n': 2, 'first': 1, 'last': 2, 'bid': 'B1', 'box': 'MD2BBS'}, 'a b': {},
                             'X': 'y', 'Y': {'n': 'many'}}, 'on': True}, f)
        u = self.make()
        self.assertEqual([r['rubric'] for r in u.rows()], ['QTC'])
        self.assertEqual(u.sync(self.a, {'QTC': 2, 'NEU': 1}, self.newest)[0][0][0], 'NEU', 'on was kept')

    def test_save_once_a_minute(self):
        u = self.make()
        u.sync(self.a, {'QTC': 1}, self.newest)
        self.assertTrue(u.save())
        u.sync(self.a, {'QTC': 2}, self.newest)
        self.assertFalse(u.save())
        self.now += th.SAVE_EVERY_S
        self.assertTrue(u.save())
        self.assertFalse(u.save(), 'nothing changed')
        self.assertFalse(th.Unassigned('', persist=True).save(force=True), 'no folder: memory only')


class CheckAndK1(unittest.TestCase):
    def test_check_general_refuses_bad_themes(self):
        base = {'user': 'MD1BOX'}
        errors, _w = chk.check_general(dict(base))
        self.assertNotIn('bl_themes', [e[0] for e in errors])
        errors, _w = chk.check_general(dict(base, bl_themes=None))
        self.assertNotIn('bl_themes', [e[0] for e in errors])
        errors, _w = chk.check_general(dict(base, bl_themes=cfg(SAT, DX)))
        self.assertIn(('bl_themes', 'bbs_err_themes_default', 'DIVERS'), errors)
        errors, _w = chk.check_general(dict(base, bl_themes=th.factory()))
        self.assertNotIn('bl_themes', [e[0] for e in errors])

    def test_errors_go_to_the_general_tab(self):
        from gui.bbs_gui.bbs_settings import bbs_settings_save as save
        _got, errors = th.norm(cfg(SAT, {'id': 'DX', 'match': ['D X']}, DIV))
        self.assertEqual(save.tab_of(errors[0][0]), 'general_settings')

    def test_kept_box_has_no_themes_new_install_the_factory(self):
        self.assertIsNone(k1.new_key({}, 'bl_themes'))
        self.assertIsNone(k1.new_key({'bl_themes': {'themes': 'x'}}, 'bl_themes'), 'not valid: the old value')
        self.assertEqual(k1.new_key({'bl_themes': cfg()}, 'bl_themes')['default'], 'DIVERS')
        new = k1.factory_new_install({})
        self.assertEqual(new['bl_themes'], th.factory())
        self.assertNotIn('bl_themes', k1.factory_new_partner({}))
        self.assertIn('bl_themes', k1.missing_keys({}, 'box'))     # other box keys may follow (T3 R80)

    def test_first_start_writes_the_factory_themes(self):
        from cfg import popt_config as pc
        conf = object.__new__(type(pc.POPT_CFG))
        conf._config = {'bbs_main': {'user': 'NOCALL'}}
        conf._factory_new_install()
        self.assertEqual(conf._config['bbs_main']['bl_themes'], th.factory())
        conf._config = {}
        conf._factory_new_install()             # no BBS part: nothing, no error
        self.assertEqual(conf._config, {})


class Wiring(unittest.TestCase):
    """ the BBS cron step: once a minute, one warning per rubric in the BBS log, the event log and notify """
    def setUp(self):
        from unittest import mock
        from bbs import bbs_main
        from tests import test_bbs_status as ts
        self.mock = mock
        self.box = ts.bare_bbs()
        self.box._pms_cfg = dict(self.box._pms_cfg, bl_themes=cfg(), local_theme=['TEST'])
        self.box._themes_unassigned = th.Unassigned(persist=False)
        self.rubrics = [('AMSAT', 3), ('QTC', 2)]
        self.box._db = mock.Mock()
        self.box._db.bbs_web_rubrics.side_effect = lambda *a, **k: list(self.rubrics)
        self.box._db.bbs_web_in_page.side_effect = lambda typ, to_call, **k: [
            (9, f'{to_call}9_MD2BBS', 'MD5USR', 'MD2BBS.#HH.DEU.EU', to_call, 'DL', 'x', 1, 0, 0, 1)]
        self.box._port_handler = mock.Mock()
        self.published = []
        p = mock.patch('core.notify.publish', side_effect=lambda *a, **k: self.published.append((a, k)))
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.object(bbs_main, 'BBS_LOG')
        self.log = p.start()
        self.addCleanup(p.stop)

    def run_task(self, now):
        return self.box._themes_task(now)

    def test_full_list_one_summary_line(self):
        self.run_task(1000)
        self.run_task(1030)
        self.published.clear()
        self.log.reset_mock()
        self.rubrics = [(f'R{n}', 1) for n in range(th.UNASSIGNED_MAX + 3)] + [('A-B', 4)]
        self.assertEqual(len(self.run_task(1090)), th.UNASSIGNED_MAX, 'QTC left (no bulletin): 500 places')
        lines = [c[0][0] for c in self.log.warning.call_args_list]
        self.assertEqual(sum('3 more rubrics have no theme, the list of 500 is full' in x for x in lines), 1)
        self.assertEqual([a[1]['key'] for a in self.published][-1], 'theme_full')
        self.published.clear()
        self.log.reset_mock()
        self.rubrics.append(('R9999', 1))
        self.assertEqual(self.run_task(1150), [])
        self.assertEqual((self.published, self.log.warning.call_args_list), ([], []), 'once a day')

    def test_summary_then_one_warning_per_rubric_once_a_minute(self):
        self.assertEqual(self.run_task(1000), [], 'the first call only sets the time')
        self.assertEqual(self.run_task(1029), [])
        self.box._db.bbs_web_rubrics.assert_not_called()
        self.assertEqual(self.run_task(1030), [])                       # switched on: the summary
        self.assertIn('1 rubrics have no theme', self.log.warning.call_args[0][0])
        self.assertEqual(self.published[-1][0][0], 'bbs_theme')
        self.rubrics.append(('NEU', 1))
        self.assertEqual(self.run_task(1060), [], 'not yet a minute')
        self.assertEqual(self.run_task(1090), [('NEU', 'NEU9_MD2BBS', 'MD2BBS')])
        self.assertIn('Bulletin NEU9_MD2BBS / rubric NEU has no theme (-> DIVERS), from MD2BBS',
                      self.log.warning.call_args[0][0])
        (cat, text), kw = self.published[-1]
        self.assertEqual((cat, kw['detail'], kw['key']), ('bbs_theme', 'NEU9_MD2BBS MD2BBS', 'theme_NEU'))
        self.assertNotIn('MD2BBS', text, 'foreign calls only in the detail')
        events = self.box.get_events(kinds='theme')['events']
        self.assertEqual([e['severity'] for e in events], ['warn', 'warn'])
        self.assertEqual(events[-1]['bid'], 'NEU9_MD2BBS')
        self.box._port_handler.ui_events.publish.assert_called_with('bbs_changed', what='themes')
        n = len(self.published)
        self.assertEqual(self.run_task(1150), [])
        self.assertEqual(len(self.published), n, 'no warning twice')

    def test_without_themes_no_db_no_warning(self):
        self.box._pms_cfg.pop('bl_themes')
        self.run_task(0)
        self.assertEqual(self.run_task(100), [])
        self.box._db.bbs_web_rubrics.assert_not_called()
        self.assertEqual(self.published, [])

    def test_local_rubrics_and_cache_follow_the_config(self):
        a1 = self.box.get_themes()
        self.assertIs(self.box.get_themes(), a1)
        self.box._pms_cfg = dict(self.box._pms_cfg, bl_themes=cfg({'id': 'LOKAL', 'match': ['@LOCAL']}, DIV))
        a2 = self.box.get_themes()
        self.assertIsNot(a2, a1)
        self.assertEqual(a2.theme_of('TEST'), 'LOKAL')
        self.box._pms_cfg['local_theme'] = ['POPTST']
        self.assertEqual(self.box.get_themes().theme_of('POPTST'), 'LOKAL')

    def test_notify_error_does_not_stop_the_step(self):
        self.mock.patch.stopall()
        from bbs import bbs_main
        p = self.mock.patch('core.notify.publish', side_effect=RuntimeError('x'))
        p.start()
        self.addCleanup(p.stop)
        p = self.mock.patch.object(bbs_main, 'BBS_LOG')
        p.start()
        self.addCleanup(p.stop)
        self.run_task(0)
        self.run_task(100)
        self.rubrics.append(('NEU', 1))
        self.assertEqual(len(self.run_task(200)), 1)

    def test_close_saves_the_list(self):
        box = self.box
        box._themes_unassigned = self.mock.Mock()
        for name in ('_finish_fwd_check_backlog', '_save_bbs_statistic', '_speed_store_flush', '_fwdneg_flush'):
            setattr(box, name, lambda *a: None)
        box.close()
        box._themes_unassigned.save.assert_called_once_with(True)

class Lt(unittest.TestCase):
    """ CLI LT [<no>|<id>|ALL] (F1): 7-bit, <= 79 columns, header in one line, no address """
    COUNTS = {'AMSAT': 80, 'KEPS': 7, 'SATNEWS': 3, 'DX': 120, 'DXNEWS': 85, 'QTC': 4, 'XYZ': 1,
              'AFU': 1, 'AFU2': 2, 'AFU3': 3, 'AFU4': 4, 'AFU5': 5, 'AFU6': 6, 'AFU7': 7, 'AFU8': 8, 'AFU9': 9}

    def a(self):
        return th.Assignment(cfg(SAT, {'id': 'AFU', 'label': 'Amateurfunk allgemein', 'match': ['AFU*']},
                                 {'id': 'EMPTY', 'label': 'Leer', 'match': ['NONE']}, DX, DIV))

    def check(self, lines):
        for line in lines:
            self.assertLessEqual(len(line), 79, line)
            self.assertTrue(all(' ' <= c <= '~' for c in line), line)
            self.assertNotIn('192.0.2', line)

    def test_overview(self):
        lines = th.format_lt(self.a(), self.COUNTS, box='md1box', text_of={'bbs_theme_divers': 'Divers'}.get,
                             unassigned=2)
        self.check(lines)
        self.assertEqual(lines[0], 'Bulletin themes of MD1BOX - 4 themes, 16 rubrics, 345 bulletins')
        self.assertEqual(lines[1], ' No Theme                 Bull  Rubrics')
        self.assertEqual(lines[3], ' 1  Satellit                90  AMSAT KEPS SATNEWS')
        self.assertEqual(lines[4], ' 2  Amateurfunk allgeme~    45  AFU AFU2 AFU3 AFU4 AFU5 AFU6 AFU7 AFU8 AFU9')
        self.assertEqual(lines[5], ' 4  DX                     205  DX DXNEWS')
        self.assertEqual(lines[6], ' 5* Divers                   5  QTC XYZ')
        self.assertNotIn('Leer', '\n'.join(lines), 'a theme without bulletins only with ALL')
        self.assertEqual(lines[-2], '* default theme: 2 rubrics have no theme of their own')
        self.assertEqual(lines[-1], th.CLI_HINT)

    def test_long_rubric_list_cut_with_plus(self):
        counts = {f'RUB{n:05d}': 1 for n in range(30)}
        lines = th.format_lt(th.Assignment(cfg({'id': 'R', 'match': ['RUB*']}, DIV)), counts)
        self.check(lines)
        self.assertRegex(lines[3], r'^ 1  R +30  RUB00000 RUB00001 .* \+\d+$')
        shown = len(lines[3].split('  ')[-1].split()) - 1
        self.assertEqual(int(lines[3].rsplit('+', 1)[1]), 30 - shown)

    def test_all_shows_empty_themes(self):
        lines = th.format_lt(self.a(), self.COUNTS, arg='all')
        self.assertIn(' 3  Leer                     0', lines)

    def test_one_theme_by_number_or_id(self):
        for arg in ('1', 'sat'):
            lines = th.format_lt(self.a(), self.COUNTS, arg=arg)
            self.check(lines)
            self.assertEqual(lines[0], 'Theme 1 Satellit (SAT) - 3 rubrics, 90 bulletins')
            self.assertEqual(lines[1], 'AMSAT       80  KEPS         7  SATNEWS      3')
        lines = th.format_lt(self.a(), self.COUNTS, arg='2')
        self.assertEqual(len(lines), 1 + 3 + 1, 'four cells a line')
        lines = th.format_lt(self.a(), self.COUNTS, arg='5')
        self.assertIn('Default theme', lines[1])
        self.assertEqual(th.format_lt(self.a(), self.COUNTS, arg='3')[1], '(no bulletins)')
        for arg in ('9', 'NOPE', '0'):
            self.assertEqual(th.format_lt(self.a(), self.COUNTS, arg=arg),
                             [f'LT: no theme {arg} - LT shows the list'])

    def test_without_themes_all_rubrics(self):
        lines = th.format_lt(th.Assignment(None), {'QTC': 4, 'AMSAT': 80}, box='MD1BOX')
        self.check(lines)
        self.assertEqual(lines[:2], ['No bulletin themes set up at MD1BOX - 2 rubrics, 84 bulletins',
                                     'AMSAT       80  QTC          4'])

    def test_labels_transliterated_and_cut(self):
        a = th.Assignment(cfg({'id': 'WX', 'label': 'Wetter für Grünstädter Füchse', 'match': ['WX']}, DIV))
        lines = th.format_lt(a, {'WX': 2})
        self.check(lines)
        self.assertIn(' 1  Wetter fuer Gruenst~     2  WX', lines)
        a = th.Assignment(cfg({'id': 'RU', 'label': 'Погода', 'match': ['WX']}, DIV))
        self.check(th.format_lt(a, {'WX': 2}))

    def test_cli_command(self):
        from unittest import mock
        from cli.cli_frontends import cliBOX
        cli_box = cliBOX.BoxCLI.__new__(cliBOX.BoxCLI)
        cli_box._logTag = 'T '
        bbs = mock.Mock()
        bbs.themes_lt.return_value = ['a', 'b']
        cli_box._port_handler = mock.Mock(get_bbs=mock.Mock(return_value=bbs))
        cli_box._getTabStr_CLI = lambda k: k
        for raw, arg in (([], ''), (['sat'], 'sat'), (['2', 'x'], '2')):
            cli_box._parameter = raw
            with mock.patch.object(cli_box, '_decode_param', create=True):
                self.assertEqual(cli_box._cmd_box_lt(), '\ra\rb\r\r')
            self.assertEqual(bbs.themes_lt.call_args[0][0], arg)
        cli_box._parameter = ['X' * 13]
        with mock.patch.object(cli_box, '_decode_param', create=True):
            self.assertEqual(cli_box._cmd_box_lt(), 'box_parameter_error')
        bbs.themes_lt.side_effect = RuntimeError('db')
        cli_box._parameter = []
        with mock.patch.object(cli_box, '_decode_param', create=True), self.assertLogs(level='ERROR'):
            self.assertIn('not available', cli_box._cmd_box_lt())

    def test_box_reads_visible_bulletins(self):
        from unittest import mock
        from tests import test_bbs_status as ts
        box = ts.bare_bbs()
        box._pms_cfg = dict(box._pms_cfg, bl_themes=cfg())
        box._db = mock.Mock()
        box._db.bbs_web_rubrics.return_value = [('AMSAT', 3)]
        lines = box.themes_lt('')
        box._db.bbs_web_rubrics.assert_called_once_with('B', exclude_flags=('DL', 'H'), limit=1000)
        self.assertIn(' 1  Satellit                 3  AMSAT', lines)

    def test_rights_and_help(self):
        from cli import cli_const as cc
        self.assertIn('LT', cc.CLI_DEF_CMD_ALL)
        self.assertIn('LT', cc.CLI_GUEST_CMDS)
        self.assertNotIn('LT', cc.CLI_TELNET_GUEST_CMDS)
        v23 = [e for e in cc.CLI_RIGHTS_MIGRATION if e[0] == 23]      # R83-2: later versions follow it
        self.assertEqual(v23, [(23, 'no_login', ['LT'], ('basic', 'extended', 'guest'))])
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        for lang in ('de', 'en'):
            with open(os.path.join(here, 'data', 'help', lang, 'lt.txt'), encoding='utf-8') as f:
                text = f.read()
            self.assertTrue(all(len(line) <= 79 for line in text.splitlines()), lang)
            self.assertIn('@syntax LT', text)
        from cfg.string_tab_bbs import STR_TABLE_BBS
        self.assertEqual(len(STR_TABLE_BBS['cmd_lt']), 11)
        self.assertTrue(all(len(t) <= 73 for t in STR_TABLE_BBS['cmd_lt']))


class Preview(unittest.TestCase):
    """ bbs.themes_preview (sketch 4.2/4.3): the dialog's lists for an unsaved value, computed in the core """
    COUNTS = {'AMSAT': 80, 'KEPS': 7, 'SATNEWS': 3, 'DXNEWS': 85, 'QTC': 4, 'ALLE': 2, 'TEST': 1}

    def value(self):
        return {'themes': [dict(SAT, match=['SAT*', 'AMSAT', 'KEPS', 'ALLE']), dict(DX, match=['DX*', 'SATNEWS']),
                           {'id': 'LOKAL', 'label': '', 'match': ['@LOCAL']}, DIV], 'default': 'DIVERS'}

    def test_lists_hits_and_lost_entries(self):
        rows = [{'rubric': 'QTC', 'first': 100, 'last': 200, 'bid': '9_MD2BBS', 'box': 'MD2BBS', 'n': 4}]
        got = th.preview(self.value(), self.COUNTS, local=['TEST'], unassigned_rows=rows, hidden=['ALLE'],
                         group_of=lambda tid: f'bbs.{tid.lower()}')
        self.assertTrue(got['ok'])
        self.assertEqual((got['rubrics'], got['bulletins'], got['default']), (7, 182, 'DIVERS'))
        sat, dx, lokal, div = got['themes']
        self.assertEqual((sat['pos'], sat['group'], sat['count']), (1, 'bbs.sat', 92))
        self.assertEqual([(r['rubric'], r['hidden']) for r in sat['rubrics']],
                         [('ALLE', True), ('AMSAT', False), ('KEPS', False), ('SATNEWS', False)])
        self.assertEqual(sat['entries'][0], {'entry': 'SAT*', 'hits': ['SATNEWS'], 'more': 0, 'lost_to': []})
        self.assertEqual(dx['entries'][1], {'entry': 'SATNEWS', 'hits': [], 'more': 0, 'lost_to': ['SAT']},
                         'a later exact entry loses to an earlier prefix: the dialog shows it grey')
        self.assertEqual([r['rubric'] for r in lokal['rubrics']], ['TEST'])
        self.assertEqual(lokal['entries'][0]['hits'], ['TEST'])
        self.assertTrue(div['default'])
        self.assertEqual([r['rubric'] for r in div['rubrics']], ['QTC'])
        self.assertEqual(got['free'], [{'rubric': 'QTC', 'count': 4, 'first': 100, 'last': 200, 'bid': '9_MD2BBS',
                                        'box': 'MD2BBS'}])

    def test_errors_and_no_themes(self):
        got = th.preview({'themes': [{'id': 'a b', 'label': '', 'match': []}], 'default': 'a b'}, {})
        self.assertFalse(got['ok'])
        self.assertTrue(all(e[0] == 'bl_themes' for e in got['errors']))
        got = th.preview(None, {'QTC': 1, 'AMSAT': 2})
        self.assertEqual((got['ok'], got['on'], got['themes']), (True, False, []))
        self.assertEqual([r['rubric'] for r in got['free']], ['AMSAT', 'QTC'])

    def test_many_hits_cut(self):
        counts = {f'SAT{n:03d}': 1 for n in range(30)}
        entry = th.preview(cfg(SAT, DIV), counts)['themes'][0]['entries'][2]
        self.assertEqual((len(entry['hits']), entry['more']), (th.PREVIEW_HITS, 10))

    def test_center_rows(self):
        rows = [{'rubric': 'AMSAT', 'count': 3}, {'rubric': b'QTC', 'count': 1}, {'rubric': 'DXNEWS', 'count': 2}]
        got = th.center_rows(rows, th.Assignment(cfg(SAT, DX, DIV)))
        self.assertEqual([(r['theme'], r['theme_pos'], r['theme_label'], r['theme_default']) for r in got],
                         [('SAT', 1, 'Satellit', False), ('DIVERS', 3, '', True), ('DX', 2, '', False)])
        self.assertEqual(got[1]['rubric'], b'QTC', 'the row itself unchanged')
        self.assertEqual(th.center_rows(rows, th.Assignment(None)), rows, 'without themes as before')

    def test_box_and_facade(self):
        from unittest import mock
        from tests import test_bbs_status as ts
        from bbs import bbs_ui_port_settings as ps
        from core.ui_port.jobs import JobFailed
        box = ts.bare_bbs()
        box._pms_cfg = dict(box._pms_cfg, local_theme=['TEST'])
        box._db = mock.Mock()
        box._db.bbs_web_rubrics.return_value = [('AMSAT', 3), ('QTC', 1)]
        core = mock.Mock(get_bbs=lambda: box)
        got = ps._themes_preview(core, cfg(SAT, DIV))
        self.assertEqual([t['id'] for t in got['themes']], ['SAT', 'DIVERS'])
        self.assertTrue(got['themes'][0]['group'].endswith('.sat'))
        ps._themes_preview(core, cfg(SAT, DIV))
        self.assertEqual(box._db.bbs_web_rubrics.call_count, 1, 'counts cached (SOLL 2)')
        box._db.bbs_web_rubrics.assert_called_with('B', exclude_flags=('DL', 'H'), limit=th.PREVIEW_RUBRICS)
        self.assertEqual(ps._themes_preview(core, {})['on'], False)
        big = {'themes': [{'id': 'X', 'label': '', 'match': ['A' * 70000]}], 'default': 'X'}
        with self.assertRaises(JobFailed):
            ps._themes_preview(core, big)
        from core.ui_port.queries import QUERIES
        entry = QUERIES['bbs.themes_preview']
        self.assertEqual((entry.role, entry.local_only), ('admin', True))

    def test_center_facade_gives_themes(self):
        from unittest import mock
        from bbs import bbs_center_facade as cf
        db = mock.Mock()
        db.bbs_web_rubrics.return_value = [('AMSAT', 3), ('QTC', 1)]
        box = mock.Mock(get_themes=lambda: th.Assignment(cfg(SAT, DIV)), get_db=lambda: db)
        reader = cf.BbsCenterRead.__new__(cf.BbsCenterRead)
        reader._get_bbs = lambda: box
        rows = reader._rubrics()
        self.assertEqual([(r['rubric'], r['theme']) for r in rows], [('AMSAT', 'SAT'), ('QTC', 'DIVERS')])


class Import(unittest.TestCase):
    """ step 2: FBB THEMES.SYS (format after DEV-TestBBS WISSEN_FBB.md 11, no source code) -> bl_themes """
    SYS = ('POUBELLE\n'
           'COMPUTER  LINUX  WIN*  *DIG\n'
           'SATELLITE\tAMSAT KEPS SAT* *SAT*\n'
           '\n'
           'DX DX QSL* *DX* dx\n'
           'ASSOCIATIONEN ARRL DARC\n'
           'Amateur-Funk AFU\n')

    def test_example(self):
        got = th.themes_parse(self.SYS)
        self.assertTrue(got['ok'], got)
        value = got['value']
        self.assertEqual(value['default'], 'POUBELLE', 'the line with the name alone is the catch-all')
        self.assertEqual([(t['id'], t['label'], t['match']) for t in value['themes']], [
            ('POUBELLE', '', []), ('COMPUTER', '', ['LINUX', 'WIN*']), ('SATELLITE', '', ['AMSAT', 'KEPS', 'SAT*']),
            ('DX', '', ['DX', 'QSL*']), ('ASSOCIATIONE', 'ASSOCIATIONEN', ['ARRL', 'DARC']),
            ('AMATEUR-FUNK', '', ['AFU'])])
        self.assertEqual(got['lines'], 6)
        text = '\n'.join(got['hints'])
        for part in ('line 2: *DIG left out', 'line 3: *SAT* left out', 'line 5: *DX* left out',
                     'line 6: name ASSOCIATIONEN -> id ASSOCIATIONE'):
            self.assertIn(part, text)
        self.assertEqual(th.norm(value)[1], [], 'the value passes the one check of bbs.cfg_apply')
        a = th.Assignment(value)
        self.assertEqual([a.theme_of(r) for r in ('SATXY', 'QSLMD', 'LINUX', 'ZZTEST')],
                         ['SATELLITE', 'DX', 'COMPUTER', 'POUBELLE'], 'as the run on the test box')

    def test_no_catch_all_and_duplicates(self):
        got = th.themes_parse('SAT AMSAT\nSAT KEPS\n')
        self.assertTrue(got['ok'])
        self.assertEqual([t['id'] for t in got['value']['themes']], ['SAT', 'SAT-2', 'DIVERS'])
        self.assertEqual(got['value']['default'], 'DIVERS')
        self.assertTrue(got['hints'][0].startswith('no catch-all line'))
        got = th.themes_parse('A\nB\n')
        self.assertEqual(got['value']['default'], 'A')
        self.assertIn('a second catch-all', got['hints'][0])

    def test_limits_are_errors(self):
        self.assertEqual(th.themes_parse('x' * (th.PARSE_BYTES_MAX + 1))['error'], 'bbs_err_themes_many')
        self.assertEqual(th.themes_parse('ä' * (th.PARSE_BYTES_MAX // 2 + 1))['ok'], False, 'bytes, not characters')
        many = ''.join(f'T{n} R{n}\n' for n in range(th.THEMES_MAX + 1))
        self.assertEqual(th.themes_parse(many)['error'], 'bbs_err_themes_many')
        wide = 'W ' + ' '.join(f'R{n}' for n in range(th.MATCH_MAX + 1))
        self.assertEqual(th.themes_parse(wide)['error'], 'bbs_err_themes_match_many')
        self.assertEqual(th.themes_parse('\n \n')['ok'], False)
        self.assertEqual(th.themes_parse('')['error'], 'bbs_err_themes_form')

    def test_hints_short_and_few(self):
        text = 'X ' + ' '.join('*' + 'Q' * 40 for _ in range(30)) + '\n\x1b[31mBÖSE\x00 AFU\n'
        got = th.themes_parse(text)
        self.assertTrue(got['ok'])
        self.assertLessEqual(len(got['hints']), th.PARSE_HINTS_MAX + 1)
        self.assertEqual(got['hints'][-1], '... more hints left out')
        self.assertTrue(all(len(h) <= th.PARSE_HINT_TEXT and h.isprintable() and h.isascii() for h in got['hints']))
        self.assertTrue(all(t['label'].isprintable() for t in got['value']['themes']))

    def test_latin1_file_and_facade(self):
        from bbs import bbs_ui_port_settings as ps
        got = th.themes_parse('Ger\xe4te GERAET\n'.encode('latin-1'))
        self.assertEqual(got['value']['themes'][0]['id'], 'GERAETE')
        self.assertEqual(ps._themes_parse(None, 'DIVERS\nSAT AMSAT\n')['value']['default'], 'DIVERS')
        from core.ui_port.queries import QUERIES
        entry = QUERIES['bbs.themes_parse']
        self.assertEqual((entry.role, entry.local_only), ('admin', True))


if __name__ == '__main__':
    unittest.main()
