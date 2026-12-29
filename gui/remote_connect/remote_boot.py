"""
Remote GUI (R71): the stand-in of gui/guiMain/core_boot.CoreBoot when the main window runs without a core of its own,
on a network client logged in to a station (RemoteSession). Same methods, so the window takes either
(PoPT_GUI_Main(..., core_boot=RemoteBoot(session))). Chosen at start (KOORDINATION R71, N183): `PoPT.py --remote`
(gui/remote_connect/remote_start.py) builds it after the connect dialog; the menu item "Connect to a remote PoPT …"
of a local PoPT starts that as a second process (remote_launch.py).

- make_client: the session's client. No core of this process: no shutdown coordinator, attach does nothing.
- ui_events: the client itself - its subscribe/unsubscribe and subscriptions (has_work, drain) are those of the
  core's bus, so the window's collector (TkUiCollector) gets the station's events as the local window does: alarms
  (DX icon, bell, mail), sysmsg, channel_changed, qso_new ... (bug 2.127.91 via KOORDINATION R74: before, None -
  the remote window had no collector and no alarm ever reached it). The core sends a client only the kinds its
  role may see (core/ui_port/roles.KIND_ROLE); poll() delivers them in the Tk thread.
- core_round: one poll() of the client per tasker round - its done calls and events in the Tk thread.
- The end of the window is the end of this login only: closes_station False - the window holds no ports of the
  station closed (port.block_all) and never shuts the station down; close_core logs out (session.close).
"""
import threading
import time

from cfg.logger_config import logger


class RemoteBoot:
    closes_station = False          # the window's end must not touch the station (no port.block_all, no close_popt)

    def __init__(self, session, factory=None):
        self.session = session
        self.factory = factory      # new clients for the connect dialog behind the status line entry
        self._ended = False

    # ------------------------------------------------------------------ start
    def make_client(self):
        return self.session.client

    def ui_events(self):
        client = getattr(self.session, 'client', None)
        if callable(getattr(client, 'subscribe', None)) and callable(getattr(client, 'unsubscribe', None)):
            return client
        return None

    @staticmethod
    def shutdown_coordinator():
        return None

    def attach(self, gui):
        """ nothing for a station far away: its snapshots come over the client """

    # ------------------------------------------------------------------ tasker drive
    def core_round(self) -> bool:
        """ the client's due done calls and events, in the Tk thread; False once logged out """
        if self._ended:
            return False
        try:
            self.session.client.poll()
        except (RuntimeError, OSError, EOFError) as ex:     # the client ends its own login (client_state lost)
            logger.debug(f'Remote GUI: poll: {type(ex).__name__}')
        return True

    def hand_core_over(self) -> bool:
        """ R81 'close GUI only' (CoreBoot.hand_core_over): no core in this process to hand over - the remote
            window has no such menu entry (LOCAL_WINDOW_ONLY); its end only logs out. Same method as CoreBoot """
        return False

    def ended(self) -> bool:
        return self._ended

    def last_rounds(self, done, drain=None, rounds: int = 10, max_s: float = 1.0) -> int:
        """ closing: polls until done() or the cap - the same contract as CoreBoot.last_rounds """
        start = time.monotonic()
        count = 0
        while count < rounds and time.monotonic() - start < max_s and not done():
            count += 1
            if not self.core_round():
                break
            if drain is not None:
                drain()
        return count

    # ------------------------------------------------------------------ end
    @staticmethod
    def save_without_client():
        """ no client: nothing of the station to save from here """

    def close_sound(self):
        """ the station's sound is not this window's """

    def close_core(self) -> threading.Thread:
        """ the user's logout; the station runs on. A thread that is done, like CoreBoot's close_popt thread """
        try:
            self.session.close()
        finally:
            self._ended = True
        thread = threading.Thread(target=lambda: None, name='remote_logout')
        thread.start()
        return thread
