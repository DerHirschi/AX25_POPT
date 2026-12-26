"""
N169 (doc/protokolle/prp.md 3.2a): PRP secret and SYS password apart.

    prp_pw_sha256   hex of H = SHA256(password UTF-8), 64 characters: PRP login (server check, client answer,
                    signature key). No salt: the PRP login only knows H. H is equal to a password for PRP.
    auth_password   the SYS password in clear text (Baycom asks single characters, MD5 needs it): SYS only.

migrate(db) is the one-time migration at the load of the user DB: an entry with auth_password and without
prp_pw_sha256 gets H(auth_password); auth_password stays. Pure: standard library only, no I/O, no log.
"""
import hashlib
import string

PRP_SECRET_FIELD = 'prp_pw_sha256'
SYS_PW_FIELD = 'auth_password'
_HEX = frozenset(string.hexdigits.lower())


def prp_hash_hex(password) -> str:
    """ the stored form of a PRP password: hex of SHA256(password UTF-8) """
    return hashlib.sha256(str(password).encode()).hexdigest()


def secret_bytes(value):
    """ a stored prp_pw_sha256 -> H (32 bytes), or None for anything that is no 64-digit hex (fail closed) """
    if not isinstance(value, str):
        return None
    text = value.strip().lower()
    if len(text) != 64 or not set(text) <= _HEX:
        return None
    return bytes.fromhex(text)


def entry_secret(entry):
    """ H of an entry, or None """
    return secret_bytes(getattr(entry, PRP_SECRET_FIELD, None)) if entry is not None else None


def migrate(db) -> list:
    """ once at load: every entry with a SYS/PRP password from before N169 and no PRP secret gets
    H(auth_password); auth_password keeps its value (the SYS password from now on). -> migrated keys, sorted.
    An entry that has a PRP secret (also an unreadable one) is not touched again. """
    done = []
    if not isinstance(db, dict):
        return done
    for key, entry in list(db.items()):
        if entry is None:
            continue
        password = getattr(entry, SYS_PW_FIELD, None)
        if not password or not isinstance(password, str):
            continue
        if getattr(entry, PRP_SECRET_FIELD, None):
            continue
        setattr(entry, PRP_SECRET_FIELD, prp_hash_hex(password))
        done.append(str(key))
    return sorted(done)
