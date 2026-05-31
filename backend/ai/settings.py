import os
from dataclasses import dataclass


@dataclass(frozen=True)
class AISettings:
  model: str = os.getenv("LANGGRAPH_MODEL", "qwen2.5:7b")
  embedding_model: str = os.getenv("OLLAMA_EMBED_MODEL", "nomic-embed-text")
  ollama_base_url: str = os.getenv("OLLAMA_BASE_URL", "http://ollama:11434")
  timeout_seconds: float = float(os.getenv("AI_REQUEST_TIMEOUT_SECONDS", "60"))
  enabled: bool = os.getenv("AI_ENABLED", "true").lower() == "true"
  required: bool = os.getenv("AI_REQUIRED", "false").lower() == "true"


settings = AISettings()
