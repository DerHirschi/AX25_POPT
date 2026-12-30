"""
Windows fit, stage 1 (KOORDINATION>TESTWACHE-178, user 30.12.): the fit tests on Linux with the look of Windows -
the Windows UI font, its 96 DPI and the Windows display scaling. Stage 2 (a real run on Windows) comes later.

POPT_FUNK_FIT_WIN=1 switches it on (pi_suite passes POPT_FUNK_* on). Without it this module does nothing: the fits
stay exactly as they are (test_fit_win_r82: nothing patched).

* Font: Selawik (Microsoft, OFL 1.1, metric-compatible with Segoe UI) from POPT_FUNK_FIT_WIN_FONTS - an absolute
  folder, or a name under ~/popt-ci/fonts (default 'selawik', i.e. ~/popt-ci/fonts/selawik). The font is never in
  the repository and never installed: a FONTCONFIG_FILE in a temp folder includes the system config plus that folder,
  set before the first Tk of the process (nothing written to ~/.fonts or ~/.local).
* Every Tk root: TkDefaultFont, TkTextFont, TkMenuFont, TkHeadingFont (bold), TkCaptionFont, TkSmallCaptionFont,
  TkIconFont and TkTooltipFont as Selawik 9, as Windows sets them; tk scaling 96/72 times the Windows scaling.
  font.actual() must then give Selawik - otherwise an error, no silent run in another font. A missing font folder
  skips the Tk tests with the reason. TkFixedFont stays as gui/fonts.init sets it (Windows: Consolas, not here).
* Measuring model (KOORDINATION>TESTWACHE-180): PoPT is not DPI-aware on Windows (no SetProcessDpiAwareness;
  python.exe and the PyInstaller exe are not by default) - Windows scales its window as a bitmap, Tk keeps 96 DPI on
  a smaller logical screen (1920x1080 at 125 % = 1536x864, at 150 % = 1280x720). So the fits measure at 96 DPI in
  the logical sizes WIN_SIZES 1280x720, 1366x768 (most common laptop) and 1536x864: guiCL_fit.SIZES and the default
  sizes of fit_report / tree_report / scroll_report (a module with its own sizes keeps them).
* POPT_FUNK_FIT_WIN_DPI_AWARE=1 (information only, what a DPI-aware PoPT would see): tk scaling 125/150 % on top -
  POPT_FUNK_FIT_WIN_SCALE=100|125|150 (also a list '100.150'), default all three; every fit test method (its name
  has 'fit') runs once per scaling (subTest win_scale=...), POPT_FUNK_FIT_PART slices them like the themes
  (fit_parts.env_slice 'scales'); at 150 % the reports also measure 1920x1080.
* Theme: PoPT has no own theme on Windows - it takes gui_parm_style_name from the config, from the factory
  'default' (cfg/default_config.py, gui/guiMain/guiMain.py), which Linux has too; vista/winnative are only
  offered, never set. So the fits run in 'default' only (fit_themes.ready gives just that);
  POPT_FUNK_FIT_WIN_THEMES=all keeps every theme of fit_themes (awthemes a user can choose on Windows too).
Loaded by tests/tk_main_thread_gc.py (the test runner imports it first) when POPT_FUNK_FIT_WIN=1.
"""
import atexit
import functools
import os
import shutil
import sys
import tempfile
import tkinter as tk
import unittest

ENV = 'POPT_FUNK_FIT_WIN'
ENV_FONTS = 'POPT_FUNK_FIT_WIN_FONTS'
ENV_SCALE = 'POPT_FUNK_FIT_WIN_SCALE'
ENV_AWARE = 'POPT_FUNK_FIT_WIN_DPI_AWARE'
ENV_THEMES = 'POPT_FUNK_FIT_WIN_THEMES'
WIN_THEMES = ('default',)          # what PoPT sets on Windows from the factory
FAMILY = 'Selawik'
SIZE = 9
FONTS = ('TkDefaultFont', 'TkTextFont', 'TkMenuFont', 'TkHeadingFont', 'TkCaptionFont', 'TkSmallCaptionFont',
         'TkIconFont', 'TkTooltipFont')
BOLD = ('TkHeadingFont',)
SCALES = (100, 125, 150)
BIG = (1920, 1080)                  # measured too at 150 % (DPI-aware information run)
WIN_SIZES = ((1280, 720), (1366, 768), (1536, 864))     # logical screens of a not DPI-aware app (TESTWACHE-180)

_state = {'on': False, 'scale': 100, 'missing': '', 'conf': '', 'roots': []}


def on() -> bool:
    return os.environ.get(ENV, '').strip() == '1'


def fonts_dir() -> str:
    """ the font folder (with selawk.ttf), '' when there is none """
    value = os.environ.get(ENV_FONTS, '').strip() or 'selawik'
    places = [value] if os.path.isabs(value) else [os.path.expanduser(os.path.join('~', 'popt-ci', 'fonts', value))]
    for place in places:
        if os.path.isfile(os.path.join(place, 'selawk.ttf')):
            return place
    return ''


def dpi_aware() -> bool:
    return os.environ.get(ENV_AWARE, '').strip() == '1'


def scales() -> list:
    """ the tk scalings to run: [100] in the measuring model, the DPI-aware steps only with POPT_FUNK_FIT_WIN_DPI_AWARE=1 """
    if not dpi_aware():
        return [100]
    value = os.environ.get(ENV_SCALE, '').strip()
    if not value:
        return list(SCALES)
    try:
        got = [int(x) for x in value.split('.')]
    except ValueError:
        raise ValueError(f'{ENV_SCALE}={value!r}: expected 100, 125, 150 or a list like 100.150') from None
    bad = [s for s in got if s not in SCALES]
    if bad:
        raise ValueError(f'{ENV_SCALE}={value!r}: {bad} not one of {SCALES}')
    return got


def fontconfig_file(folder: str, where: str) -> str:
    """ a fontconfig file in where: the system config plus folder (cache in where too) """
    path = os.path.join(where, 'fonts.conf')
    with open(path, 'w', encoding='utf-8') as fh:
        fh.write('<?xml version="1.0"?>\n<!DOCTYPE fontconfig SYSTEM "fonts.dtd">\n<fontconfig>\n'
                 '  <include ignore_missing="yes">/etc/fonts/fonts.conf</include>\n'
                 f'  <dir>{folder}</dir>\n  <cachedir>{os.path.join(where, "cache")}</cachedir>\n</fontconfig>\n')
    return path


def apply(root, scale: int = None):
    """ the Windows fonts and the 96 DPI scaling on root; RuntimeError when Tk does not use Selawik """
    import tkinter.font as tkfont
    scale = _state['scale'] if scale is None else scale
    root.tk.call('tk', 'scaling', 96 / 72 * scale / 100)
    for name in FONTS:
        try:
            font = tkfont.Font(root=root, name=name, exists=True)
        except tk.TclError:
            continue
        font.configure(family=FAMILY, size=SIZE, weight='bold' if name in BOLD else 'normal', slant='roman')
    got = tkfont.Font(root=root, name='TkDefaultFont', exists=True).actual('family')
    if got != FAMILY:
        raise RuntimeError(f'{ENV}: Tk uses {got!r}, not {FAMILY} - the font folder is not seen by fontconfig '
                           f'({_state["conf"] or "no FONTCONFIG_FILE"})')


def set_scale(scale: int):
    """ the Windows scaling for the roots alive now and the ones to come """
    import tkinter.font as tkfont
    _state['scale'] = scale
    for root in list(_state['roots']):
        try:
            root.tk.call('tk', 'scaling', 96 / 72 * scale / 100)
            for name in FONTS:           # the sizes in points follow the new scaling (keeps a +10 % of the test)
                font = tkfont.Font(root=root, name=name, exists=True)
                font.configure(size=font.cget('size'))
        except tk.TclError:
            _state['roots'].remove(root)


def _sizes(sizes):
    from gui.gui_classes import guiCL_fit
    if tuple(sizes) in (tuple(_state.get('sizes0', ())), tuple(guiCL_fit.SIZES)):
        sizes = WIN_SIZES                  # the default sizes: the logical Windows screens
    return tuple(sizes) + ((BIG,) if _state['scale'] == 150 and BIG not in sizes else ())


def _wrap_reports():
    from gui.gui_classes import guiCL_fit
    if 'sizes0' not in _state:
        _state['sizes0'] = guiCL_fit.SIZES
        guiCL_fit.SIZES = WIN_SIZES        # modules that import SIZES later get the Windows screens
    for name in ('fit_report', 'tree_report', 'scroll_report'):
        func = getattr(guiCL_fit, name, None)
        if func is None or getattr(func, '_fit_win', False):
            continue

        @functools.wraps(func)
        def run(top, sizes=guiCL_fit.SIZES, *args, _func=func, **kwargs):
            return _func(top, _sizes(sizes), *args, **kwargs)
        run._fit_win = True
        setattr(guiCL_fit, name, run)


def _wrap_tk():
    init = tk.Tk.__init__
    if getattr(init, '_fit_win', False):
        return

    @functools.wraps(init)
    def run(self, *args, **kwargs):
        if _state['missing']:
            raise unittest.SkipTest(_state['missing'])
        init(self, *args, **kwargs)
        _state['roots'] = [r for r in _state['roots'] if _alive(r)] + [self]
        apply(self)
    run._fit_win = True
    tk.Tk.__init__ = run


def _alive(root) -> bool:
    try:
        root.tk.call('info', 'patchlevel')
        return True
    except (tk.TclError, RuntimeError):
        return False


def _wrap_methods():
    """ every test method with 'fit' in its name once per Windows scaling (subTest win_scale=...) """
    get_names = unittest.TestLoader.getTestCaseNames
    if getattr(get_names, '_fit_win', False):
        return

    @functools.wraps(get_names)
    def names(loader, case_cls):
        found = get_names(loader, case_cls)
        for name in found:
            if 'fit' not in name:
                continue
            method = getattr(case_cls, name)
            if getattr(method, '_fit_win', False):
                continue

            @functools.wraps(method)
            def run(self, _method=method):
                import fit_parts
                todo = fit_parts.env_slice(scales(), 'scales')
                try:
                    for scale in todo:
                        with self.subTest(win_scale=scale):
                            set_scale(scale)
                            _method(self)
                finally:
                    set_scale(scales()[0])
            run._fit_win = True
            setattr(case_cls, name, run)
        return found
    names._fit_win = True
    unittest.TestLoader.getTestCaseNames = names


def _wrap_themes():
    if os.environ.get(ENV_THEMES, '').strip() == 'all':
        return
    import fit_themes
    ready = fit_themes.ready
    if getattr(ready, '_fit_win', False):
        return

    @functools.wraps(ready)
    def run(style):
        return tuple(t for t in ready(style) if t in WIN_THEMES)
    run._fit_win = True
    fit_themes.ready = run


def install():
    """ POPT_FUNK_FIT_WIN=1: fontconfig, the Tk patch, the scalings; without it nothing """
    if not on() or _state['on']:
        return
    _state['on'] = True
    _state['scale'] = scales()[0]           # a bad value is an error at once; a Tk outside a fit method: the first
    if sys.platform == 'darwin' or sys.platform.startswith('win'):
        _state['missing'] = f'{ENV}: only on Linux/X11 (fontconfig); {sys.platform} has its own fonts'
    folder = fonts_dir()
    if not folder and not _state['missing']:
        _state['missing'] = (f'{ENV}: no Selawik font (selawk.ttf) in '
                             f'{os.environ.get(ENV_FONTS, "").strip() or "~/popt-ci/fonts/selawik"}')
    if not _state['missing']:
        where = tempfile.mkdtemp(prefix='popt-fitwin-')
        atexit.register(shutil.rmtree, where, True)
        _state['conf'] = fontconfig_file(folder, where)
        os.environ['FONTCONFIG_FILE'] = _state['conf']
    _wrap_tk()
    if dpi_aware():
        _wrap_methods()                     # the DPI-aware information run only (TESTWACHE-180)
    _wrap_themes()
    try:
        _wrap_reports()
    except ImportError:
        pass                                # not a PoPT tree
    themes = 'alle' if os.environ.get(ENV_THEMES, '').strip() == 'all' else ', '.join(WIN_THEMES)
    model = (f'DPI-aware (nur Information), Skalierung {scales()}' if dpi_aware()
             else 'nicht DPI-aware, ' + ' '.join(f'{w}x{h}' for w, h in WIN_SIZES))
    sys.stderr.write(f'[fit_win] Windows-Fit: {FAMILY} {SIZE}, 96 DPI, {model}, Themes {themes} '
                     f'{"- " + _state["missing"] if _state["missing"] else ""}\n')


install()
