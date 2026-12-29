"""
gui/guiMain/core_cfg_area.py: one area of the core's config for a small dialog - read from the core, written to
the core (R67, KOORDINATION after the GUI-2 hunt "stale local copy").

Before, the dialogs of the route audit, the MH limits and the statistics got the live POPT_CFG handed in and read
and wrote it directly. With the GUI in the core's process that is the same object; with a remote GUI it is the
config file of the GUI's computer: the dialog showed values that look right but are not the core's, and Save
changed only that file - the core never got it, and nothing said so.

    area = CoreCfgArea(owner, 'stat_compaction')    # owner: the window (it reaches the main window's client)
    area.read(done)              # cfg.get over query_async, never waits; done(ok) in a later Tk round
    area.value, area.version     # the core's value (plain config, from_wire) and its version; None before
    area.save(new, done)         # cfg.set with base_version = the version read; then read again; done(ok, error)
                                 # (also after StaleVersion: read again, then done(False, 'StaleVersion: ...'))

Rules:
  * Nothing is read from or written to a local config. Without an answer of the core (no client, refused, gone)
    value stays None, ready is False and save() refuses at once with the reason - the dialog keeps Save off.
  * save() sends the version that was read: if the core (or another GUI, the web, the console) changed the area
    meanwhile, cfg.set answers 'StaleVersion: ...' and nothing is written.
  * Each done is called exactly once, in the Tk thread (the collector's drain), also for a closed dialog: the
    caller checks its widget.
Tk thread only; standard library and the GUI's ui_access only.
"""
import logging

from cfg.cfg_mirror import from_wire, to_wire
from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from core.ui_port.call_book import RESULT_UNKNOWN
from gui.guiMain import ui_access
from gui.guiMain.ask_again import AskAgain, after_again

NO_CORE = ui_access.NO_CONNECTION       # 'no connection to the core'
BAD_ANSWER = 'unexpected answer of cfg.get'
STALE = 'StaleVersion'                  # cfg.set refused: the area changed since it was read
UNKNOWN = RESULT_UNKNOWN                # PRIO 98 (fern_gui.md 5.2a): no answer - the core may have taken it


class CoreCfgArea:
    def __init__(self, owner, area: str):
        self._owner = owner
        self.area = area
        self.value = None               # the core's value of the area (None: not read, or not readable)
        self.version = None
        self.epoch = None               # PRIO 172: the core's epoch of the read (cfg.set from the net sends it)
        self.error = NO_CORE            # why value is None; '' once read

    @property
    def ready(self) -> bool:
        """ the core's value is there: the dialog may save """
        return self.version is not None

    def read(self, done=None) -> int:
        """ cfg.get of the area without waiting; done(ok) follows once. The ticket, 0 if not sent (done(False)
        was called then) """
        def answer(ok, error, got):
            if ok and isinstance(got, dict) and isinstance(got.get('version'), int):
                self.value, self.version, self.error = from_wire(got.get('value')), got['version'], ''
                self.epoch = got.get('epoch') if isinstance(got.get('epoch'), str) else None
            else:
                self.error = BAD_ANSWER if ok else str(error or NO_CORE)
                log_throttled(logger, logging.WARNING, ('core_cfg_area_read', self.area),
                              f"GUI: config area {self.area!r} not readable from the core: {self.error}")
            if done is not None:
                done(self.ready)

        ticket = ui_access.core_query_async(self._owner, 'cfg.get', answer, area=self.area)
        if not ticket:
            self.error = NO_CORE
            log_throttled(logger, logging.WARNING, ('core_cfg_area_read', self.area),
                          f"GUI: config area {self.area!r} not read: {NO_CORE}")
            if done is not None:
                done(False)
        return ticket

    def save(self, value, done) -> int:
        """ cfg.set of the whole area against the version read, then read again; done(ok, error) once. The job
        id, 0 if not sent (done(False, reason) was called then) """
        if not self.ready:
            done(False, self.error or NO_CORE)
            return 0

        def answer(ok, error):
            if not ok:
                text = str(error or NO_CORE)
                log_throttled(logger, logging.WARNING, ('core_cfg_area_save', self.area),
                              f"GUI: config area {self.area!r} not saved: {text}")
                if text.startswith(STALE) or text.startswith(UNKNOWN):
                    # R67 (Testwache): the core's value and version read again first; PRIO 98: also when unknown
                    self.read(lambda _ok: done(False, text))
                else:
                    done(False, text)
                return
            self.read(lambda _ok: done(True, ''))

        extra = {'epoch': self.epoch} if self.epoch is not None else {}     # PRIO 172: the core of the read
        job, why = ui_access.core_call_then_try(self._owner, 'cfg.set', answer, area=self.area, value=to_wire(value),
                                                base_version=int(self.version), **extra)
        if not job:
            done(False, why or NO_CORE)         # R71: the core's refusal (its argument check), not 'no connection'
        return job


def stale_text(tr, error) -> str:
    """ what a dialog says after StaleVersion (its tr; the core's text without one or a tr without the key) """
    try:
        return str(tr('cfg_area_stale')) if callable(tr) else str(error)
    except (KeyError, IndexError):     # a table of its own (tests, tools) without cfg/string_tab_config
        return str(error)


def unknown_text(tr, area: str, error) -> str:
    """ what a dialog says after a save whose result is unknown (the core's text without a tr or the key) """
    try:
        return str(tr('cfg_result_unknown')).format(area) if callable(tr) else str(error)
    except (KeyError, IndexError):     # a table of its own (tests, tools) without cfg/string_tab_config
        return str(error)


def _alive(widget) -> bool:
    try:
        return bool(widget.winfo_exists())
    except Exception:       # noqa: BLE001 - TclError of a destroyed widget, or no Tk any more
        return False


class AreaDialog:
    """ mixin of a small tk.Toplevel dialog over one core config area: Save stays off until the core's value is
    there, _area_fill(value) puts it into the fields; _area_save(value) sends it and closes the dialog when the
    core took it (else it stays open, the reason in save_result and the log).

        self._area_start(owner, CFG_KEY, save_button)       # at the end of __init__
        def _area_fill(self, value): ...                    # the core's value (None: the area is not there yet)
        def save(self): self._area_save(new_value, after=optional_callable)
    """
    area = None
    save_result = None                  # (ok, error) of the last save, once the core answered
    _area_tr = None
    _area_note = None                   # the line that says why the save was refused (made when needed)

    def _area_start(self, owner, area: str, save_button, tr=None):
        """ tr: the dialog's text function, for the line after a refused save """
        self.area = CoreCfgArea(owner, area)
        self._area_tr = tr
        self._area_button = save_button
        self._area_again = AskAgain()
        save_button.state(['disabled'])
        self.area.read(self._area_read)

    def _area_read(self, ok):
        if not _alive(self):
            return
        if not ok:
            # NETMAP-LEER (R73): no answer (timeout, refusal, no connection) - read again later, Save stays off
            # until the core's value is there (before: never read again, Save off until the dialog was reopened)
            after_again(self, self._area_again, lambda: self.area.read(self._area_read))
            return
        self._area_again.answered()
        self._area_fill(self.area.value)
        self._area_button.state(['!disabled'])

    def _area_fill(self, value):
        raise NotImplementedError

    def _area_say(self, text: str):
        """ a line at the foot of the dialog (not modal) """
        import tkinter as tk
        from tkinter import ttk
        if not isinstance(self, tk.Misc):
            return
        try:
            if self._area_note is None:
                self._area_note = ttk.Label(self, wraplength=400, justify=tk.LEFT, foreground='#b03030')
                self._area_note.pack(side=tk.BOTTOM, fill=tk.X, padx=10, pady=(0, 8))
            self._area_note.configure(text=text)
        except tk.TclError:
            pass                        # closed meanwhile

    def _area_save(self, value, after=None) -> int:
        def done(ok, error):
            self.save_result = (ok, error)
            if not ok:
                if str(error or '').startswith((STALE, UNKNOWN)) and _alive(self):
                    # R67 (Testwache): changed elsewhere meanwhile - CoreCfgArea read the core's values and version
                    # again: into the fields, Save on again, and the user is told (before: every Save stale).
                    # PRIO 98: no answer - result unknown, the same: the core's state into the fields
                    self._area_say(stale_text(self._area_tr, error) if str(error).startswith(STALE)
                                   else unknown_text(self._area_tr, self.area.area, error))
                    self._area_read(self.area.ready)
                return
            if callable(after):
                after()
            if _alive(self):
                self.destroy()
        return self.area.save(value, done)
