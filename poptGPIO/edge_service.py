"""
Channel busy from a GPIO input per port (P99 B step 2, plan DEV-Direwolf/planung/P99_GPIO_PLAN.md section 4).
The port setting parm_dcd_source chooses where port.channel_busy_s() (DEV-TNC) takes its answer from:

    'dw_lines'  Dire Wolf's 'DCD n = 0/1' lines (TxConfirm.channel_busy, today; the factory value)
    'gpio'      the DCD / squelch line of the radio on a GPIO input (this module, poptGPIO/gpio_edges.py)
    'off'       never busy

Keys of a port (missing keys: the factory value): parm_dcd_gpio_pin (BCM number, -1 = none),
parm_dcd_gpio_active_low (True: optocoupler with pull-up), parm_dcd_gpio_debounce_ms (20), parm_dcd_gpio_hold_ms
(100). Rule 7 of the link (parm_T1_hold_dcd) stays as it is: it only asks channel_busy_s().

A pin is refused when it is a bus pin of the 40-pin header, a pin of the automation (PoPT GPIO tool gpio_cfg and
the pins its rules name), the PTT or DCD GPIO of a managed Dire Wolf (it drives them), the pin of another port, or
when the kernel refuses it (EBUSY: another program holds it). The port then falls back to 'dw_lines' (dcd_source()
answers so, WARNING line, a hint of the setup check 'gpio_dcd'); the automation is never touched. The other way:
the automation pin setup refuses the DCD pin of a port (dcd_users: GUI pin setup, gpio.init_pin, init_pin), and a
GPIO reinit that still names one (an older config) gets the line - the DCD input gives it up first (yield_pins)
and its port falls back the same way. Neither side takes over a line the kernel gives someone else (EBUSY).
One helper for every owner (no second list): a line is (chip, offset) - line_key. 26, '26', 'GPIO26', 'BCM 26',
'pin_26' are offset 26 of the SoC chip (the chip PoPT's GPIO tool and these inputs use); 'gpiochip0/26',
'gpiochip0 26', '/dev/gpiochip0:26' or 'pinctrl-bcm2711/26' name the chip too, by name, device path or label, and
count as the same line when they are the same chip on this computer (list_chips: real path, name, label).
Input only, nothing is written (gpio_edges). Tk-free, Python >= 3.8.

R79 S2 (KOORDINATION>DIREWOLF-34, SECURITY>DIREWOLF-33): the radio's PTT line on a GPIO input as the source of the
TX confirmation (parm_tx_confirm 'gpio', poptGPIO/ptt_confirm.py). Keys parm_ptt_gpio_pin (-1 = none),
parm_ptt_gpio_active_low (True), parm_ptt_gpio_debounce_ms (5, 0..1000; hold 0). The same pin checks as a DCD input,
also against the DCD pin of the same port ('port <n> PTT' names a PTT input). A refused, given up or flooded PTT
input: the port runs without TX confirmation ('off', today's behaviour), WARNING and a hint of the setup check.
A line with more than gpio_edges.FLOOD_PER_S level changes per second for FLOOD_S s is dropped (DCD: 'dw_lines').
"""
import re
import threading
from collections.abc import Mapping, Sequence
from typing import Callable, Dict, Iterable, List, Optional, Tuple

from cfg.logger_config import logger
from poptGPIO.gpio_backend import LOG_TAG
from poptGPIO.pin_check import BUS_PINS

DCD_SOURCES = ('dw_lines', 'gpio', 'off')
DCD_SOURCE_DEFAULT = 'dw_lines'
BUSY_MAX_S = 120.0          # = tx_confirm.MAX_HOLD_S: a carrier longer than this is not trusted (stuck line)
PIN_MAX = 511

_service = None
_reload_lock = threading.Lock()      # a port restart reloads its inputs one at a time (port_manager threads)
_fallback: Dict[int, dict] = {}      # port id -> {'pin', 'why'}: configured 'gpio', running on 'dw_lines'
_ptt_fallback: Dict[int, dict] = {}  # port id -> {'pin', 'why'}: TX confirmation 'gpio', running without it
PTT = 'ptt'                          # key (port id, PTT) of a PTT input in the pin maps; label 'port <n> PTT'
PTT_DEBOUNCE_MS = 5
_PIN_TEXT = re.compile(r'^(?:pin|gpio|bcm)?[\s_]*(\d{1,3})\Z', re.IGNORECASE)


SOC = 'soc'
_CHIP_OFFSET = re.compile(r'^(\S+?)[\s:/]+(\d{1,3})\Z')
_chips_cache = None


def list_chips(pattern=None, opener=None, ioctl=None, closer=None) -> List[dict]:
    """ [{path, real, name, label, soc}] of the GPIO chips of this computer (read only, chip info only), cached;
        [] without any (not Linux, no access). soc: the chip PoPT's GPIO uses (gpio_ioctl.find_soc_chip) """
    global _chips_cache
    inject = any(x is not None for x in (pattern, opener, ioctl, closer))
    if _chips_cache is not None and not inject:
        return _chips_cache
    out = []
    try:
        import glob
        import os
        from poptGPIO import gpio_ioctl as gi
        opener, closer = opener or gi._open, closer or os.close
        if ioctl is None:
            import fcntl
            ioctl = fcntl.ioctl
        soc = gi.find_soc_chip(pattern or gi.DEV_GLOB, opener, ioctl, closer)
        soc_real = os.path.realpath(soc[0]) if soc else None
        seen = set()
        for path in sorted(glob.glob(pattern or gi.DEV_GLOB)):
            real = os.path.realpath(path)
            if real in seen:
                continue
            seen.add(real)
            try:
                fd = opener(path)
            except OSError:
                continue
            try:
                buf = bytearray(gi.SIZE_CHIPINFO)
                ioctl(fd, gi.GPIO_GET_CHIPINFO_IOCTL, buf, True)
                name, label, _n = gi.unpack_chipinfo(buf)
            except OSError:
                continue
            finally:
                closer(fd)
            out.append(dict(path=path, real=real, name=name, label=label, soc=real == soc_real))
    except Exception as ex:
        logger.debug(LOG_TAG + f"edge input: chip list: {ex!r}")
    if not inject:
        _chips_cache = out
    return out


def chip_id(spec, chips=None) -> str:
    """ one name per chip: SOC for none and for the chip PoPT uses, else its real device path; a chip this
        computer does not know keeps its own name (basename of a path) """
    if spec is None or str(spec).strip() == '':
        return SOC
    import os
    text = str(spec).strip()
    base = os.path.basename(text.rstrip('/'))
    real = os.path.realpath(text) if text.startswith('/') else None        # a link (Pi 4: gpiochip4 -> 0)
    for chip in list_chips() if chips is None else chips:
        if text in (chip['path'], chip['real'], chip['label']) or real == chip['real'] or base in (chip['name'],
                                                                          os.path.basename(chip['real'])):
            return SOC if chip['soc'] else chip['real']
    return base


def line_key(value, chips=None) -> Optional[Tuple[str, int]]:
    """ (chip id, offset) of a line however it is written; (chip, offset) tuples too. None: no line """
    if _seq(value) and len(value) == 2:
        off = norm_pin(value[1])
        return None if off is None else (chip_id(value[0], chips), off)
    off = norm_pin(value)
    if off is not None:
        return SOC, off
    if isinstance(value, str):
        m = _CHIP_OFFSET.match(value.strip())
        if m and not m.group(1).lower() in ('pin', 'gpio', 'bcm') and int(m.group(2)) <= PIN_MAX:
            return chip_id(m.group(1), chips), int(m.group(2))
    return None


def _seq(value) -> bool:
    """ a list or tuple (also a frozen answer of the real client), not a text """
    return isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray))


def _mapping(value, name: str):
    """ the top level config of a caller: a dict or any Mapping (MappingProxyType of the real client), None = empty;
        anything else is refused (TypeError), never read as 'no pins' """
    if value is None:
        return {}
    if isinstance(value, Mapping):
        return value
    raise TypeError(f'{name}: mapping required, not {type(value).__name__}')


def norm_pin(value) -> Optional[int]:
    """ the BCM number of a pin however it is written (26, '26', 'GPIO26', 'gpio 26', 'BCM_26', 'pin_26', 26.0);
        None for none (-1, '', bool, out of 0..PIN_MAX, anything else) """
    if isinstance(value, bool):
        return None
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, int):
        return value if 0 <= value <= PIN_MAX else None
    if isinstance(value, str):
        m = _PIN_TEXT.match(value.strip())
        if m and int(m.group(1)) <= PIN_MAX:
            return int(m.group(1))
    return None


def configured_dcd_source(port_cfg) -> str:
    """ parm_dcd_source as set (missing or unknown: 'dw_lines') """
    src = _mapping(port_cfg, 'port_cfg').get('parm_dcd_source', DCD_SOURCE_DEFAULT)
    return src if src in DCD_SOURCES else DCD_SOURCE_DEFAULT


def dcd_source(port_cfg) -> str:
    """ the source port.channel_busy_s() uses now: as set, but 'dw_lines' for a 'gpio' port whose input the core
        refused or gave up (conflict, EBUSY; dcd_fallbacks) - the port goes on with Dire Wolf's DCD lines """
    src = configured_dcd_source(port_cfg)
    if src == 'gpio' and _port_id(port_cfg) in _fallback:
        return 'dw_lines'
    return src


def _port_id(port_cfg):
    pid = port_cfg.get('parm_PortNr') if isinstance(port_cfg, Mapping) else None
    return pid if isinstance(pid, int) and not isinstance(pid, bool) else None


def dcd_fallbacks() -> Dict[int, dict]:
    """ {port id: {'pin', 'why'}} of the 'gpio' ports running on 'dw_lines' (why: list of reasons) """
    return {p: dict(v, why=list(v['why'])) for p, v in _fallback.items()}


def dcd_gpio_cfg(port_cfg) -> Optional[dict]:
    """ {pin, active_low, debounce_ms, hold_ms} of a port with parm_dcd_source 'gpio' (as set), else None """
    cfg = _mapping(port_cfg, 'port_cfg')
    if configured_dcd_source(cfg) != 'gpio':
        return None
    key = line_key(cfg.get('parm_dcd_gpio_pin', -1))
    if key is None or key[0] != SOC:            # the edge inputs use the SoC chip only
        return None
    pin = key[1]
    return dict(pin=pin, active_low=bool(cfg.get('parm_dcd_gpio_active_low', True)),
                debounce_ms=cfg.get('parm_dcd_gpio_debounce_ms', 20), hold_ms=cfg.get('parm_dcd_gpio_hold_ms', 100))


def ptt_gpio_cfg(port_cfg) -> Optional[dict]:
    """ R79 S2: {pin, active_low, debounce_ms} of a port with parm_tx_confirm 'gpio' and a valid pin, else None.
        A pin or debounce out of range gives None ('off'), never another line (SECURITY>DIREWOLF-33 SOLL 2) """
    cfg = _mapping(port_cfg, 'port_cfg')
    if str(cfg.get('parm_tx_confirm', 'off') or 'off').strip().lower() != 'gpio':
        return None
    key = line_key(cfg.get('parm_ptt_gpio_pin', -1))
    if key is None or key[0] != SOC:
        return None
    deb = cfg.get('parm_ptt_gpio_debounce_ms', PTT_DEBOUNCE_MS)
    if isinstance(deb, bool) or not isinstance(deb, int) or not 0 <= deb <= 1000:
        return None
    return dict(pin=key[1], active_low=bool(cfg.get('parm_ptt_gpio_active_low', True)), debounce_ms=deb)


def dw_keys_ptt_gpio(instance: str, ext_cfgs) -> bool:
    """ R79 S2: does the managed Dire Wolf instance key the PTT through GPIO itself (conf written by PoPT: gen
        ptt_type 'gpio')? Then a PTT input on the port is not offered (the GUI greys it, the port refuses it) """
    if not instance:
        return False
    for cfg in list(ext_cfgs or ()):
        if isinstance(cfg, Mapping) and cfg.get('name') == instance and cfg.get('profile', 'direwolf') == 'direwolf':
            gen = cfg.get('gen') if isinstance(cfg.get('gen'), Mapping) else {}
            return cfg.get('conf_mode', 'own') == 'popt' and gen.get('ptt_type') == 'gpio'
    return False


def ptt_source(port_cfg) -> str:
    """ 'gpio' when the port wants its TX confirmation from a PTT input and the core did not refuse or give it up,
        else 'off' """
    if ptt_gpio_cfg(port_cfg) is None or _port_id(port_cfg) in _ptt_fallback:
        return 'off'
    return 'gpio'


def ptt_fallbacks() -> Dict[int, dict]:
    return {p: dict(v, why=list(v['why'])) for p, v in _ptt_fallback.items()}


def ptt_pins(port_cfgs) -> Dict[int, int]:
    """ {port id: pin} of every port set to a GPIO PTT input (as set) """
    out = {}
    for port_id, cfg in _mapping(port_cfgs, 'port_cfgs').items():
        g = ptt_gpio_cfg(cfg)
        if g is not None:
            out[port_id] = g['pin']
    return out


def input_pins(port_cfgs) -> dict:
    """ every GPIO input of the ports: {port id: DCD pin, (port id, PTT): PTT pin} """
    out = dict(dcd_pins(port_cfgs))
    out.update({(port_id, PTT): pin for port_id, pin in ptt_pins(port_cfgs).items()})
    return out


def _label(key) -> str:
    return f'port {key[0]} PTT' if isinstance(key, tuple) else f'port {key}'


def automation_owners(gpio_cfg, rules_cfg=None, chips=None) -> Dict[Tuple[str, int], List[str]]:
    """ {line: [function]} of the automation: pins of the PoPT GPIO tool ('GPIO tool pin 20 (DX alarm)', in or
        out) and every pin a rule names ("rule 'door'"). The one list of the automation's lines """
    out = {}
    for name, pin_conf in _mapping(gpio_cfg, 'gpio_cfg').items():
        if str(name).startswith('pin_') and isinstance(pin_conf, Mapping):
            key = line_key(pin_conf.get('pin'), chips)
            if key is not None:
                task = str(pin_conf.get('task_name') or '').strip()
                way = 'in' if pin_conf.get('pin_dir_in') else 'out'
                out.setdefault(key, []).append(f'GPIO tool pin {key[1]} {way}' + (f' ({task})' if task else ''))
    rules = _mapping(rules_cfg, 'rules_cfg').get('rules')
    for rule in rules if _seq(rules) else ():
        if not isinstance(rule, Mapping):
            continue
        actions = rule.get('actions')
        parts = [rule.get('trigger'), rule.get('condition')] + (list(actions) if _seq(actions) else [])
        for part in parts:
            if isinstance(part, Mapping) and str(part.get('type', '')).startswith('gpio_'):
                key = line_key(part.get('pin'), chips)
                if key is not None:
                    who = f"rule '{rule.get('name') or rule.get('id') or '?'}'"
                    if who not in out.get(key, ()):
                        out.setdefault(key, []).append(who)
    return out


def popt_gpio_pins(gpio_cfg, rules_cfg=None) -> List[int]:
    """ the SoC offsets of automation_owners (the lines the GPIO tool and the edge inputs share) """
    return sorted(off for chip, off in automation_owners(gpio_cfg, rules_cfg) if chip == SOC)


def dcd_pins(port_cfgs) -> Dict[int, int]:
    """ {port id: pin} of every port set to a GPIO DCD input (as set; GUI and core) """
    out = {}
    for port_id, cfg in _mapping(port_cfgs, 'port_cfgs').items():
        g = dcd_gpio_cfg(cfg)
        if g is not None:
            out[port_id] = g['pin']
    return out


def dcd_pin_problems(port_id, pin, port_cfgs=None, gpio_cfg=None, rules_cfg=None, dw_pins=()) -> List[str]:
    """ setup (port settings, GUI or remote): why the DCD input of port_id must not use pin. [] = fine; 'pin' = no
        line, 'chip' = not on the SoC chip (the only one the edge inputs use), else as at the core start
        (pin_conflicts; an automation pin names its functions: 'popt_gpio: rule 'door'') """
    key = line_key(pin)
    if key is None:
        return ['pin']
    if key[0] != SOC:
        return ['chip']
    wanted = input_pins(port_cfgs)
    wanted[port_id] = key[1]
    return pin_conflicts(key, port_id, wanted, dw_pins, automation_owners(gpio_cfg, rules_cfg))


def ptt_pin_problems(port_id, pin, port_cfgs=None, gpio_cfg=None, rules_cfg=None, dw_pins=()) -> List[str]:
    """ R79 S2: as dcd_pin_problems for the PTT input of port_id (also against its own DCD input) """
    key = line_key(pin)
    if key is None:
        return ['pin']
    if key[0] != SOC:
        return ['chip']
    wanted = input_pins(port_cfgs)
    wanted[(port_id, PTT)] = key[1]
    return pin_conflicts(key, (port_id, PTT), wanted, dw_pins, automation_owners(gpio_cfg, rules_cfg))


def _sort_key(item):
    key = item[0]
    return (str(key[0]), 1) if isinstance(key, tuple) else (str(key), 0)


def dcd_users(pin, port_cfgs) -> List[str]:
    """ reverse way (automation pin setup): 'port <n>' of every port whose GPIO DCD input is set to pin, 'port <n>
        PTT' of every port whose GPIO PTT input is (R79 S2) """
    key = line_key(pin)
    return [_label(k) for k, other in sorted(input_pins(port_cfgs).items(), key=_sort_key) if key is not None
            and line_key(other) == key]


REMOTE_FIXED = (0, 1)               # ID EEPROM of the HAT: never switched from remote
LIVE_GPIO = 'gpio'                  # live state of a pin: plain GPIO (in, out)


def remote_conflicts(pin, gpio_cfg=None, rules_cfg=None, port_cfgs=None, dw_pins=(), chips=None, live=None,
                     onewire=()) -> List[str]:
    """ R72 remote GPIO (PRP_GPIO.md section 5 and 9, KOORDINATION decision 27.12.): why a released output must
        not be switched from remote now. [] = free. live: what the kernel shows for the pin now - LIVE_GPIO, the
        ALT function ('a0 PWM0'), None = not known (fail closed). Reasons:
        'pin' (no line); 'id_eeprom' (BCM 0/1, always); 'alt' (live ALT function, or the pin setup took it from
        one after a yes: pin_conf['taken_despite']), 'busy' (taken from another holder after a yes); 'unknown'
        (live state not readable: every pin, unless the sysop released it so at the core's computer,
        taken_despite 'unknown' - KOORDINATION 27.12.; also onewire None: 1-Wire in use, its pin not known);
        'onewire' (the 1-Wire pin); 'not_set_up' (no
        gpio_cfg entry), 'input', 'task' (its own alarm task), 'popt_gpio: <functions>' (another GPIO tool entry,
        a rule), 'dire_wolf', 'port <n>' (GPIO DCD input). The same lines as automation_owners, without the
        released gpio_cfg entry itself. A usual bus pin the kernel shows as plain GPIO is an ordinary output.
        EBUSY now is the caller's (remote_gpio: the hardware thread does not hold the pin as output) """
    key = line_key(pin, chips)
    if key is None:
        return ['pin']
    why = []
    soc = key[0] == SOC
    if soc and key[1] in REMOTE_FIXED:
        why.append('id_eeprom')
    if live is not None and live != LIVE_GPIO:
        why.append('alt')
    if onewire is not None and key in _keys(onewire, chips):
        why.append('onewire')
    own, others = [], {}
    for name, pin_conf in _mapping(gpio_cfg, 'gpio_cfg').items():
        if str(name).startswith('pin_') and isinstance(pin_conf, Mapping):
            if line_key(pin_conf.get('pin'), chips) == key:
                own.append(pin_conf)
            else:
                others[name] = pin_conf
    if not own:
        why.append('not_set_up')
    if any(p.get('pin_dir_in') for p in own):
        why.append('input')
    if any(str(p.get('task_name') or '').strip() for p in own):
        why.append('task')
    taken = {str(k) for p in own for k in (p.get('taken_despite') if _seq(p.get('taken_despite')) else ())}
    why += [k for k in ('alt', 'busy') if k in taken and k not in why]
    if (live is None or onewire is None) and 'unknown' not in taken:     # onewire None: in use, pin unknown
        why.append('unknown')
    owners = automation_owners(others, rules_cfg, chips).get(key)
    if len(own) > 1:
        owners = (owners or []) + [f'GPIO tool pin {key[1]} (twice)']
    if owners:
        why.append('popt_gpio: ' + ', '.join(owners))
    if key in _keys(dw_pins, chips):
        why.append('dire_wolf')
    why += [_label(p) for p, other in sorted(input_pins(port_cfgs).items(), key=_sort_key)
            if line_key(other, chips) == key]
    return why


def _keys(pins, chips=None) -> set:
    return {k for k in (line_key(p, chips) for p in pins or ()) if k is not None}


def pin_conflicts(pin, port_id, wanted: Dict[int, object], dw_pins: Iterable = (), popt_pins=(),
                  chips=None) -> List[str]:
    """ reasons a DCD input on pin must not be taken: 'pin', 'bus', 'dire_wolf', 'popt_gpio' ('popt_gpio: <its
        functions>' when popt_pins is automation_owners), 'port <n>', 'port <n> PTT'. Lines compared as line_key
        (chip, offset). wanted: {port id: pin} of every port with a GPIO DCD source, {(port id, PTT): pin} of every
        GPIO PTT input (input_pins); port_id is the key of the input asked for """
    key = line_key(pin, chips)
    if key is None:
        return ['pin']
    why = []
    if key[0] == SOC and key[1] in BUS_PINS:
        why.append('bus')
    if key in _keys(dw_pins, chips):
        why.append('dire_wolf')
    if isinstance(popt_pins, Mapping):
        owners = {line_key(k, chips): v for k, v in popt_pins.items()}.get(key)
        if owners:
            why.append('popt_gpio: ' + ', '.join(owners))
    elif key in _keys(popt_pins, chips):
        why.append('popt_gpio')
    why += [_label(p) for p, other in sorted(wanted.items(), key=_sort_key)
            if p != port_id and line_key(other, chips) == key]
    return why


class EdgeService:
    """ the GPIO DCD inputs of all ports: busy_s(port id) from stored state """

    def __init__(self, inputs, port_pin: Dict[int, int], port_ptt: Optional[Dict[int, int]] = None):
        self._inputs = inputs
        self._port_pin = dict(port_pin)
        self._port_ptt = dict(port_ptt or {})

    def _flooded(self, pin) -> bool:
        return pin in (getattr(self._inputs, 'flooded', None) or {})

    def busy_s(self, port_id) -> Optional[float]:
        """ seconds the port's DCD input has been active; None: idle, not a GPIO port, unknown, stuck """
        pin = self._port_pin.get(port_id)
        if pin is None:
            return None
        if self._flooded(pin):
            del self._port_pin[port_id]
            _fall_back(port_id, pin, ['flood'])
            return None
        try:
            busy = self._inputs.busy_s(pin)
        except Exception as ex:
            logger.debug(LOG_TAG + f"edge input: port {port_id}: {ex!r}")
            return None
        return busy if (busy is not None and busy <= BUSY_MAX_S) else None

    def ptt_changes(self, port_id, since: int = 0):
        """ R79 S2: (changes [(on, t monotonic)], edges, lost, source) of the port's PTT input after the first
            since; None: no PTT input (refused, given up, flooded - the port falls back to 'off') """
        pin = self._port_ptt.get(port_id)
        if pin is None:
            return None
        if self._flooded(pin):
            del self._port_ptt[port_id]
            _ptt_fall_back(port_id, pin, ['flood'])
            return None
        try:
            return self._inputs.changes(pin, since)
        except Exception as ex:
            logger.debug(LOG_TAG + f"edge input: port {port_id} PTT: {ex!r}")
            return None

    @property
    def inputs(self):
        return self._inputs

    def drop_port(self, port_id):
        """ KOORDINATION>DIREWOLF-36: the port restarts - its DCD and PTT inputs are released (reload_port_inputs
            requests them again as set now) """
        for mapping, kind in ((self._port_pin, 'DCD'), (self._port_ptt, 'PTT')):
            pin = mapping.pop(port_id, None)
            if pin is None:
                continue
            try:
                self._inputs.remove(pin)
            except Exception as ex:
                logger.error(LOG_TAG + f"edge input: port {port_id}: release of {kind} GPIO {pin}: {ex!r}")

    def take_port(self, port_id, dcd_pin=None, ptt_pin=None):
        if dcd_pin is not None:
            self._port_pin[port_id] = dcd_pin
        if ptt_pin is not None:
            self._port_ptt[port_id] = ptt_pin

    def ports(self) -> Dict[int, int]:
        return dict(self._port_pin)

    def ptt_ports(self) -> Dict[int, int]:
        return dict(self._port_ptt)

    def give_up(self, pins: Iterable[int], why: str) -> List[int]:
        """ releases the DCD inputs on pins (another part takes them); their ports fall back. -> ports given up """
        pins = _keys(pins)
        gone = []
        for port_id, pin in sorted(self._port_pin.items()):
            if line_key(pin) not in pins:
                continue
            try:
                self._inputs.remove(pin)
            except Exception as ex:
                logger.error(LOG_TAG + f"edge input: port {port_id}: release of GPIO {pin}: {ex!r}")
            del self._port_pin[port_id]
            _fall_back(port_id, pin, [why])
            gone.append(port_id)
        for port_id, pin in sorted(self._port_ptt.items()):
            if line_key(pin) not in pins:
                continue
            try:
                self._inputs.remove(pin)
            except Exception as ex:
                logger.error(LOG_TAG + f"edge input: port {port_id}: release of PTT GPIO {pin}: {ex!r}")
            del self._port_ptt[port_id]
            _ptt_fall_back(port_id, pin, [why])
            if port_id not in gone:
                gone.append(port_id)
        return gone

    def stop(self, timeout: float = 2.0) -> bool:
        return self._inputs.stop(timeout)


def start_edge_inputs(port_cfgs: Dict[int, dict], dw_pins: Iterable = (), popt_pins=(),
                      make_inputs: Optional[Callable[[], object]] = None) -> Optional[EdgeService]:
    """ At the core start, after GPIO: one input per port with parm_dcd_source 'gpio', one per port with
        parm_tx_confirm 'gpio' (R79 S2). None if no port wants one (no device opened then). Never raises into the
        core start. """
    try:
        return _start(port_cfgs, dw_pins, popt_pins, make_inputs)
    except Exception as ex:
        logger.error(LOG_TAG + f"edge input: start failed: {ex!r}")
        return None


def _fall_back(port_id, pin, why: List[str]):
    """ the port goes on with Dire Wolf's DCD lines; WARNING and a hint of the setup check """
    _fallback[port_id] = {'pin': pin, 'why': list(why)}
    logger.warning(LOG_TAG + f"edge input: port {port_id}: GPIO {pin} not used ({', '.join(why)}), "
                             f"DCD from the Dire Wolf lines")
    _register_check()


def _ptt_fall_back(port_id, pin, why: List[str]):
    """ R79 S2: the port runs without TX confirmation ('off'); WARNING and a hint of the setup check """
    _ptt_fallback[port_id] = {'pin': pin, 'why': list(why)}
    logger.warning(LOG_TAG + f"edge input: port {port_id}: PTT GPIO {pin} not used ({', '.join(why)}), "
                             f"no TX confirmation")
    _register_check()


def _start(port_cfgs, dw_pins, popt_pins, make_inputs):
    global _service
    _fallback.clear()
    _ptt_fallback.clear()
    wanted, wanted_ptt = {}, {}
    for port_id, cfg in sorted(_mapping(port_cfgs, 'port_cfgs').items()):
        g = dcd_gpio_cfg(cfg)
        if g is not None:
            wanted[port_id] = g
        elif configured_dcd_source(cfg) == 'gpio':
            _fall_back(port_id, cfg.get('parm_dcd_gpio_pin'), ['pin'])
        g = ptt_gpio_cfg(cfg)
        if g is not None:
            wanted_ptt[port_id] = g
        elif str(cfg.get('parm_tx_confirm', '') or '').strip().lower() == 'gpio':
            _ptt_fall_back(port_id, cfg.get('parm_ptt_gpio_pin'), ['pin'])
    if not wanted and not wanted_ptt:
        return None
    dw_pins = list(dw_pins or ())
    popt_pins = popt_pins if isinstance(popt_pins, Mapping) else list(popt_pins or ())
    pins = {p: g['pin'] for p, g in wanted.items()}
    pins.update({(p, PTT): g['pin'] for p, g in wanted_ptt.items()})
    try:
        if make_inputs is None:
            from poptGPIO.gpio_edges import EdgeInputs      # late: fcntl, Linux only
            make_inputs = EdgeInputs
        inputs = make_inputs()
    except Exception as ex:
        logger.error(LOG_TAG + f"edge input: not available: {ex!r}")
        for port_id, g in wanted.items():
            _fall_back(port_id, g['pin'], ['no_gpio'])
        for port_id, g in wanted_ptt.items():
            _ptt_fall_back(port_id, g['pin'], ['no_gpio'])
        return None
    port_pin, port_ptt = {}, {}
    _take(inputs, wanted, wanted_ptt, pins, dw_pins, popt_pins, port_pin, port_ptt)
    if not port_pin and not port_ptt:
        inputs.stop(0.1)
        return None
    inputs.start()
    _service = EdgeService(inputs, port_pin, port_ptt)
    return _service


def _take(inputs, wanted, wanted_ptt, pins, dw_pins, popt_pins, port_pin, port_ptt):
    """ request the wanted DCD and PTT inputs (pin checks first); taken ones go to port_pin / port_ptt, the others
        fall back (WARNING, setup check) """
    jobs = [(port_id, port_id, g, g['hold_ms'], port_pin, _fall_back) for port_id, g in wanted.items()]
    jobs += [(port_id, (port_id, PTT), g, 0, port_ptt, _ptt_fall_back) for port_id, g in wanted_ptt.items()]
    for port_id, key, g, hold_ms, taken, fall_back in jobs:
        why = pin_conflicts(g['pin'], key, pins, dw_pins, popt_pins)
        if why:
            fall_back(port_id, g['pin'], why)
            continue
        try:
            source = inputs.add(g['pin'], g['active_low'], g['debounce_ms'], hold_ms)
        except Exception as ex:
            logger.error(LOG_TAG + f"edge input: port {port_id}: {ex!r}")
            source = None
        if source is not None:
            taken[port_id] = g['pin']
        else:
            err = getattr(inputs, 'last_error', None)
            fall_back(port_id, g['pin'], ['busy' if err == 'EBUSY' else 'kernel'])


def reload_port_inputs(port_id, port_cfgs=None, dw_pins=None, popt_pins=None,
                       make_inputs: Optional[Callable[[], object]] = None) -> Dict[str, Optional[int]]:
    """ KOORDINATION>DIREWOLF-36 (CORE-366): the port restart (port_manager._reinit_port, between close_port and
        init_port) reads the GPIO inputs of this one port again - DCD and PTT pin, polarity, debounce, hold and the
        sources - instead of only at the core start. Its old inputs are released first, then the new ones are
        requested with the same checks as at the start (bus, automation, Dire Wolf's pins, the other ports' inputs,
        EBUSY); a refused one falls back as there. None arguments: read from POPT_CFG as the core start does.
        -> {'dcd': pin or None, 'ptt': pin or None} taken now. Never raises (a failure: no input, as before) """
    try:
        with _reload_lock:
            return _reload(port_id, port_cfgs, dw_pins, popt_pins, make_inputs)
    except Exception as ex:
        logger.error(LOG_TAG + f"edge input: port {port_id}: reload failed: {ex!r}")
        return {'dcd': None, 'ptt': None}


def release_port_inputs(port_id) -> None:
    """ KOORDINATION>DIREWOLF-37: the port is deleted - its DCD and PTT inputs are released now (not only at the next
        PoPT start) and its fallbacks forgotten (no setup hint for a port that is gone). Never raises """
    try:
        with _reload_lock:
            svc = _service
            if svc is not None:
                svc.drop_port(port_id)
            _fallback.pop(port_id, None)
            _ptt_fallback.pop(port_id, None)
    except Exception as ex:
        logger.error(LOG_TAG + f"edge input: port {port_id}: release failed: {ex!r}")


def _reload(port_id, port_cfgs, dw_pins, popt_pins, make_inputs):
    global _service
    if port_cfgs is None or dw_pins is None or popt_pins is None:
        from cfg.popt_config import POPT_CFG
        if port_cfgs is None:
            port_cfgs = POPT_CFG.get_port_CFGs()
        if dw_pins is None:
            from core.ext_process.core_setup import dw_gpio_pins
            dw_pins = dw_gpio_pins(POPT_CFG.get_ext_process_cfg())
        if popt_pins is None:
            popt_pins = automation_owners(POPT_CFG.get_gpio_cfg(), POPT_CFG.get_automation_rules_cfg())
    cfgs = _mapping(port_cfgs, 'port_cfgs')
    cfg = cfgs.get(port_id, cfgs.get(str(port_id)))
    cfg = cfg if isinstance(cfg, Mapping) else {}
    svc = _service
    if svc is not None:
        svc.drop_port(port_id)
    _fallback.pop(port_id, None)
    _ptt_fallback.pop(port_id, None)
    wanted, wanted_ptt = {}, {}
    g = dcd_gpio_cfg(cfg)
    if g is not None:
        wanted[port_id] = g
    elif configured_dcd_source(cfg) == 'gpio':
        _fall_back(port_id, cfg.get('parm_dcd_gpio_pin'), ['pin'])
    g = ptt_gpio_cfg(cfg)
    if g is not None:
        wanted_ptt[port_id] = g
    elif str(cfg.get('parm_tx_confirm', '') or '').strip().lower() == 'gpio':
        _ptt_fall_back(port_id, cfg.get('parm_ptt_gpio_pin'), ['pin'])
    if not wanted and not wanted_ptt:
        return {'dcd': None, 'ptt': None}
    dw_pins = list(dw_pins or ())
    popt_pins = popt_pins if isinstance(popt_pins, Mapping) else list(popt_pins or ())
    pins = input_pins(cfgs)
    pins.update({p: g['pin'] for p, g in wanted.items()})
    pins.update({(p, PTT): g['pin'] for p, g in wanted_ptt.items()})
    new = svc is None
    if new:
        try:
            if make_inputs is None:
                from poptGPIO.gpio_edges import EdgeInputs      # late: fcntl, Linux only
                make_inputs = EdgeInputs
            inputs = make_inputs()
        except Exception as ex:
            logger.error(LOG_TAG + f"edge input: not available: {ex!r}")
            for p, g in wanted.items():
                _fall_back(p, g['pin'], ['no_gpio'])
            for p, g in wanted_ptt.items():
                _ptt_fall_back(p, g['pin'], ['no_gpio'])
            return {'dcd': None, 'ptt': None}
        svc = EdgeService(inputs, {}, {})
    port_pin, port_ptt = {}, {}
    _take(svc.inputs, wanted, wanted_ptt, pins, dw_pins, popt_pins, port_pin, port_ptt)
    svc.take_port(port_id, port_pin.get(port_id), port_ptt.get(port_id))
    if new:
        if port_pin or port_ptt:
            svc.inputs.start()
            _service = svc
        else:
            svc.inputs.stop(0.1)
    else:
        svc.inputs.start()          # a running reader sees the new line in its next round; else it starts now
    return {'dcd': port_pin.get(port_id), 'ptt': port_ptt.get(port_id)}


def get_edge_inputs() -> Optional[EdgeService]:
    return _service


def yield_pins(pins: Iterable[int]) -> List[int]:
    """ the automation (poptGPIO) takes pins at run time: a DCD input on one of them gives the line up first, its
        port falls back to 'dw_lines'. -> the port ids given up. Never raises. """
    svc = _service
    if svc is None:
        return []
    try:
        return svc.give_up(pins, 'popt_gpio')
    except Exception as ex:
        logger.error(LOG_TAG + f"edge input: yield: {ex!r}")
        return []


# ------------------------------------------------------------------ setup check (security tab, core/security)
CHECK_NAME = 'gpio_dcd'


def setup_hints() -> list:
    """ one WARN per 'gpio' port running on 'dw_lines': which pin and why; one per PTT input not used (R79 S2) """
    from core.security import setup_check
    out = []
    for port_id, fb in sorted(dcd_fallbacks().items()):
        why = ', '.join(fb['why'])
        out.append(setup_check.hint(CHECK_NAME, f'port {port_id}',
                                    f"Port {port_id}: GPIO DCD input {fb['pin']} not used ({why}); the port takes "
                                    f"DCD from the Dire Wolf lines.", port=port_id, pin=fb['pin'], why=why,
                                    ref=f'port:{port_id}'))
    for port_id, fb in sorted(ptt_fallbacks().items()):
        why = ', '.join(fb['why'])
        out.append(setup_check.hint(CHECK_NAME, f'port {port_id} PTT',
                                    f"Port {port_id}: GPIO PTT input {fb['pin']} not used ({why}); the port runs "
                                    f"without TX confirmation.", port=port_id, pin=fb['pin'], why=why,
                                    ref=f'port:{port_id}'))
    return out


def _register_check():
    """ at every fall back (the security system may have been replaced; registering again only overwrites) """
    try:
        from core.security import get_security
        get_security().register_check(CHECK_NAME, setup_hints)
    except Exception as ex:
        logger.warning(LOG_TAG + f"edge input: setup check not registered: {ex!r}")


def edge_busy_s(port_id) -> Optional[float]:
    """ for port.channel_busy_s() with parm_dcd_source 'gpio' (DEV-TNC): None without the service """
    svc = _service
    return svc.busy_s(port_id) if svc is not None else None


def edge_ptt_changes(port_id, since: int = 0):
    """ R79 S2, for the PTT tracker of a port (poptGPIO/ptt_confirm.py): EdgeService.ptt_changes, None without
        the service """
    svc = _service
    return svc.ptt_changes(port_id, since) if svc is not None else None


def stop_edge_inputs(timeout: float = 2.0):
    """ At the end, in the step 'GPIO' (before the ports): every line is released """
    global _service
    svc, _service = _service, None
    _fallback.clear()
    _ptt_fallback.clear()
    if svc is None:
        return
    try:
        svc.stop(timeout)
    except Exception as ex:
        logger.error(LOG_TAG + f"edge input: stop: {ex!r}")
