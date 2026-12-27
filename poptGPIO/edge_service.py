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
answers so, WARNING line, a hint of the setup check 'gpio_dcd'); the automation is never touched: when it takes a
pin later (GPIO reinit, new pin), the DCD input gives the line up first (yield_pins) and falls back the same way.
One way to write a pin for all of them: norm_pin (26, '26', 'GPIO26', 'BCM 26', 'pin_26' are the same line).
Input only, nothing is written (gpio_edges). Tk-free, Python >= 3.8.
"""
import re
from typing import Callable, Dict, Iterable, List, Optional

from cfg.logger_config import logger
from poptGPIO.gpio_backend import LOG_TAG
from poptGPIO.pin_check import BUS_PINS

DCD_SOURCES = ('dw_lines', 'gpio', 'off')
DCD_SOURCE_DEFAULT = 'dw_lines'
BUSY_MAX_S = 120.0          # = tx_confirm.MAX_HOLD_S: a carrier longer than this is not trusted (stuck line)
PIN_MAX = 511

_service = None
_fallback: Dict[int, dict] = {}      # port id -> {'pin', 'why'}: configured 'gpio', running on 'dw_lines'
_PIN_TEXT = re.compile(r'^(?:pin|gpio|bcm)?[\s_]*(\d{1,3})$', re.IGNORECASE)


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
    src = (port_cfg or {}).get('parm_dcd_source', DCD_SOURCE_DEFAULT)
    return src if src in DCD_SOURCES else DCD_SOURCE_DEFAULT


def dcd_source(port_cfg) -> str:
    """ the source port.channel_busy_s() uses now: as set, but 'dw_lines' for a 'gpio' port whose input the core
        refused or gave up (conflict, EBUSY; dcd_fallbacks) - the port goes on with Dire Wolf's DCD lines """
    src = configured_dcd_source(port_cfg)
    if src == 'gpio' and _port_id(port_cfg) in _fallback:
        return 'dw_lines'
    return src


def _port_id(port_cfg):
    pid = (port_cfg or {}).get('parm_PortNr') if isinstance(port_cfg, dict) else None
    return pid if isinstance(pid, int) and not isinstance(pid, bool) else None


def dcd_fallbacks() -> Dict[int, dict]:
    """ {port id: {'pin', 'why'}} of the 'gpio' ports running on 'dw_lines' (why: list of reasons) """
    return {p: dict(v, why=list(v['why'])) for p, v in _fallback.items()}


def dcd_gpio_cfg(port_cfg) -> Optional[dict]:
    """ {pin, active_low, debounce_ms, hold_ms} of a port with parm_dcd_source 'gpio' (as set), else None """
    cfg = port_cfg or {}
    if configured_dcd_source(cfg) != 'gpio':
        return None
    pin = norm_pin(cfg.get('parm_dcd_gpio_pin', -1))
    if pin is None:
        return None
    return dict(pin=pin, active_low=bool(cfg.get('parm_dcd_gpio_active_low', True)),
                debounce_ms=cfg.get('parm_dcd_gpio_debounce_ms', 20), hold_ms=cfg.get('parm_dcd_gpio_hold_ms', 100))


def popt_gpio_pins(gpio_cfg, rules_cfg=None) -> List[int]:
    """ the pins of the automation: the PoPT GPIO tool (gpio_cfg pin_* entries, poptGPIO_main) and every pin its
        rules name (automation_rules_cfg: trigger, condition, actions) """
    pins = set()
    for name, pin_conf in dict(gpio_cfg or {}).items() if isinstance(gpio_cfg, dict) else ():
        if str(name).startswith('pin_') and isinstance(pin_conf, dict) and norm_pin(pin_conf.get('pin')) is not None:
            pins.add(norm_pin(pin_conf.get('pin')))
    rules = rules_cfg.get('rules') if isinstance(rules_cfg, dict) else None
    for rule in rules if isinstance(rules, list) else ():
        if not isinstance(rule, dict):
            continue
        parts = [rule.get('trigger'), rule.get('condition')] + list(rule.get('actions') or ())
        for part in parts:
            if isinstance(part, dict) and str(part.get('type', '')).startswith('gpio_') \
                    and norm_pin(part.get('pin')) is not None:
                pins.add(norm_pin(part.get('pin')))
    return sorted(pins)


def dcd_pins(port_cfgs) -> Dict[int, int]:
    """ {port id: pin} of every port set to a GPIO DCD input (as set; GUI and core) """
    out = {}
    for port_id, cfg in dict(port_cfgs or {}).items() if isinstance(port_cfgs, dict) else ():
        g = dcd_gpio_cfg(cfg)
        if g is not None:
            out[port_id] = g['pin']
    return out


def dcd_pin_problems(port_id, pin, port_cfgs=None, gpio_cfg=None, rules_cfg=None, dw_pins=()) -> List[str]:
    """ setup (port settings, GUI or remote): why the DCD input of port_id must not use pin. [] = fine,
        ['pin'] = no valid pin. Same reasons as the core start (pin_conflicts) """
    p = norm_pin(pin)
    if p is None:
        return ['pin']
    wanted = dcd_pins(port_cfgs)
    wanted[port_id] = p
    return pin_conflicts(p, port_id, wanted, [x for x in (norm_pin(d) for d in dw_pins) if x is not None],
                         popt_gpio_pins(gpio_cfg, rules_cfg))


def dcd_users(pin, port_cfgs) -> List[str]:
    """ reverse way (automation pin setup): 'port <n>' of every port whose GPIO DCD input is set to pin """
    p = norm_pin(pin)
    return [f'port {port_id}' for port_id, other in sorted(dcd_pins(port_cfgs).items()) if p is not None
            and other == p]


def pin_conflicts(pin: int, port_id, wanted: Dict[int, int], dw_pins: Iterable[int] = (),
                  popt_pins: Iterable[int] = ()) -> List[str]:
    """ reasons a DCD input on pin must not be taken: 'bus', 'dire_wolf', 'popt_gpio', 'port <n>'.
        wanted: {port id: pin} of every port with a GPIO DCD source """
    why = []
    if pin in BUS_PINS:
        why.append('bus')
    if pin in set(dw_pins):
        why.append('dire_wolf')
    if pin in set(popt_pins):
        why.append('popt_gpio')
    why += [f'port {p}' for p, other in sorted(wanted.items()) if p != port_id and other == pin]
    return why


class EdgeService:
    """ the GPIO DCD inputs of all ports: busy_s(port id) from stored state """

    def __init__(self, inputs, port_pin: Dict[int, int]):
        self._inputs = inputs
        self._port_pin = dict(port_pin)

    def busy_s(self, port_id) -> Optional[float]:
        """ seconds the port's DCD input has been active; None: idle, not a GPIO port, unknown, stuck """
        pin = self._port_pin.get(port_id)
        if pin is None:
            return None
        try:
            busy = self._inputs.busy_s(pin)
        except Exception as ex:
            logger.debug(LOG_TAG + f"edge input: port {port_id}: {ex!r}")
            return None
        return busy if (busy is not None and busy <= BUSY_MAX_S) else None

    def ports(self) -> Dict[int, int]:
        return dict(self._port_pin)

    def give_up(self, pins: Iterable[int], why: str) -> List[int]:
        """ releases the DCD inputs on pins (another part takes them); their ports fall back. -> ports given up """
        pins = {norm_pin(p) for p in pins} - {None}
        gone = []
        for port_id, pin in sorted(self._port_pin.items()):
            if pin not in pins:
                continue
            try:
                self._inputs.remove(pin)
            except Exception as ex:
                logger.error(LOG_TAG + f"edge input: port {port_id}: release of GPIO {pin}: {ex!r}")
            del self._port_pin[port_id]
            _fall_back(port_id, pin, [why])
            gone.append(port_id)
        return gone

    def stop(self, timeout: float = 2.0) -> bool:
        return self._inputs.stop(timeout)


def start_edge_inputs(port_cfgs: Dict[int, dict], dw_pins: Iterable[int] = (), popt_pins: Iterable[int] = (),
                      make_inputs: Optional[Callable[[], object]] = None) -> Optional[EdgeService]:
    """ At the core start, after GPIO: one input per port with parm_dcd_source 'gpio'. None if no port wants one
        (no device opened then). Never raises into the core start. """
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


def _start(port_cfgs, dw_pins, popt_pins, make_inputs):
    global _service
    _fallback.clear()
    wanted = {}
    for port_id, cfg in sorted(dict(port_cfgs or {}).items()):
        g = dcd_gpio_cfg(cfg)
        if g is not None:
            wanted[port_id] = g
        elif configured_dcd_source(cfg) == 'gpio':
            _fall_back(port_id, cfg.get('parm_dcd_gpio_pin'), ['pin'])
    if not wanted:
        return None
    dw_pins = {x for x in (norm_pin(p) for p in dw_pins) if x is not None}
    popt_pins = {x for x in (norm_pin(p) for p in popt_pins) if x is not None}
    pins = {p: g['pin'] for p, g in wanted.items()}
    try:
        if make_inputs is None:
            from poptGPIO.gpio_edges import EdgeInputs      # late: fcntl, Linux only
            make_inputs = EdgeInputs
        inputs = make_inputs()
    except Exception as ex:
        logger.error(LOG_TAG + f"edge input: not available: {ex!r}")
        for port_id, g in wanted.items():
            _fall_back(port_id, g['pin'], ['no_gpio'])
        return None
    port_pin = {}
    for port_id, g in wanted.items():
        why = pin_conflicts(g['pin'], port_id, pins, dw_pins, popt_pins)
        if why:
            _fall_back(port_id, g['pin'], why)
            continue
        try:
            source = inputs.add(g['pin'], g['active_low'], g['debounce_ms'], g['hold_ms'])
        except Exception as ex:
            logger.error(LOG_TAG + f"edge input: port {port_id}: {ex!r}")
            source = None
        if source is not None:
            port_pin[port_id] = g['pin']
        else:
            err = getattr(inputs, 'last_error', None)
            _fall_back(port_id, g['pin'], ['busy' if err == 'EBUSY' else 'kernel'])
    if not port_pin:
        inputs.stop(0.1)
        return None
    inputs.start()
    _service = EdgeService(inputs, port_pin)
    return _service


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
    """ one WARN per 'gpio' port running on 'dw_lines': which pin and why """
    from core.security import setup_check
    out = []
    for port_id, fb in sorted(dcd_fallbacks().items()):
        why = ', '.join(fb['why'])
        out.append(setup_check.hint(CHECK_NAME, f'port {port_id}',
                                    f"Port {port_id}: GPIO DCD input {fb['pin']} not used ({why}); the port takes "
                                    f"DCD from the Dire Wolf lines.", port=port_id, pin=fb['pin'], why=why,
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


def stop_edge_inputs(timeout: float = 2.0):
    """ At the end, in the step 'GPIO' (before the ports): every line is released """
    global _service
    svc, _service = _service, None
    _fallback.clear()
    if svc is None:
        return
    try:
        svc.stop(timeout)
    except Exception as ex:
        logger.error(LOG_TAG + f"edge input: stop: {ex!r}")
