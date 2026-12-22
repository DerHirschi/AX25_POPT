"""
S0 (GUI/core interface sketch): importing the gui package or a Tk-free model must load neither tkinter
nor matplotlib/TkAgg. gui/__init__.py gives FigureCanvasTkAgg, NavigationToolbar2Tk and plt lazily
(gui/mpl_tk.py on first access).

Each check runs in a fresh interpreter: the test process itself has tkinter loaded already.
"""
import os
import subprocess
import sys
import unittest


def _root():
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


ROOT = _root()

# Tk-free view/model modules outside the *_model.py naming (checked by import, 2026-12-22, r42)
EXTRA_TKFREE = (
    'gui.boxmail.model',
    'gui.converse_win.model',
    'gui.ft.ft_view',
    'gui.gui_classes.table_models',
    'gui.guiMain.conn_icons',
    'gui.guiMain.frames.status_next',
    'gui.guiMain.mon_format',
    'gui.guiMain.remote_mon_buffer',
    'gui.guiMain.service_states',
    'gui.guiMain.tasker_profile',
    'gui.planner.model',
    'gui.plots.statistic.fmt',
    'gui.plots.statistic.model',
    'gui.portgroup.model',
    'gui.route_audit.model',
    'gui.routing.param_tips',
    'gui.schema.detail_view',
    'gui.schema.model',
    'gui.security.model',
    'gui.settings.cfg_source',
    'gui.settings.cfg_transfer.model',
    'gui.settings.port_settings.model',
    'gui.station_monitor.model',
    'gui.tnc_term.host_trace',
    'gui.tnc_term.targets',
)

_BAD = ('tkinter', '_tkinter', 'matplotlib')

# imports the modules one by one; prints the first one that pulled tkinter/matplotlib, else 'OK <n>'
_PROBE = """
import sys
bad = {bad!r}
for name in {mods!r}:
    __import__(name)
    hit = sorted(m for m in sys.modules if m.split('.')[0] in bad)
    if hit:
        print('PULLS', name, hit[:5])
        break
else:
    print('OK', len({mods!r}))
"""


def model_modules():
    """ every gui/**/*_model.py as a dotted module name, sorted """
    mods = []
    for base, dirs, files in os.walk(os.path.join(ROOT, 'gui')):
        dirs[:] = sorted(d for d in dirs if d != '__pycache__')
        for f in sorted(files):
            if f.endswith('_model.py'):
                rel = os.path.relpath(os.path.join(base, f[:-3]), ROOT)
                mods.append(rel.replace(os.sep, '.'))
    return sorted(mods)


def _run(code):
    res = subprocess.run([sys.executable, '-c', code], cwd=ROOT, capture_output=True, text=True, timeout=180)
    return res.returncode, res.stdout.strip().splitlines(), res.stderr[-2000:]


class TestTkFreeModels(unittest.TestCase):

    def _probe(self, mods):
        rc, out, err = _run(_PROBE.format(bad=_BAD, mods=tuple(mods)))
        self.assertEqual(rc, 0, err)
        self.assertTrue(out, err)
        self.assertEqual(out[-1], f'OK {len(mods)}')

    def test_model_list_found(self):
        mods = model_modules()
        self.assertGreaterEqual(len(mods), 40)
        self.assertIn('gui.guiMain.menubar_model', mods)

    def test_gui_package_alone(self):
        self._probe(['gui'])

    def test_all_model_modules(self):
        self._probe(model_modules())

    def test_other_tkfree_views(self):
        self._probe(EXTRA_TKFREE)


class TestLazyMatplotlib(unittest.TestCase):

    def test_names_still_importable_from_gui(self):
        code = ('import matplotlib\n'
                'from gui import FigureCanvasTkAgg, NavigationToolbar2Tk, plt\n'
                'print(matplotlib.get_backend().lower(), FigureCanvasTkAgg.__name__, '
                'NavigationToolbar2Tk.__name__, plt.__name__)')
        rc, out, err = _run(code)
        self.assertEqual(rc, 0, err)
        self.assertEqual(out[-1], 'tkagg FigureCanvasTkAgg NavigationToolbar2Tk matplotlib.pyplot')

    def test_plot_module_sets_tk_backend(self):
        # a plot module imported on its own gets TkAgg (via 'from gui import FigureCanvasTkAgg')
        code = ('import matplotlib, gui.plots.guiLiveConnPath\n'
                'print(matplotlib.get_backend().lower())')
        rc, out, err = _run(code)
        self.assertEqual(rc, 0, err)
        self.assertEqual(out[-1], 'tkagg')

    def test_gui_main_imports_backend_early(self):
        # guiMain loads gui.mpl_tk before the first window (DEV-GUI condition 1)
        with open(os.path.join(ROOT, 'gui', 'guiMain', 'guiMain.py'), encoding='utf-8') as f:
            src = f.read()
        pos = src.find('from gui import mpl_tk')
        self.assertGreater(pos, 0)
        self.assertLess(pos, src.find('class '))

    def test_submodule_import_and_unknown_name(self):
        code = ('import gui\n'
                'from gui import splash_model\n'
                'try:\n'
                '    gui.no_such_name\n'
                'except AttributeError:\n'
                '    print("AE", splash_model.__name__)')
        rc, out, err = _run(code)
        self.assertEqual(rc, 0, err)
        self.assertEqual(out[-1], 'AE gui.splash_model')


if __name__ == '__main__':
    unittest.main()
