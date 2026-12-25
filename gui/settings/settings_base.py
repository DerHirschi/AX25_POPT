"""
Base for tabs in the settings window (gui/settings/guiSettingsMain.py, K7).

Only the tab level: the window itself is a toplevel (base for toplevels: gui/guiToplevelBase.py,
DEV-GUI). Old tabs keep working without this class; SettingsMain only uses what a tab offers:

    save_config() -> bool       write the form into POPT_CFG; True if something changed.
                                With errors: write nothing, keep self.errors, return False.
    has_changes() -> bool       form differs from POPT_CFG (asked by "Cancel").
    errors                      list of (field, string key, format args), shown by show_errors().
    destroy_win()               close (alias name like every PoPT window).

PRIO 17 P1b: a tab may take a config source (gui/settings/cfg_source.py, keyword source=). Without one it
is POPT_CFG as before. With a remote source (PRP admin) save_config() never writes; remote_changes()
gives {config path: new value} of what the user changed.

Values are checked in a Tk-free model per tab (e.g. gui/settings/general_model.py).
"""
from tkinter import ttk

from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from gui.settings.cfg_source import LocalCfgSource
from gui.settings.port_settings.common import STATE_SYMBOL, show_state


class SettingsTab(ttk.Frame):
    def __init__(self, tabctl, settings_win=None, source=None, **kw):
        ttk.Frame.__init__(self, tabctl, **kw)
        self._settings_win = settings_win
        self._src = source if source is not None else LocalCfgSource(None)
        self._remote = bool(getattr(self._src, 'remote', False))
        # without a source exactly as before (POPT_CFG of this module)
        self._lang = self._src.language() if source is not None else POPT_CFG.get_guiCFG_language()
        self.errors = []
        self._error_label = None

    def _get(self, key: str) -> str:
        return get_strTab(key, self._lang)

    def cfg_view(self):
        """ R58 (S2 ratchet POPT_CFG_read): the config to read - the main window's mirror (cfg/cfg_mirror.py, reading
        methods as POPT_CFG), without one a local mirror on this page module's POPT_CFG. The copy may be shared
        with other readers: never change it in place (dict(...) / copy first). """
        from gui.settings.cfg_write import mirror_of
        return mirror_of(self)

    def _get_optional(self, key: str) -> str:
        """ text of an optional key (a tooltip only some fields have): '' if there is none, no WARNING -
        a missing optional key is normal, not a missing translation (logscan r42 smoke) """
        text = get_strTab(key, self._lang, warning=False)
        return '' if text == key else text

    # -------------------------------------------------------------- to override
    def save_config(self) -> bool:
        return False

    def has_changes(self) -> bool:
        return False

    def remote_changes(self) -> tuple:
        """ P1b, remote source only: ({config path: new value}, errors); a tab without it offers no form """
        return {}, []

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
