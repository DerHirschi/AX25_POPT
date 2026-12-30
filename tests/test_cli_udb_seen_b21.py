""" B21 (audit, P63 round 3): USER/UDB <call> shows 'Seen' from the network inventory. Over radio only
"last seen" (no port, skizze §2); the sysop gets the port too. No inventory, no DB or no row: as before.
Calls invented (MD<n>xxx). """
import time
import unittest
from types import SimpleNamespace

from tests.test_cli_user_cmd import make_cli, FakeDB

NOW = time.time()
SEEN = NOW - 3600


class Store:
    def __init__(self, rows):
        self.rows = rows

    def net_station_info(self, call, days=7, now=None):
        return self.rows.get(call)


def _seen_text():
    return 'Seen ' + time.strftime('%d.%m. %H:%M', time.localtime(float(int(SEEN))))


class TestUdbSeen(unittest.TestCase):
    def _cli(self, store, sysop=False):
        cli_obj, _sent = make_cli('NODE', sysop=sysop)
        cmds = cli_obj._user_db_cmds
        cmds._user_db = FakeDB()
        if isinstance(store, Exception):
            def get_database():
                raise store
        else:
            def get_database():
                return store
        cmds._popt_handler = SimpleNamespace(get_database=get_database, get_stat_timer=lambda: NOW)
        return cli_obj

    def _call(self, cli_obj, name, *params):
        cli_obj.set_parameter([p.encode() for p in params])
        return cli_obj._command_set[name][1]()

    def _row(self):
        return Store({'MD1ABC': {'typ': 'NODE', 'last_seen': int(SEEN), 'last_src': 'MH', 'last_port': 3,
                                 'days': [{'day': '261229', 'src': 'MH', 'port_id': 3, 'n': 5}]}})

    def test_public_seen_without_port(self):
        for cmd in ('USER', 'UDB'):
            out = self._call(self._cli(self._row()), cmd, 'MD1ABC')
            self.assertIn(_seen_text(), out, cmd)
            self.assertNotIn(_seen_text() + ' P3', out, cmd)

    def test_sysop_seen_with_port(self):
        out = self._call(self._cli(self._row(), sysop=True), 'UDB', 'MD1ABC')
        self.assertIn(_seen_text() + ' P3', out)

    def test_unknown_in_inventory(self):
        out = self._call(self._cli(Store({})), 'UDB', 'MD1ABC')
        self.assertIn('Typ USER', out)
        self.assertNotIn('Seen', out)

    def test_no_db(self):
        for store in (RuntimeError('no db yet'), None, object()):
            out = self._call(self._cli(store), 'UDB', 'MD1ABC')
            self.assertIn('Typ USER', out)
            self.assertNotIn('Seen', out)

    def test_db_error_is_quiet(self):
        class Broken:
            def net_station_info(self, call, days=7, now=None):
                raise ValueError('broken row')
        out = self._call(self._cli(Broken()), 'UDB', 'MD1ABC')
        self.assertNotIn('Seen', out)
        self.assertIn('Typ USER', out)


if __name__ == '__main__':
    unittest.main()
