"""Station text variants (SKIZZE_TEXTE_DXMODUS §1, X1): cli/station_texts.py and the cliMain hook."""
import unittest
from datetime import datetime
from unittest.mock import patch

from cli import station_texts as st
from cli_fake import make_cli

CALL = 'MD1NOD'
MON_23 = datetime(2026, 12, 21, 23, 15)     # Monday
TUE_03 = datetime(2026, 12, 22, 3, 0)       # Tuesday, night from Monday
TUE_12 = datetime(2026, 12, 22, 12, 0)
NIGHT = {'variant': 'nacht', 'from': '22:00', 'to': '06:00', 'days': 'all'}


def files(*names):
    """ loader over a set of existing files; records what was read """
    store = {n: f'<{n}>' for n in names}
    read = []

    def loader(name):
        read.append(name)
        return store.get(name, '')
    return loader, read


class TestOrder(unittest.TestCase):
    def tearDown(self):
        st.set_active_variant(CALL, '')

    def test_without_configuration_exactly_as_before(self):
        loader, read = files('MD1NOD.ctx')
        for kind in st.TEXT_KINDS:
            read.clear()
            st.pick_text({}, CALL, kind, loader, port_id=0, now=MON_23)
            self.assertEqual(read, [f'MD1NOD.{kind}'])          # one read, the normal file
        self.assertEqual(st.pick_text(None, CALL, 'ctx', loader), '<MD1NOD.ctx>')

    def test_state_schedule_port_normal(self):
        cfg = {'port_variant': {0: 'kurz'}, 'schedule': [NIGHT]}
        loader, _ = files('MD1NOD.ctx', 'MD1NOD.kurz.ctx', 'MD1NOD.nacht.ctx', 'MD1NOD.dx.ctx')
        self.assertEqual(st.pick_text(cfg, CALL, 'ctx', loader, 0, TUE_12), '<MD1NOD.kurz.ctx>')
        self.assertEqual(st.pick_text(cfg, CALL, 'ctx', loader, 0, MON_23), '<MD1NOD.nacht.ctx>')
        self.assertEqual(st.pick_text(cfg, CALL, 'ctx', loader, 3, TUE_12), '<MD1NOD.ctx>')
        st.set_active_variant(CALL, 'dx')
        self.assertEqual(st.pick_text(cfg, CALL, 'ctx', loader, 0, MON_23), '<MD1NOD.dx.ctx>')
        st.set_active_variant(CALL, '')
        self.assertEqual(st.pick_text(cfg, CALL, 'ctx', loader, 0, TUE_12), '<MD1NOD.kurz.ctx>')

    def test_missing_or_empty_variant_falls_through(self):
        cfg = {'port_variant': {0: 'kurz'}, 'schedule': [NIGHT]}
        loader, read = files('MD1NOD.btx', 'MD1NOD.kurz.btx')
        self.assertEqual(st.pick_text(cfg, CALL, 'btx', loader, 0, MON_23), '<MD1NOD.kurz.btx>')
        self.assertEqual(read, ['MD1NOD.nacht.btx', 'MD1NOD.kurz.btx'])
        loader, _ = files('MD1NOD.itx')
        self.assertEqual(st.pick_text(cfg, CALL, 'itx', loader, 0, MON_23), '<MD1NOD.itx>')
        loader, _ = files()
        self.assertEqual(st.pick_text(cfg, CALL, 'itx', loader, 0, MON_23), '')

    def test_kinds_limit(self):
        # T3 open: the configuration may limit variants to the C-text
        cfg = {'port_variant': {0: 'kurz'}, 'kinds': ['ctx']}
        loader, _ = files('MD1NOD.btx', 'MD1NOD.kurz.btx', 'MD1NOD.kurz.ctx')
        self.assertEqual(st.pick_text(cfg, CALL, 'btx', loader, 0, TUE_12), '<MD1NOD.btx>')
        self.assertEqual(st.pick_text(cfg, CALL, 'ctx', loader, 0, TUE_12), '<MD1NOD.kurz.ctx>')

    def test_port_key_as_string(self):
        # a JSON-loaded configuration has string keys
        self.assertEqual(st.variant_order({'port_variant': {'2': 'kurz'}}, 2, TUE_12), ['kurz', ''])

    def test_known_variants_only(self):
        cfg = {'variants': ['kurz'], 'port_variant': {0: 'lang'}, 'schedule': [NIGHT]}
        self.assertEqual(st.variant_order(cfg, 0, MON_23), [''])

    def test_names_never_a_path(self):
        for bad in ('../x', 'a/b', 'A', 'x' * 17, 'a.b', ' ', 5, None):
            self.assertFalse(st.valid_variant(bad), bad)
        self.assertFalse(st.set_active_variant(CALL, '../../etc/passwd'))
        cfg = {'port_variant': {0: '../secret'}, 'schedule': [dict(NIGHT, variant='..')]}
        loader, read = files('MD1NOD.ctx')
        st.pick_text(cfg, CALL, 'ctx', loader, 0, MON_23)
        self.assertEqual(read, ['MD1NOD.ctx'])


class TestWindow(unittest.TestCase):
    def test_over_midnight_and_days(self):
        self.assertTrue(st.in_window(NIGHT, MON_23))
        self.assertTrue(st.in_window(NIGHT, TUE_03))
        self.assertFalse(st.in_window(NIGHT, TUE_12))
        monday_night = dict(NIGHT, days=[0])
        self.assertTrue(st.in_window(monday_night, MON_23))
        self.assertTrue(st.in_window(monday_night, TUE_03))          # still Monday's night
        self.assertFalse(st.in_window(monday_night, datetime(2026, 12, 22, 23, 0)))
        self.assertFalse(st.in_window(monday_night, datetime(2026, 12, 21, 3, 0)))   # Sunday's night

    def test_same_day_window_and_edges(self):
        day = {'from': '08:00', 'to': '12:00', 'days': 'all'}
        self.assertTrue(st.in_window(day, datetime(2026, 12, 22, 8, 0)))
        self.assertFalse(st.in_window(day, datetime(2026, 12, 22, 12, 0)))
        for bad in ({'from': '25:00', 'to': '06:00'}, {'from': 'x', 'to': '06:00'}, {'from': '06:00', 'to': '06:00'},
                    {}, dict(day, days='mo')):
            self.assertFalse(st.in_window(bad, datetime(2026, 12, 22, 9, 0)), bad)

    def test_first_matching_entry_wins(self):
        cfg = {'schedule': [NIGHT, dict(NIGHT, variant='zwei')]}
        self.assertEqual(st.variant_order(cfg, None, MON_23), ['nacht', ''])


class TestCliHook(unittest.TestCase):
    def tearDown(self):
        st.set_active_variant('MD1NODE', '')

    def _cli(self, cfg, existing):
        c, _ = make_cli('NODE')
        c._stat_cfg_index_call = 'MD1NODE'
        c._own_port.port_id = 0
        c.load_fm_file = lambda name: f'<{name}>' if name in existing else ''
        patcher = patch('cli.cli_main.cliMain.POPT_CFG.get_station_text_cfg', create=True,
                        side_effect=lambda call: cfg)
        patcher.start()
        self.addCleanup(patcher.stop)
        return c

    def test_hook_uses_variants_and_port(self):
        c = self._cli({'port_variant': {0: 'kurz'}}, {'MD1NODE.ctx', 'MD1NODE.kurz.ctx', 'MD1NODE.btx'})
        self.assertEqual(c.load_station_text('ctx'), '<MD1NODE.kurz.ctx>')
        self.assertEqual(c.load_station_text('btx'), '<MD1NODE.btx>')
        out = []
        c.send_output = lambda ret, env_vars=True: out.append(ret)
        c.cli_conn_cleanup = lambda: None
        c._cmd_q()
        self.assertIn('<MD1NODE.btx>', ''.join(out))         # bye text on QUIT through the hook

    def test_hook_without_getter_or_with_error(self):
        c, _ = make_cli('NODE')
        c._stat_cfg_index_call = 'MD1NODE'
        c.load_fm_file = lambda name: f'<{name}>'
        self.assertEqual(c.load_station_text('itx'), '<MD1NODE.itx>')
        with patch('cli.cli_main.cliMain.POPT_CFG.get_station_text_cfg', create=True,
                   side_effect=RuntimeError('cfg')):
            self.assertEqual(c.load_station_text('atx'), '<MD1NODE.atx>')

    def test_info_commands_use_the_hook(self):
        c = self._cli({'port_variant': {0: 'kurz'}}, {'MD1NODE.kurz.itx', 'MD1NODE.litx', 'MD1NODE.kurz.atx'})
        self.assertEqual(c._infos_cmds.cmd_i(), '<MD1NODE.kurz.itx>')
        self.assertEqual(c._infos_cmds.cmd_li(), '<MD1NODE.litx>')
        self.assertEqual(c._infos_cmds.cmd_news(), '<MD1NODE.kurz.atx>')


if __name__ == '__main__':
    unittest.main()
