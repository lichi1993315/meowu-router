import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[2]

OUTPUT_DIR = BASE_DIR / "output"
ERROR_LOG_DIR = OUTPUT_DIR / "error_logs"
GAMEPLAY_TELEMETRY_DIR = Path(
    os.getenv("GAMEPLAY_TELEMETRY_DIR", str(BASE_DIR / "data" / "gameplay_telemetry"))
)

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
DEFAULT_LLM_PROVIDER = os.getenv("DEFAULT_LLM_PROVIDER", "gemini")
DEFAULT_LLM_MODEL = os.getenv("DEFAULT_LLM_MODEL", "gemini-3-flash-preview")
GEMINI_IMAGE_MODEL = os.getenv("GEMINI_IMAGE_MODEL", "gemini-3-pro-image-preview")
_gemini_base_url = os.getenv("GEMINI_BASE_URL", "").strip()
GEMINI_BASE_URL = (
    _gemini_base_url
    if _gemini_base_url
    else "https://generativelanguage.googleapis.com/v1beta/openai"
)
_gemini_sdk_url = os.getenv("GEMINI_SDK_URL", "").strip()
GEMINI_SDK_URL = (
    _gemini_sdk_url
    if _gemini_sdk_url
    else "https://generativelanguage.googleapis.com/v1beta"
)

# Text chat on the server's Gemini key goes through the Skywalk relay when a
# Skywalk key is set; image generation and embeddings stay on GEMINI_SDK_URL.
SKYWALK_GEMINI_API_KEY = os.getenv("SKYWALK_GEMINI_API_KEY", "").strip()
_skywalk_base_url = (
    os.getenv("SKYWALK_GEMINI_BASE_URL", "").strip() or "https://ai.skywalk.cloud"
).rstrip("/")
SKYWALK_GEMINI_BASE_URL = (
    _skywalk_base_url
    if _skywalk_base_url.endswith("/v1beta")
    else f"{_skywalk_base_url}/v1beta"
)
# xcodebest (OpenAI-compatible) takes precedence over Skywalk when its key is set.
# Use the direct line: the Cloudflare entry caps upstream waits at 100 s.
XCODEBEST_API_KEY = os.getenv("XCODEBEST_API_KEY", "").strip()
XCODEBEST_BASE_URL = (
    os.getenv("XCODEBEST_BASE_URL", "").strip() or "https://ovh.xcodebest.com/v1"
).rstrip("/")
# A relay call that errors or exceeds this many seconds is retried on Vertex.
TEXT_RELAY_TIMEOUT_SECONDS = float(
    os.getenv("TEXT_RELAY_TIMEOUT_SECONDS", "").strip()
    or os.getenv("SKYWALK_GEMINI_TIMEOUT_SECONDS", "").strip()
    or "4"
)

PORT = int(os.getenv("PORT", "8000"))
DB_PATH = os.getenv("DB_PATH", "/app/data/conversations.db")

# 通用可控响应缓存配置（独立 SQLite 文件，不与 conversations.db 争抢写锁）
RESPONSE_CACHE_DB_PATH = (
    os.getenv("RESPONSE_CACHE_DB_PATH", "").strip()
    or str(Path(DB_PATH).parent / "response_cache.db")
)
RESPONSE_CACHE_MAX_MEMORY = int(os.getenv("RESPONSE_CACHE_MAX_MEMORY", "2048"))
RESPONSE_CACHE_MAX_ROWS = int(os.getenv("RESPONSE_CACHE_MAX_ROWS", "20000"))
RESPONSE_CACHE_DEFAULT_TTL_SECONDS = int(os.getenv("RESPONSE_CACHE_DEFAULT_TTL_SECONDS", "604800"))
RESPONSE_CACHE_MAX_TTL_SECONDS = int(os.getenv("RESPONSE_CACHE_MAX_TTL_SECONDS", "2592000"))

R2_ENDPOINT = os.getenv("R2_ENDPOINT", "")
R2_ACCESS_KEY_ID = os.getenv("R2_ACCESS_KEY_ID", "")
R2_SECRET_ACCESS_KEY = os.getenv("R2_SECRET_ACCESS_KEY", "")
R2_BUCKET = os.getenv("R2_BUCKET", "meowu-island-photos")
R2_PUBLIC_URL = os.getenv("R2_PUBLIC_URL", "")
PHOTO_UPLOAD_DIR = os.getenv("PHOTO_UPLOAD_DIR", "/app/data/photos")
