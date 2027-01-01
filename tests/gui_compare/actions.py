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


PORT_T3 = 177          # KOORDINATION>CORE-257: the new T3 of port 0 the remote admin saves (the seed has 180)
PORT_SHOWN = ('parm_dcd_gpio_pin', 'parm_ptt_gpio_pin', 'parm_axip_i_dupe_s', 'parm_axip_block_after',
              'parm_axip_block_for', 'parm_axip_block_answer_s')


def port_state(gui, finish):
    """ station side: what the core stored for port 0 - T3 and both GPIO pins """
    from cfg.popt_config import POPT_CFG
    cfg = POPT_CFG.get_port_CFG_fm_id(0) or {}
    finish({'t3': cfg.get('parm_T3'), 'shown': {k: cfg.get(k) for k in PORT_SHOWN}})


def port_t3(gui, finish):
    """ remote side (KOORDINATION>CORE-257, TESTBBS F1): settings window, page 'port', port 0 - what its form got
    for the GPIO pins, T3 typed in, Save as the button does it; data: the shown pins, the tab's errors """
    from gui.wizard.core_link import open_settings_page
    win = open_settings_page(gui, 'all_sett', 'port')
    page = win.page('port') if win is not None else None
    if page is None:
        finish({'error': 'no port page'})
        return

    def loaded():
        tab = page.show_port(0)
        return tab if tab is not None and 't3' in getattr(tab, '_vars', {}) else None

    def act(tab):
        shown = {k: tab.port_setting.get(k) for k in PORT_SHOWN}
        tab._vars['t3'].set(str(PORT_T3))
        error_tab = win._save_cfg()
        gui.main_win.after(3000, lambda: finish({'shown': shown, 'error_tab': error_tab,
                                                 'errors': [list(map(str, e[:2])) for e in (tab.errors or [])]}))

    def give_up(why):
        finish({'error': f'port 0 not shown: {why}'})
    _wait(gui, loaded, act, give_up)


F4_T3 = 190            # KOORDINATION>GUI-2-173 (TESTBBS F4): the first save (seed 180); the second changes only N2
F4_N2 = 17


def port_f4_state(gui, finish):
    """ station side: T3 and N2 of port 0 as the core stored them """
    from cfg.popt_config import POPT_CFG
    cfg = POPT_CFG.get_port_CFG_fm_id(0) or {}
    finish({'t3': cfg.get('parm_T3'), 'n2': cfg.get('parm_N2')})


def _f4_save(gui, finish, field, value, shown_field, shown_value):
    """ remote side: settings window, page 'port', port 0 - field set, Save as the button does it; then waits until
        the page was drawn again (after the core's answer) and gives what the redrawn page shows for shown_field """
    from gui.wizard.core_link import open_settings_page
    win = open_settings_page(gui, 'all_sett', 'port')
    page = win.page('port') if win is not None else None
    if page is None:
        finish({'error': 'no port page'})
        return

    def tab_now():
        now = win.page('port')              # the window builds its pages again after saving: ask it each time
        tab = now.show_port(0) if now is not None else None
        return tab if tab is not None and field in getattr(tab, '_vars', {}) else None

    def act(tab):
        before = {'t3': tab._vars['t3'].get(), 'n2': tab._vars['n2'].get()}
        tab._vars[field].set(str(value))
        win._save_cfg()
        t0 = time.monotonic()

        def redrawn():
            new = tab_now()
            if new is None or new is tab:
                return None             # not drawn again yet (the window redraws after the core's answer)
            return new
        _wait(gui, redrawn, lambda new: finish({'before': before, 'shown': new._vars[shown_field].get(),
                                                'want': str(shown_value),
                                                'after_s': round(time.monotonic() - t0, 1)}),
              lambda why: finish({'before': before, 'error': f'not redrawn: {why}'}))
    _wait(gui, tab_now, act, lambda why: finish({'error': f'port 0 not shown: {why}'}))


def port_f4_t3(gui, finish):
    _f4_save(gui, finish, 't3', F4_T3, 't3', F4_T3)


def port_f4_n2(gui, finish):
    _f4_save(gui, finish, 'n2', F4_N2, 't3', F4_T3)


GPIO_MAX_NEW = 30      # CORE-257 / SECURITY>CORE-187: remote_max_s of pin_17 lowered (closing: open from the net)


def gpio_state(gui, finish):
    """ station side: what the core stored for pin_17 """
    from cfg.popt_config import POPT_CFG
    conf = (POPT_CFG.get_gpio_cfg() or {}).get('pin_17')
    finish({'entry': conf if isinstance(conf, dict) else repr(conf)})


def gpio_max(gui, finish):
    """ remote side: settings window, page 'GPIO' - the pins its remote frame got from the mirror; pin 17 chosen,
    remote_max_s lowered, Save as the button does it """
    from gui.wizard.core_link import open_settings_page
    win = open_settings_page(gui, 'all_sett', 'GPIO')
    page = win.page('GPIO') if win is not None else None
    if page is None:
        finish({'error': 'no GPIO page'})
        return

    def loaded():
        frame = getattr(page, 'remote_frame', None)
        return frame if frame is not None and getattr(frame, '_pins', None) else None

    def act(frame):
        pins = [list(p) for p in frame._pins]
        frame.select_bcm(17)
        frame._vars['remote_max_s'].set(str(GPIO_MAX_NEW))
        changed = frame.has_changes()
        error_tab = win._save_cfg()
        gui.main_win.after(3000, lambda: finish({'pins': pins, 'error_tab': error_tab, 'changed': changed,
                                                 'errors': [str(e)[:120] for e in (frame.errors or [])]}))

    def give_up(why):
        frame = getattr(page, 'remote_frame', None)
        finish({'error': f'no pin shown: {why}', 'mirror': repr(getattr(frame, '_gpio_cfg', None))[:300]})
    _wait(gui, loaded, act, give_up)


GPIO_NAME = 'Relais 1'  # CORE-258 B counter-check: a name set from the net without the switch is refused


def gpio_name(gui, finish):
    """ remote side: as gpio_max, but a remote name typed in for pin 17 (opens: needs the switch) """
    from gui.wizard.core_link import open_settings_page
    win = open_settings_page(gui, 'all_sett', 'GPIO')
    page = win.page('GPIO') if win is not None else None
    if page is None:
        finish({'error': 'no GPIO page'})
        return

    def loaded():
        frame = getattr(page, 'remote_frame', None)
        return frame if frame is not None and getattr(frame, '_pins', None) else None

    def act(frame):
        frame.select_bcm(17)
        frame._vars['remote_name'].set(GPIO_NAME)
        error_tab = win._save_cfg()
        gui.main_win.after(3000, lambda: finish({'error_tab': error_tab}))
    _wait(gui, loaded, act, lambda why: finish({'error': f'no pin shown: {why}'}))


ACTIONS = {'sec_state': sec_state, 'sec_unban': sec_unban, 'sec_whitelist': sec_whitelist,
           'port_state': port_state, 'port_t3': port_t3, 'gpio_state': gpio_state, 'gpio_max': gpio_max,
           'gpio_name': gpio_name, 'port_f4_state': port_f4_state, 'port_f4_t3': port_f4_t3,
           'port_f4_n2': port_f4_n2}


# ---- value comparison (PRIO 176, 30.12.): "Apply" / "OK" without a change - the station notes every write of its
# core (values.watch_writes), the test compares the lines of the action. Key 'do:noapply_<target>@remote'.
NOAPPLY_LOAD_S = 6.0        # the window's first answers in (busy() is asked too) before the button is pressed
NOAPPLY_AFTER_S = 6.0       # the core's answer to what the button sent
SAVE_BUTTONS = ('_save_cfg', 'save_btn_cmd', '_save_btn', '_ok_btn_click', '_ok_btn')


def _press_later(gui, finish, get_target, press):
    t0 = time.monotonic()

    def ready():
        target = get_target()
        if target is None or time.monotonic() - t0 < NOAPPLY_LOAD_S:
            return None
        busy = getattr(getattr(target, 'busy', None), '__call__', None)
        return None if busy is not None and busy() else target

    def act(target):
        at = time.time()        # the test counts the core's lines from here (wall clock: the station's lines)
        name = press(target)
        gui.main_win.after(int(NOAPPLY_AFTER_S * 1000), lambda: finish({'pressed': name, 'at': at}))
    _wait(gui, ready, act, lambda why: finish({'error': f'not ready: {why}'}))


def _routing_tab(gui, key):
    from gui_compare.windows import _routing_page
    top = _routing_page(gui)
    if top is None:
        return None
    top.show_tab(key)
    return top.page(key)


def noapply_rcheck(gui, finish):
    """ routing > network > check: the limits' Apply as it stands """
    _press_later(gui, finish, lambda: _routing_tab(gui, 'network.check'),
                 lambda tab: (tab._apply(), '_apply')[1])


def noapply_rflap(gui, finish):
    """ routing > network > check: the flap damping's Apply as it stands """
    _press_later(gui, finish, lambda: _routing_tab(gui, 'network.check'),
                 lambda tab: (tab._flap_apply(), '_flap_apply')[1])


def noapply_sett(name):
    """ a settings window (open_settings_window(name)): its save / OK method as the button calls it """
    def act(gui, finish):
        win = {}

        def target():
            if 'w' not in win:
                win['w'] = _tm(gui).open_settings_window(name)
            return win['w']

        def press(w):
            for method in SAVE_BUTTONS:
                fnc = getattr(w, method, None)
                if callable(fnc):
                    fnc()
                    return method
            return 'no save button'
        _press_later(gui, finish, target, press)
    return act


def noapply_page(page):
    """ a page of the settings window (all_sett): shown, then OK as the button calls it - only this page visited """
    def act(gui, finish):
        win = {}

        def target():
            if 'w' not in win:
                win['w'] = _tm(gui).open_settings_window('all_sett')
                if win['w'] is not None and hasattr(win['w'], 'show_tab'):
                    win['shown'] = win['w'].show_tab(page)
            return win['w']

        def press(w):
            if not win.get('shown'):
                return f'page {page} not shown'
            for method in ('_ok_btn', '_save_btn'):
                fnc = getattr(w, method, None)
                if callable(fnc):
                    fnc()
                    return f'{page}:{method}'
            return 'no save button'
        _press_later(gui, finish, target, press)
    return act


def noapply_userdb(method):
    """ the user DB window (menu: user DB) as it opens - Save or OK as the button calls it, nothing changed """
    def act(gui, finish):
        win = {}

        def target():
            if 'w' not in win:
                win['w'] = _tm(gui).open_user_db_win()
                if win['w'] is None:
                    win['w'] = getattr(_tm(gui), 'userdb_win', None) or getattr(gui, 'userdb_win', None)
            return win['w']

        def press(w):
            fnc = getattr(w, method, None)
            if not callable(fnc):
                return f'no {method}'
            fnc()
            return method
        _press_later(gui, finish, target, press)
    return act


KEY_SAVE = SAVE_BUTTONS + ('_ok_btn_cmd', '_save_btn_cmd', '_apply', '_save', '_ok', '_on_ok', '_ok_cmd', 'save',
                          'apply', 'ok', '_set_auto')


def noapply_key(key):
    """ KOORDINATION 31.12. (GCV-20): any window / page of the register (windows.opener) as it opens - its save /
        OK / apply method as the button calls it (the page's own first, then the window's); the name pressed is
        reported, 'no save button' when it has none """
    def act(gui, finish):
        from gui_compare.drive import _toplevels
        from gui_compare.windows import opener
        win = {}

        def target():
            if 'w' not in win:
                open_fn, page = opener(key)
                before = set(map(str, _toplevels(gui.main_win)))
                got = open_fn(gui)
                if not isinstance(got, tk.Misc):
                    new = [w for w in _toplevels(gui.main_win) if str(w) not in before]
                    got = new[-1] if new else None
                win['w'], win['page'] = got, page
                if got is not None and page and hasattr(got, 'show_tab'):
                    got.show_tab(page)
            return win['w']

        def press(w):
            page = win.get('page')
            holders = []
            if page and hasattr(w, 'page'):
                holders.append(w.page(page))
            holders.append(w)
            for holder in holders:
                for method in KEY_SAVE:
                    fnc = getattr(holder, method, None)
                    if callable(fnc):
                        fnc()
                        return f'{type(holder).__name__}.{method}'
            return 'no save button'
        _press_later(gui, finish, target, press)
    return act


def rcheck_state(gui, finish):
    """ routing > network > check after the first answers: which controls are greyed (switches, limits, apply
        buttons, flap) and the routing window's status line - the GUI guard of GCV-1 / GCV-3 """
    def target():
        return _routing_tab(gui, 'network.check')

    def look(tab):
        out = {}
        boxes = [w for w in _all_children(tab) if w.winfo_class() in ('TCheckbutton', 'TSpinbox', 'TButton')]
        for w in boxes:
            try:
                state = 'disabled' if w.instate(['disabled']) else 'normal'
            except tk.TclError:
                continue
            out.setdefault(f'{w.winfo_class()} {state}', 0)
            out[f'{w.winfo_class()} {state}'] += 1
        win = getattr(_tm(gui), 'routingTab_win', None)
        status = getattr(win, '_status_var', None)
        return {'controls': out, 'status': status.get() if status is not None else None}
    _press_later(gui, finish, target, look)


def change_rflap(gui, finish):
    """ routing > network > check: flap damping 'flaps' one up (inside its limits), Apply - can the remote GUI save
        the flap damping at all (GCV-3 follow-up) """
    def press(tab):
        from core.routing.config import FLAP_DAMP_LIMITS
        var = tab._flap_lim['flaps']
        _d, low, high = FLAP_DAMP_LIMITS['flaps']
        try:
            old = int(str(var.get()).strip())
        except ValueError:
            return f'flaps field {var.get()!r}: nothing to change'
        var.set(str(old + 1 if old < high else old - 1))
        tab._flap_apply()
        return f'flaps {old} -> {var.get()}'
    _press_later(gui, finish, lambda: _routing_tab(gui, 'network.check'), press)


def _all_children(w):
    out, stack = [], [w]
    while stack:
        cur = stack.pop()
        for c in cur.winfo_children():
            out.append(c)
            stack.append(c)
    return out


class _Actions(dict):
    def __missing__(self, name):
        if name.startswith('noapply_key_'):
            return noapply_key(name[len('noapply_key_'):])
        if name.startswith('noapply_userdb_'):
            return noapply_userdb('_' + name[len('noapply_userdb_'):])
        if name.startswith('noapply_page_'):
            return noapply_page(name[len('noapply_page_'):])
        if name.startswith('noapply_sett_'):
            return noapply_sett(name[len('noapply_sett_'):])
        raise KeyError(name)


def mon_ports(gui, finish):
    """ GCV-22 probe (TESTWACHE-202): the monitor 'off' per port of this side - stored before, the variables now, the
        port check boxes of side frame 1, then the GUI's own save (_save_GUIvars, as on close) and what it stored;
        where: this computer's config (POPT_CFG gui_main_parm, also in a remote GUI) """
    from cfg.popt_config import POPT_CFG

    def boxes():
        sf = getattr(gui, 'tabbed_sideFrame', None)
        out, stack = [], [getattr(sf, '_pages', {}).get('monitor')] if sf is not None else []
        while stack:
            w = stack.pop()
            if w is None:
                continue
            try:
                if w.winfo_class() in ('TCheckbutton', 'Checkbutton') and str(w.cget('text')).startswith('Port '):
                    out.append(str(w.cget('text')))
                stack.extend(w.winfo_children())
            except tk.TclError:
                pass
        return sorted(out)

    data = {'at_build': getattr(gui, '_gc_ports_at_build', None),
            'stored_before': list(POPT_CFG.load_guiPARM_main().get('gui_cfg_mon_ports_off', [])),
            'vars': {str(p): bool(v.get()) for p, v in sorted(gui.mon_port_on_vars.items())},
            'boxes': boxes()}
    try:
        gui._save_GUIvars()
    except Exception as ex:                        # noqa: BLE001 - reported
        data['save_error'] = repr(ex)
    data['stored_after'] = list(POPT_CFG.load_guiPARM_main().get('gui_cfg_mon_ports_off', []))
    finish(data)


ACTIONS = _Actions(ACTIONS, noapply_rcheck=noapply_rcheck, noapply_rflap=noapply_rflap, rcheck_state=rcheck_state,
                   change_rflap=change_rflap, mon_ports=mon_ports)
