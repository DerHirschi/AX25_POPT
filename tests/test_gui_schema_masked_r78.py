"""
R78 (KOORDINATION>GUI-2-98): a part of schema.state a remote GUI gets masked ('***', leaks.redact_result, PRIO 137)
looks the same in every box of the schema - there, state unknown, 'hidden' with the hint why. Before: MQTT showed an
empty box ('no data'), the IP servers no box at all. Locally (nothing masked) the schema is as before.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest

from gui.schema import model as m
from test_gui_schema_no_box_crossing import cases

TR = lambda k: k        # noqa: E731
MASKED = '***'


def view_of(**changes):
    return m.build_view(dict(cases()['demo'], **changes), None, TR)


class TestMaskedLooksTheSame(unittest.TestCase):

    def assert_hidden(self, node):
        self.assertEqual(node.state, m.NODATA)
        self.assertEqual(node.lines, ['sy_masked'])
        self.assertEqual(node.notes.count('sy_masked_hint'), 1)

    def test_service_boxes(self):
        for sid in ('mqtt', 'ip_srv', 'ftp', 'prp', 'fs', 'mail', 'web', 'mcast'):
            with self.subTest(sid=sid):
                self.assert_hidden(view_of(**{sid: MASKED}).nodes[sid])

    def test_stage_boxes(self):
        for sid in ('host', 'router', 'local', 'digi', 'rx_echo', 'bbs', 'aprs', 'converse'):
            with self.subTest(sid=sid):
                v = view_of(**{sid: MASKED})
                self.assert_hidden(v.nodes[sid])

    def test_ports(self):
        v = view_of(ports=MASKED)
        self.assert_hidden(v.nodes['none:radio'])
        self.assert_hidden(v.nodes['none:ip'])

    def test_source_says_masked(self):
        v = view_of(host=MASKED, router=MASKED)
        self.assertEqual((v.sources['host'], v.sources['router'], v.sources['bbs']), ('masked', 'masked', 'ok'))

    def test_everything_masked_never_stops(self):
        state = dict(cases()['demo'])
        v = m.build_view({k: (MASKED if k != 'ts' else v) for k, v in state.items()}, None, TR)
        m.build_view({k: (MASKED if k != 'ts' else v) for k, v in state.items()}, v, TR)    # with prev

    def test_redact_result_sample(self):
        """ the real mask on the core's schema.state: every masked part hidden the same way """
        from core.ui_port import leaks
        from test_remote_gui_redacted_p137 import _schema_state
        red = leaks.redact_result(_schema_state())
        masked = m.masked_parts(red)
        self.assertIn('host', masked)
        view = m.build_view(red, None, TR)
        for sid in masked:
            if sid in view.nodes:
                with self.subTest(sid=sid):
                    self.assert_hidden(view.nodes[sid])

    def test_local_unchanged(self):
        """ locally nothing is masked: the same view as without the R78 code path """
        v = view_of()
        self.assertFalse(any('sy_masked' in n.lines for n in v.nodes.values()))
        self.assertNotIn('masked', v.sources.values())

    def test_none_still_no_box(self):
        """ no source (an older core): no box for the services that exist only with data - as before """
        v = view_of(mqtt=None, ip_srv=None)
        self.assertNotIn('mqtt', v.nodes)
        self.assertNotIn('ip_srv', v.nodes)

    def test_texts_in_every_language(self):
        from cfg.string_tab_mon import STR_TABLE_MON
        for key in ('sy_masked', 'sy_masked_hint'):
            with self.subTest(key=key):
                self.assertEqual(len(STR_TABLE_MON[key]), 11)
                self.assertTrue(all(STR_TABLE_MON[key]))


if __name__ == '__main__':
    unittest.main()
