"""
NETMAP-LEER (R73, user: "no data of the core must never fail to reach the GUI"): a query without an answer - a
timeout (the local wait of query_async, a slow core round), a refusal, a lost connection, done(ok False) - is
'unknown', never 'off', 'empty' or 'not there' for good. It is asked again, the wait growing from FIRST_S to
MAX_S; only a real answer ends that.

    again = AskAgain()
    def ask(self):
        if self._ticket or not again.due():
            return
        self._ticket = core_query_async(self, name, self._done)
    def _done(self, ok, error, value):
        self._ticket = 0
        if not ok or not isinstance(value, Mapping):
            again.failed()          # asked again once due() - nothing set for good
            return
        again.answered()
        ... the answer ...

after_again(widget, again, fnc) is the same for a window that asks only once (a dialog's read): fnc() runs again
after the wait with widget.after, never for a destroyed widget. Tk-free but after_again (it only calls .after).
tests/test_gui_ask_again_r73.py keeps the inventory of every query_async / *_then site in gui/.
"""
import time

FIRST_S = 2.0
MAX_S = 30.0
_NESTED_MAX = 4         # a stand-in whose after() runs at once: no endless recursion of asks without answer
_nested = [0]


class AskAgain:
    """ the wait before the next ask after one without answer; due() at once while nothing failed """

    def __init__(self, first_s: float = FIRST_S, max_s: float = MAX_S, clock=None):
        self._first, self._max = float(first_s), float(max_s)
        self._clock = clock if clock is not None else (lambda: time.monotonic())   # looked up at each call
        self._wait = self._first
        self._at = 0.0
        self.failures = 0               # in a row, since the last answer
        self.scheduled = False          # after_again: one ask on its way at a time (no growing chains)

    def due(self) -> bool:
        return self.failures == 0 or self._clock() >= self._at

    @property
    def pending(self) -> bool:
        """ the last ask had no answer (the caller shows 'unknown', not 'off') """
        return self.failures > 0

    def failed(self) -> float:
        """ an ask without answer: the next one after the wait (returned, s), the wait doubles up to max_s """
        wait = self._wait
        self._at = self._clock() + wait
        self._wait = min(self._wait * 2, self._max)
        self.failures += 1
        return wait

    def answered(self):
        self._wait, self._at, self.failures = self._first, 0.0, 0


def after_again(widget, again: AskAgain, fnc) -> bool:
    """ fnc() once more after again's wait (widget.after); False if the widget is gone or has no after. While
    one is waiting already, only the wait grows (an ask of the window's own in between does not start a second
    chain) """
    wait = again.failed()
    if again.scheduled:
        return True

    def run():
        again.scheduled = False
        exists = getattr(widget, 'winfo_exists', None)
        try:
            if callable(exists) and not exists():
                return
        except Exception:       # noqa: BLE001 - TclError: the window is gone, nothing to ask for
            return
        if _nested[0] >= _NESTED_MAX:
            return
        _nested[0] += 1
        try:
            fnc()
        finally:
            _nested[0] -= 1
    after = getattr(widget, 'after', None)
    if not callable(after):
        return False
    again.scheduled = True
    try:
        after(int(wait * 1000), run)
    except Exception:           # noqa: BLE001 - the window is going (TclError): nothing to ask for
        again.scheduled = False
        return False
    return True
