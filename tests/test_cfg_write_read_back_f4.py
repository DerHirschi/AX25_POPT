"""
KOORDINATION>GUI-2-173 (TESTBBS F4, R82): the remote GUI's CfgJobWatch runs on_done only after the areas the
transaction wrote came back from the core (RemoteCopy.read_back / read_since) - a window redrawn before showed the
old copy and its next save undid the change. Refused, unknown and command parts are not waited for; locally
(mirror.read_back None) on_done runs as before; after READ_BACK_S it runs all the same. Tk-free (a stand-in
widget runs after() at once). The real way: tests/test_gui_compare_port_save_twice_f4_p176.py.
"""
import unittest
from types import SimpleNamespace
from unittest import mock

from gui.settings import cfg_write


class Widget:
    def __init__(self):
        self.later = []

    def after(self, _ms, fn):
        self.later.append(fn)

    def run(self, rounds=50):
        for _ in range(rounds):
            if not self.later:
                return
            self.later.pop(0)()


class Mirror:
    """ the mirror's read_back / read_since; came: the areas read since """
    def __init__(self, local=False):
        self.local, self.asked, self.came = local, [], set()
        self._remote = SimpleNamespace(_areas=('port_cfgs', 'stat_cfgs', 'gui'))
        self._client = None

    def read_back(self, areas):
        self.asked.append(tuple(areas))
        return None if self.local else 1.0

    def read_since(self, areas, token):
        return token is None or set(areas) <= self.came


def tx(mirror, jobs, failed=()):
    return SimpleNamespace(_mirror=mirror, jobs=dict(jobs), failed=lambda: list(failed), callbacks=[])


class TestReadBack(unittest.TestCase):
    def watch(self, mirror, jobs, failed=()):
        done, widget = [], Widget()
        t = tx(mirror, jobs, failed)
        cfg_write.CfgJobWatch(widget, t, done.append)
        return done, widget

    def test_waits_for_the_written_areas(self):
        mirror = Mirror()
        done, widget = self.watch(mirror, {})           # no job: nothing written, at once
        self.assertEqual(done, [[]])
        mirror = Mirror()
        t = tx(mirror, {7: 'port_cfgs', 8: 'stat_cfgs+port_cfgs', 9: 'port.unblock_all'})
        done, widget = [], Widget()
        with mock.patch.object(cfg_write.CfgJobWatch, '_poll', lambda self: None):
            w = cfg_write.CfgJobWatch(widget, t, done.append)
        w._pending.clear()                               # the core answered every job
        w._poll = cfg_write.CfgJobWatch._poll.__get__(w)
        w._poll()
        self.assertEqual(mirror.asked, [('port_cfgs', 'stat_cfgs')])     # areas once each, the command not
        widget.run(5)
        self.assertEqual(done, [])                       # still the old copy: on_done waits
        mirror.came = {'port_cfgs', 'stat_cfgs'}
        widget.run()
        self.assertEqual(done, [[]])
        self.assertEqual(mirror.asked, [('port_cfgs', 'stat_cfgs')])     # asked once

    def test_refused_part_not_waited_for(self):
        mirror = Mirror()
        t = tx(mirror, {7: 'port_cfgs', 8: 'stat_cfgs'}, failed=['stat_cfgs'])
        done, widget = [], Widget()
        with mock.patch.object(cfg_write, '_refusal', lambda _tx, what: 'stale'):
            with mock.patch.object(cfg_write.CfgJobWatch, '_poll', lambda self: None):
                w = cfg_write.CfgJobWatch(widget, t, done.append)
        w._pending.clear()
        cfg_write.CfgJobWatch._poll(w)
        self.assertEqual(mirror.asked, [('port_cfgs',)])
        mirror.came = {'port_cfgs'}
        widget.run()
        self.assertEqual(done, [[('stat_cfgs', 'stale')]])

    def test_local_and_timeout(self):
        mirror = Mirror(local=True)
        t = tx(mirror, {7: 'port_cfgs'})
        done, widget = [], Widget()
        with mock.patch.object(cfg_write.CfgJobWatch, '_poll', lambda self: None):
            w = cfg_write.CfgJobWatch(widget, t, done.append)
        w._pending.clear()
        cfg_write.CfgJobWatch._poll(w)
        self.assertEqual(done, [[]])                     # local: at once
        mirror = Mirror()
        t = tx(mirror, {7: 'port_cfgs'})
        done, widget = [], Widget()
        with mock.patch.object(cfg_write.CfgJobWatch, '_poll', lambda self: None):
            w = cfg_write.CfgJobWatch(widget, t, done.append)
        w._pending.clear()
        with mock.patch.object(cfg_write, 'READ_BACK_S', 0.0):
            with self.assertLogs(cfg_write.logger, 'WARNING'):
                cfg_write.CfgJobWatch._poll(w)
        self.assertEqual(done, [[]])                     # never read back: on_done all the same, logged


class TestRemoteCopy(unittest.TestCase):
    def test_read_back_and_since(self):
        from cfg.cfg_remote_copy import RemoteCopy
        copy_ = object.__new__(RemoteCopy)
        copy_._areas = ('port_cfgs', 'stat_cfgs')
        copy_._loaded_at = {'port_cfgs': 5.0}
        copy_._queue = __import__('queue').PriorityQueue()
        import itertools
        copy_._n = itertools.count()
        with mock.patch.object(RemoteCopy, '_ensure_thread'):
            asked = copy_.read_back(('port_cfgs', 'gui'))
        self.assertEqual(copy_._queue.get_nowait()[0::2], (0, 'port_cfgs'))      # rank 0, the GUI area left out
        self.assertTrue(copy_._queue.empty())
        self.assertFalse(copy_.read_since(('port_cfgs',), asked))
        copy_._loaded_at['port_cfgs'] = asked + 0.1
        self.assertTrue(copy_.read_since(('port_cfgs', 'gui'), asked))


class _Versions:
    def __init__(self):
        self.epoch, self.v = None, {}

    def get(self, area):
        return self.v.get(area, 0)

    def put(self, area, version):
        self.v[area] = int(version)


class _Client:
    """ cfg.get answers from answers (list, first first); hold: blocks the get until released (CORE>GUI-2-18) """
    def __init__(self, answers, hold=None):
        self.answers, self.hold, self.started = list(answers), hold, __import__('threading').Event()

    def query(self, name, area):
        self.started.set()
        if self.hold is not None:
            self.hold.wait(5)
        return self.answers.pop(0)


def _copy(client):
    import itertools
    import queue
    import threading
    from cfg.cfg_remote_copy import RemoteCopy
    c = object.__new__(RemoteCopy)
    c.__dict__.update(_client=client, _gui_areas=frozenset(), _areas=('port_cfgs',), _closed=False, failed={},
                      wire={}, loaded=set(), stand_in=set(), tainted={}, on_loaded=None, _loaded_at={},
                      _queue=queue.PriorityQueue(), _n=itertools.count(), _from_wire=lambda v: v,
                      _factory_lock=threading.Lock(), _factory_came=[])
    c.cfg = SimpleNamespace(versions=_Versions(), _cfg_lock=threading.RLock(), _config={})
    return c


class TestLateOldAnswer(unittest.TestCase):
    """ CORE>GUI-2-18: a cfg.get asked before the write and answered after read_back is no read back """

    def test_get_asked_before_is_no_read_back(self):
        import threading
        hold = threading.Event()
        old = {'value': {'0': {'parm_T3': 180}}, 'version': 4, 'epoch': 'e1'}
        client = _Client([old], hold)
        c = _copy(client)
        loader = threading.Thread(target=c.load_now, args=('port_cfgs',))
        loader.start()
        self.assertTrue(client.started.wait(5))          # the get is out, the core still has the old value
        with mock.patch.object(type(c), '_ensure_thread'):
            asked = c.read_back(('port_cfgs',))         # the core answered the patch meanwhile
        hold.set()
        loader.join(5)
        self.assertEqual(c.cfg._config['port_cfgs'], {'0': {'parm_T3': 180}})
        self.assertFalse(c.read_since(('port_cfgs',), asked), 'the old answer counted as read back')
        client.hold, client.answers = None, [{'value': {'0': {'parm_T3': 190}}, 'version': 5, 'epoch': 'e1'}]
        self.assertTrue(c.load_now('port_cfgs'))        # the queued rank-0 read
        self.assertTrue(c.read_since(('port_cfgs',), asked))
        self.assertEqual(c.wire['port_cfgs'], {'0': {'parm_T3': 190}})

    def test_late_older_version_replaces_nothing(self):
        c = _copy(_Client([{'value': {'t3': 190}, 'version': 5, 'epoch': 'e1'},
                           {'value': {'t3': 180}, 'version': 4, 'epoch': 'e1'},
                           {'value': {'t3': 170}, 'version': 1, 'epoch': 'e2'}]))
        self.assertTrue(c.load_now('port_cfgs'))
        stamp = c._loaded_at['port_cfgs']
        self.assertTrue(c._take('port_cfgs', c._client.answers.pop(0), sent=stamp - 1.0))     # late, older
        self.assertEqual((c.wire['port_cfgs'], c.cfg.versions.get('port_cfgs')), ({'t3': 190}, 5))
        self.assertEqual(c._loaded_at['port_cfgs'], stamp)                  # the stamp never goes back
        with mock.patch.object(type(c), 'prefetch'):
            self.assertTrue(c.load_now('port_cfgs'))    # station started again: its count starts anew
        self.assertEqual((c.wire['port_cfgs'], c.cfg.versions.get('port_cfgs')), ({'t3': 170}, 1))


if __name__ == '__main__':
    unittest.main()
