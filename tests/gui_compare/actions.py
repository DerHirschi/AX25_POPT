"""
PRIO 176 actions (KOORDINATION>TESTWACHE-140, Security 777): steps a test asks one side to do through the real
window, beyond looking - key 'do:<name>@<side>' (side local | remote; the other side skips). An action gets the main
window and finish(data); it must call finish once (the driver gives up after ACTION_S). data goes to the side's
JSON as 'data'. Seed: seed.seed_security (one IP ban 203.0.113.7, telnet whitelist 192.0.2.44; RFC 5737).
"""
import time
import tkinter as tk

ACTION_S = 30.0
BAN_IP = '203.0.113.7'
WL_IP = '192.0.2.44'
WL_NEW = '192.0.2.45'


def _tm(gui):
    return gui.toplevel_manager


def _security_win(gui):
    _tm(gui).open_security_win()
    return getattr(_tm(gui), 'security_win', None)


def _wait(gui, cond, then, give_up, t0=None):
    """ poll cond() every 0.3 s in the Tk thread: then(value) once true, give_up() after ACTION_S - 8 s (real time:
    a busy Tk loop runs the after() calls late) - an exception in cond() or then() is reported, not hidden """
    t0 = time.monotonic() if t0 is None else t0
    try:
        value = cond()
    except Exception as ex:                        # noqa: BLE001 - reported, not hidden
        give_up(f'cond raised {ex!r}')
        return
    if value:
        try:
            then(value)
        except Exception as ex:                    # noqa: BLE001
            give_up(f'then raised {ex!r}')
    elif time.monotonic() - t0 > ACTION_S - 8:
        give_up('timeout')
    else:
        gui.main_win.after(300, lambda: _wait(gui, cond, then, give_up, t0))


def _status(win) -> str:
    var = getattr(win, '_status_var', None)
    return var.get() if var is not None else ''


def sec_state(gui, finish):
    """ station side: the core's own view - banned?, telnet whitelist nets, last audit lines' who """
    from core.security import get_security
    sec = get_security()
    admin = getattr(sec, 'admin', None)
    cfg = admin.get_cfg() if admin is not None else {}
    nets = [n.get('net') for n in cfg.get('whitelist', {}).get('telnet', {}).get('nets', [])]
    finish({'banned': bool(sec.is_banned(BAN_IP)), 'wl_telnet': nets})


def sec_unban(gui, finish):
    """ remote side: Bans tab, the seeded ban (shown as a token), 'Unban' as the button does it """
    win = _security_win(gui)
    if win is None:
        finish({'error': 'no security window'})
        return
    win.show('bans')
    tab = win.tabs['bans']

    tries = {'n': 0}

    def found():
        tries['n'] += 1
        if tries['n'] % 10 == 0:
            win.refresh()
        return next(((key, ban) for key, ban in getattr(tab, '_bans', {}).items()), None)

    def act(hit):
        key, _ban = hit
        if not tab.select_item(key):
            finish({'error': 'ban row not selectable', 'key_kind': _kind(key)})
            return
        tab._unban()
        gui.main_win.after(2500, lambda: finish({'key_kind': _kind(key), 'status': _kind(_status(win)),
                                                 'status_ok': 'sec_err' not in _status(win)}))
    def give_up(why):
        """ ask security.window once more by hand: what the window got (ok, error, type of the result) """
        got = {}
        win.link.query_then('security.window', lambda ok, error, result: got.update(
            ok=ok, error=str(error)[:200], type=type(result).__name__,
            keys=sorted(result)[:20] if isinstance(result, dict) else None), parts=['bans'], known=None)

        def report(n=0):
            if got or n > 25:
                finish({'error': f'no ban shown: {why}', 'status': _status(win)[:200],
                        'bans': len(getattr(tab, '_bans', {})), 'direct': got})
            else:
                gui.main_win.after(200, lambda: report(n + 1))
        report()
    _wait(gui, found, act, give_up)


def sec_whitelist(gui, finish):
    """ remote side: Rules tab, whitelist telnet - the entry shows as a token; add a line, Save as the button does """
    win = _security_win(gui)
    if win is None:
        finish({'error': 'no security window'})
        return
    win.show('rules')
    tab = win.tabs['rules']

    def loaded():
        return getattr(tab, '_edit', None)

    def act(_edit):
        tab._wl_service.set('telnet')
        tab._wl_show()
        before = tab._wl_text.get('1.0', tk.END).strip()
        tab._wl_text.insert(tk.END, f'\n{WL_NEW}  gc-test')
        tab._save()
        gui.main_win.after(3000, lambda: finish({'shown_kind': _kind(before), 'plain_shown': WL_IP in before,
                                                 'status': _status(win)[:200]}))
    def give_up(why):
        got = {}
        win.link.query_then('security.cfg', lambda ok, error, result: got.update(
            ok=ok, error=str(error)[:200], type=type(result).__name__))

        def report(n=0):
            if got or n > 25:
                finish({'error': f'rules not loaded: {why}', 'status': _status(win)[:200], 'direct': got,
                        'loaded': getattr(tab, '_loaded', None), 'wl_shape': _shape((tab._edit or {}).get('whitelist')),
                        'state': str(tab._state.cget('text'))[:120]
                        if hasattr(tab, '_state') else None})
            else:
                gui.main_win.after(200, lambda: report(n + 1))
        report()
    _wait(gui, loaded, act, give_up)


def _shape(value, depth=0):
    """ the form of a value without its contents: types, keys, kind of strings (token / masked / plain) """
    if depth > 3:
        return '...'
    if isinstance(value, dict):
        return {str(k): _shape(v, depth + 1) for k, v in list(value.items())[:12]}
    if isinstance(value, (list, tuple)):
        return [_shape(v, depth + 1) for v in list(value)[:4]]
    if isinstance(value, str):
        return 'str:' + _kind(value)
    return type(value).__name__


def _kind(text: str) -> str:
    """ what a shown value is: 'token' (***#...), 'masked' (***), 'plain' (an address), else 'other' """
    text = str(text)
    if '***#' in text:
        return 'token'
    if '***' in text:
        return 'masked'
    if BAN_IP in text or WL_IP in text:
        return 'plain'
    return 'other'


ACTIONS = {'sec_state': sec_state, 'sec_unban': sec_unban, 'sec_whitelist': sec_whitelist}
