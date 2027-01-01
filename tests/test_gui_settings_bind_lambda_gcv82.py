"""
GCV-82 (GUI-2, head find): as viewer, remote, the GPIO settings page raised "FText_Tab.__init__.<lambda>() missing
_e" (gui/settings/guiFTextSettings.py): Tk called a bound lambda without the event (the PageStack lambda flake had the
same form). Every bound lambda of the settings tree that does not use its event takes it with a default
(lambda _e=None: ...), so a call without one does no harm. Tk-free: reads the sources.
"""
import os
import re
import unittest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
# a bound lambda whose only (unused) parameter has no default
BARE = re.compile(r"\.bind(?:_all)?\([^\n]*?lambda (_e|_event|_ev|_)\s*:")


def settings_sources():
    """ every .py below gui/settings (walked: test copies have no git) """
    out = []
    for folder, _dirs, files in os.walk(os.path.join(ROOT, 'gui', 'settings')):
        out += [os.path.relpath(os.path.join(folder, f), ROOT) for f in files if f.endswith('.py')]
    return sorted(out)


class TestBoundLambdas(unittest.TestCase):
    def test_no_bound_lambda_needs_its_event(self):
        bare = []
        for path in settings_sources():
            with open(os.path.join(ROOT, path), encoding='utf-8') as fh:
                for no, line in enumerate(fh, 1):
                    if BARE.search(line):
                        bare.append(f'{path}:{no}: {line.strip()[:100]}')
        self.assertEqual([], bare, 'a bound lambda without event default (GCV-82): lambda _e=None: ...')

    def test_ftext_combobox_lambda(self):
        """ the place of the find itself """
        with open(os.path.join(ROOT, 'gui', 'settings', 'guiFTextSettings.py'), encoding='utf-8') as fh:
            text = fh.read()
        self.assertIn("box.bind('<<ComboboxSelected>>', lambda _e=None: self.update_status())", text)

    def test_pattern_finds_the_old_form(self):
        """ counter check of the pattern on the line as it was """
        self.assertTrue(BARE.search("box.bind('<<ComboboxSelected>>', lambda _e: self.update_status())"))
        self.assertFalse(BARE.search("box.bind('<<ComboboxSelected>>', lambda _e=None: self.update_status())"))


if __name__ == '__main__':
    unittest.main()
