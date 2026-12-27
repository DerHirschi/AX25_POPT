"""R70 GUI-2-211 c (KOORDINATION>CORE-145): net.graph 'built' is the time the graph was built, the same for every
answer from one cache entry (the roundtrip contract asked twice and saw 0.1 s apart). Counter check: with the time
of the answer test_same_built_from_the_cache fails."""
import cli  # noqa: F401  import order of PoPT
import unittest
from unittest import mock

from core.netgraph import netgraph_ui_port as NU


class TestBuilt(unittest.TestCase):
    def setUp(self):
        NU.cache_clear()
        self.addCleanup(NU.cache_clear)
        self.builds = 0

        def build(core, since_s, layers):
            self.builds += 1
            return ('graph', 'MD1OWN', {'MD1OWN'}, None)
        p = mock.patch.object(NU.sources, 'build_graph', build)
        p.start()
        self.addCleanup(p.stop)
        self.core = object()

    def test_same_built_from_the_cache(self):
        with mock.patch.object(NU.time, 'time', side_effect=[1000.04, 1000.55, 1001.3]):
            first = NU._graph_built(self.core, 24, ('ax25',))
            second = NU._graph_built(self.core, 24, ('ax25',))
        self.assertEqual(self.builds, 1)
        self.assertEqual(first[1], 1000.0)
        self.assertEqual(second, first)

    def test_new_build_new_time(self):
        with mock.patch.object(NU.time, 'time', side_effect=[1000.0, 2000.0]):
            a = NU._graph_built(self.core, 24, ('ax25',))
            NU.cache_clear()
            b = NU._graph_built(self.core, 24, ('ax25',))
        self.assertEqual((a[1], b[1], self.builds), (1000.0, 2000.0, 2))

    def test_graph_keeps_its_old_form(self):
        self.assertEqual(NU._graph(self.core, 24, ('ax25',)), ('graph', 'MD1OWN', {'MD1OWN'}, None))


if __name__ == '__main__':
    unittest.main()
