"""
PRIO 90 mail footer: independent tests of DEV-Testwache, written only from the spec
(doc/protokolle/bbs_mail_fusszeile.md, test order 9.2) and the test interface
(doc/protokolle/bbs_mail_fusszeile_testschnittstelle.md), before the code exists (R64, DEV-BBS).
Every part skips (skipUnless) as long as its module or function is missing.
Calls MD<n>xxx, addresses RFC 5737 only, ports from 10093.
"""
import importlib
import re
import unittest

from cfg_tmpdir import TmpDataDirMixin
from log_assert import assert_no_logs


def _get(module, name=None):
    try:
        mod = importlib.import_module(module)
    except ImportError:
        return None
    return mod if name is None else getattr(mod, name, None)


FOOTER = _get('bbs.bbs_mail_footer')
CFGMOD = _get('cfg.pms_footer_cfg')
HINTMOD = _get('UserDB.userdb_mail_hint')
HAS_FOOTER = all(_get('bbs.bbs_mail_footer', n) for n in ('add_footer', 'strip_footer', 'parse_footer',
                                                           'check_extra'))
HAS_CFG = bool(CFGMOD and getattr(CFGMOD, 'default_config', None) and getattr(CFGMOD, 'normalize', None))
HAS_HINT = bool(HINTMOD and getattr(HINTMOD, 'store_mail_hint', None))
WHY = 'mail footer not built yet (PRIO 90, R64 DEV-BBS)'

VER = '2.127.80'
SEP = '-' * 40
HUMAN = '** This message is generated with PoPT '
DEFAULTS = {'on': True, 'full_version': True, 'machine': True, 'bl': True, 'auto': True, 'extra': ''}
CR = '\r'


def cfg(**over):
    c = dict(DEFAULTS)
    c.update(over)
    return c


def add(body, kind='user', typ='P', ver=VER, cs=4, feats='7N', auto_flag=False, **over):
    """ add_footer with the defaults; keyword arguments other than these are config fields (6.1) """
    return FOOTER.add_footer(body, cfg=cfg(**over), ver=ver, cs=cs, feats=feats, auto=auto_flag, kind=kind,
                             typ=typ)


def block_lines(text):
    """ the lines from the separator on (the last block) """
    lines = text.split(CR)
    i = len(lines) - 1 - lines[::-1].index(SEP)
    return [ln for ln in lines[i:] if ln != '']


def machine_line(sw='2.127.80', cs=4, f='7N', a=False):
    return f'PoPT: v=1 sw={sw} cs={cs}' + (f' f={f}' if f else '') + (' a=1' if a else '')


def footer_text(sw='2.127.80', cs=4, f='7N', a=False, extra=''):
    return CR.join([SEP, HUMAN + sw, machine_line(sw, cs, f, a)] + ([extra] if extra else [])) + CR


# ============================================================================== 2.1 / 2.2 format (T5, T7, T8)
@unittest.skipUnless(HAS_FOOTER, WHY)
class FormatTest(unittest.TestCase):
    def test_t5_defaults_exact_block(self):
        self.assertEqual(add('Hello'), 'Hello' + CR + CR + footer_text())

    def test_t5_one_empty_line_before_sep(self):
        self.assertEqual(add('Hello' + CR), 'Hello' + CR + CR + footer_text())
        # counter: a body ending with an empty line gets no second one
        self.assertEqual(add('Hello' + CR + CR), 'Hello' + CR + CR + footer_text())

    def test_t5_lines_ascii_short_same_sw_key_order(self):
        out = add('Text', extra='QRV 70cm, sysop MD1BBS', kind='auto')
        lines = block_lines(out)
        for line in lines:
            self.assertLessEqual(len(line), 79, line)
            self.assertTrue(all(0x20 <= ord(ch) <= 0x7E for ch in line), repr(line))
        self.assertEqual(lines[0], SEP)
        self.assertTrue(lines[1].startswith(HUMAN))
        sw_human = lines[1][len(HUMAN):]
        keys = [kv.split('=')[0] for kv in lines[2][len('PoPT: '):].split(' ')]
        self.assertEqual(keys, ['v', 'sw', 'cs', 'f', 'a'])
        self.assertIn(f'sw={sw_human} ', lines[2])
        self.assertEqual(lines[3], 'QRV 70cm, sysop MD1BBS')
        self.assertLessEqual(len(out.encode('ascii')) - len('Text'), 300)

    def test_t5_cs_is_the_given_digit(self):
        for cs in (0, 1, 3, 4, 5, 6):
            with self.subTest(cs=cs):
                self.assertIn(f' cs={cs}', add('x', cs=cs))

    def test_t7_full_version_on_and_off(self):
        self.assertEqual(block_lines(add('x'))[1], HUMAN + VER)
        self.assertIn(' sw=2.127.80 ', add('x'))
        out = add('x', full_version=False)
        self.assertEqual(block_lines(out)[1], HUMAN + '2.127')
        self.assertIn('PoPT: v=1 sw=2.127 cs=4', out)
        self.assertNotIn('2.127.80', out)

    def test_t8_only_7_and_n_sorted(self):
        out = add('x', feats='NDP7X')                 # PRP and DIDADIT built: never P, never D
        self.assertIn(' f=7N', out)
        self.assertNotRegex(block_lines(out)[2], r'f=\S*[PDX]')
        self.assertIn(' f=7', add('x', feats='7'))
        self.assertNotIn(' f=', add('x', feats=''))   # left out when empty

    def test_a1_for_auto_only(self):
        self.assertTrue(block_lines(add('x', kind='auto'))[2].endswith(' a=1'))
        self.assertTrue(block_lines(add('x', kind='user', auto_flag=True))[2].endswith(' a=1'))
        self.assertNotIn('a=1', add('x', kind='user'))


# ============================================================================== 2.1 no mix-up (T6)
@unittest.skipUnless(HAS_FOOTER, WHY)
class NoMixUpTest(unittest.TestCase):
    def test_t6_no_sid_no_ident_no_header_lines(self):
        from bbs.bbs_fwd_pw import split_sid_line
        from cli.cliStationIdent import get_station_id_obj
        out = add('x', kind='auto', extra='QRV 70cm, sysop MD1BBS')
        for line in block_lines(out):
            with self.subTest(line=line):
                self.assertIsNone(split_sid_line(line))
                self.assertIsNone(get_station_id_obj(line))
                self.assertFalse(line.startswith(('R:', '***', '/')))
                self.assertNotIn(line.strip(), ('--', '-- '))
                self.assertFalse(line.startswith('[') and line.endswith('$]'))
                self.assertFalse(line.startswith('{') or line.endswith('}'))

    def test_t6_counter_a_real_sid_is_found(self):
        from bbs.bbs_fwd_pw import split_sid_line
        self.assertIsNotNone(split_sid_line('[PoPTBOX-2.127.80-BFHM$]'))


# ============================================================================== 3.3 idempotent, strip (T3)
@unittest.skipUnless(HAS_FOOTER, WHY)
class IdempotentTest(unittest.TestCase):
    def test_t3_twice_is_once(self):
        once = add('Hello')
        self.assertEqual(add(once), once)
        self.assertEqual(once.count(SEP), 1)

    def test_t3_other_sw_at_the_end_replaced(self):
        old = 'Hello' + CR + CR + footer_text(sw='2.126.1')
        out = add(old)
        self.assertEqual(out, 'Hello' + CR + CR + footer_text())

    def test_t3_counter_machine_line_in_the_middle_stays(self):
        body = 'Look' + CR + machine_line(sw='9.9.9') + CR + 'more text'
        out = add(body)
        self.assertTrue(out.startswith(body))
        self.assertEqual(out.count('PoPT: v=1'), 2)

    def test_strip_footer(self):
        self.assertEqual(FOOTER.strip_footer(add('Hello')).rstrip(CR), 'Hello')
        body = ('Look' + CR + SEP + CR + HUMAN + '9.9.9' + CR + machine_line('9.9.9') + CR + 'and more' + CR +
                'text after it.')
        self.assertEqual(FOOTER.strip_footer(body), body)      # a block in the middle is no footer


# ============================================================================== 3.3 quote (T4)
@unittest.skipUnless(HAS_FOOTER, WHY)
class QuoteTest(unittest.TestCase):
    def quote(self, body, cut_old=True):
        from gui.msgcenter.compose_model import reply_quote
        return reply_quote(body, 'MD3ABC', cut_old=cut_old)

    def test_t4_no_block_in_the_quote(self):
        for body in ('Hello, the files are on the box now.',
                     'Hello, the files are on the box now.' + CR + '-- ' + CR + '73 de MD3ABC'):
            with self.subTest(signature='-- ' in body):
                q = self.quote(add(body))
                self.assertIn('Hello, the files are on the box now.', q)
                self.assertNotIn(SEP, q)
                self.assertNotIn('This message is generated with PoPT', q)
                self.assertNotIn('PoPT: v=1', q)

    def test_t4_quoted_blocks_go_also_with_cut_old_off(self):
        old = CR.join('> ' + ln for ln in ['Old text', '', SEP, HUMAN + VER, machine_line()])
        q = self.quote(add('New text' + CR + old), cut_old=False)
        self.assertIn('Old text', q)                     # counter: a quoted normal line stays
        self.assertNotIn(SEP, q)
        self.assertNotIn('generated with PoPT', q)
        self.assertNotIn('PoPT: v=1', q)


# ============================================================================== 3.4 reading (T11)
@unittest.skipUnless(HAS_FOOTER, WHY)
class ParseTest(unittest.TestCase):
    def body(self, machine=None, human_sw=VER, tail='', head='Text' + CR + CR):
        return head + CR.join([SEP, HUMAN + human_sw, machine if machine is not None else machine_line()]) + CR + tail

    def test_t11_last_block_read(self):
        got = FOOTER.parse_footer(add('x', kind='auto'))
        self.assertEqual([str(got[k]) for k in ('v', 'sw', 'cs', 'f', 'a')], ['1', VER, '4', '7N', '1'])

    def test_t11_empty_lines_at_the_end_allowed(self):
        self.assertIsNotNone(FOOTER.parse_footer(self.body(tail=CR + CR)))

    def test_t11_extra_line_allowed(self):
        self.assertIsNotNone(FOOTER.parse_footer(self.body(tail='QRV 70cm' + CR)))

    def test_t11_one_line_after_the_block_only_as_valid_extra(self):
        """ KOORDINATION (spec question R63): one line after the machine line counts as extra only if it passes
            check_extra; else the block is in the middle and nothing is read """
        block = CR.join([SEP, HUMAN + '9.9.9', machine_line('9.9.9')]) + CR
        for tail in ('and more text after it.', '*** more', 'R: 251225/1200z @:MD2BBS', '-- '):
            with self.subTest(tail=tail):
                self.assertEqual(FOOTER.check_extra(tail) == '', tail != 'and more text after it.')
        # a line that is no valid extra: block in the middle
        for tail in ('*** more', 'R: 251225/1200z @:MD2BBS', '[x] text'):
            with self.subTest(tail=tail):
                body = 'Look at this:' + CR + block + tail
                self.assertIsNone(FOOTER.parse_footer(body))
                self.assertEqual(FOOTER.strip_footer(body), body)
        # a valid extra: read, and strip_footer removes it with the block
        body = 'Look at this:' + CR + CR + block + 'QRV 70cm, sysop MD1BBS' + CR
        self.assertEqual(str(FOOTER.parse_footer(body)['sw']), '9.9.9')
        self.assertNotIn('QRV 70cm', FOOTER.strip_footer(body))

    def test_t11_unknown_key_skipped(self):
        got = FOOTER.parse_footer(self.body(machine='PoPT: v=1 sw=2.127.80 cs=4 x=1 f=7N'))
        self.assertIsNotNone(got)
        self.assertNotIn('x', got)
        self.assertEqual(str(got['sw']), VER)

    def test_t11_higher_v_read_as_far_as_known(self):
        got = FOOTER.parse_footer(self.body(machine='PoPT: v=2 sw=2.127.80 cs=4 z=9'))
        self.assertIsNotNone(got)
        self.assertEqual(str(got['sw']), VER)

    def test_t11_invalid_field_only_that_field(self):
        got = FOOTER.parse_footer(self.body(machine='PoPT: v=1 sw=2.127.80 cs=4 f=7N a=x'))
        self.assertIsNotNone(got)
        self.assertNotIn('a', got)

    def test_t11_nothing_read(self):
        long_line = 'PoPT: v=1 sw=2.127.80 cs=4 f=' + 'N' * 60
        cases = {
            # spec 9.1 (KOORDINATION R63): two lines after the block
            'middle': 'Look' + CR + CR.join([SEP, HUMAN + '9.9.9', machine_line('9.9.9')]) + CR + 'more' + CR + 'text.',
            'quoted': 'Text' + CR + CR.join('> ' + ln for ln in [SEP, HUMAN + VER, machine_line()]) + CR,
            'no machine': 'Text' + CR + CR + SEP + CR + HUMAN + VER + CR,
            'line > 79': self.body(machine=long_line),
            'key twice': self.body(machine='PoPT: v=1 sw=2.127.80 cs=4 cs=3'),
            'v missing': self.body(machine='PoPT: sw=2.127.80 cs=4'),
            'cs missing': self.body(machine='PoPT: v=1 sw=2.127.80'),
            'different sw': self.body(human_sw='2.127.79'),
            'control character': self.body(machine='PoPT: v=1 sw=2.127.80 cs=4\x07'),
            'blank in a value': self.body(machine='PoPT: v=1 sw=2.127 .80 cs=4'),
            'sw too long': self.body(machine='PoPT: v=1 sw=' + '1.' * 10 + '1 cs=4', human_sw='1.' * 10 + '1'),
            'two more lines': self.body(tail='one' + CR + 'two' + CR),
        }
        for name, body in cases.items():
            with self.subTest(name):
                self.assertIsNone(FOOTER.parse_footer(body))
        self.assertIsNotNone(FOOTER.parse_footer(self.body()))      # the counter: the plain form is read


# ============================================================================== 6.1 switches (T17)
@unittest.skipUnless(HAS_FOOTER, WHY)
class SwitchTest(unittest.TestCase):
    def test_t17_on_off(self):
        self.assertEqual(add('Hello', on=False), 'Hello')

    def test_t17_machine_off_two_lines(self):
        lines = block_lines(add('Hello', machine=False))
        self.assertEqual(lines, [SEP, HUMAN + VER])

    def test_t17_bl_and_auto_only_their_kind(self):
        self.assertEqual(add('x', typ='B', bl=False), 'x')
        self.assertIn(SEP, add('x', typ='P', bl=False))
        self.assertIn(SEP, add('x', typ='B'))
        self.assertEqual(add('x', kind='auto', auto=False), 'x')
        self.assertIn(SEP, add('x', kind='user', auto=False))


# ============================================================================== 6.4 extra (T18)
@unittest.skipUnless(HAS_FOOTER, WHY)
class ExtraTest(unittest.TestCase):
    BAD = ['[x', '{x', 'R: x', 'PoPT: v=9', '** x', '*** x', '-- x', '/x', '. x', '# x', 'a $] b', 'a {b} c',
           'x go_7+. y', 'x stop_7+. y', 'x /ex y', 'x *** y', '- - - -', ' x', 'x ', 'x' * 80, 'a\x07b',
           'r: lower', 'popt: v=9', 'X GO_7+. y', 'line' + CR + 'two', '-----']

    def test_t18_each_rule(self):
        for text in self.BAD:
            with self.subTest(text=text):
                self.assertEqual(FOOTER.check_extra(text), '')

    def test_t18_counter_good_text_stays(self):
        self.assertEqual(FOOTER.check_extra('73 de MD1ABC, QRV 2m'), '73 de MD1ABC, QRV 2m')
        self.assertEqual(FOOTER.check_extra('x' * 79), 'x' * 79)

    def test_t18_invalid_extra_not_in_the_block(self):
        out = add('Hello', extra='R: x')
        self.assertNotIn('R: x', out)
        self.assertEqual(block_lines(out)[-1], machine_line())

    @unittest.skipUnless(HAS_CFG, 'cfg/pms_footer_cfg.py not built yet')
    def test_t18_log_line_without_the_text(self):
        secret = 'a $] MD9SECRET'
        with self.assertLogs('PoPT', level='WARNING') as logs:
            norm = CFGMOD.normalize(cfg(extra=secret))
        self.assertEqual(norm['extra'], '')
        self.assertFalse(any('MD9SECRET' in line for line in logs.output), logs.output)


# ============================================================================== 6.5 dot-stuffing (T19)
@unittest.skipUnless(HAS_FOOTER, WHY)
class DotStuffTest(unittest.TestCase):
    def test_t19_dot_line_doubled_block_kept(self):
        from bbs.mail_server.maildrop import dot_stuff
        out = add('first' + CR + '.' + CR + 'last')
        wire = dot_stuff(out.replace(CR, '\r\n').encode('ascii'))
        lines = wire.split(b'\r\n')
        self.assertIn(b'..', lines)
        for line in block_lines(out):
            self.assertIn(line.encode('ascii'), lines)


# ============================================================================== 6.3 leak scan (T20)
@unittest.skipUnless(HAS_FOOTER, WHY)
class LeakTest(unittest.TestCase):
    def test_t20_no_config_value_in_the_block(self):
        noise = {'host': '192.0.2.17', 'ip': '198.51.100.4', 'net': '203.0.113.0/24', 'hostname': 'box.example.org',
                 'port': 10093, 'locator': 'JO62QM', 'path': '/home/sysop/popt/data', 'tz': 'Europe/Berlin',
                 'call': 'MD9LEAK', 'qth': 'Musterstadt', 'name': 'Erika'}
        out = add('Hello', **noise)
        block = CR.join(block_lines(out))
        for value in noise.values():
            with self.subTest(value=value):
                self.assertNotIn(str(value), block)
        for line in block_lines(out)[2:3]:
            self.assertRegex(line, r'^PoPT: v=1 sw=[0-9.]+ cs=[0-9]( f=[7N]+)?( a=1)?$')


# ============================================================================== 5.1 errors (T21)
@unittest.skipUnless(HAS_FOOTER, WHY)
class SenderErrorTest(unittest.TestCase):
    def test_t21_wrong_ver_no_block_and_error(self):
        for ver in ('2.127.80-dev', 'x', '', '1.2.3.4.5', '1' * 21):
            with self.subTest(ver=ver), self.assertLogs('PoPT', level='ERROR'):
                self.assertEqual(add('Hello', ver=ver), 'Hello')

    def test_t21_good_ver_no_error(self):
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            add('Hello')


@unittest.skipUnless(HAS_CFG, 'cfg/pms_footer_cfg.py not built yet')
class ConfigTest(unittest.TestCase):
    def test_defaults(self):
        self.assertEqual(CFGMOD.default_config(), DEFAULTS)

    def test_t21_broken_config_factory_values(self):
        for broken in (None, 'x', 42, [], {'on': 'maybe', 'machine': 3}):
            with self.subTest(broken=broken):
                norm = CFGMOD.normalize(broken)
                for key, value in DEFAULTS.items():
                    self.assertEqual(norm[key], value, key)

    def test_older_config_gets_new_fields(self):
        norm = CFGMOD.normalize({'on': False})
        self.assertFalse(norm['on'])
        self.assertTrue(norm['full_version'])


# ============================================================================== 3.5 store of the hint (T12)
@unittest.skipUnless(HAS_HINT, 'UserDB/userdb_mail_hint.py not built yet')
class HintStoreTest(TmpDataDirMixin, unittest.TestCase):
    HINT = {'v': 1, 'sw': VER, 'cs': 4, 'f': '7N', 'a': 0}

    def setUp(self):
        super().setUp()
        from UserDB.UserDBmain import UserDB
        self.db = UserDB()
        self.ent = self.db.get_entry('MD2BBS', add_new=True)

    def store(self, call, hint, now):
        return HINTMOD.store_mail_hint(self.db, call, hint, now)

    def test_t12_existing_entry_gets_the_hint(self):
        self.assertTrue(self.store('MD2BBS', self.HINT, 1000.0))
        got = getattr(self.ent, 'mail_hint')
        self.assertEqual((str(got['sw']), got['src']), (VER, 'mail'))
        self.assertEqual(got['ts'], 1000.0)

    def test_t12_last_value_wins_after_the_hour(self):
        self.store('MD2BBS', self.HINT, 1000.0)
        self.store('MD2BBS', dict(self.HINT, sw='2.127.81'), 1000.0 + 3601)
        self.assertEqual(str(self.ent.mail_hint['sw']), '2.127.81')

    def test_t12_second_within_the_hour_dropped(self):
        self.store('MD2BBS', self.HINT, 1000.0)
        self.assertFalse(self.store('MD2BBS', dict(self.HINT, sw='9.9.9'), 1000.0 + 1800))
        self.assertEqual(str(self.ent.mail_hint['sw']), VER)

    def test_t12_unknown_call_no_new_entry(self):
        self.assertFalse(self.store('MD7NEW', self.HINT, 1000.0))
        self.assertIsNone(self.db.get_entry('MD7NEW', add_new=False))

    def test_t12_ssid_is_the_base_call(self):
        self.assertTrue(self.store('MD2BBS-3', self.HINT, 1000.0))
        self.assertEqual(str(self.ent.mail_hint['sw']), VER)      # the entry of the base call

    def test_t12_sid_and_other_fields_untouched(self):
        before = {k: v for k, v in vars(self.ent).items() if k != 'mail_hint'}
        self.store('MD2BBS', self.HINT, 1000.0)
        after = {k: v for k, v in vars(self.ent).items() if k != 'mail_hint'}
        self.assertEqual(before, after)

    def test_t14_no_peer_params(self):
        before = repr(getattr(self.ent, 'peer_params', None))
        self.store('MD2BBS', self.HINT, 1000.0)
        self.assertEqual(repr(getattr(self.ent, 'peer_params', None)), before)


# ============================================================================== 6.2 no effect of a footer (T14)
@unittest.skipUnless(HAS_FOOTER, WHY)
class NoEffectTest(unittest.TestCase):
    def test_t14_sysprofile_detect_never_imports_the_footer(self):
        import ast
        import os
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            'UserDB', 'sysprofile_detect.py')
        if not os.path.exists(path):
            self.skipTest('no sysprofile_detect')
        tree = ast.parse(open(path, encoding='utf-8').read())
        names = {getattr(n, 'module', '') or '' for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        names |= {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        self.assertFalse(any('mail_footer' in n or 'mail_hint' in n for n in names), names)

    def test_pure_module(self):
        import ast
        tree = ast.parse(open(FOOTER.__file__, encoding='utf-8').read())
        mods = {getattr(n, 'module', '') or '' for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        mods |= {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        bad = [m for m in mods if re.match(r'^(tkinter|socket|gui|core|UserDB|cfg\.popt_config|requests)', m)]
        self.assertEqual(bad, [])
        self.assertNotIn('POPT_CFG', open(FOOTER.__file__, encoding='utf-8').read())


if __name__ == '__main__':
    unittest.main()
