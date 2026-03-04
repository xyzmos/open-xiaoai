import json
from pathlib import Path
from typing import Optional


class ConversationMemory:
    def __init__(self, state_path: str) -> None:
        self._path = Path(state_path)
        self.conversation_id: Optional[str] = None

    async def load(self) -> None:
        if not self._path.exists():
            return
        data = json.loads(self._path.read_text(encoding="utf-8"))
        self.conversation_id = data.get("conversation_id")

    async def save(self) -> None:
        self._path.write_text(
            json.dumps({"conversation_id": self.conversation_id}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

