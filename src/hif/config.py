"""HIF runtime configuration loaded from environment variables."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

from hif.provider_catalog import credential_env_map
from hif.resources import recommended_parallelism

load_dotenv(override=False)



# Multi-provider starter catalog, checked against public model listings on 2026-11-28.
# Pinned IDs are preferred over moving aliases so runs stay reproducible; review this list
# whenever a provider ships a new generation. Only providers with configured credentials
# are activated automatically.
DEFAULT_MODEL_POOL: tuple[str, ...] = (
    "openai/gpt-6-luna",
    "openai/gpt-6.2-sol",
    "openai/gpt-6.2-astra",
    "anthropic/claude-haiku-5-5",
    "anthropic/claude-sonnet-5-5",
    "anthropic/claude-opus-5-5",
    "gemini/gemini-3.5-flash-lite",
    "gemini/gemini-3.8-flash",
    "gemini/gemini-4-hydrogen",
    "gemini/gemini-4-neon",
    "gemini/gemini-4-carbon",
    "gemini/gemini-4-argon",
    "mistral/mistral-small-latest",
    "mistral/mistral-large-latest",
    "deepseek/deepseek-flash",
    "deepseek/deepseek-v4-pro",
    "moonshot/kimi-k3.1-pro",
    "dashscope/qwen4-max",
    "dashscope/qwen3.8-flash",
    "xai/grok-4.7",
    "zai/glm-5.3",
    "minimax/MiniMax-M3.1-Flash",
)

_LIGHT = ("openai/gpt-6-luna", "gemini/gemini-3.5-flash-lite", "mistral/mistral-small-latest",
          "deepseek/deepseek-flash", "anthropic/claude-haiku-5-5", "dashscope/qwen3.8-flash",
          "minimax/MiniMax-M3.1-Flash")
_CODING = ("openai/gpt-6.2-sol", "anthropic/claude-sonnet-5-5", "deepseek/deepseek-v4-pro",
           "gemini/gemini-3.8-flash", "dashscope/qwen4-max", "moonshot/kimi-k3.1-pro",
           "zai/glm-5.3")
_STRONG = ("openai/gpt-6.2-astra", "anthropic/claude-opus-5-5", "gemini/gemini-4-hydrogen",
           "mistral/mistral-large-latest", "deepseek/deepseek-v4-pro")

DEFAULT_TASK_MODEL_PREFERENCES: dict[str, tuple[str, ...]] = {
    "analysis": _LIGHT,
    "research": ("gemini/gemini-3.8-flash", "openai/gpt-6.2-sol", "anthropic/claude-sonnet-5-5",
                 "deepseek/deepseek-v4-pro", "dashscope/qwen4-max", "moonshot/kimi-k3.1-pro",
                 "xai/grok-4.7"),
    "coding": _CODING,
    "testing": _LIGHT,
    "review": _STRONG,
    "documentation": ("openai/gpt-6-luna", "anthropic/claude-sonnet-5-5",
                      "mistral/mistral-small-latest", "gemini/gemini-3.8-flash"),
    "architecture": _STRONG,
    "infrastructure": ("openai/gpt-6.2-sol", "anthropic/claude-sonnet-5-5",
                       "gemini/gemini-3.8-flash"),
    "security": _STRONG,
    "general": _LIGHT,
}

_PROVIDER_CREDENTIALS: dict[str, tuple[str, ...]] = {
    "openai": ("OPENAI_API_KEY",),
    "anthropic": ("ANTHROPIC_API_KEY",),
    "gemini": ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
    "deepseek": ("DEEPSEEK_API_KEY",),
    "moonshot": ("MOONSHOT_API_KEY",),
    "dashscope": ("DASHSCOPE_API_KEY",),
    "xai": ("XAI_API_KEY",),
    "zai": ("ZAI_API_KEY",),
    "minimax": ("MINIMAX_API_KEY",),
    "mistral": ("MISTRAL_API_KEY",),
    "groq": ("GROQ_API_KEY",),
    "openrouter": ("OPENROUTER_API_KEY",),
}
# Every single-key provider of the catalog can be auto-activated as well.
for _provider_id, _env_names in credential_env_map().items():
    _PROVIDER_CREDENTIALS.setdefault(_provider_id, _env_names)


def _default_models_for_configured_providers() -> tuple[str, ...]:
    """Activate starter models only for providers with a configured API key."""
    enabled = {
        provider
        for provider, env_names in _PROVIDER_CREDENTIALS.items()
        if any(os.getenv(name, "").strip() for name in env_names)
    }
    return tuple(
        model for model in DEFAULT_MODEL_POOL
        if model.split("/", 1)[0] in enabled
    )


def _default_task_preferences(
    active_models: tuple[str, ...],
) -> dict[str, tuple[str, ...]]:
    active = set(active_models)
    return {
        task_type: tuple(model for model in models if model in active)
        for task_type, models in DEFAULT_TASK_MODEL_PREFERENCES.items()
        if any(model in active for model in models)
    }


def default_database_path() -> Path:
    """Return a per-user path shared by every project on this machine."""
    if os.getenv("LOCALAPPDATA"):
        root = Path(os.environ["LOCALAPPDATA"])
    elif os.getenv("XDG_DATA_HOME"):
        root = Path(os.environ["XDG_DATA_HOME"])
    else:
        root = Path.home() / ".local" / "share"
    return root / "HIF" / "hif.sqlite3"


def _parse_csv(value: str | None) -> tuple[str, ...]:
    return tuple(part.strip() for part in (value or "").split(",") if part.strip())


def _parse_json_int_map(value: str | None, setting: str) -> dict[str, int]:
    if not value:
        return {}
    try:
        raw = json.loads(value)
    except json.JSONDecodeError as exc:
        raise ValueError(f"{setting} must contain valid JSON.") from exc
    if not isinstance(raw, dict):
        raise ValueError(f"{setting} must be a JSON object.")
    result: dict[str, int] = {}
    for key, amount in raw.items():
        if not isinstance(key, str) or not isinstance(amount, int) or amount <= 0:
            raise ValueError(f"{setting} values must be positive integers.")
        result[key] = amount
    return result


def _parse_json_model_map(value: str | None) -> dict[str, tuple[str, ...]]:
    if not value:
        return {}
    try:
        raw = json.loads(value)
    except json.JSONDecodeError as exc:
        raise ValueError("HIF_TASK_MODEL_PREFERENCES must contain valid JSON.") from exc
    if not isinstance(raw, dict):
        raise ValueError("HIF_TASK_MODEL_PREFERENCES must be a JSON object.")
    result: dict[str, tuple[str, ...]] = {}
    for task_type, models in raw.items():
        if not isinstance(task_type, str) or not isinstance(models, list):
            raise ValueError("Task model preferences must map task types to model lists.")
        result[task_type] = tuple(
            str(model).strip() for model in models if str(model).strip()
        )
    return result


@dataclass(frozen=True)
class Settings:
    database_path: Path = field(default_factory=default_database_path)
    execution_profile: str = "auto"
    model_pool: tuple[str, ...] = field(default_factory=tuple)
    planner_model: str | None = None
    task_model_preferences: dict[str, tuple[str, ...]] = field(default_factory=dict)
    max_parallel_tasks: int = 4
    max_provider_parallel: int = 3
    max_local_threads: int = 2
    max_local_processes: int = 1
    local_task_memory_mb: int = 512
    usage_fallback_threshold: float = 0.80
    usage_window_hours: int = 168
    default_model_token_budget: int = 250_000
    model_token_budgets: dict[str, int] = field(default_factory=dict)
    max_output_tokens_per_task: int = 1800
    request_timeout_seconds: int = 120
    max_context_chars: int = 16_000
    session_max_tokens: int = 500_000
    session_max_calls: int = 100
    session_max_cost_usd: float | None = None
    session_loop_repeat_limit: int = 3
    cpu_pressure_threshold: float = 85.0
    memory_pressure_threshold: float = 88.0
    min_free_memory_mb: int = 1536
    resource_aware_scheduling: bool = True
    gateway_api_key: str | None = None
    gateway_host: str = "127.0.0.1"
    gateway_port: int = 8765
    gateway_rate_limit_per_minute: int = 60
    gateway_max_request_bytes: int = 65536
    gateway_tls_certfile: Path | None = None
    gateway_tls_keyfile: Path | None = None
    gateway_behind_tls_proxy: bool = False
    gateway_allowed_hosts: tuple[str, ...] = field(default_factory=tuple)
    gateway_allowed_origins: tuple[str, ...] = field(default_factory=tuple)
    gateway_oauth_issuer_url: str | None = None
    gateway_oauth_resource_url: str | None = None
    gateway_oauth_audience: str | None = None
    gateway_oauth_jwks_url: str | None = None
    gateway_oauth_required_scopes: tuple[str, ...] = field(default_factory=tuple)
    gateway_oauth_algorithms: tuple[str, ...] = ("RS256",)
    gateway_oauth_allowed_client_ids: tuple[str, ...] = field(default_factory=tuple)

    @classmethod
    def from_env(cls) -> "Settings":
        profile = os.getenv("HIF_EXECUTION_PROFILE", "auto").strip().lower()
        if profile not in {"auto", "browser", "small", "standard", "server"}:
            raise ValueError("HIF_EXECUTION_PROFILE must be auto, browser, small, standard or server.")
        profile_defaults = {
            "browser": {"parallel": 1, "provider_parallel": 1, "threads": 1, "processes": 1, "memory_mb": 256, "timeout": 60, "context": 6000, "output": 900, "reserve_mb": 768},
            "small": {"parallel": 1, "provider_parallel": 1, "threads": 1, "processes": 1, "memory_mb": 256, "timeout": 75, "context": 8000, "output": 1100, "reserve_mb": 1024},
            "standard": {"parallel": recommended_parallelism(), "provider_parallel": 3, "threads": 2, "processes": 1, "memory_mb": 512, "timeout": 120, "context": 16000, "output": 1800, "reserve_mb": 1536},
            "server": {"parallel": min(8, recommended_parallelism()), "provider_parallel": 4, "threads": 2, "processes": 1, "memory_mb": 768, "timeout": 180, "context": 24000, "output": 2400, "reserve_mb": 2048},
        }
        defaults = profile_defaults.get(profile, profile_defaults["standard"])
        try:
            threshold = float(os.getenv("HIF_USAGE_FALLBACK_THRESHOLD", "0.80"))
            parallel = int(os.getenv("HIF_MAX_PARALLEL_TASKS", str(defaults["parallel"])))
            provider_parallel = int(os.getenv("HIF_MAX_PROVIDER_PARALLEL", str(defaults["provider_parallel"])))
            local_threads = int(os.getenv("HIF_MAX_LOCAL_THREADS", str(defaults["threads"])))
            local_processes = int(os.getenv("HIF_MAX_LOCAL_PROCESSES", str(defaults["processes"])))
            local_task_memory = int(os.getenv("HIF_LOCAL_TASK_MEMORY_MB", str(defaults["memory_mb"])))
            window = int(os.getenv("HIF_USAGE_WINDOW_HOURS", "168"))
            default_budget = int(os.getenv("HIF_DEFAULT_MODEL_TOKEN_BUDGET", "250000"))
            max_output = int(os.getenv("HIF_MAX_OUTPUT_TOKENS_PER_TASK", str(defaults["output"])))
            timeout = int(os.getenv("HIF_REQUEST_TIMEOUT_SECONDS", str(defaults["timeout"])))
            max_context = int(os.getenv("HIF_MAX_CONTEXT_CHARS", str(defaults["context"])))
            session_tokens = int(os.getenv("HIF_SESSION_MAX_TOKENS", "500000"))
            session_calls = int(os.getenv("HIF_SESSION_MAX_CALLS", "100"))
            session_loops = int(os.getenv("HIF_SESSION_LOOP_REPEAT_LIMIT", "3"))
            raw_cost = os.getenv("HIF_SESSION_MAX_COST_USD", "").strip()
            session_cost = float(raw_cost) if raw_cost else None
            cpu_threshold = float(os.getenv("HIF_CPU_PRESSURE_THRESHOLD", "85"))
            memory_threshold = float(os.getenv("HIF_MEMORY_PRESSURE_THRESHOLD", "88"))
            min_free = int(os.getenv("HIF_MIN_FREE_MEMORY_MB", str(defaults["reserve_mb"])))
            gateway_port = int(os.getenv("HIF_GATEWAY_PORT", "8765"))
            gateway_rate_limit = int(os.getenv("HIF_GATEWAY_RATE_LIMIT_PER_MINUTE", "60"))
            gateway_max_bytes = int(os.getenv("HIF_GATEWAY_MAX_REQUEST_BYTES", "65536"))
        except ValueError as exc:
            raise ValueError("Invalid numeric HIF setting.") from exc

        positive = {
            "HIF_MAX_PARALLEL_TASKS": parallel,
            "HIF_MAX_PROVIDER_PARALLEL": provider_parallel,
            "HIF_MAX_LOCAL_THREADS": local_threads,
            "HIF_MAX_LOCAL_PROCESSES": local_processes,
            "HIF_LOCAL_TASK_MEMORY_MB": local_task_memory,
            "HIF_USAGE_WINDOW_HOURS": window,
            "HIF_DEFAULT_MODEL_TOKEN_BUDGET": default_budget,
            "HIF_MAX_OUTPUT_TOKENS_PER_TASK": max_output,
            "HIF_REQUEST_TIMEOUT_SECONDS": timeout,
            "HIF_MAX_CONTEXT_CHARS": max_context,
            "HIF_SESSION_MAX_TOKENS": session_tokens,
            "HIF_SESSION_MAX_CALLS": session_calls,
            "HIF_SESSION_LOOP_REPEAT_LIMIT": session_loops,
            "HIF_MIN_FREE_MEMORY_MB": min_free,
            "HIF_GATEWAY_PORT": gateway_port,
            "HIF_GATEWAY_RATE_LIMIT_PER_MINUTE": gateway_rate_limit,
            "HIF_GATEWAY_MAX_REQUEST_BYTES": gateway_max_bytes,
        }
        for name, value in positive.items():
            if value < 1:
                raise ValueError(f"{name} must be greater than zero.")
        if not 0.10 <= threshold <= 1.0:
            raise ValueError("HIF_USAGE_FALLBACK_THRESHOLD must be between 0.10 and 1.0.")
        if gateway_rate_limit < 1 or gateway_max_bytes < 1024:
            raise ValueError("Gateway rate limit must be positive and request size at least 1024 bytes.")
        if not 1 <= gateway_port <= 65535:
            raise ValueError("HIF_GATEWAY_PORT must be between 1 and 65535.")

        oauth_values = (
            os.getenv("HIF_GATEWAY_OAUTH_ISSUER_URL", "").strip(),
            os.getenv("HIF_GATEWAY_OAUTH_RESOURCE_URL", "").strip(),
            os.getenv("HIF_GATEWAY_OAUTH_AUDIENCE", "").strip(),
            os.getenv("HIF_GATEWAY_OAUTH_JWKS_URL", "").strip(),
        )
        oauth_scopes = _parse_csv(os.getenv("HIF_GATEWAY_OAUTH_REQUIRED_SCOPES"))
        oauth_enabled = any(oauth_values) or bool(oauth_scopes)
        if oauth_enabled and (not all(oauth_values) or not oauth_scopes):
            raise ValueError(
                "OAuth gateway requires issuer URL, resource URL, audience, JWKS URL "
                "and at least one required scope."
            )
        if oauth_enabled and not (
            oauth_values[0].startswith("https://")
            and oauth_values[1].startswith("https://")
            and oauth_values[3].startswith("https://")
        ):
            raise ValueError("OAuth issuer, resource and JWKS URLs must use HTTPS.")

        database_setting = os.getenv("HIF_DATABASE_PATH", "").strip()
        database_path = (
            Path(database_setting).expanduser()
            if database_setting
            else default_database_path()
        )

        configured_pool = os.getenv("HIF_MODEL_POOL", "").strip()
        model_pool = (
            _parse_csv(configured_pool)
            if configured_pool
            else _default_models_for_configured_providers()
        )
        configured_preferences = os.getenv("HIF_TASK_MODEL_PREFERENCES", "").strip()
        task_preferences = (
            _parse_json_model_map(configured_preferences)
            if configured_preferences
            else _default_task_preferences(model_pool)
        )

        return cls(
            database_path=database_path,
            execution_profile=profile,
            model_pool=model_pool,
            planner_model=os.getenv("HIF_PLANNER_MODEL") or None,
            task_model_preferences=task_preferences,
            max_parallel_tasks=parallel,
            max_provider_parallel=provider_parallel,
            max_local_threads=local_threads,
            max_local_processes=local_processes,
            local_task_memory_mb=local_task_memory,
            usage_fallback_threshold=threshold,
            usage_window_hours=window,
            default_model_token_budget=default_budget,
            model_token_budgets=_parse_json_int_map(
                os.getenv("HIF_MODEL_TOKEN_BUDGETS"), "HIF_MODEL_TOKEN_BUDGETS"
            ),
            max_output_tokens_per_task=max_output,
            request_timeout_seconds=timeout,
            max_context_chars=max_context,
            session_max_tokens=session_tokens,
            session_max_calls=session_calls,
            session_max_cost_usd=session_cost,
            session_loop_repeat_limit=session_loops,
            cpu_pressure_threshold=cpu_threshold,
            memory_pressure_threshold=memory_threshold,
            min_free_memory_mb=min_free,
            resource_aware_scheduling=os.getenv("HIF_RESOURCE_AWARE", "true").lower()
            not in {"0", "false", "no"},
            gateway_api_key=os.getenv("HIF_GATEWAY_API_KEY") or None,
            gateway_host=os.getenv("HIF_GATEWAY_HOST", "127.0.0.1"),
            gateway_port=gateway_port,
            gateway_rate_limit_per_minute=gateway_rate_limit,
            gateway_max_request_bytes=gateway_max_bytes,
            gateway_tls_certfile=Path(os.environ["HIF_GATEWAY_TLS_CERTFILE"]).expanduser()
            if os.getenv("HIF_GATEWAY_TLS_CERTFILE") else None,
            gateway_tls_keyfile=Path(os.environ["HIF_GATEWAY_TLS_KEYFILE"]).expanduser()
            if os.getenv("HIF_GATEWAY_TLS_KEYFILE") else None,
            gateway_behind_tls_proxy=os.getenv("HIF_GATEWAY_BEHIND_TLS_PROXY", "").strip().lower()
            in {"1", "true", "yes", "on"},
            gateway_allowed_hosts=_parse_csv(os.getenv("HIF_GATEWAY_ALLOWED_HOSTS")),
            gateway_allowed_origins=_parse_csv(os.getenv("HIF_GATEWAY_ALLOWED_ORIGINS")),
            gateway_oauth_issuer_url=os.getenv("HIF_GATEWAY_OAUTH_ISSUER_URL") or None,
            gateway_oauth_resource_url=os.getenv("HIF_GATEWAY_OAUTH_RESOURCE_URL") or None,
            gateway_oauth_audience=os.getenv("HIF_GATEWAY_OAUTH_AUDIENCE") or None,
            gateway_oauth_jwks_url=os.getenv("HIF_GATEWAY_OAUTH_JWKS_URL") or None,
            gateway_oauth_required_scopes=oauth_scopes,
            gateway_oauth_algorithms=_parse_csv(
                os.getenv("HIF_GATEWAY_OAUTH_ALGORITHMS", "RS256")
            ),
            gateway_oauth_allowed_client_ids=_parse_csv(
                os.getenv("HIF_GATEWAY_OAUTH_ALLOWED_CLIENT_IDS")
            ),
        )

    def get_models(self) -> tuple[str, ...]:
        if not self.model_pool:
            raise RuntimeError(
                "No active model configured. Set an API key for one of the providers listed by "
                "`hif providers` (for example MISTRAL_API_KEY or OPENAI_API_KEY), enable a local "
                "runtime with HIF_ENABLE_OLLAMA=true and HIF_MODEL_POOL=ollama/<model>, or set "
                "HIF_MODEL_POOL explicitly. See .env.example and docs/PROVIDERS.md."
            )
        return self.model_pool

    def token_budget_for(self, model: str) -> int:
        return self.model_token_budgets.get(model, self.default_model_token_budget)
