"""
DEV-BBS texts, merged into cfg/string_tab.STR_TABLE.

Prefix: bbs_fwd_sd_ (J3, forward stop shown in the status splash at reinit/exit).
Order like STR_TABLE: DE, EN, NL, FR, CZ, PL, PT, IT, RU, UA, ESP (index 10).
DE/EN written by hand; a key missing in _TR_BBS falls back to English.
"""

_DE_EN = {
    'bbs_fwd_sd_msg': ('BBS-Forward {}: Nachricht wird abgeschlossen',
                       'BBS forward {}: finishing message'),
    'bbs_fwd_sd_wait': ('BBS-Forward {}: wird beendet',
                        'BBS forward {}: closing'),
    # BBS login (PLAN_BBS_LOGIN), CLI texts: short, max. 73 characters
    'bbs_login_failed': ('\r # Login fehlgeschlagen.\r',
                         '\r # Login failed.\r'),
    'bbs_login_wait': ('\r # Zu viele Fehlversuche, Login erst in {} s wieder.\r',
                       '\r # Too many failed logins, try again in {} s.\r'),
    'bbs_login_locked': ('\r # Login gesperrt, bitte später wieder versuchen.\r',
                         '\r # Login locked, please try again later.\r'),
    'bbs_login_error': ('\r # Login gerade nicht möglich, bitte später wieder versuchen.\r',
                        '\r # Login not possible right now, please try again later.\r'),
    # UserDB editor, tab passwords (GUI)
    'userdb_sys_pw_type': ('Verfahren:', 'Procedure:'),
    'userdb_bbs_pw_type': ('BBS-Login hier:', 'BBS login here:'),
    'userdb_bbs_pw': ('BBS-Passwort:', 'BBS password:'),
    'cmd_alter': ('Eigenes BBS-Login-Passwort (A PW, A LO)', 'Own BBS login password (A PW, A LO)'),
    'userdb_bbs_pw_short': ('BAYCOM braucht ein Passwort mit mind. 5 Zeichen ohne Leerzeichen.',
                            'BAYCOM needs a password of at least 5 characters without blanks.'),
    'userdb_bbs_pw_cut': ('Passwort auf {} Zeichen gekürzt.', 'Password cut to {} characters.'),
    'bbs_alter_pw_first_way': ('\r # Erstes Passwort nur über Telnet mit Passwort oder durch den Sysop.\r',
                               '\r # First password only over Telnet with password or by the sysop.\r'),
    'bbs_alter_pw_locked': ('\r # Passwort ändern nur nach dem BBS-Login oder über Telnet mit Passwort.\r',
                            '\r # Change the password only after the BBS login or over Telnet with password.\r'),
    'bbs_alter_lo_choose': ('\r # A LO MD5 (empfohlen), A LO BAYCOM oder A LO OFF\r',
                            '\r # A LO MD5 (recommended), A LO BAYCOM or A LO OFF\r'),
    'bbs_alter_baycom_weak': (' # BAYCOM schützt nur gegen Ausprobieren, nicht gegen Mithören.\r'
                              ' # MD5 bevorzugen.\r',
                              ' # BAYCOM only stops guessing, not listening on the air.\r # Prefer MD5.\r'),
    'bbs_alter_pw_set': ('gesetzt', 'set'),
    'bbs_alter_pw_none': ('keins', 'none'),
    'bbs_alter_pw_deleted': ('\r # Passwort gelöscht, Login ohne Passwort.\r',
                             '\r # Password deleted, login without password.\r'),
    'bbs_alter_pw_stored': ('\r # Passwort gespeichert ({} Zeichen).\r',
                            '\r # Password stored ({} characters).\r'),
    'bbs_alter_pw_too_long': ('\r # Passwort zu lang (max. {} Zeichen). Nichts geändert.\r',
                              '\r # Password too long (max. {} characters). Nothing changed.\r'),
    'bbs_alter_lo_hint': (' # Einschalten mit A LO BAYCOM oder A LO MD5\r',
                          ' # Switch on with A LO BAYCOM or A LO MD5\r'),
    'bbs_alter_pw_radio': (' # Achtung: Über Funk konnte jeder das Passwort mitlesen.\r',
                           ' # Note: over radio everybody could read the password.\r'),
    'bbs_alter_pw_first': ('\r # Zuerst ein Passwort setzen: A PW <Passwort>\r',
                           '\r # Set a password first: A PW <password>\r'),
    # BBS forward settings (GUI): S&F password (OpenBCM SFPWTYPE), forward over NET/ROM L4
    'bbs_fwd_sf_pw': ('S&F-Passwort:', 'S&F password:'),
    'bbs_fwd_sf_pw_hint': ('Passwort = BBS-Passwort des Partners in der UserDB',
                           "Password = the partner's BBS password in the UserDB"),
    'bbs_fwd_in_l4': ('Forward auch über NET/ROM-L4 annehmen', 'Accept the forward over NET/ROM L4 too'),
    # review R19d SOLL 2: neither way proves the partner's call
    'bbs_fwd_way_hint': ('AXIP-Adresse und NET/ROM-L4 sind kein Nachweis (UDP-Absender fälschbar): '
                         'nur nach Absprache, besser mit S&F-Passwort',
                         'AXIP address and NET/ROM L4 prove nothing (UDP sender can be faked): '
                         'only by arrangement, better with an S&F password'),
    'bbs_fwd_mode': ('Forward-Verfahren:', 'Forward protocol:'),
    'bbs_fwd_mode_hint': ('AUTO: FBB, wenn die SID des Partners F hat, sonst W0RLI/MBL (eine Mail je Vorgang)',
                          "AUTO: FBB if the partner's SID has F, else W0RLI/MBL (one mail at a time)"),
    # BOX command WEBCODE (BBS-Web W2, DEV-Web): own texts only where no web module answers
    'cmd_webcode': ('Web-Anmeldung bestätigen (WEBCODE <Code>)', 'Confirm the web registration (WEBCODE <code>)'),
    'bbs_webcode_off': ('\r # Web-Anmeldung per Funk ist abgeschaltet.\r',
                        '\r # Web registration by radio is switched off.\r'),
    'bbs_webcode_way': ('\r # WEBCODE nur über Funk oder Telnet mit Passwort.\r',
                        '\r # WEBCODE only over radio or Telnet with password.\r'),
    'bbs_alter_pw_short': ('\r # Für BAYCOM mind. 5 Zeichen ohne Leerzeichen nötig.\r',
                           '\r # BAYCOM needs at least 5 characters without blanks.\r'),
    # MAIL beacon (PRIO 9): BBS settings tab and partner switch
    'mail_beacon_settings': ('MAIL-Bake', 'MAIL beacon'),
    'bbs_mb_on': ('MAIL-Bake auf diesem Port senden', 'Send the MAIL beacon on this port'),
    'bbs_mb_empty': ('Auch ohne neue Mail senden ($Q = None)', 'Send also without new mail ($Q = None)'),
    'bbs_mb_text': ('Bakentext im Format FBB BEACONx.SYS (%Minuten, ! Ziel v Digi, $Q = Rufzeichen):',
                    'Beacon text in the FBB BEACONx.SYS format (%minutes, ! dest v digi, $Q = calls):'),
    'bbs_mb_hint': ('Die Bake nennt Rufzeichen mit ungelesener PN öffentlich auf Funk. Mindestintervall 10 min.',
                    'The beacon names calls with unread private mail on air. Interval at least 10 min.'),
    'bbs_mb_calls': ('Höchstens Rufzeichen je Bake:', 'Max. calls per beacon:'),
    'bbs_mb_days': ('Nur PN jünger als (Tage):', 'Only mail younger than (days):'),
    'bbs_mb_default': ('FBB-Vorlage', 'FBB template'),
    'bbs_mb_rx': ('Fremde MAIL-Baken auswerten (Hinweis bei eigenem Rufzeichen)',
                  'Evaluate MAIL beacons of other boxes (note for own calls)'),
    'bbs_mb_rx_known': ('Nur von Forward-Partnern und diesen Stationen:', 'Only from forward partners and these stations:'),
    'bbs_mb_delay': ('Forward nach Partner-Bake, Zufallsversatz min/max (s):',
                     'Forward after a partner beacon, random delay min/max (s):'),
    'bbs_fwd_on_beacon': ('Forward starten, wenn die MAIL-Bake dieses Partners uns nennt',
                          "Start the forward when this partner's MAIL beacon lists us"),
    # Main menu PMS/BBS: start the forward now (R34, before 'AutoFWD starten', same action bbs_auto_fwd)
    'bbs_fwd_now': ('Forward jetzt starten …', 'Start forward now …'),
    # passive forward (PRIO 57)
    'passive_fwd_settings': ('Passiver Forward', 'Passive forward'),
    'bbs_pf_hint': ('Die BBS hört FBB-Forward zwischen zwei eingetragenen Stationen mit und übernimmt '
                    'vollständige Mails für sich. Sie sendet dabei nie. Der reguläre Forward lehnt solche '
                    'Mails später mit "-" ab, nur der Mailtext wird gespart.',
                    'The BBS listens to the FBB forward between two listed stations and takes complete '
                    'mails for itself. It never sends. The regular forward later refuses those mails '
                    'with "-", only the mail text is saved.'),
    'bbs_pf_on': ('Passiven Forward mithören (nur KISS-Ports)', 'Listen to passive forward (KISS ports only)'),
    'bbs_pf_calls': ('Stationen (beide Enden müssen eingetragen sein):',
                     'Stations (both ends must be listed):'),
    'bbs_pf_suggest': ('Forward-Partner übernehmen', 'Add forward partners'),
    'bbs_pf_hold': ('Mitgehörte private Mails halten (Freigabe durch den Sysop)',
                    'Hold private mail taken by listening (released by the sysop)'),
    'bbs_pf_stats': ('Seit dem Start übernommen: {}  verworfen: {}', 'Taken since start: {}  dropped: {}'),
    'bbs_fwd_now_title': ('Forward jetzt starten', 'Start forward now'),
    'bbs_fwd_now_all': ('Alle Partner-BBS', 'All partner BBS'),
    'bbs_fwd_now_pick': ('Oder einzelne Partner wählen:', 'Or pick single partners:'),
    'bbs_fwd_now_none': ('Keine Partner-BBS eingerichtet.', 'No partner BBS configured.'),
    'bbs_fwd_now_start': ('Starten', 'Start'),
    'bbs_fwd_now_cancel': ('Abbrechen', 'Cancel'),
}

_TR_BBS = {
    # NL, FR, CZ, PL, PT, IT, RU, UA, ESP (DEV-GUI R34, AI translated)
    'bbs_fwd_now': ('Forward nu starten …', 'Lancer le forward maintenant …', 'Spustit forward nyní …',
                    'Uruchom forward teraz …', 'Iniciar forward agora …', 'Avvia forward ora …',
                    'Запустить forward сейчас …', 'Запустити forward зараз …', 'Iniciar forward ahora …'),
    'bbs_fwd_now_title': ('Forward nu starten', 'Lancer le forward maintenant', 'Spustit forward nyní',
                          'Uruchom forward teraz', 'Iniciar forward agora', 'Avvia forward ora',
                          'Запустить forward сейчас', 'Запустити forward зараз', 'Iniciar forward ahora'),
    'bbs_fwd_now_all': ('Alle partner-BBS', 'Toutes les BBS partenaires', 'Všechny partnerské BBS',
                        'Wszystkie partnerskie BBS', 'Todas as BBS parceiras', 'Tutte le BBS partner',
                        'Все партнёрские BBS', 'Усі партнерські BBS', 'Todas las BBS asociadas'),
    'bbs_fwd_now_pick': ('Of kies afzonderlijke partners:', 'Ou choisir des partenaires :',
                         'Nebo vyberte jednotlivé partnery:', 'Lub wybierz pojedynczych partnerów:',
                         'Ou escolher parceiros individuais:', 'Oppure scegli singoli partner:',
                         'Или выберите отдельных партнёров:', 'Або виберіть окремих партнерів:',
                         'O elija socios concretos:'),
    'bbs_fwd_now_none': ('Geen partner-BBS ingesteld.', 'Aucune BBS partenaire configurée.',
                         'Není nastavena žádná partnerská BBS.', 'Brak skonfigurowanych partnerskich BBS.',
                         'Nenhuma BBS parceira configurada.', 'Nessuna BBS partner configurata.',
                         'Партнёрские BBS не настроены.', 'Партнерські BBS не налаштовано.',
                         'No hay BBS asociadas configuradas.'),
    'bbs_fwd_now_start': ('Starten', 'Lancer', 'Spustit', 'Uruchom', 'Iniciar', 'Avvia', 'Запустить',
                          'Запустити', 'Iniciar'),
    'bbs_fwd_now_cancel': ('Annuleren', 'Annuler', 'Zrušit', 'Anuluj', 'Cancelar', 'Annulla', 'Отмена',
                           'Скасувати', 'Cancelar'),
}


def _build() -> dict:
    table = {}
    for key, (de, en) in _DE_EN.items():
        table[key] = (de, en) + tuple(_TR_BBS.get(key, (en,) * 9))
    return table


STR_TABLE_BBS = _build()
