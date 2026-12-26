"""
First start with the GUI (DEV-Wizard S2): wizard W1 (core/wizard/first_start.py) in the generic Tk
display. Replaces setup_wizard/wguiSetup_app.SetupWizardAPP in PoPT.py.

Runs before the main window and before the core (own tk.Tk + mainloop, like the old wizard).
Cancel writes nothing and does not mark the setup as done: the wizard shows up again on the next
start (plan W1). The theme is previewed live; it is saved only with 'Finish'.
"""
import os
import tkinter as tk
from tkinter import ttk

from cfg.constant import STYLES_AWTHEMES, STYLES_AWTHEMES_PATH, STYLES_BULD_IN_LINUX, STYLES_BULD_IN_WIN
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
import core.wizard.first_start as first_start
from core.wizard.model import WizardRun
from fnc.os_fnc import is_linux


def available_themes(cur_theme: str) -> list:
    themes = list(STYLES_BULD_IN_LINUX if is_linux() else STYLES_BULD_IN_WIN)
    if os.path.exists(STYLES_AWTHEMES_PATH):    # cfg.cfg_fnc.exist_awthemes_path (GUI's own theme files)
        themes += list(STYLES_AWTHEMES)
    if cur_theme and cur_theme not in themes:
        themes.insert(0, cur_theme)
    return themes


def apply_theme(win, theme_name: str) -> str:
    """ ttk theme like the old wizard / main window (awthemes need their Tcl package). """
    style = ttk.Style(win)
    try:
        if theme_name in STYLES_AWTHEMES:
            style.tk.call('lappend', 'auto_path', STYLES_AWTHEMES_PATH)
            style.tk.call('package', 'require', 'awthemes')
            style.tk.call('::themeutils::setHighlightColor', theme_name, '#007000')
            style.tk.call('package', 'require', theme_name)
        style.theme_use(theme_name)
        return theme_name
    except tk.TclError as ex:
        logger.warning(f'Wizard: theme {theme_name} not available ({ex})')
        style.theme_use('default')
        return 'default'


class _FirstStartWindow:
    """ Builds the run, shows the window, remembers the result. """

    def __init__(self, stop_request=None):
        from gui.wizard.tk_wizard import WizardWindow
        cur_theme = POPT_CFG.get_guiCFG_style_name()
        wizard = first_start.build(themes=available_themes(cur_theme), cur_theme=cur_theme,
                                   cur_lang=POPT_CFG.get_guiCFG_language(),
                                   cur_locator=POPT_CFG.get_guiCFG_locator() or '',
                                   cur_qth=POPT_CFG.get_guiCFG_qth() or '',
                                   has_ports=first_start.has_ports())
        self.run = WizardRun(wizard)
        self.window = None
        WizardWindow(self.run, master=None, lang_key='lang', lang=POPT_CFG.get_guiCFG_language(),
                     theme_fnc=self._theme, on_close=self._closed, cancel_text_key='wz_cancel_ask_first',
                     before_show=self._before_show, stop_request=stop_request)

    def _before_show(self, window):
        self.window = window
        apply_theme(window.win, self.run.get('theme') or 'default')

    def _theme(self, name):
        if self.window is not None:
            apply_theme(self.window.win, name)

    def _closed(self, run):
        if run.finished:
            logger.info('First start wizard: setup saved')
        else:
            logger.info('First start wizard: cancelled, nothing saved (asked again on the next start)')


def run_first_start(stop_request=None) -> bool:
    """ Shows the first start wizard. True if the setup was saved. stop_request: core.headless.ShutdownRequest,
        Ctrl+C / SIGTERM close the wizard like cancel (R53) """
    app = _FirstStartWindow(stop_request)
    return bool(app.run.finished and all(r.ok for r in app.run.results))
