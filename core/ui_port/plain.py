"""
S2 (Fern-GUI, M1): what crosses the facade is plain data - a copy, never a live core object.

    plain(value)     deep copy of plain data; TypeError on anything else (a connection, a port, a datetime ...)
    freeze(value)    read-only form of plain data for snapshots (dict -> MappingProxyType, list -> tuple)
    thaw(value)      a frozen value back to ordinary dicts and lists (what a network client would get)

Plain data: None, bool, int, float, str, and lists, tuples and dicts of plain data with str keys (int keys are
allowed too: channel and port numbers). Bytes are not plain (a network client gets JSON). Scalars must be of exactly
these types (an IntEnum or a str subclass is refused); containers of any dict/list/tuple kind become plain copies.

Tk-free, standard library only (Python >= 3.8).
"""
from types import MappingProxyType

SCALARS = (type(None), bool, int, float, str)
MAX_DEPTH = 32


def plain(value, _depth: int = 0):
    if _depth > MAX_DEPTH:
        raise TypeError('plain data nested too deep')
    if type(value) in SCALARS:          # exact (S2 security S2): a str/int subclass may carry a live object
        return value
    if isinstance(value, (dict, MappingProxyType)):
        out = {}
        for key, item in value.items():
            if type(key) not in (str, int):
                raise TypeError(f'not plain data: key {type(key).__name__}')
            out[key] = plain(item, _depth + 1)
        return out
    if isinstance(value, (list, tuple)):
        return [plain(item, _depth + 1) for item in value]
    raise TypeError(f'not plain data: {type(value).__module__}.{type(value).__name__}')


def freeze(value):
    """ value must be plain already (plain() first) """
    if isinstance(value, dict):
        return MappingProxyType({key: freeze(item) for key, item in value.items()})
    if isinstance(value, list):
        return tuple(freeze(item) for item in value)
    return value


def thaw(value):
    if isinstance(value, (dict, MappingProxyType)):
        return {key: thaw(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [thaw(item) for item in value]
    return value
