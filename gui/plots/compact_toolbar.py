"""
    PoPT - compact matplotlib toolbar (DEV-Statistik, PRIO 24).

    CompactToolbar   a small NavigationToolbar2 for FigureCanvasTkAgg: few buttons (default back, pan, zoom,
                     save), small icons, ttk 'Toolbutton' style (follows the ttk theme), icons recoloured for
                     dark themes, tooltips from the PoPT string table. No message line: the mouse position is
                     not shown (keeps the bar one icon high).

    Use:
        canvas  = FigureCanvasTkAgg(fig, master=frame)
        toolbar = CompactToolbar(canvas, frame)                 # not packed
        toolbar.pack(side=tk.TOP, anchor=tk.E)
        canvas.get_tk_widget().pack(fill=tk.BOTH, expand=True)

    Charts that are redrawn from new data (fig.clear()) keep the user's zoom with
        views = toolbar.keep_view()     # before fig.clear(); None when the user did not zoom or pan
        ...draw...
        toolbar.reset(views)            # after drawing: new home view, the kept zoom on top (Back returns)

    on_mode(name) is called with 'pan', 'zoom' or '' when a mode button is toggled (e.g. to switch off a
    SpanSelector while the toolbar zooms). Tk thread only.
"""
import os
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import matplotlib
from matplotlib.backend_bases import NavigationToolbar2

from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from gui.routing.common import Tooltip, is_dark, theme_foreground

# name -> (matplotlib icon, NavigationToolbar2 method, string table key of the tooltip, toggle)
BUTTONS = {
    'home': ('home', 'home', 'stat_tb_home', False),
    'back': ('back', 'back', 'stat_tb_back', False),
    'forward': ('forward', 'forward', 'stat_tb_forward', False),
    'pan': ('move', 'pan', 'stat_tb_pan', True),
    'zoom': ('zoom_to_rect', 'zoom', 'stat_tb_zoom', True),
    'save': ('filesave', 'save_figure', 'stat_tb_save', False),
}
DEFAULT_BUTTONS = ('back', 'pan', 'zoom', 'save')
ICON_PT = '10p'                 # icon size in points (Tk converts with the screen scaling)
ICON_PX_MIN, ICON_PX_MAX = 12, 20
SAVE_TYPES = (('PNG', '*.png'), ('SVG', '*.svg'), ('PDF', '*.pdf'))
_MODE_NAMES = {'pan/zoom': 'pan', 'zoom rect': 'zoom'}


def _tr(key: str) -> str:
    try:
        return get_strTab(key, POPT_CFG.get_guiCFG_language())
    except Exception:           # string table not loaded (tests, tools): the key
        return key


def _icon_path(icon: str) -> str:
    """ matplotlib's toolbar icon, the 48 px version when there is one (cleaner when scaled down) """
    base = os.path.join(matplotlib.get_data_path(), 'images')
    large = os.path.join(base, f'{icon}_large.png')
    return large if os.path.exists(large) else os.path.join(base, f'{icon}.png')


def _rgb(widget, color: str) -> tuple:
    return tuple(v // 257 for v in widget.winfo_rgb(color))


_ICONS = {}         # (file, size, colour) -> PIL image (R77: every chart of the statistics window loaded them anew)
_ICONS_MAX = 64


def _icon_image(file, size, color):
    """ the icon file in size x size, black drawing recoloured to color; kept (Tk-free PIL image, read only) """
    key = (file, size, color)
    img = _ICONS.get(key)
    if img is None:
        from PIL import Image
        with Image.open(_icon_path(file)) as src:
            img = src.convert('RGBA')
        if color is not None:
            img.putdata([(color + (a,)) if (r, g, b) == (0, 0, 0) else (r, g, b, a) for r, g, b, a in img.getdata()])
        img = img.resize((size, size), Image.LANCZOS)
        if len(_ICONS) >= _ICONS_MAX:
            _ICONS.clear()
        _ICONS[key] = img
    return img


class CompactToolbar(NavigationToolbar2, ttk.Frame):
    """ Small navigation toolbar; see the module text. """

    def __init__(self, canvas, master=None, buttons=DEFAULT_BUTTONS, on_mode=None, save_name='chart',
                 icon_px=None, tr=None):
        if master is None:
            master = canvas.get_tk_widget().master
        ttk.Frame.__init__(self, master)
        self._tr = tr or _tr
        self._on_mode = on_mode
        self._save_name = save_name
        self._icon_px = icon_px
        self._rubber = None
        self._buttons = {}          # name -> ttk widget
        self._toggles = {}          # name -> tk.BooleanVar (pan, zoom)
        self._images = {}           # name -> PhotoImage (kept, Tk frees unreferenced images)
        self.message = ''
        for name in buttons:
            if name not in BUTTONS:
                continue
            _icon, method, tip_key, toggle = BUTTONS[name]
            if toggle:
                var = tk.BooleanVar(master=self, value=False)
                btn = ttk.Checkbutton(self, style='Toolbutton', variable=var, takefocus=False,
                                      command=getattr(self, method))
                self._toggles[name] = var
            else:
                btn = ttk.Button(self, style='Toolbutton', takefocus=False, command=getattr(self, method))
            btn.pack(side=tk.LEFT, padx=0, pady=0)
            Tooltip(btn, self._tr(tip_key))
            self._buttons[name] = btn
        self._load_icons()
        self.bind('<<ThemeChanged>>', lambda _e: self._load_icons(), add='+')
        NavigationToolbar2.__init__(self, canvas)

    # ------------------------------------------------------------------ icons
    def icon_size(self) -> int:
        if self._icon_px:
            return int(self._icon_px)
        try:
            px = self.winfo_pixels(ICON_PT)
        except tk.TclError:
            px = 14
        return max(ICON_PX_MIN, min(ICON_PX_MAX, int(px)))

    def _load_icons(self):
        """ icons in the bar's size; black drawing recoloured to the text colour under a dark theme """
        try:
            from PIL import ImageTk      # matplotlib depends on Pillow
        except ImportError:
            for name, btn in self._buttons.items():
                btn.configure(text=self._tr(BUTTONS[name][2]))
            return
        size = self.icon_size()
        color = None
        if is_dark(self):
            try:
                color = _rgb(self, theme_foreground(self))
            except (tk.TclError, ValueError):
                color = (230, 230, 230)
        for name, btn in self._buttons.items():
            try:
                photo = ImageTk.PhotoImage(_icon_image(BUTTONS[name][0], size, color), master=self)
            except (OSError, tk.TclError, ValueError) as ex:
                logger.debug(f"CompactToolbar: icon {name}: {ex}")
                btn.configure(text=self._tr(BUTTONS[name][2]))
                continue
            self._images[name] = photo
            btn.configure(image=photo)

    # ------------------------------------------------------------------ NavigationToolbar2 backend part
    def _init_toolbar(self):        # matplotlib < 3.3 calls it from __init__
        pass

    def set_message(self, s):
        self.message = s            # no message line in the compact bar

    def set_history_buttons(self):
        stack = getattr(self, '_nav_stack', None)
        pos = getattr(stack, '_pos', 0)
        count = len(getattr(stack, '_elements', ()) or ())
        for name, enabled in (('back', pos > 0), ('forward', pos < count - 1), ('home', pos > 0)):
            btn = self._buttons.get(name)
            if btn is not None:
                btn.state(['!disabled'] if enabled else ['disabled'])

    def mode_name(self) -> str:
        """ 'pan', 'zoom' or '' """
        return _MODE_NAMES.get(str(getattr(self, 'mode', '')), '')

    def _mode_changed(self):
        name = self.mode_name()
        for key, var in self._toggles.items():
            var.set(key == name)
        if self._on_mode is not None:
            self._on_mode(name)

    def pan(self, *args):
        super().pan(*args)
        self._mode_changed()

    def zoom(self, *args):
        super().zoom(*args)
        self._mode_changed()

    def draw_rubberband(self, event, x0, y0, x1, y1):
        widget = self.canvas.get_tk_widget()
        height = self.canvas.figure.bbox.height
        self.remove_rubberband()
        try:
            self._rubber = widget.create_rectangle(x0, height - y0, x1, height - y1,
                                                   outline=theme_foreground(self), dash=(3, 3))
        except tk.TclError:
            self._rubber = None

    def remove_rubberband(self):
        if self._rubber is not None:
            try:
                self.canvas.get_tk_widget().delete(self._rubber)
            except tk.TclError:
                pass
            self._rubber = None

    def save_figure(self, *args):
        name = ''.join(c if c.isalnum() or c in '-_' else '_' for c in str(self._save_name)) or 'chart'
        fname = filedialog.asksaveasfilename(
            parent=self.winfo_toplevel(), title=self._tr('stat_tb_save'), filetypes=SAVE_TYPES,
            defaultextension='.png', initialfile=f'{name}.png',
            initialdir=os.path.expanduser(matplotlib.rcParams.get('savefig.directory', '') or '~'))
        if not fname:
            return None
        try:
            self.canvas.figure.savefig(fname, facecolor=self.canvas.figure.get_facecolor())
        except (OSError, ValueError) as ex:
            messagebox.showerror(self._tr('stat_tb_save'), str(ex), parent=self.winfo_toplevel())
            return None
        return fname

    # ------------------------------------------------------------------ redraw from new data
    def has_user_view(self) -> bool:
        """ the user zoomed or panned (Back would change the view) """
        return getattr(getattr(self, '_nav_stack', None), '_pos', 0) > 0

    def keep_view(self):
        """ before fig.clear(): [(xlim, ylim)] of the axes when the user zoomed/panned, else None """
        if not self.has_user_view():
            return None
        return [(ax.get_xlim(), ax.get_ylim()) for ax in self.canvas.figure.get_axes()]

    def reset(self, views=None):
        """ after a redraw: the new view is home; views from keep_view() go on top when the axes match """
        self.update()               # clears the navigation stack
        axes = self.canvas.figure.get_axes()
        self.push_current()         # home = the full new chart
        if not views or len(views) != len(axes):
            self.set_history_buttons()
            return
        for ax, (xlim, ylim) in zip(axes, views):
            ax.set_xlim(xlim)
            ax.set_ylim(ylim)
        self.push_current()
        self.set_history_buttons()
