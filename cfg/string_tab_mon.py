"""
DEV-GUI texts for the monitor filter (G4), autoscroll (G5), view (G6) and DX alarm table (G7), merged into cfg/string_tab.STR_TABLE.

Prefixes: monf_, asc_, view_, dxa_. (Texts of the settings tab "Monitor colours": cfg_monc_* in cfg/string_tab_config.py.) Order like STR_TABLE: DE, EN, NL, FR, CZ, PL, PT, IT, RU, UA, ESP (index 10).
DE/EN written by hand in _DE_EN; the other nine languages in _TR_MON were translated by an AI agent
and keep placeholders ({}) and technical terms (PID, SSID). A key missing in _TR_MON falls back to English.
"""

_DE_EN = {
    'monf_title': ('Monitor-Filter', 'Monitor filter'),
    'monf_edit': ('Filter …', 'Filter …'),
    'monf_enabled': ('Filter aktiv', 'Filter active'),
    'monf_calls': ('Rufzeichen', 'Callsigns'),
    'monf_calls_hint': ('Mehrere mit Komma trennen; * und ? als Platzhalter; ohne SSID passt jede SSID.',
                        'Separate several with commas; * and ? as wildcards; without SSID every SSID matches.'),
    'monf_from': ('von', 'from'),
    'monf_to': ('an', 'to'),
    'monf_via': ('via', 'via'),
    'monf_ctl': ('Frametyp', 'Frame type'),
    'monf_pid': ('PID (nur I und UI)', 'PID (I and UI only)'),
    'monf_mode_off': ('aus', 'off'),
    'monf_mode_show': ('nur zeigen', 'show only'),
    'monf_mode_hide': ('ausblenden', 'hide'),
    'monf_ok': ('OK', 'OK'),
    'monf_apply': ('Übernehmen', 'Apply'),
    'monf_reset': ('Zurücksetzen', 'Reset'),
    'monf_cancel': ('Abbrechen', 'Cancel'),
    'monf_info_off': ('Filter aus', 'Filter off'),
    'monf_info_on': ('Filter: {}', 'Filter: {}'),
    'monf_info_empty': ('Filter aktiv, keine Regel', 'Filter active, no rule'),
    'asc_new_lines': ('{} neue Zeilen \u2013 ans Ende', '{} new lines \u2013 to the end'),
    'view_fullscreen': ('Vollbild', 'Full screen'),
    'view_menubar': ('Menüleiste', 'Menu bar'),
    'dxa_col_time': ('Alarm', 'Alarm'),
    'dxa_col_reason': ('Grund', 'Reason'),
    'dxa_reason_new': ('Neue Station', 'New station'),
    'dxa_reason_lastseen': ('Wieder da nach {} Tagen', 'Back after {} days'),
    'dxa_reason_dist': ('Entfernung', 'Distance'),
    'dxa_reason_trace': ('APRS-Tracer', 'APRS tracer'),
}

_TR_MON = {
    'monf_title': ('Monitorfilter', 'Filtre du moniteur', 'Filtr monitoru', 'Filtr monitora', 'Filtro do monitor',
                   'Filtro monitor', 'Фильтр монитора', 'Фільтр монітора', 'Filtro del monitor'),
    'monf_edit': ('Filter …', 'Filtre …', 'Filtr …', 'Filtr …', 'Filtro …', 'Filtro …', 'Фильтр …', 'Фільтр …',
                  'Filtro …'),
    'monf_enabled': ('Filter actief', 'Filtre actif', 'Filtr aktivní', 'Filtr aktywny', 'Filtro ativo',
                     'Filtro attivo', 'Фильтр включён', 'Фільтр увімкнено', 'Filtro activo'),
    'monf_calls': ('Roepnamen', 'Indicatifs', 'Volací znaky', 'Znaki wywoławcze', 'Indicativos', 'Nominativi',
                   'Позывные', 'Позивні', 'Indicativos'),
    'monf_calls_hint': ('Meerdere scheiden met komma; * en ? als jokers; zonder SSID past elke SSID.',
                        'Séparer plusieurs par des virgules ; * et ? comme jokers ; sans SSID, tout SSID correspond.',
                        'Více oddělte čárkou; * a ? jako zástupné znaky; bez SSID odpovídá každé SSID.',
                        'Kilka oddziel przecinkami; * i ? jako symbole wieloznaczne; bez SSID pasuje każdy SSID.',
                        'Separe vários com vírgulas; * e ? como curingas; sem SSID qualquer SSID corresponde.',
                        'Separare più voci con virgole; * e ? come jolly; senza SSID corrisponde ogni SSID.',
                        'Несколько через запятую; * и ? как шаблоны; без SSID подходит любой SSID.',
                        'Кілька через кому; * і ? як шаблони; без SSID підходить будь-який SSID.',
                        'Separe varios con comas; * y ? como comodines; sin SSID coincide cualquier SSID.'),
    'monf_from': ('van', 'de', 'od', 'od', 'de', 'da', 'от', 'від', 'de'),
    'monf_to': ('naar', 'à', 'pro', 'do', 'para', 'a', 'к', 'до', 'a'),
    'monf_ctl': ('Frametype', 'Type de trame', 'Typ rámce', 'Typ ramki', 'Tipo de trama', 'Tipo di frame',
                 'Тип кадра', 'Тип кадру', 'Tipo de trama'),
    'monf_pid': ('PID (alleen I en UI)', 'PID (I et UI seulement)', 'PID (jen I a UI)', 'PID (tylko I i UI)',
                 'PID (só I e UI)', 'PID (solo I e UI)', 'PID (только I и UI)', 'PID (лише I і UI)',
                 'PID (solo I y UI)'),
    'monf_mode_off': ('uit', 'désactivé', 'vyp.', 'wył.', 'desligado', 'spento', 'выкл.', 'вимк.', 'apagado'),
    'monf_mode_show': ('alleen tonen', 'afficher seulement', 'jen zobrazit', 'tylko pokaż', 'mostrar só',
                       'mostra solo', 'только показать', 'лише показати', 'mostrar solo'),
    'monf_mode_hide': ('verbergen', 'masquer', 'skrýt', 'ukryj', 'ocultar', 'nascondi', 'скрыть', 'приховати',
                       'ocultar'),
    'monf_apply': ('Toepassen', 'Appliquer', 'Použít', 'Zastosuj', 'Aplicar', 'Applica', 'Применить',
                   'Застосувати', 'Aplicar'),
    'monf_reset': ('Herstellen', 'Réinitialiser', 'Obnovit', 'Resetuj', 'Repor', 'Ripristina', 'Сбросить',
                   'Скинути', 'Restablecer'),
    'monf_cancel': ('Annuleren', 'Annuler', 'Zrušit', 'Anuluj', 'Cancelar', 'Annulla', 'Отмена', 'Скасувати',
                    'Cancelar'),
    'monf_info_off': ('Filter uit', 'Filtre désactivé', 'Filtr vypnut', 'Filtr wyłączony', 'Filtro desligado',
                      'Filtro spento', 'Фильтр выключен', 'Фільтр вимкнено', 'Filtro apagado'),
    'monf_info_on': ('Filter: {}', 'Filtre : {}', 'Filtr: {}', 'Filtr: {}', 'Filtro: {}', 'Filtro: {}',
                     'Фильтр: {}', 'Фільтр: {}', 'Filtro: {}'),
    'monf_info_empty': ('Filter actief, geen regel', 'Filtre actif, aucune règle', 'Filtr aktivní, žádné pravidlo',
                        'Filtr aktywny, brak reguły', 'Filtro ativo, sem regra', 'Filtro attivo, nessuna regola',
                        'Фильтр включён, правил нет', 'Фільтр увімкнено, правил немає',
                        'Filtro activo, sin regla'),
    'asc_new_lines': ('{} nieuwe regels \u2013 naar het einde', '{} nouvelles lignes \u2013 aller à la fin',
                      '{} nových řádků \u2013 na konec', '{} nowych wierszy \u2013 na koniec',
                      '{} novas linhas \u2013 ir para o fim', '{} nuove righe \u2013 vai alla fine',
                      '{} новых строк \u2013 в конец', '{} нових рядків \u2013 у кінець',
                      '{} líneas nuevas \u2013 ir al final'),
    'view_fullscreen': ('Volledig scherm', 'Plein écran', 'Celá obrazovka', 'Pełny ekran', 'Ecrã inteiro',
                        'Schermo intero', 'Полный экран', 'Повний екран', 'Pantalla completa'),
    'view_menubar': ('Menubalk', 'Barre de menus', 'Panel nabídek', 'Pasek menu', 'Barra de menus',
                     'Barra dei menu', 'Строка меню', 'Рядок меню', 'Barra de menús'),
    'dxa_col_time': ('Alarm', 'Alarme', 'Alarm', 'Alarm', 'Alarme', 'Allarme', 'Тревога', 'Тривога', 'Alarma'),
    'dxa_col_reason': ('Reden', 'Raison', 'Důvod', 'Powód', 'Motivo', 'Motivo', 'Причина', 'Причина', 'Motivo'),
    'dxa_reason_new': ('Nieuw station', 'Nouvelle station', 'Nová stanice', 'Nowa stacja', 'Nova estação',
                       'Nuova stazione', 'Новая станция', 'Нова станція', 'Estación nueva'),
    'dxa_reason_lastseen': ('Terug na {} dagen', 'De retour après {} jours', 'Zpět po {} dnech',
                            'Powrót po {} dniach', 'De volta após {} dias', 'Di nuovo dopo {} giorni',
                            'Снова после {} дн.', 'Знову після {} дн.', 'De vuelta tras {} días'),
    'dxa_reason_dist': ('Afstand', 'Distance', 'Vzdálenost', 'Odległość', 'Distância', 'Distanza', 'Расстояние',
                        'Відстань', 'Distancia'),
    'dxa_reason_trace': ('APRS-tracer', 'Traceur APRS', 'APRS tracer', 'Tracer APRS', 'Rastreador APRS',
                         'Tracer APRS', 'APRS-трассировщик', 'APRS-трасувальник', 'Rastreador APRS'),
}


def _build() -> dict:
    table = {}
    for key, (de, en) in _DE_EN.items():
        table[key] = (de, en) + tuple(_TR_MON.get(key, (en,) * 9))
    return table


STR_TABLE_MON = _build()
