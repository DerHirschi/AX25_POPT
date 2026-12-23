"""
Matplotlib with the Tk backend for the Tk GUI (embedded plots).

Imported on first use only (gui/__init__.py, PEP 562 __getattr__): importing gui.* must not load
matplotlib/TkAgg or tkinter, so Tk-free *_model.py modules stay importable without Tk (S0, GUI/core
interface sketch).
guiMain imports this module before the first window, so the backend is Tk even when another backend
(e.g. QtAgg) is installed; plot modules get here through 'from gui import FigureCanvasTkAgg'.
"""
import matplotlib

matplotlib.use('TkAgg')  # Tk backend for pyplot, not Agg
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg as _FigureCanvasTkAgg, NavigationToolbar2Tk  # noqa: E402,E501
from matplotlib import pyplot as plt  # noqa: E402


class FigureCanvasTkAgg(_FigureCanvasTkAgg):
    """ R46: matplotlib gives every new canvas the keyboard focus (FigureCanvasTk.__init__ focus_set): each new
        chart took it from the nav tree of the statistics window (the arrow keys stopped working), the bandwidth
        plot from the main window at start. Here the focus stays where it is; a click into a chart still gives it
        the focus (matplotlib's button press). Tk runs in one thread, the class attribute lives only for __init__. """

    def __init__(self, figure=None, master=None, *args, **kwargs):
        import tkinter as tk
        tk.Canvas.focus_set = _no_focus
        try:
            super().__init__(figure, master, *args, **kwargs)
        finally:
            del tk.Canvas.focus_set     # back to tkinter.Misc.focus_set


def _no_focus(_widget):
    return None
