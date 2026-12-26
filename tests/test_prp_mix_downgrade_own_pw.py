import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
"""
PRP mixed operation R67 (KOORDINATION, berichte/PRP_MISCHBETRIEB_R67.md, finding F1): an own PRP password set in
R67 is lost after a downgrade and the next update. The old versions (2.127.83/84) know no prp_pw_sha256: their
Client takes only known attributes from the file (cfg.obj_attr.set_obj_att_fm_dict) and saves without the key -
seen in the two-process run (old version saves UserDB.json, the key is gone). Back on R67 the entry looks like
one from before N169 (prp_secret.legacy_keys), the migration stores H(auth_password) over the lost own secret:
the PRP login to the peer fails from then on, without a word in the log beyond "N169 migrated". Fail closed (no
open login), but the sysop has to set the PRP password again after every down/up.
The cycle here: R67 file with own H -> the entry as the old version writes it (its Client has no prp_pw_sha256,
emulated by the old version's attribute list) -> R67 load and migration. Expected (RECHTE-108: nobody has to do
anything): the own H survives. R68 (DEV-Rechte): UserDB.json.prp_keep keeps the own H with H(SYS) of that
time - the old version does not touch that file -, prp_secret.restore_own gives it back before the migration;
emulated here by the record R67 keeps (prp_secret.keep_record) of the file before the downgrade.
Invented calls (MD<n>xxx) and passwords only.
"""
import hashlib
import unittest

from cfg.cfg_fnc import set_obj_att_fm_dict
from UserDB import prp_secret
from UserDB.UserDBmain import Client

PEER = 'MD2BBB'
SHARED = 'Geheim-Test-77'           # the one password from before N169 (auth_password, also SYS now)
OWN_PRP = 'Eigenes-PRP-99'          # set in R67 in the field "PRP" (H only)


def _h(pw):
    return hashlib.sha256(pw.encode()).hexdigest()


def _r67_file():
    c = Client()
    for k, v in dict(call_str=PEER, Call=PEER, rights='admin', prp_auto_login=True, auth_password=SHARED,
                     prp_pw_sha256=_h(OWN_PRP)).items():
        setattr(c, k, v)
    return {PEER: dict(vars(c))}


def _old_version_saves(raw):
    """ 2.127.84 loads every entry into its Client (no attribute prp_pw_sha256) and dumps vars() of it """
    return {k: {a: v for a, v in e.items() if a != 'prp_pw_sha256'} for k, e in raw.items()}


def _r67_loads(raw, own=None):
    """ own: what R67 kept in UserDB.json.prp_keep (None: no such file, e.g. R67 itself before R68) """
    db = {k: set_obj_att_fm_dict(new_obj=Client(), input_obj=v) for k, v in raw.items()}
    legacy = prp_secret.legacy_keys(raw)
    prp_secret.restore_own(db, legacy, own or {})
    prp_secret.migrate(db, only=legacy)
    return db


def _kept(raw):
    db = {k: set_obj_att_fm_dict(new_obj=Client(), input_obj=v) for k, v in raw.items()}
    return {k: prp_secret.keep_record(e) for k, e in db.items() if prp_secret.keep_record(e)}


class DowngradeKeepsOwnPrpPasswordTest(unittest.TestCase):
    def test_without_downgrade_the_own_secret_stays(self):
        db = _r67_loads(_r67_file())
        self.assertEqual(db[PEER].prp_pw_sha256, _h(OWN_PRP))

    def test_old_version_drops_the_key(self):
        self.assertNotIn('prp_pw_sha256', _old_version_saves(_r67_file())[PEER])

    def test_own_secret_survives_downgrade_and_update(self):
        db = _r67_loads(_old_version_saves(_r67_file()), own=_kept(_r67_file()))
        self.assertEqual(db[PEER].prp_pw_sha256, _h(OWN_PRP),
                         'the own PRP password became H(auth_password) after down/up')

    def test_sys_changed_in_old_version_wins(self):
        raw = _old_version_saves(_r67_file())
        raw[PEER]['auth_password'] = 'Neu-im-Alten-55'
        db = _r67_loads(raw, own=_kept(_r67_file()))
        self.assertEqual(db[PEER].prp_pw_sha256, _h('Neu-im-Alten-55'))

    def test_what_r67_stores_instead(self):
        """ without the kept record (no prp_keep): H of the shared/SYS password, as before R68 """
        db = _r67_loads(_old_version_saves(_r67_file()))
        self.assertEqual(db[PEER].prp_pw_sha256, _h(SHARED))


if __name__ == '__main__':
    unittest.main()
