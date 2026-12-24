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


def _decode(value):
    if isinstance(value, dict):
        if set(value) == {INT_KEYS}:
            return {k: _decode(v) for k, v in value[INT_KEYS]}
        return {k: _decode(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_decode(v) for v in value]
    return value


def dumps(value) -> str:
    """ TypeError for anything that is not plain data (plain() first) """
    return json.dumps(_encode(plain(value)), ensure_ascii=False, allow_nan=False, separators=(',', ':'))


def loads(text: str):
    return _decode(json.loads(text))


def _error_classes() -> dict:
    from core.ui_port.commands import CommandRefused
    from core.ui_port.jobs import JobFailed
    from core.ui_port.queries import QueryRefused, QueryTimeout
    return {c.__name__: c for c in (CommandRefused, QueryRefused, QueryTimeout, JobFailed)}


def error_to_wire(ex: BaseException) -> dict:
    return {'error': type(ex).__name__, 'msg': str(ex)}


def error_from_wire(d: dict) -> Exception:
    cls = _error_classes().get(d.get('error'))
    if cls is None:
        return RuntimeError(f"{d.get('error')}: {d.get('msg', '')}")
    return cls(d.get('msg', ''))
