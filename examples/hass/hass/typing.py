from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field, HttpUrl, model_validator


class HomeAssistantConfig(BaseModel):
    url: HttpUrl
    access_token: str
    agent_id: str = "home_assistant"
    assistant_entity_id: Optional[str] = None
    language: Optional[str] = None
    conversation_id: Optional[str] = None
    timeout_seconds: float = 2.5

    @model_validator(mode="after")
    def _normalize_agent_id(self):
        if self.assistant_entity_id:
            self.agent_id = self.assistant_entity_id
        return self


class XiaoAiConfig(BaseModel):
    tts_blocking: bool = False
    shell_timeout_ms: int = 10 * 60 * 1000
    interrupt_on_new_input: bool = True
    interrupt_command: str = "ubus call mibrain ai_service '{\"nlp\":1,\"nlp_text\":\"\"}'"
    continuous_conversation_enabled: bool = True
    session_idle_timeout_seconds: int = 15
    session_end_keywords: list[str] = Field(
        default_factory=lambda: ["再见", "拜拜", "滚", "退下"]
    )
    client_ip_area_mapping: dict[str, str] = Field(default_factory=dict)


class RuntimeConfig(BaseModel):
    concurrency: int = 4
    log_level: str = "INFO"
    persist_state_path: str = "state.json"


class VoiceConfig(BaseModel):
    enabled: bool = False
    mode: Literal["record_vad_pipeline"] = "record_vad_pipeline"
    vad_aggressiveness: int = 2
    min_silence_ms: int = 800
    max_utterance_ms: int = 15000
    sample_rate: int = 16000


class AppConfig(BaseModel):
    homeassistant: HomeAssistantConfig
    xiaoai: XiaoAiConfig = Field(default_factory=XiaoAiConfig)
    runtime: RuntimeConfig = Field(default_factory=RuntimeConfig)
    voice: VoiceConfig = Field(default_factory=VoiceConfig)


class AssistantReply(BaseModel):
    speech: str
    continue_conversation: bool = False
    conversation_id: Optional[str] = None
    raw: dict = Field(default_factory=dict)


class RecognizedSpeechInput(BaseModel):
    text: str
    client_ip: Optional[str] = None
