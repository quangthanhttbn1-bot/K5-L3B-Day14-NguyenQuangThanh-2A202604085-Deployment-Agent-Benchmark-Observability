# Day 14 Lab - Mission Answers

## Part 1: Localhost vs Production

### Exercise 1.1: Anti-patterns found

Trong `01-localhost-vs-production/develop/app.py`:

1. **Hardcode secret trong code** (dòng 17–18): `OPENAI_API_KEY = "sk-..."` và `DATABASE_URL` có cả user/password `admin:password123`. Push lên GitHub là lộ key, và key vẫn nằm trong lịch sử git kể cả khi xoá file sau đó.
2. **Log ra secret** (dòng 34): `print(f"[DEBUG] Using key: {OPENAI_API_KEY}")`. Ai đọc được log (log aggregator, người vận hành) đều thấy key.
3. **Dùng `print()` thay cho logging** (dòng 33, 34, 38): không có level, không có timestamp, không phải JSON nên không lọc hay tìm kiếm được trên Loki/Datadog. Lúc chạy thử còn gặp lỗi thật: trên Windows, `print()` câu trả lời tiếng Việt ra console cp1252 bị `UnicodeEncodeError` nên `/ask` trả **500**. Đây đúng là lỗi "chạy được trên máy tôi": cùng code, chỉ đổi môi trường là chết.
4. **Config cứng, không đọc từ môi trường** (dòng 21–22): `DEBUG = True`, `MAX_TOKENS = 500`. Muốn đổi giữa dev/staging/prod thì phải sửa code rồi deploy lại.
5. **Không có health check** (dòng 42–43): không có `/health` hay `/ready`, nên platform không biết lúc nào agent chết để restart, load balancer cũng không biết lúc nào nên ngừng gửi traffic. Gọi thử `GET /health` → `404 Not Found`.
6. **Bind `host="localhost"`** (dòng 51): trong container, app chỉ nhận kết nối từ chính container đó, bên ngoài không gọi vào được. Phải bind `0.0.0.0`.
7. **Port cố định 8000** (dòng 52): Railway/Render cấp port qua biến `PORT`, app bỏ qua thì health check của platform fail. Lúc làm bài, cổng 8000 trên máy đang bị một service khác chiếm, nên `python app.py` không chạy được nếu không sửa code. Phải chạy `uvicorn app:app --port 8010` để vòng qua.
8. **`reload=True` cứng** (dòng 53): auto-reload là tính năng cho dev, tốn tài nguyên vì phải theo dõi file, và không nên bật trong production.
9. **Không xử lý shutdown**: không có lifespan và không bắt SIGTERM. Khi platform tắt container, request đang chạy dở bị cắt ngang.
10. **Không validate input**: `question` nhận qua query string, không kiểm tra rỗng hay độ dài. Dữ liệu người dùng còn bị in nguyên văn ra log.

### Exercise 1.2: Chạy basic version

Cổng 8000 trên máy đang bị chiếm nên mình chạy cùng app trên cổng 8010, không sửa code:

```bash
cd 01-localhost-vs-production/develop
pip install -r requirements.txt
PYTHONUTF8=1 python -m uvicorn app:app --host localhost --port 8010
```

Lần chạy đầu **không** có `PYTHONUTF8=1`:

```text
$ curl -i -X POST "http://localhost:8010/ask?question=Hello"
HTTP/1.1 500 Internal Server Error
Internal Server Error

# log server:
[DEBUG] Got question: Hello
[DEBUG] Using key: sk-hardcoded-fake-key-never-do-this      <- secret lộ ra log
UnicodeEncodeError: 'charmap' codec can't encode characters in position 34-36
```

Chạy lại có `PYTHONUTF8=1`:

```text
$ curl -i -X POST "http://localhost:8010/ask?question=Hello"
HTTP/1.1 200 OK
{"answer":"Tôi là AI agent được deploy lên cloud. Câu hỏi của bạn đã được nhận."}

$ curl -i -X POST http://localhost:8010/ask -H "Content-Type: application/json" -d '{"question":"Hello"}'
HTTP/1.1 422 Unprocessable Content
{"detail":[{"type":"missing","loc":["query","question"],"msg":"Field required","input":null}]}

$ curl -i http://localhost:8010/health
HTTP/1.1 404 Not Found
{"detail":"Not Found"}
```

**Nhận xét:** app có chạy, nhưng chưa sẵn sàng cho production. Nó lộ secret trong log, không có health check, chỉ chạy được ở đúng cổng và đúng máy, và sập khi đổi encoding của console.

### Exercise 1.3: Comparison table

Chạy bản production trên cổng 8011 bằng `PORT=8011 python app.py`, không sửa code. Bản này nhận cổng từ env nên không cần đổi lệnh. Kết quả: `/health` → 200 `{"status":"ok","uptime_seconds":5.0,...}`, `/ready` → 200 `{"ready":true}`, `POST /ask` JSON → 200, `POST /ask` với body `{}` → 422 `{"detail":"question field is required"}`.

| Feature | Develop | Production | Tại sao quan trọng? |
|---------|---------|------------|---------------------|
| Config | Hardcode (`DEBUG = True`, `MAX_TOKENS = 500`) | Env vars qua `config.py` (`os.getenv`, một `Settings` dùng chung) | Một image chạy được ở mọi môi trường, chỉ đổi biến môi trường, không phải sửa code rồi build lại. |
| Secrets | `OPENAI_API_KEY = "sk-..."` trong code và in ra log | Đọc từ env; có `.env.example`, `.env` bị gitignore; log chỉ ghi `question_length` | Secret không vào git, không vào log. Production thiếu `AGENT_API_KEY` thì `validate()` raise ngay (fail fast) thay vì chạy mà không có auth. |
| Host / Port | `localhost:8000` cố định | `HOST=0.0.0.0`, `PORT` từ env | Trong container phải bind `0.0.0.0` thì bên ngoài mới gọi vào được. Cloud cấp `PORT` động, app phải theo. |
| Health check | ❌ Không có (`/health` → 404) | ✅ `/health` (liveness), `/ready` (readiness, 503 khi chưa sẵn sàng), `/metrics` | Platform dùng `/health` để biết khi nào restart. Load balancer dùng `/ready` để không gửi traffic vào instance đang khởi động hoặc đang tắt. |
| Logging | `print()`, in cả secret | `logging` theo format JSON (`{"time","level","msg"}`), không log secret | Log có cấu trúc thì parse, lọc, alert được. Không có `print()` thì không còn kiểu crash vì encoding console. |
| Shutdown | Đột ngột, không có lifespan | Graceful: `lifespan` đặt `is_ready=False` rồi chờ request đang chạy xong; có handler SIGTERM | Platform gửi SIGTERM khi deploy hoặc scale down. Tắt có kiểm soát thì không cắt ngang request, không mất dữ liệu. |
| Reload / Debug | `reload=True` cứng | `reload=settings.debug` (mặc định `false`) | Reload chỉ dùng khi dev, production không tốn tài nguyên theo dõi file. |
| Input | Query string, không validate | JSON body, rỗng → 422 có thông báo rõ | Báo lỗi rõ ràng cho client, không xử lý request rác. |
| CORS | Không cấu hình | `ALLOWED_ORIGINS` từ env | Chỉ frontend được phép mới gọi được API từ trình duyệt. |

**Hai điểm phát hiện thêm khi chạy thật bản production** (chưa sửa, chỉ ghi nhận):

- **Log JSON mức INFO bị nuốt khi không đặt `OPENAI_API_KEY`.** `config.py` gọi `logging.warning(...)` lúc import. Lệnh này tự cấu hình root logger ở mức WARNING, nên `logging.basicConfig(level=INFO, format=JSON)` trong `app.py` chạy sau không còn tác dụng. Kiểm chứng: sau `import config`, root logger ở `WARNING` và đã có 1 handler; khi đặt `OPENAI_API_KEY` thì có 0 handler. Hậu quả là các dòng `agent_request`, `startup`, `Shutdown complete` không bao giờ hiện ra. Cách sửa: gọi `basicConfig(..., force=True)` hoặc cấu hình logging trước khi import `config`.
- **`.env` không được đọc.** `requirements.txt` có `python-dotenv`, nhưng không file nào gọi `load_dotenv()`, nên bước `cp .env.example .env` không có tác dụng. App chỉ nhận biến môi trường thật, ví dụ `PORT=8011 python app.py`. Trên cloud thì không ảnh hưởng vì platform inject env trực tiếp.

**Graceful shutdown:** chưa kiểm tra được vì máy chạy Python Windows, không gửi được SIGTERM. Sẽ kiểm tra lại trong WSL2/Docker ở Part 5.

---

## Part 2: Docker

### Exercise 2.1: Dockerfile questions

Đọc `02-docker/develop/Dockerfile`:

1. **Base image:** `python:3.11`, bản Debian đầy đủ có sẵn Python 3.11, gcc và nhiều thư viện hệ thống. Kiểm tra trong container: `python --version` in `Python 3.11.18`. Bản full này nặng, là lý do chính khiến image develop lớn.
2. **Working directory:** `/app` (`WORKDIR /app`). Mọi lệnh `COPY`/`RUN`/`CMD` sau đó đều chạy tương đối từ `/app`. Kiểm tra bằng `docker exec ... ls /app` thấy `app.py`, `requirements.txt`, `utils/`.
3. **Vì sao `COPY requirements.txt` trước:** Docker cache theo từng layer, và một layer chỉ build lại khi input của nó đổi. Copy `requirements.txt` rồi `pip install` trước, sau đó mới copy code, thì khi chỉ sửa `app.py` layer `pip install` (53.3 MB, theo `docker history`) vẫn lấy từ cache. Build lại chỉ mất vài giây thay vì cài lại toàn bộ dependency. Nếu `COPY . .` trước thì mỗi lần sửa một dòng code là cài lại hết.
4. **CMD vs ENTRYPOINT:**
   - `CMD ["python", "app.py"]` là lệnh **mặc định**, bị thay thế hoàn toàn khi truyền lệnh khác lúc chạy (`docker run my-agent:develop sh` sẽ chạy `sh` thay cho app).
   - `ENTRYPOINT` là phần **cố định** của lệnh khởi động. Tham số truyền vào `docker run` được nối thêm vào sau ENTRYPOINT, muốn đổi phải dùng `--entrypoint`.
   - Hay dùng kết hợp: `ENTRYPOINT ["uvicorn"]` + `CMD ["app:app", "--port", "8000"]`, khi đó CMD đóng vai trò tham số mặc định.

### Exercise 2.2: Build và run

Build từ gốc repo. Cổng 8000 trên máy đang bị service khác chiếm nên map ra cổng 8020:

```bash
docker build -f 02-docker/develop/Dockerfile -t my-agent:develop .
docker run -d --name k5-cp2-develop -p 8020:8000 my-agent:develop
```

```text
$ curl -i http://localhost:8020/health
HTTP/1.1 200 OK
{"status":"ok","uptime_seconds":0.1,"container":true}

$ curl -i -X POST "http://localhost:8020/ask?question=What%20is%20Docker%3F"
HTTP/1.1 200 OK
{"answer":"Container là cách đóng gói app để chạy ở mọi nơi. Build once, run anywhere!"}

$ curl -i -X POST http://localhost:8020/ask -H "Content-Type: application/json" -d '{"question":"What is Docker?"}'
HTTP/1.1 422 Unprocessable Entity          <- bản develop nhận question qua query, không nhận JSON
{"detail":[{"type":"missing","loc":["query","question"],"msg":"Field required","input":null}]}

$ docker exec k5-cp2-develop whoami
root                                       <- container develop chạy bằng root

$ docker images my-agent:develop
IMAGE              ID             DISK USAGE   CONTENT SIZE
my-agent:develop   3cdb3de14d7a       1.67GB          426MB
```

Lỗi tiếng Việt ở Part 1 không còn xảy ra trong container, vì Linux mặc định UTF-8. Đây đúng là điểm mạnh của Docker: môi trường giống nhau ở mọi máy.

### Exercise 2.3: Multi-stage build

**Stage 1 (`builder`, từ `python:3.11-slim`):** cài công cụ build (`gcc`, `libpq-dev`), rồi `pip install --user -r requirements.txt` để toàn bộ package nằm gọn trong `/root/.local`. Stage này chỉ dùng để build, không được deploy.

**Stage 2 (`runtime`, từ `python:3.11-slim` mới, sạch):**
- Tạo user `appuser` không có quyền root.
- `COPY --from=builder /root/.local` để chỉ lấy package đã cài (40.8 MB).
- Copy `main.py` và `utils/`, chuyển sang `USER appuser`, thêm `HEALTHCHECK`, chạy `uvicorn` với 2 worker.

**Vì sao image nhỏ hơn:**
- Base `python:3.11-slim` (189 MB) thay cho `python:3.11` full.
- gcc, header file và apt cache nằm ở stage builder, bị bỏ lại, không vào image cuối.
- Image cuối chỉ có Python runtime, site-packages và code.
- Thêm lợi ích bảo mật: ít package nên ít lỗ hổng, không có compiler cho kẻ tấn công dùng, và chạy bằng non-root (`whoami` trả `appuser`).

```bash
docker build -f 02-docker/production/Dockerfile -t my-agent:advanced .
```

> **Ghi chú môi trường:** mạng nơi làm bài có web gateway (10.140.122.11:9090) chặn HTTP thường. `apt-get update` trong stage builder nhận `401 VG-AuthenticationRequired` từ `http://deb.debian.org`, trong khi HTTPS đi qua bình thường (máy host: HTTP → 302, HTTPS → 200; trong container: HTTPS → 200). Dockerfile trong repo vẫn giữ nguyên, không sửa. Mình build từ một bản sao tạm chỉ thêm một lệnh `sed` chuyển nguồn apt sang `https://deb.debian.org` trước `apt-get update`. Các bước khác giữ nguyên, nên kích thước image tương đương bản gốc.

**Image size comparison** (đo bằng `docker images` / `docker image inspect`):

| Image | Base | Disk usage | Content size (nén) |
|-------|------|-----------:|-------------------:|
| `my-agent:develop` | `python:3.11` | **1.67 GB** (1 667 780 446 B) | 426 MB |
| `my-agent:advanced` | `python:3.11-slim` + multi-stage | **240 MB** (239 819 474 B) | 57.4 MB |

- Develop: 1667.8 MB
- Production: 239.8 MB
- Difference: production nhỏ hơn **85.6%** (theo dung lượng nén là 86.5%), tức nhỏ khoảng 7 lần. Production dưới 500 MB, đạt tiêu chí của Part 6.

### Exercise 2.4: Docker Compose stack

Chạy từ `02-docker/production/` (đã `touch .env.local`, file này nằm trong `.gitignore`), dùng `-p` để không trùng tên project với các bài khác cũng tên `production`:

```bash
docker compose -p k5-day14-docker up -d
```

(Compose cũng cần build agent bằng Dockerfile gốc và sẽ gặp đúng lỗi apt ở trên, nên mình gắn tag image `my-agent:advanced` thành `k5-day14-docker-agent` để Compose dùng luôn image này.)

**Architecture diagram:**

```text
                         máy host
   curl ──► :80 / :443 ─────────────────────────────────────────────┐
                                                                     │
   ┌─────────────────────── network "internal" (bridge) ────────────┼──┐
   │                                                                 ▼  │
   │   ┌───────────────────┐  proxy_pass         ┌────────────────────┐ │
   │   │ nginx:alpine      │  upstream           │ agent (FastAPI)    │ │
   │   │ reverse proxy, LB │ ──────────────────► │ uvicorn :8000      │ │
   │   │ rate limit 10r/s  │  agent:8000         │ 2 workers, appuser │ │
   │   │ security headers  │                     │ HEALTHCHECK /health│ │
   │   └───────────────────┘                     └─────────┬──────────┘ │
   │                                       REDIS_URL       │ QDRANT_URL │
   │                          redis://redis:6379/0         │ http://qdrant:6333
   │                                  ┌────────────────────┴───┐        │
   │                                  ▼                        ▼        │
   │                     ┌──────────────────────┐ ┌─────────────────────┐│
   │                     │ redis:7-alpine :6379 │ │ qdrant v1.9.0 :6333 ││
   │                     │ session, rate limit  │ │ vector DB cho RAG   ││
   │                     │ volume redis_data    │ │ volume qdrant_data  ││
   │                     └──────────────────────┘ └─────────────────────┘│
   └──────────────────────────────────────────────────────────────────────┘
   Thứ tự khởi động: redis, qdrant (healthy) → agent → nginx
```

**Services được start** (`docker compose -p k5-day14-docker ps`):

```text
SERVICE   IMAGE                   STATUS                    PORTS
agent     k5-day14-docker-agent   Up 9 seconds (healthy)    8000/tcp
nginx     nginx:alpine            Up 9 seconds              0.0.0.0:80->80/tcp, 0.0.0.0:443->443/tcp
qdrant    qdrant/qdrant:v1.9.0    Up 21 seconds (healthy)   6333-6334/tcp
redis     redis:7-alpine          Up 20 seconds (healthy)   6379/tcp
```

**Các service giao tiếp thế nào:**
- Cả 4 container nằm chung network bridge `internal` (agent 172.20.0.4, nginx 172.20.0.5, qdrant 172.20.0.2, redis 172.20.0.3). Chúng gọi nhau bằng **tên service** nhờ DNS nội bộ của Docker (`agent:8000`, `redis:6379`, `qdrant:6333`), không cần biết IP.
- Chỉ **nginx publish port ra host** (80, 443). Agent, Redis và Qdrant chỉ mở port trong network nội bộ, bên ngoài không gọi thẳng vào được.
- `depends_on` với `condition: service_healthy` đảm bảo agent chỉ khởi động khi Redis và Qdrant đã healthy.
- Kiểm tra từ trong agent: kết nối `redis:6379` gửi `PING` nhận `+PONG`; `qdrant` resolve ra `172.20.0.2`.

**Test qua Nginx:**

```text
$ curl -i http://localhost/health
HTTP/1.1 200 OK
Server: nginx                              <- server_tokens off: ẩn version
X-Frame-Options: DENY
X-Content-Type-Options: nosniff
X-XSS-Protection: 1; mode=block
{"status":"ok","uptime_seconds":8.8,"version":"2.0.0","timestamp":"2026-11-26T08:20:36.238017"}

$ curl -i -X POST http://localhost/ask -H "Content-Type: application/json" -d '{"question":"Explain microservices"}'
HTTP/1.1 200 OK
Server: nginx
{"answer":"Agent đang hoạt động tốt! (mock response) Hỏi thêm câu hỏi đi nhé."}

$ curl -i -X POST http://localhost/ask -H "Content-Type: application/json" -d '{}'
HTTP/1.1 422 Unprocessable Entity

# 60 request song song → rate limit của Nginx (10 r/s, burst 20) chặn bớt
$ seq 1 60 | xargs -P 60 -I{} curl -s -o /dev/null -w "%{http_code}\n" -X POST http://localhost/ask ... | sort | uniq -c
     36 200
     24 429
```

Gửi tuần tự 40 request thì cả 40 đều trả 200, vì mock LLM mất khoảng 0.17 s mỗi câu nên tốc độ chỉ khoảng 6 r/s, chưa vượt 10 r/s. Phải gửi song song mới thấy 429.

Log agent dạng JSON, xem bằng `docker compose -p k5-day14-docker logs agent`:

```text
agent-1  | {"time":"2026-11-26 08:20:44,877","level":"INFO","msg":"{"event": "request", "q_len": 2}"}
agent-1  | INFO:     172.20.0.5:45888 - "POST /ask HTTP/1.1" 200 OK      <- request đến từ IP của nginx
```

Một lỗi nhỏ thấy trong log: `msg` lồng một chuỗi JSON khác mà không escape dấu `"`, nên dòng log không phải JSON hợp lệ và log aggregator sẽ parse lỗi. Nên dùng một formatter JSON thật, ví dụ `python-json-logger`.

Dọn stack sau khi test: `docker compose -p k5-day14-docker down -v`.

---

## Part 3: Cloud Deployment

Theo lịch K5 (CP6), mình deploy luôn agent Part 6 trong `06-lab-complete/`, không deploy app mẫu trong `03-cloud-deployment/`. Chi tiết xem [DEPLOYMENT.md](DEPLOYMENT.md).

### Exercise 3.1: Railway deployment

- **URL:** https://agent-production-fceb976e.up.railway.app
- **Platform:** Railway, project `powerful-harmony`, gồm service `agent` (Docker, build từ `06-lab-complete/`) và service `Redis` (database template của Railway).

Các bước đã làm (trong `06-lab-complete/`):

```bash
npm i -g @railway/cli          # railway 5.75.0
railway login
railway link --project <id>    # gói Free không cho tạo thêm project nên dùng project trống có sẵn
railway add --service agent
railway add --database redis
railway variable set AGENT_API_KEY --stdin --service agent       # key ngẫu nhiên, không in ra màn hình
railway variable set 'REDIS_URL=${{Redis.REDIS_URL}}' --service agent
railway variable set ENVIRONMENT=production --service agent
railway up . --path-as-root --service agent --ci                 # build Dockerfile → "Deploy complete"
railway domain --service agent
```

Tự kiểm CP6 (`BASE` = URL ở trên):

```text
GET  /health               → 200
GET  /ready                → 200     (Redis trên Railway kết nối được)
POST /ask  (không có key)  → 401
POST /ask  (key đúng)      → 200
```

Thêm: gửi liên tục bằng cùng key thì sau 10 request/phút trả `429` kèm `retry-after: 44`. `check_production_ready.py --public-url <URL>` báo `✅ Public URL: GET .../health → 200`.

**Vấn đề gặp khi deploy:**
- `railway init` báo *"Free plan resource provision limit exceeded"*: tài khoản Free đã có 2 project, trong đó một project trống. Mình dùng `railway link` vào project trống đó thay vì tạo mới, và không động vào project của bài khác.
- Đặt key bằng cách pipe từ PowerShell (`$key | railway variable set ... --stdin`) làm key trên server dài 46 ký tự thay vì 43, vì PowerShell 5.1 thêm BOM và `\r\n` khi pipe vào lệnh ngoài. Nếu không để ý, mọi request có key đúng sẽ bị 401. Mình đặt lại bằng `printf '%s' "$K" | railway variable set ... --stdin` trong Bash, rồi so sánh để chắc key trên server trùng đúng với key local.
- Railway CLI cảnh báo Config as Code (`railway.toml`) đã deprecated: file vẫn chạy tới 2026-12-01, sau đó nên chuyển sang `.railway/railway.ts` (`railway config migrate`). Bài vẫn giữ `railway.toml` vì script chấm tiêu chí 12 đọc file này.

### Exercise 3.2: Render deployment và so sánh `railway.toml` với `render.yaml`

Agent được deploy thêm lên Render (nền tảng thứ hai), dùng đúng `06-lab-complete/render.yaml`.

- **URL:** https://production-ai-agent-2tu5.onrender.com
- **Cách làm:** push repo lên GitHub → Render Dashboard → **New → Blueprint** → chọn repo, đặt **Blueprint Path** là `06-lab-complete/render.yaml` (mặc định Render tìm `render.yaml` ở gốc repo) → Deploy Blueprint. Render tạo 2 service ở Oregon: `production-ai-agent` (Docker, Free) và `agent-redis` (Key Value / Valkey 8, Free). `AGENT_API_KEY` do Render tự sinh (`generateValue: true`), `REDIS_URL` tự nối qua `fromService`. Không phải đặt biến nào bằng tay.

Tự kiểm CP6 trên Render (`cp6_selfcheck.ps1 -Base <URL>`, key nhập ẩn):

```text
GET  /health               → 200
GET  /ready                → 200     (Key Value của Render kết nối được qua mạng private)
POST /ask  (không có key)  → 401     (sai key cũng 401)
POST /ask  (key đúng)      → 200
```

Khác biệt khi chạy thật: instance Free của Render **tự tắt sau ~15 phút không có request**, lần gọi đầu sau đó chậm 50 giây hoặc hơn (cold start). Railway thì service chạy liên tục, tính tiền theo mức dùng, trừ vào credit trial.

So sánh hai file đã viết trong `06-lab-complete/`:

| | `railway.toml` | `render.yaml` |
|---|---|---|
| Định dạng, phạm vi | TOML, cấu hình **một service**: cách build và cách deploy | YAML Blueprint, mô tả **cả hạ tầng**: nhiều service (web + Key Value) trong một file |
| Build | `builder = "DOCKERFILE"`, `dockerfilePath` | `runtime: docker`, `dockerfilePath`, thêm `rootDir: 06-lab-complete` vì Render đọc Blueprint từ gốc repo |
| Health check | `healthcheckPath = "/health"`, `healthcheckTimeout` | `healthCheckPath: /health` |
| Restart | `restartPolicyType = "ON_FAILURE"`, `restartPolicyMaxRetries` | Render tự restart, không cấu hình trong file |
| Redis | **Không có trong file**: tạo bằng `railway add --database redis`, rồi đặt `REDIS_URL=${{Redis.REDIS_URL}}` trên dashboard/CLI | **Khai báo ngay trong file**: service `type: keyvalue`, agent lấy `REDIS_URL` qua `fromService ... property: connectionString` |
| Secret | Không có trong file: đặt bằng `railway variable set` | Trong file nhưng không có giá trị: `AGENT_API_KEY` dùng `generateValue: true` (Render tự sinh) |
| Biến thường | Đặt trên platform | Ghi trong `envVars` (`ENVIRONMENT`, `RATE_LIMIT_PER_MINUTE`, budget...) |
| Cách deploy | `railway up` upload thẳng thư mục local, không cần GitHub | Push lên GitHub → New Blueprint → Render đọc `render.yaml` và tự deploy lại khi push |

**Vì sao khác nhau:** `railway.toml` chỉ là config build/deploy của từng service; phần hạ tầng (database, biến, liên kết giữa các service) quản lý trên project của Railway. `render.yaml` theo kiểu Infrastructure as Code: chỉ cần một file trong repo là dựng lại được toàn bộ stack (web + Redis + biến), dễ tái tạo hơn nhưng phải có repo GitHub. Cả hai đều dùng `/health` (liveness) cho health check của platform, không dùng `/ready`, để Redis chết thì platform không restart agent liên tục.

### Exercise 3.3: Pipeline Cloud Run (đọc `03-cloud-deployment/production-cloud-run/`)

Không deploy (không cần tài khoản GCP), chỉ đọc `cloudbuild.yaml` và `service.yaml`.

```text
git push main ──► Cloud Build trigger
                    │
   (1) test ──► (2) build ──► (3) push ──► (4) deploy ──► Cloud Run service "ai-agent"
   pytest        docker build   gcr.io/...    gcloud run       (cấu hình như service.yaml:
   fail = dừng   tag SHA+latest  ai-agent      deploy :SHA       probe, scale, secret)
```

**Pipeline CI/CD đi qua các bước sau** (các bước nối nhau bằng `waitFor`, bước trước fail thì bước sau không chạy):

1. **Test:** trong container `python:3.11-slim`, cài `requirements.txt` + `pytest` rồi chạy `pytest tests/ -v`. Test fail thì pipeline dừng, code lỗi không bao giờ được build thành image.
2. **Build:** `docker build` image, gắn 2 tag: `ai-agent:$COMMIT_SHA` (định danh đúng commit) và `ai-agent:latest`. Có `--cache-from ...:latest` để dùng lại layer của bản trước, build nhanh hơn.
3. **Push:** `docker push --all-tags` cả 2 tag lên registry `gcr.io/$PROJECT_ID/ai-agent`.
4. **Deploy:** `gcloud run deploy ai-agent --image=...:$COMMIT_SHA` ở `asia-southeast1`, public (`--allow-unauthenticated`), 1–10 instance (min 1 để tránh cold start), 512Mi / 1 CPU, timeout 60s. Secret lấy từ Secret Manager (`--set-secrets=OPENAI_API_KEY=openai-key:latest`), không nằm trong code hay trong file. Deploy theo SHA nên biết chính xác bản nào đang chạy, và rollback bằng cách chuyển traffic về revision cũ.
5. **`service.yaml`** mô tả cùng service đó dạng khai báo (Knative, `gcloud run services replace`): tối đa 80 request đồng thời mỗi instance (`containerConcurrency`), `livenessProbe` gọi `/health` (fail thì restart), `startupProbe` gọi `/ready` (revision mới chưa sẵn sàng thì chưa nhận traffic, bản cũ vẫn phục vụ), `AGENT_API_KEY` và `OPENAI_API_KEY` đọc từ `secretKeyRef`.

**Nhận xét khi đọc kỹ** (những chỗ sẽ gặp nếu chạy thật):
- Thư mục `production-cloud-run/` chỉ có 2 file YAML, **không có** `Dockerfile`, `requirements.txt` hay `tests/`. Chạy `gcloud builds submit` ở đây thì bước 1 fail ngay; phải đặt `cloudbuild.yaml` ở gốc của app (ví dụ cạnh `06-lab-complete/app/`).
- `--cache-from` không tự pull image về: Cloud Build bắt đầu với máy trống, nên cần thêm một bước `docker pull ...:latest || exit 0` trước bước build thì cache mới có tác dụng.
- Có 2 nguồn cấu hình dễ lệch nhau: `gcloud run deploy` trong pipeline chỉ gắn secret `OPENAI_API_KEY`, còn `service.yaml` gắn cả `AGENT_API_KEY`. Nên chọn một: hoặc pipeline deploy bằng `gcloud run services replace service.yaml` (đã thay image thành `:$COMMIT_SHA`), hoặc thêm `AGENT_API_KEY=agent-api-key:latest` vào `--set-secrets`.
- `gcr.io` là Container Registry, Google đã ngừng dịch vụ này. Dùng thật thì đổi sang Artifact Registry (`asia-southeast1-docker.pkg.dev/$PROJECT_ID/<repo>/ai-agent`).
- So với Railway/Render ở trên: theo cách mình dùng, hai nền tảng đó build và deploy ngay khi có code mới, **không có bước test** chặn trước (muốn có thì phải nối thêm CI bên ngoài, ví dụ GitHub Actions). Cloud Build cho mình tự định nghĩa từng bước, nên thêm được quality gate (ví dụ `run_eval.py` của Part 7) vào trước bước deploy.

---

## Part 4: API Security

Cổng 8000 trên máy đang bị service khác chiếm, nên bản develop chạy ở cổng **8030** và bản production ở cổng **8031**, đặt qua biến `PORT`, không sửa code. Token trong output đã được che (`eyJ***MASKED***`).

### Exercise 4.1: API Key authentication

Đọc `04-api-gateway/develop/app.py`:

- **API key được check ở đâu?**
  - Hàm `verify_api_key()` (dòng 39–54) đọc header `X-API-Key` qua `APIKeyHeader(name="X-API-Key", auto_error=False)` (dòng 36).
  - Hàm này được gắn vào endpoint bằng dependency `_key: str = Depends(verify_api_key)` (dòng 70), nên FastAPI chạy nó **trước** khi vào thân hàm `/ask`.
  - `/` và `/health` không gắn dependency nên vẫn public. Platform cần gọi `/health` mà không có key.
- **Sai key thì sao?**
  - Thiếu header → **401** `Missing API key`.
  - Có header nhưng sai → **403** `Invalid API key.`
  - Request bị chặn trước khi gọi LLM, nên không tốn tiền. Lưu ý: Part 6 yêu cầu cả thiếu lẫn sai key đều trả 401, khác với bản này.
- **Rotate key thế nào?**
  - Key đọc từ env: `API_KEY = os.getenv("AGENT_API_KEY", ...)` (dòng 35). Rotate tức là đặt giá trị mới cho `AGENT_API_KEY` trên platform rồi restart hoặc redeploy. Không cần sửa code.
  - Bản này chỉ so với **một** key nên key cũ chết ngay khi đổi, client chưa cập nhật sẽ bị 403. Để rotate không downtime: cho phép nhiều key cùng lúc (ví dụ `AGENT_API_KEYS=new,old`), chờ client chuyển sang key mới rồi mới bỏ key cũ.
- **Hai điểm yếu phát hiện thêm:**
  - Có default `"demo-key-change-in-production"`: quên đặt env thì app vẫn chạy với key ai cũng biết. Nên fail fast thay vì chạy.
  - `print(f"API Key: {API_KEY}")` (dòng 91) in key ra log lúc khởi động.

Test (`AGENT_API_KEY=secret-key-123 PORT=8030 python app.py`):

```text
$ curl -i -X POST http://localhost:8030/ask -H "Content-Type: application/json" -d '{"question": "Hello"}'
HTTP/1.1 401 Unauthorized
{"detail":"Missing API key. Include header: X-API-Key: <your-key>"}

$ curl -i -X POST http://localhost:8030/ask -H "X-API-Key: wrong-key" -H "Content-Type: application/json" -d '{"question": "Hello"}'
HTTP/1.1 403 Forbidden
{"detail":"Invalid API key."}

$ curl -i -X POST http://localhost:8030/ask -H "X-API-Key: secret-key-123" -H "Content-Type: application/json" -d '{"question": "Hello"}'
HTTP/1.1 200 OK
{"question":"Hello","answer":"Agent đang hoạt động tốt! (mock response) Hỏi thêm câu hỏi đi nhé."}

$ curl -i -X POST http://localhost:8030/ask -H "X-API-Key: secret-key-123" -H "Content-Type: application/json" -d '{}'
HTTP/1.1 422 Unprocessable Content
{"detail":"question is required"}

$ curl -i http://localhost:8030/health
HTTP/1.1 200 OK
{"status":"ok"}
```

### Exercise 4.2: JWT authentication

**JWT flow** (`04-api-gateway/production/auth.py`):

1. Client gửi `POST /auth/token` với `{"username","password"}`. `authenticate_user()` so với `DEMO_USERS`; sai thì trả 401.
2. `create_token()` tạo payload `{sub, role, iat, exp = now + 60 phút}` rồi ký **HS256** bằng `JWT_SECRET` (đọc từ env).
3. Client gửi kèm mọi request header `Authorization: Bearer <token>`.
4. `verify_token()` gọi `jwt.decode()` để kiểm tra chữ ký và hạn dùng, rồi lấy `username` và `role` ra. Server **không cần tra DB hay lưu session**, vì mọi thông tin nằm sẵn trong token đã ký. Đây là lý do JWT stateless và dễ scale nhiều instance.
5. Các mã lỗi: không có token → 401; token hết hạn → 401 `Token expired`; chữ ký sai hoặc token bị sửa → 403 `Invalid token.`

Test (`PORT=8031 python app.py`, tài khoản `student` / `demo123`):

```text
$ curl -i -X POST http://localhost:8031/auth/token -H "Content-Type: application/json" -d '{"username":"student","password":"wrong"}'
HTTP/1.1 401 Unauthorized
{"detail":"Invalid credentials"}

$ curl -i -X POST http://localhost:8031/auth/token -H "Content-Type: application/json" -d '{"username":"student","password":"demo123"}'
HTTP/1.1 200 OK
{"access_token":"eyJ***MASKED***","token_type":"bearer","expires_in_minutes":60,"hint":"Include in header: Authorization: Bearer eyJ***MASKED***..."}

# payload của token (decode không cần secret — JWT chỉ KÝ, không MÃ HOÁ):
{'sub': 'student', 'role': 'user', 'iat': 1795681734, 'exp': 1795685334}

$ curl -i -X POST http://localhost:8031/ask -H "Content-Type: application/json" -d '{"question":"Explain JWT"}'
HTTP/1.1 401 Unauthorized
www-authenticate: Bearer
{"detail":"Authentication required. Include: Authorization: Bearer <token>"}

$ curl -i -X POST http://localhost:8031/ask -H "Authorization: Bearer <token bị sửa 1 ký tự>" ...
HTTP/1.1 403 Forbidden
{"detail":"Invalid token."}

$ curl -i -X POST http://localhost:8031/ask -H "Authorization: Bearer <token role=admin tự ký bằng secret đoán 'abc'>" ...
HTTP/1.1 403 Forbidden
{"detail":"Invalid token."}

$ curl -i -X POST http://localhost:8031/ask -H "Authorization: Bearer <token exp đã qua>" ...
HTTP/1.1 401 Unauthorized
{"detail":"Token expired. Please login again."}

$ curl -i -X POST http://localhost:8031/ask -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" -d '{"question":"Test 1"}'
HTTP/1.1 200 OK
{"question":"Test 1","answer":"Agent đang hoạt động tốt! (mock response) Hỏi thêm câu hỏi đi nhé.","usage":{"requests_remaining":9,"budget_remaining_usd":1.6e-05}}
```

**Điểm cần lưu ý (thử thật):** `JWT_SECRET` có giá trị default nằm ngay trong code: `"super-secret-change-in-production-please"`. Ai đọc được repo có thể tự ký token **admin**:

```text
$ curl -i http://localhost:8031/admin/stats -H "Authorization: Bearer <token sub=hacker, role=admin ký bằng secret default>"
HTTP/1.1 200 OK
{"total_users":"N/A (in-memory demo)","global_cost_usd":0.0004653,"global_budget_usd":10.0}
```

Vì vậy production **bắt buộc** phải đặt `JWT_SECRET` dài và ngẫu nhiên bằng env, và app nên từ chối khởi động nếu thiếu. Ngoài ra, payload JWT chỉ được base64 chứ không mã hoá, nên không được đặt dữ liệu nhạy cảm vào token.

### Exercise 4.3: Rate limiting

Đọc `04-api-gateway/production/rate_limiter.py`:

- **Thuật toán:** **sliding window log**. Mỗi user có một `deque` chứa timestamp các request. Mỗi lần check, các timestamp cũ hơn `now - 60s` bị bỏ đi; nếu còn từ `max_requests` trở lên thì trả **429**, kèm header `Retry-After` và `X-RateLimit-*`. Không phải token bucket.
- **Giới hạn:** user thường (`student`) **10 req/phút** (`rate_limiter_user`). Admin (`teacher`) **100 req/phút** (`rate_limiter_admin`).
- **Bypass cho admin:** `app.py` dòng 141 chọn limiter theo role từ JWT: `limiter = rate_limiter_admin if role == "admin" else rate_limiter_user`. Admin không được bypass hoàn toàn mà được hạn mức cao hơn. Muốn bypass hẳn thì bỏ qua `limiter.check()` khi `role == "admin"`. Tuy vậy vẫn nên giữ một mức trần, phòng khi token admin bị lộ.

Test, vòng lặp 20 request với token của `student`:

```text
req  1: {"question":"Test 1",...,"usage":{"requests_remaining":9,...}}  [HTTP 200]
req  2: {"question":"Test 2",...,"usage":{"requests_remaining":8,...}}  [HTTP 200]
...
req  9: {"question":"Test 9",...,"usage":{"requests_remaining":1,...}}  [HTTP 200]
req 10: {"question":"Test 10",...,"usage":{"requests_remaining":0,...}} [HTTP 200]
req 11: {"detail":{"error":"Rate limit exceeded","limit":10,"window_seconds":60,"retry_after_seconds":56}}  [HTTP 429]
...
req 20: {"detail":{"error":"Rate limit exceeded","limit":10,"window_seconds":60,"retry_after_seconds":54}}  [HTTP 429]

$ curl -i -X POST http://localhost:8031/ask -H "Authorization: Bearer $TOKEN" ...
HTTP/1.1 429 Too Many Requests
x-ratelimit-limit: 10
x-ratelimit-remaining: 0
x-ratelimit-reset: 1795681819
retry-after: 53
{"detail":{"error":"Rate limit exceeded","limit":10,"window_seconds":60,"retry_after_seconds":53}}
```

Token `teacher` (admin) gửi 15 request liên tiếp thì cả 15 đều **200**, vì giới hạn của admin là 100/phút. `GET /admin/stats` bằng token student trả **403**, bằng token teacher trả **200**.

**Hạn chế phát hiện được:** limiter lưu trong RAM của process. Sau khi `student` đã bị 429, mình restart server rồi gọi lại bằng **đúng token cũ**: kết quả **200** với `requests_remaining: 9`, và `/me/usage` cũng về `requests: 1`. Nghĩa là restart xoá sạch rate limit và cost. Khi chạy nhiều instance, mỗi instance đếm riêng, nên giới hạn thực tế thành 10 × số instance. Đây là lý do Part 6 yêu cầu lưu state rate limit trong Redis, ví dụ dùng sorted set `ZADD`/`ZREMRANGEBYSCORE`/`ZCARD` theo key `rl:<user>`.

### Exercise 4.4: Cost guard implementation

**Cách `cost_guard.py` mẫu hoạt động:**
- Trước khi gọi LLM, `check_budget()` kiểm tra hai mức: ngân sách **toàn hệ thống** $10/ngày (vượt thì **503**) và ngân sách **từng user** $1/ngày (vượt thì **402 Payment Required**). Khi user dùng tới 80% thì log cảnh báo.
- Sau khi gọi LLM, `record_usage()` cộng token, rồi tính tiền theo giá gpt-4o-mini: $0.15/1M token input, $0.60/1M token output.
- Usage được reset theo ngày nhờ trường `day` trong `UsageRecord`.

Test 402 và 503 bằng chính class `CostGuard` mẫu. Mình hạ ngân sách xuống để không phải gửi hàng chục nghìn request:

```text
CostGuard(daily_budget_usd=0.001), mỗi request 100 input + 300 output token (~$0.000195):
req 1..6: OK  (cost so far = $0.000195 → $0.001170)
WARNING: User student at 98% budget
req 7: HTTP 402 {'error': 'Daily budget exceeded', 'used_usd': 0.00117, 'budget_usd': 0.001, 'resets_at': 'midnight UTC'}

CostGuard(global_daily_budget_usd=0.0005), mỗi request một user khác nhau:
global req 1..3: OK
CRITICAL: GLOBAL BUDGET EXCEEDED: $0.0006
global req 4: HTTP 503 Service temporarily unavailable due to budget limits. Try again tomorrow.
```

**Nhận xét về bản mẫu:**
- **Check trước, ghi sau** nên luôn **vượt ngân sách một request**: req 6 được cho qua dù tổng sau đó là $0.00117, lớn hơn $0.001. Với LLM thật, một request dài có thể đắt.
- **Lưu trong RAM** nên mất khi restart và không chia sẻ được giữa các instance, giống rate limiter.
- **Bug hiển thị:** response `/ask` trả `"budget_remaining_usd": usage.total_cost_usd` (dòng 160 `app.py`). Đây là **số đã tiêu**, không phải số còn lại (ví dụ `1.6e-05` thay vì `0.999984`). `/me/usage` thì tính đúng.
- **Thực tế `student` không bao giờ chạm được 402:** mỗi request mock tốn khoảng $0.0000186, rate limit 10/phút cho tối đa 14 400 request/ngày, tức khoảng $0.27/ngày, nhỏ hơn ngân sách $1. Rate limit chặn trước cost guard. Hai cơ chế bảo vệ hai thứ khác nhau: **rate limit chặn tốc độ** (spam, DoS, một client chiếm hết tài nguyên), còn **cost guard chặn tổng tiền** (nhiều request hợp lệ, prompt dài, model đắt cộng dồn thành bill lớn). Cần cả hai.

**Implement `check_budget` với Redis** ($10/user/tháng, reset đầu tháng):

```python
import os
from datetime import datetime, timezone
import redis

MONTHLY_BUDGET_USD = 10.0
r = redis.Redis.from_url(os.getenv("REDIS_URL", "redis://localhost:6379/0"), decode_responses=True)

# Check + cộng trong MỘT bước atomic ngay trong Redis (Lua script),
# để nhiều request/instance chạy song song không cùng lọt qua bước check.
_RESERVE = r.register_script("""
local current = tonumber(redis.call('GET', KEYS[1]) or '0')
local cost = tonumber(ARGV[1])
if current + cost > tonumber(ARGV[2]) then
  return 0
end
redis.call('INCRBYFLOAT', KEYS[1], cost)
redis.call('EXPIRE', KEYS[1], ARGV[3])
return 1
""")

def _key(user_id: str) -> str:
    month = datetime.now(timezone.utc).strftime("%Y-%m")   # tháng mới = key mới = tự reset
    return f"budget:{user_id}:{month}"

def check_budget(user_id: str, estimated_cost: float) -> bool:
    """True nếu còn budget (và giữ chỗ luôn khoản này), False nếu sẽ vượt."""
    if estimated_cost < 0:
        raise ValueError("estimated_cost must be >= 0")
    ok = _RESERVE(keys=[_key(user_id)], args=[estimated_cost, MONTHLY_BUDGET_USD, 32 * 24 * 3600])
    return ok == 1
```

Logic:
- **Key theo tháng** `budget:<user>:<YYYY-MM>`, dùng giờ UTC để mọi instance thống nhất. Sang tháng mới thì key đổi, nên tiền tự reset mà không cần cron job.
- **TTL 32 ngày** để Redis tự dọn key của tháng cũ.
- Kiểm tra `current + estimated_cost > budget` **trước** khi cộng. Nhờ vậy không bị lố như bản mẫu.
- **Atomic bằng Lua:** Redis chạy script đơn luồng, nên bước GET-so sánh-INCRBYFLOAT không bị request khác chen vào giữa.
- Khi gọi LLM xong và biết số token thật, có thể cộng hoặc trừ phần chênh giữa chi phí ước tính và thực tế bằng `INCRBYFLOAT`.

Test với Redis thật (`docker run -p 6390:6379 redis:7-alpine`):

```text
== sequential: $3 per request, budget $10
  req 1: allowed=True  spent=3.00
  req 2: allowed=True  spent=6.00
  req 3: allowed=True  spent=9.00
  req 4: allowed=False  spent=9.00          <- 9 + 3 > 10: chặn, không cộng tiền
  req 5: allowed=False  spent=9.00
  key: budget:alice:2026-11  TTL(days) = 32.0
  other user bob still allowed: True        <- budget tách riêng từng user

== concurrent: 50 requests x $0.5 at the same time, budget $10 (max 20 allowed)
  naive GET+INCRBYFLOAT: allowed per run = [20, 44, 46, 43, 43], spent = [10.0, 22.0, 23.0, 21.5, 21.5]
  atomic Lua script   : allowed per run = [20, 20, 20, 20, 20], spent = [10.0, 10.0, 10.0, 10.0, 10.0]
```

Lời giải mẫu trong `CODE_LAB.md` (`r.get` → so sánh → `r.incrbyfloat`, hai lệnh tách rời) chạy tuần tự thì đúng. Nhưng khi 50 request đến cùng lúc, nhiều request cùng đọc thấy số tiền cũ rồi cùng được cho qua, nên có lần **tiêu tới $23 trên ngân sách $10**. Bản dùng Lua script luôn dừng đúng ở 20 request = $10. Đây là cách sẽ dùng cho cost guard ở Part 6, nơi agent chạy nhiều worker hoặc instance cùng dùng chung Redis.

---

## Part 5: Scaling & Reliability

### Exercise 5.1: Health checks

`05-scaling-reliability/develop/app.py` đã có sẵn hai endpoint. Dưới đây là phân tích và kết quả test.

| | `/health`: liveness | `/ready`: readiness |
|---|---|---|
| Câu hỏi nó trả lời | Process còn sống không? | Có nên gửi traffic vào instance này không? |
| Ai gọi | Platform hoặc orchestrator (Docker `HEALTHCHECK`, Railway, K8s `livenessProbe`) | Load balancer hoặc K8s `readinessProbe` |
| Fail thì sao | Platform **restart** container | **Ngừng gửi request** vào instance đó, không restart |
| Nên kiểm tra | Chỉ cần process chạy được; có thể kèm thông tin phụ (memory, uptime) | Mọi dependency bắt buộc: Redis, DB, model đã load xong, không đang shutdown |
| Code | Trả `status: ok/degraded` kèm `uptime_seconds`, `version`, `checks.memory` (psutil) | `_is_ready` là `False` khi đang khởi động hoặc shutdown thì trả 503, ngược lại trả 200 kèm `in_flight_requests` |

**Vì sao `/health` không được kiểm tra Redis** (quan trọng cho Part 6): khi Redis chết, nếu `/health` cũng fail thì platform sẽ restart **mọi** instance liên tục, dù restart không sửa được Redis. Đúng phải là `/health` vẫn trả 200 để process không bị giết, còn `/ready` trả 503 để load balancer tạm ngừng gửi traffic. Khi Redis sống lại, `/ready` tự trả 200 và traffic quay lại mà không cần restart. Bản production (`05-scaling-reliability/production/app.py`) làm đúng như vậy: `/ready` ping Redis, lỗi thì trả 503 `Redis not available`.

Test (chạy app develop trong container Linux `python:3.11-slim`, map ra cổng 8040):

```text
$ curl -i http://localhost:8040/health
HTTP/1.1 200 OK
{"status":"ok","uptime_seconds":9.6,"version":"1.0.0","environment":"development","timestamp":"2026-11-26T08:40:40.293085+00:00","checks":{"memory":{"status":"ok","used_percent":19.1}}}

$ curl -i http://localhost:8040/ready
HTTP/1.1 200 OK
{"ready":true,"in_flight_requests":1}        <- 1 là chính request /ready này (middleware đếm cả nó)
```

**Lỗi thật phát hiện được: event loop bị chặn.** `/ask` khai báo `async def` nhưng bên trong gọi `ask()`, là hàm chạy `time.sleep(3)` blocking. Gửi 3 request `/ask` cùng lúc rồi gọi `/health` ở giây 0.5:

```text
ask1 done at 3.06s
ask2 done at 9.10s        <- 3 request bị xếp hàng tuần tự (3 + 3 + 3 s), không chạy song song
ask3 done at 9.09s
health during asks: 8.48s <- /health phải chờ 8.5 s
```

Healthcheck trong `docker-compose.yml` đặt `timeout: 5s`, nên chỉ cần vài request đồng thời là liveness probe timeout, và platform restart một container **đang khoẻ** đúng lúc có tải. Cách sửa: đổi `/ask` thành `def` thường để FastAPI chạy nó trong threadpool, hoặc dùng `await asyncio.sleep()` / client LLM async thật.

### Exercise 5.2: Graceful shutdown

**Cơ chế trong `develop/app.py`:**
- **Ngừng nhận request mới:** uvicorn bắt SIGTERM, đóng socket listen, nên kết nối mới bị từ chối.
- **Hoàn thành request đang chạy:** uvicorn chờ các request đang xử lý tối đa `timeout_graceful_shutdown=30` giây. Sau đó lifespan shutdown đặt `_is_ready = False`, nên `/ready` trả 503 và load balancer ngừng gửi traffic. Lifespan còn chờ `_in_flight_requests` về 0, tối đa 30 giây.
- **Đóng kết nối:** chỗ này dành cho đóng Redis/DB pool. Bản demo chỉ log ra.
- **Thoát:** process kết thúc với exit code 0.
- `handle_sigterm()` chỉ log thêm. uvicorn tự cài handler SIGTERM của nó và gọi lại handler cũ ở cuối, nên dòng `Received signal 15` xuất hiện **sau** `Shutdown complete`.

Hàm `shutdown_handler` theo khung đề bài, đúng thứ tự 4 bước:

```python
import signal, sys

def shutdown_handler(signum, frame):
    global _is_ready
    logger.info(f"Received signal {signum}, starting graceful shutdown")
    _is_ready = False                      # 1. /ready → 503: LB ngừng gửi request mới
    deadline = time.time() + 30
    while _in_flight_requests > 0 and time.time() < deadline:
        time.sleep(0.5)                    # 2. chờ request đang chạy xong (tối đa 30 s)
    if USE_REDIS:
        _redis.close()                     # 3. đóng connection
    logger.info("Shutdown complete")
    sys.exit(0)                            # 4. thoát

signal.signal(signal.SIGTERM, shutdown_handler)
```

Nếu chạy bằng uvicorn thì nên để uvicorn xử lý signal, còn bước 1–3 đặt vào nhánh shutdown của `lifespan`, như `develop/app.py` đang làm. Tự `sys.exit()` trong signal handler sẽ cắt ngang vòng đời của uvicorn.

**Test:** Python Windows không gửi được SIGTERM, nên mình chạy trong container Linux. Gửi một request `/ask` mất 3 giây, rồi `docker kill -s TERM` ở giây thứ 1:

```text
sending SIGTERM at +1s
new request after SIGTERM:
  [HTTP 000]  (connection refused/failed: exit 52)     <- không nhận request mới
long request result:
{"answer":"Đây là câu trả lời từ AI agent (mock). ..."}  [HTTP 200, 3.04s]   <- request đang chạy vẫn xong

# docker logs:
INFO:     Shutting down
INFO:     172.17.0.1:54538 - "POST /ask?question=Long%20task HTTP/1.1" 200 OK
INFO:     Waiting for application shutdown.
2026-11-26 08:40:52,843 INFO 🔄 Graceful shutdown initiated...
2026-11-26 08:40:52,844 INFO ✅ Shutdown complete
INFO:     Application shutdown complete.
INFO:     Finished server process [1]
2026-11-26 08:40:52,844 INFO Received signal 15 — uvicorn will handle graceful shutdown

$ docker inspect ... → state=exited exit=0
```

**Kết luận:** request đang chạy dở **hoàn thành với 200** dù SIGTERM đến giữa chừng. Request mới bị từ chối, process thoát sạch với mã 0. Nếu bị SIGKILL (`docker kill` mặc định, hoặc khi quá thời gian chờ của platform) thì không bắt được, request bị cắt ngang. Vì vậy thời gian graceful phải ngắn hơn thời gian chờ của platform, ví dụ `docker stop` mặc định là 10 giây.

### Exercise 5.3: Stateless design

`05-scaling-reliability/production/app.py` đã được viết theo kiểu stateless:

- **Anti-pattern:** `conversation_history = {}` trong RAM. Mỗi instance có dict riêng, nên request 2 của user rơi vào instance khác sẽ thấy history trống. Restart hay deploy cũng mất hết. Đây chính là lỗi đã thấy ở Part 4: restart server xoá sạch rate limit và cost.
- **Cách làm trong bản production:**
  - Mọi state của session nằm trong Redis, key `session:<session_id>`, lưu bằng `SETEX` với TTL 3600 giây (`save_session`/`load_session`). History giữ tối đa 20 message (`append_to_history`).
  - Instance chỉ giữ thứ không phải state của người dùng (`INSTANCE_ID`, `START_TIME`), nên **bất kỳ instance nào cũng phục vụ được bất kỳ request nào**.
  - Client mang theo `session_id` ở mỗi request.
- **Điểm còn yếu:**
  - Nếu không kết nối được Redis lúc khởi động, app **lặng lẽ fallback** sang `_memory_store` trong RAM và chỉ `print` một cảnh báo. Khi chạy 3 instance, mỗi instance lại có history riêng, đúng lỗi mà thiết kế này muốn tránh. Production nên fail fast hoặc để `/ready` trả 503 thay vì fallback.
  - `append_to_history` dùng kiểu đọc rồi ghi lại (`GET` → sửa → `SETEX`). Hai request cùng session đến song song có thể ghi đè nhau và mất message. Dùng `RPUSH` + `LTRIM` trên một Redis list (như gợi ý `r.lrange(f"history:{user_id}", ...)` trong đề) thì atomic hơn.
  - **Bug nhỏ:** `turn` bị lệch 1. `history` được đọc **sau** khi đã thêm câu hỏi hiện tại, rồi lại cộng thêm 1, nên request đầu tiên của session báo `turn=2` (xem output ở 5.5).

### Exercise 5.4: Load balancing

Chạy từ `05-scaling-reliability/production/` (đã `touch .env.local`):

```bash
docker compose -p k5-day14-scaling up -d --scale agent=3
```

> Không dùng `--build` vì Dockerfile này cũng `apt-get` qua HTTP và bị gateway mạng chặn (giống Part 2). Mình build image `k5-day14-scaling-agent` từ một bản sao Dockerfile chỉ đổi nguồn apt sang `https://`; Dockerfile trong repo không bị sửa.

```text
NAME                       STATUS                    PORTS
k5-day14-scaling-agent-1   Up (healthy)              8000/tcp     instance-6d82ca  172.20.0.3
k5-day14-scaling-agent-2   Up (healthy)              8000/tcp     instance-450526  172.20.0.4
k5-day14-scaling-agent-3   Up (healthy)              8000/tcp     instance-5dcc0a  172.20.0.5
k5-day14-scaling-nginx-1   Up                        0.0.0.0:8080->80/tcp
k5-day14-scaling-redis-1   Up (healthy)              6379/tcp
```

**Nginx phân tán request:** 10 request `POST /chat`, đọc header `X-Served-By` mà `nginx.conf` thêm vào bằng `$upstream_addr`:

```text
req 1  X-Served-By: 172.20.0.5:8000      req 6  X-Served-By: 172.20.0.3:8000
req 2  X-Served-By: 172.20.0.4:8000      req 7  X-Served-By: 172.20.0.5:8000
req 3  X-Served-By: 172.20.0.3:8000      req 8  X-Served-By: 172.20.0.4:8000
req 4  X-Served-By: 172.20.0.5:8000      req 9  X-Served-By: 172.20.0.3:8000
req 5  X-Served-By: 172.20.0.4:8000      req 10 X-Served-By: 172.20.0.5:8000
```

Đây là **round-robin** đều đặn qua 3 instance (4/3/3). `docker compose -p k5-day14-scaling logs agent | grep 'POST /chat'` đếm được agent-1: 4, agent-2: 4, agent-3: 7. Con số này gồm cả 5 request của `test_stateless.py` chạy trước đó.

Docker DNS phân giải tên `agent` ra 3 IP, và `upstream agent_cluster { server agent:8000; }` của Nginx round-robin giữa chúng. Agent không publish port, chỉ Nginx mở cổng 8080 ra ngoài.

**Một instance chết thì traffic chuyển sang instance khác.** Giữa một session, mình chạy `docker stop k5-day14-scaling-agent-2`:

```text
  HTTP 200 turn=2 served_by=instance-450526      <- agent-2
  HTTP 200 turn=3 served_by=instance-6d82ca
  HTTP 200 turn=4 served_by=instance-5dcc0a
== docker stop agent-2 (instance-450526)
  HTTP 200 turn=5 served_by=instance-6d82ca
  HTTP 200 turn=6 served_by=instance-5dcc0a
  HTTP 200 turn=7 served_by=instance-6d82ca
  HTTP 200 turn=8 served_by=instance-5dcc0a
  HTTP 200 turn=9 served_by=instance-6d82ca
  HTTP 200 turn=10 served_by=instance-5dcc0a
== history after failover
  count = 18
  users = ['turn 1', 'turn 2', ..., 'turn 9']   <- đủ 9 lượt, không mất gì
```

Cả 6 request sau khi tắt agent-2 đều **200**. Log Nginx có đúng một dòng `upstream timed out ... upstream: "http://172.20.0.4:8000/chat"`: Nginx thử instance đã chết, timeout, rồi nhờ `proxy_next_upstream error timeout http_503` gửi lại sang instance khác. Client không thấy lỗi, chỉ có request đó chậm hơn. Sau đó Nginx đánh dấu 172.20.0.4 là down, nên các request sau chỉ đi vào 2 instance còn sống.

**Lỗi lúc khởi động phát hiện được:** `nginx` chỉ `depends_on: agent` mà không có `condition: service_healthy`. Mình gọi `/health` qua Nginx ngay sau `up`, khi agent chưa listen, nên Nginx nhận `connect() failed (111: Connection refused)` từ cả 3 upstream. Với mặc định `max_fails=1 fail_timeout=10s`, Nginx đánh dấu cả 3 là down, và request tiếp theo nhận **502** `no live upstreams` trong khoảng 10 giây. Lần chạy đầu của `test_stateless.py` fail vì lý do này (HTTP Error 502). Chờ 11 giây rồi chạy lại thì đạt. Cách sửa: `depends_on: agent: condition: service_healthy` cho nginx, hoặc đặt `max_fails`/`fail_timeout` hợp lý hơn.

### Exercise 5.5: Test stateless

```text
$ python test_stateless.py
============================================================
Stateless Scaling Demo
============================================================

Session ID: 96e00d39-3073-4513-87b5-13ce682d18c0

Request 1: [instance-5dcc0a]
  Q: What is Docker?
  A: Container là cách đóng gói app để chạy ở mọi nơi. Build once, run anywhere!...
Request 2: [instance-5dcc0a]
  Q: Why do we need containers?
Request 3: [instance-6d82ca]
  Q: What is Kubernetes?
Request 4: [instance-5dcc0a]
  Q: How does load balancing work?
Request 5: [instance-450526]
  Q: What is Redis used for?

------------------------------------------------------------
Total requests: 5
Instances used: {'instance-6d82ca', 'instance-5dcc0a', 'instance-450526'}
✅ All requests served despite different instances!

--- Conversation History ---
Total messages: 10
  [user]: What is Docker?...
  [assistant]: Container là cách đóng gói app để chạy ở mọi nơi. Build once...
  ... (đủ 5 cặp user/assistant)
✅ Session history preserved across all instances via Redis!
```

**Giải thích kết quả:**
- 5 câu của **cùng một session** được phục vụ bởi **cả 3 instance**. Request 1, 2, 4 vào `5dcc0a`, request 3 vào `6d82ca`, request 5 vào `450526`.
- Không instance nào giữ history trong RAM. Vậy mà `GET /chat/<id>/history` vẫn trả đủ **10 message** (5 câu hỏi, 5 câu trả lời) theo đúng thứ tự, vì mọi instance cùng đọc và ghi key `session:<id>` trong một Redis chung.
- Nếu state nằm trong RAM, request 3 (sang `6d82ca`) sẽ thấy history trống, và history cuối sẽ bị chia ra mỗi instance giữ một mảnh.
- Thứ tự request không hoàn toàn 1-2-3 vì 3 request health check trước đó đã đẩy lệch vị trí round-robin.
- Script không tự tắt instance nào. Phần "kill instance" đã được mình làm tay ở 5.4: history vẫn đủ 9 lượt sau khi tắt agent-2.

Dọn stack: `docker compose -p k5-day14-scaling down -v`.

---

## Part 6: Final Project

Code nằm trong `06-lab-complete/`, đã sửa hết các `TODO`. `check_production_ready.py` giữ nguyên, không sửa.

### Kết quả `python check_production_ready.py` (chạy đầy đủ, có Docker)

Môi trường chấm: Python trong container Linux `python:3.11-slim` (`os.name` = `posix`, nên gửi được SIGTERM), có Docker CLI nối vào Docker Desktop của máy qua `/var/run/docker.sock`, và mount cả repo để script thấy `.gitignore` ở gốc. Lý do không chạy thẳng trong WSL2: distro Ubuntu chưa bật WSL integration của Docker Desktop (`docker` báo `Exec format error`) và không có `pip`.

```text
================================================================
  📋 Checklist Deliverable
     ✅ Dockerfile (multi-stage, < 500 MB)
     ✅ docker-compose.yml (agent + redis)
     ✅ .dockerignore
     ✅ Health check endpoint (GET /health)
     ✅ Readiness endpoint (GET /ready)
     ✅ API Key authentication
     ✅ Rate limiting
     ✅ Cost guard
     ✅ Config từ environment variables
     ✅ Structured logging
     ✅ Graceful shutdown
     ✅ Public URL ready (Railway / Render config)
----------------------------------------------------------------
  Result: 12/12 tiêu chí đạt · 43/43 checks passed
  🎉 PASS 12/12 — PRODUCTION READY! Deploy nào!
================================================================
```

Một số dòng chi tiết trong cùng lần chạy:

```text
✅ Docker: image < 500 MB — 273 MB
✅ Khi chạy: vượt giới hạn → 429 — 429 sau 5 request thành công (RATE_LIMIT_PER_MINUTE=5)
✅ Khi chạy: state nằm trong Redis — restart agent vẫn bị 429
✅ Khi chạy: Redis mất kết nối → /ready 503 (còn /health vẫn 200)
✅ Khi chạy: hết budget → 402 — 402 ở request thứ 1
✅ Khi chạy: mọi dòng log của app là JSON hợp lệ — 17 dòng JSON
✅ Khi chạy: SIGTERM lúc đang có request → request vẫn 200, process tự thoát — exit code 0
✅ Docker: `docker stop` tắt êm (exit code 0, < 10s) — exit code 0, 0.9s
```

"402 ở request thứ 1" là đúng: cost guard tính chi phí **chung cho cả agent theo ngày** (`cost:day:YYYY-MM-DD` trong Redis). Các lần chạy trước của script trong cùng Redis đã tiêu khoảng 1e-5 USD, lớn hơn ngân sách test 0.000001 USD, nên request đầu tiên bị chặn luôn.

### Làm gì ở từng file

| File | Nội dung |
|------|----------|
| `app/config.py` | `Settings` đọc `PORT`, `ENVIRONMENT`, `LOG_LEVEL`, `AGENT_API_KEY`, `REDIS_URL`, `RATE_LIMIT_PER_MINUTE`, `DAILY_BUDGET_USD`, `MONTHLY_BUDGET_USD` từ env, có giá trị mặc định cho local. Biến số sai định dạng thì quay về mặc định thay vì crash. `AGENT_API_KEY` mặc định rỗng, không có key mặc định nào trong code |
| `app/auth.py` | `APIKeyHeader(name="X-API-Key", auto_error=False)`, thiếu hoặc sai key → **401** (không phải 403/422). So sánh bằng `secrets.compare_digest`. Server chưa đặt key thì từ chối mọi request (fail closed) |
| `app/redis_client.py` | `redis.from_url(...)` chỉ tạo pool, không kết nối lúc import, nên app khởi động được khi chưa có Redis. Timeout 1s. `redis_healthy()` ping, lỗi thì `False` |
| `app/rate_limiter.py` | Sliding window 60s bằng sorted set `rl:<sha256(key)[:16]>`. 4 bước `ZREMRANGEBYSCORE → ZCARD → ZADD → PEXPIRE` gói trong **một Lua script** nên atomic giữa 2 worker. Vượt → **429** kèm `Retry-After` (số giây tới khi request cũ nhất ra khỏi cửa sổ). Không lưu API key dạng rõ trong Redis |
| `app/cost_guard.py` | `check_budget()` đọc `cost:day:*` và `cost:month:*` bằng một lệnh `MGET`, đạt ngưỡng ngày hoặc tháng → **402**. `record_cost()` tính tiền theo token (~4 ký tự/token vì mock LLM không trả usage) rồi `INCRBYFLOAT` + `EXPIRE` trong một pipeline MULTI/EXEC. Key tự hết hạn sau 2 ngày / 32 ngày |
| `app/main.py` | `JsonFormatter` tự viết (mỗi dòng 1 JSON: `ts`, `lvl`, `event` + field truyền qua `extra`). Logger `agent` riêng, `propagate=False`. Middleware log mọi request (`method`, `path`, `status`, `ms`, `request_id`). `/health` không đụng Redis, `/ready` → 503 khi Redis chết. `/ask`: `Depends(verify_api_key)` → `check_rate_limit` → `check_budget` → LLM → `record_cost`. Redis lỗi ở bước check → **503** rõ ràng; lỗi lúc ghi cost sau khi LLM đã trả lời thì vẫn trả 200 và ghi log `cost_record_failed`. `lifespan` ghi log `startup`/`shutdown` và đóng Redis |
| `Dockerfile` | 2 stage `python:3.11-slim`: builder cài vào `/opt/venv`, runtime chỉ copy venv + `app/` + `utils/`. User `agent` (uid 1001). `HEALTHCHECK` gọi `/health` bằng Python (slim không có curl). `CMD ["sh","-c","exec uvicorn ... --port ${PORT:-8000} --workers 2"]`: `exec` làm uvicorn thành PID 1 |
| `.dockerignore` | `.env`, `.env.*` (giữ `.env.example`), `__pycache__/`, `*.pyc`, `venv/`, `.venv/`, `.git/`, `*.md`, `benchmark-observability/`, script chấm, file deploy |
| `docker-compose.yml` | `agent` (build `.`, `env_file: .env` với `required: false`, `REDIS_URL=redis://redis:6379/0`, `depends_on: redis: condition: service_healthy`) + `redis:7-alpine` (healthcheck `redis-cli ping`, AOF, volume). Cổng host đổi được bằng `AGENT_HOST_PORT` (mặc định 8000) |
| `.env.example` | Đủ 8 biến, `AGENT_API_KEY` để trống kèm lệnh tạo key |
| `railway.toml` | `builder = "DOCKERFILE"`, `healthcheckPath = "/health"`, restart `ON_FAILURE`. `AGENT_API_KEY` và `REDIS_URL` đặt trên Railway |
| `render.yaml` | `type: web`, `runtime: docker`, `rootDir: 06-lab-complete`, `healthCheckPath: /health`, `AGENT_API_KEY` dùng `generateValue: true`, `REDIS_URL` lấy `fromService` của một service `keyvalue` |

### Test tay stack Compose

Cổng 8000 trên máy đang bị một project khác dùng, nên chạy `AGENT_HOST_PORT=8060 docker compose -p k5-day14-final up -d --build`, với `.env` chứa key ngẫu nhiên và `RATE_LIMIT_PER_MINUTE=3`:

```text
$ curl -i localhost:8060/health
HTTP/1.1 200 OK
{"status":"ok","environment":"production","uptime_seconds":0.9}

$ curl -i localhost:8060/ready
HTTP/1.1 200 OK
{"status":"ready"}

$ curl -i -X POST localhost:8060/ask -H 'Content-Type: application/json' -d '{"question":"Hello"}'
HTTP/1.1 401 Unauthorized
{"detail":"Missing or invalid API key"}
# sai key → 401

# 4 request có key đúng (giới hạn 3/phút):
HTTP/1.1 200 OK   {"question":"What is docker?","answer":"Container là cách đóng gói app ...","usage":{"input_tokens":3,"output_tokens":18,"cost_usd":...}}
HTTP/1.1 200 OK
HTTP/1.1 200 OK
HTTP/1.1 429 Too Many Requests
retry-after: 60
{"detail":"Rate limit exceeded: 3 requests / 60s"}

# docker compose stop redis
health 200
{"detail":"Not ready: Redis unavailable"} -> ready 503
{"detail":"Rate limiter unavailable (Redis)"} ask 503
# docker compose start redis
{"status":"ready"} -> after redis back: ready 200     <- tự hồi phục, không cần restart agent

# docker compose stop agent
stop took 1.5s, exit=0
INFO:     Waiting for application shutdown.
INFO:     Application shutdown complete.
```

Log của app (mỗi dòng là một JSON, 2 dòng `startup`/`shutdown` vì có 2 worker):

```text
{"ts": "2026-11-26T09:07:15.303+00:00", "lvl": "INFO", "logger": "agent", "event": "startup", "environment": "production", "redis_ok": true, "rate_limit_per_minute": 10}
{"ts": "2026-11-26T09:07:16.565+00:00", "lvl": "INFO", "logger": "agent", "event": "llm_call", "user_id": "u1", "input_tokens": 4, "output_tokens": 19, "cost_usd": 1.2e-05}
{"ts": "2026-11-26T09:06:16.574+00:00", "lvl": "INFO", "logger": "agent", "event": "request", "method": "POST", "path": "/ask", "status": 429, "ms": 2.0, "request_id": "1f39b65c111c"}
{"ts": "2026-11-26T09:07:37.993+00:00", "lvl": "INFO", "logger": "agent", "event": "shutdown", "reason": "SIGTERM / server stop, in-flight requests drained"}
```

Input sai (có key đúng): mã lỗi rõ ràng, body JSON, không lộ stack trace:

```text
{"question":""}          → 422 string_too_short
{"q":"hi"}               → 422 missing "question"
{"question":             → 422 json_invalid
question 2001 ký tự      → 422 (max_length=2000)
GET /ask                 → 405 Method Not Allowed
```

### Câu hỏi "Cần hiểu" của CP5

- **Vì sao `/health` trả 200 khi Redis chết còn `/ready` trả 503:** `/health` là liveness, fail thì platform **restart** container. Redis chết mà `/health` fail thì mọi instance bị restart liên tục, trong khi restart không làm Redis sống lại. `/ready` là readiness, fail thì load balancer chỉ **ngừng gửi traffic** vào instance đó. Ở test trên, Redis lên lại thì `/ready` tự về 200, agent không phải restart.
- **Vì sao rate limit phải nằm trong Redis:** Dockerfile chạy 2 worker, mỗi worker là một process riêng. Đếm bằng dict trong RAM thì mỗi worker có bộ đếm riêng (giới hạn thực tế thành 2×), và restart là mất hết. Script kiểm đúng điều này: sau restart vẫn bị 429.
- **Vì sao dùng Lua script:** `ZCARD` rồi `ZADD` bằng hai lệnh riêng thì 2 worker có thể cùng đọc thấy "còn 1 chỗ" rồi cùng cho qua. Lua chạy atomic trong Redis.
- **Graceful shutdown:** uvicorn đã xử lý SIGTERM sẵn (ngừng nhận kết nối mới, chờ request đang chạy xong, chạy phần sau `yield` của lifespan). Vì vậy mình **không** tự đăng ký signal handler, tránh đè mất handler của uvicorn. Trong Docker, `exec` trong CMD làm uvicorn thành PID 1, nên nhận được SIGTERM khi `docker stop` (exit 0 sau 0.9s, thay vì 137 do bị SIGKILL sau 10s).

### Vấn đề gặp và cách xử lý

- **`/ready` mất ~4s mới trả 503 khi `docker compose stop redis`.** Lúc đầu nghĩ do redis-py retry, nhưng đo thì không có retry mặc định (ping tới IP chết mất đúng 1.0s). Đo tiếp trong container: `socket.getaddrinfo("redis")` mất **4.0s** rồi mới báo `gaierror`. Khi container redis dừng, tên `redis` không còn trong DNS nội bộ của Docker nên bị forward lên DNS ngoài. `socket_connect_timeout` không tính phần DNS. `/ready` vẫn trả đúng 503 (trong script chấm dùng `127.0.0.1`, không qua DNS). Mình giảm `socket_timeout` xuống 1s và bỏ `health_check_interval` để không cộng thêm thời gian chờ.
- **Cổng 8000 bị một project khác chiếm** → thêm `AGENT_HOST_PORT` vào compose, mặc định vẫn 8000.
- **Chạy script trên Python Windows bị `UnicodeEncodeError`** (console cp1252 không in được emoji) → đặt `PYTHONIOENCODING=utf-8`. Bản Windows chỉ dùng cho `--static-only`, vì không gửi được SIGTERM.

---

## Part 7: Benchmark & Observability (CP7, Bước 1)

Số liệu load test và eval (Exercise 7.2, 7.3) nằm trong [BENCHMARK_REPORT.md](BENCHMARK_REPORT.md), mục 1–3, kèm JSON trong `06-lab-complete/benchmark-observability/develop/reports/`. Phần dưới là Exercise 7.1.

### Exercise 7.1: Đọc metrics của agent

Gọi `POST /ask` trên v2 (cổng 8002) với câu "Prometheus thu thập metrics như thế nào?" rồi `curl -s localhost:8002/metrics | grep -v "^#"`:

```text
http_requests_total{method="POST",route="/ask",status="200"} 1.0
agent_in_flight_requests 0.0
http_request_duration_seconds_bucket{le="0.2",method="POST",route="/ask"} 2.0
http_request_duration_seconds_bucket{le="+Inf",method="POST",route="/ask"} 2.0
llm_tokens_total{model="mock-llm-small",type="input"} 91.0
llm_tokens_total{model="mock-llm-small",type="output"} 55.0
llm_cost_usd_total{model="mock-llm-small"} 4.6649999999999996e-05
agent_question_length_chars_bucket{le="50.0"} 1.0
agent_question_length_chars_count 1.0
agent_question_length_chars_sum 40.0
agent_info{model="mock-llm-small",version="v2"} 1.0
```

**1. Ví dụ cho mỗi loại metric:**

| Loại | Ví dụ | Đặc điểm |
|------|-------|----------|
| Counter | `http_requests_total`, `llm_tokens_total`, `llm_cost_usd_total` | Chỉ tăng (reset về 0 khi restart). Dùng `rate()` để ra số/giây |
| Gauge | `agent_in_flight_requests`, `agent_info` | Lên xuống được: số request đang xử lý tại thời điểm scrape |
| Histogram | `http_request_duration_seconds`, `agent_question_length_chars` | Sinh ra các series `_bucket{le=...}` (cộng dồn), `_count`, `_sum`; tính percentile bằng `histogram_quantile(0.95, rate(..._bucket[5m]))` |

**2. Nếu dùng `request.url.path` làm label `route`:** mỗi URL lạ mà bot quét (`/wp-admin`, `/.env`, `/a1b2c3`...) sẽ tạo một **time series mới** cho `http_requests_total`, và **14 series mới** cho histogram latency (11 bucket trong `LATENCY_BUCKETS` + bucket `+Inf` + `_count` + `_sum`). Bot gọi hàng nghìn URL ngẫu nhiên là thành hàng chục nghìn series. Prometheus giữ mỗi series trong RAM và index, nên tốn RAM, query chậm, có thể OOM. Đây là **cardinality bùng nổ**, và kẻ tấn công điều khiển được số series. Thử trên v1: gọi 5 URL lạ thì chỉ sinh **một** series:

```text
http_requests_total{method="GET",route="unmatched",status="404"} 5.0
```

Dùng route template (`/ask`, `/health`) giữ số series cố định, bằng số route thật cộng 1 (`unmatched`).

**Nhiệm vụ: metric `agent_question_length_chars`.** Đã thêm vào `develop/app.py` một `Histogram` với buckets `(20, 50, 100, 200, 500, 1000, 2000)`, gọi `QUESTION_LENGTH.observe(len(body.question))` đầu hàm `ask()`. Kết quả ở trên: câu hỏi 40 ký tự rơi vào bucket `le="50"`. Không dùng label `length=...` vì độ dài có tới 2000 giá trị khác nhau, sẽ lại thành cardinality cao.

**Vấn đề gặp khi chạy trên Windows:** `run_eval.py` ghi JSON bằng `Path.write_text()` không chỉ định encoding, nên trên Windows bị `UnicodeEncodeError` (cp1252 không có chữ tiếng Việt) và `eval_v1.json` bị ghi dở thành file rỗng. Không sửa script; chạy lại với `PYTHONUTF8=1` (bật UTF-8 mode của Python). Ngoài ra, `curl` trong Git Bash gửi body tiếng Việt bị sai encoding (server trả 400), nên phải gửi bằng `--data-binary @file.json` từ file UTF-8.

---

## AI log

| Lần | Hỏi AI gì | Nhận được gì | Tự sửa / tự kiểm tra thế nào |
|-----|-----------|--------------|------------------------------|
| 1 | Nhờ Claude Code (Opus 5.5) làm CP1: đọc `develop/app.py` và `production/app.py`, chạy hai bản, điền Part 1 | Danh sách anti-pattern có số dòng, output curl thật, bảng so sánh, hai lỗi phát hiện thêm (logging bị nuốt, `.env` không được đọc) | Đối chiếu từng số dòng với `develop/app.py`; tự chạy lại các lệnh curl ở trên; kiểm tra `grep dotenv` chỉ thấy trong `requirements.txt` |
| 2 | Nhờ Claude Code (Opus 5.5) làm CP2: trả lời Exercise 2.1, build và chạy hai image, chạy stack Compose, vẽ sơ đồ | Câu trả lời 2.1, số đo kích thước image, sơ đồ stack, output test qua Nginx; cách vòng qua lỗi apt do gateway chặn HTTP (build từ bản sao Dockerfile dùng nguồn apt HTTPS) | Đối chiếu số MB với `docker images` và `docker image inspect`; tính lại % chênh lệch; kiểm tra Dockerfile trong repo không bị sửa (`git status`) |
| 3 | Nhờ Claude Code (Opus 5.5) làm CP3: đọc code Part 4, chạy bản develop và production, viết `check_budget` bằng Redis | Output 401/403/200/422/429 (đã che token), phân tích JWT và rate limiter, bản `check_budget` dùng Lua script atomic, phép thử race condition so với lời giải mẫu | Tự chạy lại vòng lặp 20 request để thấy 429; chạy lại test cost guard với Redis trong Docker; đối chiếu số dòng trong `app.py`, `auth.py`, `rate_limiter.py`, `cost_guard.py` |
| 4 | Nhờ Claude Code (Opus 5.5) làm CP4: chạy health check và graceful shutdown trong container Linux, chạy stack 3 instance, `test_stateless.py`, tắt một instance giữa session | Output health/ready, phép thử SIGTERM, phân tích liveness và readiness, các lỗi phát hiện được (event loop bị chặn, 502 lúc khởi động, `turn` lệch 1) | Tự chạy lại `docker compose -p k5-day14-scaling up -d --scale agent=3` và `python test_stateless.py`; đối chiếu `X-Served-By` với IP từng container (`docker inspect`) |
| 5 | Nhờ Claude Code (Opus 5.5) làm CP5: đọc `check_production_ready.py`, sửa hết TODO trong `06-lab-complete/`, chạy script đầy đủ trong container Linux | Code cho 12 tiêu chí (rate limit bằng Lua script, cost guard theo ngày/tháng, log JSON, Dockerfile multi-stage 273 MB, compose, `railway.toml` + `render.yaml`), kết quả `PASS 12/12`, test tay stack Compose, phân tích `/ready` chậm 4s do DNS | Chạy lại `check_production_ready.py` sau lần sửa cuối (vẫn 12/12, 43/43); tự `docker compose stop redis` để thấy `/ready` 503 rồi về 200; đo `getaddrinfo("redis")` để xác nhận nguyên nhân 4s; kiểm `git diff` không đụng tới script chấm |
| 6 | Nhờ Claude Code (Opus 5.5) làm CP6: cài Railway CLI, tạo service agent + Redis, đặt biến, deploy `06-lab-complete/`, viết `DEPLOYMENT.md` và Part 3 | URL public, kết quả 4 lệnh tự kiểm (200/200/401/200), phép thử 429 trên cloud, so sánh `railway.toml`/`render.yaml`, mô tả pipeline Cloud Run; phát hiện PowerShell làm key sai do thêm BOM + `\r\n` | Mình tự đăng nhập Railway trên trình duyệt; tự chạy lại 4 lệnh curl; so sánh độ dài và nội dung key trên Railway với key local; kiểm `git check-ignore` để chắc file key không bị commit |
| 7 | Nhờ Claude Code (Opus 5.5) làm CP7: chạy agent v1/v2, load test 4 mức concurrency và 3 mức `MOCK_SLOW_RATE`, eval v1/v2, sửa `KNOWLEDGE_BASE`, viết job CI, điền `BENCHMARK_REPORT.md` mục 1–3 | 10 file JSON trong `develop/reports/`, metric `agent_question_length_chars`, 2 tài liệu mới cho KB (0 regression), `.github/workflows/eval.yml`, phân tích RPS bão hoà ở c=100 và tail latency; cách vòng qua lỗi encoding cp1252 trên Windows (`PYTHONUTF8=1`) | Đối chiếu từng con số trong `BENCHMARK_REPORT.md` với file JSON; tính lại các tỉ lệ (avg +19%, p99 ×3.4, cost/câu đúng ×11); chạy lại eval cuối thấy `Quality gate ... ✅ PASS` |
| 8 | Nhờ Claude Code (Opus 5.5) làm CP8: bật stack observability, benchmark scale 1 vs 3 bằng Locust headless, đọc dashboard, tìm trace chậm/lỗi, chạy 5 thí nghiệm phá hệ thống có đo thời gian, chụp 4 ảnh Part 7, điền `BENCHMARK_REPORT.md` mục 4–6 | Sửa lỗi `ModuleNotFoundError: uvicorn` trong Dockerfile production (`PYTHONUSERBASE`), cổng Grafana đổi được; số liệu A–E (firing sau 85/140/146/45 s, E không alert); phát hiện ngưỡng cost $2/giờ luôn firing ở tải nền; ảnh chụp bằng Edge headless (Playwright) | Đối chiếu bảng scale với `scale_*_stats.csv`, bảng thí nghiệm với `chaos_experiments.json`; mở xem từng ảnh để chắc trace lỗi có event `exception` và trang Alerts có ≥ 2 alert firing |
