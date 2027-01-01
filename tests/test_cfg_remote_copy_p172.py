import cli  # noqa: F401  (import order: avoids circular imports)
""" PRIO 172 S1/S2 (KOORDINATION>GUI-263..267, user): the settings of a remote GUI showed the config of the GUI's
computer - its CfgMirror always read POPT_CFG of its own process. Now a network client's mirror reads a copy of the
core's config (cfg.get per area, the core's versions and epoch); writing sends only the changed paths (cfg.patch
with version and epoch), never '***'; the GUI's own areas stay this computer's.

Real core side: core/ui_port/cfg_port (cfg.get / cfg.patch / cfg.set) through a NetSession (origin 'net': the
answers are redacted as over the network), the core's config and the GUI computer's file differ
(tests/core_cfg_world). The epoch tests need the core's epoch (DEV-Core aacf17968, picked together). """
import threading
import time
import unittest
from unittest import mock

from cfg import cfg_mirror as M
from cfg.cfg_remote_copy import NoPatch, patch_changes
from core.ui_port.client import NetSession
from core_cfg_world import CoreCfgWorld

PASS = 'core-secret-1'          # not a real secret: the stored value the GUI never sees


def mqtt(**over):
    from cfg.popt_config import Main_CFG
    value = Main_CFG().get_area('mqtt_cfg')[1]
    value.update(over)
    return value


HOST = '192.0.2.20'             # RFC 5737: an address the core redacts (an unset one reaches the GUI as '')
CORE = mqtt(prefix='core', publish_interval_s=120, mqtt_pass=PASS, host=HOST)
LOCAL = mqtt(prefix='local', publish_interval_s=30, mqtt_pass='local-pw')


class TestPatchChanges(unittest.TestCase):
    def test_paths_of_a_change(self):
        old = {'a': 1, 'b': {'c': 2, 'd': [1, 2]}, 'pw': '***'}
        self.assertEqual(patch_changes(old, dict(old)), {})
        self.assertEqual(patch_changes(old, dict(old, a=5)), {'a': 5})
        self.assertEqual(patch_changes(old, dict(old, b={'c': 3, 'd': [1, 9]})), {'b.c': 3, 'b.d.1': 9})
        self.assertEqual(patch_changes(old, dict(old, n='x')), {'n': 'x'})                     # a new key
        self.assertEqual(patch_changes(old, dict(old, b={'c': 2, 'd': [1]})), {'b.d': [1]})     # list shorter
        self.assertEqual(patch_changes(old, dict(old, b={'d': [1, 2]})), {'b': {'d': [1, 2]}})  # key removed

    def test_int_keys_by_their_digits(self):
        self.assertEqual(patch_changes({0: {'x': 1}, 1: {'x': 1}}, {0: {'x': 1}, 1: {'x': 2}}), {'1.x': 2})

    def test_no_paths(self):
        cases = (
            ({'pw': '***', 'k': {'a': 1}}, {'pw': '***'}),       # a key removed at the root
            ([1, 2], [1, 2, 3]),                                 # the root list itself
            ({'b': {'pw': '***', 'x': 1}}, {'b': {'pw': '***'}}),  # the subtree to send holds '***'
            ({str(i): 0 for i in range(70)}, {str(i): 1 for i in range(70)}),  # more than 64 paths
            ({'a.b': 1}, {'a.b': 2}),                            # a key a path cannot name
        )
        for old, new in cases:
            with self.subTest(old=str(old)[:40]):
                with self.assertRaises(NoPatch):
                    patch_changes(old, new)

    def test_a_mark_normalized_away_is_unchanged(self):
        """ a writer made the host '***' '' (set_mqtt_cfg): never sent - the core's address stays """
        old = {'host': '***', 'pw': '***', 'x': 1}
        self.assertEqual(patch_changes(old, {'host': '', 'pw': None, 'x': 2}), {'x': 2})
        self.assertEqual(patch_changes(old, {'host': 'broker.example', 'pw': '***', 'x': 1}),
                         {'host': 'broker.example'})

    def test_whole_area_keeps_the_marks(self):
        from cfg.cfg_remote_copy import keep_marks
        old = {'host': '***', 'list': [1, 2], 'k': {'pw': '***'}}
        self.assertEqual(keep_marks(old, {'host': '', 'list': [1], 'k': {'pw': ''}}),
                         {'host': '***', 'list': [1], 'k': {'pw': '***'}})

    def test_never_a_mark(self):
        old = {'pw': '***', 'list': [{'pw': '***', 'x': 1}]}
        changes = patch_changes(old, {'pw': '***', 'list': [{'pw': '***', 'x': 2}]})
        self.assertEqual(changes, {'list.0.x': 2})


class TestRemoteMirror(unittest.TestCase):
    def setUp(self):
        self.world = CoreCfgWorld(self, {'mqtt_cfg': CORE}, gui={'mqtt_cfg': LOCAL})
        patch = mock.patch('cfg.cfg_mirror._main_cfg', lambda: self.world.gui_cfg)
        patch.start()
        self.addCleanup(patch.stop)
        self._stop = threading.Event()
        loop = threading.Thread(target=self._core_loop, name='test-core', daemon=True)
        loop.start()
        self.addCleanup(loop.join, 2.0)
        self.addCleanup(self._stop.set)
        self.client = NetSession(self.world.core, 'admin', account='MD2GUI')
        self.addCleanup(self.client.close)
        self.mirror = M.CfgMirror(client=self.client)
        self.addCleanup(self.mirror.close)

    def _core_loop(self):
        """ the core's rounds: a network client's query waits for the core, as over the net """
        while not self._stop.is_set():
            self.world.core.ui_jobs.run_fast()
            self.world.core.ui_events.drain_owned()
            time.sleep(0.005)

    def core_mqtt(self):
        return self.world.core_cfg.get_area('mqtt_cfg')[1]

    @staticmethod
    def wait(until, budget=5.0):
        end = time.time() + budget
        while time.time() < end and not until():
            time.sleep(0.02)
        return bool(until())

    def test_reads_the_core_not_this_computer(self):
        self.assertTrue(self.mirror.remote)
        got = self.mirror.get_mqtt_cfg()
        self.assertEqual((got['prefix'], got['publish_interval_s']), ('core', 120))
        self.assertEqual(got['mqtt_pass'], '***')           # redacted over the net, never this computer's
        self.assertEqual(self.mirror.version('mqtt_cfg'), self.world.core_cfg.versions.get('mqtt_cfg'))

    def test_gui_areas_stay_local(self):
        self.world.gui_cfg.set_CFG_by_key('gui_main_parm', dict(self.world.gui_cfg.get_CFG_by_key('gui_main_parm'),
                                                                 gui_lang=3))
        self.assertEqual(self.mirror.get_CFG_by_key('gui_main_parm')['gui_lang'], 3)
        self.mirror.set_gui('gui_main_parm', dict(self.mirror.get_CFG_by_key('gui_main_parm'), gui_lang=4))
        self.assertEqual(self.world.gui_cfg.get_CFG_by_key('gui_main_parm')['gui_lang'], 4)

    def test_save_sends_only_changed_paths_and_keeps_the_secret(self):
        self.mirror.get_mqtt_cfg()
        if not self.mirror.epoch:
            self.skipTest('the core gives no epoch yet (DEV-Core aacf17968)')
        sent = []
        real = self.client.call
        self.client.call = lambda name, **args: sent.append((name, args)) or real(name, **args)
        with self.mirror.transaction() as tx:
            tx.set_mqtt_cfg(dict(tx.get_mqtt_cfg(), prefix='new'))
        self.assertEqual([n for n, _a in sent], ['cfg.patch'])
        args = sent[0][1]
        self.assertEqual(args['changes'], {'prefix': 'new'})
        self.assertEqual(args['epoch'], self.mirror.epoch)
        self.assertNotIn('***', repr(args))
        self.assertTrue(self.wait(lambda: self.core_mqtt()['prefix'] == 'new'))
        core = self.core_mqtt()
        self.assertEqual((core['mqtt_pass'], core['publish_interval_s']), (PASS, 120))
        self.assertEqual(self.world.gui_cfg.get_area('mqtt_cfg')[1]['prefix'], 'local')   # this computer: as it was

    def test_cfg_changed_reads_again(self):
        self.mirror.get_mqtt_cfg()
        self.world.core_cfg.set_area('mqtt_cfg', dict(self.core_mqtt(), prefix='other'),
                                     self.world.core_cfg.versions.get('mqtt_cfg'))
        self.mirror.on_cfg_changed('mqtt_cfg', self.world.core_cfg.versions.get('mqtt_cfg'))
        self.assertTrue(self.wait(lambda: self.mirror.get_mqtt_cfg()['prefix'] == 'other'))

    def test_area_that_goes_whole_keeps_the_core_secret(self):
        """ a removed key: no paths - cfg.set of the area with '***' where the GUI read it (the core keeps it) """
        self.mirror.get_mqtt_cfg()
        if not self.mirror.epoch:
            self.skipTest('the core gives no epoch yet (DEV-Core aacf17968)')
        value = dict(self.mirror.get_mqtt_cfg(), host='', prefix='whole')
        value.pop('discovery_prefix')
        name, args = self.mirror.remote_job('mqtt_cfg', M.to_wire(value), self.mirror.version('mqtt_cfg'))
        self.assertEqual(name, 'cfg.set')
        self.assertEqual((args['value']['mqtt_pass'], args['value']['host']), ('***', '***'))
        self.client.call(name, **args)
        self.assertTrue(self.wait(lambda: self.core_mqtt()['prefix'] == 'whole'))
        self.assertEqual((self.core_mqtt()['mqtt_pass'], self.core_mqtt()['host']), (PASS, HOST))

    def test_an_area_never_read_is_never_sent(self):
        """ SECURITY>GUI-40: the load failed - the page shows the factory value; saving sends nothing (not a cfg.set
        of factory values with version 0) and says why; once read the patch goes """
        sent = []
        real_call, real_query = self.client.call, self.client.query
        self.client.call = lambda name, **args: sent.append((name, args)) or real_call(name, **args)

        def refused(name, **args):
            if args.get('area') == 'mqtt_cfg':
                raise RuntimeError('no connection')
            return real_query(name, **args)
        self.client.query = refused
        self.mirror.get_CFG_by_key('digi_cfg')          # another area read: the epoch is there
        self.assertEqual(self.mirror.get_mqtt_cfg()['prefix'], '')     # the factory value, not the station's
        with self.mirror.transaction() as tx:
            tx.set_mqtt_cfg(dict(tx.get_mqtt_cfg(), prefix='factory'))
        self.assertEqual(sent, [])
        self.assertIn('not read from the station', tx.applied['mqtt_cfg'][1])
        with self.assertRaises(M.MirrorWriteError):
            self.mirror.set('mqtt_cfg', dict(LOCAL, prefix='x'))
        self.assertEqual(sent, [])
        self.client.query = real_query                  # counter-check: read now, the patch goes
        self.assertTrue(self.mirror._remote.load_now('mqtt_cfg'))
        if not self.mirror.epoch:
            self.skipTest('the core gives no epoch yet (DEV-Core aacf17968)')
        with self.mirror.transaction() as tx:
            tx.set_mqtt_cfg(dict(tx.get_mqtt_cfg(), prefix='read'))
        self.assertEqual([n for n, _a in sent], ['cfg.patch'])
        self.assertTrue(self.wait(lambda: self.core_mqtt()['prefix'] == 'read'))
        self.assertEqual(self.core_mqtt()['mqtt_pass'], PASS)

    def test_another_epoch_is_refused(self):
        self.mirror.get_mqtt_cfg()
        if not self.mirror.epoch:
            self.skipTest('the core gives no epoch yet (DEV-Core aacf17968)')
        self.mirror._remote.cfg.versions.epoch = 'not-this-run'
        job = self.mirror.set('mqtt_cfg', dict(LOCAL, mqtt_pass='***', prefix='x'))
        self.assertTrue(job)
        time.sleep(0.3)
        self.assertEqual(self.core_mqtt()['prefix'], 'core')        # nothing written


class TestLoaderShare(unittest.TestCase):
    """ the loader shares the control connection with the GUI thread (WEB-56): only ports and stations ahead, a
    data area read in the GUI thread is fetched by the loader, a config area at its read """

    def test_order_and_data_areas(self):
        """ GUI-279: every config area at the login (ports and stations first), a data area only when asked """
        from cfg import cfg_remote_copy as R
        from cfg.popt_config import Main_CFG
        asked, threads = [], []

        class Client:
            origin = 'net'

            def query(self, name, **args):
                asked.append(args['area'])
                threads.append(threading.current_thread() is threading.main_thread())
                return {'area': args['area'], 'version': 1, 'value': {}, 'epoch': 'e1'}

        local = Main_CFG()
        with mock.patch.object(R, 'PAUSE_S', 0.0), mock.patch('cfg.cfg_mirror._main_cfg', lambda: local):
            mirror = M.CfgMirror(client=Client())
            self.addCleanup(mirror.close)
            self.assertTrue(TestRemoteMirror.wait(lambda: len(asked) >= 2))
            self.assertEqual(asked[:2], ['port_cfgs', 'stat_cfgs'])    # GUI-279: every config area, these first
            self.assertTrue(TestRemoteMirror.wait(lambda: 'digi_cfg' in asked))
            self.assertNotIn('conn_history', asked)             # a data area: never ahead
            mirror.get_CFG_by_key('conn_history')               # ... asked by a window: in the loader
            self.assertTrue(TestRemoteMirror.wait(lambda: 'conn_history' in asked))
            self.assertTrue(TestRemoteMirror.wait(lambda: 'guestbook' in asked))    # GCV-9: a config area, read
            self.assertFalse(any(threads))                      # all of it in the loader
            before = len(asked)
            mirror.get_digi_CFG()                               # read already: no request
            self.assertEqual(len(asked), before)


class TestLocalUnchanged(unittest.TestCase):
    def test_local_client_reads_the_process_config(self):
        world = CoreCfgWorld(self, {'mqtt_cfg': CORE}, gui={'mqtt_cfg': LOCAL})
        mirror = M.CfgMirror(client=world.main.ui_client, cfg=world.core_cfg)
        self.assertFalse(mirror.remote)
        self.assertIsNone(mirror.epoch)
        self.assertEqual(mirror.get_mqtt_cfg()['prefix'], 'core')


if __name__ == '__main__':
    unittest.main()
