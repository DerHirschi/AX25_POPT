"""
Tables of the APRS WX statistics provider (aprs_stat_provider) that the WX window shares (R58, way to S2
ratchet 0). Plain values only: no imports, no state.
"""
MS_TO_KMH = 3.6

# metric id -> (column in the WX plot / series query, kind, unit, factor)
# columns: 0 pressure, 1 humidity, 2 rain_1h, 3 rain_24h, 4 rain_since_midnight, 5 temperature,
#          6 wind_direction, 7 wind_gust, 8 wind_speed, 9 luminosity, ... 15 rx_time
WX_METRICS = {
    'wx_temp':     (5, 'gauge', 'temperature', 1.0),
    'wx_pressure': (0, 'gauge', 'pressure', 1.0),
    'wx_humidity': (1, 'gauge', 'humidity', 1.0),
    'wx_wind':     (8, 'gauge', 'wind', MS_TO_KMH),
    'wx_gust':     (7, 'peak', 'wind', MS_TO_KMH),
    'wx_wind_dir': (6, 'gauge', 'count', 1.0),      # degrees; circular mean
    'wx_rain_1h':  (2, 'peak', 'rain', 1.0),
    'wx_rain_24h': (3, 'peak', 'rain', 1.0),
    'wx_rain_day': (4, 'peak', 'rain', 1.0),
    'wx_lum':      (9, 'gauge', 'count', 1.0),
}
SERIES_TIME_COL = 15
MAX_ALL_STATIONS = 10        # series(entity_ids=None): newest stations only, one DB query each
CLI_LABELS = {'wx_temp': 'Temp', 'wx_pressure': 'Press', 'wx_humidity': 'Hum', 'wx_wind': 'Wind',
              'wx_gust': 'Gust', 'wx_wind_dir': 'Dir', 'wx_rain_1h': 'Rain1h', 'wx_rain_24h': 'Rain24h',
              'wx_rain_day': 'RainDay', 'wx_lum': 'Lum'}

# table 'wx_stations': rows of db.aprsWX_get_data_f_wxTree / aprsWX_get_stations
# 0 rx_time, 1 call, 2 port, 3 locator, 4 distance, 5 pressure, 6 humidity, 7 rain_1h, 8 rain_24h,
# 9 rain_since_midnight, 10 temperature, 11 wind_direction, 12 wind_gust, 13 wind_speed, 14 luminosity,
# 15 comment
STATION_COLUMNS = (
    # id, unit, source column, factor (None: text)
    ('call', 'text', 1, None),
    ('last', 'time', 0, None),
    ('port', 'text', 2, None),
    ('locator', 'text', 3, None),
    ('distance', 'distance', 4, 1.0),
    ('temp', 'temperature', 10, 1.0),
    ('humidity', 'humidity', 6, 1.0),
    ('pressure', 'pressure', 5, 1.0),
    ('wind', 'wind', 13, MS_TO_KMH),
    ('gust', 'wind', 12, MS_TO_KMH),
    ('wind_dir', 'count', 11, 1.0),
    ('rain_1h', 'rain', 7, 1.0),
    ('rain_24h', 'rain', 8, 1.0),
    ('rain_day', 'rain', 9, 1.0),
    ('lum', 'count', 14, 1.0),
    ('comment', 'text', 15, None),
)
