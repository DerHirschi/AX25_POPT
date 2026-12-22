"""
S1 architecture guard (KOORDINATION>CORE-19): code outside gui/ calls no method of the Tk window.

KNOWN lists the call sites left on r42 (file -> {method: count}). Each S1 job (U1..U8) moves its sites to UI events
(core/ui_port) and removes them here. The test fails on a new site (publish an event instead) and on an entry that
is gone (remove it, the list only shrinks).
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

KNOWN = {   # U<n>: the S1 job that removes the entry
    'core/core_api.py': {                                                               # U1
        'sysMsg_to_monitor': 1, 'dx_alarm': 1, 'reset_dx_alarm': 1, 'set_aprsMail_alarm': 1,
        'reset_aprsMail_alarm': 1, 'pmsMail_alarm': 1, 'reset_pmsMail_alarm': 1, 'pmsFwd_alarm': 1,
        'reset_pmsFwd_alarm': 1, 'tracer_alarm': 1, 'reset_tracer_alarm': 1, 'set_diesel': 1, 'reset_diesel': 1,
        'set_noty_bell': 1, 'reset_noty_bell_alarm': 1},
    'core/connection_manager.py': {                                                     # U2
        'conn_btn_update': 4, 'add_LivePath_plot': 1, 'ch_status_update': 3, 'sysMsg_to_qso': 2,
        'resetHome_LivePath_plot': 1},
    'core/popt_core.py': {                                                              # U3, U7
        'add_save_all_data_task': 1, 'get_ais_mon_gui': 1, 'set_ais_obj': 1, 'remote_monitor_update_gui': 1,
        'prp_response_update': 1},
    'ax25/ax25_ports/ax25Port.py': {'set_port_block_warning': 10},                      # U4
    'ax25/ax25_l3/ax25Connection.py': {'add_LivePath_plot': 1, 'on_channel_status_change': 1},     # U4
    'cli/cli_main/cliMain.py': {'on_channel_status_change': 1},                         # U5
    'prp/prp_handshake_handler.py': {'init_popt_remote': 1},                            # U6
    'ax25aprs/aprs_station.py': {'get_ais_mon_gui': 1, 'pack_to_mon': 2, 'igate_tree_update': 1,
                                 'digi_tree_update': 1},  # U7
    'ax25aprs/aprs_node_tab.py': {'get_ais_mon_gui': 1, 'update_node_tab': 1, 'update_igate_tab': 1},                                # U7
    'ax25aprs/aprs_sms.py': {'update_aprs_msg_win': 1, 'set_aprsMail_alarm': 1},        # U7
}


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


if __name__ == '__main__':
    unittest.main()
