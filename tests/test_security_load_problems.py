""" L29 (gap audit r42 part 2, KOORDINATION>SECURITY-57): bans.json / call_bans.json / notices.json that cannot be
read at the start leave the security system empty - blocked hosts get in again. The user must see it: a notice
(alarm) in the Security Center, the state sentence, and one system line in the monitor. Counter checks: intact
files say nothing. Addresses RFC 5737. """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import os
import shutil
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from cfg.string_tab_security import STR_TABLE_SECURITY
from core.security import store as sec_store
from gui.security import model
from tests.log_assert import assert_no_logs
from tests.test_security_core import Clock, make_engine

IP_A = '203.0.113.7'
KEYS = ('sec_ntc_load_bans', 'sec_ntc_load_calls', 'sec_ntc_load_notices', 'sec_state_load_failed',
        'sec_sysmsg_load_failed')


def s_en(key):
    return STR_TABLE_SECURITY[key][1] if key in STR_TABLE_SECURITY else key


class LoadCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_sec_load_')
        self.addCleanup(shutil.rmtree, self.dir, True)

    def write(self, name, text):
        with open(os.path.join(self.dir, name), 'w', encoding='utf-8') as file:
            file.write(text)

    def engine(self):
        eng = make_engine(Clock(), self.dir)
        eng._load()
        return eng

    @staticmethod
    def load_notices(eng):
        return [n for n in eng.notices.list() if n.get('kind') == 'load_failed']


class TestEngine(LoadCase):
    def test_intact_or_missing_files_say_nothing(self):
        self.write('bans.json', '{}')
        eng = self.engine()
        self.assertEqual(eng.load_problems, [])
        self.assertEqual(self.load_notices(eng), [])
        eng.publish_snapshot()
        self.assertEqual(eng.snapshot_data['status']['load_problems'], [])

    def test_broken_bans_file_is_an_alarm_notice(self):
        self.write('bans.json', '{"203.0.113.7": ')
        with self.assertLogs('PoPT', 'ERROR'):
            eng = self.engine()
        self.assertEqual(eng.load_problems, [('bans.json', 'broken')])
        self.assertTrue(os.path.exists(os.path.join(self.dir, 'bans.json.bad')))
        ntc = self.load_notices(eng)
        self.assertEqual(len(ntc), 1)
        self.assertEqual(ntc[0]['severity'], 'alarm')
        self.assertEqual(ntc[0]['text_key'], 'sec_ntc_load_bans')
        self.assertIn('bans.json', model.notice_text(ntc[0], s=s_en))
        eng.publish_snapshot()
        self.assertEqual(eng.snapshot_data['status']['load_problems'], ['bans.json'])

    def test_broken_call_bans_and_notices(self):
        self.write('call_bans.json', '[')
        self.write('notices.json', 'x')
        with self.assertLogs('PoPT', 'ERROR'):
            eng = self.engine()
        self.assertEqual(eng.load_problems, [('call_bans.json', 'broken'), ('notices.json', 'broken')])
        keys = sorted(n['text_key'] for n in self.load_notices(eng))
        self.assertEqual(keys, ['sec_ntc_load_calls', 'sec_ntc_load_notices'])

    @unittest.skipIf(os.name != 'posix' or (hasattr(os, 'geteuid') and os.geteuid() == 0), 'needs file rights')
    def test_unreadable_file_is_reported_and_not_moved(self):
        self.write('bans.json', '{}')
        path = os.path.join(self.dir, 'bans.json')
        os.chmod(path, 0)
        self.addCleanup(os.chmod, path, 0o600)
        with self.assertLogs('PoPT', 'ERROR'):
            eng = self.engine()
        self.assertEqual(eng.load_problems, [('bans.json', 'unreadable')])
        self.assertTrue(os.path.exists(path))
        self.assertFalse(os.path.exists(path + '.bad'))
        self.assertEqual(len(self.load_notices(eng)), 1)

    def test_other_folder_is_not_reported(self):
        other = tempfile.mkdtemp(prefix='popt_sec_load_other_')
        self.addCleanup(shutil.rmtree, other, True)
        with open(os.path.join(other, 'bans.json'), 'w', encoding='utf-8') as file:
            file.write('{')
        with self.assertLogs('PoPT', 'ERROR'):
            sec_store.read_json(os.path.join(other, 'bans.json'), {})
        eng = self.engine()
        self.assertEqual(eng.load_problems, [])

    def test_error_in_the_check_does_not_stop_the_start(self):
        with patch('core.security.engine.load_problems', side_effect=RuntimeError('x')), \
                self.assertLogs('PoPT', 'ERROR'):
            eng = self.engine()
        self.assertEqual(eng.load_problems, [])


class TestStateSentence(unittest.TestCase):
    def snap(self, failed):
        return {'status': {'running': True, 'enabled': True, 'events_1h': 0, 'bans': 0, 'load_problems': failed}}

    def test_failed_load_is_never_calm(self):
        text, state = model.state_sentence(self.snap(['bans.json']), now=1000.0, s=s_en)
        self.assertEqual(state, 'down')
        self.assertTrue(text.startswith(s_en('sec_state_load_failed').format('bans.json')))
        self.assertIn(s_en('sec_state_on'), text)           # the rest of the situation stays

    def test_counter_check_calm(self):
        text, state = model.state_sentence(self.snap([]), now=1000.0, s=s_en)
        self.assertEqual(state, 'ok')
        self.assertNotIn('bans.json', text)


class TestMonitor(unittest.TestCase):
    @staticmethod
    def core(problems, api=None):
        from core.popt_core import PoPTCore
        obj = PoPTCore.__new__(PoPTCore)
        obj._security = SimpleNamespace(load_problems=problems)
        obj.api = api or MagicMock()
        return obj

    def call(self, obj):
        from core.popt_core import PoPTCore
        PoPTCore._security_load_to_monitor(obj)

    def test_one_line_with_the_files(self):
        obj = self.core([('bans.json', 'broken'), ('call_bans.json', 'unreadable')])
        self.call(obj)
        obj.api.sysmsg_to_gui.assert_called_once()
        line = obj.api.sysmsg_to_gui.call_args[0][0]
        self.assertIn('bans.json, call_bans.json', line)

    def test_counter_check_nothing_to_say(self):
        obj = self.core([])
        self.call(obj)
        obj.api.sysmsg_to_gui.assert_not_called()

    def test_error_never_stops_the_gui_start(self):
        api = MagicMock()
        api.sysmsg_to_gui.side_effect = RuntimeError('x')
        obj = self.core([('bans.json', 'broken')], api)
        with self.assertLogs('PoPT', 'ERROR'):
            self.call(obj)


class TestTexts(unittest.TestCase):
    def test_eleven_languages_with_placeholders(self):
        for key in KEYS:
            with self.subTest(key=key):
                texts = STR_TABLE_SECURITY[key]
                self.assertEqual(len(texts), 11)
                mark = '{file}' if '_ntc_' in key else '{}'
                for text in texts:
                    self.assertIn(mark, text)
                    text.format('bans.json') if mark == '{}' else text.format(file='bans.json')

    def test_no_logs_for_intact_start(self):
        tmp = tempfile.mkdtemp(prefix='popt_sec_load_ok_')
        self.addCleanup(shutil.rmtree, tmp, True)
        with assert_no_logs(self, 'PoPT', 'ERROR'):
            eng = make_engine(Clock(), tmp)
            eng._load()


if __name__ == '__main__':
    unittest.main()
