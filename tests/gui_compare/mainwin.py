"""
PRIO 176, main window and side frames (KOORDINATION 31.12., user PRIO): what the main window SHOWS, local against
remote, without pixels - the parts of the main window and every page of both side frames.

    'main:<part>'           a part of the main window (MAIN_PARTS): status bars, channel buttons, alarm frame, QSO /
                            monitor head, monitor filter bar, pre-write text, init indicator, module activity
    'side:<n>.<page>'       page <page> of side frame <n> (1 upper, 2 lower) - every page of side_pages.PAGES, a page
                            the user hid (gui_cfg_rtab_hidden) shown for the take and hidden again afterwards
    'side:<n>.tabs'         the tab row of side frame <n>: tab texts, the inner tabs of the groups, hidden pages

The driver closes what it takes (drive._settle_take): the opener gives a withdrawn Toplevel of its own (a proxy with
show_tab / page like the routing pages), page() returns the widget of the main window - the proxy goes, the main
window stays. A part that is no widget of its own (channel button colours, tab row) is written as label lines into a
frame of the proxy (a 'virtual' take), new on every take. Restoring (a page hidden again, the status bar details) is
bound to the proxy's <Destroy>.
"""
import re
import tkinter as tk

SIDES = (1, 2)


def _proxy(gui, title, show=None, page=None, restore=None, busy=None):
    top = tk.Toplevel(gui.main_win)
    top.withdraw()
    top.title(title)
    top.show_tab = show or (lambda _name: None)
    top.page = page or (lambda _name: None)
    if busy is not None:
        top.busy = busy                 # drive: no take counts as stable while busy() (at most SETTLE_MAX_S)
    if restore is not None:
        top.bind('<Destroy>', lambda e: restore() if e.widget is top else None, add='+')
    return top


def _virtual(top, lines):
    """ a frame of the proxy with one Label per line (snap takes them as 'label' rows), built new per take """
    old = getattr(top, '_gc_virtual', None)
    if old is not None:
        try:
            old.destroy()
        except tk.TclError:
            pass
    frame = tk.Frame(top)
    seen = set()
    for n, line in enumerate(lines):
        # a line (path, text) is named after its widget path: an extra widget on one side moves no other line
        path, text = line if isinstance(line, tuple) else (f'l{n:03d}', line)
        name = re.sub(r'[^a-z0-9]+', '_', str(path).lower()).strip('_')[-60:] or f'l{n:03d}'
        while name in seen:
            name += '_'
        seen.add(name)
        tk.Label(frame, text=str(text), name=name).pack()
    top._gc_virtual = frame
    return frame


def _opt(widget, *names):
    for name in names:
        try:
            value = widget.cget(name)
        except (tk.TclError, ValueError):
            continue
        return str(value)
    return ''


def _looks(widget, depth=0, out=None, root=None):
    """ text, colours and state of every button / label below widget - what snap does not keep (channel buttons):
        [(path below widget, line)] """
    out = [] if out is None else out
    root = str(widget) if root is None else root
    try:
        cls = widget.winfo_class()
        if cls in ('Button', 'TButton', 'Label', 'TLabel', 'Checkbutton', 'TCheckbutton', 'Menubutton'):
            out.append((str(widget)[len(root):] or 'self',
                        f"{cls} '{_opt(widget, 'text')}' bg={_opt(widget, 'background', 'bg')} "
                        f"fg={_opt(widget, 'foreground', 'fg')} state={_opt(widget, 'state')} "
                        f"relief={_opt(widget, 'relief')} style={_opt(widget, 'style')}"))
        for child in widget.winfo_children():
            _looks(child, depth + 1, out, root)
    except tk.TclError:
        pass
    return out


def _side(gui, n):
    return getattr(gui, 'tabbed_sideFrame' if n == 1 else 'tabbed_sideFrame2', None)


# ---------------------------------------------------------------------------------------------------- main parts
def _attr(*names):
    def get(gui):
        obj = gui
        for name in names:
            obj = getattr(obj, name, None)
            if obj is None:
                return None
        return obj
    return get


def _part_window(get, title, before=None, after=None):
    """ opener of a main window part: the proxy whose page is get(gui) """
    def open_(gui):
        state = {}

        def show(_name):
            if before is not None and 'done' not in state:
                state['done'] = True
                state['undo'] = before(gui)

        def restore():
            if after is not None and 'done' in state:
                try:
                    after(gui, state.get('undo'))
                except tk.TclError:
                    pass
        return _proxy(gui, title, show=show, page=lambda _name: get(gui), restore=restore)
    return open_


def _virtual_window(lines_of, title):
    def open_(gui):
        top = {}

        def page(_name):
            return _virtual(top['w'], lines_of(gui))
        top['w'] = _proxy(gui, title, page=page)
        return top['w']
    return open_


def _details_off(gui):
    was = bool(gui.setting_ax25_details.get())
    gui.apply_ax25_details(False)
    return was


def _details_back(gui, was):
    gui.apply_ax25_details(bool(was))


def _ch_buttons(gui):
    frame = getattr(gui, 'chBtn_frame', None)
    return _looks(frame) if frame is not None else ['no channel buttons']


def _init_lines(gui):
    alarm = getattr(gui, 'Alarm_Frame', None)
    ind = getattr(alarm, 'init_indicator', None)
    if ind is None:
        return ['no init indicator']
    out = []
    for name in ('state', 'active', 'is_on', 'text', 'items'):
        value = getattr(ind, name, None)
        if callable(value):
            try:
                value = value()
            except TypeError:
                continue
        if value is not None:
            out.append(f'{name}={value!r}'[:300])
    return out or [f'{type(ind).__name__}']


def _activity(gui):
    """ the module activity list of the alarm frame (a Toplevel of its own) """
    alarm = gui.Alarm_Frame
    alarm.open_activity_list()
    return getattr(alarm, '_act_win', None)


MAIN_PARTS = {
    'ax25_status': _part_window(_attr('AX25StatusBar'), 'AX.25 status'),
    'ax25_status_plain': _part_window(_attr('AX25StatusBar'), 'AX.25 status (no details)', _details_off,
                                      _details_back),
    'conn_status': _part_window(_attr('ConnStatusBar'), 'connection status'),
    'ch_buttons': _virtual_window(_ch_buttons, 'channel buttons'),
    'ch_buttons_text': _part_window(_attr('chBtn_frame'), 'channel buttons (texts)'),
    'alarm': _part_window(_attr('Alarm_Frame'), 'alarm frame'),
    'alarm_looks': _virtual_window(lambda gui: _looks(gui.Alarm_Frame), 'alarm frame (colours)'),
    'qso': _part_window(_attr('qso_frame'), 'QSO'),
    'monitor': _part_window(_attr('monFrame'), 'monitor'),
    'mon_filter': _part_window(_attr('monFrame', 'filter_host', 'bar'), 'monitor filter bar'),
    'mon_filter_host': _part_window(_attr('monFrame', 'filter_host', 'field'), 'monitor filter host'),
    'pre_txt': _part_window(_attr('_pre_txt_frame'), 'pre-write text'),
    'init': _virtual_window(_init_lines, 'init indicator'),
}
MAIN_WINDOWS = {
    'activity': _activity,
}


# ---------------------------------------------------------------------------------------------------- side frames
def _schema_busy(sf):
    """ TESTWACHE-202 (31.12.): the compact schema tab ticks every 2 s without the window's quick ticks (GUI-2-126
        on purpose: in a remote GUI each tick is a query over the line) - its router box has no data ('ROUTER ?',
        'no data') for one or two ticks after the page is selected, on either side, and that picture is stable for
        2 s: the take waits until the router source has answered (masked counts as answered) """
    def busy():
        view = getattr(getattr(sf, '_schema', None), '_view', None)
        return view is None or getattr(view, 'sources', {}).get('router') == 'none'
    return busy


def _side_page(n, page):
    def open_(gui):
        sf = _side(gui, n)
        state = {}

        def show(_name):
            if sf is None or 'done' in state:
                return
            state['done'] = True
            if page in getattr(sf, '_hidden', ()):
                sf.show_page(page, True)
                state['hidden'] = True
            state['before'] = sf._page_now() if hasattr(sf, '_page_now') else None
            sf.select_page(page)

        def restore():
            if sf is None:
                return
            try:
                if state.get('before'):
                    sf.select_page(state['before'])
                if state.get('hidden'):
                    sf.show_page(page, False)
            except tk.TclError:
                pass
        return _proxy(gui, f'side {n} {page}', show=show,
                      page=lambda _name: getattr(sf, '_pages', {}).get(page) if sf is not None else None,
                      restore=restore, busy=_schema_busy(sf) if page == 'schema' and sf is not None else None)
    return open_


def _tab_lines(gui, n):
    sf = _side(gui, n)
    if sf is None:
        return ['no side frame']
    out = [f'mapped={bool(sf.winfo_ismapped()) if hasattr(sf, "winfo_ismapped") else "?"}',
           f'hidden={sorted(getattr(sf, "_hidden", ()))}', f'module_off={sorted(sf._mod_off())}']
    nb = getattr(sf, '_tabControl', None)
    if nb is not None:
        for tab in nb.tabs():
            out.append(f"tab '{nb.tab(tab, 'text')}' state={nb.tab(tab, 'state')}")
    for group, inner in sorted(getattr(sf, '_sub_nbs', {}).items()):
        for tab in inner.tabs():
            out.append(f"{group} > '{inner.tab(tab, 'text')}' state={inner.tab(tab, 'state')}")
    return out


def _menu_lines(lines, depth=0):
    out = []
    for kind, label, enabled, payload in lines:
        out.append(f"{'  ' * depth}{kind} '{label}' {'on' if enabled else 'grey'}")
        if kind == 'cascade':
            out += _menu_lines(payload, depth + 1)
    return out


def _row_menu_lines(gui, n, page):
    """ the row menus (gui_classes.guiCL_row_menu.RowMenu) of every table of the page, for its first row: entries
        and greyed state as RowMenu.lines gives them - the menu is not posted, nothing runs """
    sf = _side(gui, n)
    frame = getattr(sf, '_pages', {}).get(page) if sf is not None else None
    if frame is None:
        return ['no page']
    out, stack = [], [frame]
    while stack:
        w = stack.pop()
        menu = getattr(w, '_popt_row_menu', None)
        if menu is not None:
            rows = w.get_children('')
            path = str(w)[len(str(frame)):]
            if not rows:
                out.append((path, 'no rows'))
            else:
                try:
                    out.append((path, ' | '.join(_menu_lines(menu.lines(rows[0])))))
                except Exception as ex:             # noqa: BLE001 - shown as the take, both sides alike
                    out.append((path, f'lines failed: {ex!r}'))
        try:
            stack.extend(w.winfo_children())
        except tk.TclError:
            pass
    return sorted(out) or ['no row menu']


def _side_row_menu(n, page):
    def open_(gui):
        top = {}
        page_open = _side_page(n, page)(gui)        # the page selected (data loaded), restored with its proxy

        def page_fn(_name):
            page_open.show_tab(page)
            return _virtual(top['w'], _row_menu_lines(gui, n, page))
        top['w'] = _proxy(gui, f'side {n} {page} row menu', page=page_fn,
                          restore=lambda: page_open.destroy() if page_open.winfo_exists() else None)
        return top['w']
    return open_


# side pages with a row menu (RowMenu on their tables); the others have none
ROW_MENU_PAGES = ('connects', 'mh', 'tracer')


def _side_tabs(n):
    return _virtual_window(lambda gui: _tab_lines(gui, n), f'side {n} tabs')


def keys() -> list:
    from gui.guiMain.frames.side_pages import PAGES
    out = [f'main:{p}' for p in MAIN_PARTS] + [f'main:{w}' for w in MAIN_WINDOWS]
    for n in SIDES:
        out.append(f'side:{n}.tabs')
        out += [f'side:{n}.{page}' for page in PAGES]
        out += [f'side:{n}.{page}.rowmenu' for page in ROW_MENU_PAGES]
    return out


def opener(kind, name):
    """ (open, page) of a 'main:' / 'side:' key """
    if kind == 'main':
        if name in MAIN_PARTS:
            return MAIN_PARTS[name], name
        return MAIN_WINDOWS[name], None
    n, _, page = name.partition('.')
    n = int(n)
    if page == 'tabs':
        return _side_tabs(n), 'tabs'
    if page.endswith('.rowmenu'):
        return _side_row_menu(n, page[:-len('.rowmenu')]), 'rowmenu'
    return _side_page(n, page), page
