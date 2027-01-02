"""
DEV-BBS: texts of the sysop PNs of the box (system notes to the sysop), KOORDINATION>BBS-151 (2).
Merged into STR_TABLE by cfg/string_tab_bbs.py. Taken in the language of the station (gui_lang) by
bbs/bbs_sysop_text.py. English is the text the box sent before (unchanged where the tests read it).
Order like STR_TABLE: DE, EN, NL, FR, CZ, PL, PT, IT, RU, UA, ESP. Fields are numbered ({0}, {1}, ...): every
language has the same fields (tests/test_bbs_sysop_text_r67.py). NL..ESP AI translated.
Subjects stay short and in capitals, and Latin-1 in every language (the forward sends the subject as Latin-1,
bbs_charset.subject_to_bytes): CZ/PL without the letters Latin-1 lacks, RU/UA English (GUI-2>KOORDINATION-186);
the text stays UTF-8. Technical words (BID, FWD-ID, MID, PN, BL, BIN, NET/ROM, L4) are kept.
"""

SPN = {
    # ------------------------------------------------------------------ subjects
    'bbs_spn_t_fwdneg': ('FWDNEG',) * 11,
    'bbs_spn_t_fwdneg_auth': ('FWDNEG {0}: ZUGANG FALSCH', 'FWDNEG {0}: WRONG ACCESS', 'FWDNEG {0}: TOEGANG FOUT',
                              'FWDNEG {0}: ACCES FAUX', 'FWDNEG {0}: CHYBNY PRISTUP', 'FWDNEG {0}: ZLY DOSTEP',
                              'FWDNEG {0}: ACESSO ERRADO', 'FWDNEG {0}: ACCESSO ERRATO', 'FWDNEG {0}: WRONG ACCESS',
                              'FWDNEG {0}: WRONG ACCESS', 'FWDNEG {0}: ACCESO ERRONEO'),
    'bbs_spn_t_fwd_refused': (
        'FORWARD ABGELEHNT {0}', 'FORWARD REFUSED {0}', 'FORWARD GEWEIGERD {0}', 'FORWARD REFUSÉ {0}',
        'FORWARD ODMÍTNUT {0}', 'FORWARD ODRZUCONY {0}', 'FORWARD RECUSADO {0}', 'FORWARD RIFIUTATO {0}',
        'FORWARD REFUSED {0}', 'FORWARD REFUSED {0}', 'FORWARD RECHAZADO {0}'),
    'bbs_spn_t_fwd_loop': (
        'FORWARD-SCHLEIFE? {0}', 'FORWARD LOOP? {0}', 'FORWARD-LUS? {0}', 'BOUCLE DE FORWARD ? {0}',
        'SMYCKA FORWARDU? {0}', 'PETLA FORWARDU? {0}', 'LAÇO DE FORWARD? {0}', 'CICLO DI FORWARD? {0}',
        'FORWARD LOOP? {0}', 'FORWARD LOOP? {0}', '¿BUCLE DE FORWARD? {0}'),
    'bbs_spn_t_fwd_l4': (
        'FORWARD ÜBER L4? {0}', 'FORWARD OVER L4? {0}', 'FORWARD VIA L4? {0}', 'FORWARD PAR L4 ? {0}',
        'FORWARD PRES L4? {0}', 'FORWARD PRZEZ L4? {0}', 'FORWARD POR L4? {0}', 'FORWARD VIA L4? {0}',
        'FORWARD OVER L4? {0}', 'FORWARD OVER L4? {0}', '¿FORWARD POR L4? {0}'),
    'bbs_spn_t_import': (
        'IMPORT-FEHLER', 'IMPORT ERROR', 'IMPORTFOUT', "ERREUR D'IMPORT", 'CHYBA IMPORTU', 'BLAD IMPORTU',
        'ERRO DE IMPORTAÇÃO', 'ERRORE DI IMPORTAZIONE', 'IMPORT ERROR', 'IMPORT ERROR', 'ERROR DE IMPORTACIÓN'),
    'bbs_spn_t_no_route': (
        'KEIN WEG', 'NO ROUTE', 'GEEN ROUTE', 'PAS DE ROUTE', 'ZÁDNÁ CESTA', 'BRAK TRASY', 'SEM ROTA',
        'NESSUN PERCORSO', 'NO ROUTE', 'NO ROUTE', 'SIN RUTA'),
    'bbs_spn_t_route_changed': (     # spec 3.16 (R68): a PN goes direct now, once per pair
        'WEG GEÄNDERT', 'ROUTE CHANGED', 'ROUTE GEWIJZIGD', 'ROUTE MODIFIÉE', 'CESTA ZMENENA', 'TRASA ZMIENIONA',
        'ROTA ALTERADA', 'PERCORSO CAMBIATO', 'ROUTE CHANGED', 'ROUTE CHANGED', 'RUTA CAMBIADA'),
    'bbs_spn_t_fwd_error': (
        'FORWARD-FEHLER', 'FWD ERROR', 'FORWARDFOUT', 'ERREUR DE FORWARD', 'CHYBA FORWARDU', 'BLAD FORWARDU',
        'ERRO DE FORWARD', 'ERRORE DI FORWARD', 'FWD ERROR', 'FWD ERROR', 'ERROR DE FORWARD'),
    'bbs_spn_t_removed': (
        'MAILS FÜR ENTFERNTEN PARTNER {0}', 'MAILS FOR REMOVED PARTNER {0}', 'MAILS VOOR VERWIJDERDE PARTNER {0}',
        'MAILS POUR UN PARTENAIRE SUPPRIMÉ {0}', 'ZPRÁVY PRO ODEBRANÉHO PARTNERA {0}',
        'WIADOMOSCI DLA USUNIETEGO PARTNERA {0}', 'MAILS PARA PARCEIRO REMOVIDO {0}',
        'MAIL PER PARTNER RIMOSSO {0}', 'MAILS FOR REMOVED PARTNER {0}', 'MAILS FOR REMOVED PARTNER {0}',
        'MAILS PARA SOCIO ELIMINADO {0}'),
    'bbs_spn_t_error_mail': (
        'MAIL-FEHLER', 'ERROR MAIL', 'MAILFOUT', 'ERREUR DE MAIL', 'CHYBA ZPRÁVY', 'BLAD WIADOMOSCI',
        'ERRO DE MAIL', 'ERRORE MAIL', 'ERROR MAIL', 'ERROR MAIL', 'ERROR DE MAIL'),
    'bbs_spn_t_held': (
        'MAIL ZURÜCKGEHALTEN', 'HELD MAIL', 'MAIL VASTGEHOUDEN', 'MAIL RETENU', 'ZPRÁVA ZADRZENA',
        'WIADOMOSC WSTRZYMANA', 'MAIL RETIDO', 'MAIL TRATTENUTO', 'HELD MAIL', 'HELD MAIL',
        'MAIL RETENIDO'),
    'bbs_spn_t_rejected': (
        'MAIL ABGELEHNT', 'REJECTED MAIL', 'MAIL GEWEIGERD', 'MAIL REFUSÉ', 'ZPRÁVA ODMÍTNUTA',
        'WIADOMOSC ODRZUCONA', 'MAIL RECUSADO', 'MAIL RIFIUTATO', 'REJECTED MAIL', 'REJECTED MAIL',
        'MAIL RECHAZADO'),
    'bbs_spn_t_rx_big': (
        'MAIL ZU GROSS', 'MAIL TOO BIG', 'MAIL TE GROOT', 'MAIL TROP GRAND', 'ZPRÁVA PRÍLIS VELKÁ',
        'WIADOMOSC ZA DUZA', 'MAIL GRANDE DEMAIS', 'MAIL TROPPO GRANDE', 'MAIL TOO BIG', 'MAIL TOO BIG',
        'MAIL DEMASIADO GRANDE'),
    'bbs_spn_t_rx_error': (
        'EMPFANGSFEHLER MAIL', 'RX MAIL ERROR', 'ONTVANGSTFOUT MAIL', 'ERREUR DE RÉCEPTION', 'CHYBA PRÍJMU ZPRÁVY',
        'BLAD ODBIORU WIADOMOSCI', 'ERRO DE RECEÇÃO', 'ERRORE DI RICEZIONE', 'RX MAIL ERROR',
        'RX MAIL ERROR', 'ERROR DE RECEPCIÓN'),
    'bbs_spn_t_bl_group': (
        'BL-GRUPPE', 'BL GROUP', 'BL-GROEP', 'GROUPE BL', 'SKUPINA BL', 'GRUPA BL', 'GRUPO BL', 'GRUPPO BL',
        'BL GROUP', 'BL GROUP', 'GRUPO BL'),

    # ------------------------------------------------------------------ small words
    'bbs_spn_yes': ('ja', 'yes', 'ja', 'oui', 'ano', 'tak', 'sim', 'sì', 'да', 'так', 'sí'),
    'bbs_spn_no': ('nein', 'no', 'nee', 'non', 'ne', 'nie', 'não', 'no', 'нет', 'ні', 'no'),
    'bbs_spn_always': ('immer', 'always', 'altijd', 'toujours', 'vždy', 'zawsze', 'sempre', 'sempre', 'всегда',
                       'завжди', 'siempre'),

    # ------------------------------------------------------------------ forward negotiation (FWDNEG)
    # PRIO 127 a F3 (SECURITY SOLL 6): side B, a wrong S&F password or one-time code - one PN a day per call
    'bbs_spn_fwdneg_auth': (
        'Eine Forward-Aushandlung als {0} ist am Zugang gescheitert (falsches S&F-Passwort oder falscher '
        'Einmal-Code).\rWeitere Versuche heute werden nur gezählt (BBS-Fenster, Koordinierung).\rKennen Sie den '
        'Versuch nicht, prüfen Sie das S&F-Passwort von {0} in der Benutzerdatenbank.\r',
        'A forward negotiation as {0} failed at the access (wrong S&F password or one-time code).\rFurther tries '
        'today are only counted (BBS window, coordination).\rIf you do not know the try, check the S&F password of '
        '{0} in the user database.\r',
        'Een forward-onderhandeling als {0} is mislukt bij de toegang (verkeerd S&F-wachtwoord of eenmalige '
        'code).\rVerdere pogingen vandaag worden alleen geteld (BBS-venster, coördinatie).\rKent u de poging niet, '
        'controleer dan het S&F-wachtwoord van {0} in de gebruikersdatabase.\r',
        'Une négociation du forward en tant que {0} a échoué à l\'accès (mauvais mot de passe S&F ou code à usage '
        'unique).\rLes autres essais d\'aujourd\'hui sont seulement comptés (fenêtre BBS, coordination).\rSi vous ne '
        'connaissez pas cet essai, vérifiez le mot de passe S&F de {0} dans la base des utilisateurs.\r',
        'Vyjednávání forwardu jako {0} selhalo na přístupu (špatné heslo S&F nebo jednorázový kód).\rDalší pokusy '
        'dnes se jen počítají (okno BBS, koordinace).\rPokud pokus neznáte, zkontrolujte heslo S&F stanice {0} v '
        'databázi uživatelů.\r',
        'Negocjacja forwardu jako {0} nie powiodła się przy dostępie (złe hasło S&F lub kod jednorazowy).\rKolejne '
        'próby dzisiaj są tylko liczone (okno BBS, koordynacja).\rJeśli nie znasz tej próby, sprawdź hasło S&F '
        '{0} w bazie użytkowników.\r',
        'Uma negociação do forward como {0} falhou no acesso (palavra-passe S&F ou código único errado).\rAs '
        'outras tentativas de hoje só são contadas (janela BBS, coordenação).\rSe não conhece a tentativa, '
        'verifique a palavra-passe S&F de {0} na base de utilizadores.\r',
        'Una negoziazione del forward come {0} è fallita all\'accesso (password S&F o codice monouso errati).\rGli '
        'altri tentativi di oggi vengono solo contati (finestra BBS, coordinamento).\rSe non conosci il tentativo, '
        'controlla la password S&F di {0} nel database utenti.\r',
        'Согласование forward как {0} не прошло доступ (неверный пароль S&F или одноразовый код).\rДальнейшие '
        'попытки сегодня только считаются (окно BBS, координация).\rЕсли вы не знаете эту попытку, проверьте '
        'пароль S&F для {0} в базе пользователей.\r',
        'Узгодження forward як {0} не пройшло доступ (неправильний пароль S&F або одноразовий код).\rПодальші '
        'спроби сьогодні лише рахуються (вікно BBS, координація).\rЯкщо ви не знаєте цієї спроби, перевірте '
        'пароль S&F для {0} у базі користувачів.\r',
        'Una negociación del forward como {0} falló en el acceso (contraseña S&F o código de un solo uso '
        'erróneos).\rLos demás intentos de hoy solo se cuentan (ventana BBS, coordinación).\rSi no conoce el '
        'intento, revise la contraseña S&F de {0} en la base de usuarios.\r'),
    'bbs_spn_fwdneg': (
        'Forward-Aushandlung mit {0} abgeschlossen.\rNoch ist nichts gespeichert: Partner-Einstellungen öffnen und '
        'den Entwurf bestätigen.\r\rH-Adresse: {1}\rPN: {2}   BL: {3}   BIN: {4}\rFenster (UTC): {5}\r',
        'Forward negotiation with {0} finished.\rNothing is stored yet: open the partner settings and confirm the '
        'draft.\r\rH address: {1}\rPN: {2}   BL: {3}   BIN: {4}\rWindow (UTC): {5}\r',
        'Forward-onderhandeling met {0} afgerond.\rEr is nog niets opgeslagen: open de partnerinstellingen en '
        'bevestig het concept.\r\rH-adres: {1}\rPN: {2}   BL: {3}   BIN: {4}\rVenster (UTC): {5}\r',
        'Négociation du forward avec {0} terminée.\rRien n\'est encore enregistré : ouvrez les réglages du '
        'partenaire et confirmez le brouillon.\r\rAdresse H : {1}\rPN : {2}   BL : {3}   BIN : {4}\r'
        'Fenêtre (UTC) : {5}\r',
        'Vyjednávání forwardu s {0} dokončeno.\rZatím nic není uloženo: otevřete nastavení partnera a potvrďte '
        'návrh.\r\rAdresa H: {1}\rPN: {2}   BL: {3}   BIN: {4}\rOkno (UTC): {5}\r',
        'Negocjacja forwardu z {0} zakończona.\rNic nie jest jeszcze zapisane: otwórz ustawienia partnera i '
        'potwierdź projekt.\r\rAdres H: {1}\rPN: {2}   BL: {3}   BIN: {4}\rOkno (UTC): {5}\r',
        'Negociação do forward com {0} concluída.\rAinda nada está guardado: abra as definições do parceiro e '
        'confirme o rascunho.\r\rEndereço H: {1}\rPN: {2}   BL: {3}   BIN: {4}\rJanela (UTC): {5}\r',
        'Negoziazione del forward con {0} terminata.\rNon è ancora salvato nulla: apri le impostazioni del partner '
        'e conferma la bozza.\r\rIndirizzo H: {1}\rPN: {2}   BL: {3}   BIN: {4}\rFinestra (UTC): {5}\r',
        'Согласование forward с {0} завершено.\rПока ничего не сохранено: откройте настройки партнёра и '
        'подтвердите черновик.\r\rH-адрес: {1}\rPN: {2}   BL: {3}   BIN: {4}\rОкно (UTC): {5}\r',
        'Узгодження forward з {0} завершено.\rПоки нічого не збережено: відкрийте налаштування партнера і '
        'підтвердьте чернетку.\r\rH-адреса: {1}\rPN: {2}   BL: {3}   BIN: {4}\rВікно (UTC): {5}\r',
        'Negociación del forward con {0} terminada.\rTodavía no se ha guardado nada: abra los ajustes del socio y '
        'confirme el borrador.\r\rDirección H: {1}\rPN: {2}   BL: {3}   BIN: {4}\rVentana (UTC): {5}\r'),

    # ------------------------------------------------------------------ forward refused on the way
    'bbs_spn_fix_l4': (
        "Forward-Einstellungen, Partner {0}: '{1}' ankreuzen (fwd_in_l4).",
        "Forward settings, partner {0}: tick '{1}' (fwd_in_l4).",
        "Forward-instellingen, partner {0}: vink '{1}' aan (fwd_in_l4).",
        "Réglages du forward, partenaire {0} : cochez « {1} » (fwd_in_l4).",
        "Nastavení forwardu, partner {0}: zaškrtněte '{1}' (fwd_in_l4).",
        "Ustawienia forwardu, partner {0}: zaznacz '{1}' (fwd_in_l4).",
        "Definições do forward, parceiro {0}: marque '{1}' (fwd_in_l4).",
        "Impostazioni del forward, partner {0}: spunta '{1}' (fwd_in_l4).",
        "Настройки forward, партнёр {0}: отметьте «{1}» (fwd_in_l4).",
        "Налаштування forward, партнер {0}: позначте «{1}» (fwd_in_l4).",
        "Ajustes del forward, socio {0}: marque '{1}' (fwd_in_l4)."),
    'bbs_spn_fix_call': (
        'Forward-Einstellungen, Partner {0}: eingetragen ist das Rufzeichen {1}, gekommen ist {2}.',
        'Forward settings, partner {0}: the call is set to {1}, it came as {2}.',
        'Forward-instellingen, partner {0}: ingesteld is roepnaam {1}, binnengekomen als {2}.',
        'Réglages du forward, partenaire {0} : l\'indicatif réglé est {1}, il est arrivé comme {2}.',
        'Nastavení forwardu, partner {0}: nastavená značka je {1}, přišla jako {2}.',
        'Ustawienia forwardu, partner {0}: ustawiony znak to {1}, przyszedł jako {2}.',
        'Definições do forward, parceiro {0}: o indicativo definido é {1}, chegou como {2}.',
        'Impostazioni del forward, partner {0}: il nominativo impostato è {1}, è arrivato come {2}.',
        'Настройки forward, партнёр {0}: задан позывной {1}, пришёл как {2}.',
        'Налаштування forward, партнер {0}: задано позивний {1}, прийшов як {2}.',
        'Ajustes del forward, socio {0}: el indicativo configurado es {1}, llegó como {2}.'),
    'bbs_spn_fix_port': (
        'Forward-Einstellungen, Partner {0}: Port und AXIP-Adresse prüfen ({1}).',
        'Forward settings, partner {0}: check port and AXIP address ({1}).',
        'Forward-instellingen, partner {0}: controleer poort en AXIP-adres ({1}).',
        'Réglages du forward, partenaire {0} : vérifiez le port et l\'adresse AXIP ({1}).',
        'Nastavení forwardu, partner {0}: zkontrolujte port a adresu AXIP ({1}).',
        'Ustawienia forwardu, partner {0}: sprawdź port i adres AXIP ({1}).',
        'Definições do forward, parceiro {0}: verifique a porta e o endereço AXIP ({1}).',
        'Impostazioni del forward, partner {0}: controlla porta e indirizzo AXIP ({1}).',
        'Настройки forward, партнёр {0}: проверьте порт и адрес AXIP ({1}).',
        'Налаштування forward, партнер {0}: перевірте порт і адресу AXIP ({1}).',
        'Ajustes del forward, socio {0}: compruebe el puerto y la dirección AXIP ({1}).'),
    'bbs_spn_fix_sid': (
        'Partner {0}: der Eintrag stimmt, seine SID kam außer der Reihe ({1}). Meist steht auf der Seite des '
        'Partners eine Zeile vor seiner SID (Connect-Skript, Name, Text eines Nodes); sein Skript prüfen.',
        "Partner {0}: the entry is right, its SID came out of turn ({1}). Mostly a line of the partner's side "
        "before its SID (connect script, name, text of a node); check its script.",
        'Partner {0}: de invoer klopt, zijn SID kwam buiten de beurt ({1}). Meestal een regel aan de kant van de '
        'partner vóór zijn SID (connect-script, naam, tekst van een node); controleer zijn script.',
        'Partenaire {0} : l\'entrée est correcte, sa SID est arrivée hors tour ({1}). Le plus souvent une ligne du '
        'côté du partenaire avant sa SID (script de connexion, nom, texte d\'un nœud) ; vérifiez son script.',
        'Partner {0}: záznam je správný, jeho SID přišla mimo pořadí ({1}). Většinou řádek na straně partnera '
        'před jeho SID (connect skript, jméno, text uzlu); zkontrolujte jeho skript.',
        'Partner {0}: wpis jest poprawny, jego SID przyszedł poza kolejnością ({1}). Zwykle linia po stronie '
        'partnera przed jego SID (skrypt połączenia, nazwa, tekst węzła); sprawdź jego skrypt.',
        'Parceiro {0}: a entrada está certa, o seu SID chegou fora de vez ({1}). Geralmente uma linha do lado do '
        'parceiro antes do SID (script de ligação, nome, texto de um nó); verifique o script.',
        'Partner {0}: la voce è giusta, il suo SID è arrivato fuori turno ({1}). Di solito una riga dal lato del '
        'partner prima del SID (script di connessione, nome, testo di un nodo); controlla il suo script.',
        'Партнёр {0}: запись верна, его SID пришёл не по порядку ({1}). Обычно строка со стороны партнёра перед '
        'его SID (скрипт соединения, имя, текст узла); проверьте его скрипт.',
        'Партнер {0}: запис правильний, його SID прийшов не за чергою ({1}). Зазвичай рядок з боку партнера перед '
        'його SID (скрипт з\'єднання, ім\'я, текст вузла); перевірте його скрипт.',
        'Socio {0}: la entrada es correcta, su SID llegó fuera de turno ({1}). Casi siempre una línea del lado del '
        'socio antes de su SID (script de conexión, nombre, texto de un nodo); revise su script.'),
    'bbs_spn_fix_other': (
        'Forward-Einstellungen, Partner {0}: {1}.', 'Forward settings, partner {0}: {1}.',
        'Forward-instellingen, partner {0}: {1}.', 'Réglages du forward, partenaire {0} : {1}.',
        'Nastavení forwardu, partner {0}: {1}.', 'Ustawienia forwardu, partner {0}: {1}.',
        'Definições do forward, parceiro {0}: {1}.', 'Impostazioni del forward, partner {0}: {1}.',
        'Настройки forward, партнёр {0}: {1}.', 'Налаштування forward, партнер {0}: {1}.',
        'Ajustes del forward, socio {0}: {1}.'),
    'bbs_spn_refused': (
        "{0} wollte forwarden, abgelehnt ({1}).\r{2}\rDer Partner bekam '*** ...' und wurde getrennt.\r",
        "{0} tried to forward, refused ({1}).\r{2}\rThe partner got '*** ...' and was disconnected.\r",
        "{0} probeerde te forwarden, geweigerd ({1}).\r{2}\rDe partner kreeg '*** ...' en werd verbroken.\r",
        "{0} a tenté un forward, refusé ({1}).\r{2}\rLe partenaire a reçu « *** ... » et a été déconnecté.\r",
        "{0} se pokusil o forward, odmítnuto ({1}).\r{2}\rPartner dostal '*** ...' a byl odpojen.\r",
        "{0} próbował forwardu, odrzucono ({1}).\r{2}\rPartner dostał '*** ...' i został rozłączony.\r",
        "{0} tentou fazer forward, recusado ({1}).\r{2}\rO parceiro recebeu '*** ...' e foi desligado.\r",
        "{0} ha tentato un forward, rifiutato ({1}).\r{2}\rIl partner ha ricevuto '*** ...' ed è stato "
        "disconnesso.\r",
        "{0} пытался сделать forward, отклонено ({1}).\r{2}\rПартнёр получил «*** ...» и был отключён.\r",
        "{0} намагався зробити forward, відхилено ({1}).\r{2}\rПартнер отримав «*** ...» і був відключений.\r",
        "{0} intentó hacer forward, rechazado ({1}).\r{2}\rEl socio recibió '*** ...' y fue desconectado.\r"),

    # ------------------------------------------------------------------ partner points at this PoPT itself
    'bbs_spn_loop_head': (
        'Forward-Partner {0} zeigt auf dieses PoPT selbst:\r', 'Forward partner {0} points at this PoPT itself:\r',
        'Forward-partner {0} wijst naar deze PoPT zelf:\r', 'Le partenaire de forward {0} pointe vers ce PoPT :\r',
        'Forward partner {0} ukazuje na tento PoPT:\r', 'Partner forwardu {0} wskazuje na ten PoPT:\r',
        'O parceiro de forward {0} aponta para este próprio PoPT:\r',
        'Il partner di forward {0} punta a questo stesso PoPT:\r',
        'Партнёр forward {0} указывает на этот же PoPT:\r', 'Партнер forward {0} вказує на цей самий PoPT:\r',
        'El socio de forward {0} apunta a este mismo PoPT:\r'),
    'bbs_spn_loop_tail': (
        "Node und Box laufen jetzt in einem PoPT. Den Partner so eintragen, wie es die Hilfe 'Forward-Partner, "
        "wenn Node und Box in einem PoPT laufen' beschreibt (BBS-Einstellungen, Partner).\rNichts wurde "
        "geändert. Dieser Hinweis kommt nur wieder, wenn sich der Eintrag ändert.\r",
        "Node and box run in one PoPT now. Enter the partner as described in the help 'Forward partner when node "
        "and box run in one PoPT' (BBS settings, partner).\rNothing was changed. This note comes again only if the "
        "entry changes.\r",
        "Node en box draaien nu in één PoPT. Voer de partner in zoals de help 'Forward-partner als node en box in "
        "één PoPT draaien' beschrijft (BBS-instellingen, partner).\rEr is niets gewijzigd. Deze melding komt "
        "alleen terug als de invoer verandert.\r",
        "Le nœud et la box tournent maintenant dans un seul PoPT. Saisissez le partenaire comme le décrit l'aide "
        "« Partenaire de forward quand nœud et box tournent dans un PoPT » (réglages BBS, partenaire).\rRien n'a "
        "été modifié. Cette note ne revient que si l'entrée change.\r",
        "Uzel a box teď běží v jednom PoPT. Zadejte partnera podle nápovědy 'Forward partner, když uzel a box "
        "běží v jednom PoPT' (nastavení BBS, partner).\rNic nebylo změněno. Toto upozornění přijde znovu, jen "
        "když se záznam změní.\r",
        "Węzeł i skrzynka działają teraz w jednym PoPT. Wpisz partnera tak, jak opisuje pomoc 'Partner forwardu, "
        "gdy węzeł i skrzynka działają w jednym PoPT' (ustawienia BBS, partner).\rNic nie zmieniono. Ta uwaga "
        "wróci tylko, gdy wpis się zmieni.\r",
        "O nó e a caixa correm agora num só PoPT. Introduza o parceiro como descreve a ajuda 'Parceiro de forward "
        "quando nó e caixa correm num PoPT' (definições BBS, parceiro).\rNada foi alterado. Esta nota só volta se "
        "a entrada mudar.\r",
        "Nodo e box ora girano in un solo PoPT. Inserisci il partner come descrive l'aiuto 'Partner di forward "
        "quando nodo e box girano in un PoPT' (impostazioni BBS, partner).\rNon è stato cambiato nulla. Questa "
        "nota torna solo se la voce cambia.\r",
        "Узел и ящик теперь работают в одном PoPT. Введите партнёра так, как описано в справке «Партнёр forward, "
        "когда узел и ящик работают в одном PoPT» (настройки BBS, партнёр).\rНичего не изменено. Это сообщение "
        "придёт снова, только если запись изменится.\r",
        "Вузол і скринька тепер працюють в одному PoPT. Введіть партнера так, як описано в довідці «Партнер "
        "forward, коли вузол і скринька працюють в одному PoPT» (налаштування BBS, партнер).\rНічого не змінено. "
        "Це повідомлення прийде знову, лише якщо запис зміниться.\r",
        "El nodo y la caja funcionan ahora en un solo PoPT. Introduzca el socio como describe la ayuda 'Socio de "
        "forward cuando nodo y caja funcionan en un PoPT' (ajustes BBS, socio).\rNo se ha cambiado nada. Este "
        "aviso solo vuelve si la entrada cambia.\r"),

    # ------------------------------------------------------------------ partner reachable over NET/ROM, L4 off
    'bbs_spn_l4_hint': (
        "Forward-Partner {0} ist über NET/ROM erreichbar ({1}).\rEingehender Forward über NET/ROM-L4 ist für ihn "
        "AUS (seit dem Rechte-Update), so ein Forward wird abgelehnt.\rWenn {2} über NET/ROM zu uns forwardet: "
        "Forward-Einstellungen, Partner {2}: '{3}' ankreuzen (fwd_in_l4).\rDieser Hinweis kommt nur einmal.\r",
        "Forward partner {0} is reachable over NET/ROM ({1}).\rIncoming forward over NET/ROM L4 is OFF for it "
        "(since the rights update), such a forward is refused.\rIf {2} forwards to us over NET/ROM: Forward "
        "settings, partner {2}: tick '{3}' (fwd_in_l4).\rThis note comes only once.\r",
        "Forward-partner {0} is bereikbaar via NET/ROM ({1}).\rInkomende forward via NET/ROM L4 staat voor hem "
        "UIT (sinds de rechten-update), zo'n forward wordt geweigerd.\rAls {2} via NET/ROM naar ons forwardt: "
        "Forward-instellingen, partner {2}: vink '{3}' aan (fwd_in_l4).\rDeze melding komt maar één keer.\r",
        "Le partenaire de forward {0} est joignable par NET/ROM ({1}).\rLe forward entrant par NET/ROM L4 est "
        "DÉSACTIVÉ pour lui (depuis la mise à jour des droits), un tel forward est refusé.\rSi {2} nous forwarde "
        "par NET/ROM : réglages du forward, partenaire {2} : cochez « {3} » (fwd_in_l4).\rCette note ne vient "
        "qu'une fois.\r",
        "Forward partner {0} je dosažitelný přes NET/ROM ({1}).\rPříchozí forward přes NET/ROM L4 je pro něj "
        "VYPNUTÝ (od aktualizace práv), takový forward se odmítne.\rPokud {2} k nám forwarduje přes NET/ROM: "
        "nastavení forwardu, partner {2}: zaškrtněte '{3}' (fwd_in_l4).\rToto upozornění přijde jen jednou.\r",
        "Partner forwardu {0} jest osiągalny przez NET/ROM ({1}).\rPrzychodzący forward przez NET/ROM L4 jest dla "
        "niego WYŁĄCZONY (od aktualizacji uprawnień), taki forward jest odrzucany.\rJeśli {2} forwarduje do nas "
        "przez NET/ROM: ustawienia forwardu, partner {2}: zaznacz '{3}' (fwd_in_l4).\rTa uwaga przychodzi tylko "
        "raz.\r",
        "O parceiro de forward {0} é alcançável por NET/ROM ({1}).\rO forward recebido por NET/ROM L4 está "
        "DESLIGADO para ele (desde a atualização dos direitos), tal forward é recusado.\rSe {2} nos faz forward "
        "por NET/ROM: definições do forward, parceiro {2}: marque '{3}' (fwd_in_l4).\rEsta nota vem só uma vez.\r",
        "Il partner di forward {0} è raggiungibile via NET/ROM ({1}).\rIl forward in entrata via NET/ROM L4 è "
        "SPENTO per lui (dall'aggiornamento dei diritti), un tale forward viene rifiutato.\rSe {2} ci fa forward "
        "via NET/ROM: impostazioni del forward, partner {2}: spunta '{3}' (fwd_in_l4).\rQuesta nota arriva una "
        "volta sola.\r",
        "Партнёр forward {0} достижим через NET/ROM ({1}).\rВходящий forward через NET/ROM L4 для него ВЫКЛЮЧЕН "
        "(с обновления прав), такой forward отклоняется.\rЕсли {2} делает нам forward через NET/ROM: настройки "
        "forward, партнёр {2}: отметьте «{3}» (fwd_in_l4).\rЭто сообщение приходит только один раз.\r",
        "Партнер forward {0} досяжний через NET/ROM ({1}).\rВхідний forward через NET/ROM L4 для нього ВИМКНЕНО "
        "(з оновлення прав), такий forward відхиляється.\rЯкщо {2} робить нам forward через NET/ROM: налаштування "
        "forward, партнер {2}: позначте «{3}» (fwd_in_l4).\rЦе повідомлення приходить лише один раз.\r",
        "El socio de forward {0} es accesible por NET/ROM ({1}).\rEl forward entrante por NET/ROM L4 está APAGADO "
        "para él (desde la actualización de derechos), ese forward se rechaza.\rSi {2} nos hace forward por "
        "NET/ROM: ajustes del forward, socio {2}: marque '{3}' (fwd_in_l4).\rEste aviso llega solo una vez.\r"),

    # ------------------------------------------------------------------ mail import
    'bbs_spn_imp_bad': (
        '*** Mail-Import: Formatfehler, nichts importiert ***\rFehler: {0}\rDatei aufbewahrt: {1}\rJede Mail '
        'braucht SP/SB-Zeile, Betreff, Text und /EX.\r',
        '*** Mail import: format error, nothing imported ***\rError: {0}\rFile kept: {1}\rEvery mail needs SP/SB '
        'line, subject, text and /EX.\r',
        '*** Mail-import: formaatfout, niets geïmporteerd ***\rFout: {0}\rBestand bewaard: {1}\rElke mail heeft '
        'een SP/SB-regel, onderwerp, tekst en /EX nodig.\r',
        '*** Import de mails : erreur de format, rien importé ***\rErreur : {0}\rFichier conservé : {1}\rChaque '
        'mail a besoin d\'une ligne SP/SB, d\'un sujet, d\'un texte et de /EX.\r',
        '*** Import zpráv: chyba formátu, nic neimportováno ***\rChyba: {0}\rSoubor ponechán: {1}\rKaždá zpráva '
        'potřebuje řádek SP/SB, předmět, text a /EX.\r',
        '*** Import wiadomości: błąd formatu, nic nie zaimportowano ***\rBłąd: {0}\rPlik zachowany: {1}\rKażda '
        'wiadomość potrzebuje linii SP/SB, tematu, tekstu i /EX.\r',
        '*** Importação de mails: erro de formato, nada importado ***\rErro: {0}\rFicheiro guardado: {1}\rCada '
        'mail precisa de linha SP/SB, assunto, texto e /EX.\r',
        '*** Importazione mail: errore di formato, nulla importato ***\rErrore: {0}\rFile conservato: {1}\rOgni '
        'mail richiede riga SP/SB, oggetto, testo e /EX.\r',
        '*** Импорт писем: ошибка формата, ничего не импортировано ***\rОшибка: {0}\rФайл сохранён: {1}\rКаждому '
        'письму нужны строка SP/SB, тема, текст и /EX.\r',
        '*** Імпорт листів: помилка формату, нічого не імпортовано ***\rПомилка: {0}\rФайл збережено: {1}\r'
        'Кожному листу потрібні рядок SP/SB, тема, текст і /EX.\r',
        '*** Importación de mails: error de formato, no se importó nada ***\rError: {0}\rArchivo conservado: {1}\r'
        'Cada mail necesita línea SP/SB, asunto, texto y /EX.\r'),
    'bbs_spn_imp_head': (
        '*** Mail-Import: nicht jede Mail ging raus ***\r', '*** Mail import: not every mail went out ***\r',
        '*** Mail-import: niet elke mail ging eruit ***\r', '*** Import de mails : tous les mails ne sont pas partis ***\r',
        '*** Import zpráv: neodešla každá zpráva ***\r', '*** Import wiadomości: nie każda wiadomość wyszła ***\r',
        '*** Importação de mails: nem todos os mails saíram ***\r',
        '*** Importazione mail: non tutte le mail sono uscite ***\r',
        '*** Импорт писем: ушли не все письма ***\r', '*** Імпорт листів: пішли не всі листи ***\r',
        '*** Importación de mails: no salieron todos los mails ***\r'),
    'bbs_spn_imp_whole': (
        '{0} Mail(s) nicht gespeichert; die GANZE Datei ist aufbewahrt: {1}\r{2} Mail(s) daraus sind schon '
        'gespeichert. Wird sie zurückgelegt, während PoPT läuft, werden sie von selbst ausgelassen; nach einem '
        'Neustart von PoPT sie vorher von Hand entfernen:\r',
        '{0} mail(s) not stored; the WHOLE file is kept: {1}\r{2} mail(s) of it are stored already. Put back '
        'while PoPT runs, they are left out by themselves; after a restart of PoPT remove them by hand first:\r',
        '{0} mail(s) niet opgeslagen; het HELE bestand is bewaard: {1}\r{2} mail(s) daarvan zijn al opgeslagen. '
        'Teruggezet terwijl PoPT draait, worden ze vanzelf overgeslagen; na een herstart van PoPT eerst met de '
        'hand verwijderen:\r',
        '{0} mail(s) non enregistré(s) ; le fichier ENTIER est conservé : {1}\r{2} mail(s) en sont déjà '
        'enregistré(s). Remis en place pendant que PoPT tourne, ils sont ignorés d\'eux-mêmes ; après un '
        'redémarrage de PoPT, retirez-les d\'abord à la main :\r',
        '{0} zpráv(a) neuloženo; CELÝ soubor je ponechán: {1}\r{2} zpráv(a) z něj už je uloženo. Vrácený za běhu '
        'PoPT je vynechá sám; po restartu PoPT je nejprve odstraňte ručně:\r',
        '{0} wiadomość(i) nie zapisano; CAŁY plik jest zachowany: {1}\r{2} wiadomość(i) z niego są już zapisane. '
        'Odłożony z powrotem w czasie pracy PoPT pominie je sam; po restarcie PoPT najpierw usuń je ręcznie:\r',
        '{0} mail(s) não guardado(s); o ficheiro INTEIRO foi guardado: {1}\r{2} mail(s) dele já estão '
        'guardados. Reposto com o PoPT a correr, são ignorados por si; depois de reiniciar o PoPT remova-os '
        'primeiro à mão:\r',
        '{0} mail non salvate; l\'INTERO file è conservato: {1}\r{2} mail di esso sono già salvate. Rimesso a '
        'posto mentre PoPT gira, vengono saltate da sole; dopo un riavvio di PoPT toglile prima a mano:\r',
        '{0} писем не сохранено; ВЕСЬ файл сохранён: {1}\r{2} писем из него уже сохранены. Если вернуть файл, '
        'пока PoPT работает, они пропускаются сами; после перезапуска PoPT сначала удалите их вручную:\r',
        '{0} листів не збережено; ВЕСЬ файл збережено: {1}\r{2} листів з нього вже збережено. Якщо повернути '
        'файл, поки PoPT працює, вони пропускаються самі; після перезапуску PoPT спочатку видаліть їх вручну:\r',
        '{0} mail(s) no guardado(s); el archivo ENTERO se conserva: {1}\r{2} mail(s) de él ya están guardados. '
        'Devuelto mientras PoPT funciona, se omiten solos; tras reiniciar PoPT quítelos antes a mano:\r'),
    'bbs_spn_imp_stored': (
        "Gespeichert: MID {0} {1} '{2}'\r", "Stored: MID {0} {1} '{2}'\r", "Opgeslagen: MID {0} {1} '{2}'\r",
        "Enregistré : MID {0} {1} « {2} »\r", "Uloženo: MID {0} {1} '{2}'\r", "Zapisano: MID {0} {1} '{2}'\r",
        "Guardado: MID {0} {1} '{2}'\r", "Salvata: MID {0} {1} '{2}'\r", "Сохранено: MID {0} {1} «{2}»\r",
        "Збережено: MID {0} {1} «{2}»\r", "Guardado: MID {0} {1} '{2}'\r"),
    'bbs_spn_imp_refused': (
        'Abgelehnt: {0}\r', 'Refused: {0}\r', 'Geweigerd: {0}\r', 'Refusé : {0}\r', 'Odmítnuto: {0}\r',
        'Odrzucono: {0}\r', 'Recusado: {0}\r', 'Rifiutata: {0}\r', 'Отклонено: {0}\r', 'Відхилено: {0}\r',
        'Rechazado: {0}\r'),
    'bbs_spn_imp_failed': (
        '{0} Mail(s) nicht gespeichert, aufbewahrt: {1}\r{2} andere Mail(s) gespeichert; die Datei zurücklegen, '
        'um den Rest zu importieren.\r',
        '{0} mail(s) not stored, kept: {1}\r{2} other mail(s) stored; put the file back to import the rest.\r',
        '{0} mail(s) niet opgeslagen, bewaard: {1}\r{2} andere mail(s) opgeslagen; zet het bestand terug om de '
        'rest te importeren.\r',
        '{0} mail(s) non enregistré(s), conservé(s) : {1}\r{2} autre(s) mail(s) enregistré(s) ; remettez le '
        'fichier en place pour importer le reste.\r',
        '{0} zpráv(a) neuloženo, ponecháno: {1}\r{2} jiných zpráv uloženo; vraťte soubor zpět pro import zbytku.\r',
        '{0} wiadomość(i) nie zapisano, zachowano: {1}\r{2} innych zapisano; odłóż plik z powrotem, aby '
        'zaimportować resztę.\r',
        '{0} mail(s) não guardado(s), mantido(s): {1}\r{2} outro(s) mail(s) guardado(s); reponha o ficheiro para '
        'importar o resto.\r',
        '{0} mail non salvate, conservate: {1}\r{2} altre mail salvate; rimetti il file per importare il resto.\r',
        '{0} писем не сохранено, сохранены в: {1}\r{2} других писем сохранено; верните файл, чтобы '
        'импортировать остальное.\r',
        '{0} листів не збережено, збережено в: {1}\r{2} інших листів збережено; поверніть файл, щоб імпортувати '
        'решту.\r',
        '{0} mail(s) no guardado(s), conservado(s): {1}\r{2} otro(s) mail(s) guardado(s); devuelva el archivo '
        'para importar el resto.\r'),
    'bbs_spn_imp_skipped': (
        '{0} Mail(s) ausgelassen: schon aus einer ganz aufbewahrten Datei gespeichert.\r',
        '{0} mail(s) left out: stored already from a file kept whole.\r',
        '{0} mail(s) overgeslagen: al opgeslagen uit een heel bewaard bestand.\r',
        '{0} mail(s) ignoré(s) : déjà enregistré(s) depuis un fichier conservé entier.\r',
        '{0} zpráv(a) vynecháno: už uloženo z celého ponechaného souboru.\r',
        '{0} wiadomość(i) pominięto: już zapisane z pliku zachowanego w całości.\r',
        '{0} mail(s) ignorado(s): já guardado(s) de um ficheiro mantido inteiro.\r',
        '{0} mail saltate: già salvate da un file conservato intero.\r',
        '{0} писем пропущено: уже сохранены из файла, сохранённого целиком.\r',
        '{0} листів пропущено: вже збережено з файлу, збереженого цілком.\r',
        '{0} mail(s) omitido(s): ya guardado(s) de un archivo conservado entero.\r'),
    'bbs_spn_imp_not_queued': (
        'Gespeichert, aber nicht eingereiht (bei den Entwürfen): MID {0}\r',
        'Stored, but not queued (in the drafts): MID {0}\r',
        'Opgeslagen, maar niet in de wachtrij (bij de concepten): MID {0}\r',
        'Enregistré, mais pas mis en file (dans les brouillons) : MID {0}\r',
        'Uloženo, ale nezařazeno do fronty (v konceptech): MID {0}\r',
        'Zapisano, ale nie dodano do kolejki (w szkicach): MID {0}\r',
        'Guardado, mas não colocado na fila (nos rascunhos): MID {0}\r',
        'Salvata, ma non in coda (nelle bozze): MID {0}\r',
        'Сохранено, но не поставлено в очередь (в черновиках): MID {0}\r',
        'Збережено, але не поставлено в чергу (у чернетках): MID {0}\r',
        'Guardado, pero no puesto en cola (en los borradores): MID {0}\r'),

    # ------------------------------------------------------------------ no route / not queued
    'bbs_spn_hk_return_noroute': (   # A7 spec 5: the reason line of a return; {0} the target box, {1} days
        'Für {0} gibt es seit {1} Tagen keinen Weg; die Mail konnte nicht zugestellt werden.',
        'There has been no route to {0} for {1} days; the mail could not be delivered.',
        'Er is al {1} dagen geen route naar {0}; de mail kon niet worden bezorgd.',
        "Aucune route vers {0} depuis {1} jours ; le mail n'a pas pu être remis.",
        'K {0} není cesta už {1} dní; zprávu nebylo možné doručit.',
        'Od {1} dni brak trasy do {0}; wiadomości nie można było doręczyć.',
        'Não há rota para {0} há {1} dias; o mail não pôde ser entregue.',
        'Da {1} giorni non c’è un percorso per {0}; la mail non è stata consegnata.',
        'Уже {1} дн. нет маршрута к {0}; письмо не удалось доставить.',
        'Уже {1} дн. немає маршруту до {0}; лист не вдалося доставити.',
        'No hay ruta a {0} desde hace {1} días; el correo no pudo entregarse.'),
    'bbs_spn_no_route_short': (
        'Mail {0}: keine BBS für den Forward - {1}', 'Msg: {0}: No BBS to FWD - {1}',
        'Bericht {0}: geen BBS voor de forward - {1}', 'Message {0} : aucune BBS pour le forward - {1}',
        'Zpráva {0}: žádná BBS pro forward - {1}', 'Wiadomość {0}: brak BBS do forwardu - {1}',
        'Mensagem {0}: nenhuma BBS para o forward - {1}', 'Messaggio {0}: nessuna BBS per il forward - {1}',
        'Письмо {0}: нет BBS для forward - {1}', 'Лист {0}: немає BBS для forward - {1}',
        'Mensaje {0}: ninguna BBS para el forward - {1}'),
    'bbs_spn_route_changed': (       # {0} BID, {1} new partner, {2} way, {3} old partner, {4} H element, {5} BBS
        'PN {0} geht jetzt an {1} ({2}), bis R67 über {3} (H-Regel {4}).\r'
        'So bleibt es bei {3}: BBS-Regel {5} bei {3}, vor {1}.\rDiese Meldung kommt je Paar nur einmal.\r',
        'PN {0} goes to {1} now ({2}), up to R67 over {3} (H rule {4}).\r'
        'To keep {3}: BBS rule {5} at {3}, before {1}.\rThis note comes once per pair.\r',
        'PN {0} gaat nu naar {1} ({2}), tot R67 via {3} (H-regel {4}).\r'
        'Om {3} te houden: BBS-regel {5} bij {3}, vóór {1}.\rDeze melding komt één keer per paar.\r',
        "Le PN {0} va maintenant à {1} ({2}), jusqu'à R67 via {3} (règle H {4}).\r"
        "Pour garder {3} : règle BBS {5} chez {3}, avant {1}.\rCe message n'arrive qu'une fois par paire.\r",
        'PN {0} jde nyní na {1} ({2}), do R67 přes {3} (pravidlo H {4}).\r'
        'Pro zachování {3}: pravidlo BBS {5} u {3}, před {1}.\rTato zpráva přijde jen jednou pro každý pár.\r',
        'PN {0} idzie teraz do {1} ({2}), do R67 przez {3} (reguła H {4}).\r'
        'Aby zostać przy {3}: reguła BBS {5} u {3}, przed {1}.\rTa wiadomość przychodzi raz na parę.\r',
        'O PN {0} vai agora para {1} ({2}), até R67 via {3} (regra H {4}).\r'
        'Para manter {3}: regra BBS {5} em {3}, antes de {1}.\rEsta nota chega uma vez por par.\r',
        'Il PN {0} va ora a {1} ({2}), fino a R67 tramite {3} (regola H {4}).\r'
        'Per tenere {3}: regola BBS {5} presso {3}, prima di {1}.\rQuesta nota arriva una volta per coppia.\r',
        'PN {0} теперь идёт к {1} ({2}), до R67 через {3} (правило H {4}).\r'
        'Чтобы оставить {3}: правило BBS {5} у {3}, перед {1}.\rЭто сообщение приходит один раз на пару.\r',
        'PN {0} тепер іде до {1} ({2}), до R67 через {3} (правило H {4}).\r'
        'Щоб залишити {3}: правило BBS {5} у {3}, перед {1}.\rЦе повідомлення приходить один раз на пару.\r',
        'El PN {0} va ahora a {1} ({2}), hasta R67 vía {3} (regla H {4}).\r'
        'Para mantener {3}: regla BBS {5} en {3}, antes de {1}.\rEste aviso llega una vez por par.\r'),
    'bbs_spn_no_route': (
        '*** Keine BBS für den Forward ***\rMail   : {0}\rTyp    : {1}\rBID    : {2}\rAn     : {3}\rBetreff: {4}\r',
        '*** No BBS to FWD ***\rMsg    : {0}\rTyp    : {1}\rBID    : {2}\rTo     : {3}\rSubject: {4}\r',
        '*** Geen BBS voor de forward ***\rBericht  : {0}\rType     : {1}\rBID      : {2}\rAan      : {3}\r'
        'Onderwerp: {4}\r',
        '*** Aucune BBS pour le forward ***\rMessage : {0}\rType    : {1}\rBID     : {2}\rÀ       : {3}\r'
        'Sujet   : {4}\r',
        '*** Žádná BBS pro forward ***\rZpráva : {0}\rTyp    : {1}\rBID    : {2}\rKomu   : {3}\rPředmět: {4}\r',
        '*** Brak BBS do forwardu ***\rWiad.  : {0}\rTyp    : {1}\rBID    : {2}\rDo     : {3}\rTemat  : {4}\r',
        '*** Nenhuma BBS para o forward ***\rMensagem: {0}\rTipo    : {1}\rBID     : {2}\rPara    : {3}\r'
        'Assunto : {4}\r',
        '*** Nessuna BBS per il forward ***\rMessaggio: {0}\rTipo     : {1}\rBID      : {2}\rA        : {3}\r'
        'Oggetto  : {4}\r',
        '*** Нет BBS для forward ***\rПисьмо : {0}\rТип    : {1}\rBID    : {2}\rКому   : {3}\rТема   : {4}\r',
        '*** Немає BBS для forward ***\rЛист   : {0}\rТип    : {1}\rBID    : {2}\rКому   : {3}\rТема   : {4}\r',
        '*** Ninguna BBS para el forward ***\rMensaje: {0}\rTipo   : {1}\rBID    : {2}\rPara   : {3}\r'
        'Asunto : {4}\r'),
    'bbs_spn_pn_not_queued': (
        '*** PN nicht für den Forward eingereiht ***\rMail: {0}\rBID: {1}\r',
        '*** PN not queued for forward ***\rMsg: {0}\rBID: {1}\r',
        '*** PN niet in de forward-wachtrij gezet ***\rBericht: {0}\rBID: {1}\r',
        '*** PN non mise en file pour le forward ***\rMessage : {0}\rBID : {1}\r',
        '*** PN nezařazena do fronty forwardu ***\rZpráva: {0}\rBID: {1}\r',
        '*** PN nie dodana do kolejki forwardu ***\rWiad.: {0}\rBID: {1}\r',
        '*** PN não colocada na fila do forward ***\rMensagem: {0}\rBID: {1}\r',
        '*** PN non messa in coda per il forward ***\rMessaggio: {0}\rBID: {1}\r',
        '*** PN не поставлена в очередь forward ***\rПисьмо: {0}\rBID: {1}\r',
        '*** PN не поставлено в чергу forward ***\rЛист: {0}\rBID: {1}\r',
        '*** PN no puesta en cola para el forward ***\rMensaje: {0}\rBID: {1}\r'),
    'bbs_spn_not_queued': (
        '*** Mail nicht für den Forward eingereiht ***\rMail   : {0}\rTyp    : {1}\rBID    : {2}\rAn BBS : {3}\r',
        '*** Mail not queued for forward ***\rMsg    : {0}\rTyp    : {1}\rBID    : {2}\rTo BBS : {3}\r',
        '*** Mail niet in de forward-wachtrij gezet ***\rBericht: {0}\rType   : {1}\rBID    : {2}\rAan BBS: {3}\r',
        '*** Mail non mis en file pour le forward ***\rMessage: {0}\rType   : {1}\rBID    : {2}\rÀ BBS  : {3}\r',
        '*** Zpráva nezařazena do fronty forwardu ***\rZpráva : {0}\rTyp    : {1}\rBID    : {2}\rDo BBS : {3}\r',
        '*** Wiadomość nie dodana do kolejki forwardu ***\rWiad.  : {0}\rTyp    : {1}\rBID    : {2}\rDo BBS : {3}\r',
        '*** Mail não colocado na fila do forward ***\rMensagem: {0}\rTipo    : {1}\rBID     : {2}\rPara BBS: {3}\r',
        '*** Mail non messa in coda per il forward ***\rMessaggio: {0}\rTipo     : {1}\rBID      : {2}\r'
        'A BBS    : {3}\r',
        '*** Письмо не поставлено в очередь forward ***\rПисьмо : {0}\rТип    : {1}\rBID    : {2}\rНа BBS : {3}\r',
        '*** Лист не поставлено в чергу forward ***\rЛист   : {0}\rТип    : {1}\rBID    : {2}\rНа BBS : {3}\r',
        '*** Mail no puesto en cola para el forward ***\rMensaje: {0}\rTipo   : {1}\rBID    : {2}\rA BBS  : {3}\r'),
    'bbs_spn_removed': (
        '{0} Mails in der Forward-Warteschlange warten auf {1}, das kein Forward-Partner mehr ist.\rLöschen oder '
        'auf einen anderen Partner umleiten (Forward-Warteschlange), oder {1} wieder eintragen.\r',
        '{0} mails in the forward queue wait for {1}, which is no forward partner any more.\rDelete them or route '
        'them to another partner (forward queue), or enter {1} again.\r',
        '{0} mails in de forward-wachtrij wachten op {1}, dat geen forward-partner meer is.\rVerwijder ze of '
        'leid ze om naar een andere partner (forward-wachtrij), of voer {1} opnieuw in.\r',
        '{0} mails dans la file de forward attendent {1}, qui n\'est plus partenaire de forward.\rSupprimez-les '
        'ou envoyez-les à un autre partenaire (file de forward), ou saisissez de nouveau {1}.\r',
        '{0} zpráv ve frontě forwardu čeká na {1}, který už není forward partner.\rSmažte je nebo je přesměrujte '
        'na jiného partnera (fronta forwardu), nebo znovu zadejte {1}.\r',
        '{0} wiadomości w kolejce forwardu czeka na {1}, który nie jest już partnerem forwardu.\rUsuń je lub '
        'przekieruj do innego partnera (kolejka forwardu), albo wpisz {1} ponownie.\r',
        '{0} mails na fila do forward esperam por {1}, que já não é parceiro de forward.\rApague-os ou '
        'encaminhe-os para outro parceiro (fila do forward), ou introduza {1} de novo.\r',
        '{0} mail nella coda di forward aspettano {1}, che non è più partner di forward.\rCancellale o '
        'instradale a un altro partner (coda di forward), oppure inserisci di nuovo {1}.\r',
        '{0} писем в очереди forward ждут {1}, который больше не партнёр forward.\rУдалите их или направьте '
        'другому партнёру (очередь forward), или снова введите {1}.\r',
        '{0} листів у черзі forward чекають на {1}, який більше не партнер forward.\rВидаліть їх або спрямуйте '
        'іншому партнеру (черга forward), або знову введіть {1}.\r',
        '{0} mails en la cola de forward esperan a {1}, que ya no es socio de forward.\rBórrelos o envíelos a '
        'otro socio (cola de forward), o introduzca {1} de nuevo.\r'),

    # ------------------------------------------------------------------ forward session (bbs_fwd_connection)
    'bbs_spn_offset': (
        'MSG: {0}\rFWD-ID: {1}\r{2} bat {3} Mal, diese Mail ab einem Offset fortzusetzen (Fortsetzen ist nicht '
        'ausgehandelt). Sie wird nicht wieder angeboten (EO); bei Bedarf von Hand neu senden.',
        'MSG: {0}\rFWD-ID: {1}\r{2} asked {3} times to resume this mail at an offset (resume is not negotiated). '
        'Not offered again (EO); send it again by hand if needed.',
        'MSG: {0}\rFWD-ID: {1}\r{2} vroeg {3} keer deze mail vanaf een offset te hervatten (hervatten is niet '
        'onderhandeld). Niet opnieuw aangeboden (EO); stuur hem zo nodig met de hand opnieuw.',
        'MSG : {0}\rFWD-ID : {1}\r{2} a demandé {3} fois de reprendre ce mail à un décalage (la reprise n\'est pas '
        'négociée). Plus proposé (EO) ; renvoyez-le à la main si besoin.',
        'MSG: {0}\rFWD-ID: {1}\r{2} požádal {3}krát o pokračování této zprávy od offsetu (pokračování není '
        'vyjednáno). Už se nenabídne (EO); v případě potřeby ji pošlete znovu ručně.',
        'MSG: {0}\rFWD-ID: {1}\r{2} prosił {3} razy o wznowienie tej wiadomości od offsetu (wznawianie nie jest '
        'wynegocjowane). Nie będzie ponownie oferowana (EO); w razie potrzeby wyślij ją ręcznie.',
        'MSG: {0}\rFWD-ID: {1}\r{2} pediu {3} vezes para retomar este mail num offset (a retoma não está '
        'negociada). Não é oferecido de novo (EO); envie-o de novo à mão se for preciso.',
        'MSG: {0}\rFWD-ID: {1}\r{2} ha chiesto {3} volte di riprendere questa mail da un offset (la ripresa non è '
        'negoziata). Non viene più offerta (EO); rimandala a mano se serve.',
        'MSG: {0}\rFWD-ID: {1}\r{2} {3} раз просил продолжить это письмо со смещения (продолжение не '
        'согласовано). Больше не предлагается (EO); при необходимости отправьте вручную.',
        'MSG: {0}\rFWD-ID: {1}\r{2} {3} разів просив продовжити цей лист зі зміщення (продовження не '
        'узгоджено). Більше не пропонується (EO); за потреби надішліть вручну.',
        'MSG: {0}\rFWD-ID: {1}\r{2} pidió {3} veces reanudar este mail en un offset (la reanudación no está '
        'negociada). No se ofrece de nuevo (EO); envíelo de nuevo a mano si hace falta.'),
    # R83 user finding: '=' / no answer for one offer, too often or too long (bbs_forward.md 3.4.1)
    # R83-1 C12: {3} the answers in all (column try, kept), {4} of them in this run since {5} (its first one)
    'bbs_spn_later': (
        "MSG: {0}\rFWD-ID: {1}\r{2} antwortete insgesamt {3} Mal mit '=' (später) oder gar nicht auf dieses "
        'Angebot, davon {4} Mal seit {5}. Sie wird nicht wieder angeboten (EL); im BBS-Fenster unter '
        'Warteschlange, Filter „given up“, mit „Erneut anbieten“ wieder freigeben.',
        "MSG: {0}\rFWD-ID: {1}\r{2} answered this offer {3} times in all with '=' (later) or not at all, {4} of "
        'them since {5}. Not offered again (EL); release it in the BBS window under queue, filter "given up", '
        'with "Offer again".',
        "MSG: {0}\rFWD-ID: {1}\r{2} antwoordde in totaal {3} keer met '=' (later) of helemaal niet op dit aanbod, "
        'waarvan {4} keer sinds {5}. Niet opnieuw aangeboden (EL); vrijgeven in het BBS-venster onder wachtrij, '
        'filter "given up", met "Opnieuw aanbieden".',
        "MSG : {0}\rFWD-ID : {1}\r{2} a répondu en tout {3} fois '=' (plus tard) ou pas du tout à cette offre, "
        "dont {4} fois depuis {5}. Plus proposé (EL) ; à libérer dans la fenêtre BBS, file d'attente, filtre « "
        'given up », avec « Proposer à nouveau ».',
        "MSG: {0}\rFWD-ID: {1}\r{2} odpověděl na tuto nabídku celkem {3}krát '=' (později) nebo vůbec, z toho "
        '{4}krát od {5}. Už se nenabídne (EL); uvolněte ji v okně BBS ve frontě, filtr „given up“, tlačítkem '
        '„Nabídnout znovu“.',
        "MSG: {0}\rFWD-ID: {1}\r{2} odpowiedział na tę ofertę łącznie {3} razy '=' (później) lub wcale, z tego "
        '{4} razy od {5}. Nie będzie ponownie oferowana (EL); zwolnij ją w oknie BBS w kolejce, filtr „given up”, '
        'przyciskiem „Zaoferuj ponownie”.',
        "MSG: {0}\rFWD-ID: {1}\r{2} respondeu no total {3} vezes '=' (mais tarde) ou nada a esta oferta, {4} "
        'delas desde {5}. Não é oferecido de novo (EL); liberte-o na janela BBS, na fila, filtro "given up", com '
        '"Oferecer de novo".',
        "MSG: {0}\rFWD-ID: {1}\r{2} ha risposto in tutto {3} volte '=' (più tardi) o per niente a questa offerta, "
        'di cui {4} dal {5}. Non viene più offerta (EL); liberala nella finestra BBS, coda, filtro "given up", '
        'con "Offri di nuovo".',
        "MSG: {0}\rFWD-ID: {1}\r{2} ответил на это предложение всего {3} раз '=' (позже) или не ответил вовсе, из "
        'них {4} раз с {5}. Больше не предлагается (EL); освободите в окне BBS, очередь, фильтр «given up», '
        'кнопкой «Предложить снова».',
        "MSG: {0}\rFWD-ID: {1}\r{2} відповів на цю пропозицію загалом {3} разів '=' (пізніше) або не відповів "
        'зовсім, з них {4} разів з {5}. Більше не пропонується (EL); звільніть у вікні BBS, черга, фільтр «given '
        'up», кнопкою «Запропонувати знову».',
        "MSG: {0}\rFWD-ID: {1}\r{2} respondió en total {3} veces '=' (más tarde) o nada a esta oferta, {4} de "
        'ellas desde {5}. No se ofrece de nuevo (EL); libérelo en la ventana BBS, cola, filtro "given up", con '
        '"Ofrecer de nuevo".'),
    'bbs_spn_held': (
        'MSG: {0}\rFWD-ID: {1}\rZurückgehalten von {2}', 'MSG: {0}\rFWD-ID: {1}\rHeld by {2}',
        'MSG: {0}\rFWD-ID: {1}\rVastgehouden door {2}', 'MSG : {0}\rFWD-ID : {1}\rRetenu par {2}',
        'MSG: {0}\rFWD-ID: {1}\rZadrženo od {2}', 'MSG: {0}\rFWD-ID: {1}\rWstrzymane przez {2}',
        'MSG: {0}\rFWD-ID: {1}\rRetido por {2}', 'MSG: {0}\rFWD-ID: {1}\rTrattenuto da {2}',
        'MSG: {0}\rFWD-ID: {1}\rЗадержано {2}', 'MSG: {0}\rFWD-ID: {1}\rЗатримано {2}',
        'MSG: {0}\rFWD-ID: {1}\rRetenido por {2}'),
    'bbs_spn_rejected': (
        'MSG: {0}\rFWD-ID: {1}\rAbgelehnt von {2}', 'MSG: {0}\rFWD-ID: {1}\rRejected by {2}',
        'MSG: {0}\rFWD-ID: {1}\rGeweigerd door {2}', 'MSG : {0}\rFWD-ID : {1}\rRefusé par {2}',
        'MSG: {0}\rFWD-ID: {1}\rOdmítnuto od {2}', 'MSG: {0}\rFWD-ID: {1}\rOdrzucone przez {2}',
        'MSG: {0}\rFWD-ID: {1}\rRecusado por {2}', 'MSG: {0}\rFWD-ID: {1}\rRifiutato da {2}',
        'MSG: {0}\rFWD-ID: {1}\rОтклонено {2}', 'MSG: {0}\rFWD-ID: {1}\rВідхилено {2}',
        'MSG: {0}\rFWD-ID: {1}\rRechazado por {2}'),
    # PRIO 153 T4 (bbs_netx.md 3.11.3): once after the update
    'bbs_spn_t_wp_server': (
        'WP-SERVER', 'WP SERVER', 'WP-SERVER', 'SERVEUR WP', 'WP SERVER', 'SERWER WP', 'SERVIDOR WP', 'SERVER WP',
        'WP SERVER', 'WP SERVER', 'SERVIDOR WP'),        # a subject: Latin-1 (R67), as the other titles
    # the path = the GUI texts (KOORDINATION>BBS-262: BBS menu > BBS settings > Housekeeping > 'Exchange /
    # reroute' > the switch; tests/test_bbs_gui_keys_pn_r82 keeps them equal)
    'bbs_spn_wp_server_note': (
        'Der WP-Server ist verfügbar und nach dem Update aus.\r'
        'BBS -> BBS-Einstellungen -> Housekeeping -> Austausch / Umleiten -> WP-Anfragen beantworten',
        'The WP server is available and off after the update.\r'
        'BBS -> BBS settings -> Housekeeping -> Exchange / reroute -> Answer WP requests',
        'De WP-server is beschikbaar en na de update uit.\r'
        'BBS -> BBS-instellingen -> Housekeeping -> Uitwisseling / omleiden -> WP-verzoeken beantwoorden',
        'Le serveur WP est disponible et désactivé après la mise à jour.\r'
        'BBS -> Paramètres BBS -> Nettoyage -> Échange / déviation -> Répondre aux demandes WP',
        'WP server je k dispozici a po aktualizaci vypnutý.\r'
        'BBS -> Nastavení BBS -> Úklid -> Výměna / přesměrování -> Odpovídat na dotazy WP',
        'Serwer WP jest dostępny i po aktualizacji wyłączony.\r'
        'BBS -> Ustawienia BBS -> Porządki -> Wymiana / przekierowanie -> Odpowiadać na zapytania WP',
        'O servidor WP está disponível e desligado após a atualização.\r'
        'BBS -> Definições BBS -> Limpeza -> Troca / desvio -> Responder a pedidos WP',
        "Il server WP è disponibile e spento dopo l'aggiornamento.\r"
        'BBS -> Impostazioni BBS -> Pulizia -> Scambio / deviazione -> Rispondere alle richieste WP',
        'WP-сервер доступен и после обновления выключен.\r'
        'BBS -> Настройки BBS -> Очистка -> Обмен / перенаправление -> Отвечать на запросы WP',
        'WP-сервер доступний і після оновлення вимкнений.\r'
        'BBS -> Налаштування BBS -> Очищення -> Обмін / перенаправлення -> Відповідати на запити WP',
        'El servidor WP está disponible y apagado tras la actualización.\r'
        'BBS -> Ajustes BBS -> Limpieza -> Intercambio / desvío -> Responder a solicitudes WP'),
    # PRIO 154 T3 (bbs_forward.md 3.8.1): one more line of the 'rejected' PN
    'bbs_spn_rerouted': (
        'Umgeleitet über {0}', 'Rerouted over {0}', 'Omgeleid via {0}', 'Redirigé par {0}', 'Přesměrováno přes {0}',
        'Przekierowano przez {0}', 'Reencaminhado por {0}', 'Reindirizzato via {0}', 'Перенаправлено через {0}',
        'Перенаправлено через {0}', 'Redirigido por {0}'),
    'bbs_spn_reroute_none': (
        'Kein anderer Weg (unzustellbar)', 'No other way (undeliverable)', 'Geen andere weg (onbestelbaar)',
        'Pas d\'autre chemin (non distribuable)', 'Žádná jiná cesta (nedoručitelné)', 'Brak innej drogi (niedoręczalne)',
        'Nenhum outro caminho (não entregável)', 'Nessun\'altra via (non recapitabile)', 'Другого пути нет (не доставить)',
        'Іншого шляху немає (не доставити)', 'Ningún otro camino (no entregable)'),
    'bbs_spn_reroute_once': (
        'Schon einmal umgeleitet (unzustellbar)', 'Already rerouted once (undeliverable)',
        'Al eens omgeleid (onbestelbaar)', 'Déjà redirigé une fois (non distribuable)',
        'Již jednou přesměrováno (nedoručitelné)', 'Już raz przekierowano (niedoręczalne)',
        'Já reencaminhado uma vez (não entregável)', 'Già reindirizzato una volta (non recapitabile)',
        'Уже перенаправлено один раз (не доставить)', 'Вже перенаправлено один раз (не доставити)',
        'Ya redirigido una vez (no entregable)'),
    # PRIO 154 T6 (bbs_forward.md 3.8.2): pattern 1 answer of a foreign box ({0} BID, {1} box, {2} sent to)
    'bbs_spn_bcm_unknown': (
        'MSG: {0}\rvon {1} als unbekannt gemeldet (gesendet über {2})',
        'MSG: {0}\rreported as unknown by {1} (sent over {2})',
        'MSG: {0}\rdoor {1} als onbekend gemeld (verzonden via {2})',
        'MSG : {0}\rsignalé inconnu par {1} (envoyé via {2})',
        'MSG: {0}\r{1} hlásí neznámý (odesláno přes {2})',
        'MSG: {0}\r{1} zgłasza jako nieznany (wysłano przez {2})',
        'MSG: {0}\rcomunicado como desconhecido por {1} (enviado por {2})',
        'MSG: {0}\rsegnalato come sconosciuto da {1} (inviato tramite {2})',
        'MSG: {0}\r{1} сообщает: неизвестен (отправлено через {2})',
        'MSG: {0}\r{1} повідомляє: невідомий (надіслано через {2})',
        'MSG: {0}\rcomunicado como desconocido por {1} (enviado por {2})'),
    # A7 3.8.3 b: the no-route reaction ({0} box, {1} BID, {2} target, {3} what was done)
    'bbs_spn_t_noroute_report': (
        'NO ROUTE GEMELDET ({0})', 'NO ROUTE REPORTED ({0})', 'NO ROUTE GEMELD ({0})', 'NO ROUTE SIGNALÉ ({0})',
        'NO ROUTE HLÁSENO ({0})', 'NO ROUTE ZGLOSZONO ({0})', 'NO ROUTE COMUNICADO ({0})',
        'NO ROUTE SEGNALATO ({0})', 'NO ROUTE REPORTED ({0})', 'NO ROUTE REPORTED ({0})',
        'NO ROUTE INFORMADO ({0})'),
    'bbs_spn_noroute_report': (
        '{0} meldet für MSG {1} keinen Weg nach {2}. Empfänger für diesen Partner gesperrt; {3}',
        '{0} reports no route to {2} for MSG {1}. Recipient blocked for this partner; {3}',
        '{0} meldt geen route naar {2} voor MSG {1}. Ontvanger voor deze partner geblokkeerd; {3}',
        '{0} signale aucune route vers {2} pour MSG {1}. Destinataire bloqué pour ce partenaire ; {3}',
        '{0} hlásí pro MSG {1} žádnou cestu do {2}. Příjemce pro tohoto partnera blokován; {3}',
        '{0} zgłasza brak trasy do {2} dla MSG {1}. Odbiorca zablokowany dla tego partnera; {3}',
        '{0} informa que não há rota para {2} para MSG {1}. Destinatário bloqueado para este parceiro; {3}',
        '{0} segnala nessun percorso verso {2} per MSG {1}. Destinatario bloccato per questo partner; {3}',
        '{0} сообщает: нет маршрута к {2} для MSG {1}. Получатель заблокирован для этого партнёра; {3}',
        '{0} повідомляє: немає маршруту до {2} для MSG {1}. Одержувача заблоковано для цього партнера; {3}',
        '{0} informa que no hay ruta a {2} para MSG {1}. Destinatario bloqueado para este socio; {3}'),
    'bbs_spn_noroute_act_rerouted': (
        'umgeleitet über {0}.',
        'rerouted over {0}.',
        'omgeleid via {0}.',
        'redirigé via {0}.',
        'přesměrováno přes {0}.',
        'przekierowano przez {0}.',
        'redirecionado por {0}.',
        'reinstradato tramite {0}.',
        'перенаправлено через {0}.',
        'перенаправлено через {0}.',
        'redirigido por {0}.'),
    'bbs_spn_noroute_act_held': (
        'die Mail ist angehalten (Hold), bitte entscheiden.',
        'the mail is held (Hold), please decide.',
        'de mail is vastgehouden (Hold), beslis a.u.b.',
        'le message est retenu (Hold), veuillez décider.',
        'zpráva je zadržena (Hold), rozhodněte prosím.',
        'wiadomość wstrzymana (Hold), proszę zdecydować.',
        'a mensagem está retida (Hold), decida por favor.',
        'il messaggio è trattenuto (Hold), decidere prego.',
        'письмо задержано (Hold), решите, пожалуйста.',
        'лист затримано (Hold), будь ласка, вирішіть.',
        'el mensaje está retenido (Hold), decida por favor.'),
    'bbs_spn_noroute_act_hold_none': (
        'Anhalten ist in dieser Version noch nicht möglich; die Mail bleibt, wie sie ist.',
        'holding is not possible in this version yet; the mail stays as it is.',
        'vasthouden kan in deze versie nog niet; de mail blijft zoals hij is.',
        'la retenue n\'est pas encore possible dans cette version ; le message reste tel quel.',
        'zadržení v této verzi ještě není možné; zpráva zůstává, jak je.',
        'wstrzymanie nie jest jeszcze możliwe w tej wersji; wiadomość pozostaje bez zmian.',
        'reter ainda não é possível nesta versão; a mensagem fica como está.',
        'trattenere non è ancora possibile in questa versione; il messaggio resta com\'è.',
        'задержка в этой версии пока невозможна; письмо остаётся как есть.',
        'затримання в цій версії ще неможливе; лист залишається як є.',
        'retener aún no es posible en esta versión; el mensaje queda como está.'),
    'bbs_spn_noroute_act_hold_fail': (
        'Anhalten ist fehlgeschlagen; die Mail bleibt, wie sie ist.',
        'holding failed; the mail stays as it is.',
        'vasthouden is mislukt; de mail blijft zoals hij is.',
        'la retenue a échoué ; le message reste tel quel.',
        'zadržení selhalo; zpráva zůstává, jak je.',
        'wstrzymanie nie powiodło się; wiadomość pozostaje bez zmian.',
        'reter falhou; a mensagem fica como está.',
        'trattenere non è riuscito; il messaggio resta com\'è.',
        'задержка не удалась; письмо остаётся как есть.',
        'затримання не вдалося; лист залишається як є.',
        'retener falló; el mensaje queda como está.'),
    'bbs_spn_noroute_block_full': (
        'Die Sperrliste dieses Partners ist voll (200): nichts Neues gesperrt.',
        'The block list of this partner is full (200): nothing new blocked.',
        'De blokkeerlijst van deze partner is vol (200): niets nieuws geblokkeerd.',
        'La liste de blocage de ce partenaire est pleine (200) : rien de nouveau bloqué.',
        'Seznam blokací tohoto partnera je plný (200): nic nového neblokováno.',
        'Lista blokad tego partnera jest pełna (200): nic nowego nie zablokowano.',
        'A lista de bloqueio deste parceiro está cheia (200): nada novo bloqueado.',
        'La lista di blocco di questo partner è piena (200): nulla di nuovo bloccato.',
        'Список блокировок этого партнёра полон (200): ничего нового не заблокировано.',
        'Список блокувань цього партнера повний (200): нічого нового не заблоковано.',
        'La lista de bloqueo de este socio está llena (200): nada nuevo bloqueado.'),
    'bbs_spn_bcm_twice': (
        'Die Mail ist jetzt zweimal unterwegs (der erste Weg war S+).',
        'The mail is on its way twice now (the first way was S+).',
        'De mail is nu twee keer onderweg (de eerste weg was S+).',
        'Le mail est maintenant envoyé deux fois (le premier chemin était S+).',
        'Zpráva je teď na cestě dvakrát (první cesta byla S+).',
        'Wiadomość jest teraz w drodze dwa razy (pierwsza droga była S+).',
        'O mail está agora a caminho duas vezes (o primeiro caminho foi S+).',
        'La mail ora è in viaggio due volte (il primo percorso era S+).',
        'Письмо теперь в пути дважды (первый путь был S+).',
        'Лист тепер у дорозі двічі (перший шлях був S+).',
        'El correo está ahora en camino dos veces (el primer camino fue S+).'),
    'bbs_spn_reroute_more': (
        'und {0} weitere Ablehnungen dieses Partners', 'and {0} more refusals of this partner',
        'en nog {0} weigeringen van deze partner', 'et {0} autres refus de ce partenaire',
        'a dalších {0} odmítnutí tohoto partnera', 'i {0} kolejnych odmów tego partnera',
        'e mais {0} recusas deste parceiro', 'e altri {0} rifiuti di questo partner',
        'и ещё {0} отказов этого партнёра', 'і ще {0} відмов цього партнера', 'y {0} rechazos más de este socio'),
    'bbs_spn_error_by': (
        'MSG: {0}\rFWD-ID: {1}\rFehler bei {2}', 'MSG: {0}\rFWD-ID: {1}\rError by {2}',
        'MSG: {0}\rFWD-ID: {1}\rFout bij {2}', 'MSG : {0}\rFWD-ID : {1}\rErreur chez {2}',
        'MSG: {0}\rFWD-ID: {1}\rChyba u {2}', 'MSG: {0}\rFWD-ID: {1}\rBłąd u {2}',
        'MSG: {0}\rFWD-ID: {1}\rErro em {2}', 'MSG: {0}\rFWD-ID: {1}\rErrore presso {2}',
        'MSG: {0}\rFWD-ID: {1}\rОшибка у {2}', 'MSG: {0}\rFWD-ID: {1}\rПомилка у {2}',
        'MSG: {0}\rFWD-ID: {1}\rError en {2}'),
    'bbs_spn_rx_big': (
        'Mail {1} von {0} wurde größer als {2} Bytes (Vorschlag {3} Bytes).\rSitzung abgebrochen, die Mail bleibt '
        'beim Partner.\r',
        'Mail {1} from {0} grew past {2} bytes (proposal {3} bytes).\rSession aborted, the mail stays at the '
        'partner.\r',
        'Mail {1} van {0} werd groter dan {2} bytes (voorstel {3} bytes).\rSessie afgebroken, de mail blijft bij '
        'de partner.\r',
        'Le mail {1} de {0} a dépassé {2} octets (proposition {3} octets).\rSession interrompue, le mail reste '
        'chez le partenaire.\r',
        'Zpráva {1} od {0} přesáhla {2} bajtů (návrh {3} bajtů).\rRelace přerušena, zpráva zůstává u partnera.\r',
        'Wiadomość {1} od {0} przekroczyła {2} bajtów (propozycja {3} bajtów).\rSesja przerwana, wiadomość '
        'zostaje u partnera.\r',
        'O mail {1} de {0} ultrapassou {2} bytes (proposta {3} bytes).\rSessão interrompida, o mail fica no '
        'parceiro.\r',
        'Il mail {1} da {0} ha superato {2} byte (proposta {3} byte).\rSessione interrotta, il mail resta al '
        'partner.\r',
        'Письмо {1} от {0} превысило {2} байт (предложение {3} байт).\rСеанс прерван, письмо остаётся у '
        'партнёра.\r',
        'Лист {1} від {0} перевищив {2} байт (пропозиція {3} байт).\rСеанс перервано, лист залишається у '
        'партнера.\r',
        'El mail {1} de {0} superó {2} bytes (propuesta {3} bytes).\rSesión interrumpida, el mail queda en el '
        'socio.\r'),
    'bbs_spn_rx_error': (
        'Mail von {0} konnte nicht gespeichert werden.\rBID: {1}\rGrund: {2}\rRohtext: {3}\r',
        'Mail from {0} could not be stored.\rBID: {1}\rReason: {2}\rRaw text: {3}\r',
        'Mail van {0} kon niet worden opgeslagen.\rBID: {1}\rReden: {2}\rRuwe tekst: {3}\r',
        'Le mail de {0} n\'a pas pu être enregistré.\rBID : {1}\rRaison : {2}\rTexte brut : {3}\r',
        'Zprávu od {0} nebylo možné uložit.\rBID: {1}\rDůvod: {2}\rSurový text: {3}\r',
        'Nie udało się zapisać wiadomości od {0}.\rBID: {1}\rPowód: {2}\rSurowy tekst: {3}\r',
        'Não foi possível guardar o mail de {0}.\rBID: {1}\rMotivo: {2}\rTexto bruto: {3}\r',
        'Non è stato possibile salvare la mail da {0}.\rBID: {1}\rMotivo: {2}\rTesto grezzo: {3}\r',
        'Письмо от {0} не удалось сохранить.\rBID: {1}\rПричина: {2}\rИсходный текст: {3}\r',
        'Лист від {0} не вдалося зберегти.\rBID: {1}\rПричина: {2}\rСирий текст: {3}\r',
        'No se pudo guardar el mail de {0}.\rBID: {1}\rMotivo: {2}\rTexto en bruto: {3}\r'),
    'bbs_spn_not_saved': (
        'NICHT GESPEICHERT, siehe BBS-Log', 'NOT SAVED, see BBS log', 'NIET OPGESLAGEN, zie BBS-log',
        'NON ENREGISTRÉ, voir le journal BBS', 'NEULOŽENO, viz log BBS', 'NIE ZAPISANO, zob. log BBS',
        'NÃO GUARDADO, ver registo BBS', 'NON SALVATO, vedi log BBS', 'НЕ СОХРАНЕНО, см. журнал BBS',
        'НЕ ЗБЕРЕЖЕНО, див. журнал BBS', 'NO GUARDADO, ver registro BBS'),
    # S7 (SECURITY>KOORDINATION-405, R68): sysop PNs of a partner gated per partner and cause (bbs_sysop_gate)
    'bbs_spn_t_gate_sum': (
        'SAMMELMELDUNG {0}', 'SUMMARY {0}', 'SAMENVATTING {0}', 'RÉSUMÉ {0}', 'SOUHRN {0}', 'PODSUMOWANIE {0}',
        'RESUMO {0}', 'RIEPILOGO {0}', 'SUMMARY {0}', 'SUMMARY {0}', 'RESUMEN {0}'),
    'bbs_spn_gate_sum': (
        '{0} weitere Fälle "{2}" von {1} seit {3}, nur gezählt (je Partner und Ursache höchstens eine PN je '
        'Stunde). Einzelheiten im BBS-Log.\r',
        '{0} more cases "{2}" from {1} since {3}, only counted (one PN per partner and cause and hour at most). '
        'Details in the BBS log.\r',
        '{0} gevallen meer "{2}" van {1} sinds {3}, alleen geteld (per partner en oorzaak hoogstens één PN per '
        'uur). Details in het BBS-log.\r',
        '{0} cas de plus « {2} » de {1} depuis {3}, seulement comptés (au plus un PN par partenaire, cause et '
        'heure). Détails dans le journal BBS.\r',
        'Dalších {0} případů "{2}" od {1} od {3}, jen započteno (nejvýše jedna PN za hodinu na partnera a '
        'příčinu). Podrobnosti v logu BBS.\r',
        'Kolejne {0} przypadków "{2}" od {1} od {3}, tylko policzone (najwyżej jedna PN na godzinę na partnera '
        'i przyczynę). Szczegóły w logu BBS.\r',
        'Mais {0} casos "{2}" de {1} desde {3}, apenas contados (no máximo uma PN por parceiro, causa e hora). '
        'Detalhes no registo BBS.\r',
        'Altri {0} casi "{2}" da {1} dalle {3}, solo contati (al massimo una PN per partner, causa e ora). '
        'Dettagli nel log BBS.\r',
        'Ещё {0} случаев "{2}" от {1} с {3}, только подсчитаны (не более одного PN в час на партнёра и '
        'причину). Подробности в журнале BBS.\r',
        'Ще {0} випадків "{2}" від {1} з {3}, лише пораховано (не більше одного PN на годину на партнера й '
        'причину). Подробиці в журналі BBS.\r',
        '{0} casos más "{2}" de {1} desde {3}, solo contados (como mucho un PN por socio, causa y hora). '
        'Detalles en el registro BBS.\r'),
    'bbs_spn_gate_more': (
        '\r({0} Fälle davor nur gezählt, Einzelheiten im BBS-Log)\r',
        '\r({0} cases before only counted, details in the BBS log)\r',
        '\r({0} gevallen hiervoor alleen geteld, details in het BBS-log)\r',
        '\r({0} cas précédents seulement comptés, détails dans le journal BBS)\r',
        '\r({0} předchozích případů jen započteno, podrobnosti v logu BBS)\r',
        '\r({0} wcześniejszych przypadków tylko policzono, szczegóły w logu BBS)\r',
        '\r({0} casos anteriores apenas contados, detalhes no registo BBS)\r',
        '\r({0} casi precedenti solo contati, dettagli nel log BBS)\r',
        '\r({0} предыдущих случаев только подсчитаны, подробности в журнале BBS)\r',
        '\r({0} попередніх випадків лише пораховано, подробиці в журналі BBS)\r',
        '\r({0} casos anteriores solo contados, detalles en el registro BBS)\r'),
    'bbs_spn_gate_c_no_route': (
        'PN ohne Weg', 'PN without a way', 'PN zonder route', 'PN sans route', 'PN bez cesty', 'PN bez trasy',
        'PN sem rota', 'PN senza percorso', 'PN без маршрута', 'PN без маршруту', 'PN sin ruta'),
    'bbs_spn_gate_c_rx_big': (
        'Mail zu groß', 'mail too big', 'mail te groot', 'mail trop grand', 'zpráva příliš velká',
        'wiadomość za duża', 'mail grande demais', 'mail troppo grande', 'письмо слишком большое',
        'лист завеликий', 'mail demasiado grande'),
    'bbs_spn_gate_c_rx_error': (
        'Mail nicht gespeichert', 'mail not stored', 'mail niet opgeslagen', 'mail non enregistré',
        'zpráva neuložena', 'wiadomość niezapisana', 'mail não guardado', 'mail non salvato', 'письмо не сохранено',
        'лист не збережено', 'mail no guardado'),
}
