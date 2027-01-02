from datetime import timedelta

from bbs.bbs_constant import automail_msg_conf
from cfg.constant import DEF_STAT_QSO_TX_COL, DEF_STAT_QSO_RX_COL, DEF_PORT_MON_TX_COL, DEF_PORT_MON_RX_COL, \
    DEF_PORT_MON_BG_COL, TNC_KISS_CMD, TNC_KISS_CMD_END, DEF_STAT_QSO_BG_COL, DEF_TEXTSIZE, TASK_TYP_BEACON, \
    TASK_TYP_MAIL, CLI_TYP_NO_CLI
from schedule.popt_sched import getNew_schedule_config
from cfg.aprs_srv_cfg import getNew_APRS_srv_cfg  # noqa: F401  (PRIO 74: config key 'aprs_srv')
from cfg.mail_srv_cfg import getNew_mail_srv_cfg as getNew_bbs_mail_servers_cfg  # noqa: F401  (BBS-126)


#######################################
# Log CFG
"""
def getNew_Log_cfg():
    return dict(
        log_level       = 'INFO',
        bbs_log_level   = 'INFO',
        log_to_console  = True
    )
"""
#######################################
# # Station CFG
def getNew_station_cfg():
    return dict(
        stat_parm_Call='NOCALL',
        stat_parm_Name='',
        stat_parm_cli=CLI_TYP_NO_CLI,
        # Optional Parameter. Overrides Port Parameter
        stat_parm_PacLen=0,  # Max Pac len
        stat_parm_MaxFrame=0,  # Max (I) Frames
        stat_parm_ansi=False,  # R83-2 D5: send ANSI (on = by the peer's A / user DB, fnc/ansi_strip), factory off
        stat_parm_qso_col_text_tx=DEF_STAT_QSO_TX_COL,
        stat_parm_qso_col_bg=DEF_STAT_QSO_BG_COL,
        stat_parm_qso_col_text_rx=DEF_STAT_QSO_RX_COL,
    )

#######################################
# Port CFG
# U2c B3 (DEV-Config CONFIG>TNC-2): factory values per port type, only for NEW ports (GUI, wizard, console).
# getNew_port_cfg() stays type free: it also fills missing keys of old configs. Import keeps the file values.
# R42: a new KISS port confirms its frames by the PTT lines of its managed Dire Wolf ('ptt',
# doc/protokolle/TX_BESTAETIGUNG.md); without a managed instance writing them ('-d o') it stays off by itself.
# B25 (R82, user decision 2026-12-29, KOORDINATION>AX25-99): channel access per type (TXD, persistence, slot time,
# tail in 10 ms units), sources in DEV-AX25/berichte/VORSCHLAG_TXD_JE_GERAETETYP_B25.md: KISS TCP as the Dire Wolf
# User Guide 9.2.15 (30/63/10/10), serial TNC and 6PACK the start values of the KISS spec (50/63/10) with tail 15.
# Kernel and AGWPE: none (the system / the AGW program sets them). Existing ports keep theirs (migration 0).
_ACCESS_KISSTCP = dict(parm_kiss_TXD=30, parm_kiss_Pers=63, parm_kiss_Slot=10, parm_kiss_Tail=10)
_ACCESS_SERIAL = dict(parm_kiss_TXD=50, parm_kiss_Pers=63, parm_kiss_Slot=10, parm_kiss_Tail=15)
PORT_TYPE_DEFAULTS = {
    'KISSTCP': dict(parm_kiss_send_init=False,      # KISS over TCP (Direwolf, soundmodem): no TNC init strings
                    parm_tx_confirm='ptt', **_ACCESS_KISSTCP),
    'KISSSER': dict(parm_tx_confirm='ptt', **_ACCESS_SERIAL),
    '6PACK': dict(_ACCESS_SERIAL),
}


def port_type_defaults(typ: str) -> dict:
    """ copy of the factory values of a port type for a new port ({} for other types) """
    return dict(PORT_TYPE_DEFAULTS.get(str(typ or ''), {}))


def getNew_port_cfg():
    return dict(
        parm_PortNr = -1,
        parm_PortName = '',
        parm_PortTyp = '',  # 'KISSTCP' (Direwolf), 'KISSSER' (Linux AX.25 Device (kissattach)), 'AXIP' AXIP UDP
        parm_PortParm = ('', 0),    # (IP, Port) | (Serial-Device, Baud)
        parm_port_kind = 'auto',    # PRIO 43 statistics only: 'auto' (by type) | 'radio' | 'ip', cfg/port_kind.py

        parm_TXD = 400,  # TX Delay for RTT Calculation  !! Need to be high on AXIP for T1 calculation
        parm_digi_max_links = 0,    # R46 S5: at most this many managed digi links (0 = no limit)
        parm_digi_TXD_factor = 4,   # digi waits parm_TXD x factor after RX before digipeating (PRIO 38 D4)
        # Serial Device Parameter
        parm_serial_rts        = True,
        parm_serial_dtr        = True,
        parm_serial_xonxoff    = False,
        parm_serial_apply_lines = False,  # F3: DTR/RTS/XON-XOFF above also on Linux/Windows (macOS always)
        # B25 (R82, P39 G2): factory = the pyserial defaults PoPT used so far (8 N 1, no RTS/CTS)
        parm_serial_bytesize   = 8,
        parm_serial_parity     = 'N',      # 'N' | 'E' | 'O' | 'M' | 'S'
        parm_serial_stopbits   = '1',      # '1' | '1.5' | '2'
        parm_serial_rtscts     = False,
        parm_serial_write_timeout = 0,     # s, 0 = from the baud rate (as before)
        # Kiss Parameter
        parm_kiss_is_on        = True,
        parm_set_kiss_param    = True,
        parm_kiss_send_init    = True,
        parm_kiss_send_close   = True,
        parm_kiss_init_cmd     = [(TNC_KISS_CMD,     True)],
        parm_kiss_end_cmd      = [(TNC_KISS_CMD_END, False)],
        parm_kiss_TXD          = 30,
        parm_kiss_Pers         = 80,
        parm_kiss_Slot         = 40,
        parm_kiss_Tail         = 15,
        parm_kiss_F_Duplex     = 0,
        parm_kiss_channel      = 0,
        parm_kiss_smack        = 'auto', # SMACK: 'auto' (TNC starts it), 'on' (host starts), 'off'
        parm_agw_port          = -1,     # G4 AGWPE: -1 TX on AGW port 0, RX all (as before); n: only AGW port n
        parm_agw_flow          = False,  # G4 AGWPE: wait while the server holds parm_agw_outstanding frames ('y')
        parm_agw_outstanding   = 8,
        parm_dev_reconnect     = True,   # X3b: reopen the device after a loss (KISS TCP/serial, AGWPE, kernel)
        parm_kernel_outgoing   = 'monitor',  # G5 kernel: frames other programs send on the interface:
                                             # 'monitor' only, 'ignore', 'rx' (as a reception, before G5)
        parm_dev_backoff_max   = 30,     # X3b: longest wait between two attempts, s (1-3600)
        parm_tcp_connect_timeout = 3,    # KISS TCP / AGWPE: wait for the TCP connect, s (1-60; TNC S2, R78)
        parm_tcp_send_timeout  = 200,    # B25: KISS TCP, a send may block this long, ms (before fixed 0.2 s)
        parm_kiss_banner_wait  = 1000,   # B25: KISS serial, wait for the TNC banner after the open, ms (before 1 s)
        parm_kiss_close_wait   = 2000,   # B25: KISS serial, wait around the KISS end command at close, ms (before 2 s)
        parm_tnc_probe         = False,  # PRIO 45a KISS serial: probe mode/firmware of the TNC at open
        parm_tnc_probe_kiss_exit = False,  # PRIO 45a: with the probe, version also from a TNC in KISS (C0 FF C0)
        parm_tnc_auto_kiss     = False,  # PRIO 45b: with the probe, switch a TNC in command mode to KISS
        parm_tnc_store_ok      = False,  # PRIO 45b: consent for commands the TNC stores (TAPR KISS ON)
        parm_kiss_multi_ch     = False,
        parm_kiss_multi_master = -1, # Master Port ID | -1 = self is Master

        # Connection Parameter
        parm_PacLen = 160,  # Max Pac len
        parm_PacLen_auto_max = 0,   # C4: learnt PacLen of a peer up to this, 0 = by port kind (radio 236, IP 256)
        parm_MaxFrame = 3,  # Max (I) Frames
        parm_MaxFrameAuto = True,
        parm_StationCalls = [],  # def in __init__    Keys for Station Parameter  # TODO ? Bullshit ?
        ####################################
        # parm_T1 = 1800        # T1 (Response Delay Timer) activated if data come in to prev resp to early
        parm_T2 = 2888 ,        # T2 sek (Response Delay Timer) Default: 2888 / parm_baud
        parm_T2_auto = True,
        parm_T1_min = 3000,          # R41: lower limit of T1 in ms, every port type (AX.25 2.2 initial T1 3 s)
        parm_T1_max = 30000,         # R42: upper limit of the grown T1 in ms (retries; never below 3 x SRTT)
        parm_T1_jitter = 30,         # R42 AX-HT1: random addition to T1 in percent (hidden stations behind a digi)
        parm_T1_hold_dcd = False,    # P99 B rule 7: T1 held while another station's carrier holds the channel (Dire Wolf DCD)
        # P99 B step 2: source of port.channel_busy_s() for rule 7 (poptGPIO/edge_service.py, doc/anleitungen/direwolf_dcd_gpio.md)
        parm_dcd_source = 'dw_lines',       # 'dw_lines' (Dire Wolf DCD lines) | 'gpio' | 'off'
        parm_dcd_gpio_pin = -1,             # BCM number of the DCD / squelch input, -1 = none
        parm_dcd_gpio_active_low = True,    # True: active at 0 V (optocoupler with pull-up)
        parm_dcd_gpio_debounce_ms = 20,     # ms a new level must stand before it counts
        parm_dcd_gpio_hold_ms = 100,        # ms the channel stays busy after the line went idle
        # R79 S2: TX confirmation from the radio's PTT line on a GPIO input (parm_tx_confirm 'gpio'; edge_service)
        parm_ptt_gpio_pin = -1,             # BCM number of the PTT input, -1 = none
        parm_ptt_gpio_active_low = True,    # True: on air at 0 V (optocoupler with pull-up)
        parm_ptt_gpio_debounce_ms = 5,      # ms a new level must stand before it counts
        # P99 (2) step 2 (core/ext_process/timing_auto.py): timing proposals applied automatically, factory off;
        # only inside the sysop's limits, -1 = no limit = never changed automatically
        parm_timing_auto = False,
        parm_timing_auto_txd_min = -1,      # ms, parm_TXD
        parm_timing_auto_txd_max = -1,
        parm_timing_auto_t1_min_min = -1,   # ms, parm_T1_min
        parm_timing_auto_t1_min_max = -1,
        parm_timing_auto_maxframe_min = -1,  # parm_MaxFrame
        parm_timing_auto_maxframe_max = -1,
        parm_T1_hold_total = 300,    # R42: TX confirmation, T1 held at most this many s per link since the peer was heard (0 = no cap)
        parm_carrier_max_s = 60,     # R83 N3: carrier protection, PTT on longer than this: stop (0 = off)
        parm_rnr_courtesy = False,          # R43 RNR channel courtesy (AX25_RNR_HOEFLICHKEIT 5.7), port = link default
        parm_rnr_courtesy_hold_s = 10,      # s, peer held after the last foreign frame
        parm_rnr_courtesy_max_s = 120,      # s, at most in a row (0 = courtesy off)
        parm_rnr_courtesy_rr_min_s = 10,    # s, no courtesy after the upper limit
        parm_rnr_courtesy_active_s = 30,    # s, only when the peer sent an I frame within this time
        parm_rnr_courtesy_ui = False,       # UI frames count as foreign traffic (spec 5.6, RNR-K1: default no)
        parm_rnr_courtesy_own = False,      # frames of our own other links count
        parm_T2_learn = False,       # PRIO 50 F2: learn a shorter T2 from early repeats of the peer (per link)
        parm_rx_wait_bypass = 'off', # PRIO 50: answers before the wait after RX ends: off / poll / ack
        parm_ui_gateway = False,     # PRIO 9 L3 (2): UI via ROUTING-ALIAS-n sent again on port n (TNN gateway_ui)
        parm_T3 = 180 ,         # T3 sek (Inactive Link Timer) Default:180 Sek
        parm_N2 = 20,           # Max Try   Default 20
        parm_frmr_resets_max = 3,   # AX-FRMR1: own link resets after FRMR with no progress in between, then DISC
        parm_baud = 1200,       # Baud for calculating Timer
        parm_full_duplex = False,       # Pseudo Full duplex Mode (Just for AXIP)
        parm_axip_Multicast = False,    # AXIP Multicast
        parm_axip_watch = True,         # PRIO 44: detect a closed UDP port of AXIP peers (warning, log)
        parm_axip_i_dupe_s = 0,         # R43 AX25-52: drop late copies of I frames/SABM within s (0 = off, KOORD AX25-54)
        parm_axip_watch_block = False,  # R46 AX25-71: drop unsolicited frames to a peer reachable only after its own tx
        parm_axip_block_after = 30,     # min of that finding before the block
        parm_axip_block_for = 60,       # min the block lasts at most
        parm_axip_block_answer_s = 30,  # s after a frame from the peer in which frames to it still go out
        parm_Multicast_anti_spam = 2,   # AXIP Multicast Anti Spam Timer. ( Detects loops and duplicated msgs)
        # port_parm_MaxPac = 20 # Max Packets in TX Buffer (Non Prio Packets)
        # Monitor Text Color
        parm_mon_clr_tx = DEF_PORT_MON_TX_COL,
        parm_mon_clr_rx = DEF_PORT_MON_RX_COL,
        parm_mon_clr_bg = DEF_PORT_MON_BG_COL,
        # Telnet port (port type TELNET): ax25/ax25_ports/telnet/config.py
        parm_telnet = {},
        # Managed program behind a KISSTCP port ("Direwolf-Port"): instance name in
        # the 'ext_process' config, '' = none (core/ext_process/port_link.py)
        parm_ext_instance = '',
        # TX confirmation (ax25/ax25_ports/tx_confirm_port.py): 'off' | 'ptt' | 'gpio' (R79).
        # 'off' here fills old configs
        # (saved ports keep what they had); a new KISS port gets 'ptt' (PORT_TYPE_DEFAULTS, R42)
        parm_tx_confirm = 'off',
        # TNC2 emulator (port type TNC2-EMU): ax25/ax25_ports/tnc_emu/config.py
        parm_tnc2emu = {},
        # INTERN port pair (port type INTERN, no radio): number of the other port, -1 = none (T11)
        parm_intern_peer = -1,
        # EAX.25 (modulo 128), ax25/ax25_l3/eax_config.py: 'off' | 'accept' | 'try' | 'only'
        parm_eax_mode           = 'accept',
        parm_eax_maxframe       = 32,       # window at modulo 128, 1..63
        parm_eax_fallback_tries = 2,        # 'try': SABME tries before SABM
        parm_eax_dm_fallback    = True,     # 'try': DM on SABME -> SABM at once
        parm_eax_burst_max_s    = 10.0,     # longest I-frame block on air, seconds
        parm_eax_xid            = False,    # own XID after UA on links set up with SABME (TNN: FRMR, 21.12.)
        parm_eax_xid_answer_s   = 60,       # XID before the link: one answer per station in this time, s (0: all)
        # DAMA slave (PLAN_PROTOKOLL P7, ax25/ax25_ports/dama_slave.py; N21: off by default)
        parm_dama_slave_mode    = 'off',    # 'off' / 'fixed' (only parm_dama_masters) / 'auto'
        parm_dama_masters       = [],       # calls with SSID, first = preferred
        parm_dama_min_frames    = 3,        # a master needs this many DAMA frames ...
        parm_dama_window_s      = 60.0,     # ... within this time (and must have answered us)
        parm_dama_lost_s        = 120.0,    # no frame for this long: back to CSMA / next master
        parm_dama_back_s        = 300.0,    # back to a more preferred master after this time
        parm_dama_max_km        = 0,        # P181: a master at most this far away (0 = no limit) ...
        parm_dama_unknown_ok    = True,     # ... and one without locator counts
        # DAMA master (PLAN_PROTOKOLL P11, ax25/ax25_ports/dama_master.py): off by default; when on, PoPT
        # controls the stations on the channel - only with the consent of its users (KOORDINATION-9)
        parm_dama_master        = False,
        parm_dama_tout_s        = 1.0,      # silence after a poll before the next user (TNN DAMA-Tout)
        parm_dama_max_prio      = 15,       # longest poll interval of an idle user, s
        parm_dama_idle_after_s  = 600.0,    # no data both ways for this long ...
        parm_dama_idle_poll_s   = 60.0,     # ... then polled only every 60 s
        parm_dama_pause_every_s = 30.0,     # silent window for new connects (0 = none)
        parm_dama_n2            = 10,       # polls without answer -> link dropped
        parm_dama_max_poll_violations = 0,  # users polling by themselves: 0 = only count
        parm_dama_mc_rotation   = True,     # multi connect: one link per station and round
    )

#######################################
# Routing
#######################################
# BBS
def getNew_BBS_cfg():
    return dict(
        user            = 'NOCALL',     # BOX CALL
        regio           = '',           # Own Regio
        sysop           = '',           # Sysop Call
        sysop_msg_to    = '',           # PRIO 54: sysop notes also as PN to CALL@BBS (DEV-BBS); '' = off
        bbs_hk_cfg      = {},           # A7 housekeeping (bbs/bbs_housekeeping.HK_DEFAULTS fill missing keys)
        fwd_bbs_cfg     = {},           # FWD CFGs
        fwd_port_cfg    = {},           # Port CFGs
        home_bbs        = [],           # Used by GUI (newMSG)
        bin_mode        = True,         # Binary Mails (compressed)
        enable_fwd      = True,         # False = PMS-Mode (No Forwarding)
        fwd_paused      = False,        # quick switch FWD active (no new outgoing forward), not the PMS mode (R41)
        single_auto_conn= True,         # TODO: delete .. We have port_conn_limit Only one outgoing connection at a time
        auto_conn       = True,         # Allow Outgoing Connects: master switch for outgoing forward calls (R42 block A)
        # Path/Routing
        # TODO:
        #  local_user    = [] # Get from User-DB ?
        local_theme     = ['TEST'],                     # Local Bulletin Theme
        local_dist      = ['LOCAL', 'LOKAL', 'HOME'],   # Local Distributor - Default ['<OWN-BBS-CALL>']
        web_bl_dist     = [],           # distributors web users may write bulletins to; empty = none (DEV-BBS)
        # 7PLUS files (PRIO 88, bbs/bbs_attach.py; R69 KOORDINATION>BBS-168: bulletins with files off by default)
        attach_bl       = False,        # bulletins with files at all
        attach_bl_max_kb = 64,          # coded data of one sending, KB (1-512)
        attach_bl_max_parts = 8,        # parts of one sending (1-64)
        attach_bl_day_max = 3,          # sendings per sender and day (0-50)
        attach_pn_day_kb = 2048,        # R71 BBS-170: KB of PN files per sender and day, 0 = no limit (0-65536)
        attach_unzip    = False,        # unpack received ZIP files (bbs/bbs_7plus_rx.py)
        guest_sp_sysop  = False,        # a guest without login may send one SP to the sysop (DEV-BBS); default off
        udb_get_enabled = False,        # UDB GET: the public user DB as a file (PRIO 91 S3f, E8); default off
        fwd_balance_fail_h = 6,         # PN distribution (58d): a waiting PN moves on after this many hours (1-168)
        fwd_bl_groups_ok = [],          # bulletin groups (58d) confirmed by this sysop; only these take effect
        fwdneg_accept   = False,        # FWDNEG (58e): accept the negotiation (side B); off by default (PRIO 58)
        fwdneg_send_path = True,        # FWDNEG: send PATH in the offer, calls only (spec bbs_fwdneg.md 10.2)
        fwdneg_block    = [],           # FWDNEG: calls the sysop blocked for the negotiation
        block_bbs       = [],           # Global BBS/Recipient Rejecting
        block_call      = [],           # Global Call/Topic Rejecting
        pn_auto_path    = 1,            # Find BBS to FWD
        reject_tab      = [],           # Reject/Hold Tab
        cc_tab          = {},           # CC Tab
        swap_tab        = [],           # SWAP rules (PRIO 185, bbs/bbs_swap.py): rewrite to / @BBS of a mail
        auto_mail_tasks = [],           # Auto-Mails like Routingmails
        # MAIL beacon in the FBB BEACONx.SYS format (PRIO 9, user decisions F1-F9, bbs/bbs_mail_beacon.py)
        mail_beacon     = {},           # port_id -> dict(enabled=False, text=<BEACONx.SYS>, send_if_empty=False)
        mail_beacon_calls = 20,         # max. calls per beacon ($Q, FBB max_indic)
        mail_beacon_days  = 7,          # only unread private mail younger than this (F5)
        mail_beacon_rx    = True,       # note 'new mail for <own call> at <bbs>' from beacons of other boxes (F6)
        mail_beacon_rx_calls = [],      # stations whose beacons count besides the forward partners (BBS-16/17)
        mail_beacon_rx_known_only = True,   # only forward partners / the list above (BBS-17, default on)
        mail_beacon_fwd_delay = [60, 600],  # s, random delay of a forward started by a partner beacon (F7)
        # passive forward (PRIO 57, bbs/bbs_passive_fwd.py): listen to FBB forward between two listed stations
        passive_fwd       = False,      # main switch, off by default
        passive_fwd_calls = [],         # listed stations (base calls); both ends of a session must be listed
        passive_fwd_hold_p = True,      # private mail taken passively is held until the sysop releases it (P3)
        # 0 = disabled (Use strict configs)
        # 1 = most current
        # 2 = best (low hops)
        # 1 & 2 (Use Auto Path lookup as alternative)
        # TODO:
        #  pn_auto_send_to_regio = True    # Try to find a BBS in the Region when can't find Route
    )

def getNew_BBS_Port_cfg(kind: str = 'radio'):
    """ factory values of a BBS forward port. kind: the string value of cfg.port_kind ('radio' or 'ip'), set by the
        caller - no import of cfg.port_kind here (import cycle). Radio (and no argument) stays 1 kB per 3 min, one
        connection; an IP link (AXIP, Telnet, TNC emulators) has no send limit and 2 connections
        (R43, TESTBBS>BBS-55) """
    if kind == 'ip':
        return dict(block_time=3, send_limit=0, conn_limit=2)
    return dict(
            block_time=3,  # Minutes
            send_limit=1,  # kb, 0 = no limit
            conn_limit=1,  # Max Connections
            # TODO in fwd_cfg
            #  sched_bl      = 1,  # Scheduler for BL
            #  sched_pn      = 1,  # Scheduler for BL
        )

def getNew_BBS_FWD_cfg():
    return dict(
        port_id         = 0,
        regio           = '',
        dest_call       = 'NOCALL',
        via_calls       = [],
        axip_add        = ('', 0),
        conn_script     = [],
        scheduler_cfg   = dict(getNew_schedule_config()),
        reverseFWD      = True,     # Scheduled FWD
        noConnect       = False,    # No outgoing connect
        bin_mode        = False,    # Bin-Mode (OpenBCM False),
        t_o_dead_conn   = 30,       # Timeout Minutes without data (C9: 30 for a new partner, a saved value stays)
        t_o_state       = {},       # C9: minutes per state group login/wait/rx/tx, 0 or missing = t_o_dead_conn
        t_o_next_conn   = 5,        # Timeout Minutes,
        t_o_script      = 5,        # Minutes one connect script step waits for the node, 1..60 (BBS-84)
        t_o_increment   = True,     # Increment Timeout after Fail attempt  # TODO GUI / Check Function
        fwd_in_l4       = False,    # Accept the incoming forward of this partner over a NET/ROM L4 circuit
        axip_no_addr_strict = False,   # AXIP partner without address: only with an S&F password (N148, default off)
        fwd_via_node    = False,    # outgoing forward over the own node (local link + 'C <partner>', as under TNN)
        fwd_node_port   = False,    # hand the partner's port to the own node (BBS-84, default off)
        sf_pw_type      = 'OFF',    # S&F password (OFF/BAYCOM/MD5, OpenBCM SFPWTYPE); password = BBS password in the UserDB
        l4_hint_sent    = False,    # sysop got the one-time note 'reachable over NET/ROM, fwd_in_l4 off' (BBS-42)
        fwd_mode        = 'AUTO',   # AUTO (FBB if the partner's SID has F, else W0RLI/MBL) / FBB / W0RLI
        fwd_on_beacon   = False,    # start a forward when this partner's MAIL beacon lists us (F7, off by default)
        fwd_only_queue  = False,    # B38 (D5): the planned call only with mail in its queue; off = always (to fetch)
        fwd_balance_pn  = False,    # partner takes part in the PN distribution: the fastest one fitting wins (58d)
        fwd_bl_group    = '',       # bulletin group of this partner (58d), '' = none; name A-Z0-9_- up to 16 chars
        # R42 block A (timed forward): windows like the scheduler window (window_from/window_to 'HH:MM', over
        # midnight if from > to; window_days 0 = Monday .. 6, [] = every day); all empty = always (bbs/bbs_fwd_window)
        conn_window     = {'window_from': '', 'window_to': '', 'window_days': []},  # automatic calls only inside
        pn_window       = {'window_from': '', 'window_to': '', 'window_days': []},  # offer private mail only inside
        bl_window       = {'window_from': '', 'window_to': '', 'window_days': []},  # offer bulletins only inside
        # Routing
        pn_fwd              = True, # Allow PN FWD
        bl_fwd              = True, # Allow BL FWD
        pn_fwd_auto_path    = False,# Allow AutoPath
        pn_fwd_alter_path   = False,# Allow Alternative Route               # TODO GUI / after x attempt's
        pn_prio             = True, # PN first
        # PN Outgoing Routing
        pn_fwd_bbs_out      = [],   # Known BBS behind this BBS
        pn_fwd_not_bbs_out  = [],   # Not FWD to BBS
        pn_fwd_h_out        = [],   # Outgoing H-Routing (['#HH', 'BAY', '#SAW.SAA', 'DEU'])
        pn_fwd_not_h_out    = [],   # Rejected Outgoing H-Routing (['#HH', 'BAY', '#SAW.SAA', 'DEU'])
        pn_fwd_call_out     = [],   # Outgoing CALLs (['MD2SAW', 'CB0SAW']) - [] = all
        pn_fwd_not_call_out = [],   # Rejected Outgoing CALLs ([MD2SAW', 'CB0SAW'])
        # BL Outgoing Routing
        bl_dist_out         = [],   # Outgoing distributor (['*', 'EU']) - [] = all
        bl_dist_not_out     = [],   # Rejected Outgoing distributor (['SAW', 'DEU'])
        bl_top_out          = [],   # Outgoing Topic (['PR'])  - [] = all
        bl_top_not_out      = [],   # Rejected Outgoing Topic (['PR', 'POPT'])
        # BL Incoming Routing

    )

def getNew_BBS_REJ_cfg():
    return dict(
        msg_typ         = 'B',
        from_call       = '',
        via             = '',
        to_call         = '',
        bid             = '',
        msg_len         = 0,
        r_h             = 'H',
    )

def getNew_AUTOMAIL_task():
    return dict(
        task_typ        = TASK_TYP_MAIL,
        msg_conf        = automail_msg_conf(),     # plain data, no header (live log: b'' refused every save)
        conf_enc        = 'UTF-8',
        env_vars        = False,
        scheduler_cfg   = dict(getNew_schedule_config()),
    )

def getNew_fwdStatistic_cfg():
    return dict(
                mail_pn_rx      = 0,
                mail_pn_tx      = 0,
                mail_bl_rx      = 0,
                mail_bl_tx      = 0,
                mail_rx_hold    = 0,
                mail_tx_hold    = 0,
                mail_rx_rej     = 0,
                mail_tx_rej     = 0,
                mail_rx_error   = 0,
                mail_tx_error   = 0,
                # Bytes/Traffic Counter
                mail_bytes_rx   = 0,
                mail_bytes_tx   = 0,
                bytes_rx        = 0,
                bytes_tx        = 0,
                connect_c       = 0,
                connect_e       = 0,
                # counting patch (core/statistics/bbs_provider, KOORDINATION>CONFIG-39); older configs get them
                # with 0 from POPT_CFG.get_fwd_statistics
                mail_rx_no      = 0,    # NO / already have
                mail_tx_no      = 0,
                connect_fail    = 0,    # no connection to the partner
                sessions_fbb    = 0,
                sessions_w0rli  = 0,
            )
"""
def getNew_BBS_User_cfg():
    # UserDB Entry
    return dict(
        call            = '',
        regio           = '',
        homeBBS         = '',
    )
"""

#######################################
# MH / Port-Stat
def getNew_MH_cfg():
    return {
        'dx_alarm_hist': [],
        'dx_alarm_perma_hist': {},
        'parm_new_call_alarm': False,
        'parm_distance_alarm': 50,
        'parm_lastseen_alarm': 30,          # 'back again' after 30 days (R41 S3, user question 9; was 1)
        'parm_alarm_ports': [],
        # retention (ax25MHList.MH_LIMITS): entries (call per port) over all ports, routes and
        # destinations per entry
        'parm_mh_max_entries': 500,
        'parm_mh_max_routes': 20,
        'parm_mh_max_to_calls': 50,
        # PRIO 162: days of Dire Wolf receive quality per MH entry (rx_quality.RXQ_DAYS_RANGE 7..365)
        'parm_rxq_days': 90,
        'parm_alarm_auto_reset_min': 10,    # 0 = until reset by hand (ax25MHList)
        'parm_distance_direct_only': True,  # distance alarm only for stations heard directly
        # PRIO 170: the DX alarm on/off for the whole station (core; formerly only the GUI's gui_cfg_dx_alarm)
        'parm_dx_alarm_on': True,
        # station alarm (R41 S3, doc/specs/station_alarm.txt; ranges = ax25MHList.ALARM_INT_RANGE = cfg/schema/mh.py)
        'parm_rare_alarm': True,            # a station heard on few of the last days
        'parm_rare_days': 2,                # ... on at most this many days (0..30)
        'parm_rare_window': 30,             # ... of the last days with PoPT running (7..62)
        'parm_unknown_alarm': False,        # a station not in the user DB
        'alarm_white': [],                  # call patterns (core/call_pattern): always alarm
        'alarm_black': [],                  # call patterns: never alarm
        'parm_alarm_per_call_h': 6,         # the same station at most once in this many hours (0..168)
        'parm_alarm_flood_h': 20,           # at most this many alarms per hour (1..1000)
        'alarm_v2': False,                  # one-time takeover done (ax25MHList; runtime marker, not a setting)
        # '_short_MH': deque([], maxlen=40),
    }

def getNew_ConnHistory_struc(
        ch_id: int,
        port_id: int,
        from_call: str,
        own_call: str,
        via: list,
        locator: str,
        distance: int,
        typ: str,
        conn_incoming: bool,
        time,
        disco: bool,
        inter_connect: bool,
        duration: timedelta,
        tx_bytes_n: int,
        rx_bytes_n: int,
        tx_pack_n: int,
        rx_pack_n: int,
        image_typ: str,
):
    return dict(
        ch_id=int(ch_id),
        port_id=int(port_id),
        from_call=str(from_call),
        own_call=str(own_call),
        via=list(via),
        locator=str(locator),
        distance=int(distance),
        typ=str(typ),
        conn_incoming=bool(conn_incoming),
        time=time,
        disco=bool(disco),
        inter_connect=bool(inter_connect),
        duration=duration,
        tx_bytes_n=int(tx_bytes_n),
        rx_bytes_n=int(rx_bytes_n),
        tx_pack_n=int(tx_pack_n),
        rx_pack_n=int(rx_pack_n),
        image_typ=str(image_typ),
    )
#######################################
# APRS
def getNew_APRS_IGate_cfg():
    return dict(
        igate_active        = True,
        igate_rf_to_is      = True,
        igate_is_to_rf      = False,    # WZ4b: new configs never send to RF; old files keep theirs (cfg_migrate step 3)
        igate_max_distance  = 80,       # km für IS→RF
        igate_local_time    = 60,       # Minuten, wie lange eine Station "lokal" gilt
        igate_ports         = [],       # port ids the IGate works on (empty = none: off by default, B2)
        igate_dup_time      = 30,       # Doppelte Pakete für X Sek. blocken
    )

def getNew_APRS_DIGI_cfg():
    return dict(
        digi_active         = True,
        digi_fillin         = True,
        digi_trace_active   = True,
        digi_trace_all      = True,
        digi_dup_time       = 30,
        digi_max_hops       = 2,        # total WIDEn-N/TRACEn-N hops we help a packet to (1..7, New-N: 2)
        digi_ports          = [],       # port ids the digi works on (empty = none: off by default, B2)
    )


def getNew_APRS_ais_cfg():
    return {
        'ais_call': '',
        'ais_pass': '',
        # C1 (user decision N8/1, N8/7): no server and a filter of 50 km around the own position from the factory;
        # a stored configuration keeps its values (only a missing key gets these)
        'ais_filter': 'm/50',
        'ais_loc': '',
        'ais_lat': 0.0,
        'ais_lon': 0.0,
        'ais_host': ('', 14580),      # the server is the sysop's choice; 14580: the APRS-IS filter port
        'ais_active': False,
        # Tracer Parameter
        'be_tracer_interval': 5,
        'be_tracer_port': 0,
        'be_tracer_station': 'NOCALL',
        'be_tracer_via': [],
        'be_tracer_wide': 1,
        'be_tracer_alarm_active': False,
        'be_tracer_alarm_range': 50,
        'be_auto_tracer_duration': 60,
        'be_tracer_active': False,
        'be_auto_tracer_active': False,
        # tracer statistics (T1, coordinator decision T2 22.12.): beacon runs, days, ways
        'be_tracer_runs_max': 200,
        'be_tracer_keep_days': 30,
        'be_tracer_ways_max': 500,
        # Beacon
        'aprs_beacons'      : {},
        # Runtime data (node table ...) is in data/aprs_runtime.popt (Autosave V2 S2):
        # stations not heard for n days are dropped; 0 = never
        'aprs_node_keep_days': 30,
        # most stations in the node table, the longest unheard go first (1000-200000, CORE>APRS-4)
        'aprs_node_max': 20000,
        # tracks for the web map (APRS>WEB-3, in memory): points per station (0 = off), age, stations
        'aprs_track_points': 20,
        'aprs_track_age_min': 120,
        'aprs_track_max': 5000,
        # WX packets in the SQL DB (table APRSwx): deleted n days after reception by the
        # nightly job (ax25aprs/aprs_wx.wx_purge_old); 0 = never (PRIO 23 F2)
        'aprs_wx_keep_days': 365,
        # APRS messages / bulletins (runtime aprs_msg_pool, PRIO 32 Q6): messages n days after they were
        # heard and at most n messages, bulletins n days after they were last heard; 0 = no limit
        # C2: messages of others 7 days, own ones (from or to an own call) 1 year
        'aprs_msg_keep_days': 7,
        'aprs_msg_keep_days_own': 365,
        'aprs_msg_max': 5000,
        'aprs_bln_keep_days': 7,
        # bulletin board (R42 §5.1): alarm for new/replaced lines, re-sounded every n min until read (0 = once);
        # lines heard over APRS-IS alarm only with aprs_bln_alarm_is; groups shown/alarmed (empty = all)
        'aprs_bln_alarm': True,
        'aprs_bln_realarm_min': 5,
        'aprs_bln_alarm_is': False,
        'aprs_bln_groups': [],
        # own bulletins (N128, doc/protokolle/aprs_bulletins.md 7.1, ax25aprs/aprs_bln_tx.normalize_cfg): all off,
        # never over APRS-IS; sysop lines [{id, group, text, ports, interval_min, duration_min, active}]
        'aprs_bln_tx_active': False,
        'aprs_bln_tx': [],
        'aprs_bln_user_tx': False,          # user lines over ABTX
        'aprs_bln_user_ports': [],          # RF ports for user lines
        'aprs_bln_user_allow': [],          # empty = every user that passes 6.3; else only these base calls
        'aprs_bln_user_block': [],          # base calls that may never send
        # sending messages (PRIO 32 M2, user decisions Q2/Q3): retries after 30 s doubling up to 480 s,
        # at most 6 tries; path of our messages and acks ('' = direct), per port {port_id: path} first
        'aprs_msg_retry_first': 30,
        'aprs_msg_retry_cap': 480,
        'aprs_msg_retry_max': 6,
        'aprs_msg_path': 'WIDE1-1,WIDE2-1',
        'aprs_msg_port_paths': {},
        # APRS 1.1 reply-acks (Q4) only to stations that use them themselves; on (user decision 2026-12-21)
        'aprs_msg_reply_ack': True,
        # APRS message window (PRIO 32 M5): sash ratios and map open/closed, saved on closing
        'aprs_msgwin_layout': {},
        # telemetry (PRIO 37, user decision Q1/Q2): received reports in memory only, per station / stations
        'aprs_telem_max_reports': 500,
        'aprs_telem_max_stations': 300,

    }


def getNew_aprs_runtime():
    """ Content of data/aprs_runtime.popt (cfg/runtime_store.py, Autosave V2 S2).
    Runtime data only, no settings; owner: ax25aprs (access via ax25aprs/aprs_runtime.py). """
    return {
        'aprs_node_tab':            {},     # call -> last heard entry
        'aprs_IGate_tab':           {},     # call -> IGate status frames
        'be_tracer_traced_packets': {},
        'be_tracer_alarm_hist':     {},
        'be_tracer_model':          {},     # tracer runs, echoes, way statistics (T1)
        'aprs_msg_pool':            {'message': [], 'bulletin': []},
        'aprs_msg_ack_c':           0,
        'aprs_retention':           {'last_run': None, 'pauses': []},   # running time for the retention
        'aprs_telem_defs':          {},     # call -> telemetry definition (PARM/UNIT/EQNS/BITS, PRIO 37)
        'aprs_bln_tx_state':        {'lines': [], 'counters': {}},  # user bulletin lines and counters (N128 7.2)
    }

def getNew_APRS_beacon_cfg():
    return dict(
        be_scheduler_cfg    = dict(getNew_schedule_config()),
        be_text             = '',
        be_symbol           = '',
        be_from             = 'NOCALL',
        be_via              = '',
        be_wide             = 0,
        be_ports            = [],
        be_enabled          = False,    # WZ4b: a new beacon is off until the user switches it on
    )

#######################################
# GUI Parameter
def getNew_maniGUI_parm():
    return dict(
        gui_lang                    = 1,
        gui_cfg_locator             = '',
        gui_cfg_qth                 = '',
        # gui_cfg_pacman_fix = True = Disabling "Pacman-Autoupdate"-Function. Fix for "segmentation fault"/"Speicherzugriffsfehler" on Raspberry
        # gui_cfg_pacman_fix          = True,
        gui_cfg_sound               = False,
        # GUI modules shown (N131, gui/gui_modules.py): 'all' = everything, as before
        gui_cfg_modules             = {'profile': 'all', 'on': []},
        gui_cfg_sprech              = False,
        gui_cfg_sprech_engine       = 'local',     # 'local' (system voice) | 'gtts' (Google, online); PRIO 26 U3
        gui_cfg_beacon              = True,
        gui_cfg_rx_echo             = False,
        gui_cfg_tracer              = False,
        gui_cfg_auto_tracer         = False,
        gui_cfg_dx_alarm            = True,
        gui_cfg_noty_bell           = False,
        gui_cfg_mon_dec_aprs        = True,
        gui_cfg_mon_dec_nr          = True,
        gui_cfg_mon_dec_hex         = False,
        gui_cfg_mon_prp_dec         = 'short',   # PRP im Monitor: off / short / full
        gui_cfg_mon_dec_distance    = True,
        gui_cfg_mon_encoding        = 'Auto',
        gui_cfg_mon_scroll          = True,
        # Monitor filter (DEV-GUI G4, models in gui/guiMain/mon_filter_model.py)
        gui_cfg_mon_ports_off       = [],       # port IDs (int) with monitor output off
        gui_cfg_mon_filter          = {},       # {} = filter off; normalized by the model
        gui_cfg_mon_fbar_open       = False,    # GUI-79: monitor quick filter open (floating field)
        gui_cfg_mail_sig_open       = False,    # R71 user wish: new mail, preview of signature/footer unfolded
        gui_cfg_stat_bar_top        = True,     # GUI-79: channel status bar above the QSO (AX25StatusFrame)
        gui_cfg_stat_bar_bottom     = True,     # GUI-79: channel status bar below the QSO (ConnStatusBar)
        # Monitor colors per category (DEV-GUI G6b, gui/guiMain/mon_color_model.py); {} = all off
        gui_cfg_mon_cat_colors      = {},
        # APRS weather window (DEV-APRS G2, gui/aprs/wx_view_model.getNew_wx_gui_cfg); {} = defaults
        gui_aprs_wx                 = {},
        # APRS monitor filter (DEV-APRS G3, ax25aprs/aprs_mon_filter.normalize_mon_filter_cfg); {} = off
        gui_aprs_mon_filter         = {},
        # Routing > Netz, options of schema and map (DEV-GUI, gui/routing/topology.normalize_view_cfg); {} = off
        gui_routing_net_view        = {},
        # Netz > Lagebild, the filters and layers of the big window (R72 list check #14, gui/netmap/model.py
        # normalize_filters); {} = the factory values
        gui_netmap_filters          = {},
        # Netz > Fern-GPIO, port and path last used per peer (R72 gap audit, gui/automation/remote_gpio_view.py)
        gui_remote_gpio_peers       = {},
        # Overall system window: the connection table beside the schema shown (DEV-GUI R50, user)
        gui_schema_table            = True,
        # Routing window, tab Check: filter of the list of ways all / no_ok / locked (NETROM-119, R50)
        gui_rt_check_filter         = 'no_ok',
        # Main window (DEV-GUI G6a)
        gui_cfg_fullscreen          = False,
        gui_cfg_menubar             = True,
        gui_cfg_ask_quit            = True,     # R68 (user): ask yes/no before quitting PoPT
        gui_cfg_rtab_index          = (None, None),
        gui_cfg_txtWin_pos          = (0, 1, 2),
        #####################
        # Vorschreib Col
        gui_cfg_vor_col             = '#25db04',
        gui_cfg_vor_tx_col          = 'white',
        gui_cfg_vor_bg_col          = 'black',
        ###################################
        # 'gui_parm_new_call_alarm': False,
        gui_parm_channel_index      = 1,
        gui_parm_text_size          = int(DEF_TEXTSIZE),
        gui_parm_connect_history    = {},
        gui_parm_connect_favs       = [],     # PRIO 142: favourites of the connect dialog (at most 20)
        # Map tile cache size in MB, 0 = cache off (DEV-GUI PRIO 27, GUI>CONFIG-11)
        gui_parm_map_tile_cache_mb  = 500,
        # 'gui_parm__mon_buff': [],
        #################
        # MSG Center
        guiMsgC_parm_text_size      = int(DEF_TEXTSIZE),
        # mark an unread mail read after it stayed selected alone so many seconds (0 = at once, -1 = never)
        guiMsgC_parm_read_delay     = 1.5,
        #################
        # F-Texte
        gui_f_text_tab              = {k: (b'', 'UTF-8') for k in range(1, 13)},
        #################
        # Pan Pos (ratio = sashpos / widget_size, 0.0-1.0)
        gui_parm_main_pan_ratio     = 0.286,
        gui_parm_side_pan_ratio     = 0.353,
        gui_parm_text_pan_ratio     = (0.353, 0.706),
        gui_parm_mon_pw_ratio       = 0.235,
        # old absolute keys (fallback for migration)
        gui_parm_main_pan_pos       = 400,
        gui_parm_side_pan_pos       = 300,
        gui_parm_text_pan_pos       = (300, 300),
        gui_parm_mon_pw_pos         = 200,
        gui_aprs_text_pan_pos       = (300, 300),
        #################
        # MAin GUI width and height
        gui_parm_main_width        = 1400,
        gui_parm_main_height       = 850,
        #################
        # Style name
        gui_parm_style_name         = "default",
        #################
        # Autosave
        param_autosave              = 60, # Minutes
        #################
        # Box mail list: keep mail lists and mails a remote box prints in the QSO window (DEV-GUI, GUI>CONFIG-15)
        gui_parm_boxmail_on         = True,
        #################
        # Status bars: font size (pt) and padding top/bottom (px), upper AX25StatusFrame and lower
        # ConnStatusBar (DEV-GUI, GUI>CONFIG-17; default as before)
        gui_parm_stat_bar_top_size      = 9,
        gui_parm_stat_bar_top_pad       = 0,
        gui_parm_stat_bar_bottom_size   = 9,
        gui_parm_stat_bar_bottom_pad    = 0,
        #################
        # Main window (DEV-GUI, GUI>CONFIG-20): font of the text windows ('' = the first Unicode monospace font
        # found), extended upper status bar with protocol details (setting, GUI>CONFIG-23), the details open
        # (window state, saved on close)
        gui_parm_text_font          = '',
        gui_parm_qso_wrap           = True,     # PRIO 184 (rest a): QSO lines break after 100 characters
        gui_parm_mon_wrap           = True,     # PRIO 184 (rest a): the monitor wraps at the window width
        gui_parm_ax25_details       = True,
        gui_parm_ax25_details_open  = False,
        # settings window (DEV-GUI-2, R41): the page shown last, kept over a restart (window state; '' = the
        # first page, an unknown name too: cfg/settings_page.py)
        gui_parm_settings_page      = '',
        # user DB overview (DEV-UserDB, KOORDINATION>USERDB-34 c): most station markers on its map, the stations
        # connected last first (gui/UserDB/overview_model.py)
        gui_parm_userdb_map_max     = 1000,
    )


#######################################
# Beacon CFGs

def getNew_BEACON_cfg():
    return {
        'task_typ': TASK_TYP_BEACON,
        'port_id': 0,
        'is_enabled': True,
        'typ': 'Text',  # "Text", "File", "MH"
        'own_call': 'NOCALL',
        'dest_call': 'BEACON',
        'via_calls': [],
        # 'axip_add': ('', 0),
        'text': '',
        'text_filename': '',
        'cmd_poll': (True, True),   # E1 (PRIO 9): new beacons as command with poll bit, like TNN; saved ones stay
        'pid': 0xF0,
        'scheduler_cfg': dict(getNew_schedule_config()),
    }


#######################################
# Dual Port CFG
def getNew_dualPort_cfg():
    return dict(
        tx_primary=True,  # TX Primary/Secondary
        auto_tx=False,  # Auto TX
        primary_port_id=-1,
        secondary_port_id=-1
    )


#######################################
# DIGI CFG
def getNew_digi_cfg():
    return dict(
        digi_enabled=False,     # Digi enabled
        managed_digi=True,      # Managed-Digi/Smart-Digi/L3-Digi or Simple-DIGI
        # Managed-DIGI Parameter #######################################################
        UI_short_via=False,     # UI frames: drop digis already repeated from the path (R46 S3: off, like TNN)
        max_buff=10,            # bytes till RNR, only with rnr_frames_factor 0 (before PRIO 38 D4)
        rnr_frames_factor=2,    # RNR when more than factor x MaxFrame frames wait; 0 = max_buff bytes
        digi_dm_on_fail=True,   # DM to the caller when the onward link fails (S10)
        max_n2=4,               # N2 till RNR
        last_rx_fail_sec=60,    # sec fail when no SABM and Init state
        digi_ssid_port=True,    # DIGI SSID = TX-Port
        # OR
        digi_auto_port=True,    # Get TX-Port fm MH-List
        max_vias=8,             # AX.25: at most 8 digis in the path; frames with more are not digipeated
        # PRIO 38 D5, all off by default
        tx_port_rule='',        # '' = from digi_ssid_port/digi_auto_port; 'ssid' | 'mh' | 'rx' explicit
        digi_alias='',          # extra call (exact, with SSID) this digi also repeats for
        ui_dupe_sec=0,          # > 0: the same UI is repeated once within this many seconds
        ui_mh_rx_port=False,    # rule 'mh': UI frames (no target to look up) go out on the receiving port
        station_ports_only=False,   # R46 S2: the digi works only on ports where its station is entered
        digi_ssids=[],          # R46 S1: SSIDs of a station call without SSID this digi repeats for; [] = SSIDs with a port
        # R47 (DEV-NetRom BEFUND_DIGI_L2_R46 6.4), all as before by default
        downlink_path='full',       # L2: onward link with the full path; 'entry' = first via + own entry + rest (TNN)
        collision_ssid=False,       # L3: onward address in use -> own entry with a free SSID instead of DM
        ssid_port_ui_only=False,    # S1b: SSID = port only for UI; connects only via the call itself / the alias
        ui_port_ssid=False,         # L5: UI via the SSID port switch: own entry gets the receiving port as SSID
        alias_any_ssid=False,       # L6: the alias matches with every SSID (TNN)
    )

#######################################
# PIPE CFG
# Pipe TCP server: default bind address of a NEW pipe (SECURITY-57). Loopback only: a pipe server
# lets anyone who reaches it send on air with our call. Stored configs keep their address.
PIPE_TCP_DEFAULT_ADDR = ('127.0.0.1', 8023)


def getNew_pipe_cfg():
    return dict(
        pipe_parm_own_call          ='',
        pipe_parm_address_str       ='',
        pipe_parm_port              =-1,          # -1 All
        pipe_parm_cmd_pf            =(False, False),
        pipe_parm_pid               =0xf0,
        pipe_parm_PacLen            =128,
        pipe_parm_MaxFrame          =3,
        pipe_parm_MaxPacDelay       =30,
        pipe_parm_Proto             =True,
        pipe_parm_permanent         =False,
        pipe_parm_backend           ='file', # 'file', 'serial', 'tcp-server', 'tcp-client'
        pipe_parm_pipe_loop_timer   =10,
        pipe_parm_c_text            = '',
        # pipe_parm_txt_encoder       = 'UTF-8',
        # File <> Pipe
        pipe_parm_pipe_tx           ='',
        pipe_parm_pipe_rx           ='',
        pipe_parm_rx_max_kib        =10240,     # receive file at most 10 MiB, then the pipe is in error (S9)
        # Backend Param. pipe_be_address has no default on purpose: its meaning and default depend on the
        # backend (tcp server: loopback, SECURITY-57; serial: device/baud), the code gives it (CONFIG>PRP-8).
        # (pipe_be_c_address was never read: removed)
        pipe_be_send_at_init          = '', # Send to Pipe (not to AX25) at init
        pipe_be_flush_rx_at_init      = False,
        pipe_be_reinit_conn           = False,  # connected pipe: build the link again after a loss (S8)
        pipe_be_queue_kib             = 64,     # queue limit per direction, 4..1024 KiB (S8, cfg/pipe_cfg.py)
        pipe_parm_line_mode           = 'raw',  # 'raw' | 'text' (line ends at the AX.25 edge, S8)
    )

#######################################
# MCast
def getNew_mcast_cfg():
    return dict(
        mcast_server_call='',
        mcast_ch_conf={0: getNew_mcast_channel_cfg(0)},
        mcast_axip_list={},             # """CALL: (DomainName/IP, PORT)"""
        mcast_default_ch=0,
        # New User has to register (connect to MCast Node/Station/CLI) first
        mcast_new_user_reg=True,           # 1 = YES, 0 = NO JUST by SYSOP via GUI(Config)
        mcast_member_timeout=60,        # Minutes
        mcast_member_init_timeout=5,    # Minutes - Member Timeout after MCast re/init
        # DEV-Multicast M3 / N17 (read with .get and the same defaults in ax25Multicast)
        mcast_fixed_add=[],             # calls with a fixed address (sysop/SETAXIP)
        mcast_welcome_on=True,          # notice 'please register' to non-members, on as in the dev branch
        mcast_welcome_cooldown=10,      # minutes between welcome notices per station, 0 = every frame
        mcast_welcome_max_per_min=20,   # protection, 0 = off
        mcast_member_max_pps=20,        # frames per second and member, excess dropped, 0 = off (decision A, 22.12.)
        mcast_welcome_text='',          # '' = standard text DE/EN
    )

def getNew_mcast_channel_cfg(channel_id: int):
    return dict(
        ch_id=int(channel_id),
        ch_name='Lobby',
        ch_private=False,
        ch_members=[],
        ch_rx_feed=False,               # feed own station/RX-Echo into the channel (DEV-Multicast M3)
    )
#####################################################
# Shutdown (DEV-Core PRIO 34, core/shutdown_disconnect.py reads it, clamps 0..120)
def getNew_shutdown_cfg():
    return dict(
        disconnect_timeout=10,          # s: soft disconnect of all links, then hard; 0 = hard at once
    )

#####################################################
# 1Wire
def getNew_1wire_cfg():
    return dict(
        loop_timer=60,
        sensor_cfg={},
    )

def getNew_1wire_device_cfg(device_path: str):
    return dict(
        device_path=str(device_path),
        device_value=None,
        StringVar='',
    )

#####################################################
# GPIO
def getNew_gpio_cfg():
    return dict(
    )

def getNew_gpio_pin_cfg(pin: int):
    return f"pin_{int(pin)}", dict(
                pin=int(pin),
                pin_dir_in=False,
                polarity_high=1,    # Pull to LOW = 0 | Pull to HIGH = 1
                value=False,        # True/False/None = no state set on init(pin setup)
                task_name='',
                task_timer=1,       # Sec
                blink=1,            # Sec / 0 = Off
                hold_timer=0,       # 0 = until Alarm reset
    )

#####################################################
# Rechte Management

def getNew_globalRights():
    return dict(
        default_level                   = 'guest',  # N54: unknown stations = guest (TNN read-only commands)
        remote_access_allowed           = True,     #
        login_required_for_extended     = True,     # Erweiterte Rechte nur mit Login?
        block_list                      = [],       # Globale Blockliste

    )


def getNew_PRP_cfg():
    return dict(
        handshake_always=False,     # PRIO 171: send the handshake on its own (sysop stations only)
        cli_esc_always=True,        # CLI-ESC standardmäßig im Handshake aktivieren
        handshake_timeout=90,       # Sekunden bis ein unbeantworteter Handshake verworfen wird
        admin_run_cmd=False,        # PRP-Admin RUN_COMMAND erlauben (Standard: aus!)
        admin_run_cmd_whitelist=[], # Erlaubte Befehle (erstes Wort). Leer = keiner (N41)
        ui_enabled=False,           # PRIO 76: PRP datagrams over UI frames (off; local only, keys per pair)
        ui_mode='normal',           # burst planner: passive / normal / aggressive (prp/prp_ui/burst.py)
        ui_obj_enabled=False,       # spec appendix C: objects over UI frames (off; local only)
        ui_obj_passive=False,       # collect pieces of others' transfers (C.10)
        ui_obj_mode='passive',      # burst planner mode for object pieces (D3)
        ui_obj_bc_from=[],          # broadcast senders accepted (calls without SSID)
        ui_gpio_enabled=False,      # PRIO 106: remote GPIO as PRP-UI service 1 (off; local only; PRP_GPIO.md)
        admin_shell=False,          # PRIO 104: line shell over PRP-Admin (off; local only, shell key per pair; spec D)
        admin_shell_calls=[],       # admin calls with SSID allowed to open it ('all'/'*' do not count)
        admin_shell_root_ok=False,  # PRIO 104 K-3: allow the shell while PoPT runs as root (off; local only)
        admin_shell_transcript=False,   # PRIO 104 K-5: keep the shell output in data/prp_shell/ (off; local only)
    )

def getNew_RightLevelTab():
    from cli.cli_const import CLI_MINIMAL_CMDS, CLI_DEF_CMD_ALL, CLI_GUEST_CMDS, CLI_TELNET_GUEST_CMDS
    # N54: 'all' in no_login counts only after the SYS/PRP login (UserDB/rights_manager.granted): without
    # login 'admin' is like 'basic'. PRP admin only for 'admin', never through with_login of another level.
    return {
            'guest': {
                'no_login': list(CLI_GUEST_CMDS),   # N54: TNN-like read-only commands (unknown stations)
                'with_login': []  # Nichts zusätzlich
            },
            'minimal': {
                'no_login': list(CLI_MINIMAL_CMDS),     # the old 'guest' (quit/help) + TIME/STAT, restricted
                'with_login': []
            },
            'telnet_guest': {
                'no_login': list(CLI_TELNET_GUEST_CMDS),  # fixed level of the anonymous telnet guest (R-M2)
                'with_login': []
            },
            'basic': {
                'no_login': ['cli_esc'] + CLI_DEF_CMD_ALL,
                'with_login': ['gui_rem_mon']
            },
            'extended': {
                'no_login': ['gui_rem_mon', 'cli_rem_mon', 'cli_esc'] + CLI_DEF_CMD_ALL,
                'with_login': ['all']
            },
            'admin': {
                'no_login': ['all'],  # N54: without login like 'basic', 'all' only after the login
                'with_login': ['all']
            }
        }
