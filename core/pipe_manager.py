from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG


class PipeManager:
    def __init__(self, popt_handler):
        logger.info("Pipe-Manager: Init")
        self._popt_handler = popt_handler
        #self._thread_manager = lambda : popt_handler.get_thread_manager()

    """ Init """
    def pipeTool_init_by_port(self, port_id: int):
        all_pipe_cfgs = POPT_CFG.get_pipe_CFG()
        for uid, pipeCfg in all_pipe_cfgs.items():
            if (not pipeCfg.get('pipe_parm_Proto', False) and
                    pipeCfg.get('pipe_parm_permanent', False)):
                cfg_port_id = pipeCfg.get('pipe_parm_port', -1)
                if cfg_port_id == -1 or cfg_port_id == port_id:
                    port = self._popt_handler.get_port_by_index(port_id)
                    if hasattr(port, 'add_pipe'):
                        logger.info(f"Pipe-Manager: Init Pipe on Port: {port_id}.")
                        pipe = port.add_pipe(pipe_cfg=pipeCfg)
                        """ Add Pipe Thread to PoPT-Handler Thread GC """
                        #self._thread_manager().add_thread(pipe.get_thread())

    """ Close """
    def close_all_pipes(self):
        pipes = self.get_all_pipes(running_only=False)      # S8: also ports whose device is down (server sockets)
        logger.info(f"Pipe-Manager: Closing {len(pipes)} Pipes..")
        n = 0
        for pipe in pipes:
            n += 1
            logger.info(f"Pipe-Manager:  Closing Pipe {n}")
            if not hasattr(pipe, 'close_pipe'):
                continue
            try:
                pipe.close_pipe(disco_ax25=True)
            except Exception as ex:     # one broken pipe must not keep the others open at PoPT exit
                logger.error(f"Pipe-Manager: closing pipe {n} failed: {ex!r}")

    def close_pipes_by_port(self, port_id: int):
        port = self._popt_handler.get_port_by_index(port_id)
        if not hasattr(port, 'pipes'):
            logger.error(f"Pipe-Manager: AttributeError Port: {port_id}.")
            return False
        logger.info(f"Pipe-Manager: Closing Pipes on Port {port_id}")
        for pip_uid, pipe in list(port.pipes.items()):
            if hasattr(pipe, 'close_pipe'):
                try:
                    pipe.close_pipe(disco_ax25=True)
                except Exception as ex:
                    logger.error(f"Pipe-Manager: closing pipe {pip_uid} failed: {ex!r}")
        # entries stay: the port thread walks port.pipes without a lock; the port object goes away anyway
        return True

    """ Tasker """
    def pipeTool_task(self):
        all_pipes = self.get_all_pipes()
        for pipe in all_pipes:
            if hasattr(pipe, 'cron_exec'):
                pipe.cron_exec()

    def get_all_pipes(self, running_only=True):
        ret = []
        for port_id, port in self._popt_handler.get_all_ports().items():
            if running_only and not getattr(port, 'device_is_running', False):
                continue
            for pipe_uid, pipe in list(getattr(port, 'pipes', {}).items()):
                # logger.debug(f"Pipe Port-ID: {port_id} - uid: {pipe_uid}")
                ret.append(pipe)
        return ret

