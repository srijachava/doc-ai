import os
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Settings:
    auth_mode: str = os.getenv("DOCINTEL_AUTH_MODE", "local")
    supabase_url: str = os.getenv("DOCINTEL_SUPABASE_URL", "")
    supabase_publishable_key: str = os.getenv("DOCINTEL_SUPABASE_PUBLISHABLE_KEY", "")
    public_origin: str = os.getenv("DOCINTEL_PUBLIC_ORIGIN", "")
    cookie_secure: bool = os.getenv("DOCINTEL_COOKIE_SECURE", "true").lower() == "true"
    max_active_libraries: int = int(os.getenv("DOCINTEL_MAX_ACTIVE_LIBRARIES", "8"))
    navigator_base_url: str = os.getenv(
        "DOCINTEL_NAVIGATOR_BASE_URL", "https://api.navigator.ai.ufl.edu/v1"
    )
    navigator_default_model: str = os.getenv(
        "DOCINTEL_NAVIGATOR_DEFAULT_MODEL", "gpt-oss-20b"
    )
    navigator_api_key_file: str = os.getenv(
        "DOCINTEL_NAVIGATOR_KEY_FILE", "data/runtime/secrets/navigator_api_key"
    )
    navigator_api_key: str = field(
        default_factory=lambda: os.getenv("NAVIGATOR_TOOLKIT_API_KEY", ""), repr=False
    )
    benchmark_report: str = os.getenv(
        "DOCINTEL_BENCHMARK_REPORT", "data/runtime/question-benchmark.json"
    )
    data_dir: str = os.getenv("DOCINTEL_DATA_DIR", "data")
    ollama_url: str = os.getenv("DOCINTEL_OLLAMA_URL", "http://localhost:18134")
    embedding_model: str = os.getenv("DOCINTEL_EMBEDDING_MODEL", "nomic-embed-text")
    generation_model: str = os.getenv("DOCINTEL_GENERATION_MODEL", "qwen3:8b")
    verification_model: str = os.getenv("DOCINTEL_VERIFICATION_MODEL", "")
    context_window: int = int(os.getenv("DOCINTEL_CONTEXT_WINDOW", "8192"))
    chroma_host: str = os.getenv("DOCINTEL_CHROMA_HOST", "")
    chroma_port: int = int(os.getenv("DOCINTEL_CHROMA_PORT", "8000"))
    reranker_model: str = os.getenv(
        "DOCINTEL_RERANKER_MODEL", "cross-encoder/ms-marco-MiniLM-L-6-v2"
    )
    min_relevance: float = float(os.getenv("DOCINTEL_MIN_RELEVANCE", "0.25"))
    max_upload_bytes: int = 20 * 1024 * 1024
