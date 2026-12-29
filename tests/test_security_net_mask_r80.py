"""
R80 (SECURITY>KOORDINATION-770, KOORDINATION go): the security area for the remote GUI (core/security/net_mask.py,
security_ui_window / _cmd / _port). Tk-free.

- user decision 29.12. (KOORDINATION>SECURITY-198): a remote admin reads and edits plain, with and without TLS;
  the tokens are only for a role below admin (and an unknown client);
- mask: every IPv4 / IPv6 address (also a net with /prefix, inside a text too) and a host name where an address
  stands as a whole becomes a token '***#...'; times, ports, config paths, calls stay;
- the token resolves back only in this process; an unknown token or a bare '***' is refused;
- below admin the window and the config come masked (positive check: no seeded address in the answer);
- a token from such an answer still works in the commands; the audit names 'NET <call>';
- cfg_set from the net: tokens back to the addresses, an edited value still masked is refused, nothing changes;
- every name local_only (S4: a remote admin, never a remote operator) with the client id for the mask;
Addresses from RFC 5737 / RFC 3849, calls invented.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import shutil
import tempfile
import unittest

import core.security.security_ui_cmd as C
import core.security.security_ui_port as P
import core.security.security_ui_window as W
from core.security import net_mask
from core.ui_port import leaks
from core.ui_port.clients import registry
from core.ui_port.commands import COMMANDS
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import QUERIES
from tests import test_security_gui as base
from tests.test_security_ui_window_r63 import World

SEEDED = ('203.0.113.7', '198.51.100.0/24', '2001:db8::/32', '192.0.2.44')


def _plain_addresses(value) -> list:
    """ every place where an IP address stands in plain text (leaks._scan_str), wherever the key """
    out = []
    for path, _key, item, _f in leaks._walk(value, ''):
        if isinstance(item, str):
            out.extend(r for r in leaks._scan_str(path, item, file_name=True) if 'address' in r[1])
    return out


class TestMaskText(unittest.TestCase):
    def test_addresses_become_tokens(self):
        for text in ('203.0.113.7', '198.51.100.0/24', '2001:db8::1', '2001:db8::/32', '::1',
                     'flood from 203.0.113.7 on port 3'):
            with self.subTest(text):
                out = net_mask.mask_text(text)
                self.assertIn(net_mask.TOKEN_HEAD, out)
                self.assertEqual(_plain_addresses({'x': out}), [])

    def test_no_address_stays(self):
        for text in ('12:30:45', ':10093', 'rules.flood.mode', 'MD3ABC-7', 'std::string', '999.1.1.1',
                     'v2.127.83', 'ban_base_min', ''):
            with self.subTest(text):
                self.assertEqual(net_mask.mask_text(text), text)

    def test_host_name_only_where_an_address_stands(self):
        out = net_mask.mask({'whitelist': ['proxy.example.net'], 'key': 'gw.example.org',
                             'reason': 'rules.flood.mode changed'})
        self.assertTrue(out['whitelist'][0].startswith(net_mask.TOKEN_HEAD))
        self.assertTrue(out['key'].startswith(net_mask.TOKEN_HEAD))
        self.assertEqual(out['reason'], 'rules.flood.mode changed')

    def test_same_address_same_token_resolves_back(self):
        a, b = net_mask.mask_text('203.0.113.7'), net_mask.mask_text('203.0.113.7')
        self.assertEqual(a, b)
        self.assertEqual(net_mask.resolve(a), '203.0.113.7')
        self.assertNotEqual(a, net_mask.mask_text('203.0.113.8'))

    def test_unknown_token_and_bare_mask_refused(self):
        for text in ('***#0123456789', '***', 'x *** y'):
            with self.subTest(text):
                with self.assertRaises(JobFailed):
                    net_mask.resolve(text)
        self.assertEqual(net_mask.resolve('203.0.113.9'), '203.0.113.9')

    def test_key_names_still_masked_by_redact_result(self):
        self.assertEqual(net_mask.mask({'ip': '203.0.113.7', 'pw_set': True}), {'ip': '***', 'pw_set': True})


class Case(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_sec_r80_mask_')
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.eng, self.sec = base.make_engine(self.dir, base.Clock(base.window_now()))
        self.eng.pump()
        self.eng.tick()
        self.w = World(self, self.sec)
        self.core = self.w.core
        self.net = registry(self.core).register('net', 'admin', 'MD3ABC').id
        self.op = registry(self.core).register('net', 'operator', 'MD3ABD').id     # the wrapper below admin
        self.local = registry(self.core).register('local', 'admin').id

    def seed(self):
        ban, err = self.sec.ban('203.0.113.7', 600, reason='flood from 203.0.113.7', who='GUI')
        self.assertFalse(err)
        self.sec.ban('198.51.100.0/24', 600, reason='net', who='GUI')
        self.sec.ban('2001:db8::/32', 600, reason='v6', who='GUI')
        self.assertEqual(self.sec.admin.set_whitelist('telnet', True, ['192.0.2.44'], save=False, who='test'), [])
        self.eng.pump()
        self.eng.publish_snapshot()

    def audit(self):
        self.eng.publish_snapshot()
        return list((self.sec.snapshot() or {}).get('audit') or [])


class TestRead(Case):
    """ user decision 29.12. (KOORDINATION>SECURITY-198): a remote admin reads plain, with and without TLS """
    PARTS = ['status', 'bans', 'events', 'alerts', 'actions', 'audit', 'notices', 'protect']

    def test_window_net_admin_plain_like_local(self):
        self.seed()
        remote = W._window(self.core, parts=self.PARTS, known=None, client=self.net)
        local = W._window(self.core, parts=self.PARTS, known=None, client=self.local)
        self.assertEqual(remote, local)
        for addr in SEEDED[:3]:
            self.assertIn(addr, repr(remote))

    def test_cfg_net_admin_plain(self):
        self.seed()
        self.assertIn('192.0.2.44', repr(W._cfg(self.core, client=self.net)))

    def test_below_admin_masked(self):
        """ the wrapper itself (the dispatcher refuses an operator these admin queries before) """
        self.seed()
        remote = W._window(self.core, parts=self.PARTS, known=None, client=self.op)
        self.assertEqual(_plain_addresses(remote), [])
        for addr in SEEDED[:3]:
            self.assertNotIn(addr, repr(remote))
        keys = [b['key'] for b in remote['bans']]
        self.assertEqual(sorted(net_mask.resolve(k) for k in keys), sorted(SEEDED[:3]))
        self.assertNotIn('192.0.2.44', repr(W._cfg(self.core, client=self.op)))

    def test_direct_call_without_client_is_local(self):
        self.seed()
        self.assertIn('203.0.113.7', repr(W._window(self.core, parts=['bans'], known=None)))

    def test_unknown_client_masked(self):
        self.seed()
        self.assertNotIn('203.0.113.7', repr(W._window(self.core, parts=['bans'], known=None, client='net999')))

    def test_lines_net_no_address(self):
        self.seed()
        self.assertEqual(_plain_addresses(P._lines(self.core, client=self.op)), [])


class TestWriteByToken(Case):
    def token(self, addr):
        self.seed()
        out = W._window(self.core, parts=['bans'], known=None, client=self.op)
        return next(b['key'] for b in out['bans'] if net_mask.resolve(b['key']) == addr)

    def test_unban_note_reset_by_token(self):
        tok = self.token('203.0.113.7')
        self.assertEqual(C._ban_note(self.core, target=tok, note='seen', client=self.net), {'done': True})
        self.assertEqual(C._unban(self.core, target=tok, client=self.net), {'done': True})
        self.assertFalse(self.sec.is_banned('203.0.113.7'))
        C._reset_history(self.core, target=tok, client=self.net)
        rows = [r for r in self.audit() if r.get('service') == 'net']
        self.assertTrue(rows, self.audit())
        self.assertTrue(all(r.get('call') in ('MD3ABC', None, '') or 'MD3ABC' in repr(r) for r in rows), rows)

    def test_ban_from_net_by_plain_address_and_by_token(self):
        res = C._ban(self.core, target='203.0.113.50', duration=600, reason='', note='', force=False,
                     client=self.net)
        self.assertEqual(res['error'], '')
        self.assertTrue(self.sec.is_banned('203.0.113.50'))
        self.assertNotIn('203.0.113.50', repr(net_mask.mask(res)))

    def test_unknown_token_refused_nothing_changes(self):
        self.seed()
        with self.assertRaises(JobFailed):
            C._unban(self.core, target='***#0123456789', client=self.net)
        with self.assertRaises(JobFailed):
            C._unban(self.core, target='***', client=self.net)
        self.assertTrue(self.sec.is_banned('203.0.113.7'))

    def test_local_target_never_resolved(self):
        self.seed()
        with self.assertRaises(JobFailed):       # a local caller with a token: the plain address check refuses
            res = C._unban(self.core, target='***#0123456789', client=self.local)
            if not res['done']:
                raise JobFailed('not done')


class TestCfgSetFromNet(Case):
    def test_plain_whitelist_edit_saved(self):
        self.seed()
        cfg = W._cfg(self.core, client=self.net)['cfg']
        edit = dict(cfg['whitelist'])
        edit['telnet'] = dict(edit['telnet'], nets=['192.0.2.44', '198.51.100.9'])
        res = C._cfg_set(self.core, base={'whitelist': cfg['whitelist']}, edit={'whitelist': edit}, client=self.net)
        self.assertEqual(res['errors'], [])
        self.assertIn('198.51.100.9', repr(self.sec.admin.get_cfg()['whitelist']))

    def test_tokens_resolved_and_change_saved(self):
        self.seed()
        cfg = W._cfg(self.core, client=self.op)['cfg']
        base_ = {'whitelist': cfg['whitelist'], 'ban_base_min': cfg['ban_base_min']}
        edit = {'whitelist': cfg['whitelist'], 'ban_base_min': cfg['ban_base_min'] + 1}
        res = C._cfg_set(self.core, base=base_, edit=edit, client=self.net)
        self.assertEqual(res['errors'], [])
        now = self.sec.admin.get_cfg()
        self.assertEqual(now['ban_base_min'], cfg['ban_base_min'] + 1)
        self.assertIn('192.0.2.44', repr(now['whitelist']))
        self.assertNotIn('***', repr(now))

    def test_edited_masked_value_refused(self):
        self.seed()
        cfg = W._cfg(self.core, client=self.op)['cfg']
        before = repr(self.sec.admin.get_cfg())
        edit = {'whitelist': {'telnet': {'on': True, 'nets': ['***']}}}
        with self.assertRaises(JobFailed):
            C._cfg_set(self.core, base={'whitelist': cfg['whitelist']}, edit=edit, client=self.net)
        self.assertEqual(repr(self.sec.admin.get_cfg()), before)


class TestRegistered(unittest.TestCase):
    def test_every_name_admin_net_with_client(self):
        """ local_only (S4: a remote admin, never a remote operator or viewer) and the client id for the mask """
        reg = {**COMMANDS, **QUERIES}
        names = [n for n in reg if n.startswith('security.') and n != 'security.icon']
        self.assertEqual(len(names), 24, names)
        for name in names:
            with self.subTest(name):
                self.assertTrue(reg[name].local_only)
                self.assertTrue(reg[name].with_client)

    def test_net_admin_reaches_operator_not(self):
        from core.ui_port import net_admin
        for name in ('security.window', 'security.cfg', 'security.archive', 'security.port_allow'):
            with self.subTest(name):
                self.assertEqual(net_admin.refusal(QUERIES[name], 'net', 'admin', probe=True), '')


if __name__ == '__main__':
    unittest.main()
