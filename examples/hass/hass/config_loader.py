import json
from pathlib import Path

from hass.typing import AppConfig


def load_config(path: str) -> AppConfig:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return AppConfig.model_validate(data)

