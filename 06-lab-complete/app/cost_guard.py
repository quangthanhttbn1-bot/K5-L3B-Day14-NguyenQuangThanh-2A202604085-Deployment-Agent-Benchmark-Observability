"""
Cost guard (tiêu chí 8).

  • Cộng dồn chi phí LLM (tính theo token) vào Redis: một key theo ngày, một key theo tháng
  • Tổng chi phí đã đạt DAILY_BUDGET_USD hoặc MONTHLY_BUDGET_USD → HTTP 402
  • Key tự hết hạn (ngày: 2 ngày, tháng: 32 ngày), không cần job dọn dẹp
"""
from datetime import datetime, timezone

import redis
from fastapi import HTTPException

from app.config import settings
from app.redis_client import r

# Giá USD / 1K tokens (tham khảo gpt-4o-mini)
PRICE_INPUT_PER_1K = 0.00015
PRICE_OUTPUT_PER_1K = 0.0006

DAY_TTL = 2 * 24 * 3600
MONTH_TTL = 32 * 24 * 3600


def _keys() -> tuple[str, str]:
    now = datetime.now(timezone.utc)
    return f"cost:day:{now:%Y-%m-%d}", f"cost:month:{now:%Y-%m}"


def estimate_tokens(text: str) -> int:
    """Ước lượng thô ~4 ký tự / token (mock LLM không trả usage thật)."""
    return max(1, len(text) // 4)


def check_budget() -> None:
    """Gọi TRƯỚC khi gọi LLM. Hết budget → raise HTTPException(status_code=402)."""
    day_key, month_key = _keys()
    try:
        spent_day, spent_month = r.mget(day_key, month_key)
    except redis.RedisError:
        raise HTTPException(status_code=503, detail="Cost guard unavailable (Redis)")
    spent_day = float(spent_day or 0)
    spent_month = float(spent_month or 0)
    if spent_day >= settings.daily_budget_usd:
        raise HTTPException(status_code=402,
                            detail=f"Daily budget exhausted (${spent_day:.6f} / ${settings.daily_budget_usd})")
    if spent_month >= settings.monthly_budget_usd:
        raise HTTPException(status_code=402,
                            detail=f"Monthly budget exhausted (${spent_month:.6f} / ${settings.monthly_budget_usd})")


def record_cost(input_tokens: int, output_tokens: int) -> float:
    """Gọi SAU khi gọi LLM. Cộng chi phí của request vào tổng, trả về chi phí request."""
    cost = input_tokens / 1000 * PRICE_INPUT_PER_1K + output_tokens / 1000 * PRICE_OUTPUT_PER_1K
    day_key, month_key = _keys()
    pipe = r.pipeline()  # MULTI/EXEC: 4 lệnh đi một lượt, áp dụng cùng lúc
    pipe.incrbyfloat(day_key, cost)
    pipe.expire(day_key, DAY_TTL)
    pipe.incrbyfloat(month_key, cost)
    pipe.expire(month_key, MONTH_TTL)
    pipe.execute()  # lỗi Redis (RedisError) để main.py bắt và ghi log
    return cost
