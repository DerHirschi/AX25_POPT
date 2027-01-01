"""
PRIO 184 (rest b2, idea.txt line 55, sketch DEV-GUI/SKIZZE_P184_REST.md): the GUI tells the core that the sysop is
there - a key or a mouse button / wheel in any PoPT window (local or remote GUI), at most once a minute, with the
command text.sysop_active (core/text_variant_ui_port). The core sets the station's AFK text variant after afk_min
minutes without it and back to auto with the next one. Fire and forget (ui_access.FIRE_AND_FORGET): no waiting,
nothing shown; a login without the command (an older core, a viewer) is not asked again (ui_access).

    attach(main)    once, after the main window is built (gui/guiMain/guiMain.py)
"""
import time

from cfg.logger_config import logger

COMMAND = 'text.sysop_active'
EVERY_S = 60.0
# no wheel event: the wheel goes through gui_classes/guiCL_wheel only (test_gui_wheel_rule); on X11 the wheel is a
# ButtonPress (4/5) anyway, elsewhere scrolling alone does not count
SEQUENCES = ('<KeyPress>', '<ButtonPress>')


class SysopActive:
    def __init__(self, main, clock=time.monotonic):
        self._main = main
        self._clock = clock
        self._last = None               # None: nothing sent yet - the first input is sent at once
        self.sent = 0

    def on_input(self, _event=None):
        """ any input event of the application; sends at most once per EVERY_S; never raises (a Tk binding) """
        now = self._clock()
        if self._last is not None and now - self._last < EVERY_S:
            return
        self._last = now
        try:
            from gui.guiMain.ui_access import core_call
            if core_call(self._main, COMMAND):
                self.sent += 1
        except Exception as ex:     # noqa: BLE001 - an input must never fail on this
            logger.debug(f'GUI: {COMMAND} not sent: {ex!r}')


def attach(main):
    """ binds the input of every window of the application (bind_all, added to the bindings there) """
    reporter = SysopActive(main)
    win = getattr(main, 'main_win', None)
    if win is None:
        return reporter
    for seq in SEQUENCES:
        try:
            win.bind_all(seq, reporter.on_input, add='+')
        except Exception as ex:     # noqa: BLE001 - a Tk without this event
            logger.debug(f'GUI: {seq} not bound for {COMMAND}: {ex!r}')
    return reporter
