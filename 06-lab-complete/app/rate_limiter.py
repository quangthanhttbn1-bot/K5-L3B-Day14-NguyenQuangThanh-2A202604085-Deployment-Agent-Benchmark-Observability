"""
Rate limiting (tiêu chí 7).

  • Mỗi API key tối đa RATE_LIMIT_PER_MINUTE request trong 60 giây (sliding window)
  • Vượt giới hạn → HTTP 429 kèm header Retry-After
  • State lưu trong Redis (sorted set `rl:<hash key>`), nên mọi worker / instance
    dùng chung và vẫn còn sau khi restart agent

Bốn bước ZREMRANGEBYSCORE → ZCARD → ZADD → EXPIRE chạy trong MỘT Lua script, để
2 worker nhận request cùng lúc không cùng đọc thấy "còn 1 chỗ" rồi cùng lọt qua.
"""
import hashlib
import time
import uuid

import redis
from fastapi import HTTPException

from app.config import settings
from app.redis_client import r

WINDOW_SECONDS = 60

# KEYS[1] = key sorted set; ARGV = now_ms, window_ms, limit, member
# Trả về {được phép (1/0), số ms tới khi request cũ nhất rời cửa sổ}
_SLIDING_WINDOW = r.register_script("""
local now    = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local limit  = tonumber(ARGV[3])
redis.call('ZREMRANGEBYSCORE', KEYS[1], 0, now - window)
local count = redis.call('ZCARD', KEYS[1])
if count >= limit then
  local oldest = redis.call('ZRANGE', KEYS[1], 0, 0, 'WITHSCORES')
  local wait = window
  if oldest[2] then wait = tonumber(oldest[2]) + window - now end
  return {0, wait}
end
redis.call('ZADD', KEYS[1], now, ARGV[4])
redis.call('PEXPIRE', KEYS[1], window)
return {1, 0}
""")


def _bucket(key: str) -> str:
    # Không lưu API key dạng rõ trong Redis
    return "rl:" + hashlib.sha256(key.encode()).hexdigest()[:16]


def check_rate_limit(key: str) -> None:
    now_ms = int(time.time() * 1000)
    try:
        allowed, wait_ms = _SLIDING_WINDOW(
            keys=[_bucket(key)],
            args=[now_ms, WINDOW_SECONDS * 1000, settings.rate_limit_per_minute,
                  f"{now_ms}-{uuid.uuid4().hex}"],
        )
    except redis.RedisError:
        raise HTTPException(status_code=503, detail="Rate limiter unavailable (Redis)")
    if not allowed:
        retry_after = max(1, -(-int(wait_ms) // 1000))  # làm tròn lên, tối thiểu 1s
        raise HTTPException(
            status_code=429,
            detail=f"Rate limit exceeded: {settings.rate_limit_per_minute} requests / {WINDOW_SECONDS}s",
            headers={"Retry-After": str(retry_after)},
        )
