"""
DAMA diagnosis window texts (PRIO 46, gui/dama/), merged into cfg/string_tab.STR_TABLE.

Prefix dd_. Order like STR_TABLE: DE, EN, NL, FR, CZ, PL, PT, IT, RU, UA, ESP (index 10). DE/EN by hand in _DE_EN;
the other nine languages follow in _TR_DAMA (DEV-GUI); a key missing there falls back to English.
Placeholders {} stay in every language.
"""

_DE_EN = {
    # window
    'dd_title': ('DAMA-Diagnose', 'DAMA diagnosis'),
    'dd_menu': ('DAMA-Diagnose', 'DAMA diagnosis'),
    'dd_ports': ('Ports mit DAMA', 'Ports with DAMA'),
    'dd_no_ports': ('Kein Port mit DAMA (Slave oder Master) und kein DAMA-Master gehört.',
                    'No port with DAMA (slave or master) and no DAMA master heard.'),
    'dd_tab_slave': ('Slave', 'Slave'),
    'dd_tab_master': ('Master', 'Master'),
    'dd_tab_events': ('Ereignisse', 'Events'),
    'dd_side_off': ('Auf diesem Port aus.', 'Off on this port.'),
    'dd_port_settings': ('Port-Einstellungen …', 'Port settings …'),
    'dd_close': ('Schließen', 'Close'),
    'dd_yes': ('ja', 'yes'),
    'dd_no': ('nein', 'no'),
    # port list
    'dd_sum_blocked': ('gesperrt: {}', 'blocked: {}'),
    'dd_sum_master': ('Master: {} Nutzer, Zyklus {}', 'Master: {} users, cycle {}'),
    'dd_sum_slave_on': ('Slave: Master {} aktiv', 'Slave: master {} active'),
    'dd_sum_slave_none': ('Slave: kein Master', 'Slave: no master'),
    'dd_sum_heard_off': ('Master gehört ({}), Slave aus', 'Master heard ({}), slave off'),
    # head lines
    'dd_h_mode': ('Modus', 'Mode'),
    'dd_h_master': ('Aktiver Master', 'Active master'),
    'dd_h_since': ('Aktiv seit', 'Active for'),
    'dd_h_lost_in': ('Verloren in', 'Lost in'),
    'dd_h_polls': ('Polls empfangen', 'Polls received'),
    'dd_h_held': ('Zurückgehalten', 'Held back'),
    'dd_h_blocked': ('Gesperrt', 'Blocked'),
    'dd_h_cycle': ('Zyklus', 'Cycle'),
    'dd_h_current': ('Gerade gepollt', 'Polled now'),
    'dd_h_cycle_time': ('Zykluszeit', 'Cycle time'),
    'dd_cycle_times': ('zuletzt {}, Mittel {}, max {}', 'last {}, avg {}, max {}'),
    'dd_h_poll_load': ('Poll-Last (leere Polls)', 'Poll load (empty polls)'),
    'dd_h_paused': ('Pause', 'Pause'),
    'dd_h_busy': ('Kanal belegt (geschätzt)', 'Channel busy (estimate)'),
    'dd_h_tx_fb': ('TX-Rückmeldung', 'TX feedback'),
    'dd_tx_fb_on': ('ja, Fehler Endzeit Mittel {} s ({} Werte)', 'yes, end time error avg {} s ({} values)'),
    'dd_tx_fb_off': ('nein (Schätzung aus Baudrate)', 'no (estimate from baud rate)'),
    # slave table
    'dd_c_call': ('Rufzeichen', 'Call'),
    'dd_c_last': ('Zuletzt vor', 'Last'),
    'dd_c_polls': ('Polls', 'Polls'),
    'dd_c_proof': ('Antwortet uns', 'Answers us'),
    'dd_c_active': ('Aktiv', 'Active'),
    'dd_c_why': ('Warum nicht übernommen', 'Why not taken'),
    # master table
    'dd_c_state': ('Zustand', 'State'),
    'dd_c_prio': ('Leere Polls', 'Empty polls'),
    'dd_c_tries': ('Versuche (N2)', 'Tries (N2)'),
    'dd_c_frames': ('Rahmen rx/tx', 'Frames rx/tx'),
    'dd_c_violations': ('Verstöße', 'Violations'),
    'dd_c_next': ('Nächster Poll in', 'Next poll in'),
    # events
    'dd_c_age': ('Vor', 'Ago'),
    'dd_c_side': ('Seite', 'Side'),
    'dd_c_kind': ('Art', 'Kind'),
    'dd_c_detail': ('Text', 'Text'),
    'dd_side_slave': ('Slave', 'Slave'),
    'dd_side_master': ('Master', 'Master'),
    # MH list, heading tip of the column 'EAX/DAMA'
    'dd_mh_tip': ('EAX = EAX.25 gehört, DAMA-M = DAMA-Master gehört (24 h), DAMA-S? = vermutlich Nutzer eines '
                  'DAMA-Masters. Eigener Port: DAMA-M\u25cf = unser aktiver Master, DAMA-S = Nutzer unseres '
                  'Master-Zyklus.',
                  'EAX = EAX.25 heard, DAMA-M = DAMA master heard (24 h), DAMA-S? = likely user of a DAMA master. '
                  'Own port: DAMA-M\u25cf = our active master, DAMA-S = user of our master cycle.'),
    # reasons (slave) and states (master)
    'dd_why_lost': ('zu lange nichts gehört', 'nothing heard for too long'),
    'dd_why_no_answer': ('hat uns nie gepollt oder geantwortet', 'never polled or answered us'),
    'dd_why_few_frames': ('zu wenige DAMA-Rahmen', 'too few DAMA frames'),
    'dd_why_not_listed': ('nicht in der Master-Liste des Ports', 'not in the port\'s master list'),
    'dd_why_port_group': ('Portgruppe (noch nicht freigegeben)', 'port group (not released yet)'),
    'dd_st_waiting': ('wartet', 'waiting'),
    'dd_st_polled': ('gepollt', 'polled'),
    'dd_st_sending': ('sendet', 'sending'),
    'dd_st_idle': ('inaktiv', 'idle'),
    'dd_st_gone': ('getrennt', 'gone'),
}

_TR_DAMA = {}


def _build() -> dict:
    table = {}
    for key, (de, en) in _DE_EN.items():
        table[key] = (de, en) + tuple(_TR_DAMA.get(key, (en,) * 9))
    return table


STR_TABLE_DAMA = _build()
