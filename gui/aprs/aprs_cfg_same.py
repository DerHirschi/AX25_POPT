"""
GCV-8 (Testwache, 30.12.): 'Save' in the APRS settings window writes only what changed. Two values of a config area
are the same when they differ only in a form the stored JSON cannot tell apart: a tuple and a list with the same
items (ais_host is a tuple in the window, a list in the file), and the order of a port list ('..._ports': the tabs
build it from their check boxes, the file keeps the order it was saved in).

    same_cfg(a, b) -> bool

Tk-free, standard library only (Python >= 3.8).
"""


def _plain(value, key: str = ''):
    if isinstance(value, dict):
        return {k: _plain(v, str(k)) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        items = [_plain(v) for v in value]
        if key.endswith('_ports'):
            return sorted(items, key=repr)
        return items
    return value


def same_cfg(a, b) -> bool:
    """ True when a and b hold the same values (tuple = list, port lists in any order) """
    return _plain(a) == _plain(b)
