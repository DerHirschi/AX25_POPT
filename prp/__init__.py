"""
PoPT Remote Protocol (PRP). The package itself loads no PRP runtime (R61, PEP 562): a submodule such as
prp.prp_const, prp.prp_ui.ui_const or prp_admin_modules.run_cmd_const can be imported without prp_remote and
everything it pulls in (admin modules, state manager, file transfer ...). The names of before stay:

    PRPremote        loaded on first access ('from prp import PRPremote' in ax25Connection: at the same point
                     of the start as before, when that module is imported)
    init_prpAX25L3   a function as before; it loads PRPremote when it is called

The import of prp_remote below is a plain import statement in a function: PyInstaller still finds it.
"""
from fnc.ax25_fnc import reverse_uid

_LAZY = ('PRPremote',)


def __getattr__(name):
    if name == 'PRPremote':
        from prp.prp_remote import PRPremote
        return PRPremote
    raise AttributeError(f"module 'prp' has no attribute {name!r}")


def __dir__():
    return sorted(set(globals()) | set(_LAZY))


def init_prpAX25L3(port_handler, connection):
    from prp.prp_remote import PRPremote
    # == Port Handler

    # == Connection
    if connection.is_incoming_conn:
        uid = str(reverse_uid(connection.uid))
        remote_uid = str(connection.uid)
    else:
        uid = str(connection.uid)
        remote_uid = str(reverse_uid(connection.uid))

    to_call_str = str(connection.to_call_str)

    prp_config = dict(
        uid=uid,
        remote_uid=remote_uid,
        to_call_str=to_call_str,
        conn_typ='ax25_l3'
    )
    try:
        return PRPremote(port_handler, prp_config, connection)
    except KeyError:
        return None
