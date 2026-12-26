"""
N169 test help: PRP test doubles that keep a clear-text password (get_auth_password) also need the PRP secret
getter, since stored_prp_hash takes only get_prp_secret (never the SYS field). secret_of(get_pw) gives that getter.
"""
import hashlib


def secret_of(get_pw):
    """ get_pw(call) -> clear text or None  =>  get_prp_secret(call) -> H = SHA256(pw) (32 bytes) or None """
    def get_prp_secret(call):
        pw = get_pw(call)
        return hashlib.sha256(str(pw).encode()).digest() if pw else None
    return get_prp_secret
