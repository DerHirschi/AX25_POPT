"""
Texts of DEV-GUI from R83 that belong to no config area (as cfg/string_tab_gui_r82.py): PRIO 184 rest. Full rows,
11 languages: DE, EN, NL, FR, CS, PL, PT, IT, RU, UK, ES.
"""

# PRIO 184 (rest a): line wrap switches of QSO and monitor - menu View and Settings > General > Display
_FULL_P184_WRAP = {
    'gui_wrap_qso': ('QSO-Umbruch bei 100 Zeichen', 'QSO wrap at 100 characters', 'QSO-afbreking bij 100 tekens',
                         'Retour QSO à 100 caractères', 'Zalomení QSO na 100 znaků', 'Zawijanie QSO po 100 znakach',
                         'Quebra QSO em 100 caracteres', 'A capo QSO a 100 caratteri', 'Перенос QSO на 100 символах',
                         'Перенос QSO на 100 символах', 'Salto QSO a 100 caracteres'),
    'gui_wrap_qso_tip': (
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
    'gui_wrap_mon': ('Monitor-Zeilenumbruch', 'Monitor line wrap', 'Monitor-regelafbreking',
                         'Retour à la ligne moniteur', 'Zalamování monitoru', 'Zawijanie monitora',
                         'Quebra de linha do monitor', 'A capo del monitor', 'Перенос строк монитора',
                         'Перенос рядків монітора', 'Ajuste de línea del monitor'),
    'gui_wrap_mon_tip': (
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


# PRIO 184 (rest d): date format of the GUI - Settings > General > Location & units
_FULL_P184_DATE = {
    'cfg_gen_date_fmt': ('Datumsformat', 'Date format', 'Datumnotatie', 'Format de date', 'Formát data',
                         'Format daty', 'Formato de data', 'Formato data', 'Формат даты', 'Формат дати',
                         'Formato de fecha'),
    'cfg_gen_date_fmt_tip': (
        'Nur für die Anzeige in der GUI. CLI, Texte an Partner, Baken und Logs bleiben deutsch.',
        'For what the GUI shows only. CLI, texts to partners, beacons and logs stay German.',
        'Alleen voor wat de GUI toont. CLI, teksten aan partners, bakens en logs blijven Duits.',
        'Seulement pour l’affichage de la GUI. CLI, textes aux partenaires, balises et journaux restent en allemand.',
        'Jen pro zobrazení v GUI. CLI, texty partnerům, majáky a logy zůstávají německy.',
        'Tylko dla tego, co pokazuje GUI. CLI, teksty do partnerów, beacony i logi zostają po niemiecku.',
        'Só para o que a GUI mostra. CLI, textos aos parceiros, beacons e logs ficam em alemão.',
        'Solo per ciò che mostra la GUI. CLI, testi ai partner, beacon e log restano in tedesco.',
        'Только для показа в GUI. CLI, тексты партнёрам, маяки и логи остаются по-немецки.',
        'Лише для показу в GUI. CLI, тексти партнерам, маяки й логи лишаються німецькою.',
        'Solo para lo que muestra la GUI. CLI, textos a los socios, balizas y registros siguen en alemán.'),
}


STR_TABLE_GUI_R83 = {}
for _part in (_FULL_P184_WRAP, _FULL_P184_DATE):
    STR_TABLE_GUI_R83.update(_part)
