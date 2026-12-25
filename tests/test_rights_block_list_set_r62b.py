""" R62b (KOORDINATION>RECHTE-43): rights.block_list_set - the rights block list (glb_rights['block_list'], A23)
over the facade, with the conditions of DEV-Security:
(1) local only, never in NET_COMMANDS (NetSession admin and local operator refused);
(2) saved before the answer (an added call is a withdrawal), a failed save is JobFailed, never ok;
(3) never an own call (also not one of its SSIDs);
(4) errors name the reason and the position only, no echo of the entry; the audit holds added/removed, cut;
(5) parse or save raising: the list in force stays the old one (B-0318), with raising stubs.
"""
import copy
import time
import unittest
from unittest import mock

import UserDB.rights_ui_port as rup
from core.ui_port import COMMANDS, LocalClient
from core.ui_port.commands import CommandRefused, dispatch
from core.ui_port.jobs import JobFailed
from test_ui_port_s2_facade import Rec, cid, fake_core, tasker_round

NAME = 'rights.block_list_set'
OWN = ('MD1OWN', 'MD1OWN-7')


class FakeCfg:
    """ the POPT_CFG part the command touches """
    def __init__(self, block_list=()):
        self.glb = {'default_level': 'basic', 'block_list': list(block_list)}
        self.sets = []

    @property
    def global_rights(self):
        return self.glb

    def set_global_rights(self, new):
        self.sets.append(copy.deepcopy(new))
        self.glb = copy.deepcopy(new)

    def get_stat_CFG_keys(self):
        return list(OWN)


class FakeSecurity:
    def __init__(self, fail=False):
        self.audits, self.fail = [], fail

    def audit(self, *args, **kw):
        if self.fail:
            raise RuntimeError('audit down')
        self.audits.append((args, kw))


class Base(unittest.TestCase):
    def setUp(self):
        self.cfg = FakeCfg(['MD5AAA'])
        self.sec = FakeSecurity()
        self.core = fake_core()
        self.core.get_security = lambda: self.sec
        self.stored = []
        p = mock.patch.object(rup, '_popt_cfg', return_value=self.cfg)
        p.start()
        self.addCleanup(p.stop)

    def store_ok(self, cfg, glb):
        self.stored.append(copy.deepcopy(glb))
        cfg.set_global_rights(glb)
        return ''

    def call(self, calls, store=None):
        with mock.patch.object(rup, '_store_glb', side_effect=store or self.store_ok):
            return COMMANDS[NAME].fnc(self.core, calls=calls)


class TestRegistration(unittest.TestCase):
    def test_admin_local_only_result(self):
        c = COMMANDS[NAME]
        self.assertEqual((c.role, c.local_only, c.slow, c.result), ('admin', True, True, True))

    def test_never_from_afar(self):
        from test_ui_port_s2_security import NET_COMMANDS
        self.assertNotIn(NAME, NET_COMMANDS)
        cfg = FakeCfg(['MD5AAA'])
        core = fake_core()
        self.addCleanup(core.ui_jobs.stop, 2.0)
        with mock.patch.object(rup, '_popt_cfg', return_value=cfg), \
                mock.patch.object(rup, '_store_glb') as store:
            for origin, role in (('net', 'admin'), ('local', 'operator'), ('net', 'operator')):
                for calls in (['MD6BBB'], []):          # adding and removing (unblocking) alike
                    with self.subTest(origin=origin, role=role, calls=calls), self.assertRaises(CommandRefused):
                        dispatch(core, origin, role, NAME, {'calls': calls}, client=cid(core, origin, role))
        store.assert_not_called()
        self.assertEqual(cfg.glb['block_list'], ['MD5AAA'])


class TestBlockListSet(Base):
    def test_add_and_remove_saved_and_audited_once(self):
        got = self.call(['md6bbb', 'MD7CCC-2', 'MD6BBB'])
        self.assertEqual(got, {'calls': ['MD6BBB', 'MD7CCC-2'], 'added': ['MD6BBB', 'MD7CCC-2'],
                               'removed': ['MD5AAA']})
        self.assertEqual(len(self.stored), 1)
        self.assertEqual(self.stored[0]['block_list'], ['MD6BBB', 'MD7CCC-2'])
        self.assertEqual(self.stored[0]['default_level'], 'basic')         # the rest of glb_rights kept
        self.assertEqual(self.sec.audits, [(('rights', 'block_list_set'),
                                            {'added': ['MD6BBB', 'MD7CCC-2'], 'removed': ['MD5AAA']})])

    def test_unchanged_no_save_no_audit(self):
        self.assertEqual(self.call(['md5aaa']), {'calls': ['MD5AAA'], 'added': [], 'removed': []})
        self.assertEqual((self.stored, self.sec.audits), ([], []))

    def test_own_call_refused(self):
        for bad in ('MD1OWN', 'md1own-3', 'MD1OWN-7'):
            with self.subTest(bad=bad):
                with self.assertRaises(JobFailed) as cm:
                    self.call(['MD6BBB', bad])
                self.assertIn('entry 2', str(cm.exception))
                self.assertIn('own call', str(cm.exception))
        self.assertEqual((self.stored, self.sec.audits, self.cfg.glb['block_list']), ([], [], ['MD5AAA']))

    def test_errors_name_position_not_entry(self):
        cases = ((['MD6BBB', 'X<B>Y'], 'entry 2: no valid call'), (['MD6BBB', 7], 'entry 2: not a text'),
                 ([''], 'entry 1: no valid call'), (['MD6' + 'Q' * 300], 'entry 1: no valid call'),
                 (['MD6BBB-1-2'], 'entry 1: no valid call'))
        for calls, reason in cases:
            with self.subTest(calls=calls):
                with self.assertRaises(JobFailed) as cm:
                    self.call(calls)
                text = str(cm.exception)
                self.assertIn(reason, text)
                for item in calls:
                    if isinstance(item, str) and item:
                        self.assertNotIn(item, text)
                        self.assertNotIn(item.upper(), text)
        self.assertEqual((self.stored, self.cfg.glb['block_list']), ([], ['MD5AAA']))

    def test_too_many(self):
        with self.assertRaises(JobFailed):
            self.call(['MD6BBB'] * (rup.BLOCK_LIST_MAX + 1))
        self.assertEqual(self.stored, [])

    def test_audit_cut(self):
        calls = [f'MD6{chr(65 + i // 26)}{chr(65 + i % 26)}' for i in range(rup.AUDIT_CALLS_MAX + 20)]
        self.call(calls)
        (_args, kw), = self.sec.audits
        self.assertEqual(set(kw), {'added', 'removed'})
        self.assertEqual(len(kw['added']), rup.AUDIT_CALLS_MAX)
        self.assertEqual(kw['removed'], ['MD5AAA'])

    def test_audit_failure_logged_change_stays(self):
        self.sec.fail = True
        with self.assertLogs('PoPT', 'WARNING'):
            got = self.call(['MD6BBB'])
        self.assertEqual(got['added'], ['MD6BBB'])
        self.assertEqual(self.cfg.glb['block_list'], ['MD6BBB'])


class TestSameCallRule(unittest.TestCase):
    def test_like_wizard_checks(self):
        """ the facade's copy of the rule says what core.wizard.checks.is_valid_call says (the GUI parses with it) """
        from core.wizard.checks import is_valid_call
        for call in ('MD1AAA', 'MD1AAA-15', 'MD1AAA-16', 'MD1-A-B', 'MD\u00c41', 'X<B>Y', '', 'MD1AAA-',
                     '-1', 'MD1AAAAAAA', 'md1aaa', 'CQ', 'MD1AAA-0', '123456'):
            with self.subTest(call=call):
                self.assertEqual(rup._valid_call(call.strip().upper()), is_valid_call(call.strip().upper()))
        # the one difference on purpose: is_valid_call drops inner blanks, the facade refuses such an entry (the GUI
        # splits its field at blanks, so it never sends one)
        self.assertTrue(is_valid_call('MD1 AAA'))
        self.assertFalse(rup._valid_call('MD1 AAA'))


class TestFailClosed(Base):
    """ condition (2) and (5): a failed or raising save is JobFailed and the old list is back in force """
    def assert_old_list(self):
        self.assertEqual(self.cfg.glb['block_list'], ['MD5AAA'])
        self.assertEqual(self.sec.audits, [])

    def test_save_not_written(self):
        def store(cfg, glb):
            cfg.set_global_rights(glb)              # in memory, then the file was not written
            return 'popt_cfg not written (see log)'
        with self.assertRaises(JobFailed) as cm:
            self.call(['MD6BBB'], store=store)
        self.assertIn('not saved', str(cm.exception))
        self.assert_old_list()

    def test_save_raises(self):
        def store(cfg, glb):
            cfg.set_global_rights(glb)
            raise OSError('disk gone')
        with self.assertLogs('PoPT', 'ERROR'), self.assertRaises(JobFailed):
            self.call(['MD6BBB'], store=store)
        self.assert_old_list()

    def test_parse_raises(self):
        with mock.patch.object(rup, '_valid_call', side_effect=RuntimeError('broken')), \
                self.assertRaises(RuntimeError):
            self.call(['MD6BBB'])
        self.assertEqual(self.stored, [])
        self.assert_old_list()

    def test_saved_synchronously(self):
        """ the real store: set, save and flush before the command returns (not a background save) """
        order = []
        cfg = self.cfg
        cfg.save_MAIN_CFG_to_file = lambda: order.append('save')
        cfg.flush_saves = lambda timeout: order.append('flush') or True
        real_set = cfg.set_global_rights
        cfg.set_global_rights = lambda new: order.append('set') or real_set(new)
        stats = iter([(1, 1, 1), (1, 2, 1)])                     # the main file changed on disk
        with mock.patch.object(rup, '_stat', side_effect=lambda path: next(stats)):
            got = COMMANDS[NAME].fnc(self.core, calls=['MD6BBB'])
        self.assertEqual(order, ['set', 'save', 'flush'])
        self.assertEqual(got['added'], ['MD6BBB'])

    def test_flush_timeout_is_failure(self):
        cfg = self.cfg
        cfg.save_MAIN_CFG_to_file = lambda: None
        cfg.flush_saves = lambda timeout: False
        with mock.patch.object(rup, '_stat', return_value=(1, 1, 1)), self.assertRaises(JobFailed):
            COMMANDS[NAME].fnc(self.core, calls=['MD6BBB'])
        self.assert_old_list()

    def test_file_unchanged_is_failure(self):
        cfg = self.cfg
        cfg.save_MAIN_CFG_to_file = lambda: None
        cfg.flush_saves = lambda timeout: True
        with mock.patch.object(rup, '_stat', return_value=(1, 1, 1)), self.assertRaises(JobFailed) as cm:
            COMMANDS[NAME].fnc(self.core, calls=['MD6BBB'])
        self.assertIn('not written', str(cm.exception))
        self.assert_old_list()


class TestThroughTheClient(Base):
    def run_job(self, **args):
        self.addCleanup(self.core.ui_jobs.stop, 2.0)
        tasker_round(self.core)
        client = LocalClient(self.core, role='admin')
        rec = Rec()
        client.subscribe(rec, kinds={'job_done'})
        with mock.patch.object(rup, '_store_glb', side_effect=self.store_ok):
            client.call(NAME, **args)
            self.core.ui_jobs.run_fast()
            end = time.monotonic() + 5.0
            while time.monotonic() < end:
                self.core.ui_events.drain_owned()
                done = [f for k, f in rec.got if k == 'job_done']
                if done:
                    return done[-1]
                time.sleep(0.01)
        self.fail('no job_done')

    def test_ok_and_refused(self):
        done = self.run_job(calls=['MD6BBB'])
        self.assertTrue(done['ok'])
        self.assertEqual(done['result']['added'], ['MD6BBB'])

    def test_own_call_job_failed_not_ok(self):
        done = self.run_job(calls=['MD1OWN-2'])
        self.assertFalse(done['ok'])
        self.assertIn('own call', done['error'])
        self.assertNotIn('MD1OWN', done['error'])


if __name__ == '__main__':
    unittest.main()
