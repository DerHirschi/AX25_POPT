"""
PRIO 52 (DEV-CLI/SKIZZE_STATIONSTEXTE_P52.md): station text variants by schedule and port.
- cfg/station_text_cfg.py: normalized entry in the station config, {} = behaviour as before
- POPT_CFG.get/set_station_text_cfg, export/import of the variant files (cfg_transfer)
- cli/station_texts.py: port without C-text ('-', TNN), port text appended (option), from == to = whole day
- real node CLI session: no C-text on such a port, for routing neighbours and converse hosts (TNN send_ctext)
- TEXT command: SYS or the right 'station_text'
Invented calls MD<n>xxx only.
"""
import os
import shutil
import tempfile
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from cfg import cfg_transfer as T
from cfg import station_text_cfg as SC
from cfg.popt_config import POPT_CFG
from cli import station_texts as st
from cli.cli_frontends.cliNODE import NodeCLI
from cli_fake import allowed_full

STAT = 'MD1NODE'
NOON = datetime(2026, 12, 22, 12, 0)
NIGHT = datetime(2026, 12, 22, 23, 0)
CFG = {'variants': ['kurz', 'nacht', 'dx'], 'port_variant': {1: '-', 2: 'kurz'},
       'schedule': [{'variant': 'nacht', 'from': '22:00', 'to': '06:00', 'days': 'all'}]}


def loader_of(names):
    return lambda name: f'<{name}>' if name in names else ''


class TestNormalize(unittest.TestCase):
    def test_empty_and_wrong_types_give_nothing(self):
        for raw in (None, [], 'x', {}, {'variants': []}, {'kinds': list(SC.TEXT_KINDS)}, {'port_mode': 'replace'}):
            self.assertEqual(SC.normalize_station_text_cfg(raw), {}, raw)

    def test_full_entry_kept(self):
        raw = dict(CFG, port_mode='append', kinds=['ctx', 'btx'])
        out = SC.normalize_station_text_cfg(raw)
        self.assertEqual(out['variants'], ['kurz', 'nacht', 'dx'])
        self.assertEqual(out['port_variant'], {1: '-', 2: 'kurz'})
        self.assertEqual(out['port_mode'], 'append')
        self.assertEqual(out['kinds'], ['ctx', 'btx'])
        self.assertEqual(out['schedule'][0]['days'], 'all')

    def test_invalid_parts_dropped_not_the_entry(self):
        raw = {'variants': ['kurz', '../x', 'Kurz', 'kurz', '-', 'a' * 17],
               'port_variant': {'1': '-', 'x': 'kurz', 2: 'unbekannt', 3: '../x', True: 'kurz', 100: 'kurz', 4: ''},
               'port_mode': 'other',
               'schedule': [{'variant': 'kurz', 'from': '25:00', 'to': '06:00'},
                            {'variant': 'fremd', 'from': '22:00', 'to': '06:00'},
                            {'variant': 'kurz', 'from': '22:00', 'to': '06:00', 'days': [0, 6, 7, 'x']},
                            {'variant': 'kurz', 'from': '08:00', 'to': '09:00', 'days': 'mo'}, 'x']}
        out = SC.normalize_station_text_cfg(raw)
        self.assertEqual(out['variants'], ['kurz'])
        self.assertEqual(out['port_variant'], {1: '-', 4: ''})
        self.assertNotIn('port_mode', out)
        self.assertEqual(out['schedule'], [{'variant': 'kurz', 'from': '22:00', 'to': '06:00', 'days': [0, 6]}])

    def test_limits(self):
        raw = {'variants': [f'v{i}' for i in range(20)],
               'schedule': [{'variant': 'v0', 'from': '01:00', 'to': '02:00'}] * 20}
        out = SC.normalize_station_text_cfg(raw)
        self.assertEqual(len(out['variants']), SC.MAX_VARIANTS)
        self.assertEqual(len(out['schedule']), SC.MAX_WINDOWS)


class TestConfigAccess(unittest.TestCase):
    def setUp(self):
        stations = POPT_CFG._config.setdefault('stat_cfgs', {})
        self._old = stations.get(STAT)
        stations[STAT] = {'stat_parm_Call': STAT, 'stat_parm_cli': 'NODE'}
        saver = patch('cfg.popt_config.save_station_CFG_to_file')
        self.saved = saver.start()
        self.addCleanup(saver.stop)

    def tearDown(self):
        stations = POPT_CFG._config['stat_cfgs']
        if self._old is None:
            stations.pop(STAT, None)
        else:
            stations[STAT] = self._old

    def test_old_config_gives_nothing(self):
        self.assertEqual(POPT_CFG.get_station_text_cfg(STAT), {})
        self.assertEqual(POPT_CFG.get_station_text_cfg('MD9NIX'), {})
        self.assertEqual(POPT_CFG.get_station_text_cfg(''), {})

    def test_set_get_and_clear(self):
        self.assertTrue(POPT_CFG.set_station_text_cfg(STAT, dict(CFG, variants=CFG['variants'] + ['../x'])))
        self.assertEqual(POPT_CFG.get_station_text_cfg(STAT)['variants'], ['kurz', 'nacht', 'dx'])
        self.assertEqual(self.saved.call_count, 1)
        self.assertEqual(POPT_CFG.get_stat_CFG_fm_call(STAT)['stat_parm_cli'], 'NODE')     # rest kept
        self.assertTrue(POPT_CFG.set_station_text_cfg(STAT, {}))
        self.assertNotIn(SC.STAT_KEY, POPT_CFG.get_stat_CFG_fm_call(STAT))
        self.assertFalse(POPT_CFG.set_station_text_cfg('MD9NIX', CFG))

    def test_getter_is_a_copy(self):
        POPT_CFG.set_station_text_cfg(STAT, CFG)
        POPT_CFG.get_station_text_cfg(STAT)['variants'].append('weg')
        self.assertNotIn('weg', POPT_CFG.get_station_text_cfg(STAT)['variants'])


class TestTransfer(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        p = patch('cfg.cfg_transfer._station_text_path',
                  side_effect=lambda call, suffix: os.path.join(self.tmp, call, call + suffix))
        p.start()
        self.addCleanup(p.stop)

    def _write(self, name, text):
        os.makedirs(os.path.join(self.tmp, STAT), exist_ok=True)
        with open(os.path.join(self.tmp, STAT, name), 'w') as f:
            f.write(text)

    def test_fields_and_suffixes(self):
        self.assertEqual(T._text_field_suffix('stat_parm_ctext'), '.ctx')
        self.assertEqual(T._text_field_suffix('stat_parm_btext@kurz'), '.kurz.btx')
        for bad in ('stat_parm_ctext@../x', 'stat_parm_ctext@', 'stat_parm_ctext@-', 'stat_parm_x@kurz',
                    'stat_parm_ctext@Kurz', 'stat_parm_ctext@a/b'):
            self.assertIsNone(T._text_field_suffix(bad), bad)
        fields = T._station_text_fields({SC.STAT_KEY: {'variants': ['kurz']}})
        self.assertEqual(fields[:6], list(T.STATION_TEXT_FILES))
        self.assertIn('stat_parm_ctext@kurz', fields)
        # unknown command text (U1): exported/imported like the others, but never as a variant
        self.assertEqual(T._text_field_suffix('stat_parm_utext'), '.utx')
        self.assertIsNone(T._text_field_suffix('stat_parm_utext@kurz'))
        self.assertNotIn('stat_parm_utext@kurz', fields)
        self.assertEqual(T._station_text_fields({}), list(T.STATION_TEXT_FILES))

    def test_export_takes_variant_files(self):
        self._write(STAT + '.ctx', 'normal')
        self._write(STAT + '.kurz.ctx', 'kurz')
        self._write(STAT + '.fremd.ctx', 'not a variant of the station')
        cfg = SimpleNamespace(get_CFG_by_key=lambda key: {STAT: {'stat_parm_Call': STAT,
                                                                 SC.STAT_KEY: {'variants': ['kurz']}}})
        texts = T._read_section(cfg, 'stations')['texts'][STAT]
        self.assertEqual(texts, {'stat_parm_ctext': 'normal', 'stat_parm_ctext@kurz': 'kurz'})

    def test_import_check_and_write(self):
        good = {'stat_cfgs': {STAT: {}}, 'texts': {STAT: {'stat_parm_ctext@kurz': 'k'}}}
        T._check_section('stations', good)
        for field in ('stat_parm_ctext@../../x', 'stat_parm_ctext@-'):
            with self.assertRaises(T.TransferError):
                T._check_section('stations', {'stat_cfgs': {}, 'texts': {STAT: {field: 'x'}}})
        written = []
        cfg = SimpleNamespace(set_stat_CFG_fm_conf=written.append)
        T._write_section(cfg, 'stations', {'stat_cfgs': {STAT: {'stat_parm_Call': STAT}},
                                           'texts': {STAT: {'stat_parm_ctext': 'n', 'stat_parm_ctext@kurz': 'k',
                                                            'stat_parm_ctext@../x': 'never'}}})
        self.assertEqual(sorted(os.listdir(os.path.join(self.tmp, STAT))), [STAT + '.ctx', STAT + '.kurz.ctx'])
        self.assertEqual(len(written), 1)


class TestSelection(unittest.TestCase):
    def tearDown(self):
        st.set_active_variant(STAT, '')

    def test_port_without_ctext(self):
        load = loader_of({'MD1NODE.ctx', 'MD1NODE.btx', 'MD1NODE.nacht.ctx'})
        self.assertEqual(st.pick_text(CFG, STAT, 'ctx', load, port_id=1, now=NIGHT), '')
        self.assertEqual(st.pick_text(CFG, STAT, 'btx', load, port_id=1, now=NOON), '<MD1NODE.btx>')
        self.assertEqual(st.pick_text(CFG, STAT, 'ctx', load, port_id=0, now=NIGHT), '<MD1NODE.nacht.ctx>')
        self.assertTrue(st.ctext_off(CFG, 1))
        self.assertTrue(st.ctext_off({'port_variant': {'1': '-'}}, 1))
        self.assertFalse(st.ctext_off(CFG, 2))
        self.assertFalse(st.ctext_off(None, 1))
        self.assertEqual(st.choice(CFG, STAT, 'ctx', 1, NOON), 'off')
        self.assertEqual(st.choice(CFG, STAT, 'btx', 1, NOON), 'normal')

    def test_append_mode(self):
        cfg = dict(CFG, port_mode='append')
        load = loader_of({'MD1NODE.ctx', 'MD1NODE.kurz.ctx', 'MD1NODE.nacht.ctx'})
        self.assertEqual(st.pick_text(cfg, STAT, 'ctx', load, port_id=2, now=NOON),
                         '<MD1NODE.ctx>\n<MD1NODE.kurz.ctx>')
        self.assertEqual(st.pick_text(cfg, STAT, 'ctx', load, port_id=2, now=NIGHT),
                         '<MD1NODE.nacht.ctx>\n<MD1NODE.kurz.ctx>')
        self.assertEqual(st.pick_text(cfg, STAT, 'ctx', load, port_id=0, now=NOON), '<MD1NODE.ctx>')
        # no port file: only the main text; no main text: only the port text
        self.assertEqual(st.pick_text(cfg, STAT, 'btx', loader_of({'MD1NODE.btx'}), port_id=2, now=NOON),
                         '<MD1NODE.btx>')
        self.assertEqual(st.pick_text(cfg, STAT, 'btx', loader_of({'MD1NODE.kurz.btx'}), port_id=2, now=NOON),
                         '<MD1NODE.kurz.btx>')

    def test_replace_is_default(self):
        load = loader_of({'MD1NODE.ctx', 'MD1NODE.kurz.ctx'})
        self.assertEqual(st.pick_text(CFG, STAT, 'ctx', load, port_id=2, now=NOON), '<MD1NODE.kurz.ctx>')

    def test_same_rule_as_scheduler(self):
        whole = {'from': '06:00', 'to': '06:00', 'days': 'all'}
        self.assertTrue(st.in_window(whole, NOON))
        self.assertTrue(st.in_window(dict(whole, days=[1]), NOON))     # Tuesday
        self.assertFalse(st.in_window(dict(whole, days=[0]), NOON))

    def test_choice_names_the_reason(self):
        self.assertEqual(st.choice(CFG, STAT, 'ctx', 2, NOON), 'port:kurz')
        self.assertEqual(st.choice(CFG, STAT, 'ctx', 2, NIGHT), 'schedule:nacht')
        st.set_active_variant(STAT, 'dx')
        self.assertEqual(st.choice(CFG, STAT, 'ctx', 2, NIGHT), 'state:dx')
        self.assertEqual(st.choice({}, STAT, 'ctx', 0, NOON), 'state:dx')
        self.assertEqual(st.choice(dict(CFG, kinds=['btx']), STAT, 'ctx', 2, NOON), 'normal')

    def test_link_partner(self):
        self.assertTrue(st.is_link_partner('MD3CNV-1', [{'name': 'x', 'call': 'MD3CNV-1'}]))
        self.assertTrue(st.is_link_partner('md3cnv', [{'call': 'MD3CNV-0'}]))
        self.assertFalse(st.is_link_partner('MD3CNV-2', [{'call': 'MD3CNV-1'}]))
        self.assertFalse(st.is_link_partner('MD4USR', [{'call': 'MD3CNV'}, 'x', None]))
        self.assertFalse(st.is_link_partner('', [{'call': 'MD3CNV'}]))

    def test_converse_host_by_mode(self):
        l2 = {'call': 'MD3CNV', 'mode': 'l2', 'port_id': 0}
        self.assertTrue(st.is_link_partner('MD3CNV', [l2], port_id=0))
        self.assertFalse(st.is_link_partner('MD3CNV', [l2], port_id=1))
        self.assertFalse(st.is_link_partner('MD3CNV', [l2], l4=True, port_id=0))
        l4 = {'call': 'MD3CNV', 'mode': 'l4', 'port_id': -1}
        self.assertTrue(st.is_link_partner('MD3CNV', [l4], l4=True))
        self.assertFalse(st.is_link_partner('MD3CNV', [l4], port_id=0))
        self.assertTrue(st.is_link_partner('MD3CNV', [{'call': 'MD3CNV', 'mode': 'accept'}], l4=True))
        self.assertFalse(st.is_link_partner('MD3CNV', [dict(l2, enabled=False)], port_id=0))
        self.assertFalse(st.is_link_partner('MD3CNV', [{'call': 'MD3CNV', 'mode': 'tcp'}], port_id=0))


class TestCliSession(unittest.TestCase):
    """ Real node CLI (cliNODE) on a fake connection: the C-text at connect and the TEXT command """

    def tearDown(self):
        st.set_active_variant(STAT, '')

    def _session(self, text_cfg=None, port_id=0, call='MD4USR', peers=(), host_links=(), sysop=False,
                 right=False, uid='P0-1'):
        texts = {'MD1NODE.ctx': 'Hallo normal', 'MD1NODE.kurz.ctx': 'Hallo kurz'}
        patches = [
            patch('cli.cli_main.cliMain.POPT_CFG.get_station_text_cfg', create=True,
                  side_effect=lambda c: SC.normalize_station_text_cfg(text_cfg)),
            patch('cli.cli_commands.cli_cmd_text.POPT_CFG.get_station_text_cfg', create=True,
                  side_effect=lambda c: SC.normalize_station_text_cfg(text_cfg)),
            patch('cli.cli_main.cliMain.POPT_CFG.get_converse_cfg', return_value={'host_links': list(host_links)}),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        # like cli_fake.make_cli, but with station text files and the port set before the CLI starts
        conn = MagicMock()
        conn.get_stat_cfg = {'stat_parm_Call': STAT}
        conn.my_call_str = STAT
        conn.to_call_str = call
        conn.uid = uid
        conn.own_port.port_id = port_id
        conn.is_link = False
        conn.bbs_connection = False
        conn.user_db_ent = SimpleNamespace(Encoding='UTF-8', software_str='', CText='', Language=0,
                                           cli_sidestop=0, sys_pw='', sys_pw_parm=[], TYP='', Name='x',
                                           bbs_newUser=False)
        handler = conn.own_port.popt_handler
        handler.get_routing_engine.return_value = SimpleNamespace(
            node_call=STAT, db=SimpleNamespace(peers=[SimpleNamespace(call=p, port_id=n) for p, n in peers]))
        sent = []
        conn.send_data.side_effect = lambda d, use_prp=False: sent.append(bytes(d))
        with patch('cli.cli_main.cliMain.DefaultCLI.load_fm_file', side_effect=lambda n: texts.get(n, '')):
            c = NodeCLI(conn)
        c._BaycomAuth_srv._is_auth = sysop
        c._encoding = ('UTF-8', 'ignore')
        c.rights_manager = MagicMock()
        c.rights_manager.get_allowed_cli_commands.return_value = allowed_full('NODE')
        c.rights_manager.is_cli_right.return_value = right
        # E12.08: the SYS user here is an admin; the right below it counts as named in the call's rights
        c.rights_manager.sys_login_sysop.return_value = sysop
        c.rights_manager.cli_right_named.side_effect = lambda *a, **k: c.rights_manager.is_cli_right(*a, **k)
        c.is_unproven_guest = lambda: False
        c.change_cli_state(0)
        c.cli_exec(b'')
        sent.clear()
        return c, sent

    def test_ctext_on_a_normal_port(self):
        c, _ = self._session(CFG)
        self.assertEqual(c._c_text, 'Hallo normal')

    def test_ctext_variant_of_the_port(self):
        c, _ = self._session(CFG, port_id=2)
        self.assertEqual(c._c_text, 'Hallo kurz')

    def test_no_ctext_on_port_off(self):
        c, _ = self._session(CFG, port_id=1)
        self.assertEqual(c._c_text, '')

    def test_no_ctext_for_converse_host(self):
        c, _ = self._session(None, call='MD3CNV', host_links=[{'name': 'md3cnv', 'call': 'MD3CNV'}])
        self.assertEqual(c._c_text, '')
        c, _ = self._session(None, call='MD3CNV', host_links=[
            {'name': 'md3cnv', 'call': 'MD3CNV', 'mode': 'l4', 'port_id': -1}], uid='NR-1-0001')
        self.assertEqual(c._c_text, '')
        c, _ = self._session(None, call='MD3CNV', host_links=[
            {'name': 'md3cnv', 'call': 'MD3CNV', 'mode': 'l4', 'port_id': -1}])
        self.assertEqual(c._c_text, 'Hallo normal')                  # same call over L2: a user

    def test_routing_neighbour_as_user_gets_the_ctext(self):
        # live fix R39 (U7): the interlink itself is claimed by the routing engine and never gets a
        # CLI; the neighbour's call on a connection with a CLI is a user: L2 on its port, L4, radio
        peers = [('MD2NOD-3', 0)]
        for kw in (dict(), dict(uid='NR-1-0001'), dict(port_id=2)):
            c, _ = self._session(None, call='MD2NOD-3', peers=peers, **kw)
            self.assertEqual(c._c_text, 'Hallo normal', kw)
        c, _ = self._session(CFG, call='MD2NOD-3', peers=[('MD2NOD-3', 1)], port_id=1)
        self.assertEqual(c._c_text, '')                              # port 1 is '-' in CFG

    def test_check_error_keeps_the_ctext(self):
        with patch('cli.station_texts.is_link_partner', side_effect=RuntimeError('x')):
            c, _ = self._session(None)
        self.assertEqual(c._c_text, 'Hallo normal')

    @staticmethod
    def _text(c, sent, line=''):
        sent.clear()
        c.cli_exec(('TEXT ' + line).strip().encode() + b'\r')
        return b''.join(sent).decode('utf-8', 'ignore')

    def test_text_needs_sys_or_right(self):
        c, sent = self._session(CFG)
        self.assertNotIn('TEXT', c.get_allowed_cmds())          # not offered without SYS or the right
        self._text(c, sent, 'VAR kurz')
        self.assertEqual(st.get_active_variant(STAT), '')
        c, sent = self._session(CFG, right=True)
        self.assertIn('TEXT', c.get_allowed_cmds())
        self.assertIn('Text variant: kurz', self._text(c, sent, 'VAR kurz'))
        self.assertIn('station_text', [a[0][1] for a in c.rights_manager.is_cli_right.call_args_list])

    def test_text_var_and_auto(self):
        class _Noon(datetime):          # the schedule 'nacht' (22-06) must not hit: fixed clock
            @classmethod
            def now(cls, tz=None):
                return NOON
        # patch the module object the TEXT command really uses (a reloaded cli.station_texts in
        # sys.modules would not be the one cli_cmd_text holds; PLAN-HEADLESS>CLI-1)
        from cli.cli_commands import cli_cmd_text
        for mod in {id(m): m for m in (st, cli_cmd_text.station_texts)}.values():
            p = patch.object(mod, 'datetime', _Noon)
            p.start()
            self.addCleanup(p.stop)
        c, sent = self._session(CFG, port_id=2, sysop=True)
        self.assertIn('TEXT', c.get_allowed_cmds())
        out = self._text(c, sent)
        self.assertIn('port:kurz', out)
        self.assertIn('Active: auto', out)
        self.assertIn('Text variant: kurz', self._text(c, sent, 'VAR KURZ'))
        self.assertEqual(st.get_active_variant(STAT), 'kurz')
        self.assertIn('state:kurz', self._text(c, sent))
        self.assertIn('Unknown variant', self._text(c, sent, 'VAR fremd'))
        self.assertIn('Unknown variant', self._text(c, sent, 'VAR ../x'))
        self.assertEqual(st.get_active_variant(STAT), 'kurz')
        self.assertIn('auto', self._text(c, sent, 'VAR AUTO'))
        self.assertEqual(st.get_active_variant(STAT), '')
        self.assertIn('TEXT [VAR', self._text(c, sent, 'X'))

    def test_port_off_shown(self):
        c, sent = self._session(CFG, port_id=1, sysop=True)
        self.assertIn('off', self._text(c, sent))

if __name__ == '__main__':
    unittest.main()
