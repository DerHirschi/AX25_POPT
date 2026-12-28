"""
TW-P147-6 (KOORDINATION>TNC-34, R75): the converse window always gets a picture. converse.win_state /
converse.win_view of a big converse (x10: 250 local + 250 remote users) went over RESULT_MAX_BYTES; the slow job
refused it, and the window had no picture, also locally. converse_ui_port.fit() makes it smaller (link history
first, then dests, remote users, channels, local users last) and says in 'cut' what is left out; the window's
statistics page shows the real totals and the count left out. x1 (25 + 25 users, 20 channels, 5 links) stays
whole. Counter check: red on aa54c7a6c from x10 (JobFailed 'result too large'). Calls MD<n>xxx, invented.
"""
import time
import unittest
from types import SimpleNamespace

import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
from converse import converse_ui_port as cup
from core.ui_port.queries import RESULT_MAX_BYTES, _sized
from gui.converse_win import model

FACTORS = (1, 10, 20, 50)
BASE = {'local': 25, 'remote': 25, 'channels': 20, 'links': 5}


def call(i):
    return f'MD{i % 10}{chr(65 + i // 260 % 26)}{chr(65 + i // 10 % 26)}{chr(65 + i % 26)}'


class Conv:
    """ a running converse as collect() reads it (engine.snapshot in the form of converse/engine.py) """

    def __init__(self, factor):
        local, remote = BASE['local'] * factor, BASE['remote'] * factor
        channels, links = BASE['channels'] * factor, BASE['links'] * factor
        users = [{'name': call(i).lower(), 'call': call(i), 'nick': f'Nick{i}', 'host': 'md1own',
                  'channel': i % channels, 'channels': sorted({i % channels, 0}), 'ops': [], 'since': 1.7e9,
                  'idle': 12.0, 'away': False, 'encoding': 'CP437', 'sysop': i == 0, 'rx': i, 'tx': i,
                  'dropped': 0} for i in range(local)]
        remote_users = [{'name': call(5000 + i).lower(), 'host': f'md{i % 10}cnv', 'nick': f'R{i}',
                         'channels': [i % channels], 'ops': [], 'away': False, 'operator': False,
                         'via': f'link{i % links}'} for i in range(remote)]
        chans = [{'number': c, 'flags': '', 'topic': f'Topic of channel {c}: packet radio round', 'topic_set': True,
                  'topic_by': 'md1own', 'topic_time': 1.7e9, 'members': local // channels} for c in range(channels)]
        link_snap = [{'id': f'link{k}', 'peer': f'link{k}', 'name': f'link{k}', 'state': 'up', 'users': 1,
                      'lines_rx': 1, 'lines_tx': 1, 'dropped': 0} for k in range(links)]
        self.snap = {'hostname': 'md1own', 'uptime': 3600.0, 'closed': False, 'stats': {'lines': 1000},
                     'users': users, 'channels': chans, 'remote_users': remote_users, 'links': link_snap,
                     'dests': [{'name': f'md{d % 10}cnv{d}', 'via': f'link{d % links}', 'hops': d % 5}
                               for d in range(remote // 2 + 1)]}
        self.engine = SimpleNamespace(snapshot=lambda: self.snap, _clock=lambda: 1.7e9)
        self._rows = [{'name': f'link{k}', 'host': f'cnv{k}.example', 'port': 3600, 'state': 'up'}
                      for k in range(links)]

    def link_rows(self):
        return self._rows

    def host_status(self):
        return {'hostname': 'md1own', 'up': len(self._rows)}

    def conditions(self):
        return []

    def link_history(self, name):
        return [{'time': 1.7e9 + n, 'event': 'up'} for n in range(50)]

    def guard_state(self):
        return {}

    def roles(self):
        return {'admins': [], 'chanops': []}


def core_of(factor):
    conv = Conv(factor)
    return SimpleNamespace(get_loConverse=lambda: conv), conv


class AlwaysAPicture(unittest.TestCase):
    def test_every_factor_fits(self):
        for factor in FACTORS:
            core, _conv = core_of(factor)
            for name, fnc in (('converse.win_state', cup._win_state), ('converse.win_view', cup._win_view)):
                with self.subTest(factor=factor, name=name):
                    start = time.monotonic()
                    pic = _sized(name, fnc(core))          # counter check: JobFailed 'too large' on aa54c7a6c
                    self.assertLess(time.monotonic() - start, 5.0)
                    self.assertLessEqual(cup._wire_size(pic), cup.PICTURE_MAX_BYTES)
                    self.assertLessEqual(cup.PICTURE_MAX_BYTES, RESULT_MAX_BYTES)
                    self.assertTrue(pic['snapshot']['users'], 'local users are always seen')
                    self.assertTrue(pic['rows'])

    def test_x1_whole(self):
        core, conv = core_of(1)
        pic = cup._win_state(core)
        self.assertEqual(pic['cut'], {})
        self.assertEqual(len(pic['snapshot']['users']), 25)
        self.assertEqual(len(pic['snapshot']['remote_users']), 25)
        self.assertEqual(len(pic['history']['link0']), 50)

    def test_order_of_cutting(self):
        """ history first; a later list is cut only when the earlier ones are empty; counts add up """
        for factor in FACTORS[1:]:
            core, conv = core_of(factor)
            pic = cup._win_state(core)
            cut, snap = pic['cut'], pic['snapshot']
            with self.subTest(factor=factor, cut=cut):
                self.assertIn('history', cut)
                for name in cup.CUT_LISTS:
                    self.assertEqual(len(snap[name]) + cut.get(name, 0), len(conv.snap[name]), name)
                names = [n for n in cup.CUT_LISTS if n in cut]
                for earlier in cup.CUT_LISTS[:cup.CUT_LISTS.index(names[-1])] if names else ():
                    self.assertEqual(snap[earlier], [], earlier)
                kept = [len(v) for v in pic['history'].values()]
                self.assertTrue(all(k in cup.HISTORY_KEEP for k in kept), kept)
            self.assertEqual(len(conv.snap['users']), BASE['local'] * factor)      # the converse itself untouched

    def test_view_stays_redacted(self):
        core, _conv = core_of(20)
        pic = cup._win_view(core)
        self.assertTrue(all('host' not in r for r in pic['rows']))
        self.assertTrue(all('host' not in u for u in pic['snapshot']['users']))

    def test_fit_never_raises(self):
        self.assertIsNone(cup.fit(None))
        self.assertEqual(cup.fit({'snapshot': 'odd', 'history': 3}, limit=1)['snapshot'], 'odd')
        broken = {'snapshot': {'users': [object()]}}
        self.assertIs(cup.fit(broken, limit=1)['snapshot']['users'][0], broken['snapshot']['users'][0])


class Window(unittest.TestCase):
    """ the statistics page: real totals and the count left out (none for a whole picture) """

    def tr(self, key):
        return key

    def test_totals_and_cut_row(self):
        core, conv = core_of(50)
        pic = cup._win_state(core)
        rows = dict(model.stat_rows(pic, self.tr))
        self.assertEqual(rows['cw_st_users'], f"{BASE['local'] * 50} / {BASE['remote'] * 50}")
        self.assertEqual(rows['cw_st_dests'], str(len(conv.snap['dests'])))
        self.assertEqual(rows['cw_st_cut'], str(sum(pic['cut'].values())))

    def test_whole_picture_no_cut_row(self):
        core, _conv = core_of(1)
        rows = dict(model.stat_rows(cup._win_state(core), self.tr))
        self.assertNotIn('cw_st_cut', rows)
        self.assertEqual(rows['cw_st_users'], '25 / 25')

    def test_picture_cut_reads_only_counts(self):
        self.assertEqual(model.picture_cut(None), {})
        self.assertEqual(model.picture_cut({'cut': 'x'}), {})
        self.assertEqual(model.picture_cut({'cut': {'users': 3, 'x': True, 'y': -1, 1: 2}}), {'users': 3})

    def test_text(self):
        from cfg.string_tab_converse import STR_TABLE_CONVERSE as tab
        self.assertEqual(len(tab['cw_st_cut']), 11)
        self.assertTrue(all(tab['cw_st_cut']))


if __name__ == '__main__':
    unittest.main()
