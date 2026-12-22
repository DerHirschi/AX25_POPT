"""
Settings window: navigation column on the left instead of the side tabs (user 22.12., KOORDINATION: "the layout
of the statistics window, with the clean left column").

Left a Treeview (show='tree', selectmode 'browse') like gui/plots/statistic/window.py: groups as parent rows,
pages as child rows, one width for all, left aligned. Right the page of the selected row. A page is built the
first time it is shown (on_build(name, page) reports it); a group row shows its first page.

Tk-free part: GROUPS, grouped(keys), group_text(). Widget: PageStack, with select/index/tab/forget/host_of like
the old _HostNotebook, so code that knows only the page keeps working.
"""
import tkinter as tk
from tkinter import ttk

from fnc.str_fnc import get_strTab
from gui.gui_classes.guiCL_scrollframe import ScrollFrame

# (group id, page keys) - the order of the old side tabs stays recognisable
GROUPS = (
    ('station', ('general_settings', 'prp_settings', 'stat_settings')),
    ('radio', ('port', 'beacon_settings', 'Digipeater', 'MCast', 'RX-Echo')),
    ('services', ('F-Text', 'converse_settings', 'web_settings', 'notify_settings', 'ft_settings',
                  'printer_settings')),
    ('display', ('cfg_monc_tab',)),
    ('system', ('cfg_transfer_tab', '1-Wire', 'GPIO')),
)
OTHER = 'system'                     # a page no group names goes to the end of this group

# group titles: string keys settings_grp_<id> (language file, DEV-GUI); until they exist DE / EN from here
_GROUP_FALLBACK = dict(
    station=('Station', 'Station'),
    radio=('Funk / Ports', 'Radio / ports'),
    services=('Dienste', 'Services'),
    display=('Darstellung', 'Display'),
    system=('System', 'System'),
)

NAV_WIDTH_MIN = 150                   # px, column width = widest row (all rows of one language: one width)
NAV_PAD = 16                          # px beside the widest text (the rows have no indicator, see _item_layout)
PAGE_PREFIX = '   '                   # a page row is indented under its group (one level, no tree lines)
GROUP_FONT = 'TkHeadingFont'          # group rows: bold heading, they only lead to their first page

# pages without a ScrollFrame host (user 22.12.: inner tabs that fit; R33: they scrolled themselves)
OWN_SCROLL = ('general_settings', 'port')


def group_text(group: str, lang: int) -> str:
    key = f'settings_grp_{group}'
    text = get_strTab(key, lang, warning=False)
    if text != key:
        return text
    de, en = _GROUP_FALLBACK[group]
    return de if lang == 0 else en


def nav_width(rows, font) -> int:
    """ px of the column for rows [(is_group, text)]: widest text + NAV_PAD, at least NAV_WIDTH_MIN """
    import tkinter.font as tkfont
    group_font = tkfont.nametofont(GROUP_FONT)
    widest = max([(group_font if is_group else font).measure(text if is_group else PAGE_PREFIX + text)
                  for is_group, text in rows] or [0])
    return max(NAV_WIDTH_MIN, widest + NAV_PAD)


def nav_rows(keys, lang: int) -> list:
    """ [(is_group, text)] of the column for these page keys in language lang """
    rows = []
    for group, pages in grouped(keys):
        rows.append((True, group_text(group, lang)))
        rows += [(False, get_strTab(key, lang, warning=False).strip()) for key in pages]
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


class PageStack(ttk.Frame):
    """ navigation column + page area. add_page() registers a page; it is built when first selected. """

    def __init__(self, master, lang: int, on_build=None, **kw):
        super().__init__(master, **kw)
        self._lang = lang
        self._on_build = on_build
        self._specs = {}                  # name -> (page_cls, owner, text)
        self._order = []
        self._pages = {}                  # name -> page (built)
        self._hosts = {}                  # str(page) -> ScrollFrame
        self._current = ''
        self.columnconfigure(1, weight=1)
        self.rowconfigure(0, weight=1)
        self._nav = ttk.Treeview(self, show='tree', selectmode='browse', style='SettingsNav.Treeview')
        self._nav.grid(row=0, column=0, sticky='ns', padx=(0, 8))
        self._nav.bind('<<TreeviewSelect>>', self._nav_selected)
        self._nav.bind('<Home>', lambda _e: self._select_end(0))
        self._nav.bind('<End>', lambda _e: self._select_end(-1))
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
            title = group_text(group, self._lang)
            nav.insert('', tk.END, iid=f'grp:{group}', text=title, tags=('group',))
            rows.append((True, title))
            for name in pages:
                text = self._specs[name][2]
                nav.insert('', tk.END, iid=name, text=PAGE_PREFIX + text)
                rows.append((False, text))
        self._fit_width(rows)

    def _fit_width(self, rows):
        import tkinter.font as tkfont
        try:
            font = tkfont.nametofont(ttk.Style(self).lookup('Treeview', 'font') or 'TkDefaultFont')
        except tk.TclError:
            font = tkfont.nametofont('TkDefaultFont')
        line = max(font.metrics('linespace'), tkfont.nametofont(GROUP_FONT).metrics('linespace'))
        style = ttk.Style(self)
        style.configure('SettingsNav.Treeview', rowheight=line + 6)       # wider fonts: rows grow
        _item_layout(style)
        width = nav_width(rows, font)
        self._nav.column('#0', width=width, minwidth=width, stretch=False)
        self._nav.configure(height=max(1, len(rows)))

    def names(self) -> list:
        return list(self._order)

    def page(self, name: str):
        """ the page, built now if it is not yet """
        page = self._pages.get(name)
        if page is not None or name not in self._specs:
            return page
        page_cls, owner, _text = self._specs[name]
        if name in OWN_SCROLL:
            page = page_cls(self._area, owner)
            host = page
        else:
            host = ScrollFrame(self._area)
            host.inner.columnconfigure(0, weight=1)
            host.inner.rowconfigure(0, weight=1)
            page = page_cls(host.inner, owner)
            page.grid(row=0, column=0, sticky='nsew')
            self._hosts[str(page)] = host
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
            if text in (str(page), str(self.host_of(page))):
                return name
        return ''

    def host_of(self, tab_id):
        if tab_id is None:
            return None
        return self._hosts.get(str(tab_id), tab_id)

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

    def forget(self, tab_id):
        """ drop the built page (it is built again on the next show) """
        name = self.name_of(tab_id)
        page = self._pages.pop(name, None)
        if page is None:
            return
        host = self._hosts.pop(str(page), None)
        if host is not None:
            host.destroy()
        elif page.winfo_exists():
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
        for host in list(self._area.grid_slaves()):
            host.grid_remove()
        host = self.host_of(page)
        host.grid(row=0, column=0, sticky='nsew')
        self._current = name
