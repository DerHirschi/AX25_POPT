"""
Last shown page of the settings window (gui_main_parm.gui_parm_settings_page, DEV-GUI-2, R41): window state,
kept over a restart, never exported and never written remotely (RUNTIME_SUBKEYS). No GUI imports here.
"""

PAGE_MAX_LEN = 64


def settings_page(stored, pages) -> str:
    """ stored value -> the page to show: the stored name if it is one of pages, else the first page
    ('' when there is no page). pages: the page names in the order shown. """
    pages = [str(p) for p in pages or ()]
    if not pages:
        return ''
    stored = stored if isinstance(stored, str) else ''
    return stored if stored in pages else pages[0]


def page_to_store(name) -> str:
    """ page name -> value to store ('' for anything that is no short name) """
    return name if isinstance(name, str) and 0 < len(name) <= PAGE_MAX_LEN else ''
