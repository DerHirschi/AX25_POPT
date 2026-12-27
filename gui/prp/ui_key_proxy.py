"""
R61: the pair keys of PRP over UI for the settings section (gui/settings/prp_ui_section.py) through the S2 facade
(prp/prp_ui_port_keys.py), so that the section needs no key store of the core. Tk-free.

    proxy = UiKeyProxy(win)         win: the settings tab (core_link finds the main window's client above it)
    proxy.pairs(), proxy.usable     from one prp.ui_keys query (read again by refresh / reload)
    proxy.set_key(own, peer, key, done)     prp.ui_key_set: done(ok, error) in the Tk thread
    proxy.remove_key(own, peer, done)       prp.ui_key_remove: done(ok, error)

The section takes the same calls from a store of its own (tests: UISigStore, done is then called at once).
The key goes to the core as text (format_key) in the argument 'secret' and is not kept here.
"""
from gui.settings import core_link
from prp.prp_ui.ui_const import format_key


class KeyStoreUnavailable(Exception):
    """ no answer of prp.ui_keys: no client, refused, or the store failed """


class UiKeyProxy:
    asynchronous = True         # set_key / remove_key answer through done, later

    def __init__(self, win):
        self._win = win
        self._answer = None

    def reload(self):
        answer = core_link.query(self._win, 'prp.ui_keys')
        if not isinstance(answer, dict) or not isinstance(answer.get('pairs'), list):
            self._answer = None
            raise KeyStoreUnavailable(core_link.NO_CORE if answer is None else 'bad answer')
        self._answer = answer
        return answer

    def _get(self):
        return self._answer if self._answer is not None else self.reload()

    @property
    def usable(self) -> bool:
        return self._get().get('usable') is True

    def pairs(self) -> list:
        """ [(own, peer)], read again from the core """
        answer = self.reload()
        return [tuple(p[:2]) for p in answer['pairs'] if isinstance(p, (list, tuple)) and len(p) >= 2]

    def set_key(self, own, peer, key: bytes, done):
        self._send('prp.ui_key_set', done, own=own, peer=peer, secret=format_key(key))

    def remove_key(self, own, peer, done):
        self._send('prp.ui_key_remove', done, own=own, peer=peer)

    def _send(self, name, done, **args):
        def answered(ok, error, _result=None):
            self._answer = None
            core_link.fresh(self._win, 'prp.ui_keys')     # the kept pairs (core_link.KEPT): read anew at once
            done(bool(ok), str(error or ''))
        job, reason = core_link.call_result(self._win, name, answered, **args)
        args.clear()        # the key text: no reference kept here
        if not job:
            done(False, reason or core_link.NO_CORE)
