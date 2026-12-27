"""
R72 PRIO 107 step 5: GPIO over MQTT, the GPIO side (DEV-Web builds the MQTT side: discovery, cmd/gpio_out/<pin>,
rate limits, the audit and the report to Security). A thin layer on poptGPIO.remote_gpio: the same checks as
remote_set (edge_service.remote_conflicts with the live state, 'unknown', taken_despite, BCM 0/1, 1-Wire, DCD,
Dire Wolf, automation), the same write (GpioWorker.write_until: the hardware thread ends the time itself), only the
release flag and the time limit are its own (sketch Q2). Tk-free, nothing Linux-only at import.

    pins(core) -> [{'pin', 'name', 'out', 'switchable', 'value', 'on', 'why'}]   released pins (discovery, state)
    set(core, pin, on) -> (ok, reason)                                      switch one output; never raises
    release_all(core) -> [(pin, outcome)]       MQTT switched off: every running MQTT time ends NOW (REST)

Settings per pin entry in gpio_cfg (a local only section: switched on only at the core's computer):

    mqtt_read    False   the pin is offered over MQTT (state, binary_sensor for an input)
    mqtt_switch  False   the output may be switched over MQTT (only exactly True; with mqtt_read)
    mqtt_max_s   0       longest time away from the start value in seconds, 1..65535, required: 0 = not switchable
    mqtt_name    ''      name for the discovery (printable, at most 8 bytes UTF-8 like remote_name)

The start value 'value' is the rest value: after mqtt_max_s, after a change of the collision inputs and after a
restart the pin goes back to it. ON = away from the rest value for at most mqtt_max_s, OFF = the rest value (ends
the time). OFF on a pin that is not (or no longer) switchable writes only while the running time of exactly this
pin was started over MQTT - then REST, as at the end of the time - else not_allowed without a write
(SECURITY>DIREWOLF-17).

Reasons of set(), a fixed set (DEV-Web reports refusals as mqtt_cmd_denied): 'ok', 'bad_value', 'not_set_up',
'not_allowed' (mqtt_switch/mqtt_read not exactly True, mqtt_max_s missing or 0, an input), 'unknown' (live state
not readable), 'alt' (ALT function), 'conflict' (every other reason of the checks), 'no_worker' (no GPIO part),
'busy' (the hardware thread did not answer in 2 s, or ON less than MIN_GAP_S after the last switch of the
pin over MQTT: wear, SECURITY>KOORDINATION-540 K10 - OFF is never held back), 'hw_error'. The caller writes
the audit; this module logs only technically. set() may wait up to 2 s for the hardware thread: call it from a
worker thread, not from the MQTT network thread.
"""
import logging
from collections.abc import Mapping

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from poptGPIO.remote_gpio import _bcm, clean_name, get_remote_gpio
from prp.prp_gpio import proto as P

LOG_TAG = 'poptGPIO mqtt: '
WAY = 'mqtt'
MIN_GAP_S = 5.0                 # ON at most every 5 s per pin over MQTT (relays; OFF always goes)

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
        {'pin': int, 'name': str, 'out': bool, 'switchable': bool, 'value': 0|1|None, 'on': bool|None,
        'why': [reasons]}. out only for an output with mqtt_switch exactly True (another output is offered as a
        state only, SECURITY>DIREWOLF-17); value = logical level, on = away from the rest value. switchable =
        out, mqtt_max_s > 0 and no reason of the checks. Never raises; no GPIO part: [] """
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
            is_out = not conf.get('pin_dir_in') and mq['mqtt_switch']
            why = []
            if is_out:
                why = list(gate.way_check(pin, fresh=False)[1])     # every 5 s: no process per pin
                if not mq['mqtt_max_s']:
                    why.insert(0, 'not_allowed')
            value = _logical(snap.get(pin), conf)
            rest = conf.get('value', False)
            on = None if value is None or rest is None else value != int(bool(rest))
            out.append(dict(pin=pin, name=mq['mqtt_name'], out=bool(is_out), switchable=bool(is_out and not why),
                            value=value, on=on, why=why))
    except Exception as ex:         # never into the MQTT side: an empty list offers nothing
        logger.error(LOG_TAG + f"pins not read ({type(ex).__name__}: {ex})")
        return []
    return sorted(out, key=lambda d: d['pin'])


def _write(gate, pin, value, dur_s):
    try:
        result, _level = gate.way_write(pin, value, dur_s, WAY)
    except TimeoutError:
        return False, 'busy'
    return (True, 'ok') if result == P.R_DONE else (False, 'hw_error')


def set(core, pin, on):     # noqa: A001 - the name DEV-Web builds against (WEB>DIREWOLF-1)
    """ switch one output: on True = away from the rest value for mqtt_max_s, False = the rest value. Checks
        everything again (never trusts the caller's data). -> (ok, reason) with a reason of REASONS; never raises """
    if type(on) is not bool or type(pin) is not int or not 0 <= pin < P.PIN_COUNT:
        return False, 'bad_value'
    gate = _gate(core)
    if gate is None:
        return False, 'no_worker'
    try:
        with gate.way_lock():           # check and write in one lock (SECURITY>DIREWOLF-18 KANN 1)
            return _switch(gate, pin, on)
    except Exception as ex:         # never into the MQTT side
        logger.error(LOG_TAG + f"pin {pin}: not switched ({type(ex).__name__}: {ex})")
        return False, 'hw_error'


def _switch(gate, pin, on):
    conf, why = gate.way_check(pin)
    if conf is None:
        return False, 'not_set_up'
    mq = mqtt_pin_cfg(conf)
    rest = conf.get('value', False)
    allowed = mq['mqtt_switch'] and mq['mqtt_max_s'] and not conf.get('pin_dir_in')
    if not on and (not allowed or why):
        if rest is None or not gate.way_running(pin, WAY):
            return False, 'not_allowed'             # OFF on a pin not ours: never a write
        return _write(gate, pin, int(bool(rest)), None)     # our time runs: REST, as at its end
    if not allowed:
        return False, 'not_allowed'
    if why:
        log_throttled(logger, logging.WARNING, ('mqtt_gate_conflict', pin),
                      LOG_TAG + f"pin {pin}: refused, held by {', '.join(why)}")
        return False, _reason(why)
    rest = int(bool(rest))
    if not on:
        return _write(gate, pin, rest, None)
    since = gate.way_since_on(pin, WAY)
    if since is not None and since < MIN_GAP_S:
        log_throttled(logger, logging.WARNING, ('mqtt_gate_gap', pin),
                      LOG_TAG + f"pin {pin}: ON again within {MIN_GAP_S:g} s refused")
        return False, 'busy'
    return _write(gate, pin, 1 - rest, float(mq['mqtt_max_s']))


def release_all(core) -> list:
    """ SECURITY>KOORDINATION-540 SOLL 4: MQTT is switched off (bridge stopped, commands off) - every running
        time started over MQTT ends now with REST. -> [(pin, outcome)] for the caller's audit, outcome 'ok',
        'hw_error' or 'busy' (the end stays due in the hardware thread); never raises """
    gate = _gate(core)
    if gate is None:
        return []
    try:
        return [(pin, outcome) for pin, _way, _call, outcome in gate.release_all(WAY)]
    except Exception as ex:         # never into the MQTT side
        logger.error(LOG_TAG + f"running times not ended ({type(ex).__name__}: {ex})")
        return []


__all__ = ['pins', 'set', 'release_all', 'mqtt_pin_cfg', 'MQTT_PIN_DEFAULTS', 'REASONS']
