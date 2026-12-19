"""
Tk-free logic of the section "Telnet access" in the user DB (tab rights, T4.2).
The password itself never passes through here: only the state from
rights_manager.get_telnet_state() (mode, password set?, date, blocked).
"""
from ax25.ax25_ports.telnet.telnet_auth import TN_ACCESS_MODES, TN_ACCESS_OFF, TN_ACCESS_PASSWORD, \
    TN_ACCESS_CALL, normalize_access

MODE_KEYS = {
    TN_ACCESS_OFF: 'tn_mode_off',
    TN_ACCESS_PASSWORD: 'tn_mode_password',
    TN_ACCESS_CALL: 'tn_mode_call',
}


def mode_labels(get) -> list:
    """ [(mode, text)] in the order of the combobox. """
    return [(mode, get(MODE_KEYS[mode])) for mode in TN_ACCESS_MODES]


def mode_from_label(get, text: str) -> str:
    for mode, label in mode_labels(get):
        if label == text:
            return mode
    return TN_ACCESS_OFF


def base_call(call_str: str) -> str:
    """ Telnet access belongs to the base call (like the rights). """
    return str(call_str or '').split('-')[0].upper()


def access_sentence(get, state, selected_mode: str = None):
    """ -> (state tag for common.show_state, sentence).

    state: dict of rights_manager.get_telnet_state(), None = no entry selected.
    selected_mode: mode in the combobox (may differ from the stored one until "Save").
    """
    if state is None:
        return 'off', get('tn_state_no_entry')
    stored = normalize_access(state.get('mode'))
    mode = stored if selected_mode is None else normalize_access(selected_mode)
    if state.get('blocked'):
        tag, text = 'down', get('tn_state_blocked')
    elif mode == TN_ACCESS_PASSWORD:
        if state.get('pw_set'):
            date = str(state.get('pw_date') or '')
            tag = 'up'
            text = get('tn_state_pw_ok').format(date) if date else get('tn_state_pw_nodate')
        else:
            tag, text = 'wait', get('tn_state_pw_missing')
    elif mode == TN_ACCESS_CALL:
        tag, text = 'wait', get('tn_state_call')
    else:
        tag, text = 'off', get('tn_state_off')
    if mode != stored:
        text = f"{text} {get('tn_state_unsaved')}"
    return tag, text
