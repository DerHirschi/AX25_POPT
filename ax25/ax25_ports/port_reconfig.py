"""
PRIO 157 (KOORDINATION>CORE-174/175, R79): which changed port settings a running port takes over, and how.

Every key of cfg/default_config.getNew_port_cfg has one class:

    LIVE      the running port takes it over at once (it reads the key from its _port_cfg at use time, or a
              cached value is refreshed by AX25Port.reconfigure); new connections take it anyway
    NEW_CONN  only new connections take it (AX25Conn copies the saved config when it is built); running links
              keep their values - nothing is changed under a running link
    RESTART   only at the open of the device / built into a helper at the start: the port is restarted (its
              connections are ended first, core/port_manager._reinit_port)

A key that is not in the tables counts as RESTART (fail safe: a new key nobody classified restarts as before).
parm_StationCalls (the own calls of the port): LIVE, but NEW_CONN when a call that leaves the port is used by a
running link (it keeps working: frames of running links are found by their uid, not by the call list).

Some port types take more keys live (KISS: the TNC parameters, Telnet: its own table); they pass them as
extra_live. Tk-free, no I/O (Python >= 3.8).
"""

LIVE = 'live'
NEW_CONN = 'new_conn'
RESTART = 'restart'
NONE = 'none'
EFFECT_ORDER = (NONE, LIVE, NEW_CONN, RESTART)      # the effect of a change is its strongest key class

DISPLAY_KEYS = frozenset(('parm_PortName', 'parm_mon_clr_tx', 'parm_mon_clr_rx', 'parm_mon_clr_bg'))

LIVE_KEYS = DISPLAY_KEYS | frozenset((
    'parm_port_kind',               # statistics / DX mode read it at use time
    'parm_TXD',                     # port: TX delay at use time, digi wait refreshed; links: NEW_CONN part below
    'parm_digi_TXD_factor',         # digi wait refreshed by reconfigure
    'parm_digi_max_links',
    'parm_baud',                    # port: airtime at use time; links copy it when built
    'parm_MaxFrame',                # port: UI/digi bursts at use time; links copy it when built
    'parm_dev_reconnect', 'parm_dev_backoff_max',        # read per reconnect attempt
    'parm_tcp_connect_timeout',     # read at the next (re)connect
    'parm_kernel_outgoing',         # per frame
    'parm_rx_wait_bypass',
    'parm_ui_gateway',
    'parm_axip_watch', 'parm_axip_i_dupe_s', 'parm_axip_watch_block',
    'parm_axip_block_after', 'parm_axip_block_for', 'parm_axip_block_answer_s',
    'parm_timing_auto', 'parm_timing_auto_txd_min', 'parm_timing_auto_txd_max',
    'parm_timing_auto_t1_min_min', 'parm_timing_auto_t1_min_max',
    'parm_timing_auto_maxframe_min', 'parm_timing_auto_maxframe_max',
))

NEW_CONN_KEYS = frozenset((
    'parm_PacLen', 'parm_MaxFrameAuto',
    'parm_PacLen_auto_max',         # C4: the cap of the learnt PacLen, read per connection (KOORDINATION>CORE-248)
    'parm_T1_min', 'parm_T1_max', 'parm_T1_jitter', 'parm_T1_hold_total', 'parm_T1_hold_dcd',
    'parm_T2', 'parm_T2_auto', 'parm_T2_learn', 'parm_T3', 'parm_N2', 'parm_frmr_resets_max',
    'parm_full_duplex',
    'parm_rnr_courtesy', 'parm_rnr_courtesy_hold_s', 'parm_rnr_courtesy_max_s', 'parm_rnr_courtesy_rr_min_s',
    'parm_rnr_courtesy_active_s', 'parm_rnr_courtesy_ui', 'parm_rnr_courtesy_own',
    'parm_eax_mode', 'parm_eax_maxframe', 'parm_eax_fallback_tries', 'parm_eax_dm_fallback',
    'parm_eax_burst_max_s', 'parm_eax_xid', 'parm_eax_xid_answer_s',
))

# for the report table (doc, tests): restart keys named on purpose. Every other unknown key restarts as well.
RESTART_KEYS = frozenset((
    'parm_PortNr', 'parm_PortTyp', 'parm_PortParm',
    'parm_serial_rts', 'parm_serial_dtr', 'parm_serial_xonxoff', 'parm_serial_apply_lines',
    'parm_serial_bytesize', 'parm_serial_parity', 'parm_serial_stopbits', 'parm_serial_rtscts',  # B25: at the open
    'parm_serial_write_timeout', 'parm_tcp_send_timeout', 'parm_kiss_banner_wait', 'parm_kiss_close_wait',
    'parm_kiss_is_on', 'parm_set_kiss_param', 'parm_kiss_send_init', 'parm_kiss_send_close',
    'parm_kiss_init_cmd', 'parm_kiss_end_cmd', 'parm_kiss_smack', 'parm_kiss_channel',
    'parm_kiss_TXD', 'parm_kiss_Pers', 'parm_kiss_Slot', 'parm_kiss_Tail', 'parm_kiss_F_Duplex',  # KISS: live
    'parm_kiss_multi_ch', 'parm_kiss_multi_master',
    'parm_agw_port', 'parm_agw_flow', 'parm_agw_outstanding',
    'parm_tnc_probe', 'parm_tnc_probe_kiss_exit', 'parm_tnc_auto_kiss', 'parm_tnc_store_ok',
    'parm_axip_Multicast', 'parm_Multicast_anti_spam',
    'parm_telnet',                  # Telnet port: live by its own reconfigure
    'parm_ext_instance', 'parm_tx_confirm', 'parm_tnc2emu', 'parm_intern_peer',
    'parm_dcd_source', 'parm_dcd_gpio_pin', 'parm_dcd_gpio_active_low', 'parm_dcd_gpio_debounce_ms',
    'parm_dcd_gpio_hold_ms',
    'parm_ptt_gpio_pin', 'parm_ptt_gpio_active_low', 'parm_ptt_gpio_debounce_ms',  # R79 S2: read at the restart
    'parm_carrier_max_s',           # R83 N3: read at the device start (_cg_start, 6PACK tx_stuck_s)
    'parm_dama_slave_mode', 'parm_dama_masters', 'parm_dama_min_frames', 'parm_dama_window_s',
    'parm_dama_lost_s', 'parm_dama_back_s', 'parm_dama_max_km', 'parm_dama_unknown_ok',
    'parm_dama_master', 'parm_dama_tout_s', 'parm_dama_max_prio', 'parm_dama_idle_after_s',
    'parm_dama_idle_poll_s', 'parm_dama_pause_every_s', 'parm_dama_n2', 'parm_dama_max_poll_violations',
    'parm_dama_mc_rotation',
))

STATION_CALLS = 'parm_StationCalls'


def changed_keys(old_cfg, new_cfg) -> set:
    """ keys whose value differs (a missing key differs from any value) """
    old_cfg, new_cfg = dict(old_cfg or {}), dict(new_cfg or {})
    return {key for key in set(old_cfg) | set(new_cfg)
            if key not in old_cfg or key not in new_cfg or old_cfg[key] != new_cfg[key]}


def key_class(key: str, extra_live=frozenset()) -> str:
    if key in extra_live or key in LIVE_KEYS:
        return LIVE
    if key in NEW_CONN_KEYS:
        return NEW_CONN
    return RESTART


def _calls(value) -> set:
    try:
        return {str(c).upper() for c in (value or [])}
    except TypeError:
        return set()


def classify(old_cfg, new_cfg, busy_calls=(), extra_live=frozenset()) -> dict:
    """ {key: class} of the changed keys. busy_calls: own calls running links of the port use (upper case);
        a station call that leaves the port while one of them uses it is NEW_CONN (coordination (1)) """
    old_cfg, new_cfg = dict(old_cfg or {}), dict(new_cfg or {})
    ret = {}
    for key in changed_keys(old_cfg, new_cfg):
        if key == STATION_CALLS:
            gone = _calls(old_cfg.get(key)) - _calls(new_cfg.get(key))
            ret[key] = NEW_CONN if gone & _calls(busy_calls) else LIVE
        else:
            ret[key] = key_class(key, extra_live)
    return ret


def effect_of(classes: dict) -> str:
    """ the strongest class of a classify() result, NONE when nothing changed """
    effect = NONE
    for cls in (classes or {}).values():
        if EFFECT_ORDER.index(cls) > EFFECT_ORDER.index(effect):
            effect = cls
    return effect


def keys_by_class(classes: dict) -> dict:
    """ {class: sorted keys} - plain data for the log line and the event port_cfg_applied """
    ret = {}
    for key, cls in (classes or {}).items():
        ret.setdefault(cls, []).append(key)
    return {cls: sorted(keys) for cls, keys in ret.items()}
