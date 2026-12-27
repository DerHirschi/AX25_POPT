"""
Schema of the config section 'mqtt_cfg' (cfg/mqtt_cfg.py, PRIO 107: MQTT client and Home Assistant discovery).
Local only (LOCAL_ONLY_SECTIONS): broker login, an endpoint data goes to, commands from outside. The settings page
(DEV-GUI-2) waits for the user decision N195.
"""
from cfg.mqtt_cfg import (CLIENT_ID_MAX, ENTITY_GROUPS, HOST_MAX, INTERVAL_RANGE, PASS_MAX, PATH_MAX, PORT_RANGE,
                          PREFIX_MAX, USER_MAX)
from cfg.schema import P

OWNER = 'DEV-Web'

GROUPS = {
    'mqtt':          ('MQTT', 'MQTT'),
    'mqtt.ha':       ('Home Assistant', 'Home Assistant'),
    'mqtt.commands': ('Befehle von Home Assistant', 'Commands from Home Assistant'),
}

# group: (label DE/EN, help DE/EN); same keys as ENTITY_GROUPS (test)
ENTITY_TEXTS = {
    'status':   (('Status', 'Status'), ('Verfügbarkeit, Version, Laufzeit, Zahl der Verbindungen.',
                                        'Availability, version, uptime, number of connections.')),
    'ports':    (('Ports', 'Ports'), ('Je Port: läuft oder nicht, Verbindungen. Ohne Adressen.',
                                      'Per port: running or not, connections. No addresses.')),
    'stations': (('Stationen', 'Stations'),
                 ('Je eigene Station: mit wem verbunden. Calls anderer Stationen gehen dann an den Broker.',
                  'Per own station: connected to whom. Calls of other stations then go to the broker.')),
    'sensors':  (('Sensoren', 'Sensors'), ('1-Wire, BME280 und Systemwerte.', '1-Wire, BME280 and system values.')),
    'gpio_in':  (('GPIO-Eingänge', 'GPIO inputs'), ('Die eingerichteten GPIO-Eingänge.', 'The set up GPIO inputs.')),
    'gpio_out': (('GPIO-Ausgänge (Schalter)', 'GPIO outputs (switches)'),
                 ('Nur Ausgänge, die je Pin für MQTT freigegeben sind.', 'Only outputs released for MQTT per pin.')),
    'alarms':   (('Alarme', 'Alarms'), ('Die Alarmausgänge und die Zahl offener Security-Hinweise.',
                                        'The alarm outputs and the number of open security notices.')),
    'notify':   (('Nachricht an den Sysop', 'Message to the sysop'),
                 ('Home Assistant schreibt einen Text ins Sysop-Fenster, markiert mit „MQTT:“.',
                  'Home Assistant writes a text into the sysop window, marked "MQTT:".')),
}

ENTRIES = [
    P('mqtt_cfg.enabled', 'mqtt', ('MQTT an', 'MQTT on'),
      ('Verbindet PoPT mit einem MQTT-Broker. Braucht paho-mqtt 2.1. Ab Werk aus.',
       'Connects PoPT to an MQTT broker. Needs paho-mqtt 2.1. Off by default.'), 'bool', owner=OWNER),
    P('mqtt_cfg.host', 'mqtt', ('Broker', 'Broker'), ('Name oder IP-Adresse des Brokers.',
                                                      'Name or IP address of the broker.'),
      'host', max_len=HOST_MAX, owner=OWNER),
    P('mqtt_cfg.port', 'mqtt', ('Port', 'Port'), ('1883 ohne, 8883 mit TLS.', '1883 without, 8883 with TLS.'),
      'int', range=PORT_RANGE, owner=OWNER),
    P('mqtt_cfg.tls', 'mqtt', ('TLS', 'TLS'),
      ('Verschlüsselt; das Zertifikat des Brokers wird immer geprüft, samt Name. Ohne TLS gehen Passwort und '
       'Daten im Klartext durchs Netz.',
       'Encrypted; the certificate of the broker is always checked, with its name. Without TLS password and data '
       'go through the network in plain text.'), 'bool', owner=OWNER),
    P('mqtt_cfg.tls_ca', 'mqtt', ('CA-Datei', 'CA file'),
      ('Eigene CA für den Broker; leer = die CAs des Systems.', 'Own CA for the broker; empty = the CAs of the system.'),
      'path', max_len=PATH_MAX, owner=OWNER),
    P('mqtt_cfg.user', 'mqtt', ('Benutzer', 'User'),
      ('Benutzername am Broker; leer = ohne Anmeldung. Ohne TLS geht er im Klartext durchs Netz.',
       'User name at the broker; empty = no login. Without TLS it goes through the network in plain text.'),
      'str', max_len=USER_MAX, owner=OWNER),
    P('mqtt_cfg.mqtt_pass', 'mqtt', ('Passwort', 'Password'),
      ('Passwort am Broker: wird nie angezeigt, nur „gesetzt“; „Ändern …“ fragt verdeckt. Ein eigenes Passwort '
       'nur für MQTT vergeben.',
       'Password at the broker: never shown, only "set"; "Change …" asks hidden. Give MQTT a password of its own.'),
      'str', max_len=PASS_MAX, secret=True, owner=OWNER),
    P('mqtt_cfg.client_id', 'mqtt', ('Client-ID', 'Client ID'),
      ('Leer = popt-<Rufzeichen>-<Zufall>, einmal erzeugt. Höchstens 23 Zeichen.',
       'Empty = popt-<call>-<random>, made once. At most 23 characters.'), 'str', max_len=CLIENT_ID_MAX, owner=OWNER),
    P('mqtt_cfg.prefix', 'mqtt', ('Topic-Präfix', 'Topic prefix'),
      ('Leer = popt/<Rufzeichen>. Zwei PoPT am selben Broker brauchen verschiedene Präfixe.',
       'Empty = popt/<call>. Two PoPT at the same broker need different prefixes.'), 'str', max_len=PREFIX_MAX,
      owner=OWNER),
    P('mqtt_cfg.discovery', 'mqtt.ha', ('Discovery an', 'Discovery on'),
      ('Meldet die Entitäten bei Home Assistant an und räumt sie beim Abschalten wieder ab.',
       'Announces the entities to Home Assistant and removes them again when switched off.'), 'bool', owner=OWNER),
    P('mqtt_cfg.discovery_prefix', 'mqtt.ha', ('Discovery-Präfix', 'Discovery prefix'),
      ('Topic-Anfang, unter dem Home Assistant die Geräte sucht; ab Werk homeassistant. Nur ändern, wenn Home '
       'Assistant anders eingestellt ist.',
       'Topic start under which Home Assistant looks for devices; default homeassistant. Change it only if '
       'Home Assistant is set up differently.'),
      'str', max_len=PREFIX_MAX, owner=OWNER),
    P('mqtt_cfg.publish_interval_s', 'mqtt.ha', ('Intervall', 'Interval'),
      ('Zustände höchstens so oft; Änderungen von Ports, GPIO und Alarmen sofort.',
       'States at most this often; changes of ports, GPIO and alarms at once.'), 'int', range=INTERVAL_RANGE,
      unit='s', owner=OWNER),
    P('mqtt_cfg.commands', 'mqtt.commands', ('Befehle annehmen', 'Accept commands'),
      ('Wer Zugang zum Broker hat, kann diese Aktionen auslösen. Nur am PoPT-Rechner einschaltbar.',
       'Whoever has access to the broker can trigger these actions. Can be switched on only at the PoPT computer.'),
      'bool', owner=OWNER),
] + [P(f'mqtt_cfg.entities.{name}', 'mqtt.ha', ENTITY_TEXTS[name][0], ENTITY_TEXTS[name][1], 'bool', owner=OWNER)
     for name in ENTITY_GROUPS]
