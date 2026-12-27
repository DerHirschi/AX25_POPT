"""R71 (KOORDINATION, live log): ui_access._core_call swallowed the reason of a CommandRefused and gave 0; the
windows made "no connection to the core" of it - a user saw that on saving the BBS settings while the core had
refused the arguments (DEV-BBS 0c4d9d6fa, locally for the BBS window). Now core_call_try / core_call_then_try /
core_call_result_try give (job, why) as core_query_try, and the windows that said NO_CORE show the core's reason:
the BBS settings link, the config area dialogs (cfg.set), the QSO compression switch, the NRR check of the network
map, the planner's commands and rules, the route audit thresholds and suggestions, the forward start, deleting a
station (settings), and the logs of port delete and APRS save.
Counter checks: without a client and with a lost connection (transport) it stays "no connection to the core"; a
call the core takes gives (job, ''); the old functions keep returning the bare job id. Calls MD<n>xxx only."""
import cli  # noqa: F401  (test convention: import cli first)
import unittest
from types import SimpleNamespace
from unittest import mock

from core.ui_port.client import UiClient
from core.ui_port.commands import COMMANDS, CommandRefused
from gui.guiMain import ui_access
from gui.guiMain.ui_snap_versions import SnapVersions

REASON = 'cfg.set: not plain data: builtins.set'


class Checking(UiClient):
    """ a client that runs the real argument check of the facade (Command.check_args), then takes the job """
    origin = 'local'
    role = 'admin'
    client_id = 'loc1'

    def __init__(self):
        self.sent = []

    def call(self, name, **args):
        cmd = COMMANDS.get(name)
        if cmd is not None:
            cmd.check_args(args)
        else:
            raise CommandRefused(f'{name}: refused here (test)')
        self.sent.append((name, args))
        return 7

    def subscribe(self, *_a, **_k):
        return 1

    def unsubscribe(self, *_a, **_k):
        pass

    def close(self):
        pass


class Lost(Checking):
    """ a network client whose connection is gone """
    origin = 'net'

    def call(self, name, **args):
        raise ConnectionError('connection reset by peer')


def window(client):
    return SimpleNamespace(ui_client=client,
                           ui_collector=SimpleNamespace(snap_versions=SnapVersions(), result_waiters={}, job_waiters={},
                                                        slow_takt=None, results_of=lambda c: True))


def quiet():
    """ the refusals are logged throttled (log_throttled): not asserted here, only kept out of the output """
    return mock.patch.object(ui_access, 'log_throttled')


BAD = dict(area='popt_test_area', value={1, 2}, base_version=1)     # a set: refused by the facade's check
GOOD = dict(area='popt_test_area', value={'a': 1}, base_version=1)


class TestUiAccess(unittest.TestCase):

    def test_refusal_with_its_reason(self):
        win = window(Checking())
        with quiet():
            self.assertEqual(ui_access.core_call_try(win, 'cfg.set', **BAD), (0, REASON))
        with quiet():
            self.assertEqual(ui_access.core_call_then_try(win, 'cfg.set', lambda *a: None, **BAD), (0, REASON))
        with quiet():
            self.assertEqual(ui_access.core_call_result_try(win, 'cfg.set', lambda *a: None, **BAD), (0, REASON))
        self.assertFalse(ui_access.no_connection(REASON))
        self.assertEqual(win.ui_collector.job_waiters, {})                  # refused: nothing waits for it

    def test_taken_and_the_old_functions(self):
        win = window(Checking())
        self.assertEqual(ui_access.core_call_try(win, 'cfg.set', **GOOD), (7, ''))
        done = []
        self.assertEqual(ui_access.core_call_then_try(win, 'cfg.set', lambda *a: done.append(a), **GOOD), (7, ''))
        self.assertIn(7, win.ui_collector.job_waiters)
        self.assertEqual(ui_access.core_call(win, 'cfg.set', **GOOD), 7)       # the bare job id, as before
        with quiet():
            self.assertEqual(ui_access.core_call(win, 'cfg.set', **BAD), 0)
            self.assertEqual(ui_access.core_call_then(win, 'cfg.set', lambda *a: None, **BAD), 0)

    def test_counter_check_no_client_and_lost_connection(self):
        with quiet():
            job, why = ui_access.core_call_try(SimpleNamespace(), 'cfg.set.zz_none', **GOOD)
        self.assertEqual((job, why), (0, ui_access.NO_CONNECTION))
        with quiet():
            job, why = ui_access.core_call_then_try(window(Lost()), 'cfg.set', lambda *a: None, **GOOD)
        self.assertEqual(job, 0)
        self.assertTrue(ui_access.no_connection(why), why)                     # 'cfg.set: no connection ... (...)'
        self.assertTrue(ui_access.no_connection(''))


class TestWindows(unittest.TestCase):
    """ the callers that said NO_CORE: the core's reason now, no connection still as before """

    def owner(self, client=None):
        return window(Checking() if client is None else client)


    def test_config_area_save(self):
        from gui.guiMain.core_cfg_area import CoreCfgArea, NO_CORE
        for client, want in ((Checking(), REASON), (None, NO_CORE)):
            with self.subTest(client=type(client).__name__):
                area = CoreCfgArea(self.owner(client) if client else SimpleNamespace(), 'popt_test_area')
                area.version = 1
                got = []
                with quiet():
                    self.assertEqual(area.save({1, 2}, lambda ok, error: got.append((ok, error))), 0)
                self.assertEqual(got, [(False, want)])

    def test_bbs_link(self):
        from gui.bbs_gui.bbs_settings.bbs_link import BbsLink, NO_CORE
        for owner, want in ((self.owner(), ('err', REASON)), (SimpleNamespace(), ('err', NO_CORE))):
            with self.subTest(want=want):
                with quiet():
                    req = BbsLink(owner).request('cfg.set', **BAD)
                self.assertEqual(req.poll(), want)

    def test_rules_and_qso_switch(self):
        from gui.planner.rules_remote import RemoteRules, NO_ANSWER
        refused = mock.patch('gui.planner.rules_remote.core_call_result_try', return_value=(0, 'rule: too many'))
        got = []
        with refused:
            RemoteRules(self.owner())._send('automation.rules_add', got.append, rule={})
        self.assertEqual(got, [dict(NO_ANSWER, reason='rule: too many')])
        got = []
        with mock.patch('gui.planner.rules_remote.core_call_result_try', return_value=(0, ui_access.NO_CONNECTION)):
            RemoteRules(self.owner())._send('automation.rules_add', got.append, rule={})
        self.assertEqual(got, [dict(NO_ANSWER)])                                # no connection: as before

        from gui.guiMain import qso_comp_menu as qm
        notes = []
        menu = qm.QsoCompMenu(SimpleNamespace(sysMsg_to_qso=lambda text, _ch: notes.append(text)),
                              lambda k: '{}' if k == 'qcomp_refused' else k)
        with mock.patch.object(qm, 'core_call_result_try', return_value=(0, 'conn.comp_set: no channel 3')):
            menu.switch(3, True)
        with mock.patch.object(qm, 'core_call_result_try', return_value=(0, '')):
            menu.switch(3, True)
        self.assertEqual(notes, ['conn.comp_set: no channel 3', 'no connection to the core'])


    def test_forward_start(self):
        from gui.bbs_gui import guiBBS_fwd_start as fs
        UA = 'gui.bbs_gui.guiBBS_fwd_start.ui_access'
        for why, want in (('bbs.fwd_start: MD2BBS is no partner', 'bbs.fwd_start: MD2BBS is no partner'),
                          (ui_access.NO_CONNECTION, fs.FAILED)):
            with self.subTest(why=why), mock.patch(UA + '.client_of', return_value=None), \
                    mock.patch(UA + '.core_call_try', return_value=(0, why)):
                self.assertEqual(fs.StartJobs(object(), ['MD2BBS']).results, {'MD2BBS': (False, want)})

    def test_station_delete_says_the_reason(self):
        from gui.settings import core_link
        with mock.patch.object(core_link, 'connected', return_value=True), \
                mock.patch.object(core_link, 'owner_of', side_effect=lambda w: w), quiet():
            self.assertEqual(core_link.call_then_try(self.owner(), 'cfg.set', lambda *a: None, **BAD), (0, REASON))
        with mock.patch.object(core_link, 'connected', return_value=False):
            self.assertEqual(core_link.call_then_try(self.owner(), 'stat.delete', lambda *a: None, call='MD2ABC'),
                             (0, core_link.NO_CORE))


if __name__ == '__main__':
    unittest.main()
