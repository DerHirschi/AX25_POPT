"""
Remote GUI (R71): the connect dialog - host, port, TLS, call and the GUI password of one station (core), and the
same dialog again after a lost login (only the password; the window behind it stays, read only).

- The password is taken out of the entry before it goes to the client (login_async / relogin_async) and kept
  nowhere: not in the dialog, the profile file or a log (fern_gui 4.1; no system password store, KOORDINATION R71).
- The client's done comes in its poll(): before the main window exists nobody else polls it, so the dialog polls it
  while it waits (POLL_MS).
- The certificate: unknown at the first connect - the user compares the fingerprint and takes it (pinned per core
  address in the GUI's own file, connect_model.ProfileStore); changed - a warning with both fingerprints, never
  taken silently. After taking it the password is entered again (it was not kept). Logging in again after a lost
  login never takes a certificate: refused only, the pin stays (SECURITY-448 SOLL 1).
- The stored connections (KOORDINATION D8): the host field lists them (choosing one fills host, port, TLS and
  call); "Delete ..." forgets the profile and the pinned fingerprint of the address in the fields after a question
  (connect_model.ProfileStore.remove). The next connect there asks for the certificate again like the first one.
  Not in the dialog after a lost login (that one changes nothing stored).
- One dialog at a time (open_dialog lifts the one that is open). No scroll, its own size.
- N199 (KOORDINATION>GUI-2-129, user 29.12. 03:45): without TLS to a public address (core/ui_port/net/client
  plain_is_public, in a thread - a name is resolved) a warning first: Cancel (default) or Connect, with "remember
  for this target" (PlainConsent, a file next to the profiles); a remembered target asks no more. Only then the
  client with plain_public_ok=True. The password stays in its field until the connect really starts.
Logic in gui/remote_connect/connect_model.py (Tk-free).
"""
import logging
import threading
import tkinter as tk
from tkinter import messagebox, ttk

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from gui.popt_logo import logo_label, set_window_icon
from gui.remote_connect import connect_model as cm

POLL_MS = 50
WRAP = 380
_OPEN = None


class ConnectDialog(tk.Toplevel):
    """ factory(host, port, tls, pin) -> a new client (NetClient interface, GUI>WEB-11); client given: log in again
        on it (relogin_async) - host, port, TLS and call stay as they were (profile). on_connected(client, info,
        profile) once logged in; on_cancel() when closed without """

    def __init__(self, parent, tr, store, factory=None, on_connected=None, client=None, why: str = '',
                 on_cancel=None, profile=None):
        super().__init__(parent)
        self._tr, self._store, self._factory = tr, store, factory
        self._on_connected, self._on_cancel = on_connected, on_cancel
        self._again = client is not None
        self._client = client
        self._waiting = False
        self._done_ok = False
        self._poll_job = None
        self._plain = None              # N199: (key, public) of the last check in this dialog; checking: 'busy'
        self.title(tr('rcon_title_again' if self._again else 'rcon_title'))
        set_window_icon(self)               # PRIO 136: the PoPT logo in the title bar
        self.resizable(False, False)
        try:
            top = parent.winfo_toplevel()
            if top.winfo_viewable():        # --remote: the root is hidden, a transient dialog would be too
                self.transient(top)
        except (tk.TclError, AttributeError):
            pass        # no window to stay on top of: a free dialog
        prof = cm.clean(profile) if profile else store.last_profile()
        self._host = tk.StringVar(self, value=prof.get('host', ''))
        self._port = tk.StringVar(self, value=str(prof.get('port', cm.DEFAULT_PORT)))
        self._tls = tk.BooleanVar(self, value=bool(prof.get('tls')))
        self._call = tk.StringVar(self, value=prof.get('call', ''))
        page = ttk.Frame(self, padding=10)
        page.pack(fill=tk.BOTH, expand=True)
        if self._again:
            ttk.Label(page, text=tr('rcon_again_hint').format(tr(cm.why_key(why))), wraplength=WRAP,
                      justify=tk.LEFT).grid(row=0, column=0, columnspan=2, sticky='w', pady=(0, 6))
            logo = logo_label(page)         # PRIO 136: the login mask shows the logo small in the window
            if logo is not None:
                logo.grid(row=0, column=2, rowspan=4, sticky='ne', padx=(10, 0))
        state = 'disabled' if self._again else 'normal'
        self._host_box = ttk.Combobox(page, textvariable=self._host, width=24, values=store.keys(),
                                      state=state)
        self._host_box.bind('<<ComboboxSelected>>', self._chosen)
        rows = (('rcon_host', self._host_box),
                ('rcon_port', ttk.Entry(page, textvariable=self._port, width=8, state=state)),
                ('', ttk.Checkbutton(page, text=tr('rcon_tls'), variable=self._tls, state=state)),
                ('rcon_call', ttk.Entry(page, textvariable=self._call, width=12, state=state)))
        for i, (key, widget) in enumerate(rows, start=1):
            if key:
                ttk.Label(page, text=tr(key)).grid(row=i, column=0, sticky='w', padx=(0, 6), pady=1)
            widget.grid(row=i, column=1, sticky='w', pady=1)
        ttk.Label(page, text=tr('rcon_password')).grid(row=5, column=0, sticky='w', padx=(0, 6), pady=1)
        self._pw = ttk.Entry(page, show='•', width=24)
        self._pw.grid(row=5, column=1, sticky='w', pady=1)
        # N199 SOLL (SECURITY>GUI-2-27): a target remembered without TLS says so, with "Forget" (only while it is)
        self._plain_row = ttk.Frame(page)
        ttk.Label(self._plain_row, text=tr('rcon_plain_known'), wraplength=WRAP - 110, justify=tk.LEFT).pack(
            side=tk.LEFT)
        ttk.Button(self._plain_row, text=tr('rcon_plain_forget'), command=self.forget_plain).pack(side=tk.LEFT,
                                                                                                  padx=(8, 0))
        self._state = ttk.Label(page, text='', foreground='firebrick', wraplength=WRAP, justify=tk.LEFT)
        self._state.grid(row=7, column=0, columnspan=2, sticky='w', pady=(6, 0))
        buttons = ttk.Frame(page)
        buttons.grid(row=8, column=0, columnspan=2, sticky='e', pady=(8, 0))
        self._send_btn = ttk.Button(buttons, text=tr('rcon_connect'), command=self.send)
        self._send_btn.pack(side=tk.RIGHT)
        ttk.Button(buttons, text=tr('rcon_cancel'), command=self.destroy).pack(side=tk.RIGHT, padx=(0, 6))
        self._delete_btn = ttk.Button(buttons, text=tr('rcon_delete'), command=self.delete)
        if not self._again:
            self._delete_btn.pack(side=tk.LEFT, padx=(0, 18))
            for var in (self._host, self._port):
                var.trace_add('write', lambda *_a: self._show_delete())
            self._show_delete()
        self.bind('<Return>', lambda _e: self.send())
        self.bind('<Escape>', lambda _e: self.destroy())
        self.bind('<Destroy>', self._gone, add='+')
        self._pw.focus_set()

    # ------------------------------------------------------------------ sending
    def profile(self) -> dict:
        return {'host': self._host.get().strip(), 'port': self._port.get().strip(), 'tls': self._tls.get(),
                'call': self._call.get().strip().upper()}

    def _key(self) -> str:
        """ the core address of the fields, '' while they name none """
        try:
            return cm.key_of(self._host.get(), int(self._port.get().strip()))
        except ValueError:
            return ''

    def _chosen(self, _event=None):
        """ a stored connection chosen in the host list (its key): its fields """
        key = self._host.get().strip()
        if not self._store.has(key):
            return
        prof = cm.profile_of(self._store, key)
        self._host.set(prof['host'])
        self._port.set(str(prof['port']))
        self._tls.set(bool(prof['tls']))
        self._call.set(prof['call'])
        self._pw.focus_set()

    def _show_delete(self):
        try:
            self._delete_btn.state(['!disabled'] if self._store.has(self._key()) else ['disabled'])
        except tk.TclError:
            pass        # the dialog goes: nothing to show
        self._show_plain()

    # ------------------------------------------------------------------ N199 SOLL: forget a remembered target
    def _target(self):
        """ (host, port) of the fields, None while they name none """
        try:
            host, port = self._host.get().strip(), int(self._port.get().strip())
        except (ValueError, tk.TclError):
            return None
        return (host, port) if host else None

    def plain_known(self) -> bool:
        target = self._target()
        consent = cm.plain_consent(self._store) if target else None
        try:
            return bool(consent is not None and consent.known(*target))
        except Exception:       # noqa: BLE001 - not readable: nothing remembered
            return False

    def _show_plain(self):
        try:
            if not self._again and self.plain_known():
                self._plain_row.grid(row=6, column=0, columnspan=2, sticky='w', pady=(6, 0))
            else:
                self._plain_row.grid_remove()
        except (tk.TclError, AttributeError):
            pass        # the dialog goes / not built yet

    def _forget_target(self, target=None) -> bool:
        target = target or self._target()
        consent = cm.plain_consent(self._store) if target else None
        if consent is None:
            return False
        try:
            if not consent.known(*target):
                return False
            consent.forget(*target)
        except Exception as ex:     # noqa: BLE001 - not written: it stays remembered
            logger.warning(f'Remote GUI: target not forgotten ({type(ex).__name__})')
            return False
        return True

    def forget_plain(self):
        """ the button: the next connect without TLS to this target warns again """
        if self._forget_target():
            self.say('rcon_plain_forgotten')
        self._show_plain()

    def delete(self):
        """ KOORDINATION D8: the stored profile and TLS pin of the address in the fields, after a question """
        key = self._key()
        if self._again or self._waiting or not self._store.has(key):
            return False
        text = self._tr('rcon_delete_ask').format(key)
        if self._store.pin_of(key):
            text += '\n\n' + self._tr('rcon_delete_pin')
        if not messagebox.askyesno(self._tr('rcon_delete_title'), text, icon='warning', default='no', parent=self):
            return False
        self._store.remove(key)
        self._save()
        self._forget_target()           # N199 SOLL: with the profile its consent without TLS
        self._host_box.configure(values=self._store.keys())
        self._show_delete()
        self.say('rcon_deleted', key)
        return True

    def say(self, key: str, *args):
        text = '' if not key else self._tr(key).format(*args) if args else self._tr(key)
        self._state.configure(text=text)

    def send(self):
        if self._waiting:
            return
        prof = self.profile()
        errors = cm.check(prof)
        if errors:
            self.say(errors[0][1])
            return
        if not self._pw.get():
            return
        key = cm.key_of(prof['host'], prof['port'])
        public = False
        if not self._again and cm.plain_may_warn(prof):
            if self._plain == 'busy':
                return
            if not (isinstance(self._plain, tuple) and self._plain[0] == key):
                self._check_plain(prof, key)        # N199: first the check, the password stays in its field
                return
            public = self._plain[1]
        self._plain = None
        password = self._pw.get()
        self._pw.delete(0, tk.END)          # out of the widget before it leaves
        try:
            if self._again:
                self._client.relogin_async(password, self._came)
            else:
                extra = {'plain_public_ok': True} if public else {}     # N199: only after the warning
                self._client = self._factory(prof['host'], int(prof['port']), bool(prof['tls']),
                                             self._store.pin_of(key) or None, **extra)
                self._client.login_async(prof['call'], password, self._came)
        except Exception as ex:     # noqa: BLE001 - a client that cannot even start: said, nothing kept
            log_throttled(logger, logging.WARNING, 'rcon_start',
                          f'Remote GUI: connect not started: {type(ex).__name__}')
            self.say('rcon_err_other')
            return
        finally:
            del password
        self._waiting = True
        self._send_btn.state(['disabled'])
        self.say('rcon_connecting')
        self._poll_job = self.after(POLL_MS, self._poll)    # done never inside send()

    # ------------------------------------------------------------------ N199: without TLS to a public address
    def _check_plain(self, prof: dict, key: str):
        """ plain_is_public in a thread (a name blocks while it resolves), the answer in the Tk thread """
        self._plain = 'busy'
        self._send_btn.state(['disabled'])
        self.say('rcon_plain_checking')
        got = []
        host, port = prof['host'], int(prof['port'])
        threading.Thread(target=lambda: got.append(cm.plain_is_public(host, port)), name='rcon-plain-check',
                         daemon=True).start()
        self._plain_wait(got, prof, key)

    def _plain_wait(self, got: list, prof: dict, key: str):
        try:
            if not self.winfo_exists():
                return
            if not got:
                self.after(POLL_MS, lambda: self._plain_wait(got, prof, key))
                return
        except tk.TclError:
            return                      # the dialog went
        self._send_btn.state(['!disabled'])
        self.say('')
        public = bool(got[0])
        if public and not self._plain_confirmed(prof, key):
            self._plain = None
            self.say('rcon_plain_cancelled')
            return
        self._plain = (key, public)
        self.send()

    def _plain_confirmed(self, prof: dict, key: str) -> bool:
        """ remembered for this target, or the warning answered with Connect (remember: kept for next time) """
        consent = cm.plain_consent(self._store)
        host, port = prof['host'], int(prof['port'])
        try:
            if consent is not None and consent.known(host, port):
                return True
        except Exception:       # noqa: BLE001 - not readable: the warning comes
            pass
        go, remember = plain_warning(self, self._tr, key)
        if go and remember and consent is not None:
            try:
                consent.remember(host, port)
            except Exception as ex:     # noqa: BLE001 - not kept: the warning comes again next time
                logger.warning(f'Remote GUI: target not remembered ({type(ex).__name__})')
        log_throttled(logger, logging.WARNING if go else logging.INFO, ('rcon_plain', go),
                      'Remote GUI: without TLS to a public address - ' + ('connect after the warning' if go
                                                                         else 'cancelled at the warning'))
        return bool(go)

    def _poll(self):
        self._poll_job = None
        if not self._waiting:
            return
        try:
            self._client.poll()
        except Exception as ex:     # noqa: BLE001 - a broken client ends with its own done; never a Tk error
            logger.debug(f'Remote GUI: poll: {type(ex).__name__}')
        if self._waiting:
            try:
                self._poll_job = self.after(POLL_MS, self._poll)
            except tk.TclError:
                pass                # the dialog went

    def _came(self, ok, error='', info=None):
        self._waiting = False
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        self._send_btn.state(['!disabled'])
        info = info if isinstance(info, dict) else {}
        prof = self.profile()
        key = cm.key_of(prof['host'], prof['port'])
        if ok:
            self._store.put(prof)
            self._save()
            if prof.get('tls'):
                self._forget_target()   # N199 SOLL: with TLS on the consent without TLS is not needed any more
            self._done_ok = True
            client, on_connected = self._client, self._on_connected
            self.destroy()
            if callable(on_connected):
                on_connected(client, info, cm.clean(prof))
            return
        kind = cm.error_kind(error)
        log_throttled(logger, logging.INFO, ('rcon_login', kind), f'Remote GUI: login refused: {kind}')
        if kind in ('cert_unknown', 'cert_changed'):
            self._certificate(kind, key, info.get('fingerprint', ''))
            return
        if kind == 'refused_host':      # PRIO 135: the name of the field to fill in at the station
            self.say(cm.error_key(error), self._tr('rgui_f_hosts'))
            return
        self.say(cm.error_key(error))

    def _certificate(self, kind: str, key: str, fingerprint: str):
        if self._again:
            # SECURITY-448 SOLL 1: another certificate after a lost login is what a man in the middle looks like -
            # refused only, the pin stays; taking a new one is the plain connect dialog with a new client
            self.say('rcon_err_cert_again')
            return
        fp = cm.norm_fingerprint(fingerprint)
        if not fp:
            self.say('rcon_err_other')
            return
        if kind == 'cert_unknown':
            text = self._tr('rcon_cert_new').format(key, cm.show_fingerprint(fp))
            take = messagebox.askyesno(self._tr('rcon_cert_title'), text, default='no', parent=self)
        else:
            text = self._tr('rcon_cert_changed').format(key, cm.show_fingerprint(self._store.pin_of(key)),
                                                        cm.show_fingerprint(fp))
            take = messagebox.askyesno(self._tr('rcon_cert_title'), text, icon='warning', default='no', parent=self)
        if not take:
            self.say(cm.error_key(kind == 'cert_unknown' and 'CertUnknown' or 'CertChanged'))
            return
        self._store.set_pin(key, fp)
        self._save()
        self._show_delete()
        self._close_client()            # the next try makes a new client with the pin
        self.say('rcon_cert_taken')

    def _save(self):
        try:
            self._store.save()
        except OSError as ex:
            logger.warning(f'Remote GUI: connection data not kept ({type(ex).__name__})')

    # ------------------------------------------------------------------ closing
    def _close_client(self):
        client, self._client = self._client, None
        if client is not None:
            try:
                client.close()
            except Exception as ex:     # noqa: BLE001 - it ends anyway
                logger.debug(f'Remote GUI: close: {type(ex).__name__}')

    def _gone(self, event=None):
        if event is not None and event.widget is not self:
            return
        global _OPEN
        if _OPEN is self:
            _OPEN = None
        self._waiting = False
        job, self._poll_job = self._poll_job, None
        if job is not None:
            try:
                self.after_cancel(job)
            except tk.TclError:
                pass    # the job ran or Tk is gone: nothing to cancel
        if self._done_ok:
            return
        if not self._again:
            self._close_client()        # a new connect that did not get through
        if callable(self._on_cancel):
            self._on_cancel()


def plain_warning(parent, tr, target: str) -> tuple:
    """ N199: the warning before a connect without TLS to a public address -> (connect, remember for this target);
        Cancel (default, Escape, closing) -> (False, False). Modal over the connect dialog, no scroll """
    win = tk.Toplevel(parent)
    win.title(tr('rcon_plain_title'))
    win.resizable(False, False)
    try:
        win.transient(parent)
    except tk.TclError:
        pass
    answer = [False]
    remember = tk.BooleanVar(win, value=False)
    page = ttk.Frame(win, padding=12)
    page.pack(fill=tk.BOTH, expand=True)
    ttk.Label(page, text=tr('rcon_plain_warn').format(target), wraplength=WRAP, justify=tk.LEFT,
              foreground='firebrick').grid(row=0, column=0, columnspan=2, sticky='w')
    ttk.Checkbutton(page, text=tr('rcon_plain_remember'), variable=remember).grid(row=1, column=0, columnspan=2,
                                                                                  sticky='w', pady=(8, 0))
    buttons = ttk.Frame(page)
    buttons.grid(row=2, column=0, columnspan=2, sticky='e', pady=(10, 0))

    def go():
        answer[:] = [True, bool(remember.get())]
        win.destroy()
    ttk.Button(buttons, text=tr('rcon_plain_go'), command=go).pack(side=tk.RIGHT)
    cancel = ttk.Button(buttons, text=tr('rcon_cancel'), command=win.destroy)
    cancel.pack(side=tk.RIGHT, padx=(0, 6))
    win.bind('<Escape>', lambda _e: win.destroy())
    cancel.focus_set()                  # Cancel is the default (the focus): Space on it cancels
    try:
        win.grab_set()
    except tk.TclError:
        pass
    parent.wait_window(win)
    return (True, answer[1]) if answer[0] else (False, False)


def open_dialog(parent, tr, store, **kw):
    """ the connect dialog, or the one open brought to the front """
    global _OPEN
    try:
        if _OPEN is not None and _OPEN.winfo_exists():
            _OPEN.lift()
            return _OPEN
    except tk.TclError:
        pass            # the old dialog is gone: a new one below
    _OPEN = ConnectDialog(parent, tr, store, **kw)
    return _OPEN
