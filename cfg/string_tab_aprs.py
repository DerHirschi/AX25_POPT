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
}


def _build() -> dict:
    table = {}
    for key, (de, en, nl) in _APRS.items():
        table[key] = (de, en, nl) + (en,) * 8
    return table


STR_TABLE_APRS = _build()
