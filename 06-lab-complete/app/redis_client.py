"""
Kết nối Redis dùng chung cho rate limiter và cost guard.

  • Đọc REDIS_URL từ config
  • redis.from_url() chỉ tạo connection pool, chưa kết nối: app vẫn khởi động
    được khi Redis chưa sẵn sàng
  • Timeout ngắn để /ready và /ask trả lỗi nhanh khi Redis chết, không treo request
"""
import redis

from app.config import settings

r = redis.from_url(
    settings.redis_url,
    decode_responses=True,
    socket_connect_timeout=1,
    socket_timeout=1,   # lệnh Redis bình thường < 1 ms; Redis chết thì fail sau ~1-2s, không treo
)


def redis_healthy() -> bool:
    """Dùng cho GET /ready: Redis không kết nối được → False."""
    try:
        return bool(r.ping())
    except redis.RedisError:
        return False
