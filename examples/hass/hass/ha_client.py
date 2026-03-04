import asyncio
from typing import Optional

import aiohttp

from hass.errors import (
    HomeAssistantAuthError,
    HomeAssistantRequestError,
    HomeAssistantResponseError,
)
from hass.memory import ConversationMemory
from hass.typing import AssistantReply, HomeAssistantConfig


class HomeAssistantClient:
    def __init__(
        self, config: HomeAssistantConfig, memory: ConversationMemory, concurrency: int = 4
    ) -> None:
        self._config = config
        self._memory = memory
        self._session: Optional[aiohttp.ClientSession] = None
        self._lock = asyncio.Lock()
        self._semaphore = asyncio.Semaphore(max(1, int(concurrency)))

    async def start(self) -> None:
        if self._session is not None:
            return
        headers = {"Authorization": f"Bearer {self._config.access_token}"}
        timeout = aiohttp.ClientTimeout(total=self._config.timeout_seconds)
        self._session = aiohttp.ClientSession(headers=headers, timeout=timeout)

    async def close(self) -> None:
        if self._session is None:
            return
        await self._session.close()
        self._session = None

    async def reset_conversation(self) -> None:
        self._memory.conversation_id = None
        await self._memory.save()

    async def process_text(self, text: str, prefix_prompt: Optional[str] = None) -> AssistantReply:
        if self._session is None:
            raise HomeAssistantRequestError("HomeAssistantClient is not started")

        request_text = text
        if prefix_prompt:
            request_text = f"{prefix_prompt}\n用户请求：{text}"

        payload = {"text": request_text}
        if self._config.language:
            payload["language"] = self._config.language
        if self._config.agent_id:
            payload["agent_id"] = self._config.agent_id

        conversation_id = self._memory.conversation_id or self._config.conversation_id
        if conversation_id:
            payload["conversation_id"] = conversation_id

        url = str(self._config.url).rstrip("/") + "/api/conversation/process"
        async with self._semaphore:
            async with (
                self._lock
                if (self._memory.conversation_id or self._config.conversation_id)
                else _NullAsyncContext()
            ):
                data = None
                reset_attempts = 2 if conversation_id else 1
                for reset_index in range(reset_attempts):
                    if reset_index == 1:
                        payload.pop("conversation_id", None)
                        if self._memory.conversation_id:
                            self._memory.conversation_id = None
                            await self._memory.save()
                    attempts = 3
                    delay = 0.5
                    for i in range(attempts):
                        try:
                            timeout_seconds = (
                                self._config.timeout_seconds
                                if i == 0
                                else max(self._config.timeout_seconds, 8.0)
                            )
                            request_timeout = aiohttp.ClientTimeout(total=timeout_seconds)
                            async with self._session.post(
                                url,
                                json=payload,
                                timeout=request_timeout,
                            ) as resp:
                                if resp.status in (401, 403):
                                    raise HomeAssistantAuthError(
                                        f"Home Assistant auth failed: {resp.status}"
                                    )
                                if resp.status >= 500:
                                    raise HomeAssistantRequestError(
                                        f"Home Assistant server error: {resp.status}"
                                    )
                                if resp.status >= 400:
                                    raise HomeAssistantRequestError(
                                        f"Home Assistant request failed: {resp.status}"
                                    )
                                data = await resp.json()
                                break
                        except asyncio.TimeoutError:
                            if i < attempts - 1:
                                await asyncio.sleep(delay)
                                delay *= 2
                                continue
                            error = HomeAssistantRequestError(
                                f"Home Assistant request timeout, timeout_seconds={max(self._config.timeout_seconds, 8.0)}"
                            )
                        except aiohttp.ClientError as e:
                            if i < attempts - 1:
                                await asyncio.sleep(delay)
                                delay *= 2
                                continue
                            error = HomeAssistantRequestError(str(e))
                        else:
                            error = None
                        if error is not None:
                            if reset_index == reset_attempts - 1:
                                raise error
                            break
                    if data is not None:
                        break

        if not isinstance(data, dict):
            raise HomeAssistantResponseError("Unexpected response payload type")

        new_conversation_id = data.get("conversation_id")
        if new_conversation_id:
            self._memory.conversation_id = new_conversation_id
            await self._memory.save()

        response = data.get("response", {}) if isinstance(data.get("response", {}), dict) else {}
        speech = (
            response.get("speech", {}).get("plain", {}).get("speech", "")
            if isinstance(response.get("speech", {}), dict)
            else ""
        )
        if not isinstance(speech, str):
            raise HomeAssistantResponseError("Unexpected response speech type")
        if not speech:
            response_type = response.get("response_type")
            speech = "好的" if response_type in ("action_done", "query_answer") else "出错了"

        continue_conversation = bool(data.get("continue_conversation", False))
        return AssistantReply(
            speech=speech,
            continue_conversation=continue_conversation,
            conversation_id=new_conversation_id,
            raw=data,
        )


class _NullAsyncContext:
    async def __aenter__(self):
        return None

    async def __aexit__(self, exc_type, exc, tb):
        return False
