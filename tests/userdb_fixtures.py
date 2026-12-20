"""Invented User-DB entries for tests of the public/sysop views (DEV-UserDB R1, N10 F6/F7).

Usable by other test modules (e.g. golden tests of the CLI commands USER/UDB):
    write_userdb_fixture()              -> writes data/UserDB.json in the current (temp) dir
    SECRETS                             -> values that must never appear in a public view
All calls, addresses and passwords are invented (MD<n>xxx, RFC 5737).
"""
import json

OWN_LOCATOR = 'JO40AA'

SECRETS = ('192.0.2.17', '10093', 'md1abc@example.org', 'secret-pw', 'auth-secret', 'hash$abc', 'sysop-note',
           'admin')

USERDB_FIXTURE = {
    # full entry: public + private data
    'MD1ABC': {'call_str': 'MD1ABC', 'Call': 'MD1ABC', 'SSID': 0, 'TYP': 'SYSOP', 'Name': 'Max',
               'QTH': 'Musterstadt', 'LOC': 'jo40ab', 'ZIP': '12345', 'Land': 'DL',
               'PRmail': 'md1abc@md1bbs.#xx.yyy.deu.eu', 'HTTP': 'www.example.org', 'Software': 'PoPT-2.127',
               'Email': 'md1abc@example.org', 'Info': 'sysop-note', 'AXIP': ['192.0.2.17', 10093],
               'Lat': 50.1, 'Lon': 8.2, 'sys_pw': 'secret-pw', 'auth_password': 'auth-secret',
               'telnet_pw_hash': 'hash$abc', 'telnet_access': 'password', 'rights': 'admin', 'blocked': False,
               'Connects': 7, 'Sysop_Call': 'MD1ABC', 'NODE': ['MD1NOD'], 'BBS': ['MD1BBS']},
    # SSID entry: own technical data, personal data comes from MD1ABC (F6)
    'MD1ABC-7': {'call_str': 'MD1ABC-7', 'Call': 'MD1ABC', 'SSID': 7, 'TYP': 'NODE', 'Software': 'PoPT-Node',
                 'Name': 'Other'},
    # only a SSID entry, no base entry
    'MD2XYZ-3': {'call_str': 'MD2XYZ-3', 'Call': 'MD2XYZ', 'SSID': 3, 'Name': 'Anna', 'LOC': 'JO41'},
    # empty entry (heard only)
    'MD3EMP': {'call_str': 'MD3EMP', 'Call': 'MD3EMP', 'SSID': 0},
    # bad values: control characters, too long, implausible locator, wrong types
    'MD4BAD': {'call_str': 'MD4BAD', 'Call': 'MD4BAD', 'SSID': 0, 'Name': 'Ev\ril\x07Name-that-is-far-too-long',
               'QTH': 'A\nB', 'LOC': 'ZZ99ZZ', 'Software': ['no', 'list'], 'Distance': 9999},
    'MD5SYS': {'call_str': 'MD5SYS', 'Call': 'MD5SYS', 'SSID': 0, 'rights': {'custom': 1}, 'blocked': True},
}


def write_userdb_fixture(path='data/UserDB.json'):
    with open(path, 'w') as file:
        json.dump(USERDB_FIXTURE, file)
