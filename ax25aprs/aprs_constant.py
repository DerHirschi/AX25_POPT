APRS_SW_ID                  = f"APZPOP"  # TODO get SW ID
APRS_TRACER_COMMENT         = "PoPT-Tracer"
APRS_INET_PORT_ID           = 'I-NET'
APRS_CQ_ADDRESSES           = ['ALL', 'QST', 'CQ']
# addressees that are no station (APRS Protocol Reference 1.0.1 ch. 14, aprs_bulletins.md 12.1): bulletins BLN0-9,
# announcements BLNA-Z, group bulletins BLNn<group>, weather service bulletins NWS-/SKY/CWA/BOM. A user message
# (ACHAT) never goes to them, and no message to them is sent with a message number (no ack ever comes, the retry
# spooler would repeat it). Bulletins go out only through the bulletin sender (ABTX and its limits).
APRS_SPECIAL_ADDRESSEE_PREFIXES = ('BLN', 'NWS', 'SKY', 'CWA', 'BOM')


def is_special_addressee(addressee) -> bool:
    """ True for a bulletin, announcement or weather service addressee (see above) """
    return str(addressee or '').strip().upper().startswith(APRS_SPECIAL_ADDRESSEE_PREFIXES)


APRS_POS_BEACON_COMMENT_MAX = 40
APRS_IGATE_RATE_LIMIT       = 30 # Max 30 Pakete/Min an IS
# IS -> RF gating is locked until it is rebuilt to the spec (round A3); the setting
# 'igate_is_to_rf' has no effect while this is False.
APRS_IGATE_IS_TO_RF_ALLOWED = False
# aprs_state(): recount the enabled beacons at most every n seconds (config can change without reinit)
APRS_STATE_BEACON_RECOUNT   = 10
# Runtime store (data/aprs_runtime.popt, Autosave V2 S2): copy tracer/messages into it every n s,
# retention of the node/IGate tables every n s
APRS_RUNTIME_SYNC_INTERVAL  = 300
APRS_RUNTIME_PURGE_INTERVAL = 3600
# Formats only the PoPT fallback parser (aprs_is_override.parse) understands.
# Receive/display only: such packets are never digipeated or gated.
APRS_FALLBACK_FORMATS       = ('igate', 'telemetry')    # 'telemetry': T# reports (PRIO 37 B1)
APRS_SW_ID_TAP = {
    # Deine Original-Einträge (leicht korrigiert/ergänzt)
    APRS_SW_ID: 'PoPT - Python other Packet Terminal',
    # Häufige weitere Software & Geräte
    'APDW':     'DireWolf (Software Soundcard TNC von WB2OSZ)',  # APDWxx = DireWolf + Version
    'APC':      'APRS/CE (Windows CE / Pocket PC)',  # APCxxx
    'APD':      'Linux aprsd server (älter) / diverse D-Star/Digi-Geräte',  # APDxxx (mehrdeutig)
    'APE':      'PIC-Encoder / Telemetrie-Geräte (z. B. Balloon-Tracker)',  # APExxx

    'APU':      'UI-View32 (sehr verbreitetes Windows-Programm von G4IDE)',
    'APW':      'WinAPRS (von den Sproul-Brüdern)',
    'APX':      'Xastir (Linux/Unix APRS-Client)',
    'APR':      'APRSdos (Original von WB4APR)',
    'APS':      'APRS+SA (von KH2Z)',
    'APO':      'APRSdroid (Android-App)',
    'APDR':     'APRSdroid (genauer Prefix)',
    'APJ':      'YAAC (Yet Another APRS Client) oder jAPRSIgate',
    'APF':      'aprs.fi iOS App (iPhone/iPad)',
    'APK':      'Kenwood TH-D7 / D700 / D710 / D72 etc. (Handfunkgeräte)',
    'APY':      'Yaesu FT1D / FT2D / FT3D / FT5D etc.',
    'API':      'ICOM D-Star Geräte',
    'APT':      'Byonics TinyTrak (Tracker)',
    'APN':      'PacComm TNC / diverse Hardware-TNCs',
    'APZ':      'Experimentelle Software / 6-Zeichen-Gridsquare',

    # Weitere nützliche / moderne Einträge
    'APLO':     'LoRa KISS TNC/Tracker (z. B. SQ9MDD)',
    'APLS':     'SARIMESH (Such- und Rettungs-Mesh)',
    'APATAR':   'ATA-R APRS Digipeater',
    'APDIGI':   'Digipeater ON (z. B. bei Satelliten oder QIKCOM)',
    'APESPG':   'ESP32/ESP8266 SmartBeacon / APRS-IS Client',
    'APESPW':   'ESP Weather Station',

    # Generische / alte
    'APRS':     'Generisches APRS (Fallback)',
    'BEACON':   'Altes Beacon-Format (nicht software-spezifisch)',
}