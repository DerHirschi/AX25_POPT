"""
Constants of DAMA slave (ax25/ax25_ports/dama_slave.py, PLAN_PROTOKOLL P7) and DAMA master (dama_master.py,
P11), R60: modes, defaults and limits without the DAMA logic. dama_slave/dama_master keep every name (RANGES,
DAMA_SLAVE_MODES ...: the same objects); the config schema and the protocol settings take them from here.
Constants only.
"""
DAMA_SLAVE_MODES = ('off', 'fixed', 'auto')
DAMA_SLAVE_DEFAULTS = dict(
    dama_slave_mode='off',
    dama_masters=[],            # calls with SSID, first = preferred
    dama_min_frames=3,          # criterion 2: frames ...
    dama_window_s=60.0,         # ... within this time
    dama_lost_s=120.0,          # criterion 4
    dama_back_s=300.0,          # hysteresis back to a more preferred master
    dama_max_km=0,              # criterion 3 (P181 / PRIO 46): a master at most this far away, 0 = no limit
    dama_unknown_ok=True,       # ... a master whose distance is unknown (no locator) passes
)
DAMA_SLAVE_RANGES = dict(dama_min_frames=(1, 100), dama_window_s=(5.0, 3600.0), dama_lost_s=(10.0, 3600.0),
                         dama_back_s=(0.0, 86400.0))
# P181 / PRIO 46 criterion 3: not in DAMA_SLAVE_RANGES yet - that table is the port settings' (schema, protocol
# page); the keys come there with the GUI fields (KOORDINATION decides), until then hand edits of the port config
DAMA_SLAVE_MAX_KM_RANGE = (0, 20000)

DAMA_MASTER_DEFAULTS = dict(
    dama_tout_s=1.0,            # TNN DAMA-Tout 100 = 1 s (0-10 s)
    dama_max_prio=15,           # longest poll interval of an idle user, s
    dama_idle_after_s=600.0,    # no data both ways for this long ...
    dama_idle_poll_s=60.0,      # ... then only every 60 s
    dama_pause_every_s=30.0,    # silent window for new connects
    dama_n2=10,                 # polls without answer -> drop
    dama_max_poll_violations=0,  # 0 = only count
    dama_mc_rotation=True,      # multi connect: one link per station and round
)
DAMA_MASTER_RANGES = dict(dama_tout_s=(0.0, 10.0), dama_max_prio=(1, 60), dama_idle_after_s=(10.0, 86400.0),
                          dama_idle_poll_s=(1.0, 600.0), dama_pause_every_s=(0.0, 3600.0), dama_n2=(1, 100),
                          dama_max_poll_violations=(0, 1000))
