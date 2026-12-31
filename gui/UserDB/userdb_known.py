"""P149 (R83, user finding): 'In User-DB anzeigen' on a call that has no User-DB entry opened the User-DB with the
entry chosen last. User decision: the menu line is greyed when the call is not in the User-DB - in EVERY call menu
(row menus of the tables, call_menu, the security tables).

    known(owner, call) -> bool      True only when the core said the call (or its base call without SSID, as the
                                    User-DB window falls back) has an entry. Answered from a cache of the main
                                    window, never waiting in the Tk thread: a call not asked yet (or asked longer
                                    than MAX_AGE_S ago) is asked with userdb.stations over core_query_async and
                                    counts as unknown until the answer came (no answer, a refusal - e.g. a remote
                                    operator, userdb.* is local only for him - stays unknown: greyed).
    on_answer(fnc) / off_answer(fnc) fnc() after an answer changed what known() says (an open menu draws again)
    forget(owner)                   the cache of the main window cleared (an entry made or deleted)

Tk-free (the owner is any window of the main GUI; gui/guiMain/ui_access finds the main window and its client).
"""
import time

from gui.guiMain.ask_again import AskAgain
from gui.gui_classes.row_menu_model import call_from_shown, shown

MAX_AGE_S = 20.0            # an answer counts this long (an entry made meanwhile in another window: forget())
_ATTR = '_userdb_known'     # on the main window: {call: (known, monotonic time)} and the calls asked
_LISTENERS = []


def clean(call) -> str:
    """ 'ALIAS:MD2ABC-7 *' -> 'MD2ABC-7' (as open_userdb takes it) """
    text = call_from_shown(shown(call).strip()).rstrip('*').strip().upper()
    return text.split()[0] if text else ''


def base_of(call: str) -> str:
    return call.split('-')[0] if '-' in call else call


def _main(owner):
    try:
        from gui.guiMain.ui_access import main_of
        return main_of(owner) or owner
    except Exception:       # noqa: BLE001 - tests or early start: the owner itself
        return owner


def _state(main) -> dict:
    try:
        got = vars(main).get(_ATTR)
    except TypeError:       # no __dict__: nothing kept
        return {'known': {}, 'asked': set(), 'again': {}}
    if got is None:
        got = {'known': {}, 'asked': set(), 'again': {}}
        try:
            setattr(main, _ATTR, got)
        except AttributeError:
            pass            # a main window that takes no attributes: asked again each time
    return got


def known(owner, call, clock=time.monotonic) -> bool:
    call = clean(call)
    if not call:
        return False
    main = _main(owner)
    state = _state(main)
    now = clock()
    got = state['known'].get(call)
    if got is not None and now - got[1] <= MAX_AGE_S:
        return got[0]
    if _not_offered():
        return False                # GCV-31 (remote operator / viewer: userdb.* local) - never asked into a refusal
    again = state['again'].get(call)
    if call not in state['asked'] and (again is None or again.due()):
        _ask(main, state, call, clock)
    return bool(got[0]) if got is not None else False     # an older answer until the new one came


def _not_offered() -> bool:
    from gui.guiMain import ui_access
    return ui_access.login_offers('userdb.stations') is False


def _lasting(error) -> bool:
    """ a refusal that stays for the login (role, local only): no ask_again into it """
    from gui.guiMain.ui_access import LOCAL_ONLY
    text = str(error or '')
    return 'needs role' in text or LOCAL_ONLY in text


def _ask(main, state, call, clock):
    from gui.guiMain import ui_access
    calls = list(dict.fromkeys((call, base_of(call))))
    state['asked'].add(call)

    def done(ok, _error='', value=None):
        state['asked'].discard(call)
        if not ok and _lasting(_error):
            ok, value = True, {}            # refused for good (role, local only): not in reach - as before
        if not ok or not isinstance(value, dict):
            # VOLLLAUF R83a (NETMAP-LEER R73): no answer (timeout, refusal) is 'unknown', not 'not in the user DB'
            # for MAX_AGE_S - the older answer stays, asked again once the wait (ask_again) is over
            state['again'].setdefault(call, AskAgain(clock=clock)).failed()
            return
        state['again'].pop(call, None)
        old = state['known'].get(call)
        hit = bool(ok) and isinstance(value, dict) and any(c in value for c in calls)
        state['known'][call] = (hit, clock())
        if old is None or old[0] != hit:
            _tell()
    try:
        ticket = ui_access.core_query_async(main, 'userdb.stations', done, calls=calls)
    except Exception:       # noqa: BLE001 - no client (early start, a stand-in): unknown
        ticket = 0
    if not ticket:
        state['asked'].discard(call)
        state['known'][call] = (False, clock())


def _tell():
    for fnc in list(_LISTENERS):
        try:
            fnc()
        except Exception:   # noqa: BLE001 - a menu that is gone must not stop the others
            off_answer(fnc)


def on_answer(fnc):
    if fnc not in _LISTENERS:
        _LISTENERS.append(fnc)


def off_answer(fnc):
    if fnc in _LISTENERS:
        _LISTENERS.remove(fnc)


def forget(owner):
    state = _state(_main(owner))
    state['known'].clear()
