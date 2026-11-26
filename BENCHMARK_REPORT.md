# Benchmark & Observability Report — Day 14

> Mọi con số lấy từ report JSON trong `06-lab-complete/benchmark-observability/develop/reports/` (bản copy nộp kèm ở `reports/`), không ước lượng.

**Họ tên:** Nguyễn Quang Thành (2A202604085)
**Ngày chạy:** 2026-11-26 (phần 1–3, CP7, develop); 2026-11-26 23:50 → 2026-11-27 00:21 giờ VN (phần 4–5, CP8, production stack).
**Môi trường:** Laptop Windows 11, Intel Core i5-1135G7 (4 nhân / 8 luồng), RAM 11.7 GB. Phần develop chạy Python 3.13.12 native trên Windows (virtualenv, đúng `requirements.txt`), agent và công cụ load test chạy **trên cùng một máy**. Agent v1 ở cổng 8001, v2 ở cổng 8002, mỗi agent là 1 process uvicorn (1 event loop).

---

## 1. SLO của agent

| SLI | SLO | Lý do chọn ngưỡng này |
|---|---|---|
| p95 latency `/ask` | < 500 ms | Mock LLM mất khoảng 160–260 ms cho mỗi câu (base 120 + jitter 60 + phần theo độ dài prompt). 500 ms là khoảng 2 lần mức đó, đủ chỗ cho retrieval và hàng đợi khi tải vừa, mà người dùng vẫn thấy "tức thì". Đây cũng là ngưỡng mặc định của `load_test.py`. Đặt theo p95 chứ không theo avg, xem mục 2.2 |
| Error rate `/ask` | < 2 % | Upstream LLM tự lỗi khoảng 1% (`MOCK_ERROR_RATE=0.01`), nên chừa gấp đôi để không báo động oan vì nhiễu ngẫu nhiên. Vượt 2% nghĩa là có gì đó tệ hơn mức bình thường của provider |
| Accuracy trên golden dataset | ≥ 85 % | Cũng là ngưỡng của job CI (Exercise 7.3). Golden dataset có 23 câu: 85% tức tối đa sai 3 câu. Kèm điều kiện **không regression**: câu nào baseline đúng thì bản mới không được sai |

---

## 2. Benchmark hiệu năng (develop, `load_test.py`)

### 2.1 Concurrency vs latency (agent v2)

Lệnh: `python load_test.py --url http://localhost:8002 --requests 300 --concurrency <c> --out reports/load_v2_c<c>.json`

| Concurrency | RPS | p50 (ms) | p95 (ms) | p99 (ms) | Error rate | SLO |
|---|---|---|---|---|---|---|
| 1 | 3.66 | 201.9 | 235.8 | 1717.3 | 1.00 % (3 × 503) | ✅ PASS |
| 10 | 30.04 | 201.6 | 1684.9 | 1719.9 | 0.67 % (2 × 503) | ❌ FAIL (p95) |
| 50 | 100.02 | 213.8 | 553.6 | 1736.2 | 0.33 % (1 × 503) | ❌ FAIL (p95) |
| 100 | 54.17 | 602.1 | 3396.3 | 3548.9 | 0.33 % (1 × 503) | ❌ FAIL (p95) |

Nguồn: `load_v2_c1.json`, `load_v2_c10.json`, `load_v2_c50.json`, `load_v2_c100.json`.

**Nhận xét:** RPS tăng **gần tuyến tính** từ c=1 tới c=10 rồi tăng chậm lại, tới c=100 thì **giảm**.

- `load_test.py` là load test **vòng kín** (closed loop): mỗi worker gửi request tiếp theo ngay khi nhận được response. Vì vậy RPS ≈ concurrency / latency trung bình (định luật Little). c=1: 1 / 0.2748 s ≈ 3.64, khớp 3.66. c=10: 10 / 0.3016 s ≈ 33, đo được 30.
- Mock LLM dùng `asyncio.sleep`, không tốn CPU, nên đáng lẽ server phục vụ được nhiều request song song. Thực tế tới c=50 thì RPS (100) đã thấp hơn mức Little dự đoán (50 / 0.3157 ≈ 158), và p90 lên 521 ms. Nghĩa là **request bắt đầu phải xếp hàng**.
- Ở c=100, p50 lên 602 ms (gấp 3 lần) và RPS tụt về 54. Nút thắt không phải LLM mà là **CPU của một process uvicorn duy nhất**: một event loop phải làm hết parse JSON, validate pydantic, ghi log JSON cho mỗi request, cập nhật metrics; trong khi `load_test.py` chạy trên **cùng laptop** cũng giành CPU để mở 100 kết nối và đo thời gian. 300 request chia cho 100 worker chỉ còn 3 vòng mỗi worker, nên chi phí mở 100 kết nối TCP lúc đầu chiếm tỷ trọng lớn.
- Kết luận: agent này chịu tốt khoảng **30–50 request đồng thời mỗi process**. Muốn hơn thì phải scale ngang (nhiều worker/instance sau load balancer, phần 5), và load generator nên chạy ở máy khác.
- p95 của c=10 (1684.9 ms) cao hơn c=50 (553.6 ms) **không có nghĩa** tải thấp chậm hơn. Với `MOCK_SLOW_RATE=0.03`, khoảng 3% request bị cộng thêm 1500 ms, nằm ngay sát ngưỡng 5% của p95. Với 300 mẫu, chỉ cần một lần chạy "xui" có trên 15 request chậm là p95 nhảy sang vùng 1.7 s. Đây là ví dụ thật cho thấy **p95 không ổn định khi tỷ lệ request chậm gần 5%**. Muốn so sánh chắc chắn thì phải chạy nhiều mẫu hơn (`--duration 60`) hoặc lặp lại vài lần.

### 2.2 Tail latency

Khởi động lại v2 với từng giá trị `MOCK_SLOW_RATE`, mỗi lần chạy `--requests 300 --concurrency 20`.

| `MOCK_SLOW_RATE` | avg (ms) | p95 (ms) | p99 (ms) |
|---|---|---|---|
| 0 | 219.8 | 468.0 | 498.1 |
| 0.03 (mặc định) | 261.5 | 500.6 | 1714.3 |
| 0.1 | 345.9 | 1688.9 | 1717.9 |

Nguồn: `load_v2_slow_0.json`, `load_v2_slow_0.03.json`, `load_v2_slow_0.1.json`. RPS lần lượt 88.76 → 56.76 → 47.86.

**Nhận xét:** **p99** nhạy nhất, rồi tới **p95**, còn **avg** gần như không phản ánh gì.

- Từ 0 lên 0.03: avg chỉ tăng **19%** (219.8 → 261.5 ms), nhưng p99 tăng **3.4 lần** (498 → 1714 ms). 3% request chậm nằm hết vào nhóm 1% cuối, nên p99 "thấy" ngay, còn avg bị 97% request nhanh kéo xuống.
- Từ 0.03 lên 0.1: p95 nhảy **3.4 lần** (500.6 → 1688.9 ms) vì giờ 10% request chậm, vượt ngưỡng 5% của p95. Avg chỉ tăng thêm 32%.
- **Vì sao SLO không đặt theo average:** average có thể vẫn trông "ổn" (345.9 ms, dưới 500 ms) trong khi **1 trên 10 người dùng phải chờ hơn 1.7 giây**. Đúng nhóm người dùng bị trải nghiệm tệ nhất lại là nhóm bị average che đi. SLO theo p95/p99 cam kết trực tiếp "95%/99% người dùng nhanh hơn X", và báo động khi phần đuôi (tail) xấu đi.
- RPS cũng giảm theo (88.76 → 47.86): test vòng kín nên mỗi request chậm giữ một worker 1.7 s. Tail latency vì vậy làm giảm cả throughput.
- Lưu ý: ngay cả khi `MOCK_SLOW_RATE=0`, p95 vẫn là 468 ms, gấp đôi p50 (202 ms), dù mock không sinh request chậm. Phần chênh này là thời gian chờ trong hàng đợi của event loop khi 20 request cùng lúc (và load generator chạy chung máy). Lần chạy này cũng có 6/300 lỗi 503 (2.00%, sát ngưỡng SLO), do lỗi upstream ngẫu nhiên 1% cộng nhiễu mẫu.

---

## 3. Benchmark chất lượng (develop, `eval/run_eval.py`)

Golden dataset: 23 câu, chấm theo keyword (đạt khi ≥ 60% keyword xuất hiện).

| Chỉ số | Agent v1 | Agent v2 | Agent v2 (sau khi sửa KB) |
|---|---|---|---|
| Accuracy | 4.35 % (1/23) | 91.3 % (21/23) | 100 % (23/23) |
| Avg tokens / câu | 56.8 | 108.8 | 116.9 |
| Tổng cost (USD) | 0.000400 | 0.000758 | 0.000818 |
| Cost / câu đúng (USD) | 0.00039975 | 0.00003607 | 0.00003557 |
| Latency p50 / p95 (ms) | 180.4 / 1502.0 | 216.1 / 235.1 | 215.5 / 1567.5 |
| Quality gate | ❌ FAIL (min 80%) | ✅ PASS (min 80%, so với baseline v1: 0 regression) | ✅ PASS (min 100%, so với baseline v2: 0 regression) |

Nguồn: `eval_v1.json`, `eval_v2.json`, `eval_v2_fixed.json`. Lệnh cuối: `python eval/run_eval.py --url http://localhost:8002 --min-accuracy 1.0 --baseline reports/eval_v2.json --out reports/eval_v2_fixed.json` in `Quality gate (accuracy ≥ 100%, không regression): ✅ PASS`.

**Những câu v2 trả lời sai ban đầu và cách bạn sửa:**

| ID | Keyword bị thiếu | Bạn đã sửa gì |
|---|---|---|
| `security-02` (JWT khác gì API key) | `token`, `hết hạn`, `chữ ký` | Retrieval không tìm được tài liệu nào nên v2 trả câu chung chung. Thêm vào `KNOWLEDGE_BASE` (file `develop/utils/mock_llm.py`) một tài liệu kích hoạt bằng `jwt` / `json web token`, giải thích API key là chuỗi cố định không hết hạn, còn JWT là token có **chữ ký** số, chứa thông tin user và thời điểm **hết hạn**, server chỉ cần kiểm chữ ký |
| `scaling-03` (Kubernetes HPA) | `cpu`, `memory`, `custom metrics` | Thêm tài liệu kích hoạt bằng `hpa` / `kubernetes` / `autoscal`: HPA tăng giảm số pod theo **CPU**, **memory** hoặc **custom metrics** (RPS, độ dài hàng đợi, latency từ Prometheus) |

Để **không gây regression**, mình chọn từ khoá kích hoạt không xuất hiện trong bất kỳ câu hỏi nào khác của golden dataset, và thêm 2 tài liệu ở **cuối** danh sách. `retrieve_context` sắp xếp ổn định theo số keyword trùng, nên với các câu đang đúng, tài liệu cũ vẫn được chọn. Kết quả so sánh với baseline v2: cải thiện 2 câu, 0 câu regression.

**Nhận xét về trade-off chất lượng / chi phí / latency giữa v1 và v2:**

- **Chất lượng:** v2 có retrieval (RAG) nên tăng từ 1/23 lên 21/23 câu đúng (23/23 sau khi bổ sung tài liệu). v1 chỉ đúng câu "Deploy nghĩa là gì?" nhờ khớp keyword `deploy`.
- **Chi phí mỗi request:** v2 tốn gần **gấp đôi** token (108.8 so với 56.8) vì prompt phải chứa thêm tài liệu được retrieve. Tổng cost tăng 90% (0.000400 → 0.000758 USD).
- **Chi phí trên mỗi câu đúng** mới là con số đáng so sánh: v1 tốn 0.00039975 USD mà chỉ đúng 1 câu, v2 tốn 0.00003607 USD mỗi câu đúng, tức **rẻ hơn khoảng 11 lần**. Nhìn "cost / câu" sẽ chọn nhầm v1 rẻ hơn, trong khi tiền trả cho v1 gần như phí hoàn toàn vì câu trả lời sai. Sau khi sửa KB, mỗi câu tốn thêm 8 token, nhưng cost / câu đúng còn giảm nhẹ (0.00003557).
- **Latency:** v2 có thêm bước retrieval khoảng 20 ms, và prompt dài hơn làm mock tăng thêm `input_tokens × 0.2` ms. p50 tăng từ 180 lên 216 ms (+36 ms), vẫn nằm trong SLO 500 ms. p95 của từng lần eval (1502 / 235 / 1567 ms) **không dùng để so sánh được**: 23 mẫu quá ít, chỉ cần 2 câu dính request chậm ngẫu nhiên (3%) là p95 vượt 1.5 s. Latency phải đo bằng load test (mục 2), còn eval dùng để đo độ đúng.
- **Kết luận:** v2 đáng được deploy. Tốn thêm khoảng 50 token và khoảng 36 ms mỗi câu, đổi lại chất lượng tăng hơn 20 lần và chi phí trên mỗi câu đúng giảm 11 lần.

### 3.1 Quality gate trong CI

File [`.github/workflows/eval.yml`](.github/workflows/eval.yml) chạy khi có pull request đổi code trong `develop/`:

1. Cài `requirements.txt`, bật agent v2 với `MOCK_ERROR_RATE=0` (để lỗi upstream ngẫu nhiên không làm job fail oan), chờ `/health` trả 200.
2. Chạy `eval/run_eval.py --min-accuracy 0.85 --baseline reports/eval_v2_fixed.json`.
3. `run_eval.py` thoát với **exit code 1** khi accuracy dưới 85% **hoặc** có câu regression so với baseline. Exit code ≠ 0 làm step fail, kéo theo job fail và check `quality-gate` hiện đỏ trên PR.
4. Bật branch protection cho `main` với "Require status checks to pass" và chọn `quality-gate / eval`, thì PR làm giảm chất lượng **không merge được**. Report `eval_ci.json` và log agent được upload làm artifact để xem câu nào sai.

---

## 4. Observability stack (production)

Chạy ngày 2026-11-27 (khoảng 00:00–00:21 giờ VN) bằng `docker compose -p k5-day14-observability`, trên Docker Desktop của cùng laptop. Hai thay đổi so với đề để stack chạy được trên máy này:

1. **Sửa lỗi Dockerfile của `production/`:** agent crash ngay khi khởi động với `ModuleNotFoundError: No module named 'uvicorn'`. Builder cài package bằng `pip install --user` rồi copy sang `/home/agent/.local`, nhưng user `agent` được tạo với home `/app` (`useradd -d /app`), nên Python tìm user site-packages ở `/app/.local`. Đã thêm `ENV PYTHONUSERBASE=/home/agent/.local` (đúng lỗi mà CODE_LAB Part 6 Step 8 cảnh báo).
2. **Cổng Grafana đổi được:** cổng 3000 trên máy đang bị một project khác dùng, nên `docker-compose.yml` đổi thành `"${GRAFANA_PORT:-3000}:3000"` (mặc định vẫn 3000) và lần chạy này dùng `GRAFANA_PORT=3001`.

Ngoài ra đã chép 2 tài liệu KB sửa ở CP7 (JWT, Kubernetes HPA) sang `production/utils/mock_llm.py`, nên stack trả lời đúng cả câu "Kubernetes HPA..." mà `locustfile.py` có hỏi.

Kiểm tra nhanh qua Nginx: `POST /ask` trả 200 kèm `X-Trace-ID` và `X-Served-By`. `GET /metrics` qua cổng 8080 trả **404**: Nginx cố ý chặn để không lộ thông tin nội bộ (route, lưu lượng, version) ra ngoài; Prometheus vẫn scrape trực tiếp từng container trong mạng `obs_net`. Unit test alert rules: `promtool test rules /p/alert_rules_test.yml` báo `SUCCESS` (exit 0).

### 4.1 Screenshot

- [x] Dashboard Grafana khi đang có tải: [`screenshots/grafana-dashboard.png`](screenshots/grafana-dashboard.png) (Locust 30 user, 2 instance, 15 phút gần nhất; thấy cả 2 đợt benchmark 100 user lúc 23:52–23:57)
- [x] Một trace chậm trong Jaeger: [`screenshots/jaeger-slow-trace.png`](screenshots/jaeger-slow-trace.png) (span `chat mock-llm-small` chiếm 1.8 s / 1.85 s)
- [x] Một trace lỗi trong Jaeger: [`screenshots/jaeger-error-trace.png`](screenshots/jaeger-error-trace.png) (event `exception`, `LLMError`, HTTP 503)
- [x] Trang Alerts của Prometheus: [`screenshots/prometheus-alert-firing.png`](screenshots/prometheus-alert-firing.png), **3 alert cùng firing**: `AgentHighErrorRate`, `AgentInstanceDown`, `LLMCostBurnRateHigh`

**Đọc dashboard khi có tải (Exercise 7.4)**, số lấy từ Prometheus lúc 00:02:32, Locust 30 user, 2 instance:

| Câu hỏi | Trả lời |
|---|---|
| p95 và avg là bao nhiêu, khoảng cách nói lên gì? | avg **226.6 ms**, p50 174.6 ms, p95 **292.1 ms**, p99 **1806 ms**. p95 chỉ cao hơn avg ~30%, nhưng p99 gấp 8 lần avg: phân bố có đuôi dài (khoảng 3% request bị `MOCK_SLOW_RATE` cộng 1.5 s). Avg trông ổn trong khi cứ 100 người thì có khoảng 1–3 người chờ gần 2 giây |
| Nginx có chia đều cho 2 instance không? | Có: `172.20.0.7` **9.18 req/s**, `172.20.0.8` **9.20 req/s**. Round-robin trên `upstream agent_cluster`, và 2 đường trong panel "Requests/s theo instance" gần như trùng nhau |
| Vì sao input tokens/s lớn hơn output tokens/s? | input **1428/s**, output **758/s** (gần gấp đôi). Agent v2 nhét vào prompt cả system prompt + tài liệu retrieve được + câu hỏi, trong khi câu trả lời chỉ là một đoạn ngắn. Đây chính là chi phí của RAG; với model thật, giá output đắt hơn input (bảng giá mock: 0.0006 so với 0.00015 USD/1K) nên cost không tỉ lệ thuận với tổng token |
| `curl http://localhost:8080/metrics` trả gì, vì sao? | **404**. `nginx.conf` có `location = /metrics { return 404; }`: metrics là thông tin nội bộ, chỉ Prometheus được đọc, bằng cách scrape thẳng `agent:8000` qua DNS nội bộ, không đi qua Nginx |

### 4.2 Thí nghiệm "phá hệ thống"

Locust 30 user chạy liên tục. Mỗi thí nghiệm đổi biến trong `production/.env`, chạy `docker compose -p k5-day14-observability up -d --scale agent=2 agent`, rồi poll `GET /api/v1/alerts` mỗi 5 s. "Thời gian" tính từ lúc lệnh `up -d` xong (container mới đã chạy). Số liệu thô: [`benchmark-results/chaos_experiments.json`](benchmark-results/chaos_experiments.json).

Baseline (00:03:46): error rate 0.9%, p95 292 ms, p99 1818 ms, avg 230 ms, 18.6 req/s, cost **$2.45/giờ**, retrieval hit ratio 100%, 2 instance up.

| # | Thay đổi | Alert nào firing | Thời gian từ lúc đổi → firing | Panel nào phản ánh rõ nhất |
|---|---|---|---|---|
| A | `MOCK_ERROR_RATE=0.2` | `AgentHighErrorRate` (error rate 17.3%) | pending sau **25 s**, firing sau **85 s** (`for: 1m`). Trả về bình thường thì resolve sau 55 s | **Error rate** (0.9% → 17.3%, chuyển đỏ); "LLM calls theo kết quả" (đường `error` tăng); Jaeger đầy trace `error=true`. p95 gần như không đổi (289 ms) vì lỗi trả về nhanh |
| B | `MOCK_SLOW_RATE=0.3` | `AgentHighLatencyP95` (p95 1917 ms) | pending sau **20 s**, firing sau **140 s** (`for: 2m`) | **Latency p95** (292 → 1917 ms) và "LLM latency p95" (198 → 1918 ms, cho biết chậm nằm ở LLM). avg chỉ lên 643 ms, p99 1983 ms. RPS giảm 18.6 → 15.1 vì user phải chờ lâu hơn |
| C | `LLM_MODEL=mock-llm-large` | `LLMCostBurnRateHigh` | firing sau khoảng **146 s** (đổi lúc 00:11:32, firing lúc 00:13:58; cửa sổ `rate[5m]` + `for: 2m`). Lúc đổi, alert này đang inactive vì cost đã tụt xuống $1.92/giờ sau các lần recreate | **Cost burn rate**: $1.92 → **$17.11/giờ** (gấp ~9 lần sau 2.5 phút, vẫn đang tăng do `rate[5m]` còn lẫn số liệu cũ; giá model lớn đắt gấp ~16.7 lần). p95 tăng 296 → 663 ms, LLM p95 198 → 495 ms (`latency_factor` 2.5) |
| D | `docker pause k5-day14-observability-agent-1` (chạy khi A đang firing) | `AgentInstanceDown` (`instance="172.20.0.7:8000"`) | pending sau **15 s**, firing sau **45 s** (`for: 30s`) | **Instances up** 2 → 1; req/s giảm 19.0 → 13.3. Panel Error rate của agent **không** phản ánh request bị kẹt ở instance pause, vì các request đó chưa bao giờ được agent đếm |
| E | `AGENT_VERSION=v1` | **Không có** (theo dõi 180 s; chỉ còn `LLMCostBurnRateHigh` đang firing từ thí nghiệm C) | n/a | **Retrieval hit ratio** 100% → không còn dữ liệu (v1 không retrieve); **Tokens/s** input 1204 → 674/s (giảm 44%), output 638 → 366/s; bảng "Phiên bản đang chạy" đổi sang v1. Error rate (0.8%) và p95 (199 ms, còn **tốt hơn** trước) đều xanh |

Ảnh `prometheus-alert-firing.png` chụp lúc 00:21 trong một lần chạy kết hợp (A + C + D cùng lúc: `MOCK_ERROR_RATE=0.2`, `LLM_MODEL=mock-llm-large`, pause agent-1). Thứ tự firing: `AgentHighErrorRate` (00:20:20) → `AgentInstanceDown` (00:20:30) → `LLMCostBurnRateHigh` (00:21:12).

**Nhận xét rút ra từ các thí nghiệm:**

- **`for` quyết định độ trễ.** Thời gian tới khi firing ≈ thời gian để `rate[1m]`/`rate[5m]` vượt ngưỡng + thời gian `for` + chu kỳ đánh giá 5 s: A (`for: 1m`) mất 85 s, B (`for: 2m`) 140 s, D (`for: 30s`) 45 s. Đặt `for: 0s` sẽ báo động vì từng spike ngắn; đặt `for: 30m` thì người dùng đã chịu lỗi nửa tiếng mới có người biết.
- **Ngưỡng cost $2/giờ quá thấp so với lưu lượng thật.** Ngay ở baseline 30 user (18.6 req/s, model nhỏ), cost đã là $2.45/giờ, nên `LLMCostBurnRateHigh` **firing khi chưa phá gì cả** (từ 23:53 sau benchmark 100 user, và lại ở baseline). Alert lúc nào cũng đỏ sẽ bị mọi người phớt lờ (alert fatigue), tới lúc có sự cố thật như C thì không ai để ý. Nên đặt ngưỡng theo ngân sách thật và lưu lượng dự kiến, ví dụ ≥ 2–3 lần mức bình thường, hoặc alert theo **tốc độ đốt ngân sách ngày/tháng**.
- **Metric của agent chỉ thấy những gì chính agent thấy.** Ở D, request gửi vào instance đang pause bị Nginx giữ tới `proxy_read_timeout 10s` (rồi trả 504 hoặc chuyển instance khác nhờ `proxy_next_upstream`). Agent không bao giờ đếm các request này, nên panel Error rate không đổi vì D. Phải giám sát thêm ở tầng load balancer (log/metric của Nginx) hoặc bằng synthetic check từ bên ngoài. Mình không tách riêng được số 504 của Nginx trong khoảng D vì log Nginx trộn với các thí nghiệm khác.
- **Restart làm méo metric dạng `rate`.** Mỗi lần `up -d` tạo lại container, counter về 0 và vài giây không scrape được. `rate()` xử lý được reset, nhưng cửa sổ 5 phút của cost vẫn lẫn số cũ, ví dụ E lúc đầu vẫn báo $7.56/giờ do C còn trong cửa sổ.

**Thí nghiệm E không làm alert nào firing. Bạn sẽ phát hiện loại sự cố này trong production bằng cách nào?**

E là **lỗi chất lượng**, không phải lỗi hạ tầng: agent vẫn nhanh (p95 còn giảm xuống 199 ms vì prompt ngắn hơn), vẫn trả 200, chỉ có điều trả lời sai. Ở CP7, v1 chỉ đúng 4.3% golden dataset so với 100% của v2. 4 Golden Signals không đo được "đúng hay sai", nên phải có thêm:

1. **Chặn trước khi deploy:** quality gate trong CI ([`.github/workflows/eval.yml`](.github/workflows/eval.yml)) chạy golden dataset và fail nếu accuracy < 85% hoặc có regression. Đổi `AGENT_VERSION=v1` sẽ bị chặn ngay ở PR.
2. **Online eval khi đang chạy:** định kỳ (vd mỗi 5 phút) gửi một vài câu trong golden dataset vào production (synthetic probe), xuất metric `agent_eval_accuracy`, và đặt alert khi nó giảm.
3. **Proxy metric cho chất lượng:** alert khi `retrieval hit ratio` giảm mạnh hoặc biến mất, khi tokens/câu giảm đột ngột (prompt không còn chứa context), hoặc khi `agent_info{version}` đổi ngoài lịch deploy.
4. **Tín hiệu từ người dùng:** tỉ lệ thumbs-down, người dùng hỏi lại cùng một câu, hoặc LLM-as-judge chấm mẫu ngẫu nhiên một phần trăm traffic thật.

### 4.3 Debug bằng trace

Trace chậm nhất trong 1 giờ (Jaeger → `observable-agent` → `POST /ask`, Min Duration 1s → Longest First; 432 trace có span ≥ 1s). Ảnh: [`screenshots/jaeger-slow-trace.png`](screenshots/jaeger-slow-trace.png).

- `trace_id`: `81a7d2bed63e1b912e3d3bb1f2396454` (instance `65df64bb0e2e` = `agent-1`)
- Tổng thời gian: 1849.1 ms
- Span chiếm nhiều thời gian nhất: `chat mock-llm-small` (1819.7 ms, **98.4%**); `agent.retrieve_context` chỉ 21.8 ms (1.2%)

```
POST /ask                       1849.1 ms  (100%)
└── agent.run                   1841.7 ms  (99.6%)
    ├── agent.retrieve_context    21.8 ms  (1.2%)   retrieval.documents=1
    └── chat mock-llm-small     1819.7 ms  (98.4%)  input_tokens=81, output_tokens=46, llm.cost_usd=0.00003975
```

- Dòng log tương ứng (`docker compose -p k5-day14-observability logs agent | grep 81a7d2bed63e1b912e3d3bb1f2396454`):

```json
{"ts": "2026-11-26T16:53:13.418799+00:00", "level": "INFO", "service": "observable-agent", "instance": "65df64bb0e2e", "event": "llm_call", "trace_id": "81a7d2bed63e1b912e3d3bb1f2396454", "span_id": "ea44fb827815caf8", "request_id": "261733e4d287", "model": "mock-llm-small", "agent_version": "v2", "input_tokens": 81, "output_tokens": 46, "cost_usd": 4e-05, "llm_ms": 1696.0}
{"ts": "2026-11-26T16:53:13.424163+00:00", "level": "INFO", "service": "observable-agent", "instance": "65df64bb0e2e", "event": "http_request", "trace_id": "81a7d2bed63e1b912e3d3bb1f2396454", "span_id": "ea44fb827815caf8", "request_id": "261733e4d287", "method": "POST", "route": "/ask", "status": 200, "ms": 1847.8}
```

**Kết luận:** request chậm vì LLM trả lời chậm (đây là request rơi vào nhóm `MOCK_SLOW_RATE`, mock cộng thêm 1500 ms), không phải do code agent hay retrieval. Muốn cải thiện thì phải xử lý ở tầng gọi LLM: timeout + retry/hedging, model nhanh hơn, cache câu trả lời. Tối ưu code agent không giúp được.

Chi tiết thú vị: log ghi `llm_ms: 1696.0`, là thời gian mock **định** ngủ, nhưng span `chat` đo được **1819.7 ms**. 124 ms chênh lệch là thời gian event loop chờ được chạy lại: mỗi agent bị giới hạn `cpus: "0.5"`, và lúc đó đang chạy benchmark 100 user. Trace đo thời gian thật người dùng phải chờ, còn số do code tự tính (`llm_ms`) thì không thấy phần này.

**Trace lỗi** (tìm bằng tag `error=true`; 152 trace lỗi trong 1 giờ). Ảnh: [`screenshots/jaeger-error-trace.png`](screenshots/jaeger-error-trace.png).

- `trace_id`: `d8c669ce826b53d7f4f3a307c0d79549`, 104.9 ms, `POST /ask` trả **503**
- Span `chat mock-llm-small` (77.2 ms) có `status=ERROR`, `error.type=upstream_unavailable`, và event **`exception`**: `exception.type=utils.mock_llm.LLMError`, `exception.message=Upstream LLM error: 503 Service Unavailable (mock)`. Lỗi được ghi lên cả `agent.run` và span gốc.
- Lỗi đến **sớm hơn** response thành công (105 ms so với khoảng 200 ms): mock trả lỗi sau một nửa latency, giống provider thật trả 503 ngay.
- Log có cùng `trace_id`:

```json
{"ts": "2026-11-26T16:59:01.898727+00:00", "level": "INFO", "service": "observable-agent", "instance": "187e0562bb49", "event": "llm_error", "trace_id": "d8c669ce826b53d7f4f3a307c0d79549", "span_id": "12f6141d18bc9fb1", "request_id": "cf9fa189281c", "error": "Upstream LLM error: 503 Service Unavailable (mock)"}
{"ts": "2026-11-26T16:59:01.899209+00:00", "level": "INFO", "service": "observable-agent", "instance": "187e0562bb49", "event": "http_request", "trace_id": "d8c669ce826b53d7f4f3a307c0d79549", "span_id": "12f6141d18bc9fb1", "request_id": "cf9fa189281c", "method": "POST", "route": "/ask", "status": 503, "ms": 104.0}
```

Nhận xét: dòng `llm_error` đang ghi `"level": "INFO"`. Production nên ghi ở mức `ERROR`, để lọc log theo level hoặc bắn alert từ log thì không bị sót.

---

## 5. Benchmark scaling (production, Locust headless, 100 users, 2 phút)

Lệnh ở CP8: `docker compose -p k5-day14-observability run --rm locust ... --headless -u 100 -r 10 -t 2m --csv /mnt/results/scale_N`, chạy lần lượt với `--scale agent=1` rồi `--scale agent=3` (chờ 20s để Prometheus và Nginx thấy đủ 3 target). Số liệu là dòng `POST /ask` trong [`benchmark-results/scale_1_stats.csv`](benchmark-results/scale_1_stats.csv) và [`scale_3_stats.csv`](benchmark-results/scale_3_stats.csv).

| Số instance | RPS | p50 (ms) | p95 (ms) | p99 (ms) | Failures |
|---|---|---|---|---|---|
| 1 | 60.28 | 190 | 250 | 1700 | 65 / 7202 (0.90%), toàn bộ là 503 từ LLM |
| 3 | 60.02 | 190 | 220 | 1700 | 64 / 7172 (0.89%), toàn bộ là 503 từ LLM |

(Dòng Aggregated, gồm cả `/health`: 66.11 → 66.65 req/s; avg `/ask` 236.5 → 228.9 ms.)

**Giải thích kết quả:** scale từ 1 lên 3 instance **gần như không đổi gì**. RPS giữ nguyên (60.3 so với 60.0), p50 và p99 y hệt, p95 chỉ giảm nhẹ từ 250 xuống 220 ms.

- **RPS bị giới hạn bởi load generator, không phải bởi agent.** Locust là tải vòng kín có think time: mỗi user chờ `between(0.5, 2)` giây (trung bình 1.25 s) rồi mới gửi tiếp. 100 user / (1.25 s + ~0.23 s latency) ≈ **68 req/s**, khớp với 66 req/s đo được (cả `/ask` và `/health`). Dù có bao nhiêu instance, 100 user này cũng không gửi nhanh hơn được.
- **Một instance chưa bão hoà.** Agent dùng `asyncio.sleep` để giả LLM nên gần như không tốn CPU khi chờ. 60 req/s × ~0.23 s ≈ 14 request đồng thời, một event loop xử lý được dù bị giới hạn 0.5 CPU. Vì vậy p50 (190 ms) đúng bằng latency của LLM, không có thời gian xếp hàng.
- **Nút thắt của latency là LLM upstream.** p50 = 190 ms chính là latency mock (120 + jitter 0–60 + prompt), còn p99 = 1700 ms là 3% request bị `MOCK_SLOW_RATE` cộng 1500 ms. Panel "LLM latency p95" và trace ở mục 4.3 cho thấy hơn 98% thời gian nằm trong span `chat`. Thêm instance không làm LLM nhanh hơn, và tỉ lệ lỗi 503 (~0.9%) cũng đến từ upstream nên không đổi.
- p95 giảm 30 ms ở bản 3 instance là phần thời gian chờ event loop giảm đi (như 124 ms thấy ở mục 4.3), vì mỗi instance chỉ còn một phần ba tải.
- **Khi nào scale mới có ích:** khi agent bị nghẽn CPU hoặc xếp hàng (như ở develop c=100, mục 2.1, p50 lên 602 ms), hoặc khi cần chịu lỗi (mất một instance vẫn còn các instance khác, như thí nghiệm D). Muốn thấy scale tăng throughput thì phải tăng tải (nhiều user hơn, giảm think time) tới khi một instance bão hoà.

---

## 6. Kết luận

- 3 điều bạn học được về benchmark & observability:
  1. **Average nói dối.** Tăng `MOCK_SLOW_RATE` từ 0 lên 0.03 làm avg chỉ tăng 19% nhưng p99 tăng 3.4 lần. SLO và alert phải đặt theo p95/p99.
  2. **Percentile cần đủ mẫu.** 300 request với 3% request chậm đã đủ làm p95 dao động từ 236 tới 1685 ms giữa hai lần chạy, còn eval 23 câu thì không đo latency được. Muốn so sánh phải chạy lâu hơn hoặc lặp lại.
  3. **So sánh phiên bản bằng cost / câu đúng, không bằng cost / câu.** v2 đắt gần gấp đôi mỗi request nhưng rẻ hơn khoảng 11 lần trên mỗi câu trả lời đúng. Eval và quality gate bắt được loại sự cố mà latency/error rate không thấy: thí nghiệm E (`AGENT_VERSION=v1`) làm chất lượng giảm từ 100% xuống 4.3% mà không alert nào firing, p95 còn đẹp hơn.

  Thêm hai điều từ phần production: **scale không phải lúc nào cũng giúp.** 1 so với 3 instance cho cùng 60 req/s và p99 1700 ms, vì nút thắt là LLM upstream và tải bị giới hạn bởi think time của Locust. **Trace cho biết chậm ở đâu**: 98.4% thời gian của request chậm nhất nằm trong span `chat`, và trace còn đo được 124 ms chờ CPU mà log `llm_ms` không thấy.

- Nếu đưa agent này lên production thật, bạn sẽ thêm metric / alert nào nữa?
  - **Chất lượng:** `agent_eval_accuracy` từ online eval định kỳ (synthetic probe bằng golden dataset), alert khi < 85%; alert khi `retrieval hit ratio` < 80% trong 10 phút; tỉ lệ feedback xấu từ người dùng.
  - **Tầng load balancer:** metric/log của Nginx (tỉ lệ 502/504, upstream response time) và synthetic check `/health` + `/ask` từ bên ngoài. Thí nghiệm D cho thấy metric của agent không thấy request bị kẹt ở instance treo.
  - **Readiness / saturation:** alert khi `agent_in_flight_requests` cao kéo dài, hoặc khi CPU throttling của container (`cpus: 0.5`) cao, vì đây là dấu hiệu trước khi p95 vỡ SLO.
  - **Cost theo ngân sách:** thay ngưỡng cố định $2/giờ (luôn firing ở tải bình thường) bằng alert theo tốc độ đốt ngân sách ngày (vd đốt hết ngân sách ngày trong < 12 giờ), kèm cost theo model và theo phiên bản agent để thấy ngay khi đổi model như thí nghiệm C.
  - **SLO burn-rate alert:** thay alert error rate > 5% trong 1 phút bằng multi-window burn rate (1h và 5m) tính trên error budget 30 ngày, để giảm báo động giả mà vẫn bắt sự cố nhanh.
  - **Log level đúng:** ghi `llm_error` ở level `ERROR` (hiện đang là `INFO`) để lọc log và alert từ log không bị sót.
