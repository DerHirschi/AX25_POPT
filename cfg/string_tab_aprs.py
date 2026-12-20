"""
DEV-APRS texts (PRIO 23: statistics provider 'aprs', APRS weather window and monitor), merged into
cfg/string_tab.STR_TABLE.

Order like STR_TABLE: DE, EN, NL, FR, CZ, PL, PT, IT, RU, UA, ESP (index 10). DE/EN/NL by hand in
_APRS; the other eight languages follow via DEV-GUI, until then English.
"""

_APRS = {
    # statistics provider 'aprs' (ax25aprs/aprs_stat_provider.py)
    'stat_area_aprs': ('APRS', 'APRS', 'APRS'),
    'stat_aprs_no_db': ('keine Datenbank', 'no database', 'geen database'),
    'stat_v_aprs_wx': ('Wetterstationen', 'Weather stations', 'Weerstations'),
    'stat_t_aprs_wx_stations': ('Wetterstationen', 'Weather stations', 'Weerstations'),
    'stat_k_aprs_wx_stations': ('Wetterstationen gehört', 'Weather stations heard', 'Weerstations gehoord'),
    'stat_m_wx_temp': ('Temperatur', 'Temperature', 'Temperatuur'),
    'stat_m_wx_pressure': ('Luftdruck', 'Air pressure', 'Luchtdruk'),
    'stat_m_wx_humidity': ('Luftfeuchte', 'Humidity', 'Luchtvochtigheid'),
    'stat_m_wx_wind': ('Wind', 'Wind', 'Wind'),
    'stat_m_wx_gust': ('Böen', 'Gusts', 'Windstoten'),
    'stat_m_wx_wind_dir': ('Windrichtung °', 'Wind direction °', 'Windrichting °'),
    'stat_m_wx_rain_1h': ('Regen 1 h', 'Rain 1 h', 'Regen 1 u'),
    'stat_m_wx_rain_24h': ('Regen 24 h', 'Rain 24 h', 'Regen 24 u'),
    'stat_m_wx_rain_day': ('Regen seit Mitternacht', 'Rain since midnight', 'Regen sinds middernacht'),
    'stat_m_wx_lum': ('Helligkeit W/m²', 'Luminosity W/m²', 'Lichtsterkte W/m²'),
    'stat_c_aprs_call': ('Rufzeichen', 'Call', 'Roepnaam'),
    'stat_c_aprs_last': ('Zuletzt', 'Last', 'Laatst'),
    'stat_c_aprs_port': ('Port', 'Port', 'Poort'),
    'stat_c_aprs_locator': ('Locator', 'Locator', 'Locator'),
    'stat_c_aprs_distance': ('Entfernung', 'Distance', 'Afstand'),
    'stat_c_aprs_temp': ('Temp.', 'Temp.', 'Temp.'),
    'stat_c_aprs_humidity': ('Feuchte', 'Humidity', 'Vochtigheid'),
    'stat_c_aprs_pressure': ('Druck', 'Pressure', 'Druk'),
    'stat_c_aprs_wind': ('Wind', 'Wind', 'Wind'),
    'stat_c_aprs_gust': ('Böen', 'Gusts', 'Windstoten'),
    'stat_c_aprs_wind_dir': ('Richtung °', 'Direction °', 'Richting °'),
    'stat_c_aprs_rain_1h': ('Regen 1 h', 'Rain 1 h', 'Regen 1 u'),
    'stat_c_aprs_rain_24h': ('Regen 24 h', 'Rain 24 h', 'Regen 24 u'),
    'stat_c_aprs_rain_day': ('Regen heute', 'Rain today', 'Regen vandaag'),
    'stat_c_aprs_lum': ('Licht W/m²', 'Light W/m²', 'Licht W/m²'),
    'stat_c_aprs_comment': ('Kommentar', 'Comment', 'Commentaar'),
    # weather window (gui/aprs/guiAPRS_wx_win.py, G2)
    'aprs_wx_title': ('APRS-Wetterstationen', 'APRS weather stations', 'APRS-weerstations'),
    'aprs_wx_c_last': ('Zuletzt', 'Last', 'Laatst'),
    'aprs_wx_list_period': ('Gehört in:', 'Heard within:', 'Gehoord in:'),
    'aprs_wx_plot_period': ('Zeitraum:', 'Period:', 'Periode:'),
    'aprs_wx_search': ('Suche:', 'Search:', 'Zoeken:'),
    'aprs_wx_src_all': ('alle', 'all', 'alle'),
    'aprs_wx_src_rf': ('nur RF', 'RF only', 'alleen RF'),
    'aprs_wx_src_is': ('nur APRS-IS', 'APRS-IS only', 'alleen APRS-IS'),
    'aprs_wx_count': ('{} von {} Stationen', '{} of {} stations', '{} van {} stations'),
    'aprs_wx_no_station': ('Station in der Liste wählen', 'Choose a station in the list', 'Kies een station in de lijst'),
    'aprs_wx_hidden': ('{n} Graph(en) ausgeblendet – Fenster vergrößern', '{n} graph(s) hidden – enlarge the window',
                       '{n} grafiek(en) verborgen – venster vergroten'),
    'aprs_wx_no_data': ('keine Daten im Zeitraum', 'no data in this period', 'geen gegevens in deze periode'),
    'aprs_wx_loading': ('lädt …', 'loading …', 'laden …'),
    'aprs_wx_last': ('zuletzt {} (vor {} min)', 'last {} ({} min ago)', 'laatst {} ({} min geleden)'),
    'aprs_wx_g_temp': ('Temperatur', 'Temperature', 'Temperatuur'),
    'aprs_wx_g_dewpoint': ('Taupunkt', 'Dew point', 'Dauwpunt'),
    'aprs_wx_g_pressure': ('Druck', 'Pressure', 'Druk'),
    'aprs_wx_g_wind': ('Wind', 'Wind', 'Wind'),
    'aprs_wx_g_rain': ('Regen', 'Rain', 'Regen'),
    'aprs_wx_g_humidity': ('Feuchte', 'Humidity', 'Vochtigheid'),
    'aprs_wx_g_lum': ('Helligkeit', 'Luminosity', 'Lichtsterkte'),
    'aprs_wx_m_new_win': ('Graphen in neuem Fenster', 'Graphs in a new window', 'Grafieken in nieuw venster'),
    'aprs_wx_m_csv': ('Als CSV exportieren …', 'Export as CSV …', 'Exporteren als CSV …'),
    'aprs_wx_m_delete': ('Daten dieser Station löschen', 'Delete data of this station', 'Gegevens van dit station wissen'),
    'aprs_wx_del_station': ('Alle Wetterdaten von {} löschen?', 'Delete all weather data of {}?',
                            'Alle weergegevens van {} wissen?'),
    'aprs_wx_keep_days': ('Wetterdaten behalten (Tage, 0 = immer)', 'Keep weather data (days, 0 = forever)',
                          'Weergegevens bewaren (dagen, 0 = altijd)'),
}


def _build() -> dict:
    table = {}
    for key, (de, en, nl) in _APRS.items():
        table[key] = (de, en, nl) + (en,) * 8
    return table


STR_TABLE_APRS = _build()
