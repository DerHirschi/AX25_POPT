"""
Texts of the speech output block (PRIO 193, DEV-GUI-2, user 29.12.): Settings > General > "Speech output",
gui/settings/speech_block.py, opened also by side frame > gear > Global > "Read aloud" > menu "Voice ..."; the
sample text of sound.voice_test (core/ui_port/sound_port.py). Merged into
cfg/string_tab.STR_TABLE. Prefix vc_ (and sprech_voice_sample); side_tab_global: the inner tab "Global" of the side
frame's gear tab (PRIO 193, full names instead of 'Gl').
Complete rows in the order of STR_TABLE: DE, EN, NL, FR, CZ, PL, PT, IT, RU, UA, ESP.
"""

_ROWS = {
    'vc_menu': (
        'Stimme …', 'Voice …', 'Stem …', 'Voix …', 'Hlas …', 'Głos …', 'Voz …', 'Voce …', 'Голос …', 'Голос …',
        'Voz …'),
    'vc_program': (
        'Programm: {prog}', 'Program: {prog}', 'Programma: {prog}', 'Programme : {prog}', 'Program: {prog}',
        'Program: {prog}', 'Programa: {prog}', 'Programma: {prog}', 'Программа: {prog}', 'Програма: {prog}',
        'Programa: {prog}'),
    'vc_loading': (
        'Stimmen werden gelesen …', 'Reading the voices …', 'Stemmen worden gelezen …', 'Lecture des voix …',
        'Načítám hlasy …', 'Odczyt głosów …', 'A ler as vozes …', 'Lettura delle voci …', 'Чтение голосов …',
        'Читання голосів …', 'Leyendo las voces …'),
    'vc_none': (
        'Keine lokale Stimme gefunden (Linux: espeak-ng installieren).',
        'No local voice found (Linux: install espeak-ng).',
        'Geen lokale stem gevonden (Linux: espeak-ng installeren).',
        'Aucune voix locale trouvée (Linux : installer espeak-ng).',
        'Nenalezen žádný místní hlas (Linux: nainstalujte espeak-ng).',
        'Nie znaleziono głosu lokalnego (Linux: zainstaluj espeak-ng).',
        'Nenhuma voz local encontrada (Linux: instalar espeak-ng).',
        'Nessuna voce locale trovata (Linux: installare espeak-ng).',
        'Локальный голос не найден (Linux: установите espeak-ng).',
        'Локальний голос не знайдено (Linux: встановіть espeak-ng).',
        'No se encontró voz local (Linux: instalar espeak-ng).'),
    'vc_no_answer': (
        'Keine Antwort vom Kern.', 'No answer from the core.', 'Geen antwoord van de kern.',
        'Pas de réponse du noyau.', 'Jádro neodpovídá.', 'Brak odpowiedzi rdzenia.', 'Sem resposta do núcleo.',
        'Nessuna risposta dal core.', 'Ядро не отвечает.', 'Ядро не відповідає.', 'Sin respuesta del núcleo.'),
    # PRIO 193 follow-up (KOORDINATION, user line "remote admin may do all"): the test plays where the core runs
    'vc_test_core': (
        'Die Probe läuft am Kern-Rechner.', "The test plays at the core's computer.",
        'De proef speelt op de computer van de kern.', "L'essai joue sur l'ordinateur du noyau.",
        'Zkouška hraje na počítači jádra.', 'Próba gra na komputerze rdzenia.',
        'O teste toca no computador do núcleo.', 'La prova suona sul computer del core.',
        'Проба звучит на компьютере ядра.', 'Проба звучить на комп’ютері ядра.',
        'La prueba suena en el ordenador del núcleo.'),
    'vc_voice': (
        'Stimme', 'Voice', 'Stem', 'Voix', 'Hlas', 'Głos', 'Voz', 'Voce', 'Голос', 'Голос', 'Voz'),
    'vc_default': (
        'Systemstandard (Sprache der Oberfläche)', 'System default (language of the GUI)',
        'Systeemstandaard (taal van de interface)', "Par défaut (langue de l'interface)",
        'Výchozí systému (jazyk rozhraní)', 'Domyślny systemu (język interfejsu)',
        'Padrão do sistema (idioma da interface)', "Predefinito (lingua dell'interfaccia)",
        'По умолчанию (язык интерфейса)', 'Типово (мова інтерфейсу)', 'Predeterminado (idioma de la interfaz)'),
    'vc_variant': (
        'Variante', 'Variant', 'Variant', 'Variante', 'Varianta', 'Wariant', 'Variante', 'Variante', 'Вариант',
        'Варіант', 'Variante'),
    'vc_variant_none': (
        'keine', 'none', 'geen', 'aucune', 'žádná', 'brak', 'nenhuma', 'nessuna', 'нет', 'немає', 'ninguna'),
    'vc_rate': (
        'Tempo (%)', 'Tempo (%)', 'Tempo (%)', 'Vitesse (%)', 'Tempo (%)', 'Tempo (%)', 'Velocidade (%)',
        'Velocità (%)', 'Темп (%)', 'Темп (%)', 'Velocidad (%)'),
    'vc_test': (
        'Probe', 'Test', 'Test', 'Essai', 'Zkouška', 'Próba', 'Teste', 'Prova', 'Проба', 'Проба', 'Prueba'),
    'vc_factory': (
        'Werk', 'Default', 'Standaard', 'Par défaut', 'Výchozí', 'Domyślne', 'Padrão', 'Predefinito',
        'По умолчанию', 'Типово', 'Predeterminado'),
    'vc_google': (
        'Gilt für die lokale Stimme; die Google-Stimme hat keine Auswahl.',
        'Applies to the local voice; the Google voice has no choice.',
        'Geldt voor de lokale stem; de Google-stem heeft geen keuze.',
        "S'applique à la voix locale ; la voix Google n'a pas de choix.",
        'Platí pro místní hlas; hlas Google nemá výběr.',
        'Dotyczy głosu lokalnego; głos Google nie ma wyboru.',
        'Aplica-se à voz local; a voz Google não tem escolha.',
        'Vale per la voce locale; la voce Google non ha scelta.',
        'Для локального голоса; у голоса Google выбора нет.',
        'Для локального голосу; у голосу Google вибору немає.',
        'Vale para la voz local; la voz de Google no tiene elección.'),
    'vc_failed': (
        'Nicht übernommen: {err}', 'Not taken: {err}', 'Niet overgenomen: {err}', 'Non appliqué : {err}',
        'Nepřevzato: {err}', 'Nie przyjęto: {err}', 'Não aplicado: {err}', 'Non applicato: {err}',
        'Не принято: {err}', 'Не прийнято: {err}', 'No aplicado: {err}'),
    'vc_tip': (
        'Stimme und Tempo der lokalen Sprachausgabe. Werk: Systemstandard, die Sprache folgt der Oberfläche. '
        'Die Liste kommt vom Sprachprogramm des Rechners (Linux espeak-ng, macOS say, Windows SAPI); '
        'Probe spricht einen Beispielsatz, ohne zu speichern.',
        'Voice and tempo of the local speech output. Default: the system default, the language follows the GUI. '
        "The list comes from the computer's speech program (Linux espeak-ng, macOS say, Windows SAPI); "
        'Test speaks a sample sentence without saving.',
        'Stem en tempo van de lokale spraakuitvoer. Standaard: systeemstandaard, de taal volgt de interface. '
        'De lijst komt van het spraakprogramma van de computer (Linux espeak-ng, macOS say, Windows SAPI); '
        'Test spreekt een voorbeeldzin zonder op te slaan.',
        "Voix et vitesse de la synthèse vocale locale. Par défaut : la voix du système, la langue suit "
        "l'interface. La liste vient du programme vocal de l'ordinateur (Linux espeak-ng, macOS say, Windows "
        'SAPI) ; Essai dit une phrase exemple sans enregistrer.',
        'Hlas a tempo místního hlasového výstupu. Výchozí: hlas systému, jazyk podle rozhraní. Seznam pochází '
        'z řečového programu počítače (Linux espeak-ng, macOS say, Windows SAPI); Zkouška řekne ukázkovou větu '
        'bez uložení.',
        'Głos i tempo lokalnej syntezy mowy. Domyślnie: głos systemu, język jak interfejs. Lista pochodzi '
        'z programu mowy komputera (Linux espeak-ng, macOS say, Windows SAPI); Próba wypowiada zdanie '
        'przykładowe bez zapisu.',
        'Voz e velocidade da saída de fala local. Padrão: voz do sistema, o idioma segue a interface. A lista vem '
        'do programa de fala do computador (Linux espeak-ng, macOS say, Windows SAPI); Teste diz uma frase de '
        'exemplo sem guardar.',
        "Voce e velocità della sintesi vocale locale. Predefinito: la voce del sistema, la lingua segue "
        "l'interfaccia. L'elenco viene dal programma vocale del computer (Linux espeak-ng, macOS say, Windows "
        'SAPI); Prova dice una frase di esempio senza salvare.',
        'Голос и темп локального речевого вывода. По умолчанию: голос системы, язык как у интерфейса. Список '
        'даёт речевая программа компьютера (Linux espeak-ng, macOS say, Windows SAPI); Проба произносит '
        'пример без сохранения.',
        'Голос і темп локального мовного виводу. Типово: голос системи, мова як в інтерфейсі. Список дає '
        'мовна програма комп\'ютера (Linux espeak-ng, macOS say, Windows SAPI); Проба вимовляє приклад без '
        'збереження.',
        'Voz y velocidad de la salida de voz local. Por defecto: la voz del sistema, el idioma sigue la interfaz. '
        'La lista viene del programa de voz del ordenador (Linux espeak-ng, macOS say, Windows SAPI); Prueba dice '
        'una frase de ejemplo sin guardar.'),
    # the inner tab of Settings > General (PRIO 193): RU short - 'Голосовой вывод' made the inner tab row of General
    # 1081 px wide, the room is ~1018 px (classic, +10 %); the block's title keeps 'sprech'
    'gen_tab_speech': (
        'Sprachausgabe', 'Speech output', 'Spraakuitvoer', 'Sortie vocale', 'Hlasový výstup', 'Wyjście głosowe',
        'Saída de voz', 'Uscita vocale', 'Речь', 'Голосовий вивід', 'Salida de voz'),
    'side_tab_global': (
        'Global', 'Global', 'Globaal', 'Global', 'Globální', 'Globalne', 'Global', 'Globale', 'Глобально',
        'Глобально', 'Global'),
    'sprech_voice_sample': (
        'Das ist die Sprachausgabe von PoPT.', 'This is the speech output of PoPT.',
        'Dit is de spraakuitvoer van PoPT.', 'Voici la synthèse vocale de PoPT.', 'Toto je hlasový výstup PoPT.',
        'To jest synteza mowy PoPT.', 'Esta é a saída de fala do PoPT.', 'Questa è la sintesi vocale di PoPT.',
        'Это речевой вывод PoPT.', 'Це мовний вивід PoPT.', 'Esta es la salida de voz de PoPT.'),
}


def _build() -> dict:
    for key, row in _ROWS.items():
        if len(row) != 11:
            raise ValueError(f'string_tab_voice: {key} has {len(row)} languages, not 11')
    return dict(_ROWS)


STR_TABLE_VOICE = _build()
