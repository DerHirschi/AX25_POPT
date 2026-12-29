"""The tightest rest of a fit (KOORDINATION>GUI-2-145, user 29.12.: a fit report names the least room left, in px):
rest(top) = (rx, ry) - px the window is larger than what its content asks for (negative: the content is cut;
guiCL_fit.overflow names the cut).
Tracker: collects the rests of a fit module and prints the tightest one at the end (tearDownClass).
settings_keys(): the page keys of the settings window (for settings_fit_base.tab_column_shift).
The same file on every branch that brings it (PRIO 193, P164 S7, P181 - identical, no pick conflict)."""
import re
import sys


def rest(top) -> tuple:
    """ (rx, ry): px the window is larger than its content asks for, in the tab selection shown - the room left
        before the first cut (a notebook asks for its largest page: the tightest tab sets it) """
    top.update_idletasks()
    return (top.winfo_width() - top.winfo_reqwidth(), top.winfo_height() - top.winfo_reqheight())


class Tracker:
    """ add(where, top) for every view measured; line(): the tightest width and height rest with where """

    def __init__(self, name):
        self.name, self.rows = name, []

    def add(self, where, top):
        rx, ry = rest(top)
        self.rows.append((rx, ry, where))
        return rx, ry

    def line(self) -> str:
        if not self.rows:
            return f'{self.name}: nothing measured'
        x = min(self.rows, key=lambda r: r[0])
        y = min(self.rows, key=lambda r: r[1])
        return (f'{self.name}: tightest rest {x[0]} px wide ({x[2]}), {y[1]} px high ({y[2]}), '
                f'{len(self.rows)} views')

    def report(self):
        print('\nFIT-REST ' + self.line(), file=sys.stderr)


def settings_keys() -> list:
    """ the page keys of the settings window (its navigation column), read from its source """
    import inspect
    from gui.settings import guiSettingsMain
    src = inspect.getsource(guiSettingsMain)
    block = src.split('self._win_tab = {', 1)[1].split('}', 1)[0]
    return re.findall(r"^\s*'([^']+)'\s*:", block, re.M)
