"""
B3 (R43, gap list PRP-Admin, SECURITY>PRP-42): of the local only stat_cfgs exactly the five station texts of an
own station (C, bye, info, long info, announcement) are writable by SET_CONFIG. Everything else in stat_cfgs
stays local (calls, CLI type, passwords, utext, text variants, a whole station block). Checks: login, own
station, str, 4096 characters / 8 KiB, no control characters except CR/LF/TAB (after CRLF -> LF), 5 per
connection and minute plus 20 per sender call and hour over connections (MUSS 1), atomic write with one .prev
step, audit without content, no file path in an answer. MUSS 2: a remote text is replaced only through
cli.StringVARS.replace_StringVARS like a local one - no files read, no command run.
Example calls only (MD<n>xxx).
"""
import json
import os
import shutil
import stat
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from prp.prp_admin import prpAdmin_fields as fields
from prp.prp_admin.prp_admin_modules import prpAdminMod_config as mod_cfg
from prp.prp_admin.prp_admin_modules.prpAdminMod_config import (AdminConfigModule, STAT_TEXT_MAX_CHARS,
                                                                 STAT_TEXT_SUFFIX)

OWN = 'MD1NOD'
SENDER = 'MD2SYS'


class _Cfg:
    def __init__(self):
        self.stations = {OWN: {'stat_parm_Call': OWN, 'stat_parm_pipe': None, 'stat_parm_cli': 'NODE'}}
        self._default_cfg_tab = {'stat_cfgs': {}}
        self.saved = 0

    def get_stat_CFG_fm_call(self, call):
        return self.stations.get(call)

    def get_CFG_by_key(self, key):
        return self.stations if key == 'stat_cfgs' else None

    def save_MAIN_CFG_to_file(self):
        self.saved += 1


class _Sec:
    def __init__(self):
        self.events = []

    def audit(self, service, action, call='', **detail):
        self.events.append((service, action, call, detail))


class _Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='b3_')
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.data = self.tmp + '/'
        os.makedirs(os.path.join(self.data, mod_cfg.CFG_usertxt_path, OWN))
        self.cfg = _Cfg()
        for target, value in ((mod_cfg, 'POPT_CFG'), (mod_cfg, 'CFG_data_path')):
            p = mock.patch.object(target, value, self.cfg if value == 'POPT_CFG' else self.data)
            p.start()
            self.addCleanup(p.stop)
        mod_cfg._STAT_TEXT_CALLS.clear()
        self.addCleanup(mod_cfg._STAT_TEXT_CALLS.clear)
        self.sec = _Sec()
        self.mod = self._module()

    def _module(self, sender=SENDER, logged_in=True):
        core = SimpleNamespace(get_security=lambda: self.sec)
        root = SimpleNamespace(prp_rights=None, port_handler=core, connection=SimpleNamespace(axip_add=('', 0)))
        handler = SimpleNamespace(prp_root=root, uid='U', has_admin_access=True, remote_logged_in=logged_in,
                                  remote_key=sender)
        return AdminConfigModule(handler)

    def _set(self, key, value, module=None):
        return json.loads((module or self.mod).handle(json.dumps({'op': 'set', 'key': key, 'value': value}).encode()))

    def _path(self, field, call=OWN):
        return os.path.join(self.data, mod_cfg.CFG_usertxt_path, call, call + STAT_TEXT_SUFFIX[field])

    def _read(self, field):
        with open(self._path(field), encoding='utf-8') as fh:
            return fh.read()


class TestFiveFields(_Base):
    def test_each_of_the_five_is_written_live_with_audit(self):
        for field in STAT_TEXT_SUFFIX:
            with self.subTest(field=field):
                res = self._set(f'stat_cfgs.{OWN}.{field}', f'Hallo {field}\nZeile 2')
                self.assertEqual(res, {'status': 'ok', 'apply': 'live'})
                self.assertEqual(self._read(field), f'Hallo {field}\nZeile 2')
        sets = [e for e in self.sec.events if e[1] == 'stat_text_set']
        self.assertEqual(len(sets), 5)
        service, _a, call, detail = sets[0]
        self.assertEqual((service, call, detail['station']), ('prp', SENDER, OWN))
        self.assertEqual(set(detail), {'station', 'field', 'old_len', 'new_len', 'sha256'})   # no content
        self.assertNotIn('Hallo', json.dumps(self.sec.events))

    def test_get_reads_back_what_was_written(self):
        self._set(f'stat_cfgs.{OWN}.stat_parm_ctext', 'Willkommen')
        res = json.loads(self.mod.handle(json.dumps({'op': 'get', 'key': f'stat_cfgs.{OWN}.stat_parm_ctext'})
                                         .encode()))
        self.assertEqual(res['value'], 'Willkommen')

    def test_prev_keeps_one_step_same_mode(self):
        path = self._path('stat_parm_ctext')
        with open(path, 'w', encoding='utf-8') as fh:
            fh.write('alt')
        os.chmod(path, 0o640)
        self._set(f'stat_cfgs.{OWN}.stat_parm_ctext', 'neu 1')
        self._set(f'stat_cfgs.{OWN}.stat_parm_ctext', 'neu 2')
        with open(path + '.prev', encoding='utf-8') as fh:
            self.assertEqual(fh.read(), 'neu 1')                                 # exactly one step back
        self.assertEqual(stat.S_IMODE(os.stat(path + '.prev').st_mode), 0o640)
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o640)

    def test_crlf_normalised_lone_cr_and_tab_stay(self):
        self._set(f'stat_cfgs.{OWN}.stat_parm_itext', 'a\r\nb\rc\td')
        with open(self._path('stat_parm_itext'), 'rb') as fh:
            raw = fh.read().decode('utf-8')
        self.assertEqual(raw.replace(os.linesep, '\n'), 'a\nb\rc\td')


class TestLogLine(_Base):
    def test_info_line_carries_the_masked_host_only(self):
        """ R43 full run (KOORDINATION>PRP-55, test_logging_no_addr): the INFO line of a remote set names the
        AXIP host only masked """
        self.mod._prp_root.connection.axip_add = ('192.0.2.7', 10093)
        with self.assertLogs(mod_cfg.logger, level='INFO') as log:
            self._set(f'stat_cfgs.{OWN}.stat_parm_ctext', 'Hallo')
        line = [r for r in log.output if 'set remotely' in r][0]
        self.assertNotIn('192.0.2.7', line)
        self.assertIn(mod_cfg.mask_host('192.0.2.7'), line)


class TestCounterChecks(_Base):
    """ refused: answer error, audit 'stat_text_refused', no file written, no path in the answer """

    def _refused(self, key, value, module=None):
        before = sorted(os.listdir(os.path.join(self.data, mod_cfg.CFG_usertxt_path, OWN)))
        res = self._set(key, value, module)
        self.assertEqual(res['status'], 'error', res)
        self.assertNotIn(self.tmp, json.dumps(res))
        self.assertNotIn('usertxt', json.dumps(res).lower())
        self.assertNotIn('userdata', json.dumps(res).lower())
        self.assertEqual(sorted(os.listdir(os.path.join(self.data, mod_cfg.CFG_usertxt_path, OWN))), before)
        return res

    def test_other_stat_cfgs_fields_stay_locked(self):
        for key, value in ((f'stat_cfgs.{OWN}.stat_parm_Call', 'MD9XXX'),
                           (f'stat_cfgs.{OWN}.stat_parm_cli', 'SYSOP'),
                           (f'stat_cfgs.{OWN}.stat_parm_pw', 'x'),
                           (f'stat_cfgs.{OWN}.stat_parm_utext', 'u'),
                           (f'stat_cfgs.{OWN}.stat_parm_ctext@kurz', 'v'),
                           (f'stat_cfgs.{OWN}', {'stat_parm_ctext': 'x'}),
                           ('stat_cfgs', {OWN: {'stat_parm_ctext': 'x'}}),
                           (f'stat_cfgs.{OWN}.stat_parm_ctext.x', 'deeper')):
            with self.subTest(key=key):
                self._refused(key, value)
                self.assertNotIn(fields.lock_reason(key), ('',))                # the GUI locks them too
        for field in STAT_TEXT_SUFFIX:
            self.assertEqual(fields.lock_reason(f'stat_cfgs.{OWN}.{field}'), '')

    def test_foreign_or_bad_station(self):
        for call in ('MD7ABC', '..', 'MD1NOD/..', ''):
            with self.subTest(call=call):
                self._refused(f'stat_cfgs.{call}.stat_parm_ctext', 'x')
        self.assertTrue(any(e[1] == 'stat_text_refused' for e in self.sec.events))

    def test_length_limit_both_sides(self):
        key = f'stat_cfgs.{OWN}.stat_parm_ctext'
        self.assertEqual(self._set(key, 'x' * STAT_TEXT_MAX_CHARS)['status'], 'ok')        # exactly at the limit
        self._refused(key, 'x' * (STAT_TEXT_MAX_CHARS + 1))
        self._refused(key, 'ü' * 4100)                                          # > 4096 characters
        self._refused(key, '€' * 3000)                                          # 3000 chars, 9000 bytes

    def test_control_characters_and_types(self):
        key = f'stat_cfgs.{OWN}.stat_parm_btext'
        for value in ('ESC \x1b[2J', 'BEL \x07', 'NUL \x00', 'DEL \x7f', 'C1 \x9b', 42, None, ['a'], {'a': 1}):
            with self.subTest(value=repr(value)):
                mod_cfg._STAT_TEXT_CALLS.clear()
                res = self._refused(key, value, self._module())
                self.assertNotEqual(res['reason'], 'rate')

    def test_refused_attempts_count_to_the_rate(self):
        """ spec c570aeb8 (2): probing with bad values also uses up the rate """
        key = f'stat_cfgs.{OWN}.stat_parm_ctext'
        for _i in range(5):
            self.assertNotEqual(self._refused(key, 'ESC \x1b')['reason'], 'rate')
        self.assertEqual(self._refused(key, 'gut')['reason'], 'rate')

    def test_reset_refused(self):
        """ spec c570aeb8 (1): no factory text - 'reset' on these keys is refused, empty means set '' """
        path = self._path('stat_parm_ctext')
        with open(path, 'w', encoding='utf-8') as fh:
            fh.write('bleibt')
        res = json.loads(self.mod.handle(json.dumps({'op': 'reset', 'key': f'stat_cfgs.{OWN}.stat_parm_ctext'})
                                         .encode()))
        self.assertEqual(res['status'], 'error')
        self.assertEqual(self._read('stat_parm_ctext'), 'bleibt')
        self.assertEqual(self._set(f'stat_cfgs.{OWN}.stat_parm_ctext', '')['status'], 'ok')
        self.assertEqual(self._read('stat_parm_ctext'), '')

    def test_login_required(self):
        self._refused(f'stat_cfgs.{OWN}.stat_parm_ctext', 'x', module=self._module(logged_in=False))

    def test_rate_per_connection(self):
        key = f'stat_cfgs.{OWN}.stat_parm_atext'
        for i in range(5):
            self.assertEqual(self._set(key, f'v{i}')['status'], 'ok')
        res = self._refused(key, 'v5')
        self.assertEqual(res['reason'], 'rate')

    def test_rate_per_call_over_connections(self):
        """ MUSS 1: reconnecting must not lift the limit - 20 per sender call and hour """
        key = f'stat_cfgs.{OWN}.stat_parm_atext'
        n = 0
        for _conn in range(4):
            mod = self._module()                    # a new connection each time
            for _i in range(5):
                self.assertEqual(self._set(key, f'v{n}', mod)['status'], 'ok')
                n += 1
        self._refused(key, 'v20', self._module())
        # another sender call has its own count
        self.assertEqual(self._set(key, 'other', self._module(sender='MD3SYS'))['status'], 'ok')

    def test_write_error_keeps_old_text_no_path(self):
        path = self._path('stat_parm_ctext')
        with open(path, 'w', encoding='utf-8') as fh:
            fh.write('alt')
        with mock.patch.object(mod_cfg, 'write_file_atomic', side_effect=PermissionError(13, 'denied', path)):
            res = self._refused(f'stat_cfgs.{OWN}.stat_parm_ctext', 'neu')
        self.assertIn('old text stays', res['reason'])
        self.assertEqual(self._read('stat_parm_ctext'), 'alt')


class TestRoundTrip(_Base):
    def test_local_remote_local_byte_equal(self):
        """ spec c570aeb8 (3): same file and encoding as the local form (fnc.file_fnc.save_str_to_file) """
        from fnc.file_fnc import get_str_fm_file, save_str_to_file
        text = 'Grüße aus Köln – Ärger? Nö!\nZeile 2 ß €\n'
        local = os.path.join(self.tmp, 'local.ctx')
        save_str_to_file(local, text)                               # what the local form writes
        loaded = get_str_fm_file(local)                             # what GET_CONFIG sends
        self.assertEqual(self._set(f'stat_cfgs.{OWN}.stat_parm_ctext', loaded)['status'], 'ok')
        with open(local, 'rb') as a, open(self._path('stat_parm_ctext'), 'rb') as b:
            self.assertEqual(a.read(), b.read())
        self.assertEqual(get_str_fm_file(self._path('stat_parm_ctext')), text)


class TestVariables(_Base):
    """ MUSS 2: replaced like a local text - known variables only, nothing read, nothing run """

    def test_remote_text_only_through_string_vars(self):
        from cfg.constant import VER
        from cli import StringVARS
        text = 'V $ver | $(id) | `id` | @/etc/passwd | ${HOME} | $nichtda'
        self.assertEqual(self._set(f'stat_cfgs.{OWN}.stat_parm_ctext', text)['status'], 'ok')
        stored = self._read('stat_parm_ctext')
        boom = mock.Mock(side_effect=AssertionError('a station text must not run anything'))
        with mock.patch('subprocess.Popen', boom), mock.patch('subprocess.run', boom), \
                mock.patch('os.system', boom), mock.patch('os.popen', boom):
            out = StringVARS.replace_StringVARS(stored)
        self.assertTrue(out.startswith('V ') and VER in out.split('|')[0] and '$ver' not in out, out)
        for literal in ('$(id)', '`id`', '@/etc/passwd', '${HOME}', '$nichtda'):
            self.assertIn(literal, out)
        boom.assert_not_called()


if __name__ == '__main__':
    unittest.main()
