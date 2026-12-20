"""
DEV-Statistik texts for the statistics window (S4) and the statistics providers (core/statistics),
merged into cfg/string_tab.STR_TABLE.

Prefix: stat_ (window: stat_win_*, areas: stat_area_*, views: stat_v_*, metrics: stat_m_*, tables:
stat_t_*, columns: stat_c_*, KPIs: stat_k_*, reasons: stat_no_*). Order like STR_TABLE: DE, EN, NL, FR,
CZ, PL, PT, IT, RU, UA, ESP (index 10). DE/EN by hand in _DE_EN; the other nine languages follow in
_TR_STAT (DEV-GUI); a key missing there falls back to English.
"""

_DE_EN = {
    # window
    'stat_win_title': ('Statistik', 'Statistics'),
    'stat_win_period': ('Zeitraum', 'Period'),
    'stat_win_p_1h': ('1 h', '1 h'),
    'stat_win_p_24h': ('24 h', '24 h'),
    'stat_win_p_7d': ('7 T', '7 d'),
    'stat_win_p_30d': ('30 T', '30 d'),
    'stat_win_p_1y': ('1 J', '1 y'),
    'stat_win_p_all': ('Alles', 'All'),
    'stat_win_from_to': ('{} bis {}', '{} to {}'),
    'stat_win_earlier': ('Früher', 'Earlier'),
    'stat_win_later': ('Später', 'Later'),
    'stat_win_back': ('Zurück', 'Back'),
    'stat_win_reload': ('Neu laden', 'Reload'),
    'stat_win_resolution': ('Auflösung', 'Resolution'),
    'stat_win_r_auto': ('auto', 'auto'),
    'stat_win_r_minute': ('Minute', 'Minute'),
    'stat_win_r_hour': ('Stunde', 'Hour'),
    'stat_win_r_day': ('Tag', 'Day'),
    'stat_win_compare': ('Vergleich', 'Compare'),
    'stat_win_c_off': ('aus', 'off'),
    'stat_win_c_prev': ('Zeitraum davor', 'Period before'),
    'stat_win_c_year': ('Vorjahr', 'Year before'),
    'stat_win_entities': ('Auswahl', 'Selection'),
    'stat_win_all': ('alle', 'all'),
    'stat_win_loading': ('Lade …', 'Loading …'),
    'stat_win_ready': ('Daten: {} Abfragen', 'Data: {} requests'),
    'stat_win_no_data': ('Keine Daten', 'No data'),
    'stat_win_not_available': ('Nicht verfügbar: {}', 'Not available: {}'),
    'stat_win_no_view': ('Für diesen Bereich gibt es noch keine Ansicht.', 'No view for this area yet.'),
    'stat_win_events': ('Ereignisse', 'Events'),
    'stat_win_kpis': ('Kennzahlen', 'Key figures'),
    'stat_win_ev_time': ('Zeit', 'Time'),
    'stat_win_ev_area': ('Bereich', 'Area'),
    'stat_win_ev_text': ('Ereignis', 'Event'),
    'stat_win_zoom_hint': ('Im Graph ziehen: Zeitraum wählen', 'Drag in a chart: choose the period'),
    'stat_win_hour_sum': ('Summe je Stunde', 'sum per hour'),
    'stat_win_hour_mean': ('Mittel je Stunde', 'mean per hour'),
    # BW plot in the main window side frame (gui/guiMain/frames/guiMain_BwPlotFrame.py)
    'stat_bw_now': ('jetzt', 'now'),
    'stat_bw_tab': ('Last', 'Load'),
    # compact chart toolbar (gui/plots/compact_toolbar.py, also used by other windows)
    'stat_tb_home': ('Ganze Ansicht', 'Whole view'),
    'stat_tb_back': ('Zurück', 'Back'),
    'stat_tb_forward': ('Vor', 'Forward'),
    'stat_tb_pan': ('Verschieben (Maus ziehen)', 'Pan (drag with the mouse)'),
    'stat_tb_zoom': ('Ausschnitt vergrößern (Rechteck ziehen)', 'Zoom (drag a rectangle)'),
    'stat_tb_save': ('Als Bild speichern', 'Save as image'),
    # areas and reasons (hub/providers)
    'stat_area_overview': ('Übersicht', 'Overview'),
    'stat_area_ports': ('Ports', 'Ports'),
    'stat_not_available': ('nicht verfügbar', 'not available'),
    'stat_no_mh': ('keine MH-Daten', 'no MH data'),
    'stat_no_db': ('keine Datenbank', 'no database'),
    # ports provider: views, panels, tables, columns, metrics, KPIs
    'stat_v_port_traffic': ('Verkehr', 'Traffic'),
    'stat_v_port_load': ('Belegung', 'Load'),
    'stat_v_port_quality': ('Fehler/Qualität', 'Errors/quality'),
    'stat_v_port_profile': ('Tagesprofil', 'Daily profile'),
    'stat_p_frames_by_type': ('Frames nach Typ', 'Frames by type'),
    'stat_t_types': ('Frametypen', 'Frame types'),
    'stat_t_ports': ('Ports', 'Ports'),
    'stat_c_type': ('Typ', 'Type'),
    'stat_c_count': ('Anzahl', 'Count'),
    'stat_c_bytes': ('Bytes', 'Bytes'),
    'stat_c_share': ('Anteil', 'Share'),
    'stat_c_avg_size': ('Ø Größe', 'Avg size'),
    'stat_c_port': ('Port', 'Port'),
    'stat_c_frames': ('Frames', 'Frames'),
    'stat_c_n_i': ('I-Frames', 'I frames'),
    'stat_c_n_ui': ('UI-Frames', 'UI frames'),
    'stat_c_payload': ('Nutzdaten', 'Payload'),
    'stat_c_header': ('Header', 'Header'),
    'stat_c_n_rej': ('REJ', 'REJ'),
    'stat_c_busy': ('Belegung', 'Load'),
    'stat_m_frames': ('Frames', 'Frames'),
    'stat_m_bytes': ('Bytes (mit Header)', 'Bytes (with header)'),
    'stat_m_payload': ('Nutzdaten', 'Payload'),
    'stat_m_busy': ('Belegung %', 'Load %'),
    'stat_m_rej_ratio': ('REJ je I-Frame %', 'REJ per I frame %'),
    'stat_k_frames': ('Frames', 'Frames'),
    'stat_k_bytes': ('Bytes', 'Bytes'),
    'stat_k_active_ports': ('Aktive Ports', 'Active ports'),
    'stat_k_busy_max': ('Höchste Belegung (10 min)', 'Highest load (10 min)'),
}
# frame types: counts and bytes per type (names stay as on the air)
for _ft in ('I', 'SABM', 'DM', 'DISC', 'REJ', 'SREJ', 'RR', 'RNR', 'UI', 'UA', 'FRMR'):
    _DE_EN[f'stat_m_n_{_ft}'] = (f'{_ft} (Anzahl)', f'{_ft} (count)')
    _DE_EN[f'stat_m_bytes_{_ft}'] = (f'{_ft} (Bytes)', f'{_ft} (bytes)')

# NL, FR, CZ, PL, PT, IT, RU, UA, ESP - filled by DEV-GUI
_TR_STAT = {}

# DEV-Multicast (M4): statistics provider 'mcast' (ax25/ax25_ports/mcast/stat_provider.py)
# key: (DE, EN, NL); the other eight languages follow via DEV-GUI, until then English
_MCAST = {
    'stat_area_mcast': ('MCast-Server', 'MCast server', 'MCast-server'),
    'stat_mcast_no_server': ('kein MCast-Server', 'no MCast server', 'geen MCast-server'),
    'stat_mcast_inactive': ('MCast-Server inaktiv (keine Station mit CLI-Typ MCAST)',
                            'MCast server inactive (no station with CLI type MCAST)',
                            'MCast-server inactief (geen station met CLI-type MCAST)'),
    'stat_v_mcast_overview': ('Übersicht', 'Overview', 'Overzicht'),
    'stat_v_mcast_members': ('Mitglieder', 'Members', 'Leden'),
    'stat_t_mcast_channels': ('Kanäle', 'Channels', 'Kanalen'),
    'stat_t_mcast_members': ('Mitglieder', 'Members', 'Leden'),
    'stat_c_mcast_ch': ('Kanal', 'Channel', 'Kanaal'),
    'stat_c_mcast_name': ('Name', 'Name', 'Naam'),
    'stat_c_mcast_members': ('Mitglieder', 'Members', 'Leden'),
    'stat_c_mcast_active': ('Aktiv', 'Active', 'Actief'),
    'stat_c_mcast_private': ('Privat', 'Private', 'Privé'),
    'stat_c_mcast_rx_feed': ('Eigene Station/RX-Echo', 'Own station/RX echo', 'Eigen station/RX-echo'),
    'stat_c_mcast_call': ('Rufzeichen', 'Call', 'Roepnaam'),
    'stat_c_mcast_idle': ('Zuletzt gehört vor', 'Last heard ago', 'Laatst gehoord geleden'),
    'stat_c_mcast_fixed': ('Feste Adresse', 'Fixed address', 'Vast adres'),
    'stat_c_mcast_host': ('Host (maskiert)', 'Host (masked)', 'Host (gemaskeerd)'),
    'stat_k_mcast_members_active': ('Aktive Mitglieder', 'Active members', 'Actieve leden'),
    'stat_k_mcast_members': ('Mitglieder', 'Members', 'Leden'),
    'stat_k_mcast_learned': ('Gelernte Stationen', 'Learned stations', 'Geleerde stations'),
}
# DEV-Statistik S5 (link run times, per port): window and port view texts, DE/EN/NL
_S5 = {
    'stat_v_port_compare': ('Ports im Vergleich', 'Ports compared', 'Poorten vergeleken'),
    'stat_win_entities': ('Auswahl:', 'Selection:', 'Selectie:'),
    'stat_win_all_entities': ('Alle', 'All', 'Alle'),
}
for _key, (_de, _en, _nl) in _S5.items():
    _DE_EN[_key] = (_de, _en)
    _TR_STAT.setdefault(_key, (_nl,) + (_en,) * 8)

for _key, (_de, _en, _nl) in _MCAST.items():
    _DE_EN[_key] = (_de, _en)
    _TR_STAT.setdefault(_key, (_nl,) + (_en,) * 8)


# DEV-NetRom: statistics provider 'routing' (core/routing/stat_provider.py, link round trip graph)
# key: (DE, EN, NL); the other eight languages follow via DEV-GUI, until then English
_ROUTING = {
    'stat_area_routing': ('Routing', 'Routing', 'Routing'),
    'stat_no_routing': ('Routing nicht aktiv', 'routing not active', 'routing niet actief'),
    'stat_no_routing_history': ('Routing-Verlauf ausgeschaltet', 'routing history switched off',
                                'routing-geschiedenis uitgeschakeld'),
    'stat_v_routing_rtt': ('Laufzeiten', 'Round trip times', 'Looptijden'),
    'stat_v_routing_availability': ('Verfügbarkeit', 'Availability', 'Beschikbaarheid'),
    'stat_v_routing_profile': ('Tagesprofil', 'Daily profile', 'Dagprofiel'),
    'stat_v_routing_distribution': ('Verteilung', 'Distribution', 'Verdeling'),
    'stat_m_routing_rtt_mean': ('Laufzeit Ø', 'Round trip avg', 'Looptijd gem.'),
    'stat_m_routing_rtt_max': ('Laufzeit max.', 'Round trip max', 'Looptijd max.'),
    'stat_m_routing_rtt_min': ('Laufzeit min.', 'Round trip min', 'Looptijd min.'),
    'stat_m_routing_rtt_p90': ('Laufzeit 90 %', 'Round trip 90 %', 'Looptijd 90 %'),
    'stat_m_routing_link_up_pct': ('Link verfügbar', 'Link available', 'Link beschikbaar'),
    'stat_m_routing_rtt_timeouts': ('Laufzeit-Timeouts', 'Round trip timeouts', 'Looptijd-time-outs'),
    'stat_m_routing_flaps': ('Flaps', 'Flaps', 'Flaps'),
    'stat_m_routing_quality': ('Qualität', 'Quality', 'Kwaliteit'),
    'stat_m_routing_his_quality_min': ('Gemeldet min.', 'Reported min', 'Gemeld min.'),
    'stat_m_routing_his_quality_max': ('Gemeldet max.', 'Reported max', 'Gemeld max.'),
    'stat_m_routing_rtt_recent': ('Laufzeit (Einzelmessung)', 'Round trip (single)', 'Looptijd (enkel)'),
    'stat_t_routing_links': ('Links', 'Links', 'Links'),
    'stat_t_routing_rtt_classes': ('Laufzeit-Klassen', 'Round trip classes', 'Looptijdklassen'),
    'stat_c_routing_link': ('Link', 'Link', 'Link'),
    'stat_c_routing_typ': ('Typ', 'Type', 'Type'),
    'stat_c_routing_port': ('Port', 'Port', 'Poort'),
    'stat_c_routing_rtt_now': ('jetzt', 'now', 'nu'),
    'stat_c_routing_rtt_mean': ('Ø', 'avg', 'gem.'),
    'stat_c_routing_rtt_p90': ('90 %', '90 %', '90 %'),
    'stat_c_routing_rtt_max': ('max.', 'max', 'max.'),
    'stat_c_routing_up_pct': ('Verfügbar %', 'Up %', 'Beschikbaar %'),
    'stat_c_routing_timeouts': ('Timeouts', 'Timeouts', 'Time-outs'),
    'stat_c_routing_flaps': ('Flaps', 'Flaps', 'Flaps'),
    'stat_c_routing_trend_pct': ('Trend %', 'Trend %', 'Trend %'),
    'stat_k_routing_links_up': ('Links aktiv', 'Links up', 'Links actief'),
    'stat_k_routing_worst_rtt': ('Schlechtester Link Ø', 'Worst link avg', 'Slechtste link gem.'),
    'stat_k_routing_availability': ('Verfügbarkeit gesamt', 'Total availability', 'Totale beschikbaarheid'),
    'stat_e_routing_link_down': ('Link ab', 'Link down', 'Link weg'),
    'stat_e_routing_link_up': ('Link auf', 'Link up', 'Link op'),
    'stat_e_routing_rtt_timeout': ('Laufzeit-Timeout', 'Round trip timeout', 'Looptijd-time-out'),
}
for _i, _label in enumerate(('< 0,1 s', '< 0,2 s', '< 0,5 s', '< 1 s', '< 2 s', '< 5 s', '< 10 s', '>= 10 s')):
    _ROUTING[f'stat_c_routing_class_{_i}'] = (_label, _label.replace(',', '.'), _label)
for _key, (_de, _en, _nl) in _ROUTING.items():
    _DE_EN[_key] = (_de, _en)
    _TR_STAT.setdefault(_key, (_nl,) + (_en,) * 8)

def _build() -> dict:
    table = {}
    for key, (de, en) in _DE_EN.items():
        table[key] = (de, en) + tuple(_TR_STAT.get(key, (en,) * 9))
    return table


STR_TABLE_STAT = _build()
