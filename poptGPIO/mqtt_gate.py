"""
R72 PRIO 107 step 5: GPIO over MQTT, the GPIO side (DEV-Web builds the MQTT side: discovery, cmd/gpio_out/<pin>,
rate limits, the audit and the report to Security). A thin layer on poptGPIO.remote_gpio: the same checks as
remote_set (edge_service.remote_conflicts with the live state, 'unknown', taken_despite, BCM 0/1, 1-Wire, DCD,
Dire Wolf, automation), the same write (GpioWorker.write_until: the hardware thread ends the time itself), only the
release flag and the time limit are its own (sketch Q2). Tk-free, nothing Linux-only at import.

    pins(core) -> [{'pin', 'name', 'out', 'switchable', 'value', 'why'}]     the released pins (discovery, state)
    set(core, pin, on) -> (ok, reason)                                      switch one output; never raises

Settings per pin entry in gpio_cfg (a local only section: switched on only at the core's computer):

    mqtt_read    False   the pin is offered over MQTT (state, binary_sensor for an input)
    mqtt_switch  False   the output may be switched over MQTT (only exactly True; with mqtt_read)
    mqtt_max_s   0       longest time away from the start value in seconds, 1..65535, required: 0 = not switchable
    mqtt_name    ''      name for the discovery (printable, at most 8 bytes UTF-8 like remote_name)

The start value 'value' is the rest value: after mqtt_max_s, after a change of the collision inputs and after a
restart the pin goes back to it. ON = logical 1 (polarity of the pin applied), OFF = logical 0; a command to the
rest value ends the time.

Reasons of set(), a fixed set (DEV-Web reports refusals as mqtt_cmd_denied): 'ok', 'bad_value', 'not_set_up',
'not_allowed' (mqtt_switch/mqtt_read not exactly True, mqtt_max_s missing or 0, an input), 'unknown' (live state
not readable), 'alt' (ALT function), 'conflict' (every other reason of the checks), 'no_worker' (no GPIO part),
'busy' (the hardware thread did not answer in 2 s), 'hw_error'. The caller writes the audit; this module logs
only technically. set() may wait up to 2 s for the hardware thread: call it from a worker thread, not from the
MQTT network thread.
"""
import logging
from collections.abc import Mapping

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from poptGPIO.remote_gpio import _bcm, clean_name, get_remote_gpio
from prp.prp_gpio import proto as P

LOG_TAG = 'poptGPIO mqtt: '

MQTT_PIN_DEFAULTS = dict(mqtt_read=False, mqtt_switch=False, mqtt_max_s=0, mqtt_name='')
REASONS = ('ok', 'bad_value', 'not_set_up', 'not_allowed', 'unknown', 'alt', 'conflict', 'no_worker', 'busy',
           'hw_error')


def mqtt_pin_cfg(pin_conf) -> dict:
    """ the MQTT keys of one gpio_cfg pin entry, read fail closed: only exactly True releases, an unreadable
        time limit is 0 (not switchable) """
    conf = pin_conf if isinstance(pin_conf, Mapping) else {}
    max_s = conf.get('mqtt_max_s')
    max_s = max_s if type(max_s) is int and 0 < max_s <= P.U16_MAX else 0
    read = conf.get('mqtt_read') is True
    return dict(mqtt_read=read, mqtt_switch=read and conf.get('mqtt_switch') is True, mqtt_max_s=max_s,
                mqtt_name=clean_name(conf.get('mqtt_name')))


def _reason(why) -> str:
    """ the fixed reason of set() for the reasons of the checks """
    if 'not_set_up' in why:
        return 'not_set_up'
    if 'unknown' in why:
        return 'unknown'
    if 'alt' in why:
        return 'alt'
    return 'conflict'


def _gate(core):
    try:
        return get_remote_gpio(core)
    except Exception as ex:         # no GPIO part or not started: nothing to switch
        log_throttled(logger, logging.WARNING, ('mqtt_gate_gpio',),
                      LOG_TAG + f"GPIO part not reachable ({type(ex).__name__})")
        return None


def _logical(entry, pin_conf):
    raw = entry.get('level') if isinstance(entry, Mapping) else None
    if raw is None:
        return None
    return int(bool(raw) if pin_conf.get('polarity_high', 1) else not bool(raw))


def pins(core) -> list:
    """ the pins released for MQTT (mqtt_read exactly True), sorted by BCM:
        {'pin': int, 'name': str, 'out': bool, 'switchable': bool, 'value': 0|1|None, 'why': [reasons]}.
        switchable = mqtt_switch, mqtt_max_s > 0, an output and no reason of the checks. Never raises;
        no GPIO part: [] """
    gate = _gate(core)
    if gate is None:
        return []
    out = []
    try:
        gpio_cfg = gate.gpio.get_gpio_conf() or {}
        snap = gate.gpio.get_snapshot() or {}
        seen = {}                   # pin -> entry name (the module's own set() is the switch)
        for name, conf in sorted(gpio_cfg.items()) if isinstance(gpio_cfg, Mapping) else ():
            if not str(name).startswith('pin_') or not isinstance(conf, Mapping):
                continue
            pin, mq = _bcm(conf), mqtt_pin_cfg(conf)
            if pin is None or not mq['mqtt_read'] or pin in seen:
                continue
            seen[pin] = name
            is_out = not conf.get('pin_dir_in')
            why = []
            if is_out and mq['mqtt_switch']:
                why = list(gate.way_check(pin)[1])
                if not mq['mqtt_max_s']:
                    why.insert(0, 'not_allowed')
            out.append(dict(pin=pin, name=mq['mqtt_name'], out=is_out,
                            switchable=bool(is_out and mq['mqtt_switch'] and not why), value=_logical(snap.get(pin),
                                                                                                    conf), why=why))
    except Exception as ex:         # never into the MQTT side: an empty list offers nothing
        logger.error(LOG_TAG + f"pins not read ({type(ex).__name__}: {ex})")
        return []
    return sorted(out, key=lambda d: d['pin'])


def set(core, pin, on):     # noqa: A001 - the name DEV-Web builds against (WEB>DIREWOLF-1)
    """ switch one output: on True = logical 1, False = logical 0. Checks everything again (never trusts the
        caller's data). -> (ok, reason) with a reason of REASONS; never raises """
    if type(on) is not bool or type(pin) is not int or not 0 <= pin < P.PIN_COUNT:
        return False, 'bad_value'
    gate = _gate(core)
    if gate is None:
        return False, 'no_worker'
    try:
        conf, why = gate.way_check(pin)
        if conf is None:
            return False, 'not_set_up'
        mq = mqtt_pin_cfg(conf)
        if not mq['mqtt_switch'] or not mq['mqtt_max_s'] or conf.get('pin_dir_in'):
            return False, 'not_allowed'
        if why:
            log_throttled(logger, logging.WARNING, ('mqtt_gate_conflict', pin),
                          LOG_TAG + f"pin {pin}: refused, held by {', '.join(why)}")
            return False, _reason(why)
        rest = int(bool(conf.get('value', False)))
        value = int(on)
        try:
            result, _level = gate.way_write(pin, value, None if value == rest else float(mq['mqtt_max_s']))
        except TimeoutError:
            return False, 'busy'
        return (True, 'ok') if result == P.R_DONE else (False, 'hw_error')
    except Exception as ex:         # never into the MQTT side
        logger.error(LOG_TAG + f"pin {pin}: not switched ({type(ex).__name__}: {ex})")
        return False, 'hw_error'


__all__ = ['pins', 'set', 'mqtt_pin_cfg', 'MQTT_PIN_DEFAULTS', 'REASONS']
