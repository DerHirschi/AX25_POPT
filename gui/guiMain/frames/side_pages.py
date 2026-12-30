"""Side frame pages: one flat row of tabs, only 'Post' has inner tabs (user 22.12., KOORDINATION>GUI-96/-99).

The inner notebooks of 6e9c4fd5 (Stationen / Netz / Post) made the pages too small. Now every page is a tab of its
own with the full area, except two groups with inner tabs (GROUPS): Einstellungen (channel, Global) and Post. Against cut names
the tabs carry a short text (SHORT) and the full name as tooltip; a right click on the tab row ticks the pages shown,
per side frame (gui_cfg_rtab_hidden); a group without a shown page is hidden too. 'kanal' always stays.

The selected page is saved per side frame as gui_cfg_rtab_index (an int as before): CODE_BASE + its place in PAGES.
An old value (< CODE_BASE, the index in the flat notebook of up to R40) is read once via OLD_ORDER.
No Tk here: the layout and the saved values are testable without a display.
"""
PAGES = ('kanal', 'global', 'connects', 'mh', 'tracer', 'routing', 'schema', 'monitor', 'bbs', 'boxmail', 'prp',
         'plot', 'aprs', 'gpio')         # new pages at the end: the saved codes stay (P182: GPIO status, user 29.12.)
# short tab texts (the full, translated name is the tooltip); language-neutral, easy to change here
SHORT = {'kanal': 'Ch', 'global': 'Gl', 'connects': 'Con', 'mh': 'MH', 'tracer': 'Tr', 'routing': 'Rt',
         'schema': 'Sy', 'monitor': 'Mon', 'bbs': 'BBS', 'boxmail': 'Box', 'prp': 'PRP', 'plot': 'BW', 'aprs': 'APRS',
         'gpio': 'GPIO'}
# groups with inner tabs (user 22.12. ~18:10/~18:20, KOORDINATION>GUI-99/-100): Einstellungen (channel, Global) and
# Post (with the APRS messages of DEV-APRS, KOORDINATION>GUI-98); every other page is a tab of its own
GROUPS = {'settings': ('kanal', 'global'), 'post': ('bbs', 'boxmail', 'aprs')}
# PRIO 193 (user 29.12.): 'Set' became the gear (its tooltip: the full, translated name); its inner tabs carry their
# full, translated names ('Kanal | Global') - "Set > Gl" was not found. The saved codes stay (CODE_BASE + place)
GROUP_SHORT = {'settings': '\u2699', 'post': 'Post'}
FULL_NAME_PAGES = ('kanal', 'global')      # inner tabs with the full name instead of SHORT
GROUP_KEY = {'settings': 'settings', 'post': 'gtab_side_post'}     # full name (tooltip)
TAB_STYLE = 'Side.TNotebook'       # the side frames' notebooks: less padding per tab (~425 px, +10 % fonts)
TAB_PAD = (2, 1)
FIXED = ('kanal',)                  # cannot be hidden: the fallback page
# the flat notebook up to R40: channel, Global, Connects, Monitor, MH, Tracer, PRP, plot, routing, BBS, schema, box mail
OLD_ORDER = ('kanal', 'global', 'connects', 'monitor', 'mh', 'tracer', 'prp', 'plot', 'routing', 'bbs', 'schema',
             'boxmail')
CODE_BASE = 100


def hidden_pages(raw) -> list:
    """ the saved hidden pages of one side frame, cleaned: known pages only, never a FIXED one, PAGES order """
    try:
        names = {str(x) for x in (raw or ())}
    except TypeError:
        return []
    return [p for p in PAGES if p in names and p not in FIXED]


def group_of(page):
    """ the group a page is an inner tab of, None for a tab of its own """
    for group, pages in GROUPS.items():
        if page in pages:
            return group
    return None


def main_row(pages=PAGES) -> list:
    """ the tabs of the main row in order: a page of its own or a group (at the place of its first page) """
    out = []
    for page in pages:
        item = group_of(page) or page
        if item not in out:
            out.append(item)
    return out


def shown_page(page, hidden) -> str:
    """ the page to show for a saved / wanted page: itself, 'kanal' when it is unknown or hidden """
    return page if page in PAGES and page not in set(hidden or ()) else FIXED[0]


def code_of(page: str) -> int:
    return CODE_BASE + PAGES.index(page)


def page_of(saved):
    """ the page of a saved value (new code or old flat index), None when unknown """
    try:
        saved = int(saved)
    except (TypeError, ValueError):
        return None
    if saved >= CODE_BASE:
        index = saved - CODE_BASE
        return PAGES[index] if index < len(PAGES) else None
    return OLD_ORDER[saved] if 0 <= saved < len(OLD_ORDER) else None
