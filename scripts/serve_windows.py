"""Task Scheduler entry point copied into each immutable release directory."""

import json
import os
from pathlib import Path

import uvicorn


if __name__ == "__main__":
    config = json.loads((Path(__file__).parent / "release.json").read_text(encoding="utf-8"))
    os.environ["APP_COMMIT"] = config["commit"]
    log = Path(config["runtime_root"]) / "logs" / "service.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    uvicorn.run(
        "wl814_fastapi_demo.main:app", host="127.0.0.1", port=config["port"],
        log_config={
            "version": 1, "disable_existing_loggers": False,
            "formatters": {"default": {"format": "%(asctime)s %(levelname)s %(name)s %(message)s"}},
            "handlers": {"file": {
                "class": "logging.handlers.RotatingFileHandler", "filename": str(log),
                "maxBytes": 5_000_000, "backupCount": 3, "encoding": "utf-8", "formatter": "default",
            }},
            "loggers": {name: {"handlers": ["file"], "level": "INFO", "propagate": False}
                        for name in ["uvicorn", "uvicorn.error", "uvicorn.access"]},
        },
    )
