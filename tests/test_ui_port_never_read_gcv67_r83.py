import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""GCV-6/7 (R83, DEV-Testwache value comparison, KOORDINATION: core part, secrets): leaks.py key rules without a word
start took plain numbers and switches for secrets or file names - NEVER_READ's 'sha\\w*' share_* / handshake_*
(redact_secrets, cfg.get of a remote admin: '***', the remote settings page showed and saved the factory value),
SECRET_KEY's 'pw' the monitor pane sash (gui_parm_mon_pw_pos / _ratio), FILE_KEY's 'file' counts and sizes
(rx_batch_max_files, share_max_file_kb). Now anchored at a word start; address keys (ADDR_KEY: axip_share) keep
NEVER_READ as before (DEV-GUI's part).
Inventory over EVERY key of the core's config (every section factory and current, the filled config of the fit tests,
every getNew_* template of cfg/), the rules of the base (git, leaks.py before) against now:
  - redact_secrets / redact_result / reveal / FILE_KEY / find_secrets: what is free now is exactly the list of false
    hits below, nothing is masked now that was not before
  - every key that names a secret (pass, pw, secret, token, key, sha<n>, hash, cert, salt, priv, pin, code, auth,
    login) and every real file key stays as it was
The base's patterns are in the test word for word (no git in the test copies). GCV-10 (same cause): route_audit_cfg p2_share_pct. Counter-check: on the base the share_*/handshake_* / p2_share_pct values come as '***' (test_numbers_come_plain fails) and the
false hits are masked."""
import glob
import importlib
import inspect
import os
import re
import unittest
from unittest.mock import patch

from cfg.ft_cfg import getNew_ft_cfg
from core.ui_port import leaks, secret_gate

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# the false hits (config keys) each rule lost - plain numbers, switches, a pane position; no secret, no file name
FREED = {
    'redact_secrets': {'gui_parm_mon_pw_pos', 'gui_parm_mon_pw_ratio', 'handshake_always', 'handshake_timeout',
                       'p2_share_pct', 'share_enabled', 'share_gets_per_hour', 'share_max_file_kb',
                       'share_private_enabled', 'share_upload_call_kb', 'share_upload_enabled',
                       'share_upload_max_file_kb', 'share_upload_total_kb', 'share_yapp_ri', 'shared_ports'},
    'redact_result': {'gui_parm_mon_pw_pos', 'gui_parm_mon_pw_ratio'},
    'reveal': set(),
    'find_secrets': {'gui_parm_mon_pw_pos', 'gui_parm_mon_pw_ratio'},
    'FILE_KEY': {'history_file_max_kb', 'pb_tx_max_files', 'pb_tx_user_max_files', 'rx_batch_max_files',
                 'share_max_file_kb', 'share_upload_max_file_kb'},
}
REAL_SECRETS = ('ais_pass', 'secret', 'password', 'mqtt_pass', 'pw_hash', 'prp_pw_sha256', 'pair_key', 'salt',
                'host_mask', 'code_secret', 'ftp_code_secret', 'sync_key', 'wp_sync_key', 'priv_key', 'token',
                'api_key', 'pwhash', 'passhash', 'share_hash', 'handshake_hash', 'axip_share', 'pin', 'user_pw')
REAL_FILES = ('file', 'files', 'text_filename', 'file_name', 'fname', 'name83', 'printer_file')
SECRET_WORDS = re.compile(r'(?i)(pass|pw|secret|token|key|sha\d|hash|cert|salt|priv|pin|code|auth|login)')


# the three patterns of the base, word for word (leaks.py before GCV-6/7)
BASE_SECRET_KEY = (r'(?i)(^|[_\-.])(pw|passw\w*|pass|passcode|pin|secret\w*|token\w*|api_?key|host_?mask'
                   r'|priv\w*_?key|cookie|session_?id)($|[_\-.])')
BASE_FILE_KEY = r'(?i)(^|[_\-.])(file|files|file_?names?|fname|name83)($|[_\-.])'
BASE_NEVER_READ = (r'(?i)(hash\w*|sha\d*\w*|salt|host_?mask|priv\w*_?key|pair_?key|sync_?key'
                   r'|code_?secret)($|[_\-.])')


class _Base:
    """ leaks with the base's patterns: rule(m, k) runs inside, m is leaks itself """
    def __enter__(self):
        never = re.compile(BASE_NEVER_READ)
        self._patches = [patch.object(leaks, 'SECRET_KEY', leaks._KeyRule(re.compile(BASE_SECRET_KEY),
                                                                          leaks.NOT_SECRET_KEYS)),
                         patch.object(leaks, 'FILE_KEY', re.compile(BASE_FILE_KEY)),
                         patch.object(leaks, 'NEVER_READ', never),
                         patch.object(leaks, '_never_read', lambda k: isinstance(k, str) and bool(never.search(k)))]
        for p in self._patches:
            p.start()
        return leaks

    def __exit__(self, *exc):
        for p in reversed(self._patches):
            p.stop()


RULES = {
    'redact_secrets': lambda m, k: m.redact_secrets({k: 'x'})[k] == m.REDACTED,
    'redact_result': lambda m, k: m.redact_result({k: 'x'})[k] == m.REDACTED,
    'reveal': lambda m, k: m.reveal({k: 'x'})[0][k] == m.REDACTED,
    'find_secrets': lambda m, k: bool(m.find_secrets({k: 'x'})),
    'FILE_KEY': lambda m, k: bool(m.FILE_KEY.search(k)),
}


def _keys(value, out):
    if isinstance(value, dict):
        for k, v in value.items():
            if isinstance(k, str):
                out.add(k)
            _keys(v, out)
    elif isinstance(value, (list, tuple)):
        for v in value:
            _keys(v, out)
    return out


def config_keys() -> set:
    """ every key of the core's config: each section's factory value, the filled config of the fit tests, every
    getNew_* template in cfg/ (ports, stations, areas of their own) """
    from cfg.popt_config import POPT_CFG
    keys = set()
    for area in POPT_CFG._default_cfg_tab:
        keys.add(area)
        _keys(POPT_CFG.get_default_CFG_by_key(area), keys)
        _keys(POPT_CFG.get_CFG_by_key(area), keys)
    try:
        from settings_fit_base import filled_config
        _keys(filled_config(), keys)
    except Exception:       # noqa: BLE001 - without a display the module still imports; else the rest counts
        pass
    for path in glob.glob(os.path.join(ROOT, 'cfg', '*.py')):
        name = 'cfg.' + os.path.basename(path)[:-3]
        try:
            mod = importlib.import_module(name)
        except Exception:   # noqa: BLE001 - a module that needs more than the test has: its keys come above
            continue
        for fname, fn in inspect.getmembers(mod, inspect.isfunction):
            if fname.startswith('getNew_') and fn.__module__ == name:
                try:
                    _keys(fn(), keys)
                except TypeError:
                    continue        # one that needs arguments
    return keys


class TestInventory(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.keys = config_keys()

    def masked(self, rule, keys, base=False) -> set:
        if not base:
            return {k for k in keys if rule(leaks, k)}
        with _Base() as m:
            return {k for k in keys if rule(m, k)}

    def test_enough_keys_seen(self):
        self.assertGreater(len(self.keys), 1000)
        for freed in FREED.values():
            self.assertLessEqual(freed, self.keys)

    def test_freed_is_exactly_the_false_hits(self):
        for name, rule in RULES.items():
            with self.subTest(rule=name):
                before = self.masked(rule, self.keys, base=True)
                now = self.masked(rule, self.keys)
                self.assertEqual(before - now, FREED[name])
                self.assertEqual(now - before, set())

    def test_secret_words_stay_masked(self):
        named = sorted(k for k in self.keys | set(REAL_SECRETS) if SECRET_WORDS.search(k))
        self.assertGreater(len(named), 20)
        for name in ('redact_secrets', 'redact_result', 'reveal'):
            rule = RULES[name]
            changed = self.masked(rule, named, base=True) ^ self.masked(rule, named)
            self.assertEqual(changed - FREED[name], set(), name)
        for k in REAL_SECRETS:
            self.assertTrue(RULES['redact_secrets'](leaks, k), k)
        # freed keys that only look like a secret word: the pane sash (pw = paned window), a switch (private)
        look_alike = {'gui_parm_mon_pw_pos', 'gui_parm_mon_pw_ratio', 'share_private_enabled'}
        for freed in FREED.values():
            self.assertLessEqual({k for k in freed if SECRET_WORDS.search(k)}, look_alike)

    def test_real_files_stay(self):
        self.assertEqual([k for k in REAL_FILES if not leaks.FILE_KEY.search(k)], [])
        with _Base() as m:
            self.assertEqual([k for k in REAL_FILES if not m.FILE_KEY.search(k)], [])


def _plain(v):
    if isinstance(v, dict):
        return {k: _plain(x) for k, x in v.items()}
    return [_plain(x) for x in v] if isinstance(v, (list, tuple)) else v


class TestValues(unittest.TestCase):
    def test_numbers_come_plain(self):
        ft = dict(getNew_ft_cfg(), share_gets_per_hour=152, share_upload_total_kb=631954, share_max_file_kb=4321,
                  share_upload_max_file_kb=777, share_upload_call_kb=888)
        got = secret_gate.MASKED.out({'area': 'ft_cfg', 'value': ft})['value']
        self.assertEqual(got, ft)
        self.assertEqual(secret_gate.MASKED.out({'value': {'handshake_timeout': 93}})['value'],
                         {'handshake_timeout': 93})

    def test_route_audit_share_plain(self):
        # GCV-10 (same cause): Routing > Configuration > Audit p2_share_pct showed the factory 50 instead of 64
        from cfg.popt_config import POPT_CFG
        ra = dict(POPT_CFG.get_default_CFG_by_key('route_audit_cfg'), p2_share_pct=64)
        self.assertEqual(secret_gate.MASKED.out({'area': 'route_audit_cfg', 'value': ra})['value'], ra)

    def test_every_section_plain_but_secrets(self):
        # every section's factory value with every number set off its default: only the secret keys come masked
        from cfg.popt_config import POPT_CFG
        for area in POPT_CFG._default_cfg_tab:
            value = POPT_CFG.get_default_CFG_by_key(area)
            if not isinstance(value, dict):
                continue
            value = {k: (v + 7 if isinstance(v, int) and not isinstance(v, bool) else v) for k, v in value.items()}
            got = secret_gate.MASKED.out({'area': area, 'value': value})['value']
            masked = {k for k in value if _plain(got.get(k)) != _plain(value[k])}     # a tuple goes as a list
            with self.subTest(area=area):
                self.assertEqual({k for k in masked if not SECRET_WORDS.search(k) and not leaks.ADDR_KEY.search(k)},
                                 set())

    def test_secrets_stay(self):
        value = {'password': 'pw1', 'pw_hash': 'ab12', 'prp_pw_sha256': 'cd34', 'pair_key': 'k1', 'salt': 's1',
                 'host_mask': '10.0.0.0/8', 'code_secret': 'c1', 'sync_key': 'y1', 'share_hash': 'h1', 'mqtt_pass': 'm1',
                 'handshake_hash': 'k2', 'token': 't1'}
        self.assertEqual(leaks.redact_secrets(value), {k: leaks.REDACTED for k in value})


if __name__ == '__main__':
    unittest.main()
