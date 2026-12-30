"""
P164 S3c (M9, KOORDINATION>SECURITY-229, SD card): the same security notice again only counts up; notices.json is
written at most every effective('stat_flush_s') (cfg/sd_mode.py), at once only for a new notice (or one opened
again or raised) of severity warn or higher, and always at the stop - no notice is lost. Counter-check: with the
old rule (every dirty _save) a flood of one notice writes the file each SAVE_DELAY. Tk-free; IPs from RFC 5737.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

from core.security import engine as E
from core.security.notices import Notices
from tests.test_security_core import Clock, make_engine

FLUSH_S = 600.0


class TestUrgentFlag(unittest.TestCase):
    def setUp(self):
        self.n = Notices(Clock())

    def test_new_warn_or_alarm_is_urgent_info_is_not(self):
        self.n.add('sec', 'x', severity='info')
        self.assertFalse(self.n.urgent)
        self.n.add('sec', 'y', severity='warn')
        self.assertTrue(self.n.urgent)
        self.n.urgent = False
        self.n.add('sec', 'z', severity='alarm')
        self.assertTrue(self.n.urgent)

    def test_counting_up_an_open_one_is_not_urgent(self):
        self.n.add('sec', 'flood', severity='warn', ref='ip:203.0.113.9')
        self.n.urgent = False
        for _ in range(50):
            self.n.add('sec', 'flood', severity='warn', ref='ip:203.0.113.9')
        self.assertFalse(self.n.urgent)
        self.assertEqual(self.n.list()[0]['count'], 51)
        self.assertTrue(self.n.dirty)

    def test_raised_or_opened_again_is_urgent(self):
        nid = self.n.add('sec', 'k', severity='info')
        self.n.add('sec', 'k', severity='warn')                  # raised to warn
        self.assertTrue(self.n.urgent)
        self.n.urgent = False
        self.n.set_state([nid], 'done')
        self.assertFalse(self.n.urgent)                         # an acknowledgement waits for the interval
        self.n.add('sec', 'k', severity='warn')                  # opened again: something new happened
        self.assertTrue(self.n.urgent)

    def test_load_clears_it(self):
        self.n.add('sec', 'y', severity='alarm')
        self.n.load_dict({'items': []})
        self.assertFalse(self.n.urgent)


class TestEngineWrites(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_sec_ntc_')
        self.clock = Clock()
        self.eng = make_engine(self.clock, self.dir)
        p = mock.patch.object(E, 'notice_flush_s', return_value=FLUSH_S)
        p.start()
        self.addCleanup(p.stop)
        self.writes = []
        real = E.write_json_atomic

        def counting(path, data, *a, **kw):
            if path.endswith('notices.json'):
                self.writes.append(self.clock())
            return real(path, data, *a, **kw)
        p = mock.patch.object(E, 'write_json_atomic', counting)
        p.start()
        self.addCleanup(p.stop)

    def tearDown(self):
        self.eng.store.stop()
        self.eng.f2b.set_enabled(False)
        shutil.rmtree(self.dir, ignore_errors=True)

    def file(self) -> dict:
        with open(os.path.join(self.dir, 'notices.json'), encoding='utf-8') as fh:
            return json.load(fh)

    def flood(self, seconds: int, step: float = 3.0):
        """ one notice again every step seconds, a save tick each time """
        t = 0.0
        while t < seconds:
            self.eng.notices.add('security', 'flood', severity='warn', ref='ip:203.0.113.9')
            self.clock.add(step)
            self.eng._save()
            t += step

    def test_a_flood_of_one_notice_is_written_once_per_interval(self):
        self.flood(3600)
        # the first (new warn notice: at once) + one per FLUSH_S - not one per SAVE_DELAY (1200 before)
        self.assertLessEqual(len(self.writes), 3600 / FLUSH_S + 1)
        self.assertGreaterEqual(len(self.writes), 3600 / FLUSH_S - 1)

    def test_counter_check_old_rule_writes_each_tick(self):
        with mock.patch.object(E.SecurityEngine, '_notices_due', lambda self, now, force: True):
            self.flood(600)
        self.assertGreater(len(self.writes), 100)               # what B6 measured (52 per hour on the live form)

    def test_new_warn_notice_is_written_at_once(self):
        self.flood(30)
        before = len(self.writes)
        self.eng.notices.add('security', 'other', severity='alarm', ref='ip:198.51.100.4')
        self.clock.add(3.0)
        self.eng._save()
        self.assertEqual(len(self.writes), before + 1)
        self.assertIn('other', [e['kind'] for e in self.file()['items']])

    def test_new_info_notice_waits_but_is_never_lost_at_the_stop(self):
        self.flood(30)
        self.eng.notices.add('setup', 'hint', severity='info')
        self.clock.add(3.0)
        self.eng._save()
        self.assertNotIn('hint', [e['kind'] for e in self.file()['items']])     # waits for the interval
        self.eng._save(force=True)                                              # what stop() does
        kinds = [e['kind'] for e in self.file()['items']]
        self.assertIn('hint', kinds)
        self.assertEqual([e['count'] for e in self.file()['items'] if e['kind'] == 'flood'],
                         [e['count'] for e in self.eng.notices.list() if e['kind'] == 'flood'])
        self.assertFalse(self.eng.notices.dirty)

    def test_stop_writes_the_last_count(self):
        self.flood(30)
        self.eng.notices.add('security', 'flood', severity='warn', ref='ip:203.0.113.9')
        self.assertTrue(self.eng.notices.dirty)                 # counted up, not written yet (interval)
        self.eng._save(force=True)                              # stop(): _save(force=True)
        count = [e['count'] for e in self.file()['items'] if e['kind'] == 'flood']
        self.assertEqual(count, [e['count'] for e in self.eng.notices.list() if e['kind'] == 'flood'])

    def test_an_add_while_writing_stays_dirty(self):
        self.eng.notices.add('security', 'a', severity='info')
        real = self.eng.notices.to_dict

        def racing():
            out = real()
            self.eng.notices.add('security', 'b', severity='info')     # another thread meanwhile
            return out
        with mock.patch.object(self.eng.notices, 'to_dict', racing):
            self.eng._save(force=True)
        self.assertTrue(self.eng.notices.dirty)

    def test_interval_from_sd_mode(self):
        from cfg import sd_mode
        with mock.patch.object(sd_mode, 'effective', return_value=600):
            self.assertEqual(_real_flush(), 600.0)
        with mock.patch.object(sd_mode, 'effective', side_effect=KeyError('stat_flush_s')):
            self.assertEqual(_real_flush(), E.NOTICE_FLUSH_FALLBACK_S)
        with mock.patch.object(sd_mode, 'effective', return_value=0):
            self.assertEqual(_real_flush(), E.NOTICE_FLUSH_FALLBACK_S)


_REAL_FLUSH = E.notice_flush_s


def _real_flush():
    return _REAL_FLUSH()


if __name__ == '__main__':
    unittest.main()
