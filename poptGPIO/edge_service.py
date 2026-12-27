"""
Channel busy from a GPIO input per port (P99 B step 2, plan DEV-Direwolf/planung/P99_GPIO_PLAN.md section 4).
The port setting parm_dcd_source chooses where port.channel_busy_s() (DEV-TNC) takes its answer from:

    'dw_lines'  Dire Wolf's 'DCD n = 0/1' lines (TxConfirm.channel_busy, today; the factory value)
    'gpio'      the DCD / squelch line of the radio on a GPIO input (this module, poptGPIO/gpio_edges.py)
    'off'       never busy

Keys of a port (missing keys: the factory value): parm_dcd_gpio_pin (BCM number, -1 = none),
parm_dcd_gpio_active_low (True: optocoupler with pull-up), parm_dcd_gpio_debounce_ms (20), parm_dcd_gpio_hold_ms
(100). Rule 7 of the link (parm_T1_hold_dcd) stays as it is: it only asks channel_busy_s().

A pin is refused (ERROR line, the port answers None) when it is a bus pin of the 40-pin header, a pin of the
PoPT GPIO tool, the PTT or DCD GPIO of a managed Dire Wolf (it drives them), the pin of another port, or when the
kernel refuses it (EBUSY). Input only, nothing is written (gpio_edges). Tk-free, Python >= 3.8.
"""
from typing import Callable, Dict, Iterable, List, Optional

from cfg.logger_config import logger
from poptGPIO.gpio_backend import LOG_TAG
from poptGPIO.pin_check import BUS_PINS

DCD_SOURCES = ('dw_lines', 'gpio', 'off')
DCD_SOURCE_DEFAULT = 'dw_lines'
BUSY_MAX_S = 120.0          # = tx_confirm.MAX_HOLD_S: a carrier longer than this is not trusted (stuck line)
PIN_MAX = 511

_service = None


def dcd_source(port_cfg) -> str:
    src = (port_cfg or {}).get('parm_dcd_source', DCD_SOURCE_DEFAULT)
    return src if src in DCD_SOURCES else DCD_SOURCE_DEFAULT


def dcd_gpio_cfg(port_cfg) -> Optional[dict]:
    """ {pin, active_low, debounce_ms, hold_ms} of a port with parm_dcd_source 'gpio', else None """
    cfg = port_cfg or {}
    if dcd_source(cfg) != 'gpio':
        return None
    pin = cfg.get('parm_dcd_gpio_pin', -1)
    if isinstance(pin, bool) or not isinstance(pin, int) or not 0 <= pin <= PIN_MAX:
        return None
    return dict(pin=pin, active_low=bool(cfg.get('parm_dcd_gpio_active_low', True)),
                debounce_ms=cfg.get('parm_dcd_gpio_debounce_ms', 20), hold_ms=cfg.get('parm_dcd_gpio_hold_ms', 100))


def popt_gpio_pins(gpio_cfg) -> List[int]:
    """ the pins of the PoPT GPIO tool (gpio_cfg pin_* entries, poptGPIO_main) """
    pins = []
    for name, pin_conf in dict(gpio_cfg or {}).items():
        if str(name).startswith('pin_') and isinstance(pin_conf, dict):
            pin = pin_conf.get('pin')
            if isinstance(pin, int) and not isinstance(pin, bool):
                pins.append(pin)
    return pins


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


def _start(port_cfgs, dw_pins, popt_pins, make_inputs):
    global _service
    wanted = {}
    for port_id, cfg in sorted(dict(port_cfgs or {}).items()):
        g = dcd_gpio_cfg(cfg)
        if g is not None:
            wanted[port_id] = g
        elif dcd_source(cfg) == 'gpio':
            logger.error(LOG_TAG + f"edge input: port {port_id}: DCD source GPIO without a valid pin")
    if not wanted:
        return None
    dw_pins, popt_pins = set(dw_pins), set(popt_pins)
    pins = {p: g['pin'] for p, g in wanted.items()}
    try:
        if make_inputs is None:
            from poptGPIO.gpio_edges import EdgeInputs      # late: fcntl, Linux only
            make_inputs = EdgeInputs
        inputs = make_inputs()
    except Exception as ex:
        logger.error(LOG_TAG + f"edge input: not available: {ex!r}")
        return None
    port_pin = {}
    for port_id, g in wanted.items():
        why = pin_conflicts(g['pin'], port_id, pins, dw_pins, popt_pins)
        if why:
            logger.error(LOG_TAG + f"edge input: port {port_id}: GPIO {g['pin']} refused ({', '.join(why)})")
            continue
        try:
            source = inputs.add(g['pin'], g['active_low'], g['debounce_ms'], g['hold_ms'])
        except Exception as ex:
            logger.error(LOG_TAG + f"edge input: port {port_id}: {ex!r}")
            source = None
        if source is not None:
            port_pin[port_id] = g['pin']
    if not port_pin:
        inputs.stop(0.1)
        return None
    inputs.start()
    _service = EdgeService(inputs, port_pin)
    return _service


def get_edge_inputs() -> Optional[EdgeService]:
    return _service


def edge_busy_s(port_id) -> Optional[float]:
    """ for port.channel_busy_s() with parm_dcd_source 'gpio' (DEV-TNC): None without the service """
    svc = _service
    return svc.busy_s(port_id) if svc is not None else None


def stop_edge_inputs(timeout: float = 2.0):
    """ At the end, in the step 'GPIO' (before the ports): every line is released """
    global _service
    svc, _service = _service, None
    if svc is None:
        return
    try:
        svc.stop(timeout)
    except Exception as ex:
        logger.error(LOG_TAG + f"edge input: stop: {ex!r}")
