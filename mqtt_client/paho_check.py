"""
PRIO 107 (DEV-Web/berichte/SKIZZE_MQTT_HA.md §0/§2): is paho-mqtt there, and new enough? paho is optional at run
time - without it PoPT runs as before and the setup check says so (wz_ck_mqtt_no_paho / wz_ck_mqtt_paho_old).
Built against paho-mqtt 2.1.0, the last release for Python 3.8 (2.2 needs 3.9); only the 2.x API
(CallbackAPIVersion.VERSION2). This module only looks: it opens no socket. Tk-free.
"""
import importlib

PAHO_OK = 'ok'
PAHO_MISSING = 'no_paho'
PAHO_OLD = 'paho_old'
MIN_VERSION = (2, 1)


def _version_tuple(text) -> tuple:
    parts = []
    for part in str(text or '').split('.')[:3]:
        digits = ''.join(ch for ch in part if ch.isdigit())
        if not digits:
            break
        parts.append(int(digits))
    return tuple(parts)


def paho_state(importer=importlib.import_module) -> str:
    """ PAHO_OK, PAHO_MISSING or PAHO_OLD (1.x, or 2.0 without the 2.1 API). Never raises. """
    try:
        package = importer('paho.mqtt')
        client = importer('paho.mqtt.client')
    except ImportError:
        return PAHO_MISSING
    except Exception:       # noqa: BLE001 - a broken installation counts as missing (nothing to connect with)
        return PAHO_MISSING
    if not hasattr(client, 'CallbackAPIVersion') or _version_tuple(getattr(package, '__version__', '')) < MIN_VERSION:
        return PAHO_OLD
    return PAHO_OK
