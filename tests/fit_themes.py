"""
The ttk themes of the fit tests (KOORDINATION>GUI-2-101, user 28.12.: the fit rule holds in every theme the user
can choose, awdark/awlight too).

* THEMES: the built-in themes every test host has, plus awdark and awlight when POPT_FUNK_AWTHEMES_DIR names an
  awthemes folder (an absolute path, or a name under ~/popt-ci or ~ - pi_suite passes only values of
  [A-Za-z0-9_.-], so the test hosts get the name 'awthemes-10.4.0'). Without it the awthemes are left out and
  test_fit_awthemes_present says why (skip with the reason).
* ready(style): loads the awthemes into the Tk interpreter of style at run time only - auto_path and
  'package require' as gui/guiMain/guiMain.py does; nothing of awthemes is read or kept in the repository.
* each_theme(cls): class decorator - every measuring test method (its name has 'fit') runs once per theme (subTest theme=...), the theme set
  before the method builds its windows; cls.THEME_PART (fit_parts.part) takes a slice of the themes, for parts of
  a long module; POPT_FUNK_FIT_PART='i.n' (fit_parts.env_part) a slice for a slow test host. The theme of the
  interpreter is set back afterwards.
"""
import functools
import os
import tkinter as tk
from tkinter import ttk

BUILT_IN = ('default', 'clam', 'alt', 'classic')
AWTHEMES = ('awdark', 'awlight')
ENV = 'POPT_FUNK_AWTHEMES_DIR'
HIGHLIGHT = '#007000'               # as gui/guiMain/guiMain.py


def awthemes_dir() -> str:
    """ the awthemes folder POPT_FUNK_AWTHEMES_DIR names ('' without, or when it has no awthemes.tcl) """
    value = os.environ.get(ENV, '').strip()
    if not value:
        return ''
    places = [value] if os.path.isabs(value) else [os.path.expanduser(os.path.join('~', 'popt-ci', value)),
                                                   os.path.expanduser(os.path.join('~', value))]
    for place in places:
        if os.path.isfile(os.path.join(place, 'awthemes.tcl')):
            return place
    return ''


def missing_reason() -> str:
    """ why awdark/awlight are not tested ('' when they are) """
    if not os.environ.get(ENV, '').strip():
        return f'{ENV} not set (awdark/awlight need an awthemes folder on the test host)'
    if not awthemes_dir():
        return f'{ENV}={os.environ.get(ENV)!r}: no awthemes folder there'
    return ''


THEMES = BUILT_IN + (AWTHEMES if awthemes_dir() else ())


def ready(style: ttk.Style) -> tuple:
    """ the awthemes loaded into the interpreter of style (once); the themes of THEMES it has now """
    names = set(style.theme_names())
    folder = awthemes_dir()
    if folder and not set(AWTHEMES) <= names:
        try:
            style.tk.call('lappend', 'auto_path', folder)
            style.tk.call('package', 'require', 'awthemes')
            for name in AWTHEMES:
                style.tk.call('::themeutils::setHighlightColor', name, HIGHLIGHT)
                style.tk.call('package', 'require', name)
        except tk.TclError:
            pass                    # test_fit_awthemes_present reports it; the built-in themes go on
        names = set(style.theme_names())
    return tuple(t for t in THEMES if t in names)


def win_limited() -> str:
    """ why the theme list is cut to 'default' ('' when it is not): the Windows fit (tests/fit_win.py,
    POPT_FUNK_FIT_WIN=1) runs the theme PoPT sets on Windows only - tests of the full theme list skip with this """
    win = os.environ.get('POPT_FUNK_FIT_WIN', '').strip() == '1'
    if win and os.environ.get('POPT_FUNK_FIT_WIN_THEMES', '').strip() != 'all':
        return 'Windows fit (POPT_FUNK_FIT_WIN=1): only the theme default, the full theme list is not checked here'
    return ''


def _style():
    root = getattr(tk, '_default_root', None)
    return ttk.Style(root) if root is not None else None


def each_theme(cls):
    """ every test method of cls once per theme (see the module text) """
    # only the measuring ones: a fit class may inherit functional tests (save, errors) that keep state between runs
    for name in [n for n in dir(cls) if n.startswith('test') and 'fit' in n]:
        method = getattr(cls, name)
        if not callable(method) or getattr(method, '_each_theme', False):
            continue

        @functools.wraps(method)
        def run(self, _method=method):
            style = _style()
            if style is None:
                return _method(self)
            themes = ready(style)
            import fit_parts
            if getattr(self, 'THEME_PART', None):
                themes = fit_parts.part(themes, self.THEME_PART)
            themes = fit_parts.env_slice(themes, 'themes')     # POPT_FUNK_FIT_PART: a slow host runs a slice
            theme0 = style.theme_use()
            fit_parts._THEMES_SPLIT.append(name)
            try:
                for theme in themes:
                    with self.subTest(theme=theme):
                        style.theme_use(theme)
                        _method(self)
            finally:
                fit_parts._THEMES_SPLIT.pop()
                style.theme_use(theme0)
        run._each_theme = True
        setattr(cls, name, run)
    return cls
