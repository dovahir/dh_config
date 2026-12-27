# -*- coding: utf-8 -*-
import logging


class _DhConfigIrLoggingHandler(logging.Handler):
    """Handler temporal para persistir avisos en ir.logging y capturarlos en bitácora."""

    def __init__(self, env, persist_to_db=True):
        super().__init__(level=logging.INFO)
        self.env = env
        self.persist_to_db = persist_to_db
        self.messages = []
        self._emitting = False

    def emit(self, record):
        if self._emitting:
            return
        self._emitting = True
        try:
            level_name = logging.getLevelName(record.levelno)
            message = record.getMessage()
            traceback = getattr(record, "exc_text", "")
            if traceback:
                message = f"{message}\n{traceback}"
            self.messages.append(f"[{level_name}] {message}")

            if not self.persist_to_db:
                return

            with self.env.cr.savepoint():
                self.env["ir.logging"].sudo().create({
                    "name": record.name or __name__,
                    "type": "server",
                    "dbname": self.env.cr.dbname,
                    "level": level_name,
                    "message": message,
                    "path": record.pathname or "",
                    "func": record.funcName or "",
                    "line": str(record.lineno or 0),
                })
        except Exception:
            # Evitar que un fallo secundario de bitácora aborte la ejecución
            return
        finally:
            self._emitting = False
