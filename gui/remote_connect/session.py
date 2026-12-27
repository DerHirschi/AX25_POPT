"""
Remote GUI (R71): one logged-in connection to a station as the main window sees it - Tk-free.

RemoteSession follows the client's event client_state {state, why, since, remote_system} (GUI>WEB-11 / WEB>GUI-9),
keeps role, remote_system and the server address, and tells the window (on_change(session)) whenever the status
line entry or the read-only mark must change. state lost = the login is gone (the token died with the control
connection, password_changed, remote_off, idle, max): the window stays and only shows, the status line marks it
disconnected, and a click on it opens the connect dialog again for the password (KOORDINATION R71). events_lost
heals itself in the client without a password.

How a session starts is not here: `PoPT.py --remote` (remote_start.py; the menu item of a local PoPT starts that as
a second process, remote_launch.py - KOORDINATION R71, N183) builds the client with the connect dialog and hands it
in (start()).
"""
from cfg.logger_config import logger
from gui.gui_classes.ui_subscribe import subscribe_or_none
from gui.remote_connect import connect_model as cm

EVENT = 'client_state'


class RemoteSession:
    def __init__(self, client, profile, info=None, on_change=None):
        info = info if isinstance(info, dict) else {}
        self.client = client
        self.profile = cm.clean(profile)
        self.on_change = on_change
        self.role = str(info.get('role') or getattr(client, 'role', '') or 'viewer')
        self.remote_system = info.get('remote_system')
        self.server = cm.key_of(self.profile['host'], self.profile['port'])
        self.warn = str(info.get('warn') or '')                 # other PoPT version at the core (login info)
        self.popt_ver = str(info.get('popt_ver') or '')
        self.state = 'connected'
        self.why = ''
        self._sub = None

    def start(self):
        """ follow the client's state (its events come in the GUI thread, from its poll()) """
        # S3.4b point 6: the shared subscription helper, no direct client call here (tests/test_s34b ratchet);
        # without the event the entry stays as it was logged in (the helper logs why, throttled)
        self._sub = subscribe_or_none(self.client, self._on_event, [EVENT], 'remote_session')
        self._changed()
        return self

    def _on_event(self, kind, fields):
        if kind != EVENT or not isinstance(fields, dict):
            return
        state = fields.get('state')
        if state not in cm.STATES:
            return
        self.state = state
        self.why = str(fields.get('why') or '') if state == 'lost' else ''
        if 'remote_system' in fields:
            self.remote_system = fields.get('remote_system')
        self._changed()

    def logged_in_again(self, info=None):
        """ the connect dialog got the login back (relogin_async on the same client) """
        info = info if isinstance(info, dict) else {}
        from gui.guiMain.ui_access import forget_login
        forget_login(self.client)       # nothing of the login before is taken for this one (R72 hunt)
        if info.get('role'):
            self.role = str(info['role'])
        if 'remote_system' in info:
            self.remote_system = info.get('remote_system')
        self.state, self.why = 'connected', ''
        self._changed()

    @property
    def read_only(self) -> bool:
        return cm.read_only(self.state)

    @property
    def asks_password(self) -> bool:
        return cm.asks_password(self.state, self.why)

    def status(self, tr) -> tuple:
        short, full = cm.status_text(tr, self.state, self.profile['call'], self.role, self.remote_system, self.server)
        if self.state == 'lost':
            full += '\n' + tr(cm.why_key(self.why))        # R72 hunt: why it ended (cert_changed asks no password)
        if self.warn:
            full += '\n' + tr('rcon_warn_version').format(self.popt_ver or self.warn)
        return short, full

    def close(self):
        """ the user's own logout (the window closes or another station is chosen) """
        self.state = 'closed'
        sub, self._sub = self._sub, None
        try:
            if sub is not None:
                self.client.unsubscribe(sub)
            self.client.close()
        except Exception as ex:     # noqa: BLE001 - it ends anyway
            logger.debug(f'Remote GUI: close: {type(ex).__name__}')
        self._changed()

    def _changed(self):
        if callable(self.on_change):
            try:
                self.on_change(self)
            except Exception as ex:     # noqa: BLE001 - the window's display must not stop the client
                logger.error(f'Remote GUI: status display: {type(ex).__name__}: {ex}')
