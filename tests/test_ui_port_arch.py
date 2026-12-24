"""
S1 architecture guard (KOORDINATION>CORE-19): code outside gui/ calls no method of the Tk window.

KNOWN lists the call sites left (file -> {method: count}). Since R51 it is empty: U0-U7 are done (U1 core_api,
U2 connection_manager, U3 popt_core in R51), no code outside gui/ calls the window. The test fails on a new site
(publish an event instead, core/ui_port). U8 (R52): the Tk window collects the events itself
(gui/guiMain/ui_events_tk); U8b: the core's Tk adapter is gone, and nothing may bring it back.
"""
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKIP_DIRS = {'gui', 'tests', 'tools', '.git', 'data', 'venv', '.venv', '__pycache__', 'doc'}

GUI_METHODS = (
    'sysMsg_to_monitor', 'sysMsg_to_qso', 'ch_status_update', 'conn_btn_update', 'on_channel_status_change',
    'add_LivePath_plot', 'resetHome_LivePath_plot', 'set_port_block_warning',
    'dx_alarm', 'reset_dx_alarm', 'set_aprsMail_alarm', 'reset_aprsMail_alarm', 'pmsMail_alarm',
    'reset_pmsMail_alarm', 'pmsFwd_alarm', 'reset_pmsFwd_alarm', 'tracer_alarm', 'reset_tracer_alarm',
    'set_diesel', 'reset_diesel', 'set_noty_bell', 'reset_noty_bell_alarm',
    'add_save_all_data_task', 'remote_monitor_update_gui', 'prp_response_update', 'init_popt_remote',
    'get_ais_mon_gui', 'set_ais_obj', 'pack_to_mon', 'update_node_tab', 'update_igate_tab',
    'update_aprs_msg_win', 'digi_tree_update', 'igate_tree_update',
)
# receiver: a name with 'gui' in it (gui, self._gui, self._gui(), ais_mon_gui, ...)
CALL = re.compile(r'\w*gui\w*(?:\(\))?\s*\.\s*(' + '|'.join(GUI_METHODS) + r')\s*\(')

KNOWN = {}   # S1 U0-U7 done (U1-U3: R51): no direct window call left outside gui/


def scan(root=ROOT) -> dict:
    found = {}
    for dirpath, dirnames, filenames in os.walk(root):
        rel_dir = os.path.relpath(dirpath, root)
        if rel_dir == '.':
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for fn in filenames:
            if not fn.endswith('.py'):
                continue
            path = os.path.join(dirpath, fn)
            rel = os.path.relpath(path, root).replace(os.sep, '/')
            with open(path, encoding='utf-8', errors='replace') as f:
                for line in f:
                    code = line.split('#', 1)[0] if line.lstrip().startswith('#') else line
                    for m in CALL.finditer(code):
                        found.setdefault(rel, {}).setdefault(m.group(1), 0)
                        found[rel][m.group(1)] += 1
    return found


class TestNoGuiCallsOutsideGui(unittest.TestCase):

    def test_only_known_sites_left(self):
        found = scan()
        new = {f: {m: n for m, n in ms.items() if n > KNOWN.get(f, {}).get(m, 0)} for f, ms in found.items()}
        new = {f: ms for f, ms in new.items() if ms}
        self.assertEqual(new, {}, "core calls the Tk window directly: publish a UI event (core/ui_port) instead")

    def test_list_only_shrinks(self):
        found = scan()
        stale = {f: {m: n for m, n in ms.items() if found.get(f, {}).get(m, 0) < n} for f, ms in KNOWN.items()}
        stale = {f: ms for f, ms in stale.items() if ms}
        self.assertEqual(stale, {}, "call sites moved to UI events: remove them from KNOWN")

    def test_pattern(self):
        self.assertTrue(CALL.search("self._gui().dx_alarm()"))
        self.assertTrue(CALL.search("ais_mon_gui.pack_to_mon(dict(pack))"))
        self.assertTrue(CALL.search("gui = x; gui.set_port_block_warning()"))
        self.assertFalse(CALL.search("self._popt_handler.api.set_diesel(True)"))
        self.assertFalse(CALL.search("def dx_alarm(self):"))


class TestNoTkAdapter(unittest.TestCase):
    """ U8b: one Tk mapping only, in gui/guiMain/ui_events_tk - no Tk adapter in core/ui_port, and the core never
    subscribes a window itself (the window brings its own subscription) """

    def test_adapter_module_gone(self):
        self.assertFalse(os.path.exists(os.path.join(ROOT, 'core', 'ui_port', 'tk_adapter.py')))

    def test_no_code_uses_it(self):
        users = []
        for dirpath, dirnames, filenames in os.walk(ROOT):
            dirnames[:] = [d for d in dirnames if d not in {'.git', 'data', 'venv', '.venv', '__pycache__', 'doc'}]
            for fn in filenames:
                if fn.endswith('.py'):
                    path = os.path.join(dirpath, fn)
                    if path == os.path.abspath(__file__):
                        continue
                    with open(path, encoding='utf-8', errors='replace') as f:
                        src = f.read()
                    if re.search(r'\bTkAdapter\b|ui_port\.tk_adapter|import tk_adapter|_subscribe_tk\(', src):
                        users.append(os.path.relpath(path, ROOT))
        self.assertEqual(users, [])


if __name__ == '__main__':
    unittest.main()
