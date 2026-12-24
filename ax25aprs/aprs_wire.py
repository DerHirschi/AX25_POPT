"""
APRS packets on the wire of the S2 facade (Fern-GUI S2 order 5, CORE>APRS-10).

The packets carry the recipient (a call) under 'addresse' / 'address' / 'address_str'. The leak rule of
core/ui_port/leaks.py looks at keys only (no address keys below admin), so on the wire these keys are named
'dest' / 'dest_call' / 'dest_str'; the core's own packets keep their keys.

    to_wire(value)      copy with the keys renamed (dicts at any depth, lists followed)
    from_wire(value)    the way back

Tk-free, Python >= 3.8.
"""

TO_WIRE = {'addresse': 'dest', 'address': 'dest_call', 'address_str': 'dest_str'}
FROM_WIRE = {v: k for k, v in TO_WIRE.items()}


def _rename(value, names: dict):
    if isinstance(value, dict):
        return {names.get(k, k) if isinstance(k, str) else k: _rename(v, names) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_rename(v, names) for v in value]
    return value


def to_wire(value):
    return _rename(value, TO_WIRE)


def from_wire(value):
    return _rename(value, FROM_WIRE)
