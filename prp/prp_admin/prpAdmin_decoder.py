# prp/prp_admin/prpAdmin_decoder.py

class PRPAdminDecoder:
    @staticmethod
    def decode_payload(payload: bytes):
        if len(payload) < 2:
            raise ValueError("Admin-Payload zu kurz")

        admin_flag = payload[0]
        seq = payload[1]
        data = payload[2:]

        signed = bool(admin_flag & 0x80)  # Request: S = signiert (Phase 6, früher E)
        nack = bool(admin_flag & 0x40)
        sub_op_id = admin_flag & 0x1F  # 5 Bits
        v2 = bool(admin_flag & 0x20)   # Request: Client versteht v2 / Antwort: ist v2 (Phase 3)

        return {
            'signed': signed,
            'nack': nack,
            'v2': v2,
            'sub_op_id': sub_op_id,
            'seq': seq,
            'data': data
        }