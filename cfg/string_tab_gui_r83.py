"""
Texts of DEV-GUI from R83 that belong to no config area (as cfg/string_tab_gui_r82.py): PRIO 184 rest. Full rows,
11 languages: DE, EN, NL, FR, CS, PL, PT, IT, RU, UK, ES.
"""

# PRIO 184 (rest a): line wrap switches of QSO and monitor - menu View and Settings > General > Display
_FULL_P184_WRAP = {
    'cfg_gen_qso_wrap': ('QSO-Umbruch bei 100 Zeichen', 'QSO wrap at 100 characters', 'QSO-afbreking bij 100 tekens',
                         'Retour QSO à 100 caractères', 'Zalomení QSO na 100 znaků', 'Zawijanie QSO po 100 znakach',
                         'Quebra QSO em 100 caracteres', 'A capo QSO a 100 caratteri', 'Перенос QSO на 100 символах',
                         'Перенос QSO на 100 символах', 'Salto QSO a 100 caracteres'),
    'cfg_gen_qso_wrap_tip': (
        'An: Eine QSO-Zeile bricht nach 100 Zeichen um (wie bisher). Aus: Sie bricht erst am Fensterrand um.',
        'On: a QSO line breaks after 100 characters (as before). Off: it wraps at the window edge only.',
        'Aan: een QSO-regel breekt af na 100 tekens (zoals voorheen). Uit: pas aan de vensterrand.',
        'Activé : une ligne QSO revient à la ligne après 100 caractères (comme avant). Désactivé : au bord de la '
        'fenêtre seulement.',
        'Zapnuto: řádek QSO se zalomí po 100 znacích (jako dosud). Vypnuto: až na okraji okna.',
        'Wł.: linia QSO łamie się po 100 znakach (jak dotąd). Wył.: dopiero na krawędzi okna.',
        'Ligado: uma linha QSO quebra após 100 caracteres (como antes). Desligado: só na borda da janela.',
        'Attivo: una riga QSO va a capo dopo 100 caratteri (come prima). Spento: solo al bordo della finestra.',
        'Вкл.: строка QSO переносится после 100 символов (как раньше). Выкл.: только у края окна.',
        'Увімк.: рядок QSO переноситься після 100 символів (як раніше). Вимк.: лише біля краю вікна.',
        'Activado: una línea QSO salta tras 100 caracteres (como antes). Desactivado: solo en el borde de la '
        'ventana.'),
    'cfg_gen_mon_wrap': ('Monitor-Zeilenumbruch', 'Monitor line wrap', 'Monitor-regelafbreking',
                         'Retour à la ligne moniteur', 'Zalamování monitoru', 'Zawijanie monitora',
                         'Quebra de linha do monitor', 'A capo del monitor', 'Перенос строк монитора',
                         'Перенос рядків монітора', 'Ajuste de línea del monitor'),
    'cfg_gen_mon_wrap_tip': (
        'An: Monitorzeilen brechen am Fensterrand um (wie bisher). Aus: kein Umbruch, waagerechter Rollbalken.',
        'On: monitor lines wrap at the window edge (as before). Off: no wrap, a horizontal scroll bar.',
        'Aan: monitorregels breken af aan de vensterrand (zoals voorheen). Uit: geen afbreking, horizontale '
        'schuifbalk.',
        'Activé : les lignes du moniteur reviennent à la ligne au bord de la fenêtre (comme avant). Désactivé : '
        'pas de retour, barre de défilement horizontale.',
        'Zapnuto: řádky monitoru se zalamují na okraji okna (jako dosud). Vypnuto: bez zalomení, vodorovný '
        'posuvník.',
        'Wł.: linie monitora zawijają się na krawędzi okna (jak dotąd). Wył.: bez zawijania, poziomy pasek '
        'przewijania.',
        'Ligado: as linhas do monitor quebram na borda da janela (como antes). Desligado: sem quebra, barra de '
        'rolagem horizontal.',
        'Attivo: le righe del monitor vanno a capo al bordo della finestra (come prima). Spento: nessun a capo, '
        'barra di scorrimento orizzontale.',
        'Вкл.: строки монитора переносятся у края окна (как раньше). Выкл.: без переноса, горизонтальная '
        'полоса прокрутки.',
        'Увімк.: рядки монітора переносяться біля краю вікна (як раніше). Вимк.: без переносу, горизонтальна '
        'смуга прокрутки.',
        'Activado: las líneas del monitor saltan en el borde de la ventana (como antes). Desactivado: sin salto, '
        'barra de desplazamiento horizontal.'),
}


STR_TABLE_GUI_R83 = {}
for _part in (_FULL_P184_WRAP,):
    STR_TABLE_GUI_R83.update(_part)
