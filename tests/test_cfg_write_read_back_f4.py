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


if __name__ == '__main__':
    unittest.main()
