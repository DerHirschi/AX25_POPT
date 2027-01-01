import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""KOORDINATION (GCV-13, core 406beffc3): the remote GUI sends cfg.patch with expect {path: the value it read}, so the
core refuses a patch over values the station changed meanwhile (Conflict, nothing written) instead of writing over
them. The settings window then says so, reads the areas again and builds its pages on them.
Checked against the core's own check_expect, in the wire form both sides use (tuples, int keys). Counter-checks: a
station value changed meanwhile is a Conflict; a new key has no expect. Tk-free, invented calls, RFC 5737."""
import unittest
from types import SimpleNamespace
from unittest import mock

from cfg import cfg_remote_copy as rc
from cfg.cfg_mirror import to_wire
from core.ui_port import cfg_port


def _ports():
    return {0: {'parm_PortNr': 0, 'parm_PortName': 'GCLOOP', 'parm_PortParm': ('192.0.2.10', 10093),
                'parm_baud': 1200, 'parm_kiss_is_on': True, 'parm_StationCalls': ['MD5ABC']}}


class TestExpect(unittest.TestCase):
    def test_expect_names_the_read_values(self):
        old = to_wire(_ports())
        port = dict(_ports()[0], parm_PortName='NEU', parm_PortParm=('192.0.2.11', 10094))
        new = to_wire({0: port})
        changes = rc.patch_changes(old, new)
        expect = rc.expect_of(old, changes)
        self.assertEqual(set(expect), set(changes))
        self.assertEqual(expect['0.parm_PortName'], 'GCLOOP')
        cfg_port.check_expect(old, changes, expect)             # the core takes it: nothing changed meanwhile

    def test_station_changed_meanwhile_is_a_conflict(self):
        old = to_wire(_ports())
        new = to_wire({0: dict(_ports()[0], parm_baud=9600)})
        changes = rc.patch_changes(old, new)
        station = to_wire({0: dict(_ports()[0], parm_baud=4800)})
        with self.assertRaises(cfg_port.Conflict):
            cfg_port.check_expect(station, changes, rc.expect_of(old, changes))
        self.assertIn(rc.CONFLICT_MARK, cfg_port.CONFLICT_TEXT)

    def test_a_new_key_has_no_expect(self):
        old = to_wire(_ports())
        new = to_wire({0: dict(_ports()[0], parm_new_key=1)})
        changes = rc.patch_changes(old, new)
        self.assertEqual(rc.expect_of(old, changes), {})

    def test_jobs_for_sends_it(self):
        copy_ = SimpleNamespace(wire={'port_cfgs': to_wire(_ports())}, loaded={'port_cfgs'}, epoch='e1', tainted={},
                                _hint=lambda: '')
        new = to_wire({0: dict(_ports()[0], parm_PortName='NEU')})
        name, args = rc.RemoteCopy.jobs_for(copy_, 'port_cfgs', new, 3)
        self.assertEqual(name, 'cfg.patch')
        self.assertEqual(args['expect'], {'0.parm_PortName': 'GCLOOP'})


class TestWindowConflict(unittest.TestCase):
    def test_conflict_reads_again_and_says_so(self):
        from gui.settings import guiSettingsMain as sm
        win = sm.SettingsMain.__new__(sm.SettingsMain)
        win._lang, lines, again, rebuilt = 0, [], [], []
        win._root_win = SimpleNamespace(sysMsg_to_monitor=lines.append, tabbed_sideFrame=SimpleNamespace(
            update_mon_port_id=lambda: None), set_text_tags=lambda: None)
        win.winfo_exists = lambda: True
        win._reinit_tabs = lambda: rebuilt.append(1)
        mirror = SimpleNamespace(read_again=again.extend)
        error = f"JobFailed: Conflict: path '0.parm_baud': {cfg_port.CONFLICT_TEXT}"
        with mock.patch.object(sm, 'mirror_of', return_value=mirror), \
                mock.patch.object(sm.messagebox, 'showwarning') as warn, \
                mock.patch.object(sm.SettingsMain, '_say_refused') as refused:
            sm.SettingsMain._after_saved(win, [('port_cfgs', error)], False, False)
        self.assertEqual(again, ['port_cfgs'])
        self.assertEqual(rebuilt, [1])
        warn.assert_called_once()
        refused.assert_not_called()                 # not shown as a plain refusal
        self.assertTrue(any('port_cfgs' in line for line in lines))


class TestCopyReadsAgain(unittest.TestCase):
    def test_read_again_forgets_and_asks(self):
        import threading
        asked = []
        copy_ = SimpleNamespace(_gui_areas=frozenset(), _areas=('port_cfgs',), loaded={'port_cfgs'},
                                cfg=SimpleNamespace(_cfg_lock=threading.RLock()), prefetch=asked.extend)
        rc.RemoteCopy.read_again(copy_, 'port_cfgs')
        self.assertEqual((copy_.loaded, asked), (set(), ['port_cfgs']))


class TestTexts(unittest.TestCase):
    def test_eleven_languages(self):
        from fnc.str_fnc import get_strTab
        for lang in range(11):
            text = get_strTab('cfg_conflict_reload', lang)
            self.assertIn('x', text.format(areas='x'))


if __name__ == '__main__':
    unittest.main()
