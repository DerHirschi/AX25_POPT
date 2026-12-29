# prp/prp_password.py
"""
PRP login password: rules for setting it (N43 f, shared by GUI and console tools).

The PRP login can be heard over the air and attacked offline (O16), so the PRP password needs
at least PRP_PW_MIN_LEN characters. Storage still goes through the user DB field 'auth_password'
(also the SYS/BayCom password); the hashed storage of N43 f only changes rights_manager.set_prp_password().
C6 (user 29.12., KOORDINATION>CORE-235): the PRP (console) password from 10 characters on; the SYS/BayCom
password keeps its 8 (other stations' software sets the length) and gets a warning under 16, no block.
"""

PRP_PW_MIN_LEN = 10
PRP_PW_MAX_LEN = 128
SYS_PW_MIN_LEN = 8                  # the SYS/BayCom login password (rights_manager.set_sys_login_password)
BAYCOM_SECRET_WARN_LEN = 16         # C6: shorter ones are guessed from a few heard BayCom challenges


def check_prp_password(password, min_len: int = PRP_PW_MIN_LEN) -> str:
    """ '' if the password may be set, else an error text (English, shown as is). min_len: SYS_PW_MIN_LEN for
        the SYS/BayCom password """
    if not isinstance(password, str) or not password:
        return 'empty password'
    if len(password) < min_len:
        return f'password needs at least {min_len} characters'
    if len(password) > PRP_PW_MAX_LEN:
        return f'password longer than {PRP_PW_MAX_LEN} characters'
    if any(ord(char) < 32 or ord(char) == 127 for char in password):
        return 'password contains control characters'
    if password != password.strip():
        return 'password starts or ends with a space'
    return ''


def sys_password_warning(password) -> str:
    """ C6: '' or a warning (English, shown as is; never the password or its length) for a SYS/BayCom
        password shorter than BAYCOM_SECRET_WARN_LEN - set anyway """
    if isinstance(password, str) and 0 < len(password) < BAYCOM_SECRET_WARN_LEN:
        return (f'BayCom secret shorter than {BAYCOM_SECRET_WARN_LEN} characters: a listener can work it out '
                f'from a few heard logins - a longer one is safer')
    return ''
