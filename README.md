# SignalTrading — market research MVP

Collector public data Binance USDⓈ-M Futures, ghi JSONL và scanner pump/dump.
**Không đặt lệnh, không cần API key. Alert là watch event, không phải khuyến nghị Long/Short.**

## Chạy trên Linux / WSL (Python 3.11+)

### Candle-watch (JSON mặc định, Telegram opt-in)
Telegram watch đã có tích hợp opt-in và mock tests; cấu hình an toàn, lệnh TEST
và chạy thật tại [TELEGRAM_SETUP](docs/TELEGRAM_SETUP.md). Mặc định không gửi.

Từ thư mục gốc project sau khi cài đặt:
```bash
.venv/bin/python -m signaltrading.watch --symbols BTCUSDT ETHUSDT --duration 120
```
Khi bỏ `--symbols`, watcher chọn tối đa 8 altcoin USDT perpetual theo mức
tăng 24h, với khối lượng 24h mặc định từ 1 triệu đến 10 tỷ USDT.

Autostart follows the top 20 eligible altcoin gainers and refreshes the list
every five minutes. Alerts cover the selected group. To start Telegram manually:

```bash
.venv/bin/python -m signaltrading.watch --top-altcoins 20 --duration 0 --telegram --env-file .env
```

Use `--rotate-futures` to cycle through all active USDT perpetuals in groups.

Watcher dựng nến 5m theo giờ sàn từ nến 1m đã đóng. Tín hiệu SHORT cần ba
nến 5m xanh liên tiếp, các giá đóng tăng dần và nhịp tăng tối thiểu 3%.
Nến 5m cuối phải có RSI14 ≥ 70 và đỉnh vượt BB trên (20, 2) ít nhất 25%
độ rộng toàn dải.
Trong 5 phút sau đó, nến đỏ 1m cần thân từ 60% biên độ, đóng ở 1/4 dưới
và quay lại trong BB trên hoặc đóng dưới đáy nến 1m trước. Điểm 3–4 chấm
số điều kiện xác nhận, chưa phải tỷ lệ thắng. Mỗi nhịp gửi tối đa một lần.

`--duration 0` chạy liên tục. SQLite lưu cooldown và hàng đợi Telegram.
Dùng một tiến trình cho mỗi thư mục output.

Chạy từ thư mục gốc project:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -e .
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python -m signaltrading.cli collect --symbols BTCUSDT ETHUSDT --duration 60
.venv/bin/python -m signaltrading.cli replay --input data/2026-11-26.jsonl
```

Thay tên file replay bằng ngày UTC thực tế. `--duration 0` chạy liên tục;
Ctrl+C để dừng. `--threshold-pct 2` là ngưỡng biến động tuyệt đối 2% cho từng
cửa sổ 30/60/180 giây. Đây là baseline cố định, **chưa phải đo bất thường theo
lịch sử coin**, chưa có chuẩn hóa volume, trend filter hay tín hiệu vào lệnh.

### Research/backtest (experimental)

M5 structure / M1 candle pullback có profile riêng, **không thay watcher đang chạy**.
Đặc tả và kết quả: [M1_PULLBACK](docs/M1_PULLBACK.md).
Scanner chỉ phát `WATCH_ONLY`, không đặt lệnh, không khẳng định có lợi nhuận.

```bash
/home/tuan/project/myproject/signalcryto/.venv/bin/python -m signaltrading.m1_watch --symbols BTCUSDT ETHUSDT SOLUSDT --once
```

Tùy chọn Telegram thử nghiệm cần cả `--telegram --experimental-watch` và
`--env-file /home/tuan/project/myproject/signalcryto/.env`; không gửi mặc định.
Profile này chưa đạt cổng lợi nhuận, không dùng làm tín hiệu giao dịch thật.

Các module `backtest_short`, `jdk_backtest`, `*_research` và
`scalp_short_expanded` lưu mã nghiên cứu, không tự chạy cùng watcher và không
đặt lệnh. Dữ liệu, báo cáo JSON và state vẫn được gitignore. Một số module cần
báo cáo đầu vào từ lần nghiên cứu trước; fresh clone chưa có các file này.
Xem [RESEARCH_TOOLS](docs/RESEARCH_TOOLS.md) để biết phụ thuộc và giới hạn.
Kiểm tra cú pháp/import không chứng minh PnL hay tính đúng đắn của mô hình.

Backtest short theo xu hướng giờ (EMA + funding, có phí/slippage/funding và
drawdown đánh dấu theo giờ) nằm trong
[TREND_SHORT](docs/TREND_SHORT.md); đây là nghiên cứu in-sample trên thị trường
giảm, không phải cam kết lợi nhuận.

Quy trình walk-forward có purge/embargo, chọn tham số trên train, stress phí 2x/3x
và cổng promotion nằm trong [STRATEGY_PROMOTION](docs/STRATEGY_PROMOTION.md);
chạy bằng `tools/walk_forward_trend_short.py`. Một báo cáo có thể qua cổng research
nhưng vẫn không được phép đặt lệnh thật.

Profile vốn 10 triệu VND (≈380 USDT), sizing theo rủi ro, đòn bẩy hiệu dụng ≤1x và
buffer thanh lý nằm trong [CAPITAL_PROFILE](docs/CAPITAL_PROFILE.md). Chiến lược
trend long/short 3 năm trên BTC/ETH/SOL đã được chạy walk-forward và **bị loại**:
lỗ −26,77% (long/short) và −11,59% (long-only), chủ yếu do phí/slippage ăn hết
gross edge. Xem [TREND_REGIME](docs/TREND_REGIME.md); không hạ gate và không đưa
chiến lược này vào tiền thật.

`mexc_paper` là demo mô phỏng riêng, mặc định không Telegram; `focus_short` là
watch thủ công tạm thời và **có gửi Telegram khi chạy**. Cả hai không nằm trong
autostart, không đặt lệnh thật. Đọc phần demo trong tài liệu trên trước khi dùng.

### Review RSI alerts with TradingAgents (optional)

Install the TradingAgents CLI separately in Ubuntu and connect your ChatGPT
account with `~/.local/bin/tradingagents login chatgpt`. Reviews use GPT-6 Luna
at low reasoning with a short response. To review the most recent matching
alert in a single day's log:

```bash
.venv/bin/python -m signaltrading.review_signal --input data/candle-watch/2026-11-26.jsonl --symbol BUSDT
```

The default prints the case locally. Add `--run` to send the historical case to
GPT-6 Luna through the connected ChatGPT account. It gets only closed candles
available at the decision time, plus relative volume, range expansion, where
the signal closed within its candle, and the prior 20-candle range.

```bash
.venv/bin/python -m signaltrading.review_signal --input data/candle-watch/2026-11-26.jsonl --symbol BUSDT --replay 6
```

Replay locally checks when the first recorded close broke the signal candle's
range. It stops at the first missing candle and reports incomplete coverage.
Replay does not send future candles to the model. Use the thresholds as
hypotheses and evaluate over many alerts before changing Telegram entry rules.

## Dữ liệu và chất lượng

- Public combined market stream: `wss://fstream.binance.com/market/stream?streams=btcusdt@aggTrade`.
- Ghi aggregate trades: symbol, aggregate ID, trade timestamp `T`, giá, lượng,
  phía chủ động suy ra từ maker flag, và thời gian máy nhận (UTC epoch ms).
- Chỉ tính volume giao dịch trong cửa sổ; giá gốc là quan sát gần nhất trước
  hoặc tại ranh giới. Warmup phải đủ độ dài cửa sổ.
- Dữ liệu trễ >3 giây, timestamp tương lai >1 giây, ID/thời gian lùi, ID bị
  thiếu hoặc khoảng ngừng >10 giây sẽ làm mất hiệu lực lịch sử quan sát.
  Sau reconnect phải warmup lại. Đồng bộ đồng hồ máy bằng NTP.
- Aggregate ID gap là kiểm tra bảo thủ về tính liên tục, không tự tải bù.
- Watchdog độc lập theo symbol: mặc định 10 giây để nhận trade hợp lệ đầu tiên
  và 10 giây im lặng sau trade gần nhất. Handshake không đồng nghĩa dữ liệu tốt.
  Exponential backoff tối đa khoảng 31 giây; tự phản hồi ping của server.
- Replay dùng thứ tự nhận và timestamp đã ghi, không dùng đồng hồ hiện tại.
- JSONL append theo ngày UTC; writer bất đồng bộ qua queue có giới hạn, một
  disk worker. Overflow/disk error dừng capture, không bỏ dữ liệu âm thầm.
  **Chưa có retention hay nén**; phải theo dõi dung lượng đĩa. Không chạy nhiều
  collector vào cùng thư mục. Tối đa 20 symbols để giới hạn phạm vi MVP.
- Chi phí xử lý scanner tuyến tính theo số trade giữ trong cửa sổ; chưa
  benchmark cho toàn thị trường. Không quảng cáo độ trễ trước khi đo thực tế.

Session manifest lưu config hash và scanner version; cuối phiên có summary.
CLI trả exit code 2 nếu có symbol chưa nhận được trade mới hợp lệ trong phiên.
Điều này không thay thế kiểm chứng liên tục 24h hay chứng nhận chiến lược.

### Chẩn đoán và xác minh dữ liệu thật

```bash
.venv/bin/python tools/probe_binance.py
.venv/bin/python tools/validate_capture.py --duration 60
```

Probe đối chiếu legacy `/stream` và routed `/market/stream` trên cùng host,
không đổi proxy. Validator tạo thư mục riêng, kiểm tra số trade BTC/ETH,
timestamp và replay alert parity. Báo cáo cục bộ `endpoint-probe-result.txt`,
`verified-capture-result.txt` được gitignore. Xem `docs/INGESTION_ROUTING.md`.

## Đặc tả và bàn giao

**Ưu tiên hiện tại: hoàn thiện và review giải pháp trước khi code tính năng tiếp.**
Điểm bắt đầu: [bộ tài liệu research-spec-1](docs/README.md). Các cấu hình nghiên cứu
tham chiếu trong tài liệu chưa được chứng minh có lợi nhuận, không phải cấu hình
runtime hiện tại và không cho phép giao dịch thật/x50/x100.

Kênh cảnh báo chính được thiết kế là **bot Telegram của người dùng**, theo khung
3p/5p với bối cảnh 15p/1h. Đặc tả [telegram-spec-1](docs/TELEGRAM_ALERTS.md)
phân biệt quá mua/quá bán để theo dõi với setup Long/Short đã xác nhận.
**Đã có Telegram watch opt-in với mock tests; chưa cấu hình token hay gửi tin thật.**

Đọc `docs/PRODUCT_SPEC.md`, `docs/ARCHITECTURE.md`, `docs/DATA_CONTRACTS.md`,
`docs/STRATEGIES.md`, `docs/RISK_POLICY.md`, `docs/VALIDATION_PLAN.md`,
`docs/OPERATIONS.md` và `docs/TASKS.md` trước khi triển khai tiếp.
P0/P1a đang củng cố ingestion; chưa hoàn thành P1b (quote/mark/v2/benchmark/soak).

## Phạm vi chưa triển khai

Chưa có execution giao dịch thật, order book, mark/index-price collector, OI,
chart, FastAPI, adapter MEXC tích hợp collector hay mô hình thanh lý. Nghiên cứu
funding/reversal và demo MEXC paper-only tách riêng, chưa phải mô phỏng khớp lệnh
được kiểm chứng hay chứng nhận chiến lược.
`signaltrading.cli replay` chỉ phát lại watch events, **không phải PnL backtest**;
các mô hình nghiên cứu riêng ở trên vẫn là thử nghiệm, chưa kiểm chứng giao dịch thật.
Không thay nguồn Binance thành MEXC âm thầm. Không vượt hạn chế truy cập của sàn.
Đòn bẩy cao có thể thanh lý trước khi xu hướng dự đoán xảy ra.

## Lộ trình

1. Đo và kiểm chứng collector, replay và data-quality trên môi trường chạy.
2. Thu thập mark price, best bid/ask; thống kê biến động nền theo coin.
3. Định nghĩa pump → stall → breakdown và pump → hold → continuation.
4. Paper trading có phí, spread, trượt giá và báo cáo MAE/drawdown.
5. Dashboard, giải thích tín hiệu; chỉ cân nhắc execution sau kiểm chứng.

## Tài liệu tham khảo (không sao chép strategy)

- Binance market streams: https://developers.binance.com/docs/derivatives/usds-margined-futures/websocket-market-streams
- Freqtrade: https://github.com/freqtrade/freqtrade
- Lookahead analysis: https://www.freqtrade.io/en/stable/lookahead-analysis/
- Jesse: https://github.com/jesse-ai/jesse
- HftBacktest: https://github.com/nkaz001/hftbacktest

Khả năng truy cập endpoint và giới hạn hiện hành cần kiểm chứng ở nơi triển khai.
Không có cam kết lợi nhuận. Repo tham khảo không phải bằng chứng strategy có lãi.