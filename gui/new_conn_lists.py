"""
R83 (user bug, KOORDINATION): the favourites and the history of "New connection" are the station's
(cfg/new_conn_lists.py, form cfg/schema/new_conn.py). The main window's connect_favs / connect_history (guiMain
properties) go here, and from here only over the facade (newconn.lists / newconn.favs_store / history_add /
history_del / history_clear, core/new_conn_ui_port.py) - locally as in a remote GUI (S2, test_ui_port_arch_s2):

    locally     the lists are read from this process's config (gui_main_parm, as the main window always read
                it) when the object is made and at each refresh() (the dialog asks when it opens: so it shows
                what a remote GUI of the station stored meanwhile); a change goes into the shown lists at once
                and to the core as its command (before: kept in memory, stored when the main window closed)
    remote GUI  the lists of the remote station (refresh(done): newconn.lists; until the answer they are empty),
                never the config of this computer: its entries name the ports of another station. A viewer
                neither reads nor writes (the core refuses below operator).

The dialog stores each change of the history as that change (add_history / del_history / clear_history); a whole
list (set_history, the property setter) as what changed against the shown lists. The favourites go as the whole
list (their order is by hand). Tk thread; Python >= 3.8.
"""
import logging

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from cfg.schema.new_conn import (FAVS_KEY, HISTORY_KEY, check_entry, check_key, clean_favs, clean_history,
                                 lists_from_wire, to_wire)

ROLE_MIN = ('operator', 'admin')


class ConnLists:
    def __init__(self, main):
        self._main = main
        self._favs = []             # the shown lists: locally read from the config, remote the last answer
        self._hist = {}
        self._ticket = 0
        self._waiting = []
        self.loaded = False         # the station's favourites are here (before: never stored over)
        if not self.remote():
            self._read_local()

    # ------------------------------------------------------------------ way
    def remote(self) -> bool:
        from gui.guiMain.ui_access import remote
        try:
            return remote(self._main)
        except Exception:           # noqa: BLE001 - no client yet: the window is local
            return False

    def _may(self) -> bool:
        from gui.guiMain.ui_access import client_of
        return getattr(client_of(self._main), 'role', '') in ROLE_MIN

    def _read_local(self):
        """ this process's config is the station's (the main window's own area gui_main_parm) """
        from cfg.popt_config import POPT_CFG
        parm = POPT_CFG.load_guiPARM_main() or {}
        self._favs = clean_favs(parm.get(FAVS_KEY) or [])
        self._hist = clean_history(dict(parm.get(HISTORY_KEY) or {}))
        self.loaded = True

    # ------------------------------------------------------------------ read
    def favs(self) -> list:
        return [dict(f) for f in self._favs]

    def history(self) -> dict:
        return {k: dict(e) for k, e in self._hist.items()}

    def refresh(self, done=None) -> bool:
        """ the lists read again; remote: newconn.lists asked, done() after the answer (also after a refusal:
        the lists stay) - True; locally read at once, False (done not called: the caller has them) """
        if not self.remote():
            self._read_local()
            return False
        if done is not None:
            self._waiting.append(done)
        if not self._may():
            self._favs, self._hist = [], {}
            self._done()
            return True
        if self._ticket:
            return True
        from gui.guiMain.ui_access import core_query_async
        self._ticket = core_query_async(self._main, 'newconn.lists', self._answer)
        if not self._ticket:
            self._done()
        return True

    def _answer(self, ok, error, value):
        self._ticket = 0
        from core.ui_port.plain import thaw
        value = thaw(value)             # the answer comes frozen (Mapping / tuple), the lists check plain dicts
        if ok and isinstance(value, dict):
            self._favs, self._hist = lists_from_wire(value)
            self.loaded = True
        elif not ok:
            log_throttled(logger, logging.WARNING, ('newconn_lists',), f'New connection: lists not read: {error}')
        self._done()

    def _done(self):
        waiting, self._waiting = self._waiting, []
        for fnc in waiting:
            try:
                fnc()
            except Exception as ex:     # noqa: BLE001 - a closed window must not stop the others
                logger.warning(f'New connection: lists shown: {ex!r}')

    # ------------------------------------------------------------------ write
    def _send(self, name: str, **args):
        if not self._may():
            return
        from gui.guiMain.ui_access import core_call
        core_call(self._main, name, **args)

    def set_favs(self, favs):
        favs = clean_favs(favs)
        if not self.loaded:
            # the whole list over a list not read yet would replace the station's favourites: not sent (the dialog
            # shows the station's when they come)
            log_throttled(logger, logging.WARNING, ('newconn_favs_early',),
                          'New connection: favourites not stored, the station has not sent its list yet')
            return
        if favs != self._favs:
            self._favs = favs
            self._send('newconn.favs_store', favs=[to_wire(f) for f in favs])

    def set_history(self, hist):
        """ the history as the dialog has it now: what is gone is deleted, what is new or changed added (oldest
        first, so the dict order - the age - stays) """
        new = clean_history(hist if isinstance(hist, dict) else {})
        old = self.history()
        if not new and old:
            self.clear_history()
            return
        for key in [k for k in old if k not in new]:
            self.del_history(key)
        for key, ent in new.items():
            if old.get(key) != ent:
                self.add_history(key, ent)

    def add_history(self, key, ent):
        try:
            key, ent = check_key(key), check_entry(dict(ent))
        except (TypeError, ValueError) as ex:   # an entry the dialog should not have made: logged, it goes on
            logger.warning(f'New connection: history entry not stored: {ex}')
            return
        self._hist.pop(key, None)
        self._hist[key] = ent
        self._hist = clean_history(self._hist)
        self._send('newconn.history_add', path=key, entry=to_wire(ent))

    def del_history(self, key):
        if self._hist.pop(key, None) is not None:
            self._send('newconn.history_del', path=key)

    def clear_history(self):
        self._hist = {}
        self._send('newconn.history_clear')
