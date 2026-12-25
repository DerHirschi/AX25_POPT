"""PRIO 62 SP1 (DEV-UserDB): which system profile fits a remote station, and its binding in the User-DB.

The loader (SP0, DEV-CLI) does not exist yet: the profiles here are stand-ins with the agreed loader
interface (UserDB/sysprofile_detect.py docstring). Software names, banners and calls are invented
(MD<n>xxx); no text of any real foreign system.
"""
import unittest
from unittest import mock

from cfg_tmpdir import TmpDataDirMixin
import UserDB.UserDBmain, userdb_boot  # noqa: F401  the USER_DB singleton loads here, not in a test's temp dir
from UserDB import sysprofile_detect as sd


def _ver(text):
    return tuple(int(p) if p.isdigit() else 0 for p in text.split('.'))


class FakeProfile:
    """ Stand-in for a loader profile: id, family, depth, prompt_style, detect, has_versions,
        version_matches(). Range given as (low inclusive, high exclusive). """

    def __init__(self, pid, family='', depth=0, prompt_style='', detect=None, versions=None):
        self.id, self.family, self.depth, self.prompt_style = pid, family, depth, prompt_style
        self.detect = detect or {}
        self._range = versions
        self.has_versions = versions is not None

    def version_matches(self, version):
        low, high = self._range
        return _ver(low) <= _ver(version) < _ver(high)


ALPHA_RULES = {'banner': (('startswith', 'ALPHANODE'),), 'version': (('after', 'Version'),),
               'nr_type': (('equals', 'N+'),)}
ALPHA = FakeProfile('alpha', 'ALPHA', 0, 'alias_call', ALPHA_RULES)
ALPHA_1 = FakeProfile('alpha-1', 'ALPHA', 1, 'alias_call', ALPHA_RULES, ('1.0', '2.0'))
ALPHA_2 = FakeProfile('alpha-2', 'ALPHA', 1, 'alias_call', ALPHA_RULES, ('2.0', '3.0'))
BETA = FakeProfile('beta-bbs', 'BETA', 0, 'call_gt',
                   {'sid': (('startswith', 'BETA-'),), 'version': (('after', 'BETA-'),)})
GAMMA = FakeProfile('gamma', 'GAMMA', 0, 'brace', {'ident': (('equals', 'GammaNode'),)})
PROFILES = (ALPHA, ALPHA_1, ALPHA_2, BETA, GAMMA, FakeProfile('generic'))


class RuleTest(unittest.TestCase):
    def test_plain_comparisons_case_insensitive(self):
        self.assertTrue(sd.rule_matches('startswith', 'alphanode', 'ALPHANODE Version 1.4'))
        self.assertTrue(sd.rule_matches('contains', 'version', 'ALPHANODE Version 1.4'))
        self.assertTrue(sd.rule_matches('endswith', '1.4', 'ALPHANODE Version 1.4'))
        self.assertTrue(sd.rule_matches('equals', 'gammanode', 'GammaNode'))
        self.assertFalse(sd.rule_matches('equals', 'gamma', 'GammaNode'))

    def test_no_regex_and_limits(self):
        self.assertFalse(sd.rule_matches('regex', 'ALPHA.*', 'ALPHANODE'))
        self.assertFalse(sd.rule_matches('contains', '.*', 'ALPHANODE'))      # taken literally
        self.assertFalse(sd.rule_matches('contains', '', 'ALPHANODE'))
        self.assertFalse(sd.rule_matches('contains', 'A' * (sd.RULE_MAX + 1), 'A' * 200))
        self.assertFalse(sd.rule_matches('contains', None, 'x'))
        # text beyond BANNER_MAX is not looked at
        self.assertFalse(sd.rule_matches('endswith', 'TAIL', 'x' * sd.BANNER_MAX + 'TAIL'))

    def test_read_after(self):
        self.assertEqual(sd.read_after('Version', 'ALPHANODE Version 1.79ab07 (x)'), '1.79ab07')
        self.assertEqual(sd.read_after('BETA-', 'BETA-7.0.11-ABFHM$'), '7.0.11')       # SID flags end it
        self.assertEqual(sd.read_after('X-', 'X-2.127.53-0D'), '2.127.53')
        self.assertEqual(sd.read_after('X V', 'X V1.08-6 (Linux)'), '1.08-6')          # digits after '-' stay
        self.assertEqual(sd.read_after('X V', 'X V1.08-6-AB1'), '1.08-6')
        self.assertEqual(sd.read_after('Version', 'no version here'), '')     # a word without a digit
        self.assertEqual(sd.read_after('Version', 'no such word'), '')
        self.assertEqual(len(sd.read_after('V', 'V ' + '9' * 50)), sd.VERSION_MAX)


class DetectTest(unittest.TestCase):
    def test_banner_and_version_pick_the_version_profile(self):
        res = sd.detect(PROFILES, sd.DetectInput(banner_lines=('ALPHANODE Version 2.1',)))
        self.assertEqual((res.profile_id, res.version), ('alpha-2', '2.1'))
        res = sd.detect(PROFILES, sd.DetectInput(banner_lines=('ALPHANODE Version 1.5',)))
        self.assertEqual(res.profile_id, 'alpha-1')
        self.assertEqual(res.seen_text(), 'alpha-1 1.5')

    def test_unknown_or_foreign_version_gives_family_profile(self):
        res = sd.detect(PROFILES, sd.DetectInput(banner_lines=('ALPHANODE ready',)))
        self.assertEqual((res.profile_id, res.version), ('alpha', ''))
        res = sd.detect(PROFILES, sd.DetectInput(banner_lines=('ALPHANODE Version 9.0',)))
        self.assertEqual((res.profile_id, res.version), ('alpha', '9.0'))

    def test_sid_and_ident(self):
        res = sd.detect(PROFILES, sd.DetectInput(sid='BETA-7.0-ABFHM$'))
        self.assertEqual((res.profile_id, res.version, res.reasons), ('beta-bbs', '7.0', ('ident',)))
        res = sd.detect(PROFILES, sd.DetectInput(ident='GammaNode', prompt_style='brace'))
        self.assertEqual((res.profile_id, res.score), ('gamma', sd.SCORE_IDENT + sd.SCORE_PROMPT))

    def test_weak_hints_alone_give_generic(self):
        for inp in (sd.DetectInput(prompt_style='brace'), sd.DetectInput(nr_type='N+'),
                    sd.DetectInput(prompt_style='alias_call', nr_type='N+'),
                    sd.DetectInput(report_id='gamma'), sd.DetectInput()):
            with self.subTest(inp=inp):
                self.assertEqual(sd.detect(PROFILES, inp), sd.GENERIC_RESULT)

    def test_prior_plus_prompt_is_enough(self):
        res = sd.detect(PROFILES, sd.DetectInput(prompt_style='brace', prior_id='gamma'))
        self.assertEqual((res.profile_id, res.reasons), ('gamma', ('prior', 'prompt')))

    def test_banner_only_from_first_lines(self):
        lines = tuple(f'line {n}' for n in range(sd.BANNER_LINES)) + ('ALPHANODE Version 1.5',)
        self.assertEqual(sd.detect(PROFILES, sd.DetectInput(banner_lines=lines)), sd.GENERIC_RESULT)

    def test_no_profiles_and_broken_profiles(self):
        self.assertEqual(sd.detect((), sd.DetectInput(ident='GammaNode')), sd.GENERIC_RESULT)
        self.assertEqual(sd.detect(None, sd.DetectInput(ident='GammaNode')), sd.GENERIC_RESULT)

        class Broken(FakeProfile):
            def version_matches(self, version):
                raise ValueError('broken')
        broken = Broken('broken', detect={'banner': (('startswith', 'ALPHANODE'),),
                                          'version': (('after', 'Version'),)}, versions=('1', '2'))
        odd = FakeProfile('odd', detect={'banner': ('not a pair', ('startswith',)), 'ident': None})
        sd._broken_warned.discard('broken')
        with mock.patch.object(sd.logger, 'warning') as warn:
            for _ in range(3):              # three connects: one WARNING only
                res = sd.detect((broken, odd, GAMMA), sd.DetectInput(banner_lines=('ALPHANODE Version 1.5',),
                                                                    ident='GammaNode'))
        self.assertEqual(res.profile_id, 'gamma')
        self.assertEqual(warn.call_count, 1)
        self.assertIn("'broken'", warn.call_args[0][0])

    def test_profile_raising_in_rules_is_reported_once(self):
        class Raising(FakeProfile):
            @property
            def prompt_style(self):
                raise RuntimeError('bad attribute')

            @prompt_style.setter
            def prompt_style(self, value):
                pass
        bad = Raising('raising', detect={'ident': (('equals', 'GammaNode'),)})
        sd._broken_warned.discard('raising')
        with mock.patch.object(sd.logger, 'warning') as warn:
            res = sd.detect((bad, GAMMA), sd.DetectInput(ident='GammaNode'))
            sd.detect((bad, GAMMA), sd.DetectInput(ident='GammaNode'))
        self.assertEqual((res.profile_id, warn.call_count), ('gamma', 1))

    def test_tie_prefers_deeper_then_id(self):
        a = FakeProfile('zeta', depth=0, detect={'ident': (('equals', 'X'),)})
        b = FakeProfile('eta', depth=1, detect={'ident': (('equals', 'X'),)})
        c = FakeProfile('beta', depth=1, detect={'ident': (('equals', 'X'),)})
        self.assertEqual(sd.detect((a, b, c), sd.DetectInput(ident='X')).profile_id, 'beta')


class BannerCollectorTest(unittest.TestCase):
    def test_bounds(self):
        now = [100.0]
        col = sd.BannerCollector(now=lambda: now[0])
        self.assertTrue(col.feed(b'\r\nALPHANODE Version 1.5\r'))
        self.assertTrue(col.feed('MD1ABC:MD2XY> '))
        self.assertEqual(col.lines, ('ALPHANODE Version 1.5', 'MD1ABC:MD2XY>'))
        now[0] += sd.BANNER_SECONDS + 0.1
        self.assertFalse(col.feed('late text\r'))
        self.assertTrue(col.done)
        self.assertNotIn('late text', col.lines)

    def test_size_and_lines(self):
        col = sd.BannerCollector()
        self.assertFalse(col.feed('x' * (sd.BANNER_MAX + 500)))
        self.assertEqual(len(col.lines[0]), sd.BANNER_MAX)
        col = sd.BannerCollector()
        col.feed('\r'.join(f'l{n}' for n in range(sd.BANNER_LINES + 5)))
        self.assertTrue(col.done)
        self.assertEqual(len(col.lines), sd.BANNER_LINES)


class UserDBBindingTest(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        from UserDB.UserDBmain import UserDB
        self.db = UserDB()
        self.db.get_entry('MD1ABC', add_new=True)

    def test_fields_are_local_only(self):
        from UserDB.UserDBmain import LOCAL_ONLY_FIELDS
        for field in ('sys_profile', 'sys_profile_seen'):
            self.assertIn(field, LOCAL_ONLY_FIELDS)
            self.assertIn(field, self.db.not_public_vars)

    def test_sysop_choice_decides_alone(self):
        self.assertTrue(self.db.set_sys_profile('MD1ABC', 'gamma'))
        inp = sd.DetectInput(banner_lines=('ALPHANODE Version 1.5',))
        res = self.db.resolve_profile('MD1ABC', PROFILES, inp)
        self.assertEqual((res.profile_id, res.reasons), ('gamma', ('sysop',)))
        self.assertTrue(self.db.set_sys_profile('MD1ABC', ''))
        self.assertEqual(self.db.resolve_profile('MD1ABC', PROFILES, inp).profile_id, 'alpha-1')

    def test_missing_chosen_profile_falls_back_to_detection(self):
        self.db.set_sys_profile('MD1ABC', 'gone')
        with mock.patch.object(UserDB.UserDBmain.logger, 'warning') as warn:
            res = self.db.resolve_profile('MD1ABC', PROFILES, sd.DetectInput(ident='GammaNode'))
            self.db.resolve_profile('MD1ABC', PROFILES, sd.DetectInput(ident='GammaNode'))
        self.assertEqual(res.profile_id, 'gamma')
        self.assertEqual(warn.call_count, 1)        # once per missing id, not per connection

    def test_bad_ids_and_unknown_stations(self):
        for bad in ('../x', 'A-B', '-x', 'x' * 33, 'a b', 5):
            with self.subTest(bad=bad):
                self.assertFalse(self.db.set_sys_profile('MD1ABC', bad))
        self.assertEqual(self.db.get_sys_profile('MD1ABC'), '')
        self.assertFalse(self.db.set_sys_profile('MD9ZZZ', 'gamma'))
        self.assertIsNone(self.db.get_entry('MD9ZZZ', add_new=False))
        self.assertEqual(self.db.get_sys_profile('MD9ZZZ'), '')

    def test_resolve_ignores_seen(self):
        """ Rule of DEV-Security (SECURITY>USERDB-7): what was seen never decides; resolve_profile gives the same
            with and without sys_profile_seen. """
        inputs = (sd.DetectInput(banner_lines=('ALPHANODE Version 1.5',)), sd.DetectInput(ident='GammaNode'),
                  sd.DetectInput())
        before = [self.db.resolve_profile('MD1ABC', PROFILES, i) for i in inputs]
        ent = self.db.get_entry('MD1ABC', add_new=False)
        for seen in ('beta', 'gamma 9.9', 'alpha-2 2.1'):
            with self.subTest(seen=seen):
                ent.sys_profile_seen = seen
                self.assertEqual([self.db.resolve_profile('MD1ABC', PROFILES, i) for i in inputs], before)
        self.assertEqual(ent.sys_profile, '')

    def test_seen_never_changes_choice_and_never_adds(self):
        res = sd.detect(PROFILES, sd.DetectInput(banner_lines=('ALPHANODE Version 2.1',)))
        self.assertTrue(self.db.note_profile_seen('MD1ABC', res))
        self.assertFalse(self.db.note_profile_seen('MD1ABC', res))
        ent = self.db.get_entry('MD1ABC', add_new=False)
        self.assertEqual((ent.sys_profile, ent.sys_profile_seen), ('', 'alpha-2 2.1'))
        self.assertFalse(self.db.note_profile_seen('MD9ZZZ', res))
        self.assertIsNone(self.db.get_entry('MD9ZZZ', add_new=False))

    def test_not_copied_to_other_entries(self):
        self.db.set_sys_profile('MD1ABC', 'gamma')
        self.db.get_entry('MD1ABC-7', add_new=True, with_ssid=True)
        self.db.update_var_fm_dbentry('MD1ABC', 'MD1ABC-7')
        self.assertEqual(self.db.get_entry('MD1ABC-7', add_new=False, with_ssid=True).sys_profile, '')


if __name__ == '__main__':
    unittest.main()
