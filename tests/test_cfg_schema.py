"""Central config schema SC1 (cfg/cfg_schema.py, cfg/schema/<area>.py): consistency with the defaults,
validate, remote/secret flags, describe and coverage. Invented calls (MD<n>xxx), addresses from RFC 5737.
"""
import cli  # noqa: F401  (import order of the PoPT modules, as in the other tests)

import json
import os
import re
import unittest
from unittest import mock

from cfg import cfg_schema as S
from cfg import cfg_transfer
from cfg.cfg_migrate import SCHEMA_KEY
from cfg.popt_config import Main_CFG
from cfg.default_config import getNew_MH_cfg
from cfg.schema import (LOCAL_FIELDS, LOCAL_ONLY_SECTIONS, P, REMOTE_ALLOWLIST_AREAS, RUNTIME_SECTIONS,
                        RUNTIME_SUBKEYS, TYPES, is_local_field)
from cfg.string_tab_config import STR_TABLE_CONFIG

from cfg_tmpdir import TmpDataDirMixin

WAIT = 30


class SchemaConsistencyTest(TmpDataDirMixin, unittest.TestCase):
    """ Draft 'Konsistenz-Test (Pflicht)': every entry against the factory defaults """

    def setUp(self):
        super().setUp()
        self.cfg = Main_CFG()
        self.addCleanup(self.cfg.close_saves, WAIT)
        self.defaults = self.cfg._config

    def test_every_path_exists_in_the_defaults(self):
        for entry in S.SCHEMA:
            if '*' in entry['path'].split('.'):
                continue
            with self.subTest(path=entry['path']):
                found, _value = S.get_path(self.defaults, entry['path'])
                self.assertTrue(found)

    def test_every_default_is_valid_and_unchanged(self):
        for entry in S.SCHEMA:
            if '*' in entry['path'].split('.'):
                continue
            _found, default = S.get_path(self.defaults, entry['path'])
            with self.subTest(path=entry['path'], default=default):
                ok, normalized, error = S.validate(entry['path'], default)
                self.assertTrue(ok, error)
                expected = list(default) if isinstance(default, tuple) else default
                self.assertEqual(normalized, expected)

    def test_coverage_of_the_defaults(self):
        skip = set(cfg_transfer.RUNTIME_KEYS) | {SCHEMA_KEY}
        covered, missing = S.coverage(self.defaults, skip)
        self.assertEqual(sorted(covered + missing), S.leaf_paths(self.defaults, skip))
        for path in ('web.bbs', 'web.sys', 'db_cfg.password', 'mh_cfg.parm_distance_alarm', 'log_cfg.max_mb',
                     'gui_main_parm.gui_lang', 'mcast_cfg.mcast_welcome_cooldown'):
            self.assertIn(path, covered)
        self.assertNotIn('mh_cfg.dx_alarm_hist', covered)

    def test_allowlist_areas_fully_described(self):
        # test matrix D4: every key of an area in REMOTE_ALLOWLIST_AREAS has an entry or is runtime data,
        # else a remote SET of the whole area is refused
        for area in sorted(REMOTE_ALLOWLIST_AREAS):
            for path in S.leaf_paths({area: self.cfg.get_default_CFG_by_key(area)}):
                with self.subTest(path=path):
                    self.assertTrue(S.find(path) is not None or S.is_runtime_path(path))


def _non_empty_areas():
    """ Areas with entries. An area may be empty only when it filters its entries by the keys the defaults
    of this branch have (ft, digi, bbs: _ALL is set and not empty), never by mistake. """
    import importlib
    areas = set()
    for area in S.AREAS:
        module = importlib.import_module('cfg.schema.' + area)
        if module.ENTRIES:
            areas.add(area)
        else:
            assert getattr(module, '_ALL', None), f'schema area {area} has no entries'
    return areas


class SchemaEntriesTest(unittest.TestCase):
    def test_collected_areas(self):
        self.assertEqual(set(e['area'] for e in S.SCHEMA), _non_empty_areas())
        self.assertEqual(len({e['path'] for e in S.SCHEMA}), len(S.SCHEMA))

    def test_texts_de_en(self):
        for name, label in S.GROUPS.items():
            self.assertEqual(len(label), 2, name)
            self.assertTrue(all(isinstance(t, str) and t.strip() for t in label), name)
        for entry in S.SCHEMA:
            with self.subTest(path=entry['path']):
                self.assertEqual(len(entry['label']), 2)
                self.assertTrue(all(isinstance(t, str) and t.strip() for t in entry['label']))
                if entry['help']:
                    self.assertEqual(len(entry['help']), 2)
                    self.assertTrue(all(isinstance(t, str) and t.strip() for t in entry['help']))
                self.assertIn(entry['group'], S.GROUPS)
                self.assertTrue(entry['owner'])
                self.assertIn(entry['type'], TYPES)
                for value, label in entry['choices']:
                    self.assertEqual(len(label), 2)
                if entry['type'] == 'choice':
                    self.assertTrue(entry['choices'])
                if entry['type'] == 'list':
                    self.assertIn(entry['item_type'] or 'str', TYPES - {'list'})

    def test_secret_rule_same_as_export(self):
        self.assertEqual(S.SECRET_KEY.pattern, cfg_transfer.SECRET_KEY.pattern)
        for entry in S.SCHEMA:
            if cfg_transfer.SECRET_KEY.search(entry['path'].split('.')[-1]):
                self.assertTrue(entry['secret'], entry['path'])

    def test_never_remote(self):
        for entry in S.SCHEMA:
            with self.subTest(path=entry['path']):
                if entry['secret'] or S.section_of(entry['path']) in LOCAL_ONLY_SECTIONS:
                    self.assertFalse(entry['remote'])
                    self.assertFalse(S.remote_writable(entry['path']))
        with self.assertRaises(ValueError):
            P('mh_cfg.x_password', 'mh', ('a', 'a'), None, 'str', secret=True, remote=True)

    def test_mh_alarm_defaults_same_as_mh_list(self):
        # STATISTIK>CONFIG-6: the MH list reads both keys with its own default; the config default
        # and the schema must say the same (else a remote/allow list check sees a key it does not know)
        from ax25.ax25_util.ax25MHList import MHList
        from cfg.default_config import getNew_MH_cfg
        defaults = getNew_MH_cfg()
        for key in ('parm_alarm_auto_reset_min', 'parm_distance_direct_only'):
            with self.subTest(key=key):
                self.assertEqual(defaults[key], getattr(MHList, key))
                entry = S.find('mh_cfg.' + key)
                self.assertIsNotNone(entry)
                self.assertTrue(entry['remote'])

    def test_digi_limits_same_as_port(self):
        from ax25.ax25_ports.ax25Port import DIGI_MAX_VIAS
        from cfg.default_config import getNew_digi_cfg
        from cfg.schema import digi
        self.assertEqual(digi.DIGI_MAX_VIAS, DIGI_MAX_VIAS)
        defaults = getNew_digi_cfg()
        for entry in digi.ENTRIES:
            key = entry['path'].split('.')[-1]
            with self.subTest(key=key):
                self.assertIn(key, defaults)
                self.assertTrue(S.validate('digi_cfg.MD1ABC.' + key, defaults[key])[0])
                self.assertFalse(S.remote_writable('digi_cfg.MD1ABC.' + key))
        self.assertFalse(S.validate('digi_cfg.MD1ABC.max_vias', 9)[0])
        self.assertFalse(S.validate('digi_cfg.MD1ABC.rnr_frames_factor', -1)[0])

    def test_bbs_mail_beacon_entries(self):
        # B-0293: entries only for keys the defaults have; values of the defaults are valid; nothing remote
        from cfg.default_config import getNew_BBS_cfg, getNew_BBS_FWD_cfg
        from cfg.schema import bbs
        defaults = getNew_BBS_cfg()
        fwd = getNew_BBS_FWD_cfg()
        for entry in bbs.ENTRIES:
            with self.subTest(path=entry['path']):
                self.assertFalse(entry['remote'])
                parts = entry['path'].split('.')
                if parts[1] == 'fwd_bbs_cfg':
                    self.assertIn(parts[-1], fwd)
                    self.assertTrue(S.validate('bbs_main.fwd_bbs_cfg.MD2BBS.' + parts[-1], fwd[parts[-1]])[0])
                elif len(parts) == 2:
                    self.assertIn(parts[1], defaults)
                    self.assertTrue(S.validate(entry['path'], defaults[parts[1]])[0])
        if 'mail_beacon_fwd_delay' in defaults:
            self.assertFalse(S.validate('bbs_main.mail_beacon_fwd_delay', [60, 3601])[0])
            self.assertFalse(S.validate('bbs_main.mail_beacon_fwd_delay', [1, 2, 3])[0])
            self.assertTrue(S.validate('bbs_main.mail_beacon.0.enabled', True)[0])
            self.assertFalse(S.validate('bbs_main.mail_beacon.0.text', 'x' * (bbs.BEACON_TEXT_MAX + 1))[0])
            self.assertEqual(len(bbs.ENTRIES), len(bbs._ALL))

    def test_mcast_limit_same_as_server(self):
        from ax25.ax25_ports.mcast.limits import WELCOME_COOLDOWN_MAX
        from cfg.schema import mcast
        self.assertEqual(mcast.WELCOME_COOLDOWN_MAX, WELCOME_COOLDOWN_MAX)

    def test_log_and_unit_choices_from_their_modules(self):
        from cfg.logger_config import LOG_LIMITS
        from cfg.units import UNIT_SYSTEMS, WIND_UNITS
        for key, (_default, low, high) in LOG_LIMITS.items():
            self.assertEqual(S.find('log_cfg.' + key)['range'], (low, high))
        self.assertEqual([c for c, _l in S.find('unit_cfg.unit_system')['choices']], list(UNIT_SYSTEMS))
        self.assertEqual([c for c, _l in S.find('unit_cfg.wind_unit')['choices']], list(WIND_UNITS))

    def test_shutdown_limit_same_as_core(self):
        # core/shutdown_disconnect.py comes with feature/core (PRIO 34); until then only the default is checked
        import importlib.util
        from cfg.default_config import getNew_shutdown_cfg
        from cfg.schema import general
        entry = S.find('shutdown_cfg.disconnect_timeout')
        self.assertEqual(entry['range'], (0, general.DISCONNECT_TIMEOUT_MAX))
        if importlib.util.find_spec('core.shutdown_disconnect') is None:
            self.assertEqual(getNew_shutdown_cfg(), {'disconnect_timeout': 10})
            return
        from core import shutdown_disconnect as core_sd
        self.assertEqual(general.DISCONNECT_TIMEOUT_MAX, core_sd.DISCONNECT_TIMEOUT_MAX)
        self.assertEqual(getNew_shutdown_cfg(), {core_sd.DISCONNECT_TIMEOUT_KEY: core_sd.DISCONNECT_TIMEOUT_DEF})

    def test_ft_entries_match_normalizer(self):
        # cfg/ft_cfg.py keeps its limits inside normalize_ft_cfg: every schema range and choice
        # is checked against it (highest value kept, one more falls back to the default)
        from cfg.ft_cfg import getNew_ft_cfg, normalize_ft_cfg
        default = getNew_ft_cfg()
        entries = [e for e in S.SCHEMA if e['path'].startswith('ft_cfg.')]
        self.assertEqual({e['path'].split('.', 1)[1] for e in entries}, set(default))
        for entry in entries:
            key = entry['path'].split('.', 1)[1]
            with self.subTest(key):
                self.assertFalse(entry['remote'])
                if entry['type'] == 'int':
                    low, high = entry['range']
                    self.assertEqual(normalize_ft_cfg({key: high})[key], high)
                    self.assertEqual(normalize_ft_cfg({key: high + 1})[key], default[key])
                    if low > 0:
                        self.assertEqual(normalize_ft_cfg({key: low - 1})[key], default[key])
                    elif key != 'share_max_file_kb':    # 0 means the highest value there
                        self.assertEqual(normalize_ft_cfg({key: 0})[key], 0)
                if entry['type'] == 'choice':
                    for value, _ in entry['choices']:
                        self.assertEqual(normalize_ft_cfg({key: value})[key], value)
                    self.assertEqual(normalize_ft_cfg({key: 'x'})[key], default[key])

    def test_db_ranges_from_db_cfg(self):
        from cfg.db_cfg import MAINT_LIMITS
        for key, (low, high) in MAINT_LIMITS.items():
            entry = S.find('db_maint_cfg.' + key)
            if entry['type'] == 'choice':
                self.assertEqual([c for c, _l in entry['choices']], list(range(low, high + 1)), key)
            else:
                self.assertEqual(entry['range'], (low, high), key)


class AreasTest(unittest.TestCase):
    def test_every_area_file_is_found(self):
        # an area owner only adds cfg/schema/<area>.py, no shared line (SC2)
        folder = os.path.join(os.path.dirname(S.__file__), 'schema')
        files = {name[:-3] for name in os.listdir(folder) if name.endswith('.py') and not name.startswith('_')}
        self.assertLessEqual(S.HELPER_MODULES, files)                   # R60: helpers, no area
        self.assertFalse(any(hasattr(__import__('cfg.schema.' + h, fromlist=['x']), 'ENTRIES')
                             for h in S.HELPER_MODULES))
        files -= S.HELPER_MODULES
        self.assertEqual(set(S.AREAS), files)
        self.assertEqual(len(S.AREAS), len(set(S.AREAS)))
        known = [name for name in S.ORDER if name in files]
        self.assertEqual(list(S.AREAS[:len(known)]), known)
        self.assertEqual(list(S.AREAS[len(known):]), sorted(files - set(S.ORDER)))
        self.assertEqual({entry['area'] for entry in S.SCHEMA}, _non_empty_areas())   # empty only if filtered


class FindTest(unittest.TestCase):
    def test_exact_and_spaces(self):
        self.assertEqual(S.find(' mh_cfg . parm_distance_alarm ')['path'], 'mh_cfg.parm_distance_alarm')
        self.assertIsNone(S.find('mh_cfg.parm_distance_alarm.x'))
        self.assertIsNone(S.find('nothing'))

    def test_wildcard_matches_one_port_or_station(self):
        entry = dict(P('port_cfgs.*.parm_PacLen', 'mh', ('Paketlänge', 'Packet length'), None, 'int',
                       range=(1, 256), owner='DEV-AX25'), area='test')
        with mock.patch.object(S, '_WILD', (entry,)):
            self.assertIs(S.find('port_cfgs.3.parm_PacLen'), entry)
            self.assertIs(S.find('port_cfgs.MD1ABC.parm_PacLen'), entry)
            self.assertIsNone(S.find('port_cfgs..parm_PacLen'))
            self.assertIsNone(S.find('port_cfgs.3.4.parm_PacLen'))


class ValidateTest(unittest.TestCase):
    def ok(self, path, value):
        ok, normalized, error = S.validate(path, value)
        self.assertTrue(ok, (path, value, error))
        return normalized

    def bad(self, path, value, key=None):
        ok, normalized, error = S.validate(path, value)
        self.assertFalse(ok, (path, value))
        self.assertIsNone(normalized)
        self.assertIn(error[0], STR_TABLE_CONFIG)
        self.assertEqual(STR_TABLE_CONFIG[error[0]][1].count('{}'), len(error[1]), error)
        if key:
            self.assertEqual(error[0], key)
        return error

    def test_int(self):
        path = 'mh_cfg.parm_distance_alarm'
        self.assertEqual(self.ok(path, 120), 120)
        self.assertEqual(self.ok(path, ' 120 '), 120)
        self.assertEqual(self.ok(path, 120.0), 120)
        for value in (-1, 20001, '12a', True, None, 1.5):
            self.bad(path, value, 'cfg_err_number')
        self.assertEqual(self.bad(path, 99999)[1], ('Alarm from distance', 0, 20000))
        self.assertEqual(S.validate(path, 99999, lang=0)[2][1][0], 'Alarm ab Entfernung')

    def test_bool(self):
        path = 'mh_cfg.parm_new_call_alarm'
        for value, expected in ((True, True), (0, False), ('on', True), ('Nein', False), (' true ', True)):
            self.assertIs(self.ok(path, value), expected)
        for value in (2, 'maybe', None, 1.0):
            self.bad(path, value, 'cfg_sch_err_bool')

    def test_choice(self):
        self.assertEqual(self.ok('db_cfg.backend', 'MySQL'), 'mysql')
        self.assertEqual(self.ok('gui_main_parm.gui_lang', 0), 0)
        self.assertEqual(self.ok('gui_main_parm.gui_lang', '10'), 10)
        self.bad('gui_main_parm.gui_lang', 11, 'cfg_sch_err_choice')
        self.bad('gui_main_parm.gui_lang', True, 'cfg_sch_err_choice')
        self.bad('db_cfg.backend', 'postgres', 'cfg_sch_err_choice')

    def test_call_locator_time_host(self):
        entry = P('x.call', 'x', ('a', 'b'), (), 'call')
        self.assertEqual(S._check(entry, 'call', ' md1abc-7 ', 'x')[:2], (True, 'MD1ABC-7'))
        self.assertEqual(S._check(entry, 'call', '', 'x')[:2], (True, ''))
        for value in ('MD1ABC-16', 'MD1ABCDE', 'MD1 ABC', 7):
            self.assertFalse(S._check(entry, 'call', value, 'x')[0], value)
        self.assertIsNone(S.find('mcast_cfg.mcast_server_call'))     # set by the server (MULTICAST>CONFIG-5)
        self.assertEqual(self.ok('gui_main_parm.gui_cfg_locator', 'jo31nf'), 'JO31NF')
        self.bad('gui_main_parm.gui_cfg_locator', 'ZZ99', 'cfg_err_locator')
        self.assertEqual(self.ok('db_maint_cfg.time', '03:30'), '03:30')
        for value in ('3:30', '24:00', '03:60'):
            self.bad('db_maint_cfg.time', value, 'cfg_sch_err_time')
        self.assertEqual(self.ok('db_cfg.host', ' 192.0.2.10 '), '192.0.2.10')
        self.assertEqual(self.ok('db_cfg.host', 'db.example.org'), 'db.example.org')
        for value in ('db example', 'db/x', 'a' * 254):
            self.bad('db_cfg.host', value, 'cfg_sch_err_host')

    def test_ip(self):
        entry = P('x.ip', 'x', ('a', 'b'), (), 'ip')
        self.assertEqual(S._check(entry, 'ip', ' 192.0.2.1 ', 'x')[:2], (True, '192.0.2.1'))
        self.assertEqual(S._check(entry, 'ip', '', 'x')[:2], (True, ''))
        for value in ('192.0.2.256', '192.0.2', '192.0.2.1/24', 'host', '2001:db8::1'):
            ok, normalized, error = S._check(entry, 'ip', value, 'x')
            self.assertFalse(ok, value)
            self.assertEqual(error[0], 'cfg_sch_err_ip')

    def test_text_and_str(self):
        self.assertEqual(self.ok('mcast_cfg.mcast_welcome_text', 'Hallo\nWelt '), 'Hallo\nWelt ')
        self.assertEqual(len(self.ok('mcast_cfg.mcast_welcome_text', 'x' * 256)), 256)
        self.bad('mcast_cfg.mcast_welcome_text', 'x' * 257, 'cfg_sch_err_len')
        self.bad('mcast_cfg.mcast_welcome_text', 'a\x00b', 'cfg_sch_err_text')
        self.assertEqual(self.ok('gui_main_parm.gui_cfg_qth', ' Ort '), 'Ort')
        self.bad('gui_main_parm.gui_cfg_qth', 'a\x1bb', 'cfg_sch_err_text')
        self.bad('gui_main_parm.gui_cfg_qth', 'x' * 61, 'cfg_sch_err_len')
        self.bad('gui_main_parm.gui_cfg_qth', 5, 'cfg_sch_err_text')

    def test_float(self):
        self.assertEqual(self.ok('web.bbs.head_timeout', '2,5'), 2.5)
        for value in ('nan', float('inf'), 0.5, 121, True):
            self.bad('web.bbs.head_timeout', value, 'cfg_sch_err_float')

    def test_list(self):
        self.assertEqual(self.ok('mh_cfg.parm_alarm_ports', (0, '3')), [0, 3])
        self.bad('mh_cfg.parm_alarm_ports', [99], 'cfg_err_number')
        self.bad('mh_cfg.parm_alarm_ports', 3, 'cfg_sch_err_list')
        self.assertEqual(self.ok('mcast_cfg.mcast_fixed_add', ['md2abc']), ['MD2ABC'])
        self.bad('mcast_cfg.mcast_fixed_add', ['MD2 ABC'], 'cfg_sch_err_call')
        self.assertEqual(self.ok('web.bbs.allowed_hosts', ['a.example.org']), ['a.example.org'])

    def test_unknown_path(self):
        self.assertEqual(self.bad('nothing.here', 1, 'cfg_sch_err_unknown')[1], ('nothing.here',))


class RemoteSetTest(unittest.TestCase):
    """ check_remote_set (allowlist step 1, draft DEV-PRP SKIZZE_FREIGABELISTE_REMOTE §9, test matrix
    TESTMATRIX_FREIGABELISTE_MH A/B with mh_cfg) """

    def setUp(self):
        self.local = getNew_MH_cfg()
        self.local['parm_alarm_ports'] = (0, 3)

    def path_set(self, name, value):
        found, current = S.get_path({'mh_cfg': self.local}, 'mh_cfg.' + name)
        return S.check_remote_set('mh_cfg.' + name, value, current if found else None)

    def test_single_paths(self):
        for name, value, expected in (('parm_new_call_alarm', True, True), ('parm_distance_alarm', 120, 120),
                                      ('parm_distance_alarm', '120', 120), ('parm_alarm_ports', [0, 3], (0, 3)),
                                      ('parm_alarm_ports', [5], [5]), ('parm_alarm_auto_reset_min', 30, 30),
                                      ('parm_distance_direct_only', False, False)):
            with self.subTest(name=name, value=value):
                self.assertEqual(self.path_set(name, value), (expected, [], []))
        for name, value in (('parm_distance_alarm', -1), ('parm_distance_alarm', 20001),
                            ('parm_distance_alarm', 'abc'), ('parm_distance_alarm', 50.5),
                            ('parm_distance_alarm', True), ('parm_lastseen_alarm', 3651),
                            ('parm_alarm_ports', [10]), ('parm_alarm_ports', '0,3')):
            with self.subTest(name=name, value=value):
                allowed, refused, errors = self.path_set(name, value)
                self.assertEqual((allowed, refused, [e[0] for e in errors]), (None, [], ['mh_cfg.' + name]))
                self.assertNotIn(str(value), repr(errors))              # never the value (§9.5)
        for name, value in (('parm_alarm_ports.0', 5), ('parm_unknown', 1),       # A11, A14
                            ('parm_mh_max_entries', 10)):                          # remote=False
            with self.subTest(name=name):
                self.assertEqual(self.path_set(name, value), (None, ['mh_cfg.' + name], []))
        for name in ('dx_alarm_hist', 'last_alive'):                              # A15, A16: silently local
            with self.subTest(name=name):
                allowed, refused, errors = self.path_set(name, [1])
                self.assertEqual((refused, errors), ([], []))
                self.assertNotEqual(allowed, [1])

    def test_whole_area(self):
        local = self.local
        self.assertEqual(S.check_remote_set('mh_cfg', dict(local), local), (local, [], []))           # B1
        new = dict(local, parm_distance_alarm=120, dx_alarm_hist=['old'], last_alive=0)              # B2, B3
        allowed, refused, errors = S.check_remote_set('mh_cfg', new, local)
        self.assertEqual((refused, errors), ([], []))
        self.assertEqual(allowed, dict(local, parm_distance_alarm=120))
        self.assertIsNot(allowed, local)
        self.assertEqual(S.check_remote_set('mh_cfg', dict(new, parm_unknown=1, parm_mh_max_routes=5), local),
                         (None, ['mh_cfg.parm_mh_max_routes', 'mh_cfg.parm_unknown'], []))           # B4
        self.assertEqual(S.check_remote_set('mh_cfg', {'parm_new_call_alarm': True}, local),
                         (dict(local, parm_new_call_alarm=True), [], []))                           # B5
        self.assertEqual(S.check_remote_set('mh_cfg', {}, local), (local, [], []))                  # B6
        for value in ([], 'x', None):                                                               # B7
            self.assertEqual(S.check_remote_set('mh_cfg', value, local), (None, ['mh_cfg'], []))
        same = dict(local, parm_alarm_ports=[0, 3], parm_distance_alarm='50')                       # B8, B9
        self.assertEqual(S.check_remote_set('mh_cfg', same, local), (local, [], []))
        # equal after normalization also for a field that is not remote: no refusal (§9.4)
        same = dict(local, parm_mh_max_entries=str(local['parm_mh_max_entries']))
        self.assertEqual(S.check_remote_set('mh_cfg', same, local), (local, [], []))
        allowed = S.check_remote_set('mh_cfg', dict(local, parm_distance_alarm=60.0), local)[0]       # B10
        self.assertEqual((allowed['parm_distance_alarm'], type(allowed['parm_distance_alarm'])), (60, int))
        # a key missing locally counts as changed (§9.1)
        old = dict(local)
        del old['parm_distance_direct_only']
        self.assertEqual(S.check_remote_set('mh_cfg', dict(old, parm_distance_direct_only=True), old)[0],
                         dict(old, parm_distance_direct_only=True))

    def test_local_sections_fields_and_extra(self):
        for key in ('security', 'web', 'netplan', 'first_setup', 'security.enabled'):
            with self.subTest(key=key):
                self.assertEqual(S.check_remote_set(key, {}, {}), (None, [key], []))
        # LOCAL_FIELDS and the remote admin's own additions win over remote=True
        with mock.patch.dict(LOCAL_FIELDS, {'mh_cfg': frozenset(('parm_new_call_alarm',))}):
            self.assertEqual(self.path_set('parm_new_call_alarm', True), (None, ['mh_cfg.parm_new_call_alarm'], []))
            self.assertEqual(self.path_set('parm_new_call_alarm', False), (False, [], []))       # unchanged
        self.assertEqual(S.check_remote_set('mh_cfg', {'parm_distance_alarm': 1}, self.local,
                                            extra_local={'parm_distance_alarm'}),
                         (None, ['mh_cfg.parm_distance_alarm'], []))

    def test_allowlist_is_deliberate(self):
        # every area here was accepted by DEV-Security (decision DEV-Koordination): adding one changes this test
        self.assertEqual(REMOTE_ALLOWLIST_AREAS, {'mh_cfg'})

    def test_allowlist_and_runtime_helpers(self):
        for area in REMOTE_ALLOWLIST_AREAS:
            self.assertTrue(S.remote_allowlisted(area + '.x'))
            self.assertNotIn(area, LOCAL_ONLY_SECTIONS | RUNTIME_SECTIONS)
        self.assertFalse(S.remote_allowlisted('security'))
        self.assertTrue(S.is_runtime_path('mh_cfg.dx_alarm_hist.0'))
        self.assertTrue(S.is_runtime_path('netplan'))
        self.assertFalse(S.is_runtime_path('mh_cfg.parm_distance_alarm'))
        self.assertIs(cfg_transfer.RUNTIME_SUBKEYS, RUNTIME_SUBKEYS)                  # one table (CONFIG>PRP-12)
        self.assertIs(cfg_transfer.RUNTIME_KEYS, RUNTIME_SECTIONS)

    def test_mcast_remote_fields(self):
        # MULTICAST>CONFIG-10: only these two, everything else of mcast_cfg stays local
        remote = {e['path'] for e in S.SCHEMA if e['path'].startswith('mcast_cfg.') and e['remote']}
        self.assertEqual(remote, {'mcast_cfg.mcast_new_user_reg', 'mcast_cfg.mcast_welcome_text'})

    def test_schema_rules_for_remote(self):
        # test matrix D1-D3, D5; no remote entry is a LOCAL_FIELDS name
        for entry in S.SCHEMA:
            with self.subTest(path=entry['path']):
                self.assertFalse(entry['remote_deletable'])
                if not entry['remote']:
                    continue
                self.assertNotIn(entry['type'], ('path', 'host', 'ip'))
                self.assertNotIn(entry['item_type'], ('path', 'host', 'ip'))
                self.assertFalse(entry['secret'])
                parts = entry['path'].split('.')
                self.assertFalse(any(is_local_field(p, LOCAL_FIELDS.get(parts[0], ())) for p in parts[1:]))


class FlagsTest(unittest.TestCase):
    def test_remote_writable(self):
        self.assertTrue(S.remote_writable('mh_cfg.parm_distance_alarm'))
        for path in ('db_cfg.password', 'db_cfg.port', 'web.bbs.port', 'gui_main_parm.gui_lang',
                     'log_cfg.retention_days', 'log_cfg.cmd_log',
                     'mcast_cfg.mcast_welcome_cooldown', 'unknown.path', 'mh_cfg.dx_alarm_hist'):
            self.assertFalse(S.remote_writable(path), path)

    def test_secret(self):
        self.assertTrue(S.is_secret('db_cfg.password'))
        self.assertTrue(S.is_secret('aprs_ais.ais_pass'))           # by name, no entry yet
        self.assertFalse(S.is_secret('db_cfg.user'))
        self.assertTrue(S.restart_needed('db_cfg.backend'))
        self.assertFalse(S.restart_needed('mh_cfg.parm_distance_alarm'))


class DescribeTest(unittest.TestCase):
    CONFIG = {
        'db_cfg': {'backend': 'mysql', 'host': '192.0.2.10', 'port': 3306, 'name': 'popt', 'user': 'md1abc',
                   'password': 'geheim'},
        'db_maint_cfg': {'time': '03:30'},
        'mh_cfg': {'parm_alarm_ports': (0, 1)},
    }

    def test_values_and_masked_secret(self):
        fields = {f['path']: f for f in S.describe('db', 1, self.CONFIG)}
        self.assertEqual(fields['db_cfg.password']['value'], S.MASK)
        self.assertNotIn('geheim', json.dumps(fields))
        self.assertEqual(fields['db_cfg.host']['value'], '192.0.2.10')
        self.assertIn('db_maint_cfg.time', fields)                     # sub group db.maint
        self.assertIsNone(fields['db_maint_cfg.keep_daily']['value'])  # not in the config
        self.assertEqual(fields['db_cfg.backend']['choices'][1], ['mysql', 'MySQL/MariaDB server'])
        self.assertEqual(fields['db_cfg.backend']['group_label'], 'Database')

    def test_empty_secret_and_filters(self):
        config = {'db_cfg': {'password': ''}}
        self.assertEqual({f['path']: f for f in S.describe('db', 0, config)}['db_cfg.password']['value'], '')
        self.assertTrue(all(f['group'] == 'db' for f in S.describe('db', 1, sub_groups=False)))
        self.assertEqual(len(S.describe()), len(S.SCHEMA))
        mh = {f['path']: f for f in S.describe('mh', 0, self.CONFIG)}
        self.assertEqual(mh['mh_cfg.parm_alarm_ports']['value'], [0, 1])
        self.assertEqual(mh['mh_cfg.parm_alarm_ports']['label'], 'Alarm-Ports')
        json.dumps(S.describe(lang=0, config=self.CONFIG))

    def test_no_value_without_config(self):
        self.assertTrue(all('value' not in f for f in S.describe('web')))


class TextKeysTest(unittest.TestCase):
    def test_schema_error_texts(self):
        for key in [k for k in STR_TABLE_CONFIG if k.startswith('cfg_sch_err_')]:
            de, en = STR_TABLE_CONFIG[key][:2]
            self.assertEqual(len(STR_TABLE_CONFIG[key]), 11, key)
            self.assertEqual(de.count('{}'), en.count('{}'), key)
            self.assertTrue(re.match(r'^\{\}: ', en), key)


if __name__ == '__main__':
    unittest.main()
