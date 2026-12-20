# prp/prp_password.py
"""
PRP login password: rules for setting it (N43 f, shared by GUI and console tools).

The PRP login can be heard over the air and attacked offline (O16), so the PRP password needs
at least PRP_PW_MIN_LEN characters. Storage still goes through the user DB field 'auth_password'
(also the SYS/BayCom password); the hashed storage of N43 f only changes rights_manager.set_prp_password().
"""

PRP_PW_MIN_LEN = 8
PRP_PW_MAX_LEN = 128


def check_prp_password(password) -> str:
    """ '' if the password may be set, else an error text (English, shown as is) """
    if not isinstance(password, str) or not password:
        return 'empty password'
    if len(password) < PRP_PW_MIN_LEN:
        return f'PRP password needs at least {PRP_PW_MIN_LEN} characters'
    if len(password) > PRP_PW_MAX_LEN:
        return f'password longer than {PRP_PW_MAX_LEN} characters'
    if any(ord(char) < 32 or ord(char) == 127 for char in password):
        return 'password contains control characters'
    if password != password.strip():
        return 'password starts or ends with a space'
    return ''
