"""Side frame pages (sketch accepted by the user 22.12., KOORDINATION: 6 main tabs, the rest as inner tabs).

13 tabs in ~425 px showed cut names ('Glo', 'Mor', 'M'). Now:
Kanal | Global | Stationen (Connects, MH, Tracer) | Netz (Routing, Schema, Monitor) | Post (BBS, Box-Mail, PRP) | Plot

The selected page is saved per side frame as gui_cfg_rtab_index (an int as before): CODE_BASE + its place in PAGES.
An old value (< CODE_BASE, the index in the flat notebook of before) is read once via OLD_ORDER.
No Tk here: the layout and the saved codes are testable without a display.
"""
PAGES = ('kanal', 'global', 'connects', 'mh', 'tracer', 'routing', 'schema', 'monitor', 'bbs', 'boxmail', 'prp',
         'plot')
GROUPS = (
    ('kanal', ()),
    ('global', ()),
    ('stations', ('connects', 'mh', 'tracer')),
    ('net', ('routing', 'schema', 'monitor')),
    ('post', ('bbs', 'boxmail', 'prp')),
    ('plot', ()),
)
# the flat notebook up to R40: channel, Global, Connects, Monitor, MH, Tracer, PRP, plot, routing, BBS, schema, box mail
OLD_ORDER = ('kanal', 'global', 'connects', 'monitor', 'mh', 'tracer', 'prp', 'plot', 'routing', 'bbs', 'schema',
             'boxmail')
CODE_BASE = 100


def group_of(page: str) -> str:
    for group, pages in GROUPS:
        if page == group or page in pages:
            return group
    raise KeyError(page)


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
