""" B18 (audit N10/F2): pure APRS-WX entries of the user DB age out after udb_wx_age_d days without a sighting
(UserDB/wx_age), only with the network inventory; the first removal keeps UserDB.json.pre_b18 (mode 600) and
logs a WARNING with the number. Temp directory, invented calls (MD<n>xxx). """
import cli  # noqa: F401  (import order)
import json
import os
import stat
import time
import unittest
import unittest.mock
from types import SimpleNamespace

from UserDB import wx_age
from UserDB.UserDBmain import Client
from tests.test_userdb_b19_json_diff import _Tmp

DAY = 86400
NOW = int(time.time()) + 200 * DAY      # a save stamps meta with the real time: that is 200 days before NOW
OLD = NOW - 200 * DAY
FRESH = NOW - 10 * DAY


def _wx(call='MD1WXA', ts=OLD, src='A'):
    ent = Client()
    ent.call_str = ent.Call = call
    ent.TYP = 'APRS-WX'
    ent.LOC = 'JO40AB'
    ent.meta = {'typ': [ts, src, '', 0, 'x']}
    return ent


class TestPure(unittest.TestCase):
    def test_plain_wx_is_pure(self):
        self.assertTrue(wx_age.is_pure_wx(_wx(), Client))

    def test_protected(self):
        for name, value in (('Connects', 1), ('rights', {'no_login': ['Q']}), ('blocked', True),
                            ('telnet_access', 'on'), ('ab_note', 'Notiz'), ('auth_password', 'MD-pw'),
                            ('AXIP', ('10.0.0.5', 10093)), ('PRmail', 'MD1BBS'), ('udb_private', True),
                            ('CText', 'Hallo'), ('own_unknown', 'x')):
            ent = _wx()
            setattr(ent, name, value)
            self.assertFalse(wx_age.is_pure_wx(ent, Client), name)

    def test_maintained_source_protects(self):
        for src in 'MUWCFRB':
            self.assertFalse(wx_age.is_pure_wx(_wx(src=src), Client), src)
        for src in 'AKI':
            self.assertTrue(wx_age.is_pure_wx(_wx(src=src), Client), src)

    def test_not_wx_and_own(self):
        ent = _wx()
        ent.TYP = 'NODE'
        self.assertFalse(wx_age.is_pure_wx(ent, Client))
        self.assertFalse(wx_age.is_pure_wx(_wx('MD1WXA-13'), Client, frozenset({'MD1WXA'})))


class TestStale(unittest.TestCase):
    def db(self):
        return {'MD1WXA': _wx('MD1WXA'), 'MD1WXB': _wx('MD1WXB'), 'MD1WXC': _wx('MD1WXC', ts=0),
                'MD1WXD': _wx('MD1WXD', ts=FRESH)}

    def test_without_inventory_nothing(self):
        self.assertEqual([], wx_age.stale_wx(self.db(), Client, None, 180, NOW))

    def test_off(self):
        self.assertEqual([], wx_age.stale_wx(self.db(), Client, {}, 0, NOW))

    def test_inventory_decides_then_meta(self):
        seen = {'MD1WXA': FRESH, 'MD1WXB': OLD}         # A seen lately, B long ago; C/D: no inventory row
        self.assertEqual(['MD1WXB'], wx_age.stale_wx(self.db(), Client, seen, 180, NOW))
        self.assertEqual(['MD1WXA', 'MD1WXB'], wx_age.stale_wx(self.db(), Client, {}, 180, NOW))   # by meta

    def test_no_time_never(self):
        self.assertNotIn('MD1WXC', wx_age.stale_wx(self.db(), Client, {}, 30, NOW))

    def test_days(self):
        self.assertEqual((0, 0, 30, 30, 180, 3650, 180), tuple(wx_age.age_days(v) for v in
                                                              (0, -5, 1, 30, 180, 99999, 'x')))


class Store:
    def __init__(self, rows):
        self.rows, self.asked = rows, []

    def net_station_get(self, calls):
        self.asked.append(list(calls))
        return {c: {'last_seen': self.rows[c]} for c in calls if c in self.rows}


class TestAgeWx(_Tmp):
    def _db(self):
        udb = self.start()
        for call, ts in (('MD1WXA', OLD), ('MD1WXB', OLD), ('MD1WXC', FRESH)):
            ent = udb.get_entry(call, add_new=True)
            ent.TYP = 'APRS-WX'
            ent.meta = {'typ': [ts, 'A', '', 0, 'x']}
        keep = udb.get_entry('MD2USR', add_new=True)
        keep.TYP = 'APRS-WX'
        keep.Connects = 3
        keep.meta = {'typ': [OLD, 'A', '', 0, 'x']}
        udb.save_data()
        return udb

    def test_first_cleanup_backup_warning_audit(self):
        udb = self._db()
        before = self.raw()
        with self.assertLogs('PoPT', level='WARNING') as log, \
                unittest.mock.patch('core.security.get_security') as sec:
            n = udb.age_wx({'MD1WXA': OLD, 'MD1WXC': FRESH}, 180, now=NOW)
        self.assertEqual(2, n)
        self.assertTrue(any('first cleanup: 2 ' in line for line in log.output), log.output)
        backup = self.json + '.pre_b18'
        with open(backup, encoding='utf-8') as inp:
            self.assertEqual(before, json.load(inp))
        if os.name != 'nt':
            self.assertEqual(0o600, stat.S_IMODE(os.stat(backup).st_mode))
        self.assertEqual(['MD1WXC', 'MD2USR'], sorted(k for k in udb.db if k != 'ALL'))
        sec.return_value.audit.assert_called_once_with('userdb', 'wx_aged', count=2, days=180, first=True)

    def test_second_run_keeps_the_first_copy(self):
        udb = self._db()
        udb.age_wx({'MD1WXC': FRESH}, 180, now=NOW)
        backup = self.json + '.pre_b18'
        with open(backup, encoding='utf-8') as inp:
            first = inp.read()
        udb.get_entry('MD1WXE', add_new=True).TYP = 'APRS-WX'
        udb.get_entry('MD1WXE', add_new=False).meta = {'typ': [OLD, 'A', '', 0, 'x']}
        udb.save_data()
        self.assertEqual(1, udb.age_wx({'MD1WXC': FRESH}, 180, now=NOW))
        with open(backup, encoding='utf-8') as inp:
            self.assertEqual(first, inp.read())

    def test_no_inventory_no_copy(self):
        udb = self._db()
        self.assertEqual(0, udb.age_wx(None, 180, now=NOW))
        self.assertEqual(0, udb.age_wx({}, 0, now=NOW))
        self.assertFalse(os.path.exists(self.json + '.pre_b18'))
        self.assertIn('MD1WXA', udb.db)

    def test_saved_after(self):
        udb = self._db()
        udb.age_wx({'MD1WXC': FRESH}, 180, now=NOW)
        udb.save_data()
        self.assertNotIn('MD1WXA', self.raw())
        self.assertIn('MD1WXC', self.raw())

    def test_run_looks_up_in_chunks(self):
        udb = self._db()
        store = Store({'MD1WXA': FRESH, 'MD1WXC': FRESH})
        with unittest.mock.patch.object(wx_age, 'LOOKUP_CHUNK', 2):
            n = wx_age.run(udb, store, 180, own_bases=['MD1WXB-7'], now=NOW)
        self.assertEqual(0, n)          # A and C seen lately, B own, MD2USR protected
        self.assertEqual([['MD1WXA', 'MD1WXB'], ['MD1WXC', 'MD2USR']], store.asked)
        self.assertEqual(0, wx_age.run(udb, SimpleNamespace(), 180, now=NOW))      # no lookup: no inventory


class TestDaily(unittest.TestCase):
    def test_daily_job(self):
        from core.net_inventory.inventory import NetInventory, DAILY_FIRST_S, DAILY_S
        from core.net_inventory.memory_store import MemoryStore
        clock = [1000.0]
        inv = NetInventory(MemoryStore(), clock=lambda: clock[0])
        runs = []
        inv.add_daily(lambda: runs.append(clock[0]))

        def boom():
            raise RuntimeError('broken job')
        inv.add_daily(boom)
        inv.run_daily()
        self.assertEqual([], runs)
        clock[0] += DAILY_FIRST_S
        with self.assertLogs('PoPT', level='ERROR'):
            inv.run_daily()
        inv.run_daily()
        self.assertEqual(1, len(runs))
        clock[0] += DAILY_S
        with self.assertLogs('PoPT', level='ERROR'):
            inv.run_daily()
        self.assertEqual(2, len(runs))

    def test_runtime_hook(self):
        from core.net_inventory import runtime
        udb = SimpleNamespace(age_wx=lambda *a, **k: 0, _lock=unittest.mock.MagicMock(), db={})
        inv = SimpleNamespace(store=Store({}), cfg={'udb_wx_age_d': 180})
        with unittest.mock.patch.object(runtime, '_own_bases', return_value=[]):
            self.assertEqual(0, runtime._age_userdb_wx(SimpleNamespace(get_userDB=lambda: udb), inv))
            self.assertEqual(0, runtime._age_userdb_wx(SimpleNamespace(), inv))


if __name__ == '__main__':
    unittest.main()


class TestSettingsField(unittest.TestCase):
    """ B18 GUI row: Settings > network inventory > retention, label and help in all 11 languages """

    def test_in_retention_tab(self):
        from gui.settings import net_inventory_model as nm
        self.assertIn('udb_wx_age_d', nm.TABS['ni_tab_keep'])
        self.assertEqual((0, 3650), nm.limits('udb_wx_age_d'))
        self.assertEqual('d', nm.unit('udb_wx_age_d'))

    def test_texts_all_languages(self):
        from gui.settings import net_inventory_model as nm
        from tests.settings_fit_base import all_langs
        labels = {nm.label('udb_wx_age_d', lang) for lang in all_langs()}
        helps = [nm.help_text('udb_wx_age_d', lang) for lang in all_langs()]
        self.assertGreaterEqual(len(labels), 9)
        self.assertTrue(all(h and '30' in h for h in helps))
        self.assertTrue(all(len(h) <= 56 for h in helps), max(helps, key=len))     # one line in the tab

    def test_saved_and_default(self):
        from gui.settings import net_inventory_model as nm
        from cfg.net_inventory_cfg import normalize_net_inventory_cfg
        cfg = normalize_net_inventory_cfg({})
        self.assertEqual(180, cfg['udb_wx_age_d'])
        form = nm.form_from_cfg(cfg)
        form['udb_wx_age_d'] = '365'
        new, errors = nm.collect(form, cfg, 0)
        self.assertEqual([], errors)
        self.assertEqual(365, new['udb_wx_age_d'])
        self.assertEqual(0, normalize_net_inventory_cfg({'udb_wx_age_d': 0})['udb_wx_age_d'])
