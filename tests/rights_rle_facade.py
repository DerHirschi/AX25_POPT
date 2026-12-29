"""
Test harness for the rights level editor on the S2 facade (Fern-S2, KOORDINATION>RECHTE-35): a fake core with the
real facade (LocalClient, cfg.set, the rights.* area module) and the real CfgMirror over a small config double, put
on the test's main window double as get_ui_client() / cfg_mirror. Calls are invented (MD<n>xxx).

    facade = RleFacade(levels, glb, own_calls=('MD1OWN',))
    facade.install(test, gui_root)          # gui_root.get_ui_client / cfg_mirror; cleanups registered on test
    facade.pump(win)                         # runs the jobs and the window's job_done until nothing is open
    facade.cfg.data['glb_rights']            # what the core has now
"""
import copy
import threading
import time
from unittest import mock

import UserDB.rights_ui_port  # noqa: F401  (registers rights.*)
from cfg.cfg_mirror import CfgMirror
from core.ui_port import LocalClient
from test_rights_ui_port import FakeUdb
from test_ui_port_s2_facade import FakeCfg, fake_core, tasker_round


class RleCfg(FakeCfg):
    """ FakeCfg with the areas and readers of the rights level editor """

    def __init__(self, levels, glb, own_calls=()):
        super().__init__()
        self.data = {'right_level_tab': copy.deepcopy(levels), 'glb_rights': copy.deepcopy(glb),
                     'stat_cfgs': {c: {} for c in own_calls}, 'gui_main_parm': {'language': 0}}
        self.versions = {area: 1 for area in self.data}

    def put(self, area, value):
        """ a change from elsewhere (another window, the console) """
        self.data[area] = copy.deepcopy(value)
        self.versions[area] += 1

    @property
    def right_level_tab(self):
        return self.data['right_level_tab']

    @property
    def global_rights(self):
        return self.data['glb_rights']

    def get_stat_CFG_keys(self):
        return list(self.data['stat_cfgs'])

    def get_guiCFG_language(self):
        return self.data['gui_main_parm']['language']


class RleFacade:
    def __init__(self, levels, glb, own_calls=()):
        self.cfg = RleCfg(levels, glb, own_calls)
        self.udb = FakeUdb()
        self.core = fake_core()
        self.core.get_userDB = lambda: self.udb
        self.client = None
        self.mirror = None

    def install(self, test, gui_root):
        for target in ('core.ui_port.cfg_port._cfg', 'UserDB.rights_manager._cfg'):     # R80: the rename target
            patch = mock.patch(target, return_value=self.cfg)
            patch.start()
            test.addCleanup(patch.stop)
        test.addCleanup(self.core.ui_jobs.stop, 2.0)
        tasker_round(self.core)
        self.client = LocalClient(self.core)
        self.mirror = CfgMirror(client=self.client, cfg=self.cfg)
        gui_root.get_ui_client = lambda: self.client
        gui_root.cfg_mirror = self.mirror
        return self

    def pump(self, win_or_writer, timeout=5.0):
        """ until the window's writer has nothing open (slow rights.* jobs run in the job thread) """
        writer = getattr(win_or_writer, '_writer', win_or_writer)
        assert threading.current_thread() is self.core.ui_tasker_thread
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.core.ui_jobs.run_fast()
            writer.poll()
            if not writer.busy():
                return
            time.sleep(0.01)
        raise AssertionError('jobs of the rights level editor not done')
