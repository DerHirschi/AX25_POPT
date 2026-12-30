import os
import threading

from cli.StringVARS import replace_StringVARS
from cfg.constant import CFG_data_path
from fnc.ansi_strip import strip_ansi_bytes
from fnc.file_fnc import get_str_fm_file
from cfg.logger_config import logger
from fnc.str_fnc import zeilenumbruch_lines

# R18 P4-M1 (decision KOORDINATION>PRP-27): a 'File' beacon sends the file over the air, unencrypted, to
# everyone. It reads only from data/beacon/; text_filename is relative to it. '..', and paths that lead out
# (also through a symlink) are refused. Older local configs: a path into the data folder (absolute, or
# relative to the program folder like 'data/bake.txt') is still read, with one warning per start - except
# the names FILE_DOWNLOAD never hands out (user DB, configs, keys ...). Anything else is refused.
BEACON_DIR = os.path.join(CFG_data_path, 'beacon')
_warned = set()
_warn_lock = threading.Lock()


def _inside(path: str, folder: str) -> bool:
    try:
        return os.path.commonpath([path, folder]) == folder
    except ValueError:                  # other drive (Windows)
        return False


def _denied(path: str, data: str) -> bool:
    try:
        from prp.prp_admin.prp_admin_modules.prpAdminMod_files import is_denied
    except ImportError:
        return True
    return is_denied(os.path.relpath(path, data))


def resolve_beacon_file(name):
    """ text_filename -> (path to read or None, problem text or None). A path is returned with a problem
    text only for an older config that is still read (warn). """
    name = str(name or '').strip()
    if not name:
        return None, None
    base = os.path.realpath(BEACON_DIR)
    data = os.path.realpath(CFG_data_path)
    if '..' in name.replace('\\', '/').split('/'):
        return None, "'..' is not allowed"
    if not os.path.isabs(name):
        path = os.path.realpath(os.path.join(base, name))
        if _inside(path, base) and os.path.isfile(path):
            return path, None
        legacy = os.path.realpath(name)              # older config: relative to the program folder
        if _inside(legacy, data) and os.path.isfile(legacy) and not _denied(legacy, data):
            return legacy, f'old path outside {BEACON_DIR}, please move the file there'
        if not _inside(path, base):
            return None, f'leads out of {BEACON_DIR}'
        return path, None                            # inside, not there (yet): empty beacon
    path = os.path.realpath(name)
    if _inside(path, base):
        return path, None
    if _inside(path, data) and not _denied(path, data):
        return path, f'old path outside {BEACON_DIR}, please move the file there'
    return None, f'outside {BEACON_DIR}'


def beacon_file_name(path):
    """ L6: a file the beacon may send -> (name to store, None): relative to BEACON_DIR when inside it;
    else (None, problem text). Used when the file is chosen and in checks (beacon_api, planner gate). """
    resolved, problem = resolve_beacon_file(path)
    if resolved is None:
        return None, problem or f'outside {BEACON_DIR}'
    base = os.path.realpath(BEACON_DIR)
    if _inside(resolved, base):
        return os.path.relpath(resolved, base), None
    return str(path), problem                       # older path inside data/: still read, with a warning


def variant_filename(name: str, variant: str) -> str:
    """ P52-5: 'bake.txt' -> 'bake.<variant>.txt', 'bake' -> 'bake.<variant>' (same folder) """
    folder, base = os.path.split(str(name or ''))
    stem, ext = os.path.splitext(base)
    return os.path.join(folder, f'{stem}.{variant}{ext}') if stem else ''


def _state_variant(call) -> str:
    try:
        from cli.station_texts import get_active_variant
        return get_active_variant(call) or ''
    except Exception as ex:             # the beacon must still go out
        logger.error(f"Beacon: text variant of {call}: {ex!r}")
        return ''


def _warn_once(name, text, error):
    with _warn_lock:
        if (name, text) in _warned:
            return
        _warned.add((name, text))
    msg = f"Beacon file '{name}': {text}{' - not sent' if error else ''}"
    if error:
        logger.error(msg)
    else:
        logger.warning(msg)


def via_list(vias) -> list:
    """ B1: the digis of a beacon without empty entries. Saved beacons from before the fix can hold '' (via
    field split at every blank); one empty digi made the frame unsendable and the beacon stayed off silently. """
    return [str(v).strip() for v in (vias or []) if str(v).strip()]


class BeaconTask:
    _wrap = False       # E13.11 default (set per kind in __init__); a task built without __init__ wraps nothing

    def __init__(self, porthandler, beacon_conf: dict):
        """
        :param beacon_conf:

         'task_typ': 'BEACON',
        'port_id': 0,
        'is_enabled': True,
        'typ': 'Text',      # "Text", "File", "MH"
        'own_call': 'NOCALL',
        'dest_call': 'BEACON',
        'via_calls': [],
        # 'axip_add': ('', 0),
        'text': 'TEST',
        'text_filename': '',
        'cmd_poll': (False, False),
        'pid': 0xF0,
        'scheduler_cfg': dict(getNew_schedule_config()),
        """
        self._conf = beacon_conf
        self._port_handler = porthandler
        self._text = ''
        self._wrap = False          # E13.11: Text/File are wrapped at 79 after the variables, not before
        if self._conf.get('typ', '') == 'File':
            try:
                os.makedirs(BEACON_DIR, exist_ok=True)
            except OSError as ex:
                logger.error(f"Beacon: cannot create {BEACON_DIR}: {ex}")

    def _send_UI(self):
        """
        ui_conf = {

            'max_conn': 0,
            'port_id': 0,
            'own_call': 'MDBLA1',
            'dest_call': 'MDBLA2',
            'via_calls': ['MDBLA5', 'MDBLA8'],
            'text': b'TEST',
            'cmd_poll': (False, False),
            'pid': 0xF0
        }
        """
        if not self._text:
            # print('Beacon: kein Text gesetzt!')
            logger.warning('Beacon: kein Text gesetzt!')
            return False
        self._text = replace_StringVARS(self._text,
                                        port=self._port_handler.port_manager.get_port_by_id(self._conf.get('port_id', 0)),
                                        )
        if self._wrap:
            # E13.11: the wrap before the variables cut their names ('$<CR>foo') and missed long values
            lines = self._text.replace('\r\n', '\n').replace('\r', '\n')
            self._text = zeilenumbruch_lines(lines).replace('\n', '\r')
        add_str = self._conf.get('dest_call', '')
        vias = ' '.join(via_list(self._conf.get('via_calls')))
        if vias:
            add_str += ' ' + vias
        ui_frame_cfg = {
            'port_id': self._conf.get('port_id', 0),
            'own_call': self._conf.get('own_call', 'NOCALL'),
            'add_str': add_str,
            # R82 (cli_station_ident_login.md 2.5): a beacon goes to all, no peer shows ANSI for sure
            'text': strip_ansi_bytes(self._text.encode('UTF-8', 'ignore'), utf8=True)[:256],
            'cmd_poll': self._conf.get('cmd_poll', (False, False)),
            'pid': self._conf.get('pid', 0xF0)
        }
        return self._port_handler.api.send_UI(ui_frame_cfg) is not False

    def send_it(self):
        """ False: nothing was queued (no text, the port refused the frame); the rule core then does not count
        the send for its send brake (bug hunt R42, port refuses frames). Other callers may ignore it. """
        beacon_fnc = {
            "Text": self._set_text,
            "File": self._set_text_fm_file,
            "MH": self._set_text_fm_mh,
        }.get(self._conf.get('typ', ''), None)
        if callable(beacon_fnc):
            beacon_fnc()
            return self._send_UI()
        return False

    def _set_text(self):
        self._text = self._conf.get('text', '')
        self._wrap = True
        # self._text = text.encode('UTF-8', 'ignore')

    def _set_text_fm_file(self):
        file_n = self._conf.get('text_filename', '')
        if not file_n:
            self._text = ''
            return
        variant = _state_variant(self._conf.get('own_call', ''))
        if variant:                     # P52-5: state variant of the station (DX mode): bake.<variant>.txt
            v_path, v_problem = resolve_beacon_file(variant_filename(file_n, variant))
            if v_path is not None and not v_problem and os.path.isfile(v_path):
                file_n = variant_filename(file_n, variant)
        path, problem = resolve_beacon_file(file_n)
        if problem:
            _warn_once(file_n, problem, path is None)
        if path is None:
            self._text = ''
            return
        text = get_str_fm_file(path)
        if text:
            self._text = text
            self._wrap = True
            return
        self._text = ''

    def _set_text_fm_mh(self):
        self._wrap = False          # the MH list has its own lines
        mh = self._port_handler.get_MH
        if not mh:
            self._text = ''
            return
        self._text = mh.mh_out_beacon(max_ent=12)
