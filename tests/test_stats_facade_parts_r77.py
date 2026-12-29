""" R77 (TW-P147-5 rest): a net client gets a long list from stats.cached in parts ('more': {offset, total});
the statistics window's facade hub asks for the rest part by part and hands on the whole list - the old way
(query) and over query_async. Fake core, invented calls. Tk-free. """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest

from core.statistics.types import Entity
from gui.plots.statistic import facade_hub as fh

N, PART = 25, 10
ENTS = [{'id': f'MD{i % 9 + 1}X{i:03d}', 'label': f'MD{i % 9 + 1}X{i:03d}'} for i in range(N)]


def answer(offset=0, pending=False):
    out = {'value': ENTS[offset:offset + PART], 'pending': pending}
    if offset + PART < N:
        out['more'] = {'offset': offset + PART, 'total': N}
    return out


class Ui:
    def __init__(self):
        self.asked = []

    def query(self, name, **args):
        self.asked.append(args.get('offset', 0))
        return answer(args.get('offset', 0))


class AsyncHub(fh.FacadeHub):
    """ query_async stand-in: the answers wait in self.waiting until deliver() """
    def __init__(self):
        super().__init__(Ui())
        self._owner = object()
        self.waiting, self.sent, self._t = [], [], 0

    def _ask_async(self, name, args, done):
        self._t += 1
        self.sent.append(args.get('offset', 0))
        self.waiting.append((args, done))
        return self._t

    def _cancel(self, ticket):
        pass

    def deliver(self, junk=False):
        args, done = self.waiting.pop(0)
        done(True, None, {'value': 'junk'} if junk else answer(args.get('offset', 0)))


ARGS = {'entity_type': 'station', 'start': 0.0, 'end': 1.0}


class PartsTest(unittest.TestCase):
    def test_join_part(self):
        self.assertEqual(fh.join_part([1], [2, 3]), [1, 2, 3])
        self.assertEqual(fh.join_part({'rows': [1], 'rows_total': 3}, {'rows': [2, 3], 'rows_total': 3}),
                         {'rows': [1, 2, 3], 'rows_total': 3})
        self.assertIsNone(fh.join_part([1], {'rows': [2]}))
        self.assertIsNone(fh.join_part({'x': 1}, {'x': 2}))

    def test_sync_whole_list(self):
        hub = fh.FacadeHub(Ui())
        got = hub.cached('entities', 'mh', **ARGS)
        self.assertEqual([e.id for e in got], [e['id'] for e in ENTS])
        self.assertIsInstance(got[0], Entity)
        self.assertEqual(hub._ui.asked, [0, 10, 20])

    def test_async_whole_list(self):
        hub = AsyncHub()
        got = []
        self.assertIsNone(hub.cached('entities', 'mh', callback=got.append, **ARGS))
        while hub.waiting:
            hub.deliver()
        self.assertEqual(hub.sent, [0, 10, 20])
        self.assertEqual(len(got), 1)
        self.assertEqual([e.id for e in got[0]], [e['id'] for e in ENTS])
        self.assertFalse(hub.has_open())
        self.assertEqual(hub._parts, {})

    def test_async_junk_part_keeps_what_came(self):
        hub = AsyncHub()
        got = []
        hub.cached('entities', 'mh', callback=got.append, **ARGS)
        hub.deliver()
        hub.deliver(junk=True)
        self.assertEqual([e.id for e in got[0]], [e['id'] for e in ENTS[:PART]])
        self.assertFalse(hub.has_open())

    def test_poll_after_a_part(self):
        """ GUI-2-118 (user, remote GUI): after the first part the open entry has 6 fields - poll() stopped with
        'too many values to unpack (expected 5)' in every round of the statistics and route audit window """
        hub = AsyncHub()
        got = []
        hub.cached('entities', 'mh', callback=got.append, **ARGS)
        hub.deliver()                               # first part: the entry counts its parts now
        self.assertEqual(len(hub._open[next(iter(hub._open))]), 6)
        hub.poll(force=True)                        # before: ValueError
        while hub.waiting:
            hub.deliver()
        self.assertEqual([e.id for e in got[0]], [e['id'] for e in ENTS])
        self.assertFalse(hub.has_open())

    def test_close_drops_parts(self):
        hub = AsyncHub()
        hub.cached('entities', 'mh', callback=lambda v: None, **ARGS)
        hub.deliver()
        hub.close()
        self.assertEqual(hub._parts, {})


if __name__ == '__main__':
    unittest.main()
