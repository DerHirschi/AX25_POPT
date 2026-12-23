"""
Gap audit R42 L7 (KOORDINATION>PRP-38): an unreadable PRP-UI key file switches signed UI datagrams off
(prp/prp_ui/ui_sig.py, fail closed). That was only in the log. Now the sysop sees it: a system message on the
monitor once per hub (prp/prp_ui/service.py) and an error line in the PRP-UI settings. Texts in 11 languages.
"""
import os
import shutil
import tempfile
import tkinter as tk
import unittest
from unittest import mock

import cli  # noqa: F401  (import order, circular imports in PoPT)
from cfg.string_tab import STR_TABLE
from prp.prp_ui import service
from prp.prp_ui.ui_sig import UISigStore, FILE_NAME


class _Core:
    def __init__(self):
        self.api = mock.Mock()
        self.port_manager = mock.Mock(ax25_ports={})


def _store(dirname, broken):
    path = os.path.join(dirname, FILE_NAME)
    if broken:
        with open(path, 'w') as fh:
            fh.write('{ not json')
    return UISigStore(path)


class TextTest(unittest.TestCase):
    def test_all_languages(self):
        texts = STR_TABLE['prp_ui_keys_unreadable']
        self.assertEqual(len(texts), 11)
        self.assertTrue(all(texts))
        self.assertEqual({t.count('{}') for t in texts}, {1})


class MonitorNoticeTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        for p in (mock.patch.object(service, '_prp_cfg', lambda: {'ui_enabled': True}),):
            p.start()
            self.addCleanup(p.stop)
        self.core = _Core()
        self.addCleanup(service.stop_hub, self.core)

    def _hub(self, broken):
        st = _store(self.dir, broken)
        with mock.patch.object(service, '_STORE', st):
            with self.assertLogs(level='ERROR') if broken else _nolog():
                return service.get_hub(self.core)

    def test_unreadable_file_tells_monitor_once(self):
        hub = self._hub(broken=True)
        self.assertIsNotNone(hub)
        self.core.api.sysmsg_to_gui.assert_called_once()
        msg = self.core.api.sysmsg_to_gui.call_args[0][0]
        self.assertIn(FILE_NAME, msg)
        self.assertIs(service.get_hub(self.core), hub)      # same hub: no second message
        self.core.api.sysmsg_to_gui.assert_called_once()

    def test_good_file_no_message(self):
        self._hub(broken=False)
        self.core.api.sysmsg_to_gui.assert_not_called()

    def test_failing_notice_does_not_stop_hub(self):
        self.core.api.sysmsg_to_gui.side_effect = RuntimeError('gui gone')
        st = _store(self.dir, True)
        with mock.patch.object(service, '_STORE', st), self.assertLogs(level='WARNING') as cm:
            hub = service.get_hub(self.core)
        self.assertIsNotNone(hub)
        self.assertTrue(any('notice' in line for line in cm.output))


class _nolog:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class SettingsHintTest(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)

    def _section(self, broken):
        from gui.settings.prp_ui_section import PRPUISection
        st = _store(self.dir, broken)
        if broken:
            with self.assertLogs(level='ERROR'):
                return PRPUISection(self.root, lambda k: STR_TABLE[k][0], own_calls=['MD1ABC'], store=st)
        return PRPUISection(self.root, lambda k: STR_TABLE[k][0], own_calls=['MD1ABC'], store=st)

    def test_unreadable_file_shown(self):
        sec = self._section(broken=True)
        self.assertEqual(sec.msg.cget('text'), STR_TABLE['prp_ui_keys_unreadable'][0].format(FILE_NAME))

    def test_good_file_no_hint(self):
        sec = self._section(broken=False)
        self.assertEqual(sec.msg.cget('text'), '')


if __name__ == '__main__':
    unittest.main()
