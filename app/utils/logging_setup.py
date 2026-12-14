import logging
from logging.handlers import RotatingFileHandler
from app.utils.paths import data_dir

def configure_logging() -> None:
    root = logging.getLogger()
    if root.handlers:
        return
    root.setLevel(logging.INFO)
    root.addHandler(RotatingFileHandler(data_dir() / "logs" / "application.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8"))
