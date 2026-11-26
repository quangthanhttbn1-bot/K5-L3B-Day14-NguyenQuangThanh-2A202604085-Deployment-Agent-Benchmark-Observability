# Deployment Information

## Public URL
https://agent-production-fceb976e.up.railway.app

## Platform
Railway: project `powerful-harmony`, environment `production`, 2 service:

| Service | Nguồn | Vai trò |
|---------|-------|---------|
| `agent` | `06-lab-complete/` (upload bằng `railway up . --path-as-root --service agent`), build theo `railway.toml` → `Dockerfile` | Agent Part 6, healthcheck `/health` |
| `Redis` | Database template Redis của Railway | Rate limit + cost guard; agent nối qua mạng private (`REDIS_URL=${{Redis.REDIS_URL}}`) |

## Test Commands

Đặt `BASE` là URL ở trên và `AGENT_API_KEY` là key đã đặt trên Railway (key không ghi trong repo).

### Tự kiểm CP6 (chỉ in mã HTTP)
```bash
curl -sS -o /dev/null -w '%{http_code}\n' "$BASE/health"     # 200
curl -sS -o /dev/null -w '%{http_code}\n' "$BASE/ready"      # 200
curl -sS -o /dev/null -w '%{http_code}\n' -X POST "$BASE/ask" -H 'Content-Type: application/json' -d '{"question":"Hello"}'   # 401
curl -sS -o /dev/null -w '%{http_code}\n' -X POST "$BASE/ask" -H 'Content-Type: application/json' -H "X-API-Key: $AGENT_API_KEY" -d '{"question":"Hello"}'   # 200
```

Kết quả (2026-11-26):
```text
200
200
401
200
```

### Health Check
```bash
curl https://agent-production-fceb976e.up.railway.app/health
# {"status":"ok","environment":"production","uptime_seconds":27.6}

curl https://agent-production-fceb976e.up.railway.app/ready
# {"status":"ready"}          <- Redis trên Railway kết nối được
```

### API Test (with authentication)
```bash
curl -X POST https://agent-production-fceb976e.up.railway.app/ask \
  -H "X-API-Key: $AGENT_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"user_id": "test", "question": "What is deployment?"}'
# {"question":"What is deployment?","answer":"Deployment là quá trình đưa code từ máy bạn lên server để người khác dùng được.","usage":{"input_tokens":4,"output_tokens":19,"cost_usd":1.2e-05}}
```

### Rate limit trên cloud (RATE_LIMIT_PER_MINUTE mặc định 10)
```text
200 200 200 200 200 200 200 200 429 429 429 429     <- 2 request trước đó + 8 = 10/phút
HTTP/1.1 429 Too Many Requests
retry-after: 44
```

### Script chấm với URL public
```text
$ python check_production_ready.py --static-only --public-url https://agent-production-fceb976e.up.railway.app
✅ Public URL: GET https://agent-production-fceb976e.up.railway.app/health → 200
```

## Environment Variables Set

Đặt trên Railway (service `agent` → Variables), không ghi trong code hay repo:

| Biến | Giá trị |
|------|---------|
| `AGENT_API_KEY` | key ngẫu nhiên 43 ký tự (`secrets.token_urlsafe(32)`), đặt bằng `railway variable set AGENT_API_KEY --stdin` |
| `REDIS_URL` | `${{Redis.REDIS_URL}}`: tham chiếu biến của service Redis |
| `ENVIRONMENT` | `production` |
| `LOG_LEVEL` | `INFO` |
| `PORT` | không tự đặt: Railway cấp, `CMD` trong Dockerfile đọc `${PORT:-8000}` |

`RATE_LIMIT_PER_MINUTE`, `DAILY_BUDGET_USD`, `MONTHLY_BUDGET_USD` dùng mặc định trong `app/config.py` (10, 1.0, 10.0).

## Screenshots
- [Deployment dashboard](screenshots/dashboard.png)
- [Service running](screenshots/running.png)
- [Test results](screenshots/test.png)
