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

## AI log

| Lần | Hỏi AI gì | Nhận được gì | Tự sửa / tự kiểm tra thế nào |
|-----|-----------|--------------|------------------------------|
| 1 | Nhờ Claude Code (Opus 5.5) làm CP1: đọc `develop/app.py` và `production/app.py`, chạy hai bản, điền Part 1 | Danh sách anti-pattern có số dòng, output curl thật, bảng so sánh, hai lỗi phát hiện thêm (logging bị nuốt, `.env` không được đọc) | Đối chiếu từng số dòng với `develop/app.py`; tự chạy lại các lệnh curl ở trên; kiểm tra `grep dotenv` chỉ thấy trong `requirements.txt` |
