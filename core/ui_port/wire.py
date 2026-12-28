"""
S2/S3 (Fern-GUI): the wire form of the facade - JSON, shared by every network client and the round-trip tests.

    text = dumps(value)             plain data -> JSON text
    value = loads(text)             JSON text -> plain data, the same as plain(value) (lists for tuples)

JSON knows only str keys. Plain data of the facade may have int keys (channel and port numbers, port_cfgs);
such a dict travels as {"__int_keys__": [[key, value], ...]} and comes back with int keys. A dict whose own
keys are all str travels as it is (a str key '__int_keys__' alone is refused: it would read back wrong).

Errors travel as {"error": <class name>, "msg": <text>}: error_to_wire(ex) / error_from_wire(d) give the same
class back for the facade's own errors (CommandRefused, QueryRefused, QueryTimeout, JobFailed), RuntimeError
for anything else (the text names the original class).

Tk-free, standard library only (Python >= 3.8).
"""
import json

from core.ui_port.plain import plain

INT_KEYS = '__int_keys__'

# Limits for what comes in from the network (S3 transport, R53 security SOLL 5). The transport refuses a request
# body larger than MAX_TEXT_BYTES before it reads it; loads() checks it again, and the depth (MAX_DEPTH, also
# against RecursionError). The arguments of a command or query are checked once more by the facade
# (commands.NET_MAX_*: text 4096, 1000 items, depth 8, 64 KiB). Events and answers going out are not limited here.
MAX_TEXT_BYTES = 256 * 1024
MAX_DEPTH = 32


def _encode(value):
    if isinstance(value, dict):
        if any(isinstance(k, int) for k in value):
            return {INT_KEYS: [[k, _encode(v)] for k, v in value.items()]}
        if set(value) == {INT_KEYS}:
            raise TypeError(f"a dict with the single key {INT_KEYS!r} cannot travel")
        return {k: _encode(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_encode(v) for v in value]
    return value


def _decode(value, depth: int = 0):
    if depth > MAX_DEPTH:
        raise ValueError('wire: nested too deep')
    if isinstance(value, dict):
        if set(value) == {INT_KEYS}:
            pairs = value[INT_KEYS]
            if not isinstance(pairs, list):
                raise ValueError(f'wire: {INT_KEYS} must be a list of pairs')
            out = {}
            for pair in pairs:
                if not isinstance(pair, list) or len(pair) != 2 or type(pair[0]) not in (int, str):
                    raise ValueError(f'wire: {INT_KEYS} must be a list of [key, value] pairs (int or str keys)')
                out[pair[0]] = _decode(pair[1], depth + 1)
            return out
        return {k: _decode(v, depth + 1) for k, v in value.items()}
    if isinstance(value, list):
        return [_decode(v, depth + 1) for v in value]
    return value


def _no_constant(name):
    raise ValueError(f'wire: {name} is not JSON')


def dumps(value) -> str:
    """ TypeError for anything that is not plain data (plain() first) """
    return json.dumps(_encode(plain(value)), ensure_ascii=False, allow_nan=False, separators=(',', ':'))


def _check_depth(text: str):
    """ bracket depth outside of strings, before the parser recurses """
    depth, in_str, esc = 0, False, False
    for ch in text:
        if in_str:
            if esc:
                esc = False
            elif ch == '\\':
                esc = True
            elif ch == '"':
                in_str = False
        elif ch == '"':
            in_str = True
        elif ch in '[{':
            depth += 1
            if depth > MAX_DEPTH:
                raise ValueError('wire: nested too deep')
        elif ch in ']}':
            depth -= 1


def loads(text, limit: int = MAX_TEXT_BYTES):
    """ ValueError for anything that is not wire data: too large, too deep, NaN/Infinity, broken int keys.
    limit: the largest text in bytes (fern_gui.md §5.3: a result put together from parts, up to result_max) """
    if isinstance(text, (bytes, bytearray)):
        if len(text) > limit:
            raise ValueError('wire: too large')
        text = text.decode('utf-8')
    if not isinstance(text, str):
        raise ValueError('wire: text expected')
    if len(text.encode('utf-8')) > limit:
        raise ValueError('wire: too large')
    _check_depth(text)
    try:
        value = json.loads(text, parse_constant=_no_constant)
    except RecursionError:
        raise ValueError('wire: nested too deep') from None
    return _decode(value)


def _error_classes() -> dict:
    from core.ui_port.commands import CommandRefused
    from core.ui_port.jobs import JobFailed
    from core.ui_port.queries import QueryRefused, QueryTimeout
    from core.ui_port.net.errors import ERROR_CLASSES          # S3.1 transport (fern_gui.md §7)
    return {c.__name__: c for c in (CommandRefused, QueryRefused, QueryTimeout, JobFailed) + ERROR_CLASSES}


def error_to_wire(ex: BaseException) -> dict:
    return {'error': type(ex).__name__, 'msg': str(ex)}


def error_from_wire(d: dict) -> Exception:
    cls = _error_classes().get(d.get('error'))
    if cls is None:
        return RuntimeError(f"{d.get('error')}: {d.get('msg', '')}")
    return cls(d.get('msg', ''))
