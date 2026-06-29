from __future__ import annotations
from cfg.logger_config import logger


PLUGIN_REGISTRY = []


def register_plugin(plugin_class):
    if plugin_class not in PLUGIN_REGISTRY:
        PLUGIN_REGISTRY.append(plugin_class)


def unregister_plugin(plugin_class):
    if plugin_class in PLUGIN_REGISTRY:
        PLUGIN_REGISTRY.remove(plugin_class)


def decode_with_plugins(frame_bytes: bytes, ax25_frame_conf: dict) -> str:
    for plugin_cls in PLUGIN_REGISTRY:
        try:
            if plugin_cls.probe(frame_bytes, ax25_frame_conf):
                result = plugin_cls.decode(ax25_frame_conf)
                if result:
                    return result
        except Exception as exc:
            logger.debug(f"[MonitorPlugin] {plugin_cls.name} error: {exc}")
    return ''


def get_plugin_names() -> list:
    return [cls.name for cls in PLUGIN_REGISTRY]


class MonitorPlugin:
    pid = None
    name = ""

    @classmethod
    def probe(cls, frame_bytes: bytes, ax25_frame_conf: dict = None) -> bool:
        if cls.pid is not None and ax25_frame_conf:
            pid_hex = ax25_frame_conf.get('pid_hex', '')
            try:
                return int(pid_hex, 16) == cls.pid
            except (ValueError, TypeError):
                return False
        return False

    @classmethod
    def decode(cls, ax25_frame_conf: dict) -> str:
        raise NotImplementedError
