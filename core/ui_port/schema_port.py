"""
S2 (Fern-GUI), system schema (KOORDINATION>CORE-78 o, GUI-2>CORE-5):

    query schema.state()   the inputs of the system schema (core/schema_sources.SchemaSources.collect(): host,
                           ports, conns, router, local, digi, rx_echo, mcast, aprs, bbs, web, converse, ts) as
                           plain data; the window reads it every 2 s while it is visible.
                           security/security_state stay None: those carry the window's sentences (texts in its
                           language, gui/security/model). The same lines without language come with them
                           (KOORDINATION>CORE-96 2), read from DEV-Security's query security.lines:
                           security_lines   [row of core.security.lines.line_rows, no local address]
                           security_system  core.security.lines.system_facts (centre node: state, numbers)
                           The window builds its sentences from them (gui/security/model.line_sentence).
                           A failing security part gives None for both, the rest of the schema stays.

One SchemaSources per core: the digi history, the skip counters of slow sources and the background threads of
the sources that take a core lock (connections, converse) live across calls, as they did in the window.
The parts of other owners are read through their own read-only state functions, unchanged.
Operator (calls of stations and links), local only (S3: Security). Tk-free (Python >= 3.8).
"""
import threading

from core.schema_sources import _safe
from core.ui_port.queries import query

_lock = threading.Lock()


def _sources(core):
    with _lock:
        src = getattr(core, '_ui_schema_sources', None)
        if src is None:
            from cfg.popt_config import POPT_CFG
            from core.schema_sources import SchemaSources
            src = SchemaSources(core, POPT_CFG)
            setattr(core, '_ui_schema_sources', src)
        return src


def _plain(value, depth=0):
    """ collect() is plain apart from tuples and port ids; a part of another owner may bring other objects:
    those as text (never a live object over the facade) """
    if depth > 24:
        return None
    if value is None or type(value) in (bool, int, float, str):
        return value
    if isinstance(value, dict):
        return {(k if type(k) in (str, int) else str(k)): _plain(v, depth + 1) for k, v in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [_plain(v, depth + 1) for v in value]
    return str(value)


def _security_lines(core) -> tuple:
    """ (lines, system) of the query security.lines (same role, local only as well); (None, None) if it fails """
    from core.security.security_ui_port import _lines
    out = _safe(_lines, core)
    if not isinstance(out, dict):
        return None, None
    return out.get('lines'), out.get('system')


@query('schema.state', role='operator', local_only=True, args={})
def _schema_state(core):
    """ the inputs dict of the system schema (gui/schema/model.py) """
    state = _sources(core).collect()
    state['security_lines'], state['security_system'] = _security_lines(core)
    return _plain(state)
