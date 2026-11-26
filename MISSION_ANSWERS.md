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

## AI log

| Lần | Hỏi AI gì | Nhận được gì | Tự sửa / tự kiểm tra thế nào |
|-----|-----------|--------------|------------------------------|
| 1 | Nhờ Claude Code (Opus 5.5) làm CP1: đọc `develop/app.py` và `production/app.py`, chạy hai bản, điền Part 1 | Danh sách anti-pattern có số dòng, output curl thật, bảng so sánh, hai lỗi phát hiện thêm (logging bị nuốt, `.env` không được đọc) | Đối chiếu từng số dòng với `develop/app.py`; tự chạy lại các lệnh curl ở trên; kiểm tra `grep dotenv` chỉ thấy trong `requirements.txt` |
| 2 | Nhờ Claude Code (Opus 5.5) làm CP2: trả lời Exercise 2.1, build và chạy hai image, chạy stack Compose, vẽ sơ đồ | Câu trả lời 2.1, số đo kích thước image, sơ đồ stack, output test qua Nginx; cách vòng qua lỗi apt do gateway chặn HTTP (build từ bản sao Dockerfile dùng nguồn apt HTTPS) | Đối chiếu số MB với `docker images` và `docker image inspect`; tính lại % chênh lệch; kiểm tra Dockerfile trong repo không bị sửa (`git status`) |
