"""
SECURITY>CORE-173 (setter inventory, CORE-172 MUSS 2): the commands of the former KNOWN_GAPS from a network admin.
STEP_UP_IF: a step-up 'switch' only when the call opens (a mail login on, a password set, a ban lifted, looser
converse limits, a converse admin added, a call onto rx_allow_calls ...); narrowing asks nothing. STEP_UP: each
call (MCast addresses, the own call guard, the converse console, a private release, the rights levels, UDB sync).
REMOTE_SYSTEM: the raw TNC terminal (attach, send), the audit keeps no bytes. A predicate that raises asks
'always' (fail-closed). Not locked; local: unchanged. Calls MD<n>xxx; nothing is written.
"""
import cli  # noqa: F401  (import order)
import copy
import unittest
from types import SimpleNamespace
from unittest import mock

import core.ui_port  # noqa: F401  (registers everything)
from cfg.converse_cfg import getNew_converse_cfg
from core.ui_port import commands as cmds
from core.ui_port import net_admin as na
from core.ui_port.commands import COMMANDS

REC = SimpleNamespace(account='MD5ADM')


def setUpModule():
    from core.ui_port import areas
    areas.load()


def stored_converse():
    conv = getNew_converse_cfg()
    conv['guard'].update(rate_host=150, rate_user=40, rate_channel=100, rate_window=10,
                         filters=[{'kind': 'word', 'value': 'spam', 'dir': 'all', 'action': 'drop', 'on': True}])
    conv['admins'] = ['MD2ADM']
    conv['chanops'] = [{'call': 'MD2OPS', 'channel': 5}]
    return conv


class Base(unittest.TestCase):
    def setUp(self):
        stored = {'converse': stored_converse()}
        p = mock.patch.object(na, '_stored', lambda area: copy.deepcopy(stored.get(area, {})))
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.object(na, 'remote_system_on', return_value=False)
        p.start()
        self.addCleanup(p.stop)

    def need(self, name, **args):
        entry = COMMANDS[name]
        full = dict(args)
        for key, spec in (entry.args or {}).items():
            if isinstance(spec, tuple) and key not in full:
                full[key] = spec[1]
        return na.refusal(entry, 'net', 'admin', full, REC), na.step_up_need(entry, full, REC)


class StepUpIf(Base):
    OPENING = (
        ('bbs.mailsrv_set_access', dict(call='MD2USR', on=True)),
        ('bbs.mailsrv_set_pw', dict(call='MD2USR', password='x1y2z3')),
        ('chan.priv_login', dict(ch_id=1, sys_pw='abc', attempts=3, fill=10, login_cmd='SYS')),
        ('converse.admin_needs_sys', dict(on=False)),
        ('converse.ban_set', dict(kind='call', value='md2bad', on=False)),
        ('converse.guard_set', dict(rates={'rate_user': 80})),
        ('converse.guard_set', dict(rates={'rate_host': 0})),
        ('converse.guard_set', dict(rates={'rate_window': 5})),
        ('converse.guard_set', dict(filters=[])),
        ('converse.roles_set', dict(admins=['MD2ADM', 'MD2NEW'])),
        ('converse.roles_set', dict(chanops=[{'call': 'MD2OPS', 'channel': 6}])),
        ('ft.answer_remember', dict(ask_id=1, choice='always')),
        ('ft.remember_call', dict(call='MD2USR', allow=True)),
        ('udbsync.get_enabled_set', dict(on=True)),
    )
    CLOSING = (
        ('bbs.mailsrv_set_access', dict(call='MD2USR', on=False)),
        ('bbs.mailsrv_set_pw', dict(call='MD2USR', password='')),
        ('chan.priv_login', dict(ch_id=1, sys_pw='', attempts=3, fill=10, login_cmd='SYS')),
        ('converse.admin_needs_sys', dict(on=True)),
        ('converse.ban_set', dict(kind='call', value='md2bad', on=True)),
        ('converse.guard_set', dict(rates={'rate_user': 20, 'rate_window': 20})),
        ('converse.guard_set', dict(filters=[{'kind': 'word', 'value': 'spam', 'dir': 'all', 'action': 'drop',
                                              'on': True}, {'kind': 'word', 'value': 'more', 'dir': 'all',
                                                            'action': 'drop', 'on': True}])),
        ('converse.guard_set', {}),
        ('converse.roles_set', dict(admins=[], chanops=[])),
        ('ft.answer_remember', dict(ask_id=1, choice='never')),
        ('ft.remember_call', dict(call='MD2USR', allow=False)),
        ('udbsync.get_enabled_set', dict(on=False)),
    )

    def test_opening_asks_switch(self):
        for name, args in self.OPENING:
            with self.subTest(name, args=args):
                self.assertEqual(self.need(name, **args), ('', 'switch'))      # not locked

    def test_closing_asks_nothing(self):
        for name, args in self.CLOSING:
            with self.subTest(name, args=args):
                self.assertEqual(self.need(name, **args), ('', ''))

    def test_every_predicate_named_is_a_command(self):
        for name in na.STEP_UP_IF:
            with self.subTest(name):
                self.assertIn(name, COMMANDS)
                self.assertNotIn(name, na.STEP_UP)
                self.assertNotIn(name, na.KNOWN_GAPS)

    def test_predicate_error_is_always(self):
        with mock.patch.object(na, '_stored', side_effect=RuntimeError('read')):
            self.assertEqual(self.need('converse.guard_set', rates={'rate_user': 20})[1], 'always')
        with mock.patch.dict(na.STEP_UP_IF, {'udbsync.get_enabled_set': lambda a: 1 / 0}):
            self.assertEqual(self.need('udbsync.get_enabled_set', on=False)[1], 'always')


class StepUp(Base):
    NAMES = ('mcast.add_member', 'mcast.fetch', 'security.own_call_known', 'converse.console', 'ft.private_release',
             'udbsync.apply', 'udbsync.partner_set')

    def test_each_call(self):
        for name in self.NAMES:
            with self.subTest(name):
                self.assertIn(name, na.STEP_UP)
                self.assertEqual(na.step_up_need(COMMANDS[name], {}, REC), 'switch')
                self.assertNotIn(name, na.KNOWN_GAPS)

    def test_console_line_never_in_the_audit(self):
        self.assertEqual(cmds._audit_args('converse.console', {'line': 'unban md2bad pw secret'}),
                         {'line': na_redacted()})


def na_redacted():
    from core.ui_port import leaks
    return leaks.REDACTED


class RightsLevels(Base):
    """ RECHTE>CORE-14: level_rename / level_clear ask only when a level grants more (rights_manager, fail-closed);
    a core without the functions asks each time """
    def test_predicates(self):
        from UserDB import rights_manager
        for name, fnc, args in (('rights.level_rename', 'level_grants_more', dict(old='a', new='b')),
                                ('rights.level_clear', 'level_clear_grants_more', dict(level='a'))):
            for more, want in ((True, 'switch'), (False, '')):
                with self.subTest(name, more=more), mock.patch.object(rights_manager, fnc, create=True,
                                                                      return_value=more):
                    self.assertEqual(self.need(name, **args), ('', want))
            with self.subTest(name, missing=True):
                saved = getattr(rights_manager, fnc, None)
                if saved is not None:
                    delattr(rights_manager, fnc)
                try:
                    self.assertEqual(self.need(name, **args), ('', 'switch'))
                finally:
                    if saved is not None:
                        setattr(rights_manager, fnc, saved)
            with self.subTest(name, raises=True), mock.patch.object(rights_manager, fnc, create=True,
                                                                    side_effect=RuntimeError('x')):
                self.assertEqual(self.need(name, **args)[1], 'always')


class TncTerm(Base):
    def test_remote_system_and_switch(self):
        for name, args in (('tncterm.attach', dict(port_id=1, token='t')), ('tncterm.send', dict(token='t', data='x'))):
            with self.subTest(name):
                self.assertIn(name, na.REMOTE_SYSTEM)
                self.assertEqual(self.need(name, **args)[0], na.REMOTE_SYSTEM_TEXT)
                with mock.patch.object(na, 'remote_system_on', return_value=True):
                    self.assertEqual(self.need(name, **args), ('', 'switch'))

    def test_send_audit_keeps_no_bytes(self):
        out = cmds._audit_args('tncterm.send', {'token': 't', 'data': 'ATZ secret'})
        self.assertNotIn('ATZ', str(out))

    def test_local_unchanged(self):
        self.assertEqual(na.refusal(COMMANDS['tncterm.send'], 'local', 'admin', {'token': 't', 'data': 'x'}, REC), '')


class Gaps(unittest.TestCase):
    def test_no_gap_left(self):
        self.assertEqual(set(na.KNOWN_GAPS), set())     # R81: axip_unlock in STEP_UP (KOORDINATION>CORE-232)
        self.assertIn('routing.axip_unlock', na.STEP_UP)


if __name__ == '__main__':
    unittest.main()
