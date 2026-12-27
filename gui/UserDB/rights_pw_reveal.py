"""
Fern-GUI S4 secret_read, pilot window (KOORDINATION>GUI-213 F3): the SYS password of the rights tab over the
network. The core answers userdb.access there with auth_password '***' (core/ui_port/leaks.REDACTED). The tab's
"show" box then asks once more with reveal (UserDbAccess.reveal_access) and puts the clear value into the field -
held by a SecretHold only: masked again after HOLD_S, when the focus leaves the User-DB window, on closing and when
another entry is loaded. A field still showing '***' is never sent as the password (unchanged). StepUpRequired:
the step-up dialog, then asked again. Locally nothing changes (the value comes clear, "show" only unmasks).
Tk thread only.
"""
import logging

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from core.ui_port.leaks import REDACTED
from gui.gui_classes.secret_view import SecretHold, bind_mask, error_kind

KEY = 'sys_pw'


class SysPwReveal:
    """ tab: the rights tab (GUI_PRP_Rights); its _pw_var, _loaded_pw, _show_pw_var, pw_entry, _current_entry """

    def __init__(self, tab, user_db, owner, tr):
        self._tab, self._udb, self._owner, self._tr = tab, user_db, owner, tr
        self.hold = SecretHold(on_mask=self._masked)
        self._stop = None
        self._ticket = 0
        self._shown = None              # the revealed value as put into the field (None: masked)

    @property
    def remote(self) -> bool:
        from gui.guiMain import ui_access
        return ui_access.remote(self._owner)

    def masked_value(self) -> bool:
        """ the field holds the network mark, not a password """
        return self._tab._pw_var.get() == REDACTED

    def show(self):
        """ the "show" box was ticked: over the network, ask for the clear value """
        from gui.guiMain import ui_access
        if not self.remote or not self.masked_value() or self._ticket or not ui_access.may_reveal(self._owner):
            return                      # below admin over the network the core refuses reveal: never asked
        entry = getattr(self._tab, '_current_entry', None)
        call = getattr(entry, 'call_str', '')
        if not call:
            return
        self._ticket = self._udb.reveal_access(call, lambda ok, error='', value=None: self._came(call, ok, error,
                                                                                              value))
        if not self._ticket:
            self._untick()

    def _came(self, call, ok, error, value):
        self._ticket = 0
        tab = self._tab
        try:
            if not tab.winfo_exists():
                return                  # closed meanwhile: the value is dropped
        except Exception:     # noqa: BLE001 - TclError: no Tk any more
            return
        if getattr(getattr(tab, '_current_entry', None), 'call_str', None) != call or not self.masked_value():
            return                      # another entry, or the field was edited meanwhile
        if not ok:
            log_throttled(logger, logging.WARNING, 'rights_pw_reveal',
                          f"Rights tab: SYS password of {call} not revealed: {str(error).split(':')[0]}")
            self._untick()
            from gui.gui_classes.step_up_dialog import reveal_refused
            reveal_refused(tab, self._owner, error_kind(error), self.show_again, self._tr)
            return
        pw = str((value or {}).get('auth_password') or '') if isinstance(value, dict) else ''
        if pw == REDACTED:
            self._untick()
            return
        self.hold.put(KEY, pw)
        self._shown = pw
        tab._loaded_pw = pw
        tab._pw_var.set(pw)
        if self._stop is None:
            self._stop = bind_mask(tab.winfo_toplevel(), self.hold)

    def show_again(self):
        """ after the step-up: tick and ask again (O9: a new request) """
        self._tab._show_pw_var.set(True)
        self._tab._toggle_pw()

    def hide(self):
        """ the box was unticked: mask now """
        self.hold.forget(KEY)

    def reset(self):
        """ another entry is loaded: what was revealed goes """
        self.hold.forget(KEY)
        self._shown = None

    def _masked(self, _keys):
        tab, shown = self._tab, self._shown
        self._shown = None
        try:
            if not tab.winfo_exists():
                return
        except Exception:     # noqa: BLE001 - TclError: no Tk any more
            return
        if shown is None:
            return
        tab._loaded_pw = REDACTED       # unchanged stays unchanged: the mark is never sent
        if tab._pw_var.get() == shown:  # not edited: the field masked again
            tab._pw_var.set(REDACTED)
        self._untick()

    def _untick(self):
        tab = self._tab
        tab._show_pw_var.set(False)
        tab.pw_entry.config(show='*')


__all__ = ['SysPwReveal', 'KEY']
