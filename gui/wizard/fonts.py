"""
Heading fonts of the wizard windows (setup center, 'Modules …'): derived from TkDefaultFont when the window is built,
so they grow with it (user font size, guiCL_fit.scale_fonts in the +10 % tests; GUI-2 NIT, R67). Tk only.
"""
import tkinter as tk
import tkinter.font as tkfont

BASE = 10                       # the sizes below were chosen for a TkDefaultFont of this size


def heading(widget, size: int, weight: str = 'bold'):
    """ a font like ('TkDefaultFont', size, weight), scaled by TkDefaultFont's size / BASE; kept on the widget's
    toplevel (a Font without a reference is dropped by Tk) """
    try:
        base = tkfont.Font(root=widget, name='TkDefaultFont', exists=True)
        now = abs(int(base.cget('size'))) or BASE
        family = base.cget('family')
    except tk.TclError:
        return ('TkDefaultFont', size, weight)
    want = max(1, round(size * now / BASE))
    keep = widget.winfo_toplevel().__dict__.setdefault('_wizard_fonts', {})
    key = (family, want, weight)
    if key not in keep:                 # one font per size and window (tiles are built again on a module change)
        keep[key] = tkfont.Font(root=widget, family=family, size=want, weight=weight)
    return keep[key]
