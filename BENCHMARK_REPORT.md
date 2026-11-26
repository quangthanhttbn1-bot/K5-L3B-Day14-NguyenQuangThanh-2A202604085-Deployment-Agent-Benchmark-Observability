# Benchmark & Observability Report — Day 14

> Mọi con số lấy từ report JSON trong `06-lab-complete/benchmark-observability/develop/reports/` (bản copy nộp kèm ở `reports/`), không ước lượng.

**Họ tên:** Nguyễn Quang Thành (2A202604085)
**Ngày chạy:** 2026-11-26 (phần 1–3, CP7). Phần 4–5 làm ở CP8.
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

_(CP8 — làm sau giờ lab: Exercise 7.4–7.6.)_

### 4.1 Screenshot

- [ ] Dashboard Grafana khi đang có tải (thấy rõ Golden Signals)
- [ ] Một trace chậm trong Jaeger (thấy span nào chiếm thời gian)
- [ ] Một trace lỗi trong Jaeger (có event `exception`)
- [ ] Trang Alerts của Prometheus với ít nhất 1 alert đang **firing**

### 4.2 Thí nghiệm "phá hệ thống"

| # | Thay đổi | Alert nào firing | Thời gian từ lúc đổi → firing | Panel nào phản ánh rõ nhất |
|---|---|---|---|---|
| A | `MOCK_ERROR_RATE=0.2` | | | |
| B | `MOCK_SLOW_RATE=0.3` | | | |
| C | `LLM_MODEL=mock-llm-large` | | | |
| D | `docker pause` 1 instance | | | |
| E | `AGENT_VERSION=v1` | | | |

**Thí nghiệm E không làm alert nào firing. Bạn sẽ phát hiện loại sự cố này trong production bằng cách nào?**

...

### 4.3 Debug bằng trace

Chọn 1 trace chậm nhất bạn tìm được:

- `trace_id`: ...
- Tổng thời gian: ... ms
- Span chiếm nhiều thời gian nhất: ... (... ms, ...%)
- Dòng log tương ứng (grep theo `trace_id`):

```json

```

---

## 5. Benchmark scaling (production, Locust headless, 100 users, 2 phút)

_(CP8.)_

| Số instance | RPS | p50 (ms) | p95 (ms) | p99 (ms) | Failures |
|---|---|---|---|---|---|
| 1 | | | | | |
| 3 | | | | | |

**Giải thích kết quả:** Scale có cải thiện p95 không? Nút thắt nằm ở đâu?

...

---

## 6. Kết luận

_(Điền đầy đủ sau CP8.)_

- 3 điều bạn học được về benchmark & observability:
  1. **Average nói dối.** Tăng `MOCK_SLOW_RATE` từ 0 lên 0.03 làm avg chỉ tăng 19% nhưng p99 tăng 3.4 lần. SLO và alert phải đặt theo p95/p99.
  2. **Percentile cần đủ mẫu.** 300 request với 3% request chậm đã đủ làm p95 dao động từ 236 tới 1685 ms giữa hai lần chạy, còn eval 23 câu thì không đo latency được. Muốn so sánh phải chạy lâu hơn hoặc lặp lại.
  3. **So sánh phiên bản bằng cost / câu đúng, không bằng cost / câu.** v2 đắt gần gấp đôi mỗi request nhưng rẻ hơn khoảng 11 lần trên mỗi câu trả lời đúng. Eval và quality gate bắt được loại sự cố mà latency/error rate không thấy.
- Nếu đưa agent này lên production thật, bạn sẽ thêm metric / alert nào nữa?

...
