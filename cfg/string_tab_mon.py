"""
DEV-GUI texts for the monitor filter (G4), merged into cfg/string_tab.STR_TABLE.

Prefix: monf_. Order like STR_TABLE: DE, EN, NL, FR, CZ, PL, PT, IT, RU, UA, ESP (index 10).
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
}


def _build() -> dict:
    table = {}
    for key, (de, en) in _DE_EN.items():
        table[key] = (de, en) + tuple(_TR_MON.get(key, (en,) * 9))
    return table


STR_TABLE_MON = _build()
