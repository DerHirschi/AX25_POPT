"""
Managed Dire Wolf for a port without GUI (Lücken-Audit R42 H16, KOORDINATION>PLAN-HEADLESS-18 V3).

    python3 PoPT.py --extproc 1                                   # Dire Wolf for KISSTCP port 1, conf by PoPT
    python3 PoPT.py --extproc 1 --dw-adevice plughw:1,0 --dw-ptt serial,/dev/ttyUSB0,RTS --dw-autostart
    python3 PoPT.py --extproc 1 --dw-exe /usr/local/bin/direwolf --dw-conf /home/pi/direwolf.conf
    python3 PoPT.py --dw-list-devices                              # sound cards for --dw-adevice (reads only)

The same instance the port wizard and the port settings make (core/ext_process/direwolf_setup, DEV-Direwolf):
name dw-port<N>, PoPT writes the direwolf.conf (MYCALL and KISSPORT from the port) unless --dw-conf names an own
one. The port is linked to it (parm_ext_instance) and, like in the GUI, bound to 127.0.0.1: Dire Wolf runs on this
computer. Without --dw-exe the program is looked up in PATH, never installed.

The ext_process section is local only (no PRP, no import): this console tool is the way without the GUI. It starts
a program on this computer, so it asks first (terminal) or needs --yes. A console tool: runs instead of PoPT and
exits; stop PoPT first. The change takes effect with the next start. Every change goes into the audit archive
(audit_offline 'ext_process'/'set'). No Tk, stdlib only (Python >= 3.8).

--dw-list-devices (gap K14 of the Pi node audit, R43, KOORDINATION 22.12.): the sound cards for --dw-adevice from
'arecord -l' (and the playback devices from 'aplay -l', R43 DIREWOLF-6) through DEV-Direwolf's
direwolf_conf.list_audio_devices (no shell, timeout). It changes no setting: no audit, and it also runs next to a
running PoPT (PoPT.py calls it before the instance lock; only the log gets a line).
Without arecord the hint depends on the system: alsa-utils on Linux, the device number on Windows and macOS.
"""
import copy
import ipaddress
import logging
import os
import sys

from cfg.constant import CFG_data_path, CFG_MAIN_data_file
from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from core.console_files import check_writable, FileWatch

EXIT_OK = 0
EXIT_ERROR = 2

PORT_TYPE = 'KISSTCP'
LOCAL_HOST = '127.0.0.1'
PTT_HELP = "none | serial,DEVICE[,RTS|DTR] | gpio,PIN | cm108[,DEVICE]"
RESTART_WORDS = {'on': True, 'off': False}


class ExtprocSpecError(ValueError):
    pass


def parse_ptt(spec) -> dict:
    """ '--dw-ptt' value -> gen keys of direwolf_setup.WIZARD_GEN_KEYS. Raises ExtprocSpecError """
    parts = [p.strip() for p in str(spec or 'none').split(',')]
    kind = parts[0].lower()
    if kind == 'none' and len(parts) == 1:
        return dict(ptt_type='none')
    if kind == 'serial' and len(parts) in (2, 3) and parts[1]:
        line = parts[2].upper() if len(parts) == 3 else 'RTS'
        if line not in ('RTS', 'DTR'):
            raise ExtprocSpecError(f"PTT line '{parts[2]}' is not RTS or DTR")
        return dict(ptt_type='serial', ptt_device=parts[1], ptt_line=line)
    if kind == 'gpio' and len(parts) == 2:
        try:
            pin = int(parts[1])
        except ValueError:
            raise ExtprocSpecError(f"GPIO pin '{parts[1]}' is not a number")
        return dict(ptt_type='gpio', ptt_gpio=pin)
    if kind == 'cm108' and len(parts) in (1, 2):
        return dict(ptt_type='cm108', ptt_device=parts[1] if len(parts) == 2 else '')
    raise ExtprocSpecError(f"PTT '{spec}': expected {PTT_HELP}")


def parse_dcd(spec) -> int:
    """ '--dw-dcd' value: PIN or off -> gen.dcd_gpio (-1 = off). Raises ExtprocSpecError """
    text = str(spec).strip().lower()
    if text == 'off':
        return -1
    try:
        pin = int(text)
    except ValueError:
        raise ExtprocSpecError(f"DCD '{spec}': expected a GPIO pin number or off")
    if pin < 0:
        raise ExtprocSpecError(f"DCD '{spec}': expected a GPIO pin number or off")
    return pin


def parse_restart(spec):
    """ '--dw-restart' value on|off -> bool, '' -> None (factory: on). Raises ExtprocSpecError """
    text = str(spec or '').strip().lower()
    if not text:
        return None
    if text not in RESTART_WORDS:
        raise ExtprocSpecError(f"restart '{spec}': expected on or off")
    return RESTART_WORDS[text]


def _gen_options(modem='', ptt_invert=False, dcd='') -> dict:
    """ Lückenprüfung L3: the --dw-* values for the generated conf (only without --dw-conf) """
    gen = {}
    if modem:
        try:
            gen['modem'] = int(str(modem).strip())
        except ValueError:
            raise ExtprocSpecError(f"modem '{modem}' is not a number")
    if ptt_invert:
        gen['ptt_invert'] = True
    if dcd != '' and dcd is not None:
        gen['dcd_gpio'] = parse_dcd(dcd)
    return gen


LIST_NO_ARECORD = "arecord not found: install the package alsa-utils (PoPT installs nothing)"
LIST_NOT_LINUX = ("The list works only on Linux (ALSA, 'arecord -l'); on Windows and macOS give the number of "
                  "the device to --dw-adevice, see the Dire Wolf documentation")


def _device_lines(devices, out):
    width = max(len(value) for value, _label in devices)
    for value, label in devices:
        out(f'  {value:<{width}}  {label}')


def run_list_devices(out=print, lister=None) -> int:
    """ --dw-list-devices: capture devices ('arecord -l', the ADEVICE value) and playback devices ('aplay -l',
        the second value when output goes elsewhere). 0 = listed (also none), 2 = arecord missing or failed;
        aplay missing or failing only gives a note. """
    if lister is None:
        from core.ext_process.direwolf_conf import list_audio_devices as lister
    devices, error = lister(tool='arecord')
    if error == 'not_found':
        out(LIST_NO_ARECORD if sys.platform.startswith('linux') else LIST_NOT_LINUX)
        return EXIT_ERROR
    if error:
        out("Sound cards not listed: 'arecord -l' failed or took too long")
        return EXIT_ERROR
    if not devices:
        out("No sound card for recording found ('arecord -l' lists none)")
        return EXIT_OK
    out('Capture (receive) - value for --dw-adevice:')
    _device_lines(devices, out)
    playback, play_error = lister(tool='aplay')
    if play_error:
        out("note: playback devices not listed ('aplay -l' missing or failed); one card usually does both")
    elif playback:
        out('Playback (transmit) - only needed when it is another card: second value')
        _device_lines(playback, out)
    out(f'Example: python3 PoPT.py --extproc PORT --dw-adevice {devices[0][0]}')
    # never guess a pair (DIREWOLF-7): a Pi lists its headphone card 0 first, the radio card only later; the
    # pair hint only comes when the capture card has no playback device at all, and then with a placeholder
    card = _card(devices[0][0])
    if playback and card is not None and all(_card(value) != card for value, _label in playback):
        out(f"         card {card} has no playback device: give both, --dw-adevice '{devices[0][0]} plughw:X,Y' "
            f"(X,Y from the playback list)")
    return EXIT_OK


def _card(value):
    """ card number of 'plughw:C,D', else None """
    head, _sep, rest = str(value).partition(':')
    card = rest.split(',')[0]
    return card if head == 'plughw' and card.isdigit() else None


def _is_local(host) -> bool:
    host = str(host or '').strip().strip('[]')
    if host.lower() == 'localhost':
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def build(cfg, port_id, exe='', conf='', adevice='', ptt='', autostart=False, which=None, modem='',
          restart='', ptt_invert=False, dcd=''):
    """ -> (instance cfg, new port cfg, notes [str]). Raises ExtprocSpecError with the reason.
        Nothing is stored. which: lookup of the program (tests). """
    from core.ext_process import direwolf as dw
    from core.ext_process import direwolf_conf as dwc
    from core.ext_process import direwolf_setup as ds
    try:
        port_id = int(str(port_id).strip())
    except ValueError:
        raise ExtprocSpecError(f"port '{port_id}' is not a number")
    port_cfgs = cfg.get_port_CFGs()
    if port_id not in port_cfgs:
        known = ', '.join(str(p) for p in sorted(port_cfgs)) or 'none'
        raise ExtprocSpecError(f"port {port_id} does not exist (ports: {known}); add it with "
                               f"--add-port {PORT_TYPE},{LOCAL_HOST},10094 (a free port 1024-49151)")
    port_cfg = copy.deepcopy(port_cfgs[port_id])
    if port_cfg.get('parm_PortTyp') != PORT_TYPE:
        raise ExtprocSpecError(f"port {port_id} is {port_cfg.get('parm_PortTyp')}, Dire Wolf needs a {PORT_TYPE} port")
    notes = []
    host, tcp = (tuple(port_cfg.get('parm_PortParm', ('', 0)) or ('', 0)) + ('', 0))[:2]
    if not _is_local(host):         # like the port settings: PoPT starts Dire Wolf here, so the port talks to here
        port_cfg['parm_PortParm'] = (LOCAL_HOST, tcp)
        notes.append(f"port {port_id}: KISS host {host or '(empty)'} -> {LOCAL_HOST} (Dire Wolf runs on this computer)")
    if exe:
        exe = os.path.abspath(os.path.expanduser(str(exe).strip()))
    else:
        exe = ds.find_direwolf_exe(which) if which is not None else ds.find_direwolf_exe()
        if not exe:
            raise ExtprocSpecError("direwolf not found in PATH: give it with --dw-exe PATH (PoPT installs nothing)")
    restart = parse_restart(restart)
    if conf:
        if adevice or ptt or modem or ptt_invert or (dcd != '' and dcd is not None):
            raise ExtprocSpecError("--dw-adevice/--dw-ptt/--dw-ptt-invert/--dw-modem/--dw-dcd only go without "
                                   "--dw-conf (an own direwolf.conf has them)")
        inst = dw.new_instance_cfg(name=ds.default_name(port_id), exe=exe,
                                   conf=os.path.abspath(os.path.expanduser(str(conf).strip())),
                                   conf_mode=dwc.CONF_MODE_OWN, kiss_port=ds.port_tcp(port_cfg),
                                   autostart=autostart is True, restart=restart is not False)
        errors, warnings, info = dw.check_instance_cfg(inst)
        if not errors and info is not None and info.kiss_port != inst['kiss_port']:
            # PoPT waits for the port's TCP port; Dire Wolf would open another one (or none): never runs
            errors.append(f"KISSPORT of the direwolf.conf is {info.kiss_port if info.kiss_port else 'off'}, "
                          f"port {port_id} uses {inst['kiss_port']}: they must be the same")
            warnings = [w for w in warnings if 'differs from KISSPORT' not in w]
    else:
        gen = parse_ptt(ptt) if ptt else dict(ptt_type='none')
        gen['adevice'] = str(adevice).strip() if adevice else dwc.GEN_DEFAULTS['adevice']
        if not dwc.split_adevice(gen['adevice'])[2]:     # R77: per device letters, digits, : , . _ - =
            raise ExtprocSpecError("--dw-adevice: one device like plughw:1,0 or two 'RX TX' (per device letters, "
                                   "digits, : , . _ - =)")
        extra = _gen_options(modem, ptt_invert, dcd)
        if extra.get('ptt_invert') and gen['ptt_type'] not in ('serial', 'gpio'):
            raise ExtprocSpecError("--dw-ptt-invert only goes with --dw-ptt serial,... or gpio,...")
        gen.update(extra)
        if not ds.port_mycall(port_cfg):
            raise ExtprocSpecError(f"port {port_id} has no station call (MYCALL of the direwolf.conf)")
        inst, errors = ds.new_port_instance(port_cfg, exe, autostart=autostart is True,
                                            restart=restart is not False, **gen)
        warnings = dw.check_instance_cfg(inst)[1] if not errors else []
    if errors:
        raise ExtprocSpecError('; '.join(errors))
    notes += list(warnings)
    if not inst.get('autostart'):
        notes.append(f"without --dw-autostart nothing starts Dire Wolf on its own: port {port_id} stays down until "
                     f"it is started by hand (port settings) or by a sysop remotely")
    port_cfg['parm_ext_instance'] = inst['name']
    port_cfg['parm_kiss_is_on'] = True
    return inst, port_cfg, notes


def describe(inst: dict, port_id: int) -> list:
    """ lines shown before the question """
    from core.ext_process import direwolf_conf as dwc
    lines = [f"Dire Wolf '{inst['name']}' for port {port_id}:",
             f"  program    {inst['exe']}"]
    if inst.get('conf_mode') == dwc.CONF_MODE_POPT:
        gen = inst.get('gen') or {}
        ptt = gen.get('ptt_type', 'none')
        if ptt == 'serial':
            ptt += f" {gen.get('ptt_device', '')} {gen.get('ptt_line', '')}"
        elif ptt == 'gpio':
            ptt += f" {gen.get('ptt_gpio', '')}"
        elif ptt == 'cm108':
            ptt += f" {gen.get('ptt_device', '') or '(auto)'}"
        if gen.get('ptt_type') in ('serial', 'gpio') and gen.get('ptt_invert'):
            ptt += ' inverted'
        lines += [f"  conf       written by PoPT (MYCALL {gen.get('mycall', '')}, KISSPORT {inst.get('kiss_port')})",
                  f"  sound card {gen.get('adevice', '')}",
                  f"  modem      {gen.get('modem', '')} Bd",
                  f"  PTT        {ptt}",
                  f"  DCD        {'GPIO ' + str(gen.get('dcd_gpio')) if gen.get('dcd_gpio', -1) >= 0 else 'off'}"]
    else:
        lines.append(f"  conf       {inst.get('conf', '')} (own file)")
    lines.append(f"  autostart  {'yes (starts with PoPT)' if inst.get('autostart') else 'no (nothing starts it on its own)'}")
    restart = 'yes (after a crash)' if inst.get('restart', True) else 'no (stays off after a crash)'
    lines.append(f"  restart    {restart}")
    return lines


def _ask_yes(ask, out) -> bool:
    try:
        answer = ask("PoPT may start this program on this computer. Store it? [y/N] ")
    except EOFError:
        return False
    return str(answer or '').strip().lower() in ('y', 'yes', 'j', 'ja')


def _console_user() -> str:
    try:
        import getpass
        return getpass.getuser()
    except Exception:       # no user database (container) or no environment: the audit keeps 'console' only
        return ''


def _audit(inst: dict, port_id: int, new: bool) -> bool:
    """ audit line of the change (PoPT not running: audit_offline). Never raises; False = not written.
        program: the full real path (review DEV-Security SOLL A: /tmp/x/direwolf and /usr/bin/direwolf must
        not look the same after an incident; the audit is a local file with mode 0600). """
    try:
        from core.security.audit_file import audit_offline
        return bool(audit_offline('ext_process', 'set', call=_console_user()[:12], by='console', name=inst['name'],
                                  port=port_id, program=os.path.realpath(inst['exe']),
                                  conf_mode=inst.get('conf_mode', ''), autostart=bool(inst.get('autostart')),
                                  restart=bool(inst.get('restart', True)), new=bool(new)))
    except Exception as ex:     # the audit never stops the change; the console tells the user
        log_throttled(logger, logging.WARNING, ('console_extproc', 'audit', type(ex).__name__),
                      f"Console-ExtProc: audit line not written ({type(ex).__name__})")
        return False


def store(cfg, inst: dict, port_id: int, port_cfg: dict, out=print) -> int:
    from core.ext_process import direwolf_setup as ds
    error = check_writable()
    if error:
        out(f"Dire Wolf not set: {error}")
        return EXIT_ERROR
    old_list = copy.deepcopy(cfg.get_ext_process_cfg() or [])
    old_port = copy.deepcopy(cfg.get_port_CFGs()[port_id])
    new = not any(i.get('name') == inst['name'] for i in old_list)
    main_file = CFG_data_path + CFG_MAIN_data_file
    port_file = f'{CFG_data_path}port{port_id}.popt'
    watch = FileWatch([main_file, port_file])
    try:
        ds.store_port_instance(cfg, inst)
    except ds.InstanceRefused as ex:        # R77: nothing stored (logged there)
        out(f"Dire Wolf not set: {ex}")
        return EXIT_ERROR
    if not cfg.set_port_CFG_fm_id(port_id, port_cfg):
        cfg.set_ext_process_cfg(old_list)
        out("Dire Wolf not set: port configuration refused")
        return EXIT_ERROR
    cfg.save_MAIN_CFG_to_file()
    cfg.save_PORT_CFG_to_file()
    if watch.not_written():
        cfg.set_ext_process_cfg(old_list)
        cfg.set_port_CFG_fm_id(port_id, old_port)
        out(f"Dire Wolf not set: {', '.join(watch.not_written())} not written (see log)")
        logger.error("Console-ExtProc: config files not written")
        return EXIT_ERROR
    if not _audit(inst, port_id, new):
        out("Note: the audit line of this change could not be written (see log).")
    out(f"Dire Wolf '{inst['name']}' {'added' if new else 'changed'} for port {port_id}. "
        f"It takes effect with the next start of PoPT.")
    logger.info(f"Console-ExtProc: instance {inst['name']} {'added' if new else 'changed'} (port {port_id})")
    return EXIT_OK


def run_extproc(cfg, port_id, exe='', conf='', adevice='', ptt='', autostart=False, yes=False, out=print,
                stdin=None, ask=input, which=None, modem='', restart='', ptt_invert=False, dcd='') -> int:
    """ entry for PoPT.py --extproc PORT """
    try:
        inst, port_cfg, notes = build(cfg, port_id, exe=exe, conf=conf, adevice=adevice, ptt=ptt,
                                      autostart=autostart, which=which, modem=modem, restart=restart,
                                      ptt_invert=ptt_invert, dcd=dcd)
    except ExtprocSpecError as ex:
        out(f"Dire Wolf not set: {ex}")
        return EXIT_ERROR
    port_id = int(str(port_id).strip())
    for line in describe(inst, port_id):
        out(line)
    for note in notes:
        out(f"Note: {note}")
    if not yes:
        stream = stdin if stdin is not None else sys.stdin
        if not (hasattr(stream, 'isatty') and stream.isatty()):
            out("Dire Wolf not set: no terminal to ask; give --yes to store it without asking")
            return EXIT_ERROR
        if not _ask_yes(ask, out):
            out("Dire Wolf not set (not confirmed)")
            return EXIT_ERROR
    return store(cfg, inst, port_id, port_cfg, out=out)
