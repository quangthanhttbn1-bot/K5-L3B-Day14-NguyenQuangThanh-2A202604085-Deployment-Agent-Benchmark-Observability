"""
Production AI Agent — Part 6 Final Project

Chạy:   uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 2
Chấm:   python check_production_ready.py
"""
import json
import logging
import sys
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone

import redis
from fastapi import Depends, FastAPI, HTTPException, Request
from pydantic import BaseModel, Field

from app.auth import verify_api_key
from app.config import settings
from app.cost_guard import check_budget, estimate_tokens, record_cost
from app.rate_limiter import check_rate_limit
from app.redis_client import r, redis_healthy
from utils.mock_llm import ask as llm_ask


# ── Structured logging: mỗi dòng log là 1 JSON object ──────────────────────
_STD_ATTRS = set(vars(logging.LogRecord("", 0, "", 0, "", (), None))) | {"message", "asctime"}


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "ts": datetime.fromtimestamp(record.created, timezone.utc).isoformat(timespec="milliseconds"),
            "lvl": record.levelname,
            "logger": record.name,
            "event": record.getMessage(),
        }
        # Các field truyền qua extra={...}
        entry.update({k: v for k, v in vars(record).items() if k not in _STD_ATTRS})
        if record.exc_info:
            entry["exc"] = self.formatException(record.exc_info)
        return json.dumps(entry, ensure_ascii=False, default=str)


def _setup_logging() -> logging.Logger:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    log = logging.getLogger("agent")
    log.handlers[:] = [handler]
    log.setLevel(settings.log_level)
    log.propagate = False  # không đi qua root logger / handler của uvicorn
    return log


logger = _setup_logging()


# ── Lifespan: startup / graceful shutdown ─────────────────────────────────
# uvicorn tự xử lý SIGTERM: ngừng nhận kết nối mới, chờ request đang chạy xong,
# rồi chạy phần sau `yield`. Vì vậy không tự đăng ký signal handler (dễ đè mất
# handler của uvicorn khiến process không bao giờ thoát); chỉ dọn dẹp ở đây.
@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("startup", extra={"environment": settings.environment,
                                  "redis_ok": redis_healthy(),
                                  "rate_limit_per_minute": settings.rate_limit_per_minute})
    yield
    logger.info("shutdown", extra={"reason": "SIGTERM / server stop, in-flight requests drained"})
    try:
        r.close()
    except Exception:
        pass


app = FastAPI(title="Production AI Agent", version="1.0.0", lifespan=lifespan)
_started = time.time()


@app.middleware("http")
async def log_requests(request: Request, call_next):
    request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:12]
    start = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        logger.exception("unhandled_error", extra={"path": request.url.path, "request_id": request_id})
        raise
    response.headers["X-Request-ID"] = request_id
    logger.info("request", extra={
        "method": request.method,
        "path": request.url.path,
        "status": response.status_code,
        "ms": round((time.perf_counter() - start) * 1000, 1),
        "request_id": request_id,
    })
    return response


class AskRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=2000)
    user_id: str | None = Field(default=None, max_length=100)


@app.get("/")
def root():
    return {"service": "production-ai-agent", "endpoints": ["/health", "/ready", "POST /ask"]}


@app.get("/health")
def health():
    """Liveness: process còn chạy là 200. KHÔNG phụ thuộc Redis — Redis chết mà /health
    fail thì platform restart container liên tục, trong khi restart không sửa được Redis."""
    return {"status": "ok", "environment": settings.environment,
            "uptime_seconds": round(time.time() - _started, 1)}


@app.get("/ready")
def ready():
    """Readiness: chỉ nhận traffic khi Redis (rate limit + cost guard) dùng được."""
    if not redis_healthy():
        raise HTTPException(status_code=503, detail="Not ready: Redis unavailable")
    return {"status": "ready"}


@app.post("/ask")
def ask(body: AskRequest, api_key: str = Depends(verify_api_key)):
    check_rate_limit(api_key)   # 429
    check_budget()              # 402
    answer = llm_ask(body.question)
    input_tokens, output_tokens = estimate_tokens(body.question), estimate_tokens(answer)
    try:
        cost = round(record_cost(input_tokens, output_tokens), 8)
    except redis.RedisError:
        # LLM đã trả lời: vẫn trả response, nhưng ghi log để đối soát chi phí
        cost = None
        logger.error("cost_record_failed", extra={"input_tokens": input_tokens,
                                                  "output_tokens": output_tokens})
    logger.info("llm_call", extra={"user_id": body.user_id, "input_tokens": input_tokens,
                                   "output_tokens": output_tokens, "cost_usd": cost})
    return {"question": body.question, "answer": answer,
            "usage": {"input_tokens": input_tokens, "output_tokens": output_tokens, "cost_usd": cost}}
