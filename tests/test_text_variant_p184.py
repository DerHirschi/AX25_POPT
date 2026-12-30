"""PRIO 184 (rest b1): the active station text variant from the GUI - cli/station_texts (who set it, listeners),
the facade text.variants / text.variant_set / event text_variant (core/text_variant_ui_port, agreed with
DEV-Core CORE>GUI-61), the CLI TEXT VAR marks itself, and the combobox in the side frame's global tab
(gui/guiMain/frames/side_global). Invented calls MD<n>xxx only; the station config is a stand-in."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from types import SimpleNamespace
from unittest import mock

from cli import station_texts as st
from core import text_variant_ui_port as tv
from core.ui_port.commands import COMMANDS, CommandRefused
from core.ui_port.queries import QUERIES

STATIONS = {'MD1ABC': {'variants': ['kurz', 'nacht']}, 'MD2XYZ': {}}


class FakeEvents:
    def __init__(self):
        self.sent = []

    def publish(self, kind, **data):
        self.sent.append((kind, data))


class Base(unittest.TestCase):
    def setUp(self):
        for call in STATIONS:
            st.set_active_variant(call, '')
        p1 = mock.patch('cfg.popt_config.POPT_CFG.get_stat_CFG_keys', lambda: list(STATIONS))
        p2 = mock.patch('cfg.popt_config.POPT_CFG.get_station_text_cfg', lambda call: dict(STATIONS.get(call, {})))
        for p in (p1, p2):
            p.start()
            self.addCleanup(p.stop)
        self.events = FakeEvents()
        self.addCleanup(tv.attach(self.events))
        self.addCleanup(lambda: [st.set_active_variant(c, '') for c in STATIONS])

    def query(self, **args):
        q = QUERIES['text.variants']
        return q.call(None, 'test', q.check_args(args))

    def command(self, **args):
        c = COMMANDS['text.variant_set']
        return c.call(None, 'test', c.check_args(args))


class TestStationTexts(Base):
    def test_origin_and_listener(self):
        seen = []

        def listen(*a):
            seen.append(a)
        st.add_listener(listen)
        self.addCleanup(st.remove_listener, listen)
        st.set_active_variant('md1abc', 'kurz', origin='gui')
        self.assertEqual((st.get_active_variant('MD1ABC'), st.get_active_origin('MD1ABC')), ('kurz', 'gui'))
        st.set_active_variant('MD1ABC', 'kurz', origin='gui')         # the same: no second call
        st.set_active_variant('MD1ABC', '', origin='cli')
        self.assertEqual(st.get_active_origin('MD1ABC'), '')
        st.set_active_variant('MD1ABC', '')                           # nothing active: no call
        self.assertEqual(seen, [('MD1ABC', 'kurz', 'gui'), ('MD1ABC', '', 'cli')])

    def test_unknown_origin_and_old_callers(self):
        st.set_active_variant('MD1ABC', 'kurz', origin='hacker')
        self.assertEqual(st.get_active_origin('MD1ABC'), '')
        st.set_active_variant('MD1ABC', 'nacht')                      # DX mode, automation: as before
        self.assertEqual((st.get_active_variant('MD1ABC'), st.get_active_origin('MD1ABC')), ('nacht', ''))

    def test_listener_never_stops_the_switch(self):
        def bad(*_a):
            raise RuntimeError('x')
        st.add_listener(bad)
        self.addCleanup(st.remove_listener, bad)
        with mock.patch('cfg.logger_config.logger.warning') as warn:
            self.assertTrue(st.set_active_variant('MD1ABC', 'kurz'))
        self.assertTrue(warn.called)
        self.assertEqual(st.get_active_variant('MD1ABC'), 'kurz')


class TestFacade(Base):
    def test_query(self):
        self.assertEqual(self.query(), {'call': 'MD1ABC', 'stations': ['MD1ABC', 'MD2XYZ'],
                                        'variants': ['kurz', 'nacht'], 'active': '', 'origin': ''})
        st.set_active_variant('MD1ABC', 'nacht', origin='cli')
        got = self.query(call='md1abc-7')               # the channel's call with SSID
        self.assertEqual((got['call'], got['active'], got['origin']), ('MD1ABC', 'nacht', 'cli'))
        self.assertEqual(self.query(call='MD2XYZ')['variants'], [])

    def test_set_and_event(self):
        with self.assertLogs(tv.logger, 'INFO') as log:
            self.command(call='MD1ABC', variant='Kurz')
        self.assertEqual((st.get_active_variant('MD1ABC'), st.get_active_origin('MD1ABC')), ('kurz', 'gui'))
        self.assertIn('MD1ABC set to kurz by test', '\n'.join(log.output))
        self.command(call='MD1ABC', variant='')
        self.assertEqual(st.get_active_variant('MD1ABC'), '')
        self.assertEqual(self.events.sent, [('text_variant', {'call': 'MD1ABC', 'variant': 'kurz', 'origin': 'gui'}),
                                            ('text_variant', {'call': 'MD1ABC', 'variant': '', 'origin': 'gui'})])

    def test_refused(self):
        for args in ({'call': 'MD9NOT', 'variant': 'kurz'}, {'call': 'MD1ABC', 'variant': 'tag'},
                     {'call': 'MD1ABC', 'variant': '../x'}, {'call': 'MD1ABC', 'variant': 'a' * 17}):
            with self.subTest(args=args), self.assertRaises(CommandRefused):
                self.command(**args)
        with self.assertRaises(CommandRefused):
            self.query(call='MD9NOT')
        self.assertEqual(st.get_active_variant('MD1ABC'), '')
        self.assertEqual(self.events.sent, [])

    def test_no_variants_configured_any_valid_name(self):
        self.command(call='MD2XYZ', variant='urlaub')            # as TEXT VAR with no variants configured
        self.assertEqual(self.query(call='MD2XYZ')['active'], 'urlaub')

    def test_registered(self):
        q, c = QUERIES['text.variants'], COMMANDS['text.variant_set']
        self.assertEqual((q.role, c.role, q.local_only, c.local_only), ('operator', 'operator', False, False))
        from core.ui_port import events, roles
        self.assertEqual(events.KINDS['text_variant'], ('call', 'variant', 'origin'))
        self.assertEqual(roles.KIND_ROLE['text_variant'], 'operator')

    def test_cli_marks_itself(self):
        from cli.cli_commands.cli_cmd_text import CliCmdText
        cmd = CliCmdText.__new__(CliCmdText)
        cmd._cliMain = SimpleNamespace(sysop_right=lambda _r: True, _stat_cfg_index_call='MD1ABC',
                                       parameter=[b'VAR', b'kurz'])
        with mock.patch.object(CliCmdText, '_get_encoding', lambda self: ('utf-8', 'ignore'), create=True), \
                mock.patch.object(CliCmdText, '_to_call_str', 'MD3SYS', create=True):
            cmd.cmd_text()
        self.assertEqual((st.get_active_variant('MD1ABC'), st.get_active_origin('MD1ABC')), ('kurz', 'cli'))
        self.assertEqual(self.events.sent[-1][1]['origin'], 'cli')


try:
    from tests.test_gui_side_pages import TestGlobalTab as _TabBase
except Exception:       # noqa: BLE001 - without Tk / display the GUI part is skipped below
    _TabBase = None


if _TabBase is not None:
    class TestCombobox(_TabBase):
        """ the combobox of the global tab over the stand-in facade (core_query_then / core_call_then) """

        def setUp(self):
            for call in STATIONS:
                st.set_active_variant(call, '')
            self.asked, self.sent = [], []
            self.answer = {'call': 'MD1ABC', 'stations': ['MD1ABC'], 'variants': ['kurz', 'nacht'], 'active': '',
                           'origin': ''}
            import gui.guiMain.frames.side_global as sg
            self.sg = sg

            def query_then(_owner, name, done, **args):
                self.asked.append((name, args))
                if self.answer is None:
                    return 0
                done(True, '', dict(self.answer))
                return -1

            def call_then(_owner, name, done, **args):
                if name != sg.VARIANT_SET:
                    return 7
                self.sent.append(args)
                self.answer['active'] = args['variant']
                done(True, '')
                return 9
            for p in (mock.patch.object(sg, 'core_query_then', query_then),
                      mock.patch.object(sg, 'core_call_then', call_then),
                      mock.patch.object(sg, 'channel_snap', lambda _r, _c: {'my_call': 'MD1ABC-2'})):
                p.start()
                self.addCleanup(p.stop)
            super().setUp()

        def test_values_and_switch(self):
            tab = self.tab
            self.assertEqual(self.asked[0], ('text.variants', {'call': 'MD1ABC-2'}))
            self.assertEqual(tuple(tab.variant_box.cget('values')), ('gtab_glb_var_auto', 'kurz', 'nacht'))
            self.assertEqual(str(tab.variant_box.cget('state')), 'readonly')
            tab.variant_var.set('nacht')
            tab._on_variant()
            self.assertEqual(self.sent, [{'call': 'MD1ABC', 'variant': 'nacht'}])
            self.assertEqual(tab.variant_var.get(), 'nacht')
            tab.variant_var.set('gtab_glb_var_auto')
            tab._on_variant()
            self.assertEqual(self.sent[-1], {'call': 'MD1ABC', 'variant': ''})

        def test_asks_again_after_the_event_only(self):
            n = len(self.asked)
            self.tab.sync()
            self.assertEqual(len(self.asked), n)                # within VARIANT_EVERY_S: not again
            self.answer['active'], self.answer['origin'] = 'kurz', 'cli'
            self.main.text_variant_seq = 1                      # gui.guiMain: the event text_variant came
            self.tab.sync()
            self.assertEqual(len(self.asked), n + 1)
            self.assertEqual(self.tab.variant_var.get(), 'kurz')
            # the stand-in side frame gives the key back as text: the line 'now' with the real form of its text
            with mock.patch.object(self.tab, '_tr', lambda k: '{call}: {variant}' if k == 'gtab_glb_var_now' else k):
                self.assertIn('MD1ABC: kurz (gtab_glb_var_by_cli)', self.tab._variant_tip())

        def test_no_answer_disables(self):
            self.answer = None
            self.tab._ask_variants(force=True)
            self.assertEqual(str(self.tab.variant_box.cget('state')), 'disabled')
            self.assertEqual(self.tab.variant_var.get(), 'gtab_glb_var_auto')

        def test_still_four_rows_at_most(self):
            for group in self.tab.frame.grid_slaves(row=0):
                self.assertLessEqual(len(group.pack_slaves()), 4)

    # the inherited tests run in test_gui_side_pages
    for _name in [n for n in dir(_TabBase) if n.startswith('test')]:
        if _name not in TestCombobox.__dict__:
            setattr(TestCombobox, _name, None)



from ui_port_area_check import AreaContract  # noqa: E402  (after the tests above: the contract of the area)


class TestTextVariantAreaContract(AreaContract, unittest.TestCase):
    """ tests/ui_port_area_check.py: names, roles, docs, plain and wire answers (call '' = the first station) """
    MODULE = 'core.text_variant_ui_port'
    AREA = 'text'
    SAMPLE_ARGS = {}

    def setUp(self):
        for p in (mock.patch('cfg.popt_config.POPT_CFG.get_stat_CFG_keys', lambda: ['MD1ABC']),
                  mock.patch('cfg.popt_config.POPT_CFG.get_station_text_cfg', lambda call: {'variants': ['kurz']})):
            p.start()
            self.addCleanup(p.stop)


if __name__ == '__main__':
    unittest.main()
