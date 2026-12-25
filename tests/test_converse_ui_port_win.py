"""
R64: converse.* for the converse window (converse/converse_ui_port.py, SECURITY>GUI-2-16): win_state / win_view
(operator without addresses), trace (subscribed with the first read, emptied on trace_off and when idle), the
commands with their limits, audits without texts, console never for a network client. Addresses RFC 5737.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import json
import unittest
from types import SimpleNamespace
from unittest import mock

import converse.converse_ui_port as CP
from core.ui_port.commands import COMMANDS, CommandRefused, check
from core.ui_port.jobs import JobFailed
from core.ui_port.plain import plain
from core.ui_port.queries import QUERIES

from tests import test_converse_links as tl

ADDR = '192.0.2.7'
NET = '198.51.100.0/24'


def _cmd(core, what, /, **args):
    return COMMANDS[what].fnc(core, **args)


class FakeEngine:
    def __init__(self):
        self.subs = []

    def trace_subscribe(self, cb):
        self.subs.append(cb)

    def trace_unsubscribe(self, cb):
        self.subs.remove(cb)

    def snapshot(self):
        return {'links': [{'id': SimpleNamespace(uid='u-1', ip=ADDR), 'host': 'md2nod'}], 'users': []}

    @staticmethod
    def _clock():
        return 100.0


class FakeConv:
    def __init__(self):
        self.engine = FakeEngine()
        self.calls = []

    def link_rows(self):
        return [{'name': 'md2nod', 'host': ADDR, 'addr': ADDR, 'tcp_port': 10093, 'state': 'up',
                 'reason': f'connect to {ADDR}:10093 failed at 12:30:45'}]

    def host_status(self):
        return {'links': 1}

    def conditions(self):
        return []

    def link_history(self, name):
        return []

    def guard_state(self):
        bans = [{'kind': 'host', 'value': NET, 'reason': 'r'}, {'kind': 'call', 'value': 'md3abc'}]
        return {'cfg': {'bans': list(bans), 'filters': []}, 'bans': bans, 'counts': {}, 'hits': {}, 'drops': []}

    def roles(self):
        return {'admins': [], 'chanops': []}

    def console_call(self):
        return 'MD1SY'

    def __getattr__(self, name):
        def fnc(*args, **kw):
            self.calls.append((name, args, kw))
            return True, 'done'
        return fnc


class _Base(unittest.TestCase):
    def setUp(self):
        self.conv = FakeConv()
        self.core = SimpleNamespace(get_loConverse=lambda: self.conv)
        self.sec = mock.Mock()
        p = mock.patch('core.security.get_security', return_value=self.sec)
        p.start()
        self.addCleanup(p.stop)


class TestRegistered(unittest.TestCase):
    def test_roles_and_local_only(self):
        want = {'converse.win_state': 'admin', 'converse.win_view': 'operator', 'converse.trace': 'admin',
                'converse.trace_off': 'admin', 'converse.link_ping': 'operator', 'converse.link_reconnect': 'admin',
                'converse.link_disconnect': 'admin', 'converse.links_restart': 'admin', 'converse.console': 'admin',
                'converse.kick': 'admin', 'converse.roles_set': 'admin', 'converse.admin_needs_sys': 'admin',
                'converse.guard_set': 'admin', 'converse.ban_set': 'admin'}
        for name, role in want.items():
            entry = QUERIES.get(name) or COMMANDS.get(name)
            self.assertEqual((entry.role, entry.local_only), (role, True), name)

    def test_console_never_for_a_network_client(self):
        for role in ('viewer', 'operator', 'admin'):
            with self.assertRaises(CommandRefused, msg=role):
                check('net', role, 'converse.console', {'line': 'help'})
        check('local', 'admin', 'converse.console', {'line': 'help'})       # counter check: locally it passes


class TestState(_Base):
    def test_admin_sees_all_operator_no_addresses(self):
        full = json.dumps(plain(QUERIES['converse.win_state'].fnc(self.core)))
        view = json.dumps(plain(QUERIES['converse.win_view'].fnc(self.core)))
        self.assertIn(ADDR, full)
        self.assertIn(NET, full)
        self.assertNotIn(ADDR, view)
        self.assertNotIn(NET, view)
        self.assertIn('md3abc', view)               # a call ban stays readable
        self.assertIn('md2nod', view)               # host names of the converse are no addresses

    def test_link_id_is_the_uid(self):
        pic = QUERIES['converse.win_state'].fnc(self.core)
        self.assertEqual(pic['snapshot']['links'][0]['id'], 'u-1')

    def test_no_converse(self):
        self.conv = None
        self.assertIsNone(QUERIES['converse.win_state'].fnc(self.core))
        self.assertIsNone(QUERIES['converse.win_view'].fnc(self.core))
        with self.assertRaises(JobFailed):
            _cmd(self.core, 'converse.links_restart')


class TestStatePlainReal(tl.TestSysopInterface):
    """ the real LocalConverse with a host link up: the picture is plain data (no live object) """
    def test_plain(self):
        self.connect()
        self.tick()
        pic = CP.collect(self.A.lc)
        self.assertTrue(pic['rows'])
        json.dumps(plain(pic))
        json.dumps(plain(CP.redact(pic)))


class TestTrace(_Base):
    def test_subscribe_on_read_off_and_idle_empty(self):
        tr = CP.trace_of(self.core)
        self.assertEqual(self.conv.engine.subs, [])
        QUERIES['converse.trace'].fnc(self.core, since=0)
        self.assertEqual(self.conv.engine.subs, [tr.add])
        tr.add(1.0, 'rx', 'md2nod', 'hello')
        got = QUERIES['converse.trace'].fnc(self.core, since=0)
        self.assertEqual([e['line'] for e in got['entries']], ['hello'])
        _cmd(self.core, 'converse.trace_off')
        self.assertEqual(self.conv.engine.subs, [])
        self.assertEqual(tr.ring.read(0)['entries'], [])
        # idle: no read for TRACE_IDLE_S
        tr.read(self.conv.engine, 0, now=1000.0)
        tr.add(2.0, 'tx', 'md2nod', 'again')
        tr.idle_check(now=1000.0 + CP.TRACE_IDLE_S - 1)
        self.assertEqual(len(self.conv.engine.subs), 1)
        tr.idle_check(now=1000.0 + CP.TRACE_IDLE_S + 1)
        self.assertEqual(self.conv.engine.subs, [])
        self.assertEqual(tr.ring.read(0)['entries'], [])

    def test_converse_gone(self):
        QUERIES['converse.trace'].fnc(self.core, since=0)
        old = self.conv.engine
        self.conv = None
        QUERIES['converse.trace'].fnc(self.core, since=0)
        self.assertEqual(old.subs, [])


class TestTraceWatch(unittest.TestCase):
    """ KANN 1 (SECURITY>GUI-2-17): a subscription never stays without its idle watch """

    def test_watch_with_every_subscribe(self):
        started = []
        tr = CP._Trace(lambda t: started.append(object()) or started[-1])
        engine = FakeEngine()
        tr.read(engine, 0, now=1.0)
        self.assertEqual(len(started), 1)
        tr.read(engine, 0, now=2.0)
        self.assertEqual(len(started), 1)                   # one watch per subscription
        self.assertFalse(tr.watch_ends())                   # subscribed: the watch stays
        tr.off()
        self.assertTrue(tr.watch_ends())                    # the watch decides to end ...
        self.assertIsNone(tr.watch)
        tr.read(engine, 0, now=3.0)                         # ... and the next subscribe has a new one
        self.assertEqual(len(started), 2)
        self.assertIs(tr.watch, started[-1])

    def test_counter_check_old_order(self):
        """ the old way (watch checked outside the lock, before the subscribe) left the subscription alone:
            here the watch ends between the check and the subscribe - with the new read it gets a watch """
        started = []
        tr = CP._Trace(lambda t: started.append(1) or 1)
        engine = FakeEngine()
        tr.read(engine, 0, now=1.0)
        tr.off()
        tr.watch_ends()
        tr.read(engine, 0, now=2.0)
        self.assertEqual((len(engine.subs), tr.watch is not None), (1, True))


class TestMaskAddresses(_Base):
    """ KANN 2: addresses in free texts (reason, error) masked for operator """

    def test_reason_masked_for_operator(self):
        view = QUERIES['converse.win_view'].fnc(self.core)
        reason = view['rows'][0]['reason']
        self.assertNotIn(ADDR, reason)
        self.assertIn('host-', reason)
        self.assertIn('12:30:45', reason)                   # a time of day stays
        full = QUERIES['converse.win_state'].fnc(self.core)
        self.assertIn(ADDR, full['rows'][0]['reason'])      # admin sees it

    def test_forms(self):
        for text in (f'{ADDR}:10093 down', NET, '[2001:db8::1]:10093 refused', '2001:db8::5 down'):
            self.assertNotRegex(CP.mask_addresses(text), r'192\.0\.2|198\.51|2001:db8', text)
        for text in ('time 12:30:45', 'v1.2.3', 'no route', 'port 10093'):
            self.assertEqual(CP.mask_addresses(text), text)


class TestCommands(_Base):
    def last(self):
        return self.conv.calls[-1]

    def test_who_from_the_core(self):
        self.assertEqual(_cmd(self.core, 'converse.kick', call='MD3ABC', reason='a\r\nb\x1b'), {'ok': True, 'text': 'done'})
        self.assertEqual(self.last(), ('kick_user', ('MD3ABC', 'ab'), {'who': 'MD1SY'}))

    def test_console_limits(self):
        with self.assertRaises(JobFailed):
            _cmd(self.core, 'converse.console', line='x' * (CP.CONSOLE_MAX + 1))
        with self.assertRaises(JobFailed):
            _cmd(self.core, 'converse.console', line='topic 1 a\rb')
        _cmd(self.core, 'converse.console', line='topic 1\tok')
        self.assertEqual(self.last(), ('console', ('MD1SY', 'topic 1\tok'), {}))
        self.sec.audit.assert_not_called()

    def test_roles_limits(self):
        with self.assertRaises(JobFailed):
            _cmd(self.core, 'converse.roles_set', admins=['MD3ABC'] * (CP.LIST_MAX + 1), chanops=None)
        with self.assertRaises(JobFailed):
            _cmd(self.core, 'converse.roles_set', admins=['MD3ABCDEFG'], chanops=None)
        with self.assertRaises(JobFailed):
            _cmd(self.core, 'converse.roles_set', admins=None, chanops=[{'call': 'MD3ABC', 'channel': '1'}])
        _cmd(self.core, 'converse.roles_set', admins=['MD3ABC'], chanops=[{'call': 'MD4ABC', 'channel': 2}])
        self.assertEqual(self.last()[1], (['MD3ABC'], [{'call': 'MD4ABC', 'channel': 2}]))

    def test_guard_ranges(self):
        from cfg.converse_cfg import GUARD_RANGES
        low, high = GUARD_RANGES['rate_window']
        for bad in (high + 1, low - 1, True, '5'):
            with self.assertRaises(JobFailed, msg=bad):
                _cmd(self.core, 'converse.guard_set', rates={'rate_window': bad}, filters=None)
        with self.assertRaises(JobFailed):
            _cmd(self.core, 'converse.guard_set', rates={'nope': 1}, filters=None)
        with self.assertRaises(JobFailed):
            _cmd(self.core, 'converse.guard_set', rates=None, filters=[{'kind': 'word', 'value': 'x' * 201}])
        _cmd(self.core, 'converse.guard_set', rates={'rate_window': high}, filters=[{'kind': 'word', 'value': 'secret'}])
        detail = self.sec.audit.call_args
        self.assertEqual(detail.args[:2], ('converse', 'guard_set'))
        self.assertNotIn('secret', repr(detail))            # no filter texts in the audit

    def test_ban_limits(self):
        with self.assertRaises(CommandRefused):
            from core.ui_port.commands import check as chk
            chk('local', 'admin', 'converse.ban_set', {'kind': 'ip', 'value': ADDR})
        with self.assertRaises(JobFailed):
            _cmd(self.core, 'converse.ban_set', kind='host', value=NET, reason='', minutes=CP.BAN_MINUTES_MAX + 1, on=True)
        with self.assertRaises(JobFailed):
            _cmd(self.core, 'converse.ban_set', kind='host', value='x' * 65, reason='', minutes=0, on=True)
        _cmd(self.core, 'converse.ban_set', kind='host', value=NET, reason='a\rb', minutes=5, on=True)
        self.assertEqual(self.last(), ('ban_set', ('host', NET, 'ab', 5, True), {'who': 'MD1SY'}))

    def test_link_actions_audited_without_texts(self):
        _cmd(self.core, 'converse.link_disconnect', name='md2nod')
        self.assertEqual(self.sec.audit.call_args.args[:2], ('converse', 'link_disconnect'))
        self.assertEqual(self.sec.audit.call_args.kwargs['result'], 'ok')
        _cmd(self.core, 'converse.link_ping', name='md2nod')
        self.assertEqual(self.sec.audit.call_count, 1)      # ping changes nothing


class TestBanAuditPrintable(unittest.TestCase):
    """ SECURITY>GUI-2-16 SOLL 2: the reason of /ban reaches the audit without control characters """
    def test_control_chars(self):
        from cli.LocalConverse import LocalConverse
        sec = mock.Mock()
        with mock.patch('core.security.get_security', return_value=sec):
            LocalConverse._ban_audit('conv_ban', 'MD1SY', kind='host', value='md3gx', reason='a\r\nb\x1bc' + 'x' * 99)
        reason = sec.audit.call_args.kwargs['reason']
        self.assertTrue(reason.isprintable())
        self.assertEqual(reason[:3], 'abc')
        self.assertEqual(len(reason), 80)


if __name__ == '__main__':
    unittest.main()
