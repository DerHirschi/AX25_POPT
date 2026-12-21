import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
PRIO 62 SP0: loader of the system profiles (core/sysprofile, sketch planung/SYSTEMPROFILE/SKIZZE.md §2.1,
§11.2, interface §11.8). Profiles are written into temporary directories; the shipped ones (cfg/sysprofile)
are loaded as they are. Invented names only (SOME-NODE, MD1xxx).
"""
import os
import shutil
import tempfile
import textwrap
import unittest
from unittest.mock import patch

from core.sysprofile import catalog as cat
from core.sysprofile import loader as L
from UserDB.UserDBmain import valid_profile_id
from UserDB.sysprofile_detect import DetectInput, detect

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


class StoreCase(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.cfg_dir = os.path.join(self.tmp, 'cfg')
        self.user_dir = os.path.join(self.tmp, 'user')
        os.makedirs(self.cfg_dir)
        self.clock = Clock()
        self.store = L.ProfileStore(self.cfg_dir, self.user_dir, check_interval=10, clock=self.clock)
        self.write('generic', '[profile]\nformat = 1\nname = Generic\n')
        warn = patch.object(L.logger, 'warning')
        self.warning = warn.start()
        self.addCleanup(warn.stop)

    def write(self, pid, text, user=False, mtime=None):
        folder = self.user_dir if user else self.cfg_dir
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, pid + '.ini')
        with open(path, 'w', encoding='utf-8') as f:
            f.write(textwrap.dedent(text))
        if mtime is not None:
            os.utime(path, (mtime, mtime))
        return path

    def ids(self):
        return [p.id for p in self.store.profiles()]

    def warnings(self) -> str:
        return '\n'.join(str(c.args[0]) for c in self.warning.call_args_list)


class TestFormat(StoreCase):

    def test_generic_first_then_by_id(self):
        self.write('zz-node', '[profile]\nformat = 1\n')
        self.write('aa-node', '[profile]\nformat = 1\n')
        self.assertEqual(self.ids(), ['generic', 'aa-node', 'zz-node'])

    def test_profile_fields(self):
        self.write('some-node', """\
            [profile]
            format = 1
            name = Some Node
            family = tnn
            role = node
            versions = >=1.79, <1.80
            [detect]
            banner = startswith "SOME-NODE"
                     contains NODE
            version = after "Version "
            [prompt]
            style = ALIAS_GT
            line_end = crlf
            [login]
            style = tnn_pos
            [commands]
            quit = Q
            """)
        p = self.store.by_id('some-node')
        self.assertEqual((p.name, p.family, p.role, p.depth, p.extends, p.source),
                         ('Some Node', 'TNN', 'NODE', 0, '', 'cfg'))
        self.assertEqual(p.prompt_style, 'alias_gt')
        self.assertEqual(p.detect['banner'], (('startswith', 'SOME-NODE'), ('contains', 'NODE')))
        self.assertEqual(p.detect['version'], (('after', 'Version '),))
        self.assertTrue(p.has_versions)
        self.assertEqual(p.get('prompt', 'line_end'), 'CRLF')
        self.assertEqual(p.get('login', 'style'), 'tnn_pos')
        self.assertEqual(p.get('commands', 'quit'), 'Q')
        self.assertEqual(p.get('commands', 'nodes', 'N'), 'N')
        self.assertEqual(self.warnings(), '')

    def test_immutable(self):
        self.write('some-node', '[profile]\nformat = 1\n[detect]\nident = equals "SOMENODE"\n')
        p = self.store.by_id('some-node')
        with self.assertRaises(AttributeError):
            p.family = 'BPQ'
        with self.assertRaises(TypeError):
            p.detect['ident'] = ()
        with self.assertRaises(TypeError):
            p.sections['profile']['format'] = '2'

    def test_format_required_and_not_newer(self):
        self.write('no-format', '[profile]\nname = x\n')
        self.write('newer', '[profile]\nformat = 2\n')
        self.write('text', '[profile]\nformat = one\n')
        self.assertEqual(self.ids(), ['generic'])
        for word in ('no [profile] format', 'newer than 1', 'no number'):
            self.assertIn(word, self.warnings())

    def test_invalid_file_name_and_broken_files(self):
        self.write('Bad_Name', '[profile]\nformat = 1\n')
        self.write('dup-key', '[profile]\nformat = 1\nname = a\nname = b\n')
        self.write('no-section', 'format = 1\n')
        self.assertEqual(self.ids(), ['generic'])
        self.assertIn('no valid profile id', self.warnings())
        self.assertIn('not readable', self.warnings())

    def test_values_checked(self):
        self.write('some-node', """\
            [profile]
            format = 1
            family = NOSUCH
            notes = %s
            [prompt]
            style = sparkle
            [detect]
            ident = equals "SOMENODE" ; a comment at the end is no comment
            sid = startswith SOME BBS
            nr_type = matches ".*"
            banner = contains "50%% off"
            [unknown]
            x = y
            """ % ('x' * (L.VALUE_MAX + 1)))
        p = self.store.by_id('some-node')
        self.assertEqual(p.family, '')
        self.assertEqual(p.prompt_style, '')
        self.assertEqual(p.get('profile', 'notes'), '')
        self.assertEqual(dict(p.detect), {'banner': (('contains', '50% off'),)})    # no interpolation
        self.assertNotIn('unknown', p.sections)
        self.assertIn('not in the catalog', self.warnings())

    def test_quotes_and_login_catalogs(self):
        self.write('some-node', """\
            [profile]
            format = 1
            [login]
            ok_text = "Ok "
            cmd = "A"B"
            answer_form = cmd_chars
            fill_ok = maybe
            prompt_end = )
            """)
        login = dict(self.store.by_id('some-node').section('login'))
        self.assertEqual(login, {'ok_text': 'Ok ', 'cmd': '"A"B"', 'answer_form': 'cmd_chars'})

    def test_rule_text_limit(self):
        self.assertEqual(L.parse_rule('equals "' + 'x' * 80 + '"', 'ident'), ('equals', 'x' * 80))
        self.assertIsNone(L.parse_rule('equals "' + 'x' * 81 + '"', 'ident'))
        self.assertIsNone(L.parse_rule('after "Version "', 'banner'))
        self.assertIsNone(L.parse_rule('equals "a"b"', 'ident'))
        self.assertEqual(L.parse_rule('after "Version "', 'version'), ('after', 'Version '))

    def test_id_rule_like_userdb(self):
        for value in ('generic', 'tnn-bcmnet', 'openbcm-1.08', 'a', 'x' * 32, 'x' * 33, '-a', '.a', 'A', 'a_b', ''):
            self.assertEqual(L.valid_id(value), valid_profile_id(value), value)

    def test_warning_once_per_file_change(self):
        self.write('newer', '[profile]\nformat = 2\n', mtime=1000)
        self.ids()
        self.clock.now += 20
        self.write('other', '[profile]\nformat = 1\n')
        self.ids()
        self.assertEqual(self.warnings().count('newer.ini'), 1)


class TestInheritance(StoreCase):

    def test_extends_and_detect_keys_replaced(self):
        self.write('tnn-x', """\
            [profile]
            format = 1
            family = TNN
            [detect]
            banner = startswith "SOME"
            ident = equals "SOMENODE"
            [prompt]
            style = alias_gt
            """)
        self.write('tnn-x-cb', """\
            [profile]
            format = 1
            extends = tnn-x
            [detect]
            banner = startswith "SOME-CB"
            ident =
            [prompt]
            style = tnn_de
            """)
        self.write('tnn-x-cb-two', '[profile]\nformat = 1\nextends = tnn-x-cb\n[prompt]\nstyle = two_line\n')
        child = self.store.by_id('tnn-x-cb')
        self.assertEqual((child.depth, child.extends, child.family), (1, 'tnn-x', 'TNN'))
        self.assertEqual(dict(child.detect), {'banner': (('startswith', 'SOME-CB'),)})  # ident switched off
        self.assertEqual(child.prompt_style, 'tnn_de')
        grand = self.store.by_id('tnn-x-cb-two')
        self.assertEqual((grand.depth, grand.prompt_style, grand.detect['banner'][0][1]), (2, 'two_line', 'SOME-CB'))
        self.assertEqual(self.store.by_id('tnn-x').prompt_style, 'alias_gt')        # parent unchanged

    def test_depth_limit_loop_and_unknown_parent(self):
        self.write('l0', '[profile]\nformat = 1\n')
        for n in range(1, 5):
            self.write(f'l{n}', f'[profile]\nformat = 1\nextends = l{n - 1}\n')
        self.write('loop-a', '[profile]\nformat = 1\nextends = loop-b\n')
        self.write('loop-b', '[profile]\nformat = 1\nextends = loop-a\n')
        self.write('orphan', '[profile]\nformat = 1\nextends = nobody\n')
        self.assertEqual(self.ids(), ['generic', 'l0', 'l1', 'l2', 'l3'])
        self.assertEqual(self.store.by_id('l3').depth, L.MAX_DEPTH)
        for word in ('levels of extends', 'loop', 'unknown profile nobody'):
            self.assertIn(word, self.warnings())


class TestOverrides(StoreCase):

    def test_override_key_by_key(self):
        self.write('some-node', '[profile]\nformat = 1\nfamily = TNN\n[prompt]\nstyle = alias_gt\ncharset = cp437\n')
        self.write('some-node', '[prompt]\nstyle = tnn_de\n', user=True)
        p = self.store.by_id('some-node')
        self.assertEqual((p.prompt_style, p.get('prompt', 'charset'), p.family, p.source),
                         ('tnn_de', 'cp437', 'TNN', 'userdata'))

    def test_own_new_profile_needs_format(self):
        self.write('my-node', '[profile]\nformat = 1\nfamily = OTHER\n', user=True)
        self.write('my-other', '[profile]\nfamily = OTHER\n', user=True)
        self.assertEqual(self.ids(), ['generic', 'my-node'])

    def test_builtin_generic_when_file_broken(self):
        self.write('generic', '[profile]\nformat = 9\n')
        self.assertIs(self.store.profiles()[0], L.BUILTIN_GENERIC)

    def test_no_directories(self):
        store = L.ProfileStore(os.path.join(self.tmp, 'none'), os.path.join(self.tmp, 'none2'))
        self.assertEqual(store.profiles(), (L.BUILTIN_GENERIC,))
        self.assertIsNone(store.by_id('some-node'))


class TestReload(StoreCase):

    def test_reload_after_interval_only(self):
        self.write('some-node', '[profile]\nformat = 1\nfamily = TNN\n', mtime=1000)
        old = self.store.profiles()
        self.write('some-node', '[profile]\nformat = 1\nfamily = BPQ\n', mtime=2000)
        self.clock.now += 5
        self.assertIs(self.store.profiles(), old)                   # within the interval: cached
        self.clock.now += 6
        new = self.store.profiles()
        self.assertEqual(self.store.by_id('some-node').family, 'BPQ')
        self.assertEqual(old[1].family, 'TNN')                      # the old tuple stays valid
        self.clock.now += 20
        self.assertIs(self.store.profiles(), new)                   # unchanged files: same tuple
        os.remove(os.path.join(self.cfg_dir, 'some-node.ini'))
        self.clock.now += 20
        self.assertIsNone(self.store.by_id('some-node'))


class TestVersions(unittest.TestCase):

    def profile(self, spec):
        versions = L.parse_versions(spec)
        return L.BUILTIN_GENERIC._replace(versions=versions, has_versions=bool(versions))

    def test_order(self):
        keys = [L.version_key(v) for v in ('1.78', '1.79', '1.79cb07', '1.79hf07', '1.80', '6.0.25', '7.0.11')]
        self.assertEqual(keys, sorted(keys))

    def test_range(self):
        p = self.profile('>=1.79, <1.80')
        for version, ok in (('1.79', True), ('1.79cb07', True), ('1.79HF07', True), ('1.80', False),
                            ('1.78', False), ('', False), ('beta', False)):
            self.assertEqual(p.version_matches(version), ok, version)
        self.assertTrue(self.profile('==1.08').version_matches('1.08'))
        self.assertFalse(self.profile('==1.08').version_matches('1.08a'))
        self.assertTrue(self.profile('').version_matches(''))

    def test_invalid_spec(self):
        for spec in ('>1.0', '1.0', '>=', '>=abc', '>=1.0;<2'):
            self.assertIsNone(L.parse_versions(spec), spec)


class TestShipped(unittest.TestCase):

    def test_shipped_profiles_load_cleanly(self):
        store = L.ProfileStore(L.SHIPPED_DIR, os.path.join(tempfile.gettempdir(), 'popt-no-such-dir'))
        with patch.object(L.logger, 'warning') as warning:
            profiles = store.profiles()
        self.assertEqual(warning.call_count, 0, warning.call_args_list)
        self.assertEqual(profiles[0].id, 'generic')
        self.assertEqual(profiles[0].source, 'cfg')
        names = sorted(n[:-4] for n in os.listdir(L.SHIPPED_DIR) if n.endswith('.ini'))
        self.assertEqual(sorted(p.id for p in profiles), names)

    def test_generic_golden(self):
        generic = L.ProfileStore(L.SHIPPED_DIR, os.devnull).by_id('generic')
        self.assertEqual((generic.family, generic.role, generic.prompt_style, generic.depth, generic.has_versions),
                         ('', '', '', 0, False))
        self.assertEqual(dict(generic.detect), {})
        self.assertEqual(set(generic.sections), {'profile'})

    def test_paths(self):
        self.assertEqual(os.path.relpath(L.SHIPPED_DIR, ROOT), os.path.join('cfg', 'sysprofile'))
        self.assertEqual(os.path.normpath(L.OVERRIDE_DIR), os.path.join('data', 'userdata', 'sysprofile'))

    def test_module_functions(self):
        self.assertEqual(L.load_profiles()[0].id, 'generic')
        self.assertEqual(L.by_id('generic').id, 'generic')
        self.assertIsNone(L.by_id('no-such-profile'))

    def test_catalog_keys_have_catalogs(self):
        for (section, _key), values in cat.CATALOG_KEYS.items():
            self.assertIn(section, cat.SECTIONS)
            self.assertTrue(values)


class TestWithDetection(StoreCase):
    """ SP1 (DEV-UserDB) works on the loaded profiles """

    def test_detect_on_loaded_profiles(self):
        self.write('some-node', """\
            [profile]
            format = 1
            family = OTHER
            versions = >=2.0
            [detect]
            banner = startswith "SOME-NODE"
            version = after "Version "
            """)
        self.write('some-node-old', """\
            [profile]
            format = 1
            extends = some-node
            versions = <2.0
            """)
        profiles = self.store.profiles()
        new = detect(profiles, DetectInput(banner_lines=('SOME-NODE Version 2.1 MD1ABC',)))
        old = detect(profiles, DetectInput(banner_lines=('SOME-NODE Version 1.9 MD1ABC',)))
        none = detect(profiles, DetectInput(banner_lines=('OTHER Version 1.9',)))
        self.assertEqual((new.profile_id, new.version), ('some-node', '2.1'))
        self.assertEqual((old.profile_id, old.version), ('some-node-old', '1.9'))
        self.assertEqual(none.profile_id, 'generic')


if __name__ == '__main__':
    unittest.main()
