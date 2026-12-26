"""
N169 (doc/protokolle/prp.md 3.2a): PRP secret and SYS password apart.

    prp_pw_sha256   hex of H = SHA256(password UTF-8), 64 characters: PRP login (server check, client answer,
                    signature key). No salt: the PRP login only knows H. H is equal to a password for PRP.
    auth_password   the SYS password in clear text (Baycom asks single characters, MD5 needs it): SYS only.

migrate(db) is the one-time migration at the load of the user DB: an entry with auth_password and without
prp_pw_sha256 gets H(auth_password); auth_password stays. Pure: standard library only, no I/O, no log.
"""
import hashlib
import hmac
import string

PRP_SECRET_FIELD = 'prp_pw_sha256'
SYS_PW_FIELD = 'auth_password'
_HEX = frozenset(string.hexdigits.lower())
# H of the empty password: no PRP password (R68, SECURITY>KOORDINATION-405 KANN) - only reached by a hand edit or
# a foreign import, a set_prp_password never stores it (min. 8 characters)
EMPTY_H = hashlib.sha256(b'').hexdigest()


def prp_hash_hex(password) -> str:
    """ the stored form of a PRP password: hex of SHA256(password UTF-8) """
    return hashlib.sha256(str(password).encode()).hexdigest()


def secret_bytes(value):
    """ a stored prp_pw_sha256 -> H (32 bytes), or None for anything that is no 64-digit hex and for H of the
    empty password (fail closed) """
    if not isinstance(value, str):
        return None
    text = value.strip().lower()
    if len(text) != 64 or not set(text) <= _HEX or text == EMPTY_H:
        return None
    return bytes.fromhex(text)


def same_as_sys(entry) -> bool:
    """ R68 (SECURITY>KOORDINATION-405 S6): the PRP secret of entry is H(its SYS password) - the same password,
    as the N169 migration leaves it (or set alike by hand). False without either. Compared in constant time. """
    if entry is None:
        return False
    secret = entry_secret(entry)
    password = getattr(entry, SYS_PW_FIELD, None)
    if secret is None or not password or not isinstance(password, str):
        return False
    return hmac.compare_digest(secret, hashlib.sha256(password.encode()).digest())


def base_of(key) -> str:
    """ the base call of a user DB key ('MD1ABC-7' -> 'MD1ABC') """
    return str(key).split('-')[0]


def entry_secret(entry):
    """ H of an entry, or None """
    return secret_bytes(getattr(entry, PRP_SECRET_FIELD, None)) if entry is not None else None


def legacy_keys(raw) -> set:
    """ the keys of a loaded UserDB file whose entry comes from before N169: the key prp_pw_sha256 is missing
    altogether (every save since N169 writes it, null too). A non-dict entry (old pickle object) counts too. """
    if not isinstance(raw, dict):
        return set()
    return {k for k, v in raw.items() if v is not None and not (isinstance(v, dict) and PRP_SECRET_FIELD in v)}


def migrate(db, only=None, revoked=()) -> list:
    """ once at load: every entry with a SYS/PRP password from before N169 and no PRP secret gets
    H(auth_password); auth_password keeps its value (the SYS password from now on). -> migrated keys, sorted.
    only: the keys from before N169 (legacy_keys of the file) - an entry saved since N169 is never touched, so a
    removed PRP password stays removed and a SYS password set later never becomes a PRP secret (KOORDINATION>
    RECHTE-49). An entry that has a PRP secret (also an unreadable one) is not touched again.
    revoked: base calls whose PRP password was removed after N169 (UserDB.json.prp_revoked): an older PoPT in
    between drops prp_pw_sha256 on its save, the entry looks legacy again - it is never migrated again (R68,
    SECURITY>KOORDINATION-405 KANN) """
    done = []
    revoked = {str(c) for c in revoked or ()}
    if not isinstance(db, dict):
        return done
    for key, entry in list(db.items()):
        if entry is None or (only is not None and key not in only) or base_of(key) in revoked:
            continue
        password = getattr(entry, SYS_PW_FIELD, None)
        if not password or not isinstance(password, str):
            continue
        if getattr(entry, PRP_SECRET_FIELD, None):
            continue
        setattr(entry, PRP_SECRET_FIELD, prp_hash_hex(password))
        done.append(str(key))
    return sorted(done)
