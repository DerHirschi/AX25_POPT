import cli  # noqa: F401  (import order: avoids circular imports)
"""
L3/L4 (Lücken-Audit R42 Teil 2, KOORDINATION>CONFIG-42): an unreadable, empty or damaged config file and a config
file that is not written reach the user (monitor system message via cfg/cfg_notices and the core), not only the
log. Kept until the GUI is attached, throttled while the disk stays full, texts in 11 languages.
"""
import os
import pickle
import unittest
from unittest import mock

from cfg import cfg_fnc, cfg_notices
from cfg.cfg_writer import BackgroundFileWriter
from cfg.popt_config import Main_CFG
from cfg.string_tab_config import STR_TABLE_CONFIG
from cfg_tmpdir import TmpDataDirMixin

KEYS = ('cfg_note_unreadable', 'cfg_note_empty', 'cfg_note_left_out', 'cfg_note_not_written')


class NoticeStore(unittest.TestCase):
    def setUp(self):
        cfg_notices.reset()
        self.addCleanup(cfg_notices.reset)

    def test_kept_until_sink_then_direct(self):
        cfg_notices.add('cfg_note_empty', 'a')
        got = []
        cfg_notices.set_sink(lambda key, args: got.append((key, args)))
        self.assertEqual(got, [('cfg_note_empty', ('a',))])
        self.assertEqual(cfg_notices.pending(), [])
        cfg_notices.add('cfg_note_empty', 'b')
        self.assertEqual(got[-1], ('cfg_note_empty', ('b',)))

    def test_throttle_and_cap(self):
        self.assertTrue(cfg_notices.add('cfg_note_not_written', 'p', 'OSError', throttle='w'))
        self.assertFalse(cfg_notices.add('cfg_note_not_written', 'p', 'OSError', throttle='w'))
        for i in range(cfg_notices.PENDING_MAX + 5):
            cfg_notices.add('cfg_note_empty', i)
        self.assertEqual(len(cfg_notices.pending()), cfg_notices.PENDING_MAX)

    def test_broken_sink_never_raises(self):
        cfg_notices.set_sink(mock.Mock(side_effect=RuntimeError('gui gone')))
        self.assertFalse(cfg_notices.add('cfg_note_empty', 'x'))

    def test_texts_11_languages(self):
        for key in KEYS:
            row = STR_TABLE_CONFIG[key]
            self.assertEqual(len(row), 11, key)
            count = row[1].count('{}')
            for lang, text in enumerate(row):
                self.assertEqual(text.count('{}'), count, (key, lang))
            self.assertEqual(len(set(row)), 11, key)            # every language translated


class LoadAndSaveNotices(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        cfg_notices.reset()
        self.addCleanup(cfg_notices.reset)

    def _keys(self):
        return [key for key, _args in cfg_notices.pending()]

    def test_unreadable_port_file_and_copy(self):
        with open(os.path.join('data', 'port0.popt'), 'wb') as file:
            file.write(b'not a pickle')
        with self.assertLogs('PoPT', level='ERROR'):
            Main_CFG()
        notes = [args for key, args in cfg_notices.pending() if key == 'cfg_note_unreadable']
        self.assertEqual(len(notes), 1)
        self.assertEqual(notes[0][0], 'data/port0.popt')
        self.assertTrue(os.path.exists(notes[0][1]), notes)          # where the copy is

    def test_empty_main_file(self):
        open(os.path.join('data', 'popt_cfg.popt'), 'wb').close()
        with self.assertLogs('PoPT', level='WARNING'):
            Main_CFG()
        self.assertIn(('cfg_note_empty', ('data/popt_cfg.popt',)), cfg_notices.pending())

    def test_damaged_port_record_left_out(self):
        with open(os.path.join('data', 'port1.popt'), 'wb') as file:
            pickle.dump(['no', 'port'], file, 2)
        with self.assertLogs('PoPT', level='ERROR'):
            Main_CFG()
        self.assertIn(('cfg_note_left_out', ('Port 1',)), cfg_notices.pending())

    def test_first_start_no_notice(self):
        with self.assertLogs('PoPT', level='INFO'):
            Main_CFG()
        self.assertEqual(cfg_notices.pending(), [])

    def test_sync_save_not_written(self):
        with mock.patch.object(cfg_fnc, 'write_file_atomic', side_effect=OSError(28, 'No space left on device')):
            with self.assertRaises(OSError):                 # OSError still reaches the caller (old behaviour)
                cfg_fnc.save_to_pickle_file('x.popt', {'a': 1})
        with mock.patch.object(cfg_fnc, 'write_file_atomic', side_effect=TypeError('x')):
            with self.assertLogs('PoPT', level='ERROR'):
                self.assertFalse(cfg_fnc.save_to_pickle_file('x.popt', {'a': 1}))
        self.assertEqual(self._keys(), ['cfg_note_not_written'])

    def test_writer_not_written_once_and_throttled(self):
        def broken(_path, _fn):
            raise OSError(28, 'No space left on device')
        writer = BackgroundFileWriter('Test writer', write_fn=broken)
        try:
            with self.assertLogs('PoPT', level='ERROR'):
                for _ in range(3):
                    writer.submit('data/popt_cfg.popt', b'x')
                    writer.flush(5)
        finally:
            writer.stop(5)
        notes = [args for key, args in cfg_notices.pending() if key == 'cfg_note_not_written']
        self.assertEqual(notes, [('data/popt_cfg.popt', 'OSError')])


class CoreSink(unittest.TestCase):
    def setUp(self):
        cfg_notices.reset()
        self.addCleanup(cfg_notices.reset)

    def test_set_gui_shows_kept_notices_in_the_monitor(self):
        from core.popt_core import PoPTCore
        core = PoPTCore.__new__(PoPTCore)
        core.api = mock.Mock()
        cfg_notices.add('cfg_note_left_out', 'Station MD1ABC')
        with self.assertLogs('PoPT', level='INFO'):
            PoPTCore.set_gui(core, gui=object())
        text = core.api.sysmsg_to_gui.call_args[0][0]
        self.assertIn('Station MD1ABC', text)
        self.assertNotIn('{}', text)


if __name__ == '__main__':
    unittest.main()
