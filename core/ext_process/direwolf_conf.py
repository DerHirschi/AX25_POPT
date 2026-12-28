"""
Dire Wolf stage 2 (DEV-Direwolf, user N64): direwolf.conf made by PoPT.

Per instance conf_mode = 'own' (factory value, stage 1: the user's own file,
only read) or 'popt': PoPT writes data/ext_process/<name>/direwolf.conf from
the values in cfg['gen'] (PLAN_STUFE2.md).

Scope: one simple packet port, one channel (multi channel later, F4).
Nothing that sends on its own: no DIGIPEAT, beacons or IGate (PoPT does that),
PTT factory value VOX (no PTT line). MYCALL and KISSPORT come from the PoPT port.

A file is only written if it does not exist or starts with GEN_HEADER: a file
without it (the user's own) is never overwritten. Atomic write, mode 0600.

list_audio_devices() runs 'arecord -l' (no shell, read only, timeout); without
the program the GUI shows a hint and the device stays a text field (F3).

No Tk dependency, stdlib only (Python >= 3.8).
"""
import os
import shutil
import subprocess
import sys  # noqa: F401  (tests patch dwc.sys.platform)
from typing import Optional

from cfg.constant import CFG_data_path
from core.ext_process.direwolf_gen import (  # noqa: F401  (moved there, CONFIG-94; the names stay here)
    CONF_MODE_OWN, CONF_MODE_POPT, CONF_MODES, GEN_HEADER, MODEMS, ARATES, PTT_TYPES, LINUX_ONLY_PTT,
    SERIAL_LINES, FX25_VALUES, IL2P_VALUES, DW_TCP_PORT_MIN, DW_TCP_PORT_MAX, TIMING_KEYS, PORT_KISS_KEYS,
    PORT_KISS_DUPLEX, GEN_DEFAULTS, ADEVICE_RE, DEVICE_RE, CALL_RE, SERIAL_RE, HIDRAW_RE, ARECORD_RE,
    new_gen, _is_int, normalize_gen, ptt_types, check_gen, build_conf, conf_channels, conf_digest,
    port_kiss_values, with_port_kiss, parse_arecord, split_adevice, adevice_value)

GEN_DIR = 'ext_process'
GEN_FILE = 'direwolf.conf'

def gen_conf_path(name: str, data_path: Optional[str] = None) -> str:
    """ Absolute path of the generated conf of instance <name> (name already checked) """
    base = data_path if data_path is not None else CFG_data_path
    return os.path.abspath(os.path.join(base, GEN_DIR, name, GEN_FILE))


def is_generated_file(path: str) -> bool:
    try:
        with open(path, 'r', encoding='utf-8', errors='replace') as f:
            return f.readline().rstrip('\r\n') == GEN_HEADER
    except OSError:
        return False


def write_conf(path: str, text: str) -> str:
    """ Write the generated conf. '' = ok (or unchanged), else the error text.
        A file without GEN_HEADER is never overwritten. """
    if os.path.lexists(path):
        if os.path.islink(path) or not os.path.isfile(path):
            return f"{GEN_FILE}: not a plain file - not overwritten"
        if not is_generated_file(path):
            return f"{GEN_FILE}: file exists and was not made by PoPT - not overwritten"
        try:
            with open(path, 'r', encoding='utf-8') as f:
                if f.read() == text:
                    return ''
        except (OSError, UnicodeDecodeError):
            pass
    tmp = path + '.tmp'
    created = False
    try:
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        if os.path.lexists(tmp):        # leftover of a crash, or a planted link: remove the entry itself
            os.remove(tmp)
        # R22b NIT: never follow a link, never reuse an existing file
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0), 0o600)
        created = True
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            f.write(text)
        os.replace(tmp, path)
    except OSError as ex:
        if created:
            try:
                os.remove(tmp)
            except OSError:
                pass
        return f"{GEN_FILE}: not written: {ex.strerror or ex}"
    return ''


AUDIO_LIST_TOOLS = ('arecord', 'aplay')     # capture devices (ADEVICE, first value) / playback (second value)


def list_audio_devices(run=subprocess.run, which=shutil.which, timeout: float = 3.0, tool: str = 'arecord'):
    """ (devices, error): error '' ok, 'not_found' without the tool, 'failed' on any other problem.
        tool 'arecord' lists capture devices, 'aplay' playback devices (an ADEVICE with two values has the
        output second); both print the same 'card N: ... device M:' lines. Blocks up to timeout: call from a
        worker thread. """
    if tool not in AUDIO_LIST_TOOLS:
        raise ValueError(f"list_audio_devices: tool must be one of {AUDIO_LIST_TOOLS}")
    exe = which(tool)
    if not exe:
        return [], 'not_found'
    try:
        res = run([exe, '-l'], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                  timeout=timeout, check=False)
    except (OSError, subprocess.SubprocessError, ValueError):
        return [], 'failed'
    out = res.stdout or b''
    if isinstance(out, bytes):
        out = out.decode('utf-8', errors='replace')
    return parse_arecord(out), ''
