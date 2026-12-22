""" R42 H1: start message 'restarted after an outage' from the uptime journal (version 2) """
import json
import os
import tempfile
import unittest
from unittest.mock import patch

from cfg.notify_cfg import getNew_notify_cfg
from core import notify
from core.notify.hub import NotifyHub, down_text
from core.notify.texts import TEXTS
from core.notify.uptime import BEAT_S, UptimeJournal

T0 = 1_790_000_000.0


class TestJournalVersion2(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = os.path.join(self.dir.name, 'notify_uptime.json')
        self.now = T0

    def journal(self):
        return UptimeJournal(self.path, clock=lambda: self.now)

    def run_for(self, journal, seconds):
        end = self.now + seconds
        while self.now < end:
            journal.tick()
            self.now += BEAT_S
        journal.tick()

    def read(self):
        with open(self.path) as fh:
            return json.load(fh)

    def test_first_run_ever(self):
        self.assertIsNone(self.journal().unclean_outage())

    def test_missing_data_folder_is_never_created(self):
        # CORE>PLAN-HEADLESS-20 case F: data/ renamed while running -> no new, half data folder
        path = os.path.join(self.dir.name, 'data', 'notify_uptime.json')
        journal = UptimeJournal(path, clock=lambda: self.now)
        with self.assertLogs(level='WARNING') as logs:
            journal.tick()
            self.now += BEAT_S
            journal.tick()
            journal.close()
        self.assertFalse(os.path.exists(os.path.dirname(path)))
        self.assertEqual(len([r for r in logs.output if 'Uptime journal' in r]), 1)     # warned once
        os.mkdir(os.path.dirname(path))                 # folder back: writes again
        self.now += BEAT_S
        journal.tick()
        self.assertTrue(os.path.exists(path))

    def test_clean_stop_is_no_outage(self):
        first = self.journal()
        self.run_for(first, 3600)
        first.close()
        self.assertEqual(self.read()['version'], 2)
        self.assertEqual(self.read()['runs'][-1][2], 1)
        self.now += 7200
        self.assertIsNone(self.journal().unclean_outage())

    def test_crash_gives_time_since_last_heartbeat(self):
        first = self.journal()
        self.run_for(first, 3600)                       # no close(): crash
        last_beat = self.read()['runs'][-1][1]
        self.assertEqual(self.read()['runs'][-1][2], 0)
        self.now = last_beat + 1800
        second = self.journal()
        self.assertEqual(second.unclean_outage(), 1800.0)
        second.tick()                                   # this run is added: the answer stays about the previous one
        self.assertEqual(second.unclean_outage(now=last_beat + 1800), 1800.0)
        second.close()
        self.now += 60
        self.assertIsNone(self.journal().unclean_outage())          # the run after a clean stop

    def test_running_journal_read_before_its_first_tick(self):
        first = self.journal()
        self.run_for(first, 600)
        self.now += 120
        second = self.journal()                         # e.g. create_notify before the hub ticks
        self.assertIsNotNone(second.unclean_outage())

    def test_version_1_file_never_counts_as_crash(self):
        with open(self.path, 'w') as fh:
            json.dump({'version': 1, 'runs': [[T0 - 7200, T0 - 3600]]}, fh)
        journal = self.journal()
        self.assertIsNone(journal.unclean_outage())
        journal.tick()
        self.now += 60
        journal.close()
        runs = self.read()['runs']
        self.assertEqual(self.read()['version'], 2)
        self.assertEqual(runs[0], [T0 - 7200, T0 - 3600, None])     # old run kept, end unknown
        self.assertEqual(runs[1][2], 1)
        up = journal.uptime(T0 - 7200, T0 + 60, now=T0 + 60)
        self.assertEqual(up['down_s'], 3600)            # mixed old and new runs still add up

    def test_bad_third_field_is_dropped(self):
        with open(self.path, 'w') as fh:
            json.dump({'version': 2, 'runs': [[T0 - 7200, T0 - 3600, 'x'], [T0 - 3000, T0 - 2000, 0.5],
                                              [T0 - 1000, T0 - 900, 0]]}, fh)
        journal = self.journal()
        self.assertEqual(journal.unclean_outage(), 900.0)
        self.assertEqual(len(journal._runs), 1)

    def test_only_sums_and_flags_in_the_file(self):
        first = self.journal()
        self.run_for(first, 600)
        data = self.read()
        self.assertEqual(set(data), {'version', 'runs'})
        for run in data['runs']:
            self.assertEqual(len(run), 3)
            self.assertIn(run[2], (0, 1, None))


class TestDownText(unittest.TestCase):
    def test_rounded_up(self):
        self.assertEqual(down_text(0), '1 min')
        self.assertEqual(down_text(61), '2 min')
        self.assertEqual(down_text(119 * 60), '119 min')
        self.assertEqual(down_text(120 * 60), '2 h')
        self.assertEqual(down_text(47 * 3600 + 1), '2 d')               # 48 h and more: days
        self.assertEqual(down_text(47 * 3600), '47 h')
        self.assertEqual(down_text(49 * 3600), '3 d')


class TestStartMessage(unittest.TestCase):
    def hub(self):
        cfg = getNew_notify_cfg()
        cfg['enabled'] = True
        cfg['targets']['log']['enabled'] = True
        hub = NotifyHub(lambda: cfg, lang=lambda: 'DE', station_call=lambda: 'MD1ABC')
        self.addCleanup(hub.stop, 0.1)
        return hub

    def started_text(self, hub):
        with patch.object(hub, '_run', lambda: None):
            hub.start()
        with hub._lock:
            return [item[1] for item in hub._inbox if item[0] == 'station']

    def test_normal_start(self):
        self.assertEqual(self.started_text(self.hub()), ['PoPT MD1ABC gestartet'])

    def test_start_after_crash(self):
        hub = self.hub()
        hub.restart_down_s = 25 * 60
        self.assertEqual(self.started_text(hub), ['PoPT MD1ABC nach Ausfall neu gestartet (Ausfall höchstens 25 min)'])

    def test_texts_de_en_same_holes(self):
        for lang in ('DE', 'EN'):
            self.assertIn('{call}', TEXTS[lang]['station_restart'])
            self.assertIn('{down}', TEXTS[lang]['station_restart'])

    def test_create_notify_sets_it_from_the_journal(self):
        class Cfg:
            @staticmethod
            def get_notify_cfg():
                return getNew_notify_cfg()

        class Core:
            pass

        with patch('core.notify.port_states', lambda core: {}), \
                patch('core.notify.uptime.UptimeJournal.unclean_outage', lambda self, now=None: 600.0), \
                patch('core.notify.status_report.StatusReportJob', lambda *a, **k: None):
            hub = notify.create_notify(Cfg, popt_core=Core())
        notify.uninstall()
        self.assertEqual(hub.restart_down_s, 600.0)
        with patch('core.notify.port_states', lambda core: {}):
            hub_no_core = notify.create_notify(Cfg)
        notify.uninstall()
        self.assertIsNone(hub_no_core.restart_down_s)


if __name__ == '__main__':
    unittest.main()
