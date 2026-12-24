"""
S2 facade of the converse (core/ui_port/REGISTRIEREN.md; Fern-GUI S2, CONFIG>KOORDINATION-140 D 9/10): the
converse settings page reads the state of the running LocalConverse and has the saved converse config taken over.

    query   converse.state()   -> None (no converse) | {l4_available, links, tcp_server, host, conditions}
    command converse.reload()  LocalConverse.reload_cfg(): takes over POPT_CFG['converse'] (dials, closes, renames);
                               in the core tasker: it does not wait (CORE>GUI-2-6 4) - bind/listen of the TCP server
                               are immediate, name lookups and dialing run in their own threads, closing goes to
                               the network thread

admin: the partner rows carry host, address and TCP port. Local only until DEV-Security releases it (S3).
Tk-free (Python >= 3.8).
"""
from core.ui_port.commands import command
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import query


def _conv(core):
    get = getattr(core, 'get_loConverse', None)
    return get() if callable(get) else None


def _lists(value):
    """ tuples (conditions: params, view) as lists - what arrives over the JSON wire anyway """
    if isinstance(value, dict):
        return {k: _lists(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_lists(v) for v in value]
    return value


def _read(fnc, default):
    """ one part of the state; a part the converse cannot say (old converse, broken row) is its default """
    if not callable(fnc):
        return default
    try:
        value = fnc()
    except Exception:       # noqa: diagnosis view, the page shows the default as before (GUI read it the same way)
        return default
    return value if isinstance(value, type(default)) else default


@query('converse.state', role='admin', local_only=True)
def _state(core):
    """ the converse state for its settings page: NET/ROM service there (l4_available), the configured partners
    (links: LocalConverse.link_rows), the TCP server (tcp_server: on, bind, port, error), the host status (host)
    and the current host link problems (conditions); None without a running converse """
    conv = _conv(core)
    if conv is None:
        return None
    return _lists({'l4_available': _read(getattr(conv, 'l4_available', None), True),
                   'links': _read(getattr(conv, 'link_rows', None), []),
                   'tcp_server': _read(getattr(conv, 'tcp_server_state', None), {}),
                   'host': _read(getattr(conv, 'host_status', None), {}),
                   'conditions': _read(getattr(conv, 'conditions', None), [])})


@command('converse.reload', role='admin', local_only=True, key='')
def _reload(core):
    """ the running converse takes over the saved converse config (LocalConverse.reload_cfg) """
    conv = _conv(core)
    if conv is None:
        raise JobFailed('no converse running')
    conv.reload_cfg()
