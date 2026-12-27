"""R73 RE-DOLLAR (Testwache report RE_MATCH_DOLLAR_R72, KOORDINATION): in UserDB/ and sql_db/ a pattern ending
in '$' with re.match lets a trailing '\\n' through; now fullmatch. One test per pattern with a trailing '\\n'.
Where the input legitimately comes with '\\n' (a typed locator, a typed key, a call from a field) the caller
strips it first: that stays allowed and is tested too. Invented calls and values only.
"""
import cli  # noqa: F401  (import order)
import os
import shutil
import tempfile
import unittest
from types import SimpleNamespace

from UserDB import UserDBmain, rights_ui_port
from UserDB.sync import keys, uds1
from sql_db import db_export, db_net_inventory, db_peer_params

KEY = 'ab' * 16
T0 = 1798300000


class _Raw(str):
    """ a str whose strip/upper keep it as it is: reaches the pattern with its '\\n' """
    def strip(self, *a):
        return self

    def upper(self):
        return self


class UserDBPatterns(unittest.TestCase):
    def test_locator(self):
        self.assertEqual(UserDBmain.plausible_locator('jo62qm\n'), 'JO62QM')     # typed: stripped, allowed
        self.assertEqual(UserDBmain.plausible_locator(_Raw('JO62QM\n')), '')
        self.assertEqual(UserDBmain.plausible_locator(_Raw('JO62QM')), 'JO62QM')

    def test_ui_port_call(self):
        self.assertTrue(rights_ui_port._valid_call('MD1ABC'))
        self.assertFalse(rights_ui_port._valid_call('MD1ABC\n'))
        self.assertIsNone(rights_ui_port._CALL_CHARS.fullmatch('MD1ABC\n'))
        self.assertIsNotNone(rights_ui_port._CALL_CHARS.fullmatch('MD1ABC-2'))

    def test_sync_key(self):
        self.assertEqual(keys.norm_key(KEY + '\n'), KEY)                         # typed: whitespace removed, allowed
        self.assertIsNone(keys._HEX_RE.fullmatch(KEY + '\n'))
        self.assertIsNotNone(keys._HEX_RE.fullmatch(KEY))

    def test_uds1_call(self):
        self.assertTrue(uds1.valid_call('MD2BBB-15'))
        self.assertFalse(uds1.valid_call('MD2BBB\n'))
        self.assertFalse(uds1.valid_call('MD2BBB-15\n'))

    def test_uds1_param_built(self):
        """ a param value with '\\n' would start a new line in the header """
        self.assertTrue(uds1._header('DATA', 'MD2BBB', 1, {'z': '2'}).endswith('z=2'))
        with self.assertRaises(ValueError):
            uds1._header('DATA', 'MD2BBB', 1, {'z': '2\n'})

    def test_uds1_param_parsed(self):
        uds1._parse_header(b'UDS1 DATA MD2BBB 1 z=2')
        with self.assertRaises(uds1.UDSError):
            uds1._parse_header(b'UDS1 DATA MD2BBB 1 z=2\n')

    def test_uds1_meta(self):
        back, bad = uds1.decode_line('MD2ABC\t@8cU\tNErika', 'MD2BBB', T0)
        self.assertEqual((bad, [f.value for f in back.fields]), (0, ['Erika']))
        back, bad = uds1.decode_line('MD2ABC\t@8cU\n\tNErika', 'MD2BBB', T0)
        self.assertGreaterEqual(bad, 1)
        self.assertEqual([f.value for f in back.fields] if back else [], [])


def _spec(**kw):
    spec = dict(columns=['id', 'call'], primary_key=['id'], rows=0, sha256='0' * 64,
                ddl=['CREATE TABLE t1 (id INTEGER PRIMARY KEY, call TEXT)'])
    spec.update(kw)
    return spec


class SqlPatterns(unittest.TestCase):
    """ the manifest of an export (a file from outside): its table and column names go into SQL """

    def test_table_name(self):
        db_export._check_spec('t1', _spec(), False)
        # the DDL check alone does not catch it: re.escape of the name carries the '\n' into its pattern
        sneaky = _spec(ddl=['CREATE TABLE t1\n(id INTEGER PRIMARY KEY, call TEXT)'])
        db_export._check_spec('t1', sneaky, False)
        with self.assertRaises(db_export._CheckError):
            db_export._check_spec('t1\n', sneaky, False)
        with self.assertRaises(db_export._CheckError):
            db_export._check_spec('t1\n', _spec(), False)

    def test_column_name(self):
        with self.assertRaises(db_export._CheckError):
            db_export._check_spec('t1', _spec(columns=['id', 'call\n']), False)

    def test_sha256(self):
        with self.assertRaises(db_export._CheckError):
            db_export._check_spec('t1', _spec(sha256='0' * 64 + '\n'), False)

    def test_export_dir_name(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        good = db_export.EXPORT_PREFIX + '20261227-101010'
        for name in (good, good + '\n'):
            os.mkdir(os.path.join(tmp, name))
            open(os.path.join(tmp, name, db_export.MANIFEST), 'w').close()
        found = [os.path.basename(path) for _ts, path in db_export.list_exports(tmp)]
        self.assertEqual(found, [good])

    def test_net_inventory_day(self):
        mixin = db_net_inventory.NetInventoryDBMixin
        with self.assertRaises(ValueError):
            mixin.net_seen_call(SimpleNamespace(db=None), 'MD1ABC', since='2026-12-27\n')
        self.assertEqual(mixin.net_seen_call(SimpleNamespace(db=None), 'MD1ABC', since='2026-12-27'), [])

    def test_peer_params_call(self):
        self.assertEqual(db_peer_params._key('md1abc-2\n', 1)[0], 'MD1ABC-2')     # stripped first, allowed
        self.assertIsNone(db_peer_params._CALL_RE.fullmatch('MD1ABC-2\n'))
        self.assertIsNotNone(db_peer_params._CALL_RE.fullmatch('MD1ABC-2'))


if __name__ == '__main__':
    unittest.main()
