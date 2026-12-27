# == Protokoll
####################################################################################
PRP_SW_RESTR             = 'PoPT'       # Software restriction
PRP_VER_RESTR            = '2.123.20'   # Version restriction - Allgemein
PRP_VER_RESTR_HANDSHAKE  = '2.123.24'   # Version restriction - Handshake
PRP_VER_LOG_STREAM       = '2.127.15'   # Ab dieser PoPT-Version: Log-Stream (OPT 28, log_*-States). VER beim Release >= setzen!
PRP_VER_ADM_SIG          = '2.127.15'   # Ab dieser PoPT-Version: signierte Admin-Anfragen (ADMIN-FLAG Bit 7). ai-dev 2.127.14 kann es nicht!
PRP_VER_ADMIN            = '2.127.12'   # Ab dieser Version beantwortet die Gegenstation Admin-Anfragen (2.127.11 und das frühe 2.127.12 schweigen, kein NACK; Spec 61c2a546)
# PRIO 91 S3e: ab dieser Version OPT 29 (User-DB-Sync UDS1). Platzhalter, den Wert setzt die Koordination
PRP_VER_USERDB_SYNC      = '2.127.82'
PRP_VER_UDS1_Z3          = '2.127.85'   # UDS1 z=3 from this version on (R67, PRP>USERDB-13)
PRP_VER_STAT_TEXT        = '2.127.60'   # B3 (spec c570aeb8): ab dieser Version nimmt die Gegenstation die fünf Stationstexte per SET_CONFIG an (R42 = 2.127.59, R43 = 2.127.60, KOORDINATION 22.12.)
# PRIO 104 (spec D.13): sub-op 18 SHELL from this version on. Placeholder, the coordination sets it with the VER
PRP_VER_SHELL            = '99.0.0'
####################################################################################
PRP_FLAG  = b'\x8D\x81'      # PRP Flag
####################################################################################
# ESC & END Flags
PRP_FEND  = b'\x8D'
PRP_FESC  = b'\x8F'
PRP_TFEND = b'\x92'
PRP_TFESC = b'\x9B'

PRP_FESC_TFEND = b''.join([PRP_FESC, PRP_TFEND])    # "FEND is sent as FESC, TFEND"  /  0x8D is sent as 0x8F 0x92
PRP_FESC_TFESC = b''.join([PRP_FESC, PRP_TFESC])    # "FESC is sent as FESC, TFESC"  /  0x8F is sent as 0x8F 0x9B
####################################################################################
# OPT-ID ≥ 20
# L4
PRP_OPT_20              = 20 # Handshake
PRP_OPT_21              = 21 # PRP-Frame Abort
PRP_OPT_DISCO           = 22 # Connection (soft)Disco
PRP_OPT_LOGIN_REQ       = 23 # Login Request
PRP_OPT_LOGIN_RESP      = 24 # Login Response
PRP_OPT_LOGOUT          = 25 # Logout
PRP_OPT_STATE_UPDATE    = 26 # State Update > PRP Einstellungen/Zustände ändern
PRP_OPT_PRP_ADMIN       = 27 # PRP-Admin
PRP_OPT_LOG_STREAM      = 28 # Log-Stream (Server -> Client, kein ACK, Stream-Queue)
PRP_OPT_USERDB_SYNC     = 29 # User-DB-Sync UDS1 (beide Richtungen, eine UDS1-Nachricht je Frame, kein ACK)
PRP_USERDB_SYNC_MAX     = 4096  # one UDS1 message per OPT 29 frame, at most 4 KiB (userdb_sync.md 5.1)
PRP_USERDB_SYNC_WIRE_MAX = 2048  # KOORDINATION 25.12.: an OPT 29 frame on the wire (head + escaping) at most 2 KiB
# 30er-Bereich reserviert für L3
PRP_OPT_L3_SYN          = 30  # Layer 3 SYN
PRP_OPT_L3_ACK          = 31  # Layer 3 ACK
PRP_OPT_L3_FIN          = 32  # Layer 3 FIN
PRP_OPT_L3_RST          = 33  # Layer 3 Reset
PRP_OPT_L3_ERROR        = 34  # Layer 3 ERROR
PRP_OPT_L3_DATA         = 39  # Layer 3 PRP-Daten
# PRP Spezifisch
PRP_OPT_ESC_CLI         = 62 # Payload wird an CLI durchgereicht
PRP_OPT_PRP_BATCH       = 63 # PRP-Frame Batch processing
####################################################################################
# ACK / Response
PRP_DONT_ACK = (PRP_OPT_DISCO, PRP_OPT_LOGIN_REQ, PRP_OPT_LOGIN_RESP, PRP_OPT_20, PRP_OPT_21, PRP_OPT_PRP_ADMIN)
PRP_ACK      = b'O'
PRP_NACK     = b'F'
PRP_IS_ACK   = lambda payload: True if payload == PRP_ACK else False
# OPT-IDs, deren TX-Meta (org-len, comp-len) für Statusanzeigen gemerkt wird.
# Monitor-/Batch-/Ctrl-Frames dürfen die CLI-ESC/Admin-Anzeige nicht überschreiben.
PRP_TX_META_OPT_IDS = (PRP_OPT_ESC_CLI, PRP_OPT_PRP_ADMIN)

####################################################################################
# PRP-ABORT Frame.
PRP_ABORT_FRAME = b'\x8d\x81\x15\x00\x00\x0fd' # Verwirft teilweise empfangenen PRP-Frame, wenn PRP-ABORT im Datenstrom gefunden
####################################################################################
# OPT Tab für Monitor
PRP_CTL_TAB = {
                20: 'Handshake',
                21: 'ABORT',            # Bricht angefangenen RX-Frame ab / löscht Rest-Buffer
                22: 'Disconnect',
                23: 'Login REQ',
                24: 'Login RESP',
                25: 'Logout',
                26: 'State Update',
                27: 'PRP-Admin',
                28: 'Log-Stream',
                29: 'User-DB-Sync',
                30: 'L3-SYN',
                31: 'L3-ACK',
                32: 'L3-FIN',
                33: 'L3-RST',
                34: 'L3-ERROR',
                39: 'L3-Data',
                62: 'CLI-ESC',
                63: 'BATCH',
               }
####################################################################################
# Response (GUI Handling)
PRP_RM_RESP_LOGIN   = 'rsp_login'   # Remote Login OK
PRP_RM_RESP_LOGOUT  = 'rsp_logout'  # Remote Login FAILED | Logout
####################################################################################
# Parameter
PRP_BATCH_MAX_PAY  = 1024   # Max Raw-Data(PRP-Frames size) Threshold for Batch
PRP_FRAME_OVERHEAD = 7      # Flag(2) + OPT(1) + LEN(2) + CRC(2)
PRP_ESC_MIN_GAIN   = 16     # CLI-ESC: so viele Bytes muss das Frame kürzer sein als der Klartext
PRP_BATCH_MIN_PACK = 4      # Min PRP-Frames to send as Batch

####################################################################################
# L3 Stuff
PRP_L3_PRIO_TAB = {
    # Wenn nicht vorhanden , default = True
}


# == PRP Remote FNC
PRP_FNC_PRP_ADMIN  = 'prp_admin'    # PRP-Admin Fnc
# PRIO 17 P4: fetch the log files remotely. Own right on top of prp_admin + login: the level 'admin' gets it
# through 'all', a custom right per call must name it (or 'all').
PRP_FNC_LOG_DL     = 'prp_log_dl'
# PRIO 91 S3e: user DB sync over OPT 29. Own right, level admin (through 'all'); needs the PRP login.
PRP_FNC_USERDB_SYNC = 'userdb_sync'
####################################################################################
# Wichtige PRP-Funktionen (erweiterbar!)
PRP_FNC_TAB = {
    'gui_rem_mon': 'Remote Monitor (Stream)',
    # 'cli_rem_mon': 'Remote Monitor (CLI-Stream)',
    'cli_esc': 'Komprimierter CLI-Stream',
    # == Kein PRP-State. Eintrag für POPT-Rechte-Manager
    PRP_FNC_PRP_ADMIN: 'PRP-Admin',
    PRP_FNC_LOG_DL: 'PRP-Admin: Logs holen (Log-Download)',
    PRP_FNC_USERDB_SYNC: 'User-DB-Sync (OPT 29)',
}

# Monitor decoder modes (prp_mon_decoder, shared by the GUI and CLI monitor; R62: here for the GUI option)
PRP_DEC_OFF   = 'off'      # wie früher: nur Kopfzeilen am Frame-Anfang
PRP_DEC_SHORT = 'short'    # Kurzzeilen, CLI-ESC-Klartext gekürzt (Standard)
PRP_DEC_FULL  = 'full'     # alles, was lesbar ist
PRP_DEC_MODES = (PRP_DEC_OFF, PRP_DEC_SHORT, PRP_DEC_FULL)
