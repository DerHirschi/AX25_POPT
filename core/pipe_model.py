"""
Pure rules of the pipe settings (R61): the config key, the kind, the checks and warnings of one pipe config and
the problems of a pipe.save / pipe.attach error. core/pipe_manager.py (PipeManager.validate/warnings, cfg_key,
kind_of) and core/pipe_ui_port.py (problems_of, PROBLEMS_PREFIX) keep the names; the settings page
(gui/settings/guiPipeToolSettings.py) imports this module without the pipe service. Pure at import
(tests/test_import_allowed_pure.py), Tk-free, Python >= 3.8.
"""
import json

from cfg.pipe_cfg import BACKENDS        # one source with the schema (S8)
from core.pipe.runtime import loopback_client

MAX_PORT_ID = 9         # cfg.constant.MAX_PORTS - 1 (read at run time where possible)
PROBLEMS_PREFIX = 'pipe problems: '


def cfg_key(cfg: dict) -> str:
    """ '<port>-<own call>' as in pipe_cfgs; '' without a call """
    call = str((cfg or {}).get('pipe_parm_own_call', '') or '')
    if not call:
        return ''
    try:
        port = int((cfg or {}).get('pipe_parm_port', -1))
    except (TypeError, ValueError):
        port = -1
    return f'{port}-{call}'


def kind_of(cfg: dict) -> str:
    """ 'proto' = a connection to this call gets the pipe; 'ui' = permanent UI pipe; 'temp' = UI pipe not stored """
    if (cfg or {}).get('pipe_parm_Proto', False):
        return 'proto'
    return 'ui' if (cfg or {}).get('pipe_parm_permanent', False) else 'temp'


def _max_port_id() -> int:
    try:
        from cfg.constant import MAX_PORTS
        return int(MAX_PORTS) - 1
    except (ImportError, TypeError, ValueError):
        return MAX_PORT_ID


def validate(cfg: dict) -> list:
    """ [(field, str_key, args)], empty = valid. str_key: text keys for the GUI (DEV-GUI adds them, P6).
        P4/P5 (schema, path rule) add their rules here later """
    from fnc.ax25_fnc import validate_ax25Call
    from fnc.socket_fnc import check_ip_add_format
    errs = []
    cfg = cfg if isinstance(cfg, dict) else {}
    call = str(cfg.get('pipe_parm_own_call', '') or '')
    if not call or not validate_ax25Call(call):
        errs.append(('pipe_parm_own_call', 'pipe_err_call', (call,)))
    address = str(cfg.get('pipe_parm_address_str', '') or '').split()
    if not cfg.get('pipe_parm_Proto', False):
        if not address or not validate_ax25Call(address[0]):
            errs.append(('pipe_parm_address_str', 'pipe_err_dest', (address[0] if address else '',)))
        for via in address[1:]:
            if not validate_ax25Call(via):
                errs.append(('pipe_parm_address_str', 'pipe_err_via', (via,)))
    try:
        port = int(cfg.get('pipe_parm_port', -1))
    except (TypeError, ValueError):
        port = None
    if port is None or port < -1 or port > _max_port_id():
        errs.append(('pipe_parm_port', 'pipe_err_port', (cfg.get('pipe_parm_port'),)))
    backend = cfg.get('pipe_parm_backend', 'file')
    if backend not in BACKENDS:
        errs.append(('pipe_parm_backend', 'pipe_err_backend', (backend,)))
    elif backend == 'file':
        if not (cfg.get('pipe_parm_pipe_tx') or cfg.get('pipe_parm_pipe_rx')):
            errs.append(('pipe_parm_pipe_tx', 'pipe_err_file', ()))
    else:
        addr = cfg.get('pipe_be_address')
        host, num = '', 0
        try:
            host, num = str(addr[0] or ''), int(addr[1])
        except (TypeError, ValueError, IndexError):
            pass                                    # unreadable address: host '' / port 0 -> error below
        if backend == 'serial':
            if not host or num <= 0:
                errs.append(('pipe_be_address', 'pipe_err_serial', ()))
        elif backend == 'tcp-server' and addr is None:
            pass                                    # no address: the code uses 127.0.0.1 (PIPE_TCP_DEFAULT_ADDR)
        elif not host or not 0 < num < 65536 or (backend == 'tcp-server' and not check_ip_add_format(host)):
            errs.append(('pipe_be_address', 'pipe_err_addr', ()))
    if call and validate_ax25Call(call):
        errs += path_errors(cfg)            # CORE-264: every backend (a path beside tcp/serial too)
    from cfg.pipe_cfg import limit_problems
    errs += [(field, 'pipe_err_value', (field,)) for field, _reason in limit_problems(cfg)]   # E13.102
    return errs


def path_errors(cfg: dict) -> list:
    """ CORE-264 (E13.88): [(field, 'pipe_err_path', ('TX'|'RX',))] - the path rule of core/pipe/paths (a new path
        outside data/pipe/<port>-<call>/ is refused, symlinks resolved; only a path stored before the start stays) """
    from core.pipe.paths import check_cfg
    return [(field, 'pipe_err_path', ('TX' if field.endswith('_tx') else 'RX',))
            for field, _reason in check_cfg(cfg, cfg_key(cfg))]


def warnings(cfg: dict) -> list:
    """ [(field, str_key, args)]: allowed, but the GUI shows it loudly (SECURITY>CORE-3 SOLL-4) """
    cfg = cfg if isinstance(cfg, dict) else {}
    out = []
    if loopback_client(cfg):
        out.append(('pipe_be_address', 'pipe_warn_loopback', ()))
    return out


def problems_of(error):
    """ the job_done error text of pipe.save / pipe.attach -> [(field, str_key, args)]; None for another text """
    if not isinstance(error, str) or not error.startswith(PROBLEMS_PREFIX):
        return None
    try:
        return [(f, k, tuple(a)) for f, k, a in json.loads(error[len(PROBLEMS_PREFIX):])]
    except (ValueError, TypeError):
        return None
