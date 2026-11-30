from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_ROOT = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    port: int = 3000
    app_env: str = "development"  # development | test | production
    auto_create_schema: bool | None = None
    jwt_auth_enabled: bool = False
    jwt_secret: str = "change-me-production-jwt-secret"
    jwt_expires_in: str = "30m"
    refresh_token_days: int = 7
    # 逗号分隔白名单；开发可用 *；生产必须显式配置
    cors_origins: str = "*"

    database_url: str = f"sqlite:///{(BACKEND_ROOT / 'contract_review.db').as_posix()}"

    llm_base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    llm_api_key: str = ""
    llm_model: str = "qwen-plus"
    llm_timeout_ms: int = 90000

    # 企业级默认向量化架构：BGE 服务化接入；要求服务暴露 OpenAI-compatible embeddings 接口。
    # 本地开发无 key 时仍可按 allow_llm_mock_effective 走关键词/伪向量回退。
    embedding_provider: str = "bge-service"
    embedding_base_url: str = "http://localhost:8001/v1"
    embedding_api_key: str = ""
    embedding_model: str = "BAAI/bge-m3"
    embedding_dim: int = 1024

    rerank_provider: str = "bge-reranker"
    rerank_base_url: str = ""
    rerank_api_key: str = ""
    rerank_model: str = "BAAI/bge-reranker-v2-m3"
    rerank_timeout_sec: float = 20.0

    vector_store: str = "local"
    milvus_address: str = "localhost:19530"
    milvus_collection: str = "contract_review_knowledge"

    storage_provider: str = "local"
    minio_endpoint: str = "127.0.0.1"
    minio_port: int = 9000
    minio_use_ssl: bool = False
    minio_access_key: str = "minioadmin"
    minio_secret_key: str = "minioadmin"
    minio_bucket: str = "contract-review"
    minio_required: bool = False

    onlyoffice_jwt_secret: str = "change-me-onlyoffice-jwt-secret"
    onlyoffice_url: str = "http://localhost:8081"
    # 逗号分隔，OnlyOffice 回调下载 URL 额外允许的主机（不含 scheme/port）
    onlyoffice_callback_allowlist: str = ""
    onlyoffice_callback_download_max_mb: int = 50
    onlyoffice_callback_download_timeout_sec: float = 15.0
    app_host: str = "http://localhost:3000"

    max_upload_mb: int = 20

    redis_url: str = ""
    use_celery: bool = False
    # None=按环境：开发/测试允许 mock，生产禁止
    allow_llm_mock: bool | None = None
    # 分析任务锁超时（秒），超时后启动回收为可重试失败
    analysis_job_lock_timeout_sec: int = 900
    # auto: 测试环境在请求内执行；开发/生产只入队，由 python -m app.workers.analysis_worker 领取
    analysis_executor: str = "auto"
    analysis_worker_poll_sec: float = 1.0
    # 单段送入模型的最大字数。超长合同按条款切开，不再截断后只审一段
    review_chunk_max_chars: int = 3500

    # 登录防护
    login_max_failures: int = 5
    login_lock_minutes: int = 15
    login_rate_limit_per_minute: int = 20
    # None=生产禁止默认弱口令；开发/测试允许
    allow_default_admin_password: bool | None = None
    # 生产首次接管：用该口令登录 admin 时写入新哈希（用后请清空）
    bootstrap_admin_password: str = ""
    # 登录算术验证码：None=生产默认开启，开发/测试默认关闭
    login_captcha_enabled: bool | None = None

    knowledge_score_threshold: float = 0.6
    contract_chunk_max: int = 0
    data_dir: str = ""
    uploads_dir: str = str(BACKEND_ROOT / "uploads")

    @property
    def resolved_data_dir(self) -> Path:
        if self.data_dir:
            return Path(self.data_dir)
        return BACKEND_ROOT / "data"

    @property
    def sqlalchemy_url(self) -> str:
        url = self.database_url
        if url.startswith("postgres://"):
            return url.replace("postgres://", "postgresql+psycopg://", 1)
        if url.startswith("postgresql://") and "+psycopg" not in url:
            return url.replace("postgresql://", "postgresql+psycopg://", 1)
        return url

    @property
    def has_llm(self) -> bool:
        return bool(self.llm_api_key)

    @property
    def has_embedding(self) -> bool:
        return bool(self.embedding_api_key or self.llm_api_key)

    @property
    def should_auto_create_schema(self) -> bool:
        if self.auto_create_schema is not None:
            return bool(self.auto_create_schema)
        return self.app_env.lower() in {"development", "dev", "test", "local"}

    @property
    def is_production(self) -> bool:
        return self.app_env.lower() in {"production", "prod"}

    @property
    def analysis_executor_effective(self) -> str:
        """inline 在当前进程执行；worker 只入队。auto 在测试环境用 inline。"""
        mode = (self.analysis_executor or "auto").strip().lower()
        if mode == "inline":
            return "inline"
        if mode == "worker":
            return "worker"
        if self.app_env.lower() in {"test"}:
            return "inline"
        return "worker"

    @property
    def allow_llm_mock_effective(self) -> bool:
        """生产默认禁止 mock；开发/测试默认允许。可用 ALLOW_LLM_MOCK 覆盖。"""
        if self.allow_llm_mock is not None:
            return bool(self.allow_llm_mock)
        return not self.is_production

    @property
    def effective_jwt_auth_enabled(self) -> bool:
        """生产默认强制 JWT；开发可由 JWT_AUTH_ENABLED 控制。"""
        if self.is_production:
            return True
        return bool(self.jwt_auth_enabled)

    @property
    def allow_x_user_id_auth(self) -> bool:
        """仅开发/测试允许仅凭 X-User-ID 鉴权；生产禁止绕过 JWT。"""
        if self.is_production or self.effective_jwt_auth_enabled:
            return False
        return True

    @property
    def allow_default_admin_password_effective(self) -> bool:
        """生产默认禁止 admin123 等弱口令；开发/测试允许。"""
        if self.allow_default_admin_password is not None:
            return bool(self.allow_default_admin_password)
        return not self.is_production

    @property
    def login_captcha_enabled_effective(self) -> bool:
        if self.login_captcha_enabled is not None:
            return bool(self.login_captcha_enabled)
        return self.is_production

    @property
    def cors_origin_list(self) -> list[str]:
        raw = (self.cors_origins or "").strip()
        if not raw:
            return ["http://localhost:5173", "http://127.0.0.1:5173"] if self.is_production else ["*"]
        if raw == "*":
            if self.is_production:
                # 生产拒绝全开放，回退到本机前端常见源
                return ["http://localhost:5173", "http://127.0.0.1:5173", "http://localhost:8080"]
            return ["*"]
        return [item.strip() for item in raw.split(",") if item.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
