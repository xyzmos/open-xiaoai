import asyncio
import sys

from hass_assistant import run


if __name__ == "__main__":
    config_path = sys.argv[1] if len(sys.argv) > 1 else "config.json"
    asyncio.run(run(config_path))

