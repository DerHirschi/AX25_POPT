"""
Base for tabs in the settings window (gui/settings/guiSettingsMain.py, K7).

Only the tab level: the window itself is a toplevel (base for toplevels: gui/guiToplevelBase.py,
DEV-GUI). Old tabs keep working without this class; SettingsMain only uses what a tab offers:

    save_config() -> bool       write the form into POPT_CFG; True if something changed.
                                With errors: write nothing, keep self.errors, return False.
    has_changes() -> bool       form differs from POPT_CFG (asked by "Cancel").
    errors                      list of (field, string key, format args), shown by show_errors().
    destroy_win()               close (alias name like every PoPT window).

Values are checked in a Tk-free model per tab (e.g. gui/settings/general_model.py).
"""
from tkinter import ttk

from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from gui.settings.port_settings.common import STATE_SYMBOL, show_state


class SettingsTab(ttk.Frame):
    def __init__(self, tabctl, settings_win=None, **kw):
        ttk.Frame.__init__(self, tabctl, **kw)
        self._settings_win = settings_win
        self._lang = POPT_CFG.get_guiCFG_language()
        self.errors = []
        self._error_label = None

    def _get(self, key: str) -> str:
        return get_strTab(key, self._lang)

    # -------------------------------------------------------------- to override
    def save_config(self) -> bool:
        return False

    def has_changes(self) -> bool:
        return False

    # -------------------------------------------------------------- errors
    def set_error_label(self, label):
        """ ttk.Label that shows the error sentences (one line per error). """
        self._error_label = label

    def error_lines(self) -> list:
        """ Error sentences; args that are string keys (prefix cfg_) are translated first. """
        return [self._get(key).format(*[self._get(arg) if isinstance(arg, str) and arg.startswith('cfg_') else arg
                                         for arg in args])
                for _field, key, args in self.errors]

    def show_errors(self):
        if self._error_label is None:
            return
        lines = self.error_lines()
        if lines:
            # symbol on every line: colour is never the only signal
            show_state(self._error_label, 'down', ('\n' + STATE_SYMBOL['down'] + ' ').join(lines))
        else:
            self._error_label.configure(text='')

    # -------------------------------------------------------------- close
    def destroy_win(self):
        self.destroy()
