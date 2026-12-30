"""
Texts of DEV-GUI from R82 that belong to no config area (KOORDINATION>GUI-302): the short inner text tabs of the
station settings (GUI-295), the remote window refusal (GUI-297) and the reach dialog note (GUI-300). They stood in
cfg/string_tab_config.py, whose table holds only the config area's own texts (tests/test_cfg_transfer_gui). Full
rows, 11 languages: DE, EN, NL, FR, CS, PL, PT, IT, RU, UK, ES.
"""

# GUI-295 (fit of the tab row of GUI-2: the inner text tabs of the station settings up to 476 px too wide - ES, FR,
# PT, classic): short tab labels; the long keys (c_text, stx_tab, ...) stay for titles and messages. Full 11 rows:
# DE, EN, NL, FR, CS, PL, PT, IT, RU, UK, ES
_FULL_GUI295 = {
    'st_tab_c': ('C-Text', 'C text', 'C-tekst', 'C-texte', 'C text', 'C tekst', 'C texto', 'C testo', 'C-текст',
                 'C-текст', 'C texto'),
    'st_tab_q': ('Quit',) * 11,
    'st_tab_i': ('Info',) * 11,
    'st_tab_li': ('L-Info',) * 11,
    'st_tab_news': ('News', 'News', 'Nieuws', 'Actu', 'Novinky', 'News', 'Notícias', 'News', 'Новости', 'Новини',
                    'Noticias'),
    'st_tab_unknown': ('Unbekannt', 'Unknown', 'Onbekend', 'Inconnu', 'Neznámý', 'Nieznane', 'Desconhecido',
                       'Sconosciuto', 'Неизвестно', 'Невідомо', 'Desconocido'),
    'st_tab_variants': ('Varianten', 'Variants', 'Varianten', 'Variantes', 'Varianty', 'Warianty', 'Variantes',
                        'Varianti', 'Варианты', 'Варіанти', 'Variantes'),
    'st_tab_colors': ('Farben', 'Colours', 'Kleuren', 'Couleurs', 'Barvy', 'Kolory', 'Cores', 'Colori', 'Цвета',
                      'Кольори', 'Colores'),
}


# GUI-297: a window the remote login may not open (its query is for admin only) - guiMain_ToplevelManager.WINDOW_NEEDS
_FULL_GUI297 = {
    'win_need_admin_title': ('Fern-GUI', 'Remote GUI', 'Externe GUI', 'GUI distante', 'Vzdálené GUI', 'Zdalne GUI',
                             'GUI remota', 'GUI remota', 'Удалённый GUI', 'Віддалений GUI', 'GUI remota'),
    'win_need_admin': (
        'Dieses Fenster geht in der Fern-GUI nur mit der Rolle admin.',
        'In the remote GUI this window needs the role admin.',
        'In de externe GUI vereist dit venster de rol admin.',
        'Dans la GUI distante, cette fenêtre exige le rôle admin.',
        'Ve vzdáleném GUI vyžaduje toto okno roli admin.',
        'W zdalnym GUI to okno wymaga roli admin.',
        'Na GUI remota, esta janela exige a função admin.',
        'Nella GUI remota questa finestra richiede il ruolo admin.',
        'В удалённом GUI это окно требует роль admin.',
        'У віддаленому GUI це вікно потребує роль admin.',
        'En la GUI remota, esta ventana requiere el rol admin.'),
}

# KOORDINATION>GUI-300 (PRIO 158): Take over in the dialog 'Reachability ...' writes the core's config
_FULL_GUI300 = {
    'bbs_reach_save_first': (
        'Erst die Eingaben dieses Fensters speichern oder verwerfen, dann übernehmen.',
        'Save or discard the input of this window first, then take over.',
        'Sla eerst de invoer van dit venster op of verwerp ze, neem daarna over.',
        'Enregistrez ou annulez d’abord les saisies de cette fenêtre, puis adoptez.',
        'Nejprve uložte nebo zahoďte zadání tohoto okna, pak převezměte.',
        'Najpierw zapisz lub odrzuć zmiany w tym oknie, potem przejmij.',
        'Primeiro grave ou descarte as entradas desta janela, depois adote.',
        'Prima salva o annulla le modifiche di questa finestra, poi adotta.',
        'Сначала сохраните или отмените ввод в этом окне, затем примите.',
        'Спочатку збережіть або скасуйте введене в цьому вікні, потім прийміть.',
        'Primero guarde o descarte lo introducido en esta ventana, luego adopte.'),
}


STR_TABLE_GUI_R82 = {}
for _part in (_FULL_GUI295, _FULL_GUI297, _FULL_GUI300):
    STR_TABLE_GUI_R82.update(_part)
