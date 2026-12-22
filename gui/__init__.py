"""
Tk GUI package.

Importing gui or any gui.* module loads neither matplotlib/TkAgg nor tkinter by itself (S0):
FigureCanvasTkAgg, NavigationToolbar2Tk and plt come from gui/mpl_tk.py on first access,
'from gui import FigureCanvasTkAgg' keeps working unchanged.
"""
_MPL_NAMES = ('FigureCanvasTkAgg', 'NavigationToolbar2Tk', 'plt')


def __getattr__(name):
    if name in _MPL_NAMES:
        from gui import mpl_tk
        value = getattr(mpl_tk, name)
        globals()[name] = value         # next access without __getattr__
        return value
    # unknown name: AttributeError, so 'from gui import <submodule>' still imports the submodule
    raise AttributeError(f"module 'gui' has no attribute {name!r}")
