# Tổng hợp lý thuyết → giả thuyết áp dụng có thể kiểm chứng

Trạng thái: đề xuất nghiên cứu, chưa triển khai chiến lược mới, không phê duyệt
giao dịch thật. Nguồn: văn bản người dùng trích TGP (05/01/2024), bài điểm
vào/thoát (26/03/2024, chưa xác minh tác giả/URL), ảnh trước đọc được, và nhật ký
backtest trong repo. Các ảnh bị hệ thống loại trong tin mới chưa đọc được.
Không gọi nguồn giáo dục/marketing là nghiên cứu thực nghiệm có lợi nhuận.

## 1. Kiến thức giữ lại và diễn giải lại

| Ý tưởng | Cách dùng | Không được suy diễn |
|---|---|---|
| Higher highs/higher lows | Xu hướng từ pivot đã xác nhận, lưu known_at | Vẽ đáy tương lai rồi vào ở chính đáy đó |
| MA và độ dốc | Một cách lọc bối cảnh, giữ nguyên baseline đã đăng ký | MA là hỗ trợ chắc chắn hoặc giá vượt MA là buy ngay |
| Pullback hỗ trợ/kháng cự | Vùng đóng băng từ dữ liệu trước, entry sau xác nhận | Chạm vùng là phải mua, thủng vùng thì bình quân |
| Breakout | Nến đóng vượt mức đã xác định; chấp nhận false break | Breakout không bao giờ bỏ lỡ hoặc luôn tăng tiếp |
| Nến rejection/engulfing | Đo thân/râu/close location tại vùng có ý nghĩa | Tên nến dự báo chắc nến tiếp theo |
| Hợp lưu | Nhóm thông tin khác vai trò, kiểm tra giá trị tăng thêm | MA+MACD+RSI cùng hướng là ba bằng chứng độc lập |
| Exit và giữ trend | Một hợp đồng thoát được kiểm thử riêng | Nhìn sau rồi chọn đúng nến chốt |
| Đứng ngoài range | Chặn chiến lược trend khi không có hướng | Range không bao giờ giao dịch được |

Sửa các phát biểu dễ gây hiểu nhầm trong bài trích:
- BB mở rộng khi biến động tăng, thu hẹp khi biến động giảm; KHÔNG phải giá
  tăng thì dải rộng, giá giảm thì dải hẹp. Phụ thuộc độ phân tán cửa sổ giá.
- MA/MACD là biến đổi giá lịch sử, có độ trễ và whipsaw, không biết trước trend.
- Các mốc “ngắn hạn một tuần/tháng” không phổ quát; phải ghi rõ timeframe.
- Trendline hỗ trợ tăng thường nối đáy; kháng cự giảm thường nối đỉnh. Quan hệ
  “trên đường trendline là xu hướng giảm” trong bài không đủ chính xác để code.
- Trend-following không mặc nhiên an toàn/ổn định hoặc win rate cao; có thể có
  chuỗi thua trong range. “Cá mập” không phải biến quan sát để xác định entry.
- Chi phí thấp hơn chỉ nếu tần suất/turnover giảm tương đối với payoff; futures
  còn funding, margin, mark/last basis, liquidation và gap/slippage.
- Chia lệnh chỉ là một chính sách execution có ngân sách risk tổng cố định,
  không cho phép averaging loss. V1 tiếp tục một entry, không thêm vị thế.

## 2. Không trộn ba bài toán

1. Trend continuation: theo hướng đã xác nhận, hồi → entry tiếp diễn.
2. Range reversion: vùng ngang và mua/bán biên, invalidated khi breakout.
3. Reversal: double top/bottom, neckline, wedge; khác continuation và phải
   kiểm chứng độc lập. H&S/wedge cần thuật toán đường biên, không nối theo mắt.

Vòng tiếp theo CHỈ tiếp tục continuation, giữ reversal và range ngoài scope.
Không dùng oscillator quá mua để short một trend tăng mạnh.

## 3. Áp dụng vào project: một trục chính, không thêm mọi indicator

Trục đang có để đối chứng: 1h regime EMA20/50 → cấu trúc 1-2-3 confirmed 15m
→ close break 5m → replay execution bằng 1m. Không đổi timeframe lần này.
Điểm 1/2/3, giá trị pivot, thời điểm hình thành và known_at phải được lưu.
Nến xác nhận không thể khớp từ đầu nến. LAST/quote mới quyết định executable.

| Lớp | Vai trò | Quy tắc nghiên cứu |
|---|---|---|
| Context | Chỉ giao dịch hướng chính | Giữ regime baseline; không thêm MACD tương quan cùng MA |
| Location | Hồi về cấu trúc | Điểm 3 cao hơn điểm 1 cho Long, thấp hơn cho Short |
| Trigger | Chấm dứt nhịp hồi | Hai biến thể break/retest riêng như experiment 01 |
| Risk | Luận điểm sai ở đâu | Stop ngoài điểm 3 + buffer, size từ cash risk |
| Exit | Thu payoff trong thời gian cho phép | Target/stop/timeout đăng ký trước, không chọn theo chart |

Đối với mô hình nến, v1 chưa thêm filter. Muốn thêm: so baseline với duy nhất
một filter close-location/body, thresholds đăng ký trước, báo coverage và lợi
ích tăng thêm ngoài mẫu. Không score tùy ý rồi coi score là xác suất thắng.

## 4. Bài học định lượng hiện có

1-2-3 breakout: 16 fills, 3 net wins, pooled descriptive PnL -104.118,67 VND;
6 stop (-149.662,41), 3 target (+112.345,72), 7 timeout (-66.801,99).
LONG -96.522,33, SHORT -7.596,34; không đủ để loại LONG sau khi xem kết quả.
Phí 31.257,41; slippage drag 62.514,80; funding +509,02 VND.
Gross after slippage -73.370,28: không chỉ phí gây thua.

PnL trên là cộng các account độc lập, KHÔNG phải portfolio return. Stop không
chứng minh false breakout; timeout âm không chứng minh exit sớm hơn sẽ tốt.
EMA study cũng không cho thấy edge chung. Không được bỏ các kết quả này khi
trình bày một biến thể mới. Tests pass không đồng nghĩa strategy profitable.

## 5. Thí nghiệm tiếp theo đề xuất: chỉ thay exit timeout

Chưa chạy trong tài liệu này. Giữ entry, regime, stop, fees và target 2R như
1-2-3 break baseline. Không thêm RSI/MACD/Fibonacci/kênh cùng lúc.

- A: baseline max hold 240m.
- B: max hold 120m; không breakeven/trailing/partial TP.
- Stop/target trước timeout thắng; at exact timeout tạo exit intent, khớp quote
  sau latency. Với OHLC đánh dấu next available open approximation; không xem
  close của nến tương lai như giá biết trước. Funding và gaps phải giữ đầy đủ.
- Việc chọn B xuất phát từ diagnostics đã xem nên là hypothesis development,
  KHÔNG được đánh giá độc lập bằng tuần cũ. Không thử 30/60/90/120/... rồi chọn.
- Exit rule ảnh hưởng occupancy và vốn: rerun account theo thời gian, không chỉ
  cắt từng ledger trade cũ. Không dùng kết quả fill tương lai cập nhật equity sớm.
- Ghi cả no-trade, rejected và unresolved; không đủ exit tail → unknown, không
  ưu tiên giữ lệnh đóng nhanh rồi bỏ lệnh chưa đóng.

Nếu cả hai tiếp tục âm trên đủ dữ liệu, bác bỏ giả thuyết; không tự tăng size
hoặc leverage. Thử entry mới phải là experiment khác và có test mới.

## 6. Dữ liệu và rủi ro trước khi đánh giá lợi nhuận

- Dataset>=300 ngày đủ chia 60/20/20 với >=60 ngày test, cộng warmup>=60h trước
  start và exit tail; nếu thiếu thì chưa đủ bằng chứng, không giả dữ liệu.
- Purge/embargo theo TTL+holding+execution-delay bound; cùng ngày toàn market.
- Universe cố định trước run: BTC/ETH benchmark, SOL/XRP/DOGE/ADA/LINK altcoins;
  lịch sử listing/metadata và survivors phải minh bạch, không tải lỗi rồi bỏ.
- Bid/ask/depth, fee, funding, mark và metadata cần version/manifest; nến-only
  chỉ feasibility. Không claim slippage model đã được đo khi là giả định.
- Risk baseline .25% equity/trade, gross cap 2x, margin là feasibility không phải
  sizing. Funding/slippage reserve phải vào cash-risk; no grid/DCA/martingale.
- Một portfolio vốn chung và ledger riêng từng side; marked equity/daily latch,
  liquidation UNKNOWN phải chặn eligibility, không gán PASS từ 1/leverage.

Các engine OHLC hiện thiếu một số mục trên; phải ghi hạn chế và chặn promotion,
không đổi nhãn thành execution-grade sau khi thêm một chỉ báo.

## 7. Nghiệm thu thực tế

1. Kỹ thuật: fixtures Long/Short, ATR/EMA, confirmed swings, prefix invariance,
   same-boundary ordering, stop/target/timeout ambiguity, gap/funding/accounting,
   no duplicate, live/replay parity; kiểm theo solution/review gốc.
2. Feasibility: funnel có lý do cho mọi loại bỏ. Không yêu cầu luôn có lệnh;
   zero fills = không ước lượng được expectancy, không phải 100% an toàn.
3. Edge: net expectancy và CI theo independent day blocks, PF/DD/cost stresses
   đúng các cổng G2 trong SOLUTION_TREND_PULLBACK; Long/Short riêng, không chọn
   coin/timeframe có lời sau test. Đạt win rate 70% không thay expectancy.
4. Forward: dữ liệu mới và tốc độ thao tác thực tế, đủ sample theo G3, không
   lịch sử đã xem. UNKNOWN outcomes reconcile hoặc finite conservative bounds.
5. Chỉ GO_RESEARCH/INSUFFICIENT_EVIDENCE/REJECTED_NO_EDGE hoặc paper-qualified,
   không có bảo đảm lợi nhuận và không tự cấp quyền order thật.

## 8. Checklist trước một lệnh paper

Trend đúng khung? Pivot đã confirmed? Entry còn trong TTL/drift? Stop cấu trúc
chưa chạm? Có room-to-target? Net reward/risk và cost gates đạt? Data/book fresh?
Size/caps/daily risk/maintenance xác minh được? Exit và funding assumptions rõ?
Một hard gate thiếu → skip. Không tìm indicator khác để biện minh cho lệnh.

Tài liệu này tổng hợp và chuyển lý thuyết thành evidence plan, không sửa spec
G0 đang NEEDS_REVISION, không triển khai exit B hoặc chạy backtest mới.