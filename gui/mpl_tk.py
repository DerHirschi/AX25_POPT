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
from matplotlib.backends.backend_tkagg import (FigureCanvasTkAgg, NavigationToolbar2Tk)  # noqa: E402
from matplotlib import pyplot as plt  # noqa: E402

__all__ = ('FigureCanvasTkAgg', 'NavigationToolbar2Tk', 'plt')
