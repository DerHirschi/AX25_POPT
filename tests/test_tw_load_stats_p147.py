"""
Testwache PRIO 147, part statistics: stats.cached (a job query, no size check of its own) for the heaviest
requests of the statistics window: a series of one day at minute resolution (periods.MAX_POINTS) for every entity
and metric, and the entity list of the station picker (every heard station). Blind as part MH: the answer fits into
wire.MAX_TEXT_BYTES or is a clean refusal; over the real listener the series of the window arrives at x1.
x1 (start values of this part): 8 port entities, 4 metrics, 2000 stations (the MH x1). Calls MD<n>xxx.
"""
import cli  # noqa: F401
import unittest
from types import SimpleNamespace

import core.statistics.stats_ui_port  # noqa: F401
import tw_bloat_p147 as bl
from core.ui_port.jobs import JobFailed
from test_tw_load_mh_p147 import LIMIT, _Net, ask, note

SERIES = dict(kind='series', provider='port', args={'query': {'metric_ids': ['metric_0'], 'start': 0.0,
                                                                'end': 86400.0, 'resolution': 'minute',
                                                                'entity_ids': None}})
ENTITIES = dict(kind='entities', provider='port', args={'entity_type': 'station', 'start': 0.0, 'end': 86400.0})


def stats_core(factor):
    hub = bl.HubStub(bl.BASE['stats_ports'] * factor, bl.BASE['mh'] * factor, bl.BASE['stats_metrics'])
    return SimpleNamespace(get_statistics=lambda: hub)


class Sizes(unittest.TestCase):
    def test_answers_fit_or_are_refused(self):
        for factor in bl.FACTORS:
            core = stats_core(factor)
            for label, kw in (('series', SERIES), ('entities', ENTITIES)):
                with self.subTest(factor=factor, kind=label):
                    try:
                        value, dt = bl.timed(lambda: ask(core, 'stats.cached', **kw))
                    except JobFailed as ex:
                        self.assertTrue(str(ex))
                        note('stats.cached', label, f'x{factor}', 'refused', ex)
                        continue
                    self.assertIsNotNone(value['value'])
                    size = bl.wire_size(value)
                    note('stats.cached', label, f'x{factor}', f'{size} bytes', f'{dt:.3f} s')
                    self.assertLessEqual(size, LIMIT, f'stats.cached {label} x{factor}: {size} bytes')


class OverTheLine(_Net):
    def test_series_arrives(self):
        self.env.core.get_statistics = stats_core(1).get_statistics
        c = self.client()
        try:
            got = c.query('stats.cached', **SERIES)
        except Exception as ex:     # noqa: BLE001
            self.fail(f'stats.cached series at x1 over the line: {type(ex).__name__}: {ex} (client {c.state})')
        self.assertTrue(got['value']['series'])
        self.assertEqual(c.state, 'connected')


if __name__ == '__main__':
    unittest.main()
