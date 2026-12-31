"""
Settings window: navigation column on the left instead of the side tabs (user 22.12., KOORDINATION: "the layout
of the statistics window, with the clean left column").

Left a Treeview (show='tree', selectmode 'browse') like gui/plots/statistic/window.py: groups as parent rows,
pages as child rows, one width for all, left aligned. Right the page of the selected row. A page is built the
first time it is shown (on_build(name, page) reports it); a group row shows its first page.

Tk-free part: GROUPS, grouped(keys), group_text(). Widget: PageStack, with select/index/tab/forget/host_of like
the old _HostNotebook (no scroll frame hosts any more), so code that knows only the page keeps working.
"""
import tkinter as tk
from tkinter import ttk

from fnc.str_fnc import get_strTab

# (group id, page keys) - the order of the old side tabs stays recognisable
GROUPS = (
    ('station', ('general_settings', 'prp_settings', 'stat_settings')),
    ('radio', ('port', 'beacon_settings', 'Digipeater', 'MCast', 'RX-Echo', 'dx_mode_settings')),
    ('services', ('F-Text', 'converse_settings', 'web_settings', 'remote_gui_settings', 'notify_settings',
                  'mqtt_settings', 'ft_settings', 'printer_settings', 'net_inventory_settings')),
    ('display', ('cfg_monc_tab',)),
    ('system', ('cfg_transfer_tab', 'db_settings', '1-Wire', 'GPIO')),
)
# GUI-116 a: every page of SettingsMain._win_tab is named here (tests/test_gui_settings_nav guards it); OTHER is only
# the safety net for a page added without a group
OTHER = 'system'                     # a page no group names goes to the end of this group

# group titles: string keys settings_grp_<id> (cfg/string_tab_mon.py, DEV-GUI, 11 languages)

NAV_WIDTH_MIN = 150                   # px, column width = widest row (all rows of one language: one width)
NAV_PAD = 16                          # px beside the widest text (the rows have no indicator, see _item_layout)
GROUP_PREFIX = ' '                    # themes without item padding (default/alt/clam): text off the border
PAGE_PREFIX = '    '                  # a page row is indented under its group (one level, no tree lines)
GROUP_FONT = 'TkHeadingFont'          # group rows: bold heading, they only lead to their first page

# KOORDINATION 22.12. (user rule 'no scroll in windows'): no page sits in a scroll frame any more; every page
# fits the room in every language with 10 % wider fonts (tests/test_gui_settings_pages_fit, test_gui_settings_nav).
# host_of() stays for callers that knew the old ScrollFrame host: it returns the page itself.


def group_text(group: str, lang: int) -> str:
    return get_strTab(f'settings_grp_{group}', lang)


def nav_width(rows, font) -> int:
    """ px of the column for rows [(is_group, text)]: widest text + NAV_PAD, at least NAV_WIDTH_MIN """
    import tkinter.font as tkfont
    group_font = tkfont.nametofont(GROUP_FONT)
    widest = max([(group_font if is_group else font).measure((GROUP_PREFIX if is_group else PAGE_PREFIX) + text)
                  for is_group, text in rows] or [0])
    return max(NAV_WIDTH_MIN, widest + NAV_PAD)


def single(pages) -> bool:
    """ R72 (KOORDINATION): a group with one page is one row - the page, in the look of a group row, without a
    head row of its own (the column has no row to spare at 1280 x 720 with 10 % wider fonts) """
    return len(pages) == 1


def nav_rows(keys, lang: int) -> list:
    """ [(is_group, text)] of the column for these page keys in language lang (is_group: the look - bold, not
    indented; a group of one page is that page alone, as one such row) """
    rows = []
    for group, pages in grouped(keys):
        texts = [get_strTab(key, lang, warning=False).strip() for key in pages]
        if single(pages):
            rows.append((True, texts[0]))
            continue
        rows.append((True, group_text(group, lang)))
        rows += [(False, text) for text in texts]
    return rows


def grouped(keys) -> list:
    """ [(group id, [page keys])] for the pages that exist (keys), in GROUPS order; empty groups left out,
    unknown pages at the end of OTHER """
    keys = list(keys)
    known = {key for _group, members in GROUPS for key in members}
    rows = []
    for group, members in GROUPS:
        pages = [key for key in members if key in keys]
        if group == OTHER:
            pages += [key for key in keys if key not in known]
        if pages:
            rows.append((group, pages))
    return rows


def _no_indicator(layout):
    out = []
    for element, opts in layout:
        if 'indicator' in element:
            continue
        opts = dict(opts)
        if 'children' in opts:
            opts['children'] = _no_indicator(opts['children'])
        out.append((element, opts))
    return out


def _item_layout(style):
    """ rows without the open/close indicator: no room left free before the text (flat list, no tree) """
    try:
        style.layout('SettingsNav.Treeview.Item', _no_indicator(style.layout('Treeview.Item')))
    except tk.TclError:
        pass                    # theme without that layout: the rows keep the indicator room


def fit_nav(nav, rows):
    """ one look for every navigation column: row height from the fonts, no indicator room, one width for all
    rows (widest text), height = number of rows. rows [(is_group, text)] """
    import tkinter.font as tkfont
    try:
        font = tkfont.nametofont(ttk.Style(nav).lookup('Treeview', 'font') or 'TkDefaultFont')
    except tk.TclError:
        font = tkfont.nametofont('TkDefaultFont')
    line = max(font.metrics('linespace'), tkfont.nametofont(GROUP_FONT).metrics('linespace'))
    style = ttk.Style(nav)
    # wider fonts: rows grow; 5 px (was 6) since the remote GUI page: 24 rows fit 1280x720 at +10 % fonts
    style.configure('SettingsNav.Treeview', rowheight=line + 5)
    _item_layout(style)
    width = nav_width(rows, font)
    nav.column('#0', width=width, minwidth=width, stretch=False)
    nav.configure(height=max(1, len(rows)))


class NavNotebook(ttk.Frame):
    """ KOORDINATION>GUI-120 (user 22.12.): the PMS/BBS and APRS settings windows had a ttk.Notebook with
    tabposition='wn' - side tabs of different widths, ragged. This is the same left column as the settings window
    (PageStack) without groups, with the part of the ttk.Notebook API those windows and their tests use:
        add(page, text=)            pages are built by the caller with this widget or .area as master (Tk lets a
                                    widget be shown in a descendant of its parent: pack(in_=area))
        select()                    path name of the shown page ('' none) - nametowidget(select()) works
        select(page | index)        show it; <<NotebookTabChanged>> on this widget as before
        tabs(), index(page|'end'), tab(page, 'text'), tab(page, text=...), forget(page)
        tab(page, state='disabled'|'normal'), tab(page, 'state')    a locked row: grey, cannot be selected (R82)
    GUI-121: also the station texts, port settings (one row per port, rows come and go) and the user DB window.
    """

    FIT_TABS = True                       # guiCL_fit.each_tab walks it like a notebook

    def __init__(self, master, **kw):
        super().__init__(master, **kw)
        self._pages = []                  # [(page, text)] in add order
        self._current = None
        self._locked = set()              # str(page) of the rows that cannot be selected (state='disabled')
        # pack, not grid, here and in the area: old pages pack themselves into their notebook before add()
        # (ttk.Notebook ignores that, a grid master would refuse it); add() takes them out again
        self._nav = ttk.Treeview(self, show='tree', selectmode='browse', style='SettingsNav.Treeview')
        self._nav.pack(side='left', fill='y', padx=(0, 8))
        self._nav.bind('<<TreeviewSelect>>', self._nav_selected)
        self._nav.tag_configure('locked', foreground=_disabled_fg(self))
        self.area = ttk.Frame(self)
        self.area.pack(side='left', fill='both', expand=True)

    def add(self, page, text: str = ''):
        text = str(text).strip()
        if page.winfo_manager() == 'pack':
            page.pack_forget()
        elif page.winfo_manager() == 'grid':
            page.grid_forget()
        self._pages.append((page, text))
        self._nav.insert('', tk.END, iid=str(page), text=PAGE_PREFIX + text)
        self._fit()
        if self._current is None:
            self._show(page)
            self._nav.selection_set(str(page))
            self._nav.focus(str(page))

    def _fit(self):
        fit_nav(self._nav, [(False, t) for _p, t in self._pages])

    @property
    def nav(self):
        """ the navigation column (a ttk.Treeview, one row per page, iid str(page)): for a row tooltip """
        return self._nav

    def forget(self, tab_id):
        """ take the page out of the column (not destroyed, like ttk.Notebook.forget); the shown page goes to
        its neighbour """
        page = self._page_of(tab_id)
        if page is None:
            raise tk.TclError(f'no page {tab_id!r}')
        i = self.index(page)
        del self._pages[i]
        if self._nav.exists(str(page)):
            self._nav.delete(str(page))
        page.pack_forget()
        self._fit()
        if page is self._current:
            self._current = None
            if self._pages:
                self.select(min(i, len(self._pages) - 1))

    def _page_of(self, tab_id):
        if isinstance(tab_id, int):
            return self._pages[tab_id][0] if 0 <= tab_id < len(self._pages) else None
        for page, _text in self._pages:
            if page is tab_id or str(page) == str(tab_id):
                return page
        return None

    def tabs(self) -> tuple:
        return tuple(str(page) for page, _t in self._pages)

    def index(self, tab_id) -> int:
        if tab_id == 'end':
            return len(self._pages)
        if tab_id == 'current':
            tab_id = self._current
        page = self._page_of(tab_id)
        if page is None:
            raise tk.TclError(f'no page {tab_id!r}')
        return [p for p, _t in self._pages].index(page)

    def tab(self, tab_id, option=None, **kw):
        i = self.index(tab_id)
        page = self._pages[i][0]
        if 'state' in kw:                               # R82: a locked page stays listed, grey, not selectable
            if kw['state'] == 'disabled':
                self._locked.add(str(page))
                self._nav.item(str(page), tags=('locked',))
                if page is self._current:
                    free = [p for p, _t in self._pages if str(p) not in self._locked]
                    if free:
                        self.select(free[0])
            else:
                self._locked.discard(str(page))
                self._nav.item(str(page), tags=())
            if 'text' not in kw:
                return None
        if 'text' in kw:                                # rename (port settings: the port's name changed)
            self._pages[i] = (page, str(kw['text']).strip())
            self._nav.item(str(page), text=PAGE_PREFIX + self._pages[i][1])
            self._fit()
            return None
        text = self._pages[i][1]
        state = 'disabled' if str(page) in self._locked else 'normal'
        if option == 'text':
            return text
        if option == 'state':
            return state
        return dict(text=text, state=state)

    def select(self, tab_id=None):
        if tab_id is None:
            return '' if self._current is None else str(self._current)
        page = self._page_of(tab_id)
        if page is None:
            raise tk.TclError(f'no page {tab_id!r}')
        if str(page) in self._locked:                   # like a disabled ttk.Notebook tab: not shown
            return None
        if tuple(self._nav.selection()) != (str(page),):
            self._nav.selection_set(str(page))        # -> _nav_selected -> _show
        self._nav.focus(str(page))
        self._nav.see(str(page))
        self._show(page)
        return None

    def _nav_selected(self, _event=None):
        sel = self._nav.selection()
        page = self._page_of(sel[0]) if sel else None
        if page is not None and str(page) in self._locked:     # back to the shown page
            if self._current is not None:
                self._nav.selection_set(str(self._current))
            return
        if page is not None:
            self._show(page)

    def _show(self, page):
        if page is self._current:
            return
        if self._current is not None:
            self._current.pack_forget()
        page.pack(in_=self.area, fill='both', expand=True)
        if page.master is self:
            page.lift(self.area)            # a sibling of the area: on top of it, else it hides behind
        self._current = page
        self.event_generate('<<NotebookTabChanged>>')


def _disabled_fg(widget) -> str:
    """ the grey of disabled text in the current theme (TLabel), else a plain grey """
    try:
        colour = ttk.Style(widget).lookup('TLabel', 'foreground', ('disabled',))
        return str(colour or 'grey50')
    except tk.TclError:
        return 'grey50'


class PageStack(ttk.Frame):
    """ navigation column + page area. add_page() registers a page; it is built when first selected. """

    def __init__(self, master, lang: int, on_build=None, **kw):
        super().__init__(master, **kw)
        self._lang = lang
        self._on_build = on_build
        self._specs = {}                  # name -> (page_cls, owner, text)
        self._order = []
        self._pages = {}                  # name -> page (built)
        self._current = ''
        self.columnconfigure(1, weight=1)
        self.rowconfigure(0, weight=1)
        self._nav = ttk.Treeview(self, show='tree', selectmode='browse', style='SettingsNav.Treeview')
        self._nav.grid(row=0, column=0, sticky='ns', padx=(0, 8))
        self._nav.bind('<<TreeviewSelect>>', self._nav_selected)
        # the event is optional: a P176 run called the Home command once without one (a Tcl command name used again
        # by Tkinter, id + 'lambda', for a stale WM_DELETE_WINDOW) - a TypeError instead of nothing (GCV, 31.12.)
        self._nav.bind('<Home>', lambda _e=None: self._select_end(0))
        self._nav.bind('<End>', lambda _e=None: self._select_end(-1))
        self._area = ttk.Frame(self)
        self._area.grid(row=0, column=1, sticky='nsew')
        self._area.columnconfigure(0, weight=1)
        self._area.rowconfigure(0, weight=1)

    # ------------------------------------------------------------ pages
    def add_page(self, name: str, page_cls, owner, text: str):
        """ register (not build); the navigation is filled by fill() """
        self._specs[name] = (page_cls, owner, text.strip())
        if name not in self._order:
            self._order.append(name)

    def fill(self):
        nav = self._nav
        for iid in nav.get_children(''):
            nav.delete(iid)
        nav.tag_configure('group', font=GROUP_FONT)
        rows = []
        for group, pages in grouped(self._order):
            if single(pages):                   # R72: one row, the page itself, looking like a group row
                text = self._specs[pages[0]][2]
                nav.insert('', tk.END, iid=pages[0], text=GROUP_PREFIX + text, tags=('group',))
                rows.append((True, text))
                continue
            title = group_text(group, self._lang)
            nav.insert('', tk.END, iid=f'grp:{group}', text=GROUP_PREFIX + title, tags=('group',))
            rows.append((True, title))
            for name in pages:
                text = self._specs[name][2]
                nav.insert('', tk.END, iid=name, text=PAGE_PREFIX + text)
                rows.append((False, text))
        self._fit_width(rows)

    def _fit_width(self, rows):
        fit_nav(self._nav, rows)

    def names(self) -> list:
        return list(self._order)

    def page(self, name: str):
        """ the page, built now if it is not yet """
        page = self._pages.get(name)
        if page is not None or name not in self._specs:
            return page
        page_cls, owner, _text = self._specs[name]
        page = page_cls(self._area, owner)
        self._pages[name] = page
        if self._on_build is not None:
            self._on_build(name, page)
        return page

    def built(self) -> dict:
        return dict(self._pages)

    def name_of(self, tab_id) -> str:
        """ page name of a name, a page, its host or an index """
        if tab_id is None:
            return ''
        if isinstance(tab_id, int):
            return self._order[tab_id] if 0 <= tab_id < len(self._order) else ''
        text = str(tab_id)
        if text in self._specs:
            return text
        for name, page in self._pages.items():
            if text == str(page):
                return name
        return ''

    @staticmethod
    def host_of(tab_id):
        """ the widget the stack shows for a page: the page itself (there are no scroll frame hosts) """
        return tab_id

    # ------------------------------------------------------------ notebook-like API
    def select(self, tab_id=None):
        """ no argument: the shown page's name ('' none); else show that page (name, page, host or index) """
        if tab_id is None:
            return self._current
        name = self.name_of(tab_id)
        if not name:
            raise tk.TclError(f'no settings page {tab_id!r}')
        self._show(name)
        if tuple(self._nav.selection()) != (name,):
            self._nav.selection_set(name)
        self._nav.focus(name)               # arrow keys go on from here
        self._nav.see(name)
        return None

    def index(self, tab_id):
        if tab_id == 'end':
            return len(self._order)
        name = self.name_of(tab_id)
        if not name:
            raise tk.TclError(f'no settings page {tab_id!r}')
        return self._order.index(name)

    def tab(self, tab_id, option=None, **kw):
        name = self.name_of(tab_id)
        if option == 'text':
            return self._specs[name][2]
        return dict(text=self._specs[name][2])

    def remove(self, name: str):
        """ N131 M3: the page goes from the navigation (its GUI module was hidden); call fill() after """
        if name not in self._order:
            return
        self.forget(name)
        self._order.remove(name)
        self._specs.pop(name, None)

    def forget(self, tab_id):
        """ drop the built page (it is built again on the next show) """
        name = self.name_of(tab_id)
        page = self._pages.pop(name, None)
        if page is None:
            return
        if page.winfo_exists():
            page.destroy()
        if self._current == name:
            self._current = ''

    # ------------------------------------------------------------ showing
    def _nav_selected(self, _event=None):
        sel = self._nav.selection()
        if not sel:
            return
        iid = sel[0]
        if iid.startswith('grp:'):
            self._group_selected(iid)
            return
        if iid != self._current:
            self._show(iid)

    def _select_end(self, at: int):
        pages = [iid for iid in self._nav.get_children('') if not iid.startswith('grp:')]
        if pages:
            self.select(pages[at])
        return 'break'

    def _group_selected(self, group: str):
        """ a group row shows the page below it; arrow up from that page goes on to the page above the group """
        nav = self._nav
        below, above = nav.next(group), nav.prev(group)
        target = below
        if self._current and self._current == below:
            target = above or self._current
        if target:
            nav.selection_set(target)
            nav.focus(target)
            nav.see(target)

    def _show(self, name: str):
        page = self.page(name)
        if page is None:
            return
        for shown in list(self._area.grid_slaves()):
            shown.grid_remove()
        page.grid(row=0, column=0, sticky='nsew')
        self._current = name
