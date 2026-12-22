import re


def reverse_uid(inp=''):
    inp = inp.split(':')
    addr, via = inp[:2], inp[2:]
    addr.reverse()
    via.reverse()
    return ':'.join(addr + via)


def get_call_str(call: str, ssid=0):
    if ssid:
        return call + '-' + str(ssid)
    else:
        return call


def call_tuple_fm_call_str(call_str: str):
    """
    Separates Call from SSID
    :param call_str:
    :return: tuple(str: call, int: ssid)
    """
    call_str = call_str.replace('\r', '').replace('\n', '').replace(' ', '')
    ind = call_str.find('-')
    if ind != -1:
        if call_str[ind + 1:].isdigit():
            return call_str[:ind].upper(), int(call_str[ind + 1:])
        else:
            return call_str.upper(), 0
    else:
        return call_str.upper(), 0

def validate_aprs_call(call_str: str):
    call_str = call_str.replace(' ', '').replace('\r', '').replace('\n', '')
    call_str = call_str.upper()
    call_tuple = call_tuple_fm_call_str(call_str)
    if 6 < len(call_tuple[0]) < 3:
        if not all(c.isnumeric() or c.isalpha() for c in call_tuple[0]):
            return ''
    if 0 > call_tuple[1] > 15:
        return ''
    return call_str

def get_list_fm_viaStr(via_str: str):
    via_list = via_str.split(' ')
    vias = []
    for call in via_list:
        if call:
            call = call.upper()
            if validate_ax25Call(call):
                vias.append(call)
            else:
                return []
    return vias


def build_ax25uid(from_call_str,
                  to_call_str,
                  via_calls: [] or None = None,
                  dec=True):
    if via_calls is None:
        via_calls = []
    if not all((from_call_str, to_call_str)):
        return ''
    ax25_uid = f'{from_call_str}:{to_call_str}'
    for call in via_calls:
        ax25_uid += f':{call}'
    if not dec:
        ax25_uid = reverse_uid(ax25_uid)

    return ax25_uid

# CALL[-SSID]: 2 to 6 of A-Z/0-9 (ASCII only, upper case as before), SSID 0-15 without a leading zero (Security
# SOLL AX25-37: '-01' gave a second spelling of the same call)
_AX25_CALL_RE = re.compile(r'([A-Z0-9]{2,6})(?:-(1[0-5]|[0-9]))?')


def validate_ax25Call(call_str: str):
    """
    a valid AX.25 call (calls like CQ or ID count). Never raises: two '-', a non ASCII letter or digit ('Ä', '²'),
    a broken SSID or no str give False (CLI-143, KOORDINATION>AX25-41).
    :return: bool
    """
    if not isinstance(call_str, str):
        return False
    return call_str.isascii() and _AX25_CALL_RE.fullmatch(call_str) is not None


def is_digipeated_pre_digi(ax25_conf: dict, call: str):
    vias = ax25_conf.get('via_calls_str_c_bit', [])
    if not vias:
        return False
    for el in vias:
        if el == (call, False):
            return True
        if not el[1]:
            return False
    return False

