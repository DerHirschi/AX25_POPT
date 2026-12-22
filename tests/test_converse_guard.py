"""Protection of the converse host network (PRIO 56 S3): rates, bans, filters, drop record.

Engine only (one engine, host links fed by hand), fake clock, made-up names (md<n>gx, text words
like 'spamword'). No transport, no network.
"""
import unittest
from unittest.mock import patch

import cli  # noqa: F401  (import order as in PoPT)
from cfg.converse_cfg import getNew_converse_cfg, normalize_converse_cfg, normalize_guard
from converse.engine import ConverseEngine
from converse.guard import facts

P = '/\xff\x80'
HOST = P.encode('latin-1')


class Clock:
    def __init__(self):
        self.t = 1_000_000.0

    def __call__(self):
        return self.t


class User:
    def __init__(self, engine, call, channel=0, sysop=False):
        self.engine = engine
        self.sent = []
        self.ok = engine.login(self, call, self.sent.append, channel=channel, sysop=sysop)

    def say(self, line: str) -> bool:
        return self.engine.on_line(self, line.encode('UTF-8'))

    def out(self) -> str:
        data = b''.join(self.sent).decode('UTF-8', 'replace')
        self.sent.clear()
        return data


def engine(**guard):
    clk = Clock()
    e = ConverseEngine('md1gx', clock=clk)
    if guard:
        e.guard.configure(guard)
    return e, clk


def open_host(e, link_id, host: str, net=False):
    out, closed = [], []
    e.link_open(link_id, out.append, closer=lambda *a: closed.append(a), peer=host, net=net,
                on_air=not net)
    e.link_input(link_id, HOST + b'HOST ' + host.encode() + b' PoPT-cv2 Admpun')
    return out, closed


def line(e, link_id, text: str):
    return e.link_input(link_id, (P + text).encode('latin-1'))


def sent(out) -> str:
    return b''.join(out).decode('latin-1')


class TestFacts(unittest.TestCase):

    def test_what_a_line_is_about(self):
        self.assertEqual(facts('user', 'md2aa md2gx 0 -1 7 hello'),
                         {'user': 'md2aa', 'host': 'md2gx', 'channel': 7, 'text': 'hello', 'leave': False})
        self.assertTrue(facts('user', 'md2aa md2gx 0 7 -1')['leave'])
        self.assertEqual(facts('user', 'md2aa md2gx 0 7 -1')['channel'], 7)
        f = facts('cmsg', 'md2aa:Nick 3 some text')
        self.assertEqual((f['user'], f['channel'], f['text']), ('md2aa', 3, 'some text'))
        self.assertEqual(facts('topi', 'md2aa md2gx 5 9 a topic')['channel'], 9)
        self.assertEqual(facts('dest', 'md3gx 120 v1')['host'], 'md3gx')
        self.assertTrue(facts('dest', 'md3gx 0 v1')['leave'])
        self.assertEqual(facts('ping', ''), {'user': '', 'host': '', 'channel': None, 'text': '', 'leave': False})
        self.assertIsNone(facts('cmsg', 'md2aa 99999 x')['channel'])


class TestSettings(unittest.TestCase):

    def test_defaults_and_cleanup(self):
        self.assertEqual(getNew_converse_cfg()['guard']['rate_user'], 40)
        self.assertIn('guard', normalize_converse_cfg({}))
        g = normalize_guard({
            'rate_host': 99999, 'rate_user': 'x',
            'bans': [{'kind': 'host', 'value': 'MD2GX'}, {'kind': 'host', 'value': 'md2gx'},
                     {'kind': 'call', 'value': 'MD3AA-7', 'until': -5, 'reason': 'a\x07b'},
                     {'kind': 'channel', 'value': '40000'}, {'kind': 'nope', 'value': 'x'},
                     {'kind': 'host', 'value': 'bad name!'}],
            'filters': [{'kind': 'regex', 'value': '(unclosed'}, {'kind': 'regex', 'value': 'x' * 201},
                        {'kind': 'word', 'value': 'spamword', 'dir': 'up', 'action': 'eat'},
                        {'kind': 'len', 'value': 0}, {'kind': 'ctrl', 'value': 'ignored'}]})
        self.assertEqual(g['rate_host'], 2000)
        self.assertEqual(g['rate_user'], 40)
        self.assertEqual([(b['kind'], b['value']) for b in g['bans']], [('host', 'md2gx'), ('call', 'md3aa')])
        self.assertEqual(g['bans'][1]['until'], 0)
        self.assertEqual(g['bans'][1]['reason'], 'ab')
        self.assertEqual([(f['kind'], f['dir'], f['action']) for f in g['filters']],
                         [('word', 'both', 'drop'), ('len', 'both', 'drop'), ('ctrl', 'both', 'drop')])
        self.assertEqual(g['filters'][1]['value'], 1)


class TestRates(unittest.TestCase):

    def test_user_rate_drops_the_rest_and_keeps_the_link(self):
        e, clk = engine(rate_user=5, rate_host=0, rate_channel=0)
        local = User(e, 'MD1AA')
        _out, closed = open_host(e, 'L0', 'md2gx')
        line(e, 'L0', 'USER md2bb md2gx 0 -1 0')
        local.out()
        for n in range(8):
            line(e, 'L0', f'CMSG md2bb 0 hello {n}')
        text = local.out()
        self.assertEqual(text.count('hello'), 5)
        self.assertEqual([], closed)
        drops = e.guard_state()['drops']
        self.assertEqual(len(drops), 3)
        self.assertEqual(drops[0]['reason'], 'rate user')
        self.assertEqual((drops[0]['user'], drops[0]['origin'], drops[0]['cmd']), ('md2bb', 'md2gx', 'CMSG'))
        self.assertNotIn('hello', repr(e.guard_state()))  # never the text
        clk.t += 10
        line(e, 'L0', 'CMSG md2bb 0 hello again')
        self.assertIn('hello again', local.out())

    def test_host_and_channel_rate(self):
        e, clk = engine(rate_user=0, rate_host=3, rate_channel=0)
        local = User(e, 'MD1AA')
        open_host(e, 'L0', 'md2gx')
        for n in range(4):
            line(e, 'L0', f'USER md2u{n} md2gx 0 -1 0')  # state lines do not count
        self.assertEqual(len(e._remote), 4)
        local.out()
        for n in range(4):
            line(e, 'L0', f'CMSG md2u{n} 0 from user {n}')
        self.assertEqual(local.out().count('from user'), 3)
        self.assertEqual(e.guard_state()['drops'][0]['reason'], 'rate host')
        e.guard.configure({'rate_user': 0, 'rate_host': 0, 'rate_channel': 2})
        local.out()
        for n in range(4):
            line(e, 'L0', f'CMSG md2u1 0 text {n}')     # md2u1: rate_user is off
        self.assertEqual(local.out().count('text'), 2)
        self.assertEqual(e.guard_state()['drops'][0]['reason'], 'rate channel')


class TestBans(unittest.TestCase):

    def test_host_ban(self):
        e, clk = engine(bans=[{'kind': 'host', 'value': 'md3gx'}])
        out0, _ = open_host(e, 'L0', 'md2gx')
        out1, _ = open_host(e, 'L1', 'md4gx')
        out1.clear()
        line(e, 'L0', 'DEST md3gx 100 v1')
        line(e, 'L0', 'DEST md5gx 100 v1')
        line(e, 'L0', 'USER md3aa md3gx 0 -1 0')
        line(e, 'L0', 'USER md5aa md5gx 0 -1 0')
        self.assertNotIn('md3gx', e._dests)
        self.assertIn('md5gx', e._dests)
        self.assertEqual([ru.host for ru in e._remote.values()], ['md5gx'])
        self.assertNotIn('md3gx', sent(out1))
        self.assertIn('md5gx', sent(out1))

    def test_call_ban_mutes_and_bars_login(self):
        e, clk = engine()
        local = User(e, 'MD1AA')
        open_host(e, 'L0', 'md2gx')
        line(e, 'L0', 'USER md2bb md2gx 0 -1 0')
        ok, _ = e.ban_set('call', 'MD2BB-5', 'flood', 0)
        self.assertTrue(ok)
        local.out()
        line(e, 'L0', 'CMSG md2bb 0 muted words')
        self.assertNotIn('muted', local.out())
        e.ban_set('call', 'md1bb')
        barred = User(e, 'MD1BB-3')
        self.assertFalse(barred.ok)
        self.assertIn('barred', barred.out())
        # a logged-in user is logged out by the ban
        victim = User(e, 'MD1CC')
        self.assertTrue(victim.ok)
        e.ban_set('call', 'md1cc', '', 1)
        self.assertIsNone(e.find_login('md1cc'))
        # the ban ends after its minutes
        clk.t += 61
        self.assertTrue(User(e, 'MD1CC').ok)
        self.assertEqual(e.ban_set('call', 'md1cc', on=False), (False, 'unknown'))
        self.assertTrue(e.ban_set('call', 'md1bb', on=False)[0])
        self.assertTrue(User(e, 'MD1BB').ok)

    def test_channel_ban_cuts_the_channel_off(self):
        e, clk = engine(bans=[{'kind': 'channel', 'value': '7'}])
        out, _ = open_host(e, 'L0', 'md2gx')
        line(e, 'L0', 'USER md2bb md2gx 0 -1 0')
        line(e, 'L0', 'USER md2bb md2gx 0 -1 7')
        self.assertEqual(list(next(iter(e._remote.values())).channels), [0])
        local = User(e, 'MD1AA', channel=7)
        local.say('local only text')
        self.assertNotIn(' 7', sent(out).replace(' -1 0', ''))
        self.assertNotIn('local only text', sent(out))
        out.clear()
        other = User(e, 'MD1DD', channel=0)
        other.say('channel zero text')
        self.assertIn('channel zero text', sent(out))
        self.assertTrue(other.ok)

    def test_dump_leaves_banned_things_out(self):
        e, clk = engine(bans=[{'kind': 'channel', 'value': '7'}])
        User(e, 'MD1AA', channel=7)
        User(e, 'MD1DD', channel=0)
        out, _ = open_host(e, 'L0', 'md2gx')
        text = sent(out)
        self.assertIn('USER md1dd md1gx', text)
        self.assertNotIn('USER md1aa', text)


class TestFilters(unittest.TestCase):

    def test_from_net_word_filter_only_on_internet_links(self):
        e, clk = engine(filters=[{'kind': 'word', 'value': 'spamword', 'dir': 'from_net'}])
        local = User(e, 'MD1AA')
        open_host(e, 'R0', 'md2gx', net=False)
        open_host(e, 'N0', 'md3gx', net=True)
        line(e, 'R0', 'USER md2bb md2gx 0 -1 0')
        line(e, 'N0', 'USER md3bb md3gx 0 -1 0')
        local.out()
        line(e, 'R0', 'CMSG md2bb 0 radio spamword')
        line(e, 'N0', 'CMSG md3bb 0 net SPAMWORD here')
        line(e, 'N0', 'CMSG md3bb 0 net spamwordy is no word match')
        text = local.out()
        self.assertIn('radio spamword', text)
        self.assertNotIn('net SPAMWORD', text)
        self.assertIn('spamwordy', text)
        self.assertEqual(e.guard_state()['drops'][0]['reason'], 'filter 1')

    def test_to_net_filter_and_count_only(self):
        e, clk = engine(filters=[{'kind': 'regex', 'value': r'secret\d+', 'dir': 'to_net'},
                                 {'kind': 'len', 'value': 20, 'dir': 'all', 'action': 'count'}])
        radio, _ = open_host(e, 'R0', 'md2gx', net=False)
        net, _ = open_host(e, 'N0', 'md3gx', net=True)
        line(e, 'R0', 'USER md2bb md2gx 0 -1 0')
        line(e, 'N0', 'USER md3bb md3gx 0 -1 0')
        local = User(e, 'MD1AA')
        local.say('the secret42 stays on radio')
        self.assertIn('secret42', sent(radio))
        self.assertNotIn('secret42', sent(net))
        state = e.guard_state()
        self.assertEqual(state['hits'][1], 1)            # long line: counted only
        self.assertEqual(state['counts']['counted'], 1)
        self.assertEqual(state['drops'][0]['dir'], 'out')

    def test_control_characters(self):
        e, clk = engine(filters=[{'kind': 'ctrl', 'dir': 'all'}])
        local = User(e, 'MD1AA')
        open_host(e, 'R0', 'md2gx')
        line(e, 'R0', 'USER md2bb md2gx 0 -1 0')
        local.out()
        line(e, 'R0', 'CMSG md2bb 0 bell \x1b[2J clear')
        line(e, 'R0', 'CMSG md2bb 0 plain')
        text = local.out()
        self.assertNotIn('bell', text)
        self.assertIn('plain', text)


class TestCommands(unittest.TestCase):

    def test_sysop_commands(self):
        e, clk = engine()
        sysop = User(e, 'MD1SY', sysop=True)
        user = User(e, 'MD1AA')
        sysop.out()
        user.say('/ban host md3gx')
        self.assertIn('Unknown command', user.out())
        sysop.say('/ban host md3gx 30 too much traffic')
        self.assertIn('Ban of host md3gx set for 30 min', sysop.out())
        sysop.say('/ban channel 7')
        sysop.say('/ban what x')
        self.assertIn('Usage', sysop.out())
        sysop.say('/bans')
        text = sysop.out()
        self.assertIn('md3gx', text)
        self.assertIn('too much traffic', text)
        self.assertIn('30m', text)
        open_host(e, 'L0', 'md2gx')
        line(e, 'L0', 'USER md3aa md3gx 0 -1 0')
        sysop.say('/drops')
        text = sysop.out()
        self.assertIn('1 ban', text)
        self.assertIn('md3aa@md3gx', text)
        self.assertIn('ban host', text)
        sysop.say('/unban host md3gx')
        self.assertIn('lifted', sysop.out())
        sysop.say('/unban host md3gx')
        self.assertIn('No ban lifted', sysop.out())
        self.assertEqual(user.say('/b'), True)          # /b is still /beep for everyone


class TestSecurityReview(unittest.TestCase):
    """ SECURITY>CONVERSE-8: risky regex refused, regex sees a cut text, bans into the audit, guard stays
    local on an import and is not remote settable """

    def test_risky_regex_refused(self):
        from cfg.converse_cfg import regex_risky
        for bad in ('(a+)+', '(a*)*', '(.*)+', r'(\w+\s?)*', r'(a)\1', '(?P<x>a)(?P=x)', '(x{2,})*'):
            self.assertTrue(regex_risky(bad), bad)
            self.assertEqual(normalize_guard({'filters': [{'kind': 'regex', 'value': bad}]})['filters'], [], bad)
        for good in (r'spam\d+', '(foo|bar)+', 'a+b*', '(ab){2,5}', r'(\d{1,3}\.){3}\d+'):
            self.assertFalse(regex_risky(good), good)

    def test_regex_sees_the_first_1024_characters(self):
        e, clk = engine(filters=[{'kind': 'regex', 'value': 'needle', 'dir': 'all'},
                                 {'kind': 'word', 'value': 'haystackend', 'dir': 'all', 'action': 'count'}])
        local = User(e, 'MD1AA')
        open_host(e, 'L0', 'md2gx')
        line(e, 'L0', 'USER md2bb md2gx 0 -1 0')
        local.out()
        line(e, 'L0', 'CMSG md2bb 0 ' + 'x ' * 600 + 'needle haystackend')
        self.assertIn('needle', local.out())            # past 1024 chars: the regex does not see it
        self.assertEqual(e.guard_state()['hits'], {1: 1})   # the word filter sees the whole text
        line(e, 'L0', 'CMSG md2bb 0 needle early')
        self.assertNotIn('early', local.out())

    def test_ban_changes_go_to_the_audit(self):
        e, clk = engine()
        calls = []
        e.audit_hook = lambda action, who, **detail: calls.append((action, who, detail))
        sysop = User(e, 'MD1SY-2', sysop=True)
        sysop.say('/ban call md3aa 5 ' + 'r' * 120)
        sysop.say('/unban call md3aa')
        self.assertEqual(calls[0][:2], ('conv_ban', 'MD1SY-2'))
        self.assertEqual((calls[0][2]['kind'], calls[0][2]['value'], calls[0][2]['minutes']), ('call', 'md3aa', 5))
        self.assertEqual(len(calls[0][2]['reason']), 80)
        self.assertEqual(calls[1][:2], ('conv_unban', 'MD1SY-2'))

        def broken(*_a, **_k):
            raise RuntimeError('audit down')
        e.audit_hook = broken
        self.assertTrue(e.ban_set('host', 'md4gx')[0])  # the ban holds anyway
        self.assertIsNotNone(e.guard.banned('host', 'md4gx', clk()))

    def test_facade_audit(self):
        from cli.LocalConverse import LocalConverse

        class Sec:
            def __init__(self):
                self.calls = []

            def audit(self, service, action, call='', ip='', **detail):
                self.calls.append((service, action, call, detail))
        sec = Sec()
        with patch('core.security.get_security', return_value=sec):
            LocalConverse._ban_audit('conv_ban', 'MD1SY', kind='host', value='md3gx', minutes=0, reason='x' * 99)
        self.assertEqual(sec.calls[0][:3], ('converse', 'conv_ban', 'MD1SY'))
        self.assertEqual(len(sec.calls[0][3]['reason']), 80)

    def test_guard_stays_local_on_import(self):
        from cfg import cfg_transfer as T
        old = {'rate_lines': 20, 'guard': {'bans': [{'kind': 'host', 'value': 'md3gx'}]}}
        new = {'rate_lines': 30, 'guard': {'bans': [], 'filters': [{'kind': 'regex', 'value': '(a+)+'}]}}
        kept = []
        T._keep_local_paths('converse', old, new, T.IMPORT_LOCAL_PATHS['converse'], kept)
        self.assertEqual((new['guard'], new['rate_lines'], kept),
                         (old['guard'], 30, ['converse.guard']))

    def test_roles_stay_local_on_import(self):
        """ SECURITY>CONVERSE-12 MUSS 2: a foreign export file must not bring converse admins or chanops """
        from cfg import cfg_transfer as T
        old = {'admins': ['MD1SYS'], 'chanops': [], 'admin_needs_sys': True}
        new = {'admins': ['MD9EVL'], 'chanops': [{'call': 'MD9EVL', 'channel': 0}], 'admin_needs_sys': False}
        kept = []
        T._keep_local_paths('converse', old, new, T.IMPORT_LOCAL_PATHS['converse'], kept)
        self.assertEqual((new['admins'], new['chanops'], new['admin_needs_sys']), (['MD1SYS'], [], True))
        self.assertEqual(sorted(kept), ['converse.admin_needs_sys', 'converse.admins', 'converse.chanops'])

    def test_roles_not_remote_settable(self):
        """ no remote=True in the schema for admins/chanops: PRP must never set them """
        from cfg.cfg_schema import check_remote_set
        cur = normalize_converse_cfg({})
        new = normalize_converse_cfg({'admins': ['MD9EVL'], 'chanops': [{'call': 'MD9EVL', 'channel': 0}],
                                      'admin_needs_sys': True})
        for path, value, current in (('converse', new, cur), ('converse.admins', new['admins'], []),
                                     ('converse.chanops', new['chanops'], []),
                                     ('converse.admin_needs_sys', True, False)):
            allowed, refused, _errors = check_remote_set(path, value, current)
            self.assertIsNone(allowed, path)
            self.assertTrue(refused, path)

    def test_guard_not_remote_settable(self):
        from cfg.cfg_schema import check_remote_set
        cur = normalize_converse_cfg({})
        new = normalize_converse_cfg({})
        new['guard'] = dict(new['guard'], filters=[{'kind': 'word', 'value': 'x', 'dir': 'all',
                                                    'action': 'drop', 'on': True}])
        for path, value, current in (('converse', new, cur), ('converse.guard', new['guard'], cur['guard']),
                                     ('converse.guard.filters', new['guard']['filters'], [])):
            allowed, refused, _errors = check_remote_set(path, value, current)
            self.assertIsNone(allowed, path)
            self.assertTrue(refused, path)


class TestDestNames(unittest.TestCase):
    """ TESTWACHE>CONVERSE-2: real TNN sends 'DEST  28 rev' (empty name); no phantom destinations """

    def test_empty_and_bad_names_make_no_destination(self):
        e, clk = engine()
        out, closed = open_host(e, 'L0', 'md2gx')
        for text in ('DEST  28 pp-3.13t', 'DEST \t 5 x', 'DEST :x 5 r', 'DEST 28 5 r', 'DEST md3gx 5 pp-3.13t'):
            line(e, 'L0', text)
        self.assertEqual(set(e._dests) - {'md2gx'}, {'md3gx'})
        self.assertEqual([], closed)


class TestUnknownRecipient(unittest.TestCase):

    def test_umsg_to_nobody_is_logged_not_silent(self):
        """ TestBBS r39: TNN checks the recipient itself, so only a unit test reaches this way """
        from cfg import log_helpers
        e, clk = engine()
        local = User(e, 'MD1AA')
        open_host(e, 'L0', 'md2gx')
        line(e, 'L0', 'USER md2bb md2gx 0 -1 0')
        local.out()
        with patch.object(log_helpers, '_THROTTLE', log_helpers.Throttle()), \
                self.assertLogs('', 'WARNING') as logs:
            line(e, 'L0', 'UMSG md2bb md1zz private words')
        self.assertEqual(local.out(), '')
        self.assertIn('UMSG from md2bb via host link', logs.output[0])
        self.assertIn('unknown recipient', logs.output[0])
        self.assertNotIn('private words', logs.output[0])


class TestFacade(unittest.TestCase):

    def test_ban_stored_in_the_settings(self):
        from cli.LocalConverse import LocalConverse
        store = {'v': normalize_converse_cfg({})}

        def put(value):
            store['v'] = normalize_converse_cfg(value)
        with patch('cfg.popt_config.POPT_CFG.get_converse_cfg', side_effect=lambda: normalize_converse_cfg(store['v'])), \
                patch('cfg.popt_config.POPT_CFG.set_converse_cfg', side_effect=put), \
                patch('cfg.popt_config.POPT_CFG.request_save', return_value=True):
            lc = LocalConverse(None, hostname='md1gx')
            self.assertTrue(lc.ban_set('host', 'md3gx', 'test', 0)[0])
            self.assertEqual([(b['kind'], b['value']) for b in store['v']['guard']['bans']], [('host', 'md3gx')])
            self.assertEqual(lc.guard_state()['bans'][0]['reason'], 'test')
            lc.reload_cfg()
            self.assertIsNotNone(lc.engine.guard.banned('host', 'md3gx', 0))
            self.assertTrue(lc.ban_set('host', 'md3gx', on=False)[0])
            self.assertEqual(store['v']['guard']['bans'], [])
            lc.shutdown()


if __name__ == '__main__':
    unittest.main()
