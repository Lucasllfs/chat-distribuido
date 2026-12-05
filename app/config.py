"""Configuração por variáveis de ambiente (no cluster, vêm do ConfigMap)."""
import os
from dataclasses import dataclass, field


def _env(name, default, cast=str):
    return field(default_factory=lambda: cast(os.getenv(name, default)))


@dataclass
class Config:
    redis_url: str = _env("REDIS_URL", "redis://localhost:6379/0")
    history_size: int = _env("HISTORY_SIZE", "100", int)
    idempotency_ttl: int = _env("IDEMPOTENCY_TTL", "3600", int)
    presence_timeout: float = _env("PRESENCE_TIMEOUT", "30", float)
    sweep_interval: float = _env("SWEEP_INTERVAL", "2", float)
    keepalive_interval: float = _env("KEEPALIVE_INTERVAL", "15", float)
