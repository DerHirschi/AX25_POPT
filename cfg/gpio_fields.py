"""
Field names of a gpio_cfg pin entry that decide what the remote GPIO and MQTT may do (R72, SECURITY>KOORDINATION-540
SOLL 3/6). One place for core/ui_port/net_admin (remote admin) and cfg/cfg_transfer (config import): no import of
anything, so every module reaches it without an import cycle. Standard library only, Python >= 3.8.

    GPIO_RELEASE_SWITCHES   a pin is released while one of them is on (any value but False; left out = off)
    GPIO_LINE_FIELDS        the line of a pin: while it is released, a change moves the release to another line or
                            turns an input into a switchable output - only at the core's computer
    gpio_released(conf)     the pin entry has a release switch on
"""

GPIO_RELEASE_SWITCHES = frozenset({'remote_read', 'remote_set', 'mqtt_read', 'mqtt_switch'})
GPIO_LINE_FIELDS = frozenset({'pin', 'pin_dir_in', 'value', 'polarity_high', 'task_name', 'reset_on_close'})


def gpio_released(conf) -> bool:
    """ True if the pin entry (a dict) has a release switch on; fail closed: an entry of another shape counts as
    released """
    if not isinstance(conf, dict):
        return True
    return any(conf.get(key, False) is not False for key in GPIO_RELEASE_SWITCHES)


__all__ = ['GPIO_RELEASE_SWITCHES', 'GPIO_LINE_FIELDS', 'gpio_released']
