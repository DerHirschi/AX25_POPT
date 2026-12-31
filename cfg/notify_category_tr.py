""" Notify categories: label and help in NL, FR, CZ, PL, PT, IT, RU, UA, ESP (texts by DEV-GUI, AI translated).
    Index 0..8 = language index 2..10 of PoPT (0 = DE, 1 = EN stay in cfg/schema/notify.CATEGORY_TEXTS).
    Read by gui/settings/notify_model.category_label/category_help; a new category needs an entry here (test). """
CATEGORY_TR = {
    'sysop_bell': (
        ('Sysop-bel', 'Cloche sysop', 'Zvonek sysopa', 'Dzwonek sysopa', 'Campainha do sysop',
         'Campanello sysop', 'Звонок сисопу', 'Дзвінок сисопу', 'Timbre del sysop'),
        ('Een verbonden station luidt de sysop-bel (//BELL).',
         'Une station connectée sonne la cloche du sysop (//BELL).',
         'Připojená stanice zvoní na zvonek sysopa (//BELL).',
         'Połączona stacja dzwoni dzwonkiem sysopa (//BELL).',
         'Uma estação ligada toca a campainha do sysop (//BELL).',
         'Una stazione connessa suona il campanello del sysop (//BELL).',
         'Подключённая станция звонит сисопу (//BELL).',
         'Підключена станція дзвонить сисопу (//BELL).',
         'Una estación conectada toca el timbre del sysop (//BELL).'),
    ),
    'pms_mail': (
        ('Nieuwe PMS-mail', 'Nouveau mail PMS', 'Nová pošta PMS', 'Nowa poczta PMS', 'Novo mail PMS',
         'Nuova mail PMS', 'Новое письмо PMS', 'Новий лист PMS', 'Nuevo correo PMS'),
        ('Nieuwe persoonlijke mail in de PMS of BBS.',
         'Nouveau mail personnel dans la PMS ou la BBS.',
         'Nová osobní pošta v PMS nebo BBS.',
         'Nowa poczta osobista w PMS lub BBS.',
         'Novo mail pessoal na PMS ou na BBS.',
         'Nuova mail personale nella PMS o nella BBS.',
         'Новое личное письмо в PMS или BBS.',
         'Новий особистий лист у PMS або BBS.',
         'Nuevo correo personal en la PMS o la BBS.'),
    ),
    'pms_fwd': (
        ('PMS-forward', 'Forward PMS', 'Forward PMS', 'Forward PMS', 'Forward PMS',
         'Forward PMS', 'Forward PMS', 'Forward PMS', 'Forward PMS'),
        ('De PMS-forward heeft mail uitgewisseld.',
         'Le forward de la PMS a échangé du courrier.',
         'Forward PMS vyměnil poštu.',
         'Forward PMS wymienił pocztę.',
         'O forward da PMS trocou mails.',
         'Il forward della PMS ha scambiato posta.',
         'Forward PMS обменялся почтой.',
         'Forward PMS обмінявся поштою.',
         'El forward de la PMS intercambió correo.'),
    ),
    'aprs_mail': (
        ('Nieuw APRS-bericht', 'Nouveau message APRS', 'Nová zpráva APRS', 'Nowa wiadomość APRS',
         'Nova mensagem APRS', 'Nuovo messaggio APRS', 'Новое сообщение APRS', 'Нове повідомлення APRS',
         'Nuevo mensaje APRS'),
        ('APRS-bericht aan dit station.',
         'Message APRS pour cette station.',
         'Zpráva APRS pro tuto stanici.',
         'Wiadomość APRS do tej stacji.',
         'Mensagem APRS para esta estação.',
         'Messaggio APRS per questa stazione.',
         'Сообщение APRS для этой станции.',
         'Повідомлення APRS для цієї станції.',
         'Mensaje APRS para esta estación.'),
    ),
    'station_alarm': (
        ('Stationsalarm', 'Alarme station', 'Alarm stanice', 'Alarm stacji', 'Alarme de estação',
         'Allarme stazione', 'Тревога станции', 'Тривога станції', 'Alarma de estación'),
        ('Stationsalarm van de MH-lijst.',
         'Alarme station de la liste MH.',
         'Alarm stanice ze seznamu MH.',
         'Alarm stacji z listy MH.',
         'Alarme de estação da lista MH.',
         'Allarme stazione della lista MH.',
         'Тревога станции из списка MH.',
         'Тривога станції зі списку MH.',
         'Alarma de estación de la lista MH.'),
    ),
    'tracer': (
        ('APRS-traceralarm', 'Alarme traceur APRS', 'Alarm APRS traceru', 'Alarm tracera APRS',
         'Alarme do tracer APRS', 'Allarme tracer APRS', 'Тревога APRS-трейсера', 'Тривога APRS-трейсера',
         'Alarma del tracer APRS'),
        ('Alarm van de APRS-tracer.',
         'Alarme du traceur APRS.',
         'Alarm APRS traceru.',
         'Alarm tracera APRS.',
         'Alarme do tracer APRS.',
         'Allarme del tracer APRS.',
         'Тревога APRS-трейсера.',
         'Тривога APRS-трейсера.',
         'Alarma del tracer APRS.'),
    ),
    'port_down': (
        ('Poort draait niet', 'Port arrêté', 'Port neběží', 'Port nie działa', 'Porta parada',
         'Porta ferma', 'Порт не работает', 'Порт не працює', 'Puerto detenido'),
        ('Een poort is uitgevallen of niet gestart.',
         'Un port s\'est arrêté ou n\'a pas démarré.',
         'Port přestal běžet nebo se nespustil.',
         'Port przestał działać lub się nie uruchomił.',
         'Uma porta parou ou não arrancou.',
         'Una porta si è fermata o non è partita.',
         'Порт остановился или не запустился.',
         'Порт зупинився або не запустився.',
         'Un puerto se detuvo o no arrancó.'),
    ),
    'port_up': (
        ('Poort draait weer', 'Port relancé', 'Port opět běží', 'Port znów działa', 'Porta ativa de novo',
         'Porta di nuovo attiva', 'Порт снова работает', 'Порт знову працює', 'Puerto activo de nuevo'),
        ('Een uitgevallen poort draait weer.',
         'Un port arrêté fonctionne à nouveau.',
         'Port, který přestal běžet, opět běží.',
         'Port, który przestał działać, znów działa.',
         'Uma porta que tinha parado está ativa de novo.',
         'Una porta che si era fermata è di nuovo attiva.',
         'Остановившийся порт снова работает.',
         'Порт, що зупинився, знову працює.',
         'Un puerto que se había detenido vuelve a funcionar.'),
    ),
    'security': (
        ('Beveiliging', 'Sécurité', 'Zabezpečení', 'Bezpieczeństwo', 'Segurança',
         'Sicurezza', 'Безопасность', 'Безпека', 'Seguridad'),
        ('Alarm of blokkade door de beveiliging. IP-adressen verlaten het station alleen gemaskeerd.',
         'Alerte ou blocage de la sécurité. Les adresses IP ne quittent la station que masquées.',
         'Výstraha nebo blokace zabezpečení. IP adresy opouštějí stanici jen maskované.',
         'Alarm lub blokada zabezpieczeń. Adresy IP opuszczają stację tylko zamaskowane.',
         'Alerta ou bloqueio da segurança. Os endereços IP só saem da estação mascarados.',
         'Allarme o blocco della sicurezza. Gli indirizzi IP escono dalla stazione solo mascherati.',
         'Тревога или блокировка защиты. IP-адреса покидают станцию только замаскированными.',
         'Тривога або блокування захисту. IP-адреси залишають станцію лише замаскованими.',
         'Alerta o bloqueo de la seguridad. Las direcciones IP solo salen de la estación enmascaradas.'),
    ),
    'station': (
        ('PoPT gestart/gestopt', 'PoPT démarré/arrêté', 'PoPT spuštěn/ukončen', 'PoPT uruchomiony/zatrzymany',
         'PoPT iniciado/parado', 'PoPT avviato/fermato', 'PoPT запущен/остановлен', 'PoPT запущено/зупинено',
         'PoPT iniciado/detenido'),
        ('PoPT is gestart of gestopt.',
         'PoPT a été démarré ou arrêté.',
         'PoPT byl spuštěn nebo ukončen.',
         'PoPT został uruchomiony lub zatrzymany.',
         'O PoPT foi iniciado ou parado.',
         'PoPT è stato avviato o fermato.',
         'PoPT был запущен или остановлен.',
         'PoPT було запущено або зупинено.',
         'PoPT se ha iniciado o detenido.'),
    ),
    'dx_mode': (
        ('DX-modus', 'Mode DX', 'Režim DX', 'Tryb DX', 'Modo DX',
         'Modalità DX', 'Режим DX', 'Режим DX', 'Modo DX'),
        ('De DX-modus is in- of uitgeschakeld (poorten, door wie, tot wanneer).',
         'Le mode DX a été activé ou désactivé (ports, par qui, jusqu\'à quand).',
         'Režim DX byl zapnut nebo vypnut (porty, kým, do kdy).',
         'Tryb DX został włączony lub wyłączony (porty, przez kogo, do kiedy).',
         'O modo DX foi ligado ou desligado (portas, por quem, até quando).',
         'La modalità DX è stata attivata o disattivata (porte, da chi, fino a quando).',
         'Режим DX включён или выключен (порты, кем, до какого времени).',
         'Режим DX увімкнено або вимкнено (порти, ким, до якого часу).',
         'El modo DX se ha activado o desactivado (puertos, por quién, hasta cuándo).'),
    ),
    'own_call_suspect': (
        ('Eigen roepnaam: verdacht', 'Propre indicatif : suspect', 'Vlastní značka: podezření',
         'Własny znak: podejrzenie', 'Próprio indicativo: suspeito', 'Proprio nominativo: sospetto',
         'Свой позывной: подозрение', 'Власний позивний: підозра', 'Indicativo propio: sospecha'),
        ('De eigen roepnaam komt precies zo via een vreemde weg binnen (poort, digi). De melding in het Security '
         'Center komt hoe dan ook altijd, zodra onder Beveiliging > Regels > Systeem de meldingen aan staan.',
         'Le propre indicatif arrive exactement ainsi par une voie étrangère (port, digi). L\'entrée dans le '
         'Security Center apparaît toujours de toute façon, dès que les avis sont activés sous '
         'Sécurité > Règles > Système.',
         'Vlastní značka přichází přesně takto cizí cestou (port, digi). Záznam v Security Center se objeví '
         'vždy nezávisle na tom, jakmile jsou v Zabezpečení > Pravidla > Systém zapnuta upozornění.',
         'Własny znak przychodzi dokładnie tak obcą drogą (port, digi). Wpis w Security Center pojawia się '
         'zawsze niezależnie od tego, gdy w Bezpieczeństwo > Reguły > System włączone są powiadomienia.',
         'O próprio indicativo chega exatamente assim por um caminho alheio (porta, digi). A entrada no '
         'Security Center aparece sempre, independentemente disso, assim que os avisos estiverem ativos em '
         'Segurança > Regras > Sistema.',
         'Il proprio nominativo arriva esattamente così da una via estranea (porta, digi). La voce nel '
         'Security Center compare comunque sempre, non appena gli avvisi sono attivi in '
         'Sicurezza > Regole > Sistema.',
         'Свой позывной приходит именно так по чужому пути (порт, digi). Запись в Security Center появляется '
         'всегда независимо от этого, как только в Безопасность > Правила > Система включены уведомления.',
         'Власний позивний надходить саме так чужим шляхом (порт, digi). Запис у Security Center з\'являється '
         'завжди незалежно від цього, щойно в Безпека > Правила > Система увімкнено сповіщення.',
         'El indicativo propio entra exactamente así por una vía ajena (puerto, digi). La entrada en el '
         'Security Center aparece siempre de todos modos, en cuanto los avisos están activos en '
         'Seguridad > Reglas > Sistema.'),
    ),
    'own_call_check': (
        ('Eigen roepnaam: controleren (SSID)', 'Propre indicatif : vérifier (SSID)', 'Vlastní značka: ověřit (SSID)',
         'Własny znak: sprawdzić (SSID)', 'Próprio indicativo: verificar (SSID)',
         'Proprio nominativo: verificare (SSID)', 'Свой позывной: проверить (SSID)',
         'Свій позивний: перевірити (SSID)', 'Indicativo propio: comprobar (SSID)'),
        ('De eigen basisroepnaam is te horen met een vreemde SSID. De melding in het Security Center komt hoe '
         'dan ook altijd, zodra onder Beveiliging > Regels > Systeem de meldingen aan staan.',
         'Le propre indicatif de base est entendu avec un SSID étranger. L\'entrée dans le Security Center '
         'apparaît toujours de toute façon, dès que les avis sont activés sous Sécurité > Règles > Système.',
         'Vlastní základní značka je slyšet s cizím SSID. Záznam v Security Center se objeví vždy nezávisle '
         'na tom, jakmile jsou v Zabezpečení > Pravidla > Systém zapnuta upozornění.',
         'Własny znak bazowy słychać z obcym SSID. Wpis w Security Center pojawia się zawsze niezależnie '
         'od tego, gdy w Bezpieczeństwo > Reguły > System włączone są powiadomienia.',
         'O próprio indicativo base é ouvido com um SSID alheio. A entrada no Security Center aparece sempre, '
         'independentemente disso, assim que os avisos estiverem ativos em Segurança > Regras > Sistema.',
         'Il proprio nominativo base si sente con un SSID estraneo. La voce nel Security Center compare '
         'comunque sempre, non appena gli avvisi sono attivi in Sicurezza > Regole > Sistema.',
         'Свой базовый позывной слышен с чужим SSID. Запись в Security Center появляется всегда независимо '
         'от этого, как только в Безопасность > Правила > Система включены уведомления.',
         'Власний базовий позивний чути з чужим SSID. Запис у Security Center з\'являється завжди незалежно '
         'від цього, щойно в Безпека > Правила > Система увімкнено сповіщення.',
         'El indicativo base propio se oye con un SSID ajeno. La entrada en el Security Center aparece '
         'siempre de todos modos, en cuanto los avisos están activos en Seguridad > Reglas > Sistema.'),
    ),
    # PRIO 109 (b, DEV-FileTransfer): upload waiting in the quarantine of the file area
    'ft_upload': (
        ('Upload wacht (bestandsgebied)', 'Dépôt en attente (zone de fichiers)', 'Upload čeká (oblast souborů)',
         'Upload czeka (obszar plików)', 'Upload à espera (área de ficheiros)', 'Upload in attesa (area file)',
         'Загрузка ждёт (файловая область)', 'Завантаження чекає (файли)',
         'Subida en espera (área de archivos)'),
        ('Een station heeft een bestand naar het bestandsgebied geüpload; het wacht in de quarantaine op '
         'vrijgave (FS RELEASE). Roepnaam en bestandsnaam alleen met details. Standaard aan.',
         'Une station a déposé un fichier dans la zone de fichiers ; il attend en quarantaine sa libération '
         '(FS RELEASE). Indicatif et nom de fichier seulement avec les détails. Activé par défaut.',
         'Stanice nahrála soubor do oblasti souborů; čeká v karanténě na uvolnění (FS RELEASE). Značka a '
         'název souboru jen s podrobnostmi. Ve výchozím stavu zapnuto.',
         'Stacja wysłała plik do obszaru plików; czeka w kwarantannie na zwolnienie (FS RELEASE). Znak i '
         'nazwa pliku tylko ze szczegółami. Domyślnie włączone.',
         'Uma estação enviou um ficheiro para a área de ficheiros; espera na quarentena pela libertação '
         '(FS RELEASE). Indicativo e nome do ficheiro só com detalhes. Ligado de fábrica.',
         'Una stazione ha caricato un file nell\'area file; attende in quarantena il rilascio (FS RELEASE). '
         'Nominativo e nome del file solo con i dettagli. Attivo di default.',
         'Станция загрузила файл в файловую область; он ждёт в карантине разрешения (FS RELEASE). Позывной '
         'и имя файла только с подробностями. По умолчанию включено.',
         'Станція завантажила файл у файлову область; він чекає в карантині на дозвіл (FS RELEASE). '
         'Позивний і назва файлу лише з подробицями. Типово увімкнено.',
         'Una estación subió un archivo al área de archivos; espera en la cuarentena su liberación '
         '(FS RELEASE). Indicativo y nombre del archivo solo con detalles. Activado de fábrica.'),
    ),
    # R72 PRIO 110 (DEV-FileTransfer): a user put a file into the PACSAT broadcast
    'pacsat_user': (
        ('PACSAT-uitzending geplaatst', 'Diffusion PACSAT ajoutée', 'Vysílání PACSAT vloženo',
         'Rozgłoszenie PACSAT dodane', 'Difusão PACSAT colocada', 'Diffusione PACSAT inserita',
         'Рассылка PACSAT поставлена', 'Розсилку PACSAT поставлено', 'Difusión PACSAT puesta'),
        ('Een gebruiker met het recht pacsat_tx heeft een bestand met FS PACSAT in de uitzending geplaatst; het '
         'gaat zonder voorafgaande controle de lucht in. Roepnaam en bestandsnaam alleen met details. Standaard aan.',
         'Un utilisateur ayant le droit pacsat_tx a mis un fichier en diffusion avec FS PACSAT ; il part sur les '
         'ondes sans contrôle préalable. Indicatif et nom de fichier seulement avec les détails. Activé par défaut.',
         'Uživatel s právem pacsat_tx vložil soubor do vysílání pomocí FS PACSAT; jde do éteru bez předchozí '
         'kontroly. Značka a název souboru jen s podrobnostmi. Ve výchozím stavu zapnuto.',
         'Użytkownik z prawem pacsat_tx dodał plik do rozgłoszenia przez FS PACSAT; idzie w eter bez wcześniejszej '
         'kontroli. Znak i nazwa pliku tylko ze szczegółami. Domyślnie włączone.',
         'Um utilizador com o direito pacsat_tx colocou um ficheiro na difusão com FS PACSAT; vai para o ar sem '
         'controlo prévio. Indicativo e nome do ficheiro só com detalhes. Ligado de fábrica.',
         'Un utente con il diritto pacsat_tx ha messo un file in diffusione con FS PACSAT; va in onda senza '
         'controllo preventivo. Nominativo e nome del file solo con i dettagli. Attivo di default.',
         'Пользователь с правом pacsat_tx поставил файл в рассылку через FS PACSAT; он уходит в эфир без '
         'предварительной проверки. Позывной и имя файла только с подробностями. По умолчанию включено.',
         'Користувач із правом pacsat_tx поставив файл у розсилку через FS PACSAT; він іде в ефір без '
         'попередньої перевірки. Позивний і назва файлу лише з подробицями. Типово увімкнено.',
         'Un usuario con el derecho pacsat_tx puso un archivo en la difusión con FS PACSAT; sale al aire sin '
         'control previo. Indicativo y nombre del archivo solo con detalles. Activado de fábrica.'),
    ),
    # PRIO 163 (DEV-BBS): a bulletin rubric no theme takes
    'bbs_theme': (
        (
         'Bulletinrubriek zonder thema', 'Rubrique de bulletin sans thème', 'Rubrika bulletinu bez tématu',
         'Dział biuletynu bez tematu', 'Rubrica de boletim sem tema', 'Rubrica bollettino senza tema',
         'Рубрика бюллетеня без темы', 'Рубрика бюлетеня без теми', 'Rúbrica de boletín sin tema'),
        (
         'Een bulletin kwam in een rubriek zonder bulletinthema; het komt in het standaardthema (BBS-'
         "instellingen > Thema's). Eén keer per rubriek; BID en box alleen met details. Standaard aan.",
         'Un bulletin est arrivé dans une rubrique sans thème ; il va dans le thème par défaut (réglages BBS >'
         ' Thèmes). Une fois par rubrique ; BID et BBS seulement avec les détails. Activé par défaut.',
         'Bulletin přišel v rubrice bez tématu; jde do výchozího tématu (nastavení BBS > Témata). Jednou za '
         'rubriku; BID a BBS jen s podrobnostmi. Ve výchozím stavu zapnuto.',
         'Biuletyn przyszedł w dziale bez tematu; trafia do tematu domyślnego (ustawienia BBS > Tematy). Raz '
         'na dział; BID i BBS tylko ze szczegółami. Domyślnie włączone.',
         'Chegou um boletim numa rubrica sem tema; vai para o tema padrão (definições BBS > Temas). Uma vez '
         'por rubrica; BID e BBS só com detalhes. Ativado de fábrica.',
         'È arrivato un bollettino in una rubrica senza tema; va nel tema predefinito (impostazioni BBS > '
         'Temi). Una volta per rubrica; BID e BBS solo con i dettagli. Attivo di fabbrica.',
         'Пришёл бюллетень в рубрике без темы; он попадает в тему по умолчанию (настройки BBS > Темы). Один '
         'раз на рубрику; BID и BBS только в деталях. Включено по умолчанию.',
         'Надійшов бюлетень у рубриці без теми; він потрапляє до теми за замовчуванням (налаштування BBS > '
         'Теми). Один раз на рубрику; BID і BBS лише в деталях. Увімкнено типово.',
         'Llegó un boletín en una rúbrica sin tema; va al tema predeterminado (ajustes BBS > Temas). Una vez '
         'por rúbrica; BID y BBS solo con detalles. Activado de fábrica.'),
    ),
    # B7 (LUECKEN_AUDIT_GESAMT): new held mails, at most once in 'held_every_min' (default 60 min)
    'bbs_held': (
        ('Vastgehouden mails', 'Mails retenus', 'Zadržené zprávy', 'Wstrzymane wiadomości', 'Mensagens retidas',
         'Messaggi trattenuti', 'Задержанные письма', 'Затримані листи', 'Correos retenidos'),
        ('Nieuwe vastgehouden mails wachten op vrijgave (BOX LH, GUI-tab Hold); hoogstens één keer per ingestelde '
         'tijd (standaard 60 min), met het aantal. Standaard uit.',
         'De nouveaux mails retenus attendent la libération (BOX LH, onglet Hold) ; au plus une fois par durée réglée '
         '(60 min par défaut), avec le nombre. Désactivé par défaut.',
         'Nové zadržené zprávy čekají na uvolnění (BOX LH, karta Hold); nejvýše jednou za nastavenou dobu '
         '(výchozí 60 min), s počtem. Ve výchozím stavu vypnuto.',
         'Nowe wstrzymane wiadomości czekają na zwolnienie (BOX LH, karta Hold); najwyżej raz na ustawiony czas '
         '(domyślnie 60 min), z liczbą. Domyślnie wyłączone.',
         'Novas mensagens retidas aguardam a libertação (BOX LH, separador Hold); no máximo uma vez por tempo '
         'definido (60 min de fábrica), com o número. Desativado de fábrica.',
         'Nuovi messaggi trattenuti attendono lo sblocco (BOX LH, scheda Hold); al massimo una volta per il tempo '
         'impostato (60 min di fabbrica), con il numero. Disattivato di fabbrica.',
         'Новые задержанные письма ждут освобождения (BOX LH, вкладка Hold); не чаще раза за заданное время (по '
         'умолчанию 60 мин), с числом. '
         'По умолчанию выключено.',
         'Нові затримані листи чекають на звільнення (BOX LH, вкладка Hold); не частіше разу за заданий час '
         '(типово 60 хв), з кількістю. Типово вимкнено.',
         'Nuevos correos retenidos esperan la liberación (BOX LH, pestaña Hold); como mucho una vez por el tiempo '
         'ajustado (60 min de fábrica), con el número. Desactivado de fábrica.'),
    ),
    # L18 (STATISTIK>CONFIG-18) and L2 (DEV-Core, key 'db_lost')
    'database': (
        ('Database', 'Base de données', 'Databáze', 'Baza danych', 'Base de dados', 'Database',
         'База данных', 'База даних', 'Base de datos'),
        ('De database ontbreekt, draait alleen als vervanging of is uitgevallen; geschiedenis en statistiek gaan '
         'dan verloren. Standaard aan.',
         'La base de données manque, ne fonctionne qu\'en remplacement ou est tombée en panne ; l\'historique et '
         'les statistiques sont alors perdus. Activé par défaut.',
         'Databáze chybí, běží jen jako náhrada nebo vypadla; historie a statistika se pak ztrácejí. Ve '
         'výchozím stavu zapnuto.',
         'Brak bazy danych, działa tylko zastępczo lub uległa awarii; historia i statystyki są wtedy tracone. '
         'Domyślnie włączone.',
         'A base de dados falta, funciona só como substituta ou falhou; o histórico e as estatísticas perdem-se '
         'então. Ligado de fábrica.',
         'Il database manca, funziona solo come ripiego o è caduto; cronologia e statistiche vanno allora perse. '
         'Attivo di fabbrica.',
         'База данных отсутствует, работает только как замена или вышла из строя; история и статистика тогда '
         'теряются. По умолчанию включено.',
         'База даних відсутня, працює лише як заміна або вийшла з ладу; історія та статистика тоді втрачаються. '
         'Типово увімкнено.',
         'Falta la base de datos, solo funciona como sustituta o ha fallado; el historial y las estadísticas se '
         'pierden entonces. Activado de fábrica.'),
    ),
}


# PRIO 129 e: settings fields (label, help, choice texts), index 0..8 = language 2..10 as above; no entry -> EN
FIELD_TR = {
    'notify.status_report.interval': {
        'label': ('Interval', 'Intervalle', 'Interval', 'Interwał', 'Intervalo', 'Intervallo', 'Интервал',
                  'Інтервал', 'Intervalo'),
        'help': (
            'Maandelijks (standaard): op de 1e vanaf 03:00 voor de vorige maand. Wekelijks: maandag vanaf 03:00 voor '
            'de vorige week (ISO-week, maandag tot zondag), tabellen in de tekst ingekort tot de eerste 5 regels.',
            'Mensuel (par défaut) : le 1er à partir de 03:00 pour le mois précédent. Hebdomadaire : le lundi à partir '
            'de 03:00 pour la semaine précédente (semaine ISO, lundi à dimanche), tableaux du texte réduits aux 5 '
            'premières lignes.',
            'Měsíčně (výchozí): 1. dne od 03:00 za předchozí měsíc. Týdně: v pondělí od 03:00 za předchozí týden '
            '(týden ISO, pondělí až neděle), tabulky v textu zkráceny na prvních 5 řádků.',
            'Co miesiąc (domyślnie): 1. dnia od 03:00 za poprzedni miesiąc. Co tydzień: w poniedziałek od 03:00 za '
            'poprzedni tydzień (tydzień ISO, poniedziałek–niedziela), tabele w tekście skrócone do 5 pierwszych '
            'wierszy.',
            'Mensal (predefinido): no dia 1 a partir das 03:00 para o mês anterior. Semanal: à segunda-feira a partir '
            'das 03:00 para a semana anterior (semana ISO, segunda a domingo), tabelas do texto reduzidas às 5 '
            'primeiras linhas.',
            'Mensile (predefinito): il 1° dalle 03:00 per il mese precedente. Settimanale: il lunedì dalle 03:00 per '
            'la settimana precedente (settimana ISO, da lunedì a domenica), tabelle del testo ridotte alle prime 5 '
            'righe.',
            'Ежемесячно (по умолчанию): 1-го числа с 03:00 за прошлый месяц. Еженедельно: в понедельник с 03:00 за '
            'прошлую неделю (неделя ISO, с понедельника по воскресенье), таблицы в тексте сокращены до первых 5 '
            'строк.',
            'Щомісяця (типово): 1-го числа з 03:00 за минулий місяць. Щотижня: у понеділок з 03:00 за минулий '
            'тиждень (тиждень ISO, з понеділка по неділю), таблиці в тексті скорочено до перших 5 рядків.',
            'Mensual (predeterminado): el día 1 desde las 03:00 para el mes anterior. Semanal: el lunes desde las '
            '03:00 para la semana anterior (semana ISO, de lunes a domingo), tablas del texto reducidas a las 5 '
            'primeras filas.'),
        'choices': {
            'monthly': ('maandelijks', 'mensuel', 'měsíčně', 'co miesiąc', 'mensal', 'mensile', 'ежемесячно',
                        'щомісяця', 'mensual'),
            'weekly': ('wekelijks', 'hebdomadaire', 'týdně', 'co tydzień', 'semanal', 'settimanale', 'еженедельно',
                       'щотижня', 'semanal'),
        },
    },
}

# Lücken-Audit R78 B8 (DEV-Scheduler): the Telegram fields (who gets messages and may ask /status) and the target
# switches; the shared details help
_DETAILS_HELP_TR = (
    'Met details gaan vreemde roepnamen en teksten (bijv. het bericht van de sysop-bel) naar het doel. Telegram ziet '
    'elk botbericht (geen end-to-end-versleuteling). IP-adressen gaan nooit als platte tekst naar buiten.',
    'Avec les détails, les indicatifs et textes d’autres stations (p. ex. le message de la cloche sysop) vont à la '
    'cible. Telegram voit chaque message du bot (pas de chiffrement de bout en bout). Les adresses IP ne sortent '
    'jamais en clair.',
    'S podrobnostmi jdou k cíli cizí volací znaky a texty (např. zpráva zvonku sysopa). Telegram vidí každou zprávu '
    'bota (žádné koncové šifrování). IP adresy nikdy neodcházejí jako čitelný text.',
    'Ze szczegółami do celu trafiają obce znaki wywoławcze i teksty (np. wiadomość dzwonka sysopa). Telegram widzi '
    'każdą wiadomość bota (brak szyfrowania end-to-end). Adresy IP nigdy nie wychodzą jawnym tekstem.',
    'Com detalhes, indicativos e textos de terceiros (p. ex. a mensagem da campainha do sysop) vão para o destino. '
    'O Telegram vê todas as mensagens do bot (sem cifra ponta a ponta). Os endereços IP nunca saem em texto simples.',
    'Con i dettagli, nominativi e testi di terzi (ad es. il messaggio del campanello sysop) vanno alla destinazione. '
    'Telegram vede ogni messaggio del bot (nessuna cifratura end-to-end). Gli indirizzi IP non escono mai in chiaro.',
    'С подробностями чужие позывные и тексты (например, сообщение звонка сисопа) уходят к цели. Telegram видит '
    'каждое сообщение бота (нет сквозного шифрования). IP-адреса никогда не уходят открытым текстом.',
    'З подробицями чужі позивні й тексти (наприклад, повідомлення дзвінка сисопа) йдуть до цілі. Telegram бачить '
    'кожне повідомлення бота (немає наскрізного шифрування). IP-адреси ніколи не йдуть відкритим текстом.',
    'Con detalles, indicativos y textos ajenos (p. ej. el mensaje de la campana del sysop) van al destino. Telegram '
    've todos los mensajes del bot (sin cifrado de extremo a extremo). Las direcciones IP nunca salen en texto '
    'plano.',
)
FIELD_TR.update({
    'notify.targets.*.chat_ids': {
        'label': ('Chat-ID’s', 'ID de chat', 'ID chatů', 'ID czatów', 'IDs de chat', 'ID chat', 'ID чатов',
                  'ID чатів', 'IDs de chat'),
        'help': (
            'Chats die meldingen krijgen en /status mogen vragen, gescheiden door komma’s. Groepen zijn negatief. '
            'Persoonlijke kenmerken: een config-import houdt de lokale.',
            'Chats qui reçoivent les messages et peuvent demander /status, séparés par des virgules. Les groupes '
            'sont négatifs. Identifiants personnels : un import de configuration garde ceux de cette station.',
            'Chaty, které dostávají zprávy a smějí se ptát /status, oddělené čárkami. Skupiny jsou záporné. '
            'Osobní identifikátory: import konfigurace ponechá místní.',
            'Czaty, które dostają wiadomości i mogą pytać /status, oddzielone przecinkami. Grupy są ujemne. '
            'Identyfikatory osobiste: import konfiguracji zachowuje lokalne.',
            'Chats que recebem as mensagens e podem pedir /status, separados por vírgulas. Os grupos são '
            'negativos. Identificadores pessoais: uma importação de configuração mantém os locais.',
            'Chat che ricevono i messaggi e possono chiedere /status, separati da virgole. I gruppi sono negativi. '
            'Identificativi personali: un’importazione della configurazione mantiene quelli locali.',
            'Чаты, которые получают сообщения и могут спрашивать /status, через запятую. Группы отрицательные. '
            'Личные идентификаторы: импорт конфигурации оставляет локальные.',
            'Чати, які отримують повідомлення й можуть питати /status, через кому. Групи від’ємні. '
            'Особисті ідентифікатори: імпорт конфігурації залишає локальні.',
            'Chats que reciben los mensajes y pueden pedir /status, separados por comas. Los grupos son negativos. '
            'Identificadores personales: una importación de configuración conserva los locales.'),
    },
    'notify.targets.*.commands': {
        'label': ('/status beantwoorden', 'Répondre à /status', 'Odpovídat na /status', 'Odpowiadać na /status',
                  'Responder a /status', 'Rispondere a /status', 'Отвечать на /status', 'Відповідати на /status',
                  'Responder a /status'),
        'help': (
            'De bot beantwoordt /status van de toegestane chats met een kort rapport.',
            'Le bot répond à /status des chats autorisés par un court rapport.',
            'Bot odpovídá na /status povolených chatů krátkou zprávou.',
            'Bot odpowiada na /status dozwolonych czatów krótkim raportem.',
            'O bot responde a /status dos chats permitidos com um relatório curto.',
            'Il bot risponde a /status delle chat consentite con un breve rapporto.',
            'Бот отвечает на /status разрешённых чатов кратким отчётом.',
            'Бот відповідає на /status дозволених чатів коротким звітом.',
            'El bot responde a /status de los chats permitidos con un informe breve.'),
    },
    'notify.targets.*.token': {
        'label': ('Bot-token', 'Jeton du bot', 'Token bota', 'Token bota', 'Token do bot', 'Token del bot',
                  'Токен бота', 'Токен бота', 'Token del bot'),
        'help': (
            'Token van de eigen bot (van @BotFather). Wordt nooit getoond en alleen met „geheimen” geëxporteerd.',
            'Jeton de votre propre bot (de @BotFather). Jamais affiché, exporté seulement avec « secrets ».',
            'Token vlastního bota (od @BotFather). Nikdy se nezobrazuje, exportuje se jen s „tajemstvími“.',
            'Token własnego bota (od @BotFather). Nigdy nie jest pokazywany, eksportowany tylko z „sekretami”.',
            'Token do próprio bot (do @BotFather). Nunca é mostrado, só é exportado com «segredos».',
            'Token del proprio bot (da @BotFather). Mai mostrato, esportato solo con «segreti».',
            'Токен собственного бота (от @BotFather). Никогда не показывается, экспортируется только с «секретами».',
            'Токен власного бота (від @BotFather). Ніколи не показується, експортується лише з «секретами».',
            'Token del bot propio (de @BotFather). Nunca se muestra, solo se exporta con «secretos».'),
    },
    'notify.targets.*.enabled': {
        'label': ('Doel ingeschakeld', 'Cible activée', 'Cíl zapnut', 'Cel włączony', 'Destino ligado',
                  'Destinazione attiva', 'Цель включена', 'Ціль увімкнена', 'Destino activado'),
    },
    'notify.targets.*.details': {
        'label': ('Details', 'Détails', 'Podrobnosti', 'Szczegóły', 'Detalhes', 'Dettagli', 'Подробности',
                  'Подробиці', 'Detalles'),
        'help': _DETAILS_HELP_TR,
    },
    'notify.details': {
        'label': ('Details (standaard voor nieuwe doelen)', 'Détails (défaut des nouvelles cibles)',
                  'Podrobnosti (výchozí pro nové cíle)', 'Szczegóły (domyślnie dla nowych celów)',
                  'Detalhes (predefinição para novos destinos)', 'Dettagli (predefinito per nuove destinazioni)',
                  'Подробности (по умолчанию для новых целей)', 'Подробиці (типово для нових цілей)',
                  'Detalles (predeterminado para destinos nuevos)'),
        'help': _DETAILS_HELP_TR,
    },
    'notify.enabled': {
        'label': ('Meldingen ingeschakeld', 'Notifications activées', 'Oznámení zapnuta', 'Powiadomienia włączone',
                  'Notificações ligadas', 'Notifiche attive', 'Уведомления включены', 'Сповіщення увімкнено',
                  'Notificaciones activadas'),
        'help': ('Hoofdschakelaar voor alle doelen. Standaard uit.',
                 'Interrupteur principal de toutes les cibles. Désactivé par défaut.',
                 'Hlavní vypínač pro všechny cíle. Ve výchozím stavu vypnuto.',
                 'Główny wyłącznik wszystkich celów. Domyślnie wyłączony.',
                 'Interruptor principal de todos os destinos. Desligado de fábrica.',
                 'Interruttore generale per tutte le destinazioni. Spento di fabbrica.',
                 'Главный выключатель всех целей. По умолчанию выключен.',
                 'Головний вимикач усіх цілей. Типово вимкнено.',
                 'Interruptor principal de todos los destinos. Desactivado de fábrica.'),
    },
    'notify.held_every_min': {     # B7 (KOORDINATION): the gap between two held-mail notices
        'label': ('Herinneren elke', 'Rappeler toutes les', 'Připomenout každých', 'Przypominać co',
                  'Lembrar a cada', 'Ricordare ogni', 'Напоминать каждые', 'Нагадувати кожні', 'Recordar cada'),
        'help': ('Vastgehouden mails: hoogstens één melding in deze tijd; nieuwe mails daarbinnen komen in de '
                 'volgende. 5-1440 min, standaard 60.',
                 'Mails retenus : au plus une notification dans ce délai ; les nouveaux mails entre-temps viennent '
                 'dans la suivante. 5-1440 min, 60 par défaut.',
                 'Zadržené zprávy: nejvýše jedno oznámení za tuto dobu; nové zprávy mezitím přijdou v dalším. '
                 '5-1440 min, výchozí 60.',
                 'Wstrzymane wiadomości: najwyżej jedno powiadomienie w tym czasie; nowe w międzyczasie przyjdą w '
                 'następnym. 5-1440 min, domyślnie 60.',
                 'Mensagens retidas: no máximo uma notificação neste tempo; as novas entretanto vêm na seguinte. '
                 '5-1440 min, 60 de fábrica.',
                 'Messaggi trattenuti: al massimo una notifica in questo tempo; i nuovi nel frattempo arrivano nella '
                 'successiva. 5-1440 min, 60 di fabbrica.',
                 'Задержанные письма: не больше одного уведомления за это время; новые за это время придут в '
                 'следующем. 5-1440 мин, по умолчанию 60.',
                 'Затримані листи: не більше одного сповіщення за цей час; нові за цей час прийдуть у наступному. '
                 '5-1440 хв, типово 60.',
                 'Correos retenidos: como mucho un aviso en este tiempo; los nuevos entretanto llegan en el '
                 'siguiente. 5-1440 min, 60 de fábrica.'),
    },
    'notify.window_s': {
        'label': ('Gelijke meldingen samenvatten', 'Regrouper les messages identiques', 'Slučovat stejné zprávy',
                  'Łączyć jednakowe wiadomości', 'Agrupar mensagens iguais', 'Raggruppare messaggi uguali',
                  'Объединять одинаковые сообщения', 'Об’єднувати однакові повідомлення',
                  'Agrupar mensajes iguales'),
        'help': ('Gelijke meldingen binnen deze tijd worden één melding met een aantal.',
                 'Les messages identiques dans ce délai deviennent un seul message avec un nombre.',
                 'Stejné zprávy v této době se spojí do jedné zprávy s počtem.',
                 'Jednakowe wiadomości w tym czasie stają się jedną wiadomością z liczbą.',
                 'Mensagens iguais dentro deste tempo tornam-se uma mensagem com contagem.',
                 'Messaggi uguali entro questo tempo diventano un unico messaggio con il numero.',
                 'Одинаковые сообщения за это время становятся одним сообщением с числом.',
                 'Однакові повідомлення за цей час стають одним повідомленням з кількістю.',
                 'Los mensajes iguales dentro de este tiempo se convierten en uno con un recuento.'),
    },
})
