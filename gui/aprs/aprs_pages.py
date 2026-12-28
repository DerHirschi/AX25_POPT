"""
R75 (Testwache TW-P147-4): the big APRS tables come in pages (ax25aprs/aprs_ui_port.py, PAGE_BYTES). A page has the
form of the whole answer - a list, or {name: [...]} - with the entries from offset on; an empty page is the end.

    PAGED                         the query names that page (args offset)
    count(page)                   entries in a page (lists of a dict added up); 0 for None
    merge(acc, page)              acc with the page appended (acc None: the page itself)
    collect(ask, name, **args)    all pages: ask(name, offset=..., **args) until an empty one; None if the first is None

Tk-free, standard library only, Python >= 3.8.
"""
PAGED = frozenset(('aprs.rx_buffer', 'aprs.mon_tables', 'aprs.msg_pool', 'aprs.tracer_rows'))
PAGES_MAX = 1000        # pages for one table at most (a core that never answers empty must not hold the window)


def count(page) -> int:
    if isinstance(page, dict):
        return sum(len(v) for v in page.values() if isinstance(v, list))
    return len(page) if isinstance(page, list) else 0


def merge(acc, page):
    if acc is None:
        return {k: list(v) if isinstance(v, list) else v for k, v in page.items()} if isinstance(page, dict) \
            else list(page or [])
    if isinstance(acc, dict) and isinstance(page, dict):
        for k, v in page.items():
            if isinstance(v, list):
                acc.setdefault(k, []).extend(v)
        return acc
    if isinstance(acc, list) and isinstance(page, list):
        acc.extend(page)
    return acc


def collect(ask, name: str, /, **args):
    args.pop('offset', None)
    acc, offset = None, 0
    for _ in range(PAGES_MAX):
        page = ask(name, offset=offset, **args)
        if page is None:
            return acc
        n = count(page)
        acc = merge(acc, page)
        if not n:
            break
        offset += n
    return acc
