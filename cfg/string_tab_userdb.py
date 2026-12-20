"""
DEV-UserDB texts, merged into cfg/string_tab.STR_TABLE.

Rights level editor (R1: U17 'guest' protected, U18 affected entries on rename/delete).
Order like STR_TABLE: DE, EN, NL, FR, CZ, PL, PT, IT, RU, UA, ESP (index 10).
"""

STR_TABLE_USERDB = {
    'error_level_guest_protected': (
        "Das Level 'guest' kann nicht gelöscht oder umbenannt werden (Rückfall für alle Rechteprüfungen).",
        "The level 'guest' cannot be deleted or renamed (fallback of all rights checks).",
        "Het niveau 'guest' kan niet worden verwijderd of hernoemd (terugval voor alle rechtencontroles).",
        "Le niveau 'guest' ne peut pas être supprimé ni renommé (repli de tous les contrôles de droits).",
        "Úroveň 'guest' nelze smazat ani přejmenovat (záloha pro všechny kontroly práv).",
        "Poziomu 'guest' nie można usunąć ani zmienić jego nazwy (rezerwa dla wszystkich kontroli praw).",
        "O nível 'guest' não pode ser excluído nem renomeado (alternativa de todas as verificações de direitos).",
        "Il livello 'guest' non può essere eliminato né rinominato (ripiego di tutti i controlli dei diritti).",
        "Уровень 'guest' нельзя удалить или переименовать (запасной для всех проверок прав).",
        "Рівень 'guest' не можна видалити чи перейменувати (запасний для всіх перевірок прав).",
        "El nivel 'guest' no se puede eliminar ni renombrar (respaldo de todas las comprobaciones de derechos).",
    ),
    'error_level_minimal_protected': (
        "Das Level 'minimal' kann nicht gelöscht oder umbenannt werden (eingeschränkte Stationen, N54).",
        "The level 'minimal' cannot be deleted or renamed (restricted stations, N54).",
        "Het niveau 'minimal' kan niet worden verwijderd of hernoemd (beperkte stations, N54).",
        "Le niveau 'minimal' ne peut pas être supprimé ni renommé (stations restreintes, N54).",
        "Úroveň 'minimal' nelze smazat ani přejmenovat (omezené stanice, N54).",
        "Poziomu 'minimal' nie można usunąć ani zmienić jego nazwy (stacje ograniczone, N54).",
        "O nível 'minimal' não pode ser excluído nem renomeado (estações restritas, N54).",
        "Il livello 'minimal' non può essere eliminato né rinominato (stazioni limitate, N54).",
        "Уровень 'minimal' нельзя удалить или переименовать (ограниченные станции, N54).",
        "Рівень 'minimal' не можна видалити чи перейменувати (обмежені станції, N54).",
        "El nivel 'minimal' no se puede eliminar ni renombrar (estaciones restringidas, N54).",
    ),
    'error_level_telnet_guest_protected': (
        "Das Level 'telnet_guest' kann nicht gelöscht oder umbenannt werden (anonyme Telnet-Gäste).",
        "The level 'telnet_guest' cannot be deleted or renamed (anonymous telnet guests).",
        "Het niveau 'telnet_guest' kan niet worden verwijderd of hernoemd (anonieme telnet-gasten).",
        "Le niveau 'telnet_guest' ne peut pas être supprimé ni renommé (invités telnet anonymes).",
        "Úroveň 'telnet_guest' nelze smazat ani přejmenovat (anonymní hosté telnetu).",
        "Poziomu 'telnet_guest' nie można usunąć ani zmienić jego nazwy (anonimowi goście telnetu).",
        "O nível 'telnet_guest' não pode ser excluído nem renomeado (convidados telnet anónimos).",
        "Il livello 'telnet_guest' non può essere eliminato né rinominato (ospiti telnet anonimi).",
        "Уровень 'telnet_guest' нельзя удалить или переименовать (анонимные гости telnet).",
        "Рівень 'telnet_guest' не можна видалити чи перейменувати (анонімні гості telnet).",
        "El nivel 'telnet_guest' no se puede eliminar ni renombrar (invitados telnet anónimos).",
    ),
    'level_delete_affected': (
        "{} Einträge haben dieses Level und bekommen danach die Rechte des Basisrufzeichens bzw. das Standard-Level:\n{}",
        "{} entries have this level and will get the base call's rights or the default level:\n{}",
        "{} items hebben dit niveau en krijgen daarna de rechten van de basisroepnaam of het standaardniveau:\n{}",
        "{} entrées ont ce niveau et recevront les droits de l'indicatif de base ou le niveau par défaut :\n{}",
        "{} záznamů má tuto úroveň a dostane práva základní značky nebo výchozí úroveň:\n{}",
        "{} wpisów ma ten poziom i otrzyma prawa znaku bazowego lub poziom domyślny:\n{}",
        "{} entradas têm este nível e receberão os direitos do indicativo base ou o nível padrão:\n{}",
        "{} voci hanno questo livello e riceveranno i diritti del nominativo base o il livello predefinito:\n{}",
        "{} записей имеют этот уровень и получат права базового позывного или уровень по умолчанию:\n{}",
        "{} записів мають цей рівень і отримають права базового позивного або типовий рівень:\n{}",
        "{} entradas tienen este nivel y recibirán los derechos del indicativo base o el nivel predeterminado:\n{}",
    ),
    'level_rename_affected': (
        "{} Einträge auf das neue Level umgestellt:\n{}",
        "{} entries changed to the new level:\n{}",
        "{} items naar het nieuwe niveau omgezet:\n{}",
        "{} entrées passées au nouveau niveau :\n{}",
        "{} záznamů převedeno na novou úroveň:\n{}",
        "{} wpisów przestawiono na nowy poziom:\n{}",
        "{} entradas mudadas para o novo nível:\n{}",
        "{} voci passate al nuovo livello:\n{}",
        "{} записей переведено на новый уровень:\n{}",
        "{} записів переведено на новий рівень:\n{}",
        "{} entradas cambiadas al nuevo nivel:\n{}",
    ),
}
