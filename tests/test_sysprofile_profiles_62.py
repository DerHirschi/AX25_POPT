import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
PRIO 62, next stage (DEV-Direwolf, review DEV-UserDB): profiles for TNN / TNN-CB / CB-BCMNET, BPQ 6.x,
BPQ mailbox, FBB and OpenBCM, and the converse ident of PoPT. Only what was observed (test network
TEST01-03 by DEV-TestBBS, DEV-Netzscan), in our own words. Each sample capture in tests/sysprofile_samples
is found as its profile by the detection of DEV-UserDB, and the login values agree with the recognisers
in cli/cli_main/login_pw.py. Calls MD<n>xxx only.
"""
import os
import unittest

from cli.cli_main import login_pw as lp
from core.sysprofile import catalog as cat
from core.sysprofile import loader as L
from UserDB.sysprofile_detect import DetectInput, detect

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SAMPLES = os.path.join(ROOT, 'tests', 'sysprofile_samples')


def remote_lines(name):
    """ lines the remote station sends (no comments, no '>>>' lines of PoPT) """
    with open(os.path.join(SAMPLES, name), encoding='utf-8') as f:
        return tuple(ln.rstrip('\n') for ln in f if ln.strip() and not ln.startswith(('#', '>>>')))


def base_version(version: str) -> str:
    """ version without SID flags ('7.0.15-AB1FHMRX' -> '7.0.15'); detection does this itself since
        DEV-UserDB fe50c56b (F5), the helper keeps this test green before and after that merge """
    parts = version.split('-')
    keep = [parts[0]]
    for part in parts[1:]:
        if not part.isdigit():
            break
        keep.append(part)
    return '-'.join(keep)


def sid_of(lines):
    for line in lines:
        if line.startswith('[') and line.endswith(']'):
            return line[1:-1]
    return ''


# sample -> (profile id, version, prompt style the CLI recognisers would report)
EXPECTED = {
    'bpq-4.09.txt': ('bpq', '4.09a', 'brace'),
    'bpq-6.0.txt': ('bpq-6', '6.0.25', 'brace'),
    'bpq-bbs-6.0.txt': ('bpq-bbs', '6.0.26', 'bpq_bbs'),
    'fbb-7.0.txt': ('fbb', '7.0.15', ''),
    'openbcm-1.13.txt': ('openbcm', '1.13', ''),
    'openbcm-2.0.txt': ('openbcm', '2.0.3', 'bcm'),
    'tnn-cb-1.79cb.txt': ('tnn-cb', '1.79cb53', 'tnn_de'),
    'tnn-bcmnet-1.79hf.txt': ('tnn-bcmnet', '1.79hf07', 'two_line'),
}


class Case(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.store = L.ProfileStore(L.SHIPPED_DIR, os.devnull)
        cls.profiles = cls.store.profiles()

    def p(self, pid):
        prof = self.store.by_id(pid)
        self.assertIsNotNone(prof, pid)
        return prof


class TestDetection(Case):

    def test_every_sample_finds_its_profile(self):
        names = sorted(n for n in os.listdir(SAMPLES) if n.endswith('.txt'))
        self.assertTrue(set(EXPECTED) <= set(names))
        for name, (pid, version, style) in EXPECTED.items():
            with self.subTest(name):
                lines = remote_lines(name)
                res = detect(self.profiles, DetectInput(banner_lines=lines, sid=sid_of(lines), prompt_style=style))
                self.assertEqual((res.profile_id, base_version(res.version)), (pid, version), res)

    def test_tnn_base_without_cb_mark(self):
        # invented banner line of a TNN without the CB mark: the family profile, not tnn-cb
        res = detect(self.profiles, DetectInput(banner_lines=('MD1TNN - TheNetNode (Linux), Version 1.79mh07',),
                                                prompt_style='tnn_de'))
        self.assertEqual((res.profile_id, res.version), ('tnn', '1.79mh07'))

    def test_prompt_alone_is_not_enough(self):
        # the test network TNN sends no banner to a user: the prompt style alone stays below the minimum
        res = detect(self.profiles, DetectInput(banner_lines=remote_lines('tnn-1.79.txt'), prompt_style='tnn_de'))
        self.assertEqual(res.profile_id, 'generic')

    def test_bpq_versions_apart(self):
        # 4.09 is never taken for 6.x and the other way round
        res = detect(self.profiles, DetectInput(banner_lines=remote_lines('bpq-4.09.txt')))
        self.assertEqual(res.profile_id, 'bpq')
        res = detect(self.profiles, DetectInput(banner_lines=('ABCBPQ:MD1AAA-8} Version 5.2.1',)))
        self.assertEqual(res.profile_id, 'generic')

    def test_popt_converse_version(self):
        for ident in ('PoPT-Conv-2.127.53-0D', 'PoPT-2.127.53-0D'):
            res = detect(self.profiles, DetectInput(ident=ident))
            self.assertEqual((res.profile_id, base_version(res.version)), ('popt', '2.127.53'), ident)

    def test_mailbox_sids_not_mixed_up(self):
        for sid, pid in (('FBB-7.0.15-AHM$', 'fbb'), ('OpenBCM-1.13-AB1D1FHMRW$', 'openbcm'),
                         ('BPQ-6.0.26-B2FWIHJM$', 'bpq-bbs'), ('XYZ-1.0-AFHM$', 'generic')):
            self.assertEqual(detect(self.profiles, DetectInput(sid=sid)).profile_id, pid, sid)


class TestValues(Case):

    def test_catalog_values_and_roles(self):
        roles = {'tnn': 'NODE', 'tnn-cb': 'NODE', 'tnn-bcmnet': 'NODE', 'bpq-6': 'NODE', 'bpq-bbs': 'BBS',
                 'fbb': 'BBS', 'openbcm': 'BBS'}
        for pid, role in roles.items():
            prof = self.p(pid)
            self.assertEqual(prof.role, role, pid)
            self.assertIn(prof.family, cat.SW_FAMILIES, pid)
            self.assertIn(prof.prompt_style, cat.PROMPT_STYLES, pid)
            self.assertIn(prof.get('login', 'style'), cat.LOGIN_STYLES, pid)
        self.assertEqual((self.p('tnn-cb').family, self.p('tnn-bcmnet').family), ('TNN-CB', 'TNN-BCM'))

    def test_tnn_login_fits_the_recogniser(self):
        prof = self.p('tnn')
        self.assertEqual((prof.get('login', 'style'), prof.get('login', 'cmd')), ('tnn_pos', 'SYS'))
        self.assertEqual(prof.get('login', 'ok_text'), '')         # TNN says nothing on success
        got = lp.parse_login_prompt('TST1:MD1TNN> 12 5 33 2 7', 'MD1TNN')
        self.assertEqual(got['baycom'], [12, 5, 33, 2, 7])
        self.assertEqual(self.p('tnn-cb').get('login', 'style'), 'tnn_pos')

    def test_no_answer_where_the_login_was_never_seen(self):
        # CB-BCMNET (SYS answer unknown) and the BPQ mailbox (one-time code): no login style
        for pid in ('tnn-bcmnet', 'bpq-bbs'):
            self.assertEqual(self.p(pid).get('login', 'style'), 'none', pid)

    def test_base_version_helper(self):
        for raw, want in (('7.0.15-AB1FHMRX', '7.0.15'), ('2.127.53-0D', '2.127.53'), ('1.08-6', '1.08-6'),
                          ('1.79cb53', '1.79cb53'), ('6.0.26', '6.0.26')):
            self.assertEqual(base_version(raw), want)

    def test_bpq_6_keeps_the_4_09_login(self):
        self.assertEqual(dict(self.p('bpq-6').section('login')), dict(self.p('bpq').section('login')))
        self.assertTrue(self.p('bpq-6').version_matches('6.0.25.18'))
        self.assertFalse(self.p('bpq-6').version_matches('4.09a'))

    def test_tnn_texts_in_the_test_network_capture(self):
        lines = remote_lines('tnn-1.79.txt')
        prof = self.p('tnn')
        for key in ('ok', 'reconnect', 'fail'):
            text = prof.get('connect', key)
            self.assertTrue(text and any(text in ln for ln in lines), key)

    def test_converse_revisions(self):
        # host revisions as seen in /hosts of the test network: PP-3.14t (TNN), popt-cv2 (PoPT)
        self.assertTrue('PP-3.14t'.startswith(self.p('tnn').get('converse', 'host_rev')))
        self.assertTrue('popt-cv2'.startswith(self.p('popt').get('converse', 'host_rev')))
        self.assertEqual(self.p('tnn-cb').get('converse', 'enter_cmd'), 'CONV')

    def test_forward_mode_of_the_mailboxes(self):
        for pid in ('fbb', 'openbcm', 'bpq-bbs'):
            self.assertEqual(self.p(pid).get('forward', 'mode'), 'fbb', pid)
        self.assertEqual(self.p('fbb').get('quirks', 'reg_question'), 'yes')


if __name__ == '__main__':
    unittest.main()
