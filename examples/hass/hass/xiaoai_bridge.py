import asyncio
import json
import logging
import re
from collections.abc import Awaitable, Callable
from typing import Optional
import time

from hass.errors import XiaoAiBridgeError
from hass.typing import RecognizedSpeechInput, XiaoAiConfig

_LOGGER = logging.getLogger(__name__)


class XiaoAiBridge:
    def __init__(self, config: XiaoAiConfig) -> None:
        self._config = config
        self._on_text: Optional[Callable[[RecognizedSpeechInput], Awaitable[None]]] = None
        self._on_audio: Optional[Callable[[bytes], None]] = None
        self._ready = asyncio.Event()
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._last_text: Optional[str] = None
        self._last_client_ip: Optional[str] = None
        self._last_text_ts: float = 0.0

    def set_on_text(self, fn: Callable[[RecognizedSpeechInput], Awaitable[None]]) -> None:
        self._on_text = fn

    def set_on_audio(self, fn: Callable[[bytes], None]) -> None:
        self._on_audio = fn

    async def start(self) -> None:
        try:
            import open_xiaoai_server
        except Exception as e:
            raise XiaoAiBridgeError(
                "open_xiaoai_server module is not available (Rust extension not built)"
            ) from e

        self._open_xiaoai_server = open_xiaoai_server
        self._loop = asyncio.get_running_loop()
        self._register_callbacks()
        asyncio.ensure_future(self._open_xiaoai_server.start_server())
        self._ready.set()

    def _register_callbacks(self) -> None:
        def on_event(event_json: str) -> None:
            # Rust 侧会把 Event 结构序列化成 JSON 字符串传入，这里做反序列化与容错解析
            try:
                event = json.loads(event_json)
            except Exception:
                return

            if event.get("event") != "instruction":
                return

            data = event.get("data") or {}
            line_text = data.get("NewLine")
            if not line_text:
                return

            # NewLine 是设备端透传的 JSON 文本，包含语音识别结果等指令
            try:
                line = json.loads(line_text)
            except Exception:
                return

            header = line.get("header") or {}
            if header.get("namespace") != "SpeechRecognizer":
                return
            if header.get("name") != "RecognizeResult":
                return

            payload = line.get("payload") or {}
            if not payload.get("is_final"):
                return

            results = payload.get("results") or []
            if not results or not isinstance(results, list):
                return

            text = results[0].get("text") if isinstance(results[0], dict) else None
            if not text or not isinstance(text, str):
                return

            text = text.strip()
            if not text:
                return

            if self._on_text is None or self._loop is None:
                return

            recognized = RecognizedSpeechInput(
                text=text,
                client_ip=self._extract_client_ip(event=event, data=data, line=line, payload=payload),
            )

            now = time.monotonic()
            if (
                self._last_text == recognized.text
                and self._last_client_ip == (recognized.client_ip or "")
                and (now - self._last_text_ts) < 1.2
            ):
                _LOGGER.info(
                    "xiaoai_duplicate_text_skipped text=%s client_ip=%s",
                    recognized.text,
                    recognized.client_ip or "",
                )
                return

            self._last_text = recognized.text
            self._last_client_ip = recognized.client_ip or ""
            self._last_text_ts = now

            async def _dispatch() -> None:
                if self._config.interrupt_on_new_input:
                    await self.interrupt_playback(reason="new_input")
                await self._on_text(recognized)

            if not recognized.client_ip:
                _LOGGER.info("xiaoai_client_ip_missing")

            # 回调来自 Rust 的 tokio 线程，需切回 Python 主事件循环执行异步对话逻辑
            asyncio.run_coroutine_threadsafe(_dispatch(), self._loop)

        def on_input_data(data: bytes) -> None:
            if self._on_audio is None:
                return
            self._on_audio(data)

        self._open_xiaoai_server.register_fn("on_event", on_event)
        self._open_xiaoai_server.register_fn("on_input_data", on_input_data)

    @staticmethod
    def _extract_client_ip(
        event: dict,
        data: dict,
        line: dict,
        payload: dict,
    ) -> Optional[str]:
        def _normalize_ip(value: object) -> Optional[str]:
            if not isinstance(value, str):
                return None
            text = value.strip()
            if not text:
                return None
            if ":" in text:
                host, _, maybe_port = text.rpartition(":")
                if host and maybe_port.isdigit():
                    text = host
            match = re.search(r"\b(?:\d{1,3}\.){3}\d{1,3}\b", text)
            if match:
                return match.group(0)
            return None

        def _walk(obj: object) -> Optional[str]:
            if isinstance(obj, dict):
                for key, value in obj.items():
                    key_text = str(key).lower()
                    if any(token in key_text for token in ("ip", "addr", "remote")):
                        normalized = _normalize_ip(value)
                        if normalized:
                            return normalized
                    nested = _walk(value)
                    if nested:
                        return nested
                return None
            if isinstance(obj, list):
                for item in obj:
                    nested = _walk(item)
                    if nested:
                        return nested
                return None
            return _normalize_ip(obj)

        candidates = [
            data.get("ClientIP"),
            data.get("client_ip"),
            data.get("ip"),
            data.get("remote_addr"),
            line.get("client_ip"),
            payload.get("client_ip"),
            payload.get("remote_addr"),
            event.get("client_ip"),
            event.get("remote_addr"),
            event.get("peer"),
            event.get("addr"),
            event,
        ]
        for candidate in candidates:
            normalized = _walk(candidate)
            if normalized:
                return normalized
        return None

    @staticmethod
    def _escape_single_quotes(text: str) -> str:
        # run_shell 侧通常会交给 shell 执行，单引号中出现单引号需要转义
        return text.replace("'", "'\\''")

    async def interrupt_playback(self, reason: str) -> None:
        await self._ready.wait()
        command = self._config.interrupt_command.strip()
        if not command:
            _LOGGER.info("xiaoai_interrupt_skipped reason=%s detail=empty_command", reason)
            return
        _LOGGER.info("xiaoai_interrupt_triggered reason=%s", reason)
        try:
            await self._open_xiaoai_server.run_shell(
                command, float(self._config.shell_timeout_ms)
            )
        except Exception as exc:
            _LOGGER.warning("xiaoai_interrupt_failed reason=%s error=%s", reason, exc)

    async def speak(self, text: str) -> None:
        if not text:
            return
        await self._ready.wait()
        if self._config.tts_blocking:
            safe_text = self._escape_single_quotes(text)
            script = f"/usr/sbin/tts_play.sh '{safe_text}'"
            await self._open_xiaoai_server.run_shell(
                script, float(self._config.shell_timeout_ms)
            )
            return

        payload = json.dumps({"text": text, "save": 0}, ensure_ascii=False)
        payload = self._escape_single_quotes(payload)
        script = f"ubus call mibrain text_to_speech '{payload}'"
        await self._open_xiaoai_server.run_shell(script, float(self._config.shell_timeout_ms))

    async def play_url(self, url: str) -> None:
        if not url:
            return
        await self._ready.wait()
        payload = json.dumps({"url": url, "type": 1}, ensure_ascii=False)
        payload = self._escape_single_quotes(payload)
        script = f"ubus call mediaplayer player_play_url '{payload}'"
        await self._open_xiaoai_server.run_shell(script, float(self._config.shell_timeout_ms))

    async def wait_forever(self) -> None:
        await self._ready.wait()
        await asyncio.Event().wait()
