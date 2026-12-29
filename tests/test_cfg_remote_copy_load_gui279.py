import cli  # noqa: F401  (import order: avoids circular imports)
""" GUI-2-289 / KOORDINATION>GUI-279 (R79, decided): under load the net client refused the GUI thread's cfg.get of
RemoteCopy.load_now ('control connection busy'), the area stayed unread, Main_CFG.get_CFG_aprs_ais raised KeyError
and the MH window (and others) did not open. Now:
  (a) an area still not read gives its reader a COPY of the factory value (never the factory object), the loader
      reads it next; writing it stays refused (NotRead -> MirrorWriteError) until the station's value came;
  (b) the GUI thread's cfg.get asks again while the line is busy, up to LOAD_WAIT_S;
  and at the login every config area is read in the loader (the ports and stations first, no data area).
A busy stand-in client for every reader of the mirror's table (what windows read at their build). Counter-check:
on the base the readers raised KeyError. Tk-free. """
import inspect
import copy
import threading
import time
import unittest
from unittest import mock

from cfg import cfg_mirror as M
from cfg import cfg_remote_copy as R
from cfg.popt_config import Main_CFG


class CtlBusy(Exception):
    """ named as the net client's refusal (core/ui_port/net/client.CtlBusy) """


class BusyClient:
    origin = 'net'

    def __init__(self, busy=True, values=None, busy_main=0):
        self.busy = busy
        self.busy_main = busy_main          # times the GUI thread finds the line busy (the loader never)
        self.asked = []
        self.lock = threading.Lock()
        self.values = values or {}

    def query(self, name, **args):
        area = args['area']
        with self.lock:
            main = threading.current_thread() is threading.main_thread()
            self.asked.append((area, main))
            if main and self.busy_main > 0:
                self.busy_main -= 1
                raise CtlBusy('cfg.get: control connection busy (a large result is on its way)')
        if self.busy:
            raise CtlBusy('cfg.get: control connection busy (a large result is on its way)')
        return {'area': area, 'version': 3, 'value': self.values.get(area, {}), 'epoch': 'e1'}


def wait(cond, budget=3.0):
    end = time.monotonic() + budget
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.01)
    return False


class _Base(unittest.TestCase):
    def mirror(self, client, wait_s=0.03):
        local = Main_CFG()
        for p in (mock.patch.object(R, 'PAUSE_S', 0.0), mock.patch.object(R, 'LOAD_WAIT_S', wait_s),
                  mock.patch('cfg.cfg_mirror._main_cfg', lambda: local)):
            p.start()
            self.addCleanup(p.stop)
        mirror = M.CfgMirror(client=client)
        self.addCleanup(mirror.close)
        return mirror, local


def _readers_without_args():
    for name in sorted(M.READER_AREAS):
        fn = getattr(Main_CFG, name, None)
        if fn is None:
            continue
        params = [p for p in inspect.signature(fn).parameters.values() if p.name != 'self']
        if all(p.default is not p.empty or p.kind in (p.VAR_POSITIONAL, p.VAR_KEYWORD) for p in params):
            yield name


class TestUnderLoad(_Base):
    def test_every_reader_gets_a_value_while_the_line_is_busy(self):
        client = BusyClient(busy=True)
        mirror, _local = self.mirror(client)
        bad = {}
        names = list(_readers_without_args())
        self.assertGreater(len(names), 40)
        for name in names:
            try:
                getattr(mirror, name)()
            except Exception as ex:     # noqa: BLE001 - collected: the window would not open
                bad[name] = repr(ex)
        self.assertEqual(bad, {})
        self.assertIn('aprs_ais', mirror._remote.stand_in)
        self.assertNotIn('aprs_ais', mirror._remote.loaded)

    def test_the_stand_in_is_a_copy_of_the_factory_value(self):
        mirror, local = self.mirror(BusyClient(busy=True))
        got = mirror.get_CFG_aprs_ais()
        self.assertEqual(got, local.get_default_CFG_by_key('aprs_ais'))
        got['ais_run'] = 'changed'
        self.assertNotEqual(mirror._remote.cfg._config['aprs_ais'].get('ais_run'), 'changed')
        self.assertNotEqual(local.get_default_CFG_by_key('aprs_ais').get('ais_run'), 'changed')

    def test_not_saved_before_the_station_value_came(self):
        client = BusyClient(busy=True)
        mirror, _local = self.mirror(client)
        value = mirror.get_CFG_aprs_ais()
        with self.assertRaises(M.MirrorWriteError):
            mirror.set('aprs_ais', value)                       # factory values never go out (SECURITY>GUI-40)
        client.busy = False
        self.assertTrue(wait(lambda: 'aprs_ais' in mirror._remote.loaded))     # the loader read it next
        self.assertNotIn('aprs_ais', mirror._remote.stand_in)
        self.assertEqual(mirror.get_CFG_aprs_ais(), {})         # the station's value now

    def test_the_gui_thread_waits_for_a_busy_line_up_to_a_second(self):
        client = BusyClient(busy=False, busy_main=3)           # the GUI thread finds it busy three times
        with mock.patch.object(R.RemoteCopy, 'prefetch', lambda self, areas=None: None):     # no loader now
            mirror, _local = self.mirror(client, wait_s=1.0)
            mirror.get_digi_CFG()
        self.assertIn('digi_cfg', mirror._remote.loaded)
        self.assertNotIn('digi_cfg', mirror._remote.stand_in)
        self.assertGreaterEqual([a for a, main in client.asked if main].count('digi_cfg'), 4)

    def test_without_waiting_the_reader_still_gets_a_value(self):
        client = BusyClient(busy=True)
        mirror, _local = self.mirror(client, wait_s=0.0)
        start = time.monotonic()
        mirror.get_digi_CFG()
        self.assertLess(time.monotonic() - start, 0.5)
        self.assertIn('digi_cfg', mirror._remote.stand_in)


class TestFactoryBasedSave(_Base):
    """ SECURITY>GUI-42 MUSS: a window opened on the factory copy, then the station's value came (core version the
    same or another), then a second reader read it, then the first window saves: refused - no factory value goes
    to the core. A window opened after the load saves its real change """
    STATION = {'ais_run': True, 'ais_host': ['***', 10093], 'ais_lat': 52.5, 'ais_lon': 13.4}

    def run_case(self, version):
        client = BusyClient(busy=True, values={'aprs_ais': dict(self.STATION)})
        mirror, _local = self.mirror(client)
        first = mirror.get_CFG_aprs_ais()                       # the window on the factory copy
        client.busy = False
        real_query = client.query
        client.query = lambda name, **a: dict(real_query(name, **a), version=version)
        self.assertTrue(wait(lambda: 'aprs_ais' in mirror._remote.loaded))
        second = mirror.get_CFG_aprs_ais()                      # another reader after the load: base is fresh
        self.assertEqual(second['ais_lat'], 52.5)
        sent = []
        client.call = lambda name, **args: sent.append((name, args)) or 1
        first['ais_lat'] = 48.0                                 # its one real change, the rest factory values
        with self.assertRaises(M.MirrorWriteError) as refused:
            mirror.set('aprs_ais', first)
        from fnc.str_fnc import get_strTab
        self.assertIn(get_strTab('cfg_factory_based', _local.get_guiCFG_language()), str(refused.exception))
        self.assertEqual(sent, [])
        second['ais_lat'] = 48.0                                # a window that read the station's value
        mirror.set('aprs_ais', second)
        self.assertEqual([n for n, _a in sent], ['cfg.patch'])
        self.assertEqual(sent[0][1]['changes'], {'ais_lat': 48.0})

    def test_core_version_the_same_as_the_copy(self):
        self.run_case(0)

    def test_core_version_another(self):
        self.run_case(5)

    def test_hint_in_every_language(self):
        from fnc.str_fnc import get_strTab
        texts = [get_strTab('cfg_factory_based', lang) for lang in range(11)]
        self.assertTrue(all(x and x != 'cfg_factory_based' for x in texts))
        self.assertEqual(len(set(texts)), 11)

    def test_a_station_key_the_factory_lacks_is_never_deleted(self):
        """ SECURITY>GUI-43: the station holds a key the factory copy has not (a further entry below a dict): the
        window on the copy lacks it too, its save would delete it at the core - refused, nothing sent """
        factory = {'ais_run': False, 'ais_ports': {'1': 'MD2AAA'}}
        station = {'ais_run': True, 'ais_ports': {'1': 'MD2AAA', '2': 'MD2BBB'}}
        client = BusyClient(busy=True, values={'aprs_ais': station})
        mirror, _local = self.mirror(client)
        with mock.patch.object(mirror._remote.cfg, 'get_default_CFG_by_key', lambda area: copy.deepcopy(factory)):
            first = mirror.get_CFG_aprs_ais()                   # the factory copy: port 2 unknown
        self.assertEqual(first['ais_ports'], {'1': 'MD2AAA'})
        client.busy = False
        self.assertTrue(wait(lambda: 'aprs_ais' in mirror._remote.loaded))
        sent = []
        client.call = lambda name, **args: sent.append((name, args)) or 1
        first['ais_run'] = True                                 # as the station's: only port 2 lacks
        with self.assertRaises(M.MirrorWriteError):
            mirror.set('aprs_ais', first)
        self.assertEqual(sent, [])

    def test_resets_to_factory(self):
        station, factory = {'a': 1, 'b': {'c': 2, 'd': 3}}, {'a': 0, 'b': {'c': 0, 'd': 3}}
        self.assertTrue(R.resets_to_factory(station, {'a': 0, 'b': {'c': 2, 'd': 3}}, factory))
        self.assertTrue(R.resets_to_factory(station, {'a': 1, 'b': {'c': 0, 'd': 3}}, factory))
        self.assertFalse(R.resets_to_factory(station, {'a': 7, 'b': {'c': 2, 'd': 3}}, factory))
        self.assertFalse(R.resets_to_factory(station, dict(station), factory))
        self.assertFalse(R.resets_to_factory(station, {'a': 1, 'b': {'c': 2, 'd': 3}, 'e': 0}, factory))
        self.assertFalse(R.resets_to_factory({'h': '***'}, {'h': ''}, {'h': ''}))      # a mark normalized away
        self.assertTrue(R.resets_to_factory({'a': 1, 'x': 5}, {'a': 1}, {'a': 0}))          # x would be deleted
        self.assertFalse(R.resets_to_factory({'a': 1, 'x': 5}, {'a': 1}, {'a': 0, 'x': 0}))  # x in the factory


class TestPrefetch(_Base):
    def test_every_config_area_at_the_login_ports_first_no_data_area(self):
        client = BusyClient(busy=False)
        mirror, local = self.mirror(client)
        areas = [a for a in local.cfg_areas() if a not in M.GUI_AREAS]
        config = [a for a in areas if a not in R.DATA_AREAS]
        self.assertTrue(wait(lambda: len(mirror._remote.loaded) >= len(config)))
        asked = [a for a, _main in client.asked]
        self.assertEqual(asked[:2], ['port_cfgs', 'stat_cfgs'])
        self.assertEqual(sorted(set(asked)), sorted(config))
        self.assertFalse(any(main for _a, main in client.asked))       # all of it in the loader

    def test_the_client_is_left_as_it_is(self):
        """ GUI-280 wrapped query/call of the client instance to hold the login's reads; since KOORDINATION>CORE-229
        the net client orders the line itself (NetClient.yielding, tests/test_net_client_yield_core229.py) - the
        copy no longer touches the client """
        client = BusyClient(busy=False)
        with mock.patch.object(R.RemoteCopy, 'prefetch', lambda self, areas=None: None):
            self.mirror(client)
        self.assertNotIn('query', vars(client))
        self.assertNotIn('call', vars(client))
        self.assertFalse(hasattr(R.RemoteCopy, '_watch_gui'))

    def test_ports_and_stations_never_wait_for_quiet(self):
        """ GUI-281: the login's FIRST areas go while the GUI thread is busy (windows at the start need them) """
        client = BusyClient(busy=False)
        with mock.patch.object(R.RemoteCopy, 'prefetch', lambda self, areas=None: None):
            mirror, _local = self.mirror(client)
        remote = mirror._remote
        with mock.patch.object(R, 'GUI_QUIET_S', 5.0):
            mirror.get_digi_CFG()                               # the GUI thread busy: the rest waits
            client.asked.clear()
            R.RemoteCopy.prefetch(remote, None)
            self.assertTrue(wait(lambda: {a for a, _m in client.asked} >= set(R.FIRST), 1.0))
            self.assertEqual({a for a, _m in client.asked}, set(R.FIRST))

    def test_the_login_reads_wait_while_a_window_reads_a_change_does_not(self):
        client = BusyClient(busy=False)
        with mock.patch.object(R.RemoteCopy, 'prefetch', lambda self, areas=None: None):
            mirror, _local = self.mirror(client)
        remote = mirror._remote
        mirror.get_digi_CFG()                                   # the GUI thread reads: the login's reads wait
        client.asked.clear()
        with mock.patch.object(R, 'GUI_QUIET_S', 0.4):
            R.RemoteCopy.prefetch(remote, None)                 # the login's reads (rank 1)
            time.sleep(0.15)
            self.assertEqual([a for a in client.asked if a[0] not in R.FIRST], [])     # FIRST at once (GUI-281)
            remote.on_changed('digi_cfg', 99)                   # a change: at once
            self.assertTrue(wait(lambda: ('digi_cfg', False) in client.asked, 0.3))
            self.assertTrue(wait(lambda: len(client.asked) > 5, 3.0))     # quiet now: the login's reads go on


if __name__ == '__main__':
    unittest.main()
