"""
S2 facade of the pipe tool (core/ui_port/REGISTRIEREN.md; Fern-GUI S2, CONFIG>KOORDINATION-140 I 18-21).

    query   pipe.cfgs()            -> {key: cfg}: the stored pipes (PipeManager.list_cfgs; tuples as lists)
    query   pipe.of(ch_id)         -> {ch_id, my_call, port_id, pipe}: the connection of a channel for a new pipe on
                                      it (pipe: one is attached); None without a connection
    command pipe.remove(key)       config away and the running pipe(s) of the key closed
    command pipe.detach(ch_id)     the pipe of a connection away, the link stays and gets its CLI back
    command pipe.save(cfg, old_key)   PipeManager.save: checked, stored, a UI pipe (re)started (admin, slow)
    command pipe.attach(ch_id, cfg)   a pipe on the connection of a channel (conn.set_pipe; operator, slow)

Problems of pipe.save / pipe.attach come in job_done.error as PROBLEMS_PREFIX + JSON [[field, str_key, [args]]]
- the window turns them back with problems_of(error) and shows them in its language as before (pipe_problem_text).
The new key of a saved pipe is core.pipe_manager.cfg_key(cfg), the warnings PipeManager.warnings(cfg): both are
pure functions of the config the window has itself (KOORDINATION>GUI-2-57).

The own calls of a port (the call field of a pipe) come from the query port_calls(port_id) of the core (CORE>GUI-2-6:
one name for one thing). admin: a pipe config holds addresses and local file paths. Local only until DEV-Security
(S3). The logic stays in core/pipe_manager.py (DEV-Core), this module only calls it. Tk-free (Python >= 3.8).
"""
import json

from core.ui_port.commands import command
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import query

MAX_KEY = 64
PROBLEMS_PREFIX = 'pipe problems: '
TUPLE_KEYS = ('pipe_be_address', 'pipe_parm_cmd_pf')     # tuples in the stored config, lists over the wire


def problems_text(problems) -> str:
    """ [(field, str_key, args)] -> the job_done error text """
    return PROBLEMS_PREFIX + json.dumps([[str(f), str(k), [a if isinstance(a, (int, float)) else str(a)
                                                          for a in (args or ())]] for f, k, args in problems])


def problems_of(error):
    """ the job_done error text of pipe.save / pipe.attach -> [(field, str_key, args)]; None for another text """
    if not isinstance(error, str) or not error.startswith(PROBLEMS_PREFIX):
        return None
    try:
        return [(f, k, tuple(a)) for f, k, a in json.loads(error[len(PROBLEMS_PREFIX):])]
    except (ValueError, TypeError):
        return None


def _cfg_in(cfg: dict) -> dict:
    """ the config from the wire as the pipe manager stores it (tuples) """
    cfg = dict(cfg)
    for key in TUPLE_KEYS:
        if isinstance(cfg.get(key), list):
            cfg[key] = tuple(cfg[key])
    return cfg


def _manager(core):
    manager = getattr(core, 'pipe_manager', None)
    if manager is None:
        raise JobFailed('no pipe manager in this core')
    return manager


def _lists(value):
    if isinstance(value, dict):
        return {str(k): _lists(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_lists(v) for v in value]
    return value


@query('pipe.cfgs', role='admin', local_only=True)
def _cfgs(core):
    """ the stored pipe configs {key: cfg} (copies; pipe_be_address and pipe_parm_cmd_pf as lists) """
    manager = getattr(core, 'pipe_manager', None)
    return _lists(manager.list_cfgs()) if manager is not None else {}


@query('pipe.of', role='admin', local_only=True, args={'ch_id': int})
def _of(core, ch_id):
    """ the connection of a channel as the pipe window takes it (KOORDINATION>GUI-2-64): own call and port for the
    locked fields of a pipe on it; None without a connection """
    from core.ui_port.queries import _conn_port_id
    conn = core.get_all_connections().get(ch_id)
    if conn is None:
        return None
    return {'ch_id': int(ch_id), 'my_call': str(getattr(conn, 'my_call_str', '') or ''),
            'port_id': _conn_port_id(conn), 'pipe': getattr(conn, 'pipe', None) is not None}


@command('pipe.remove', role='admin', local_only=True, args={'key': str}, key='key')
def _remove(core, key):
    """ a stored pipe away: its config and the running pipe(s) of the key; JobFailed for an unknown key """
    if not key or len(key) > MAX_KEY:
        raise ValueError('key: 1-64 characters')
    if not _manager(core).remove(key):
        raise JobFailed(f'{key}: no such pipe')


@command('pipe.detach', role='admin', local_only=True, args={'ch_id': int})
def _detach(core, ch_id):
    """ the pipe of the connection on a channel away; the link stays and gets its CLI back """
    conn = core.get_all_connections().get(ch_id)
    if conn is None:
        raise JobFailed(f'channel {ch_id}: no connection')
    if not _manager(core).detach_from_conn(conn):
        raise JobFailed(f'channel {ch_id}: no pipe')


@command('pipe.save', role='admin', slow=True, local_only=True, args={'cfg': dict, 'old_key': (str, '')},
         key='old_key')
def _save(core, cfg, old_key):
    """ a pipe config through PipeManager.save: checked, stored, a UI pipe (re)started (a failed start keeps the old
    one); problems as JobFailed (problems_text) """
    if len(old_key) > MAX_KEY:
        raise ValueError('old_key: at most 64 characters')
    _key, problems = _manager(core).save(_cfg_in(cfg), old_key=old_key)
    if problems:
        raise JobFailed(problems_text(problems))


@command('pipe.attach', role='admin', slow=True, local_only=True, args={'ch_id': int, 'cfg': dict})
def _attach(core, ch_id, cfg):
    """ a pipe on the connection of a channel (the link keeps its connection, the pipe takes the CLI's place);
    problems of the config or a start that failed as JobFailed (problems_text) """
    conn = core.get_all_connections().get(ch_id)
    if conn is None:
        raise JobFailed(f'channel {ch_id}: no connection')
    cfg = _cfg_in(cfg)
    problems = _manager(core).validate(cfg)
    if problems:
        raise JobFailed(problems_text(problems))
    if not conn.set_pipe(pipe_cfg=cfg):
        raise JobFailed(problems_text([('pipe_parm_backend', 'pipe_err_start', ('',))]))
