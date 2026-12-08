# SOLUTION — Pullback thuận xu hướng 15m / 5m / 1m

**Phiên bản:** `trend-pullback-review-0.1`  
**Trạng thái:** DRAFT — MODEL REVIEW REQUIRED — CHƯA CODE STRATEGY  
**Phạm vi:** đặc tả nghiên cứu và paper trading, không execution thật.  
**Mục tiêu:** kiểm chứng kỳ vọng lợi nhuận ròng dương với rủi ro hữu hạn, không
phải dự đoán chắc nến tiếp theo, bắt đúng đỉnh/đáy hoặc ép win rate >70%.

## 1. Quyết định và phạm vi review

Một setup chính: **xu hướng 15m đã xác nhận → impulse 5m → pullback giữ cấu
trúc → phá vùng pullback trên 1m → retest giữ được → ứng viên theo hướng chính**.
LONG/SHORT được đánh giá riêng, cùng một hợp đồng hình thức đối xứng ban đầu;
không giả định đối xứng về hiệu quả. Không cho chọn hướng bằng mắt/LLM.

Đây là profile mới, KHÔNG thay thế `ref-1`, watcher, autostart, `Lifecycle`,
`PostPumpShort` hoặc chính sách risk đang có. Các giá trị dưới đây là baseline
đề xuất để reviewer phê duyệt, không phải tham số đã chứng minh sinh lời.
Nếu mâu thuẫn tài liệu cũ, dừng promotion; không tự chọn điều kiện dễ vượt qua.
Chỉ tạo file solution này; không được hiểu là đã triển khai/live test.

### 1.1 Bài học từ nghiên cứu hiện có

- Baseline pump thường không tạo lệnh trên SOL/XRP/DOGE/ADA/LINK trong cửa sổ
  bảy ngày đã xem; không đủ để kết luận tất cả setup không hiệu quả.
- Các case RIVER/FIGHT cho thấy entry muộn, stop rộng, độ trễ và sizing 25%
  equity margin ×20 có thể gây lỗ tài khoản rất lớn.
- Profit trên ít lệnh FIGHT không phải bằng chứng độc lập; lựa chọn chart sau
  khi biết kết quả gây selection/hindsight bias.
- 100+ tests của project không xác nhận profile mới này đúng hoặc có lời.

### 1.2 Ảnh BTC người dùng cung cấp

Vùng khoanh là nhịp hồi sau đáy trên chart 1m. Chưa có dữ liệu 15m tại từng
decision nên KHÔNG gọi đó là LONG thuận trend. Nếu 15m vẫn DOWN, profile phải
bỏ nhịp hồi LONG này. Không sửa filter để bắt bằng được đoạn đã biết tăng.
Case LONG thủ công 51.990,40 không được dùng làm nhãn tối ưu hoặc tập test mới.

### 1.3 Ngoài phạm vi v1

Bắt đảo chiều sớm, short vì tăng nhiều/funding, grid, DCA, martingale, thêm lệnh,
trailing, partial TP, limit fills giả định, SMC/ICT nhãn chủ quan, phân tích tin
tức/LLM làm entry gate, equity/TradFi như MVLL, cross-margin và lệnh thật.

## 2. Nguyên tắc tham khảo và mức bằng chứng

- Market structure/Dow: hướng chính từ các swing đã xác nhận, không vẽ lại swing.
- Trend following/Donchian: điều kiện có thể lập trình và chấp nhận bỏ sóng.
- Adam Grimes, *The Art and Science of Technical Analysis*: bối cảnh, pullback,
  failure và tư duy xác suất; không dùng tên sách làm bằng chứng lợi nhuận.
- López de Prado, *Advances in Financial Machine Learning*: tránh leakage,
  purge/embargo và selection bias; không phải nguồn tham số trade.
- Brett Steenbarger: nhật ký thực thi, không coi tâm lý thay thế expectancy.

Đây là gợi ý nguồn reviewer có thể tra cứu; chưa thực hiện literature review
đầy đủ hoặc xác minh nghiên cứu nào áp dụng trực tiếp cho crypto scalp này.
Không có tuyên bố phương pháp/bài viết nào là “tốt nhất”.

## 3. Dữ liệu, thời gian và khả năng biết thông tin

### 3.1 Instrument và universe

Chỉ Binance USD-M, USDT linear `PERPETUAL`, underlying COIN, metadata TRADING
tại decision. Universe nghiên cứu ban đầu cố định: BTC, ETH, SOL, XRP, DOGE,
ADA, LINK USDT; BTC/ETH là benchmark, báo cáo altcoin riêng. Không gọi đây là
toàn thị trường hoặc liquidity ranking. Không dùng top cuối kỳ chọn đầu kỳ.
Mở rộng universe là experiment mới; lưu instrument bị delist và thiếu dữ liệu.
Không lặng lẽ bỏ coin thua hoặc download lỗi. Metadata hiện tại không chứng minh
metadata lịch sử; thiếu lịch sử phải đánh dấu survivorship/metadata limitation.

### 3.2 Input cần lưu

- Nến 1m chuẩn UTC OHLC, base và quote volume; ghép 5m/15m, đối chiếu REST.
- Bid/ask, depth đủ cho size; mark price, funding lịch sử/lịch funding.
- Tick/quantity step, min/max notional, fee schedule có phiên bản, leverage/
  maintenance tier và quy tắc trigger. Missing fee không bằng zero.
- `event_ms`, `received_ms`, monotonic arrival sequence, source, health,
  snapshot/checksum, code/config hash, dataset SHA256, UTC clock uncertainty.
- Thiết kế dữ liệu/adapter mới cần review riêng; không ép quote volume vào
  trường base volume, không lấy close×base-volume gọi là quote volume thật.

### 3.3 Closed bars và thứ tự xử lý

Nến là [open,close). Biết nến không sớm hơn close và thời điểm nhận/finalize.
Không synthetic-fill nến mất, không bỏ qua zero-volume để nối một chuỗi giả.
Missing/conflicting/zero-volume → INVALIDATED(DATA_INVALID), warmup lại đầy đủ;
nến trùng giống hệt là no-op. Health/time uncertainty UNKNOWN → không candidate.

Tại một ranh giới chung: ingest/canonicalize 1m → finalize 5m,15m → cập nhật
features/swing/regime → kiểm tra hủy/expiry → cập nhật setup đang tồn tại → cuối
cùng mới tìm setup mới. Nếu input tới khác thứ tự, chờ đủ watermark; không giả
định một nến 15m chưa nhận đã được biết. Một nến không hoàn thành nhiều bước
setup; mọi bước sau cần bar.open_ms >= previous_step.known_ms. Nếu known_ms
trễ khỏi boundary, nến vừa bắt đầu trước known_ms không được dùng xác nhận.

Cho phép warmup từ lịch sử nhưng không phát catch-up alert. Sau reconnect hủy
setup đang hoạt động; không sống lại setup cũ. Lưu state/audit trước khi công bố.
Live/replay parity phải dùng cùng arrival sequence, clock và watermark, không
chỉ so batch trên dữ liệu đã sort theo exchange time.

## 4. Công thức chung và xu hướng 15m

### 4.1 Chỉ báo và swing

TR=max(H-L, abs(H-Cprev), abs(L-Cprev)). ATR14 Wilder: seed là trung bình 14 TR
có previous close hợp lệ, sau đó ATR=(13×ATRprev+TR)/14. Ít nhất 200 nến 15m,
200 nến 5m liên tục trước khi tìm setup; thêm lịch sử nếu cần xác nhận swings.
Warmup không tạo tín hiệu. Chỉ báo không đủ dữ liệu → UNKNOWN.

Swing high tại j: Hj lớn hơn STRICT cả H(j-2),H(j-1),H(j+1),H(j+2).
Swing low đối xứng với <. Tie không phải swing. known_at là thời điểm finalize
nến j+2, không phải thời gian j. Nến outside có thể tạo cả hai swing: regime
UNKNOWN cho đến khi có chuỗi không nhập nhằng. Không sửa swing lịch sử.

### 4.2 Regime

Lấy bốn pivot mới nhất, sắp theo thời gian pivot; yêu cầu alternating, mỗi loại
hai pivot, tất cả thuộc 16 nến 15m vừa đóng và đều đã confirmed. Không đủ hoặc
hai pivot cùng thời gian → UNKNOWN; không tự gom/cắt pivot để ra trend mong muốn.
- UP: high sau > high trước VÀ low sau > low trước.
- DOWN: high sau < high trước VÀ low sau < low trước.
- Các trường hợp khác: RANGE, không trade.

UP giữ mức vô hiệu ở latest confirmed low; DOWN ở latest confirmed high. Cập
nhật regime mỗi 15m. Khi không còn cùng hướng, hủy setup chưa entry, không tự
đảo vị thế. Với vị thế đang mở, exit theo mục 7 (không tự tạo rule thoát regime).

## 5. Phát hiện impulse và vùng pullback 5m

Tại mỗi nến 5m mới đóng t0, nếu không có setup/open/pending position/cooldown
trên symbol và regime đúng hướng, xét breakout khỏi 12 nến 5m trước t0.

LONG:
- H0=max(high 12 prior bars), L0=min(low 12 prior bars).
- A=ATR14 5m ngay TRƯỚC t0; b=max(2 ticks,0.05×A), freeze A,b.
- C0>H0+b, C0>O0, (C0-Low0)/(High0-Low0)>=0.65, span>0.
- Thân C0-O0>=0.5×A; span<=2×A (tránh entry sau nến quá mở rộng).
- Low0 > latest 15m swing low-b; otherwise reject.

SHORT: C0<L0-b, C0<O0, close-location<=0.35, O0-C0>=0.5×A,
span<=2×A; High0 < latest 15m swing high+b. Strict breakout; equality không đạt.
Ghi snapshot regime, invalidation, H0,L0,A,b và known_at. Setup ID từ
profile/config hash,symbol,side,t0.close; không từ giá tương lai.

### 5.1 Chờ đúng ba nến 5m sau impulse

Thu ba nến có open>=t0.known_at, chỉ consecutive 5m. Regime phải còn cùng hướng.
Nếu nhận trễ khiến không có nhóm 3 consecutive phù hợp trong event TTL → expire.

LONG: mỗi low>=H0-b và không chạm mức vô hiệu 15m-b. Ít nhất một nến có
close<previous 5m close (phải có hồi thật, không ba nến tăng tiếp).
SHORT: mỗi high<=L0+b, không chạm invalidation 15m+b; ít nhất một close>
previous 5m close. Equality ở mức vô hiệu bị hủy; equality ở mép hold được phép.
Previous close của nến pullback đầu tiên là C0. Mức vô hiệu 15m snapshot tại
impulse giữ nguyên cho setup; regime hiện tại vẫn phải được kiểm tra song song.

Sau nến thứ ba freeze PH=max(high), PL=min(low). Yêu cầu
0<PH-PL<=1.5×A. Không có pullback/không compact → REJECTED, không kéo dài nhóm
để chọn một vùng đẹp hơn. Các mức không đổi trong các bước tiếp theo.

## 6. Trigger 1m, retest và lifecycle

```text
IDLE → IMPULSE → PULLBACK_FROZEN → BREAK_CONFIRMED → RETEST_PENDING
     → CANDIDATE → RISK_ACCEPTED → PAPER_INTENT → FILLED → CLOSED
Terminal trước fill: INVALIDATED / EXPIRED / REJECTED / CANCELLED
```

Sau freeze F, nến 1m LATER có open>=F.known_at:
- LONG close>PH+b xác nhận break; SHORT close<PL-b.
- Break phải được biết trước F.known_at+10 phút; equality deadline expires.
- Không dùng bất kỳ nến nào thuộc nhóm pullback để làm break.
- Khi break xác nhận, đóng băng level K=PH (Long), K=PL (Short).

Trong ba phút sau break known_at D, nến 1m LATER có open>=D:
- LONG: low thuộc [K-b,K+b], C>K+b, C>O, close-location>=0.65.
- SHORT: high thuộc [K-b,K+b], C<K-b, C<O, close-location<=0.35.
- Range>0; râu vượt ngoài vùng touch không đạt (không tự nới).
- Không có retest trước D+3 phút → EXPIRED; equality deadline expires.
- Không yêu cầu RSI/BB/volume trong entry v1; volume/depth dùng kiểm tra dữ liệu
  và execution. Volume anomaly thêm sau phải là experiment mới.

### 6.1 Hủy và thứ tự ưu tiên

Mọi active state trước fill kiểm tra: dữ liệu/clock failure → regime đổi →
structural invalidation → TTL → bước xác nhận. Hủy thắng xác nhận cùng event.
- LONG: accepted trade<=PL-b sau freeze; trước freeze mất H0-b. Stop chưa được
  thiết lập thì dùng các mức này. SHORT đối xứng trade>=PH+b / mất L0+b.
- Mất mức vô hiệu 15m đã freeze bằng trade cũng hủy; không chờ nến 15m đóng.
- Tổng tuổi setup từ t0 known_at <45 phút; equality expires.
- One candidate evaluation; bị risk reject thì terminal, không chờ gate tốt lên.
- Không retest nghĩa là bỏ, không chase; một setup/symbol, one fill per setup.
- Cooldown 15 phút từ terminal/position exit; không hồi sinh qua restart.
- Nhiều symbol cùng decision: sort known_at,symbol,setup_id; reserve atomically.
- Hai hướng cùng symbol → reject CONFLICT; không chọn theo PnL tương lai.

### 6.2 Nhận biết candidate không đồng nghĩa có thể khớp

Decision time = lúc retest đóng được finalize và tất cả dependency thực sự có.
Candidate TTL=10s, không gia hạn; health bất thường hủy trước entry. Đánh giá
execution một lần tại decision+latency; không dùng quote trước thời điểm đó.
Baseline latency=3s; predeclared stress 1s/5s/10s, không chọn latency có lời nhất.
Quote dùng tại mốc đó không cũ quá 1s, spread<=5bps, mark age<=1s, book sequence
liên tục; không đủ → reject. Giới hạn freshness là giả thuyết cần đo feasibility.

Adverse drift từ trigger close tới executable entry không quá min(0.1×A,
0.001×trigger). Tính cả tác động size trên book. Equality drift được phép.
Quá TTL/drift, hoặc stop chạm trong thời gian chờ → reject, không báo entry cũ.

## 7. Stop, target, thoát và execution model

- Long stop=PL-b, Short stop=PH+b. Round Long DOWN, Short UP theo tick.
- Dùng stop của TOÀN vùng pullback đã đóng băng, không stop tùy ý theo một râu
  retest để giảm size/risk giả tạo. Không nới stop, không dời về hòa vốn v1.
- Stop distance từ intended executable entry phải trong [0.25×A,2×A].
- Target=entry ±2×abs(entry-stop), round về phía entry (Long down, Short up).
  Freeze target tại intent; actual fill xấu không được dời target để tạo lại 2R.
- Room-to-target: trong 32 nến 15m trước impulse, lấy confirmed swing high gần
  nhất về GIÁ ở trên entry cho Long (swing low gần nhất dưới entry cho Short).
  Target phải trước cản ít nhất b. Không có pivot cản không có nghĩa không có
  resistance; record NONE_OBSERVED, không gán vô hạn room chắc chắn.
- Trước fill recheck net R:R>=1.5, quantity/risk/margin/freshness; fail → cancel.
- Exit khi stop hoặc target chạm theo basis LAST đã đăng ký; mark dùng risk/liquidation.
  Holding timeout=60 phút từ fill: đóng ở quote thực thi đầu tiên sau timeout.
- Không có exit khác/partial/trailing trong v1. Unknown exit coverage → không gán
  win/loss chắc chắn, báo INCOMPLETE và kịch bản loss bảo thủ riêng.

### 7.1 Giá khớp

Long entry sweep ask, exit sweep bid; Short ngược lại, sau latency. Dùng book
depth cho size, không mặc định top-of-book đủ. Adverse slippage reserve không
được double count spread đã có trong executable bid/ask. Stop market gặp gap
khớp giá khả dụng, không mặc định stop price. Touched TP không phải chắc filled.
Nếu chưa có simulator limit queue, TP là market-on-touch paper, không quảng cáo
maker fill. Ghi intended price, trigger basis, thực thi, phí và funding riêng.

Chỉ có OHLC: vòng feasibility, next eligible bar open với delay bảo thủ đã ghi,
both SL/TP same bar → finer data hoặc stop-first sensitivity, không được xác nhận
live profitability. Không cho dữ liệu nến “pass” quote/depth/fill gates.

## 8. Vốn và hard risk gates (baseline cần reviewer phê duyệt)

Paper equity=10.000.000 VND; ledger gốc USDT. Tỷ giá VND/USDT phải có nguồn,
timestamp hoặc assumption cố định ghi trong report, không gọi là lợi nhuận VND
thực nhận. Baseline risk/lệnh=0.25% equity (25.000 VND ở lúc đầu), KHÔNG phải
25% margin. Tổng open+pending stressed risk<=0.75%; max 3 vị thế, 1/symbol.
Tất cả crypto tính cùng bucket tương quan; không tuyên bố diversification model.

Sizing tuyến tính, Decimal và rounding DOWN:

```text
e = giá executable entry dự kiến, s = stop rounded
de, ds = adverse execution allowances chưa nằm trong e/s
ell = abs(e-s) + de + ds + fe*(e+de) + fx*(abs(s)+ds)
B = marked_equity * 0.0025
q = floor_to_step(B / ell), sau đó giảm theo tất cả caps
```

Recompute đúng hướng giá stop-fill và fee ở cả Short/Long, fixture độc lập; ell
trên là allowance bảo thủ, không được double charge ledger actual fills.
Caps: gross portfolio notional<=2×equity, margin khả dụng sau reserve phí, max
quantity/notional metadata, liquidity cap. Size vượt 1% depth khả dụng trong
5bps adverse band → giảm size hoặc reject nếu không đạt min. Không tăng size
để vượt min notional. Fees/spread/slippage dự kiến<=25% gross stop cash loss;
stressed net target profit / stressed cash loss >=1.5, funding payable trong
max-hold được reserve; funding rate chưa biết → documented adverse scenario.

Leverage paper baseline 3x isolated, feasibility tối đa 5x nếu có metadata; không
auto tăng leverage. 20x cũ chỉ giữ stress đối chứng, không baseline và không
quyết định q. Unknown maintenance tiers/liquidation → liquidation_check UNKNOWN,
execution_eligible=false. Có thể tiếp tục research return-unlevered với nhãn
UNKNOWN, không tự gán liquidation proxy PASS.

Daily gate: equity marked tại 00:00 UTC làm anchor bền vững. Drawdown>=1% gồm
realized/unrealized/fees → chặn entry đến hết ngày, exit vẫn hoạt động; không reset
qua restart. Không định giá được equity → chặn entry. Nếu breach tới cùng lúc
candidate, daily gate thắng. Stop/gap có thể vượt risk budget: không bảo đảm lỗ tối đa.

## 9. Quy trình nghiên cứu đăng ký trước

1. Review và đóng băng spec/config/code hash TRƯỚC feature implementation.
2. Viết fixtures tính tay và acceptance tests trước detector; không sửa fixture
   để thuận với output code. Trường hợp spec sai: version mới, nêu lý do.
3. Historical feasibility: ít nhất 180 ngày nếu có, 60/20/20 theo UTC days;
   thiếu lịch sử → INSUFFICIENT_DATA, không giảm ngưỡng bằng chứng.
4. Purge setup nào observation→exit vượt split; embargo>=max setup TTL+holding
   (105 phút) giữa splits, áp dụng toàn market để hạn chế event chồng lấn.
   Warmup dùng past data được phép nhưng không có setup active đi qua split.
5. Giữ config frozen cho validation/test. Chỉ hai hypotheses LONG và SHORT ban
   đầu, không sweep ngầm. Fee/latency stresses là robustness, không chọn winner.
6. Có thay tham số sau review development: log experiment, giới hạn tối đa 4
   configs tổng cộng gồm baseline; chọn trên development/validation, untouched
   test dùng một lần. Failed test → archive, muốn sửa phải có test mới tương lai.
7. Forward shadow/paper trên dữ liệu mới chưa xem, detector không đặt tiền thật.
8. Không tự promotion sang real trading; cần approval riêng ngoài scope file này.

Không dùng dữ liệu đã thấy FIGHT/RIVER/AGT/ALGO/MVLL/BTC hoặc batch bảy ngày
làm untouched test. Chọn regime/chia period bằng dữ liệu contemporaneous hoặc
calendar trước đăng ký, không chia riêng “đoạn đẹp” sau khi xem kết quả.

## 10. Nghiệm thu kỹ thuật bắt buộc

| ID | Fixture/kiểm tra | Điều kiện PASS |
|---|---|---|
| T01 | ATR seed, tick/step, fees | Decimal hoặc tick-integer khớp bảng tính độc lập |
| T02 | Swing 2-right, equal/tie/outside | Không dùng trước known_at, ties không tạo trend giả |
| T03 | Đồng thời đóng 1m/5m/15m, arrival đảo | Đúng thứ tự dependency; no early candidate |
| T04 | Impulse và 3-bar pullback | Freeze đúng, không dùng break bar dựng range |
| T05 | LONG và SHORT positive path | Mỗi setup đúng một candidate sau later retest |
| T06 | Equality trigger/touch/TTL | Strict close; inclusive touch; deadline equality expires |
| T07 | Reclaim, regime đổi, mất invalidation | Hủy thắng confirm, terminal không sống lại |
| T08 | No retest/không hồi/overextended | Skip đúng reason, không chase |
| T09 | Future prefix invariance | Append tương lai không đổi audit quá khứ |
| T10 | Gaps/conflicts/zero/trùng/restart | Invalidations/warmup/cooldown đúng, no duplicate |
| T11 | Entry latency/TTL/stale quote | Không fill trước decision+delay; TTL/drift đúng |
| T12 | Depth/fees/funding/unknown margin | Thiếu dữ liệu reject; không tạo fee=0 hoặc liq PASS |
| T13 | Risk, min qty, portfolio simultaneous | Không oversized; atomic reserve, daily gate persisted |
| T14 | Exit gap/both touches/partial coverage | Không chọn kết quả thuận lợi; đánh dấu uncertainty |
| T15 | Book replay/live mirror | Cùng arrival/config/clock tạo cùng decisions/ledger |
| T16 | Accounting | Equity reconciliation, không trừ phí hai lần, funding đúng side |
| T17 | Aggregates exchange parity | 1m→5m/15m đối chiếu nguồn độc lập, audit mismatch |
| T18 | No-trade, no-signal, downloaded partial | Không gọi là zero-loss success; completeness gate |
| T19 | API safety | Không có private order API/Telegram, no credentials in logs |
| T20 | Cross-symbol arbitration | Không dùng equity/profit tương lai; conflict & reserve đúng |

Synthetic tests, fuzz/property tests có seed, independent numeric oracle và live
capture đều cần thiết. Hai bản cùng gọi một hàm không đủ gọi independent validation.

## 11. Cổng nghiệm thu bằng dữ liệu thật

### G0 — Review trước code

Reviewer giải quyết mọi ambiguity mục 14, ký config hash và evidence plan.
Nếu chưa thống nhất → chỉ prototype/test fixtures, không claim implement đúng.

### G1 — Data / correctness

T01–T20 pass; dataset manifest đầy đủ; không silent drop; 24h capture fault/soak
trong capacity đã đo. Report gap/conflict/stale ratios và thời gian ineligible.
100% quyết định trace được; live/replay parity trên cùng input phải khớp tuyệt
đối, trường thời gian không xác định phải được chuẩn hóa và giải thích trước.
Metadata/fee/liq thiếu không được promotion. Không giấu vùng lỗi dưới dạng no-trade.

### G2 — Lợi thế lịch sử ngoài mẫu (LONG/SHORT riêng)

Đề xuất tối thiểu: test span>=60 ngày, >=100 completed trades/side và >=30 active
UTC days/side; không đủ thì INSUFFICIENT_EVIDENCE, kéo dài dữ liệu. Mẫu đếm không
đủ: block-bootstrap theo ngày, resample TOÀN bộ symbols cùng ngày để giữ phụ
thuộc thị trường; report 95% CI expectancy net R, số blocks, seed/phương pháp.
Nếu phụ thuộc dài hơn ngày, reviewer yêu cầu multi-day blocks/sensitivity.

Điều kiện tất cả cùng đạt:
- Lower bound 95% CI của mean net R >0 ở base costs; không chỉ win rate.
- Profit factor net>=1.20 (zero losses → undefined, không tự PASS).
- Mark-to-market portfolio drawdown<=5% ở baseline sizing 0.25%/trade.
- Double modeled fees/adverse slippage: point expectancy>=0, drawdown<=7.5%.
- 5s latency so với baseline 3s: net expectancy>=0; 10s report như stress, nếu
  intended manual user delay>=10s thì 10s trở thành hard gate.
- Báo concentration: không symbol nào >40% tổng gross positive PnL; bỏ 3 lệnh
  thắng lớn nhất thì total net PnL không âm; pass không thay thế CI.
- Cả LONG/SHORT không đạt riêng thì không bù PnL cho nhau để promotion.
- Báo regimes/subperiods và toàn bộ reject reasons; không bỏ subperiod xấu.

Các ngưỡng governance này là đề xuất review, không định luật thống kê và không
bảo đảm tương lai. Failure phải được công bố; không đổi threshold sau xem test.

### G3 — Forward paper / khả năng thực thi

Ít nhất 30 calendar days, >=100 fills/side, >=20 active days/side; nếu ít giao
dịch kéo dài, không nới rule. Dữ liệu quote/depth thật sau decision. G2 metric
expectancy/CI/DD cơ sở vẫn phải đạt trên mẫu forward đủ independent blocks;
chỉ “30 ngày có lời” không đủ. Đo p50/p95/p99 alert→decision→intent→fill, slippage,
spread, depth, funding, cancellation, unknown exits, drift reject và sizing reject.
Không có unexplained ledger divergence, zero duplicate fills. Unknown position
outcome không được loại khỏi mẫu để nâng win rate; báo lower/upper outcome bounds,
promotion bị chặn cho đến khi reconcile hoặc conservative bounds vẫn đạt.

Ghi chênh lệch expected và observed paper cost; observed p95 adverse slippage
vượt reserve → INVALID_COST_MODEL, freeze và đăng ký lại. Do paper không đứng
trong hàng chờ thật, không claim exchange-certified fills; market impact cap và
book simulation còn limitation. Paper pass không tự cấp phép lệnh thật.

## 12. Báo cáo bắt buộc và kết luận được phép

Artifacts: immutable raw manifest, metadata/fee versions, config/code hash,
frozen levels, known_at timestamps, state audit, all candidates/rejections,
intents/fills/exits, marked equity series, cost decomposition, seeds và test log.

Dashboard: detected→setup→candidate→risk accepted→filled counts; win rate (net
PnL>0), average win/loss, mean/median net R, expectancy CI, profit factor, max
drawdown/duration, streaks, MAE/MFE tới trước exit, turnover, costs, fill ratios,
by symbol/side/regime/time. Capital constrained one portfolio, independent profile
accounts chỉ để đối chứng, không cộng balances. Baselines: no-trade và fee-aware
simple directional breakout với risk/caps giống nhau; comparator registration
riêng trước test, không dùng nó chọn tham số sau biết test.

R_cash của mỗi lệnh là stressed cash loss đã reserve tại intent sau rounding/caps
(q×ell), KHÔNG phải risk budget tối đa nếu q bị cap nhỏ hơn. Net R=actual net
PnL/R_cash, gồm phí và funding; R_cash freeze, không sửa mẫu số sau exit. Gap
có thể làm loss<-1R. Profit factor=sum positive net PnL/abs(sum negative net PnL),
hòa vốn tính riêng, không coi là win. Equity curve và DD dùng giá executable
mark-to-liquidate sau chi phí ước tính, không chỉ mark price hoặc equity đã chốt.

```text
CODE_FAIL / DATA_INCOMPLETE / INSUFFICIENT_EVIDENCE / REJECTED_NO_EDGE
HISTORICAL_EDGE_CANDIDATE / FORWARD_PAPER_QUALIFIED
```

Không có nhãn SAFE, GUARANTEED_PROFIT hay APPROVED_REAL_TRADING trong v1.
Win rate 70% không phải hard gate: 70% thắng vẫn có thể âm sau payoff/chi phí.
Một setup hợp lệ nhưng thua không chứng minh code sai; code đúng nhưng expectancy
âm nghĩa là loại chiến lược, không sửa lịch sử để chuyển thua thành thắng.

## 13. Kế hoạch triển khai SAU review

1. Viết numeric fixtures/state contracts và negative cases, review lần hai.
2. Collector/metadata/quote-health + immutable journal; respect API limits.
3. Feature/swing/regime + detector riêng, không import side-effect live watcher.
4. Sizing/portfolio engine + paper execution, recovery và accounting tests.
5. Offline feasibility, chronological research, untouched test một lần.
6. Forward shadow/paper và báo gate; không Telegram/order thật mặc định.

Mỗi bước có exit criteria G0–G3, báo blockers. Không coi “chạy script xong” là
đã nghiệm thu lợi nhuận. Existing OHLC backtests chỉ reuse loader đã kiểm tra;
không reuse liquidation proxy/cap-loss giả định làm engine mới được chứng nhận.

## 14. Checklist giao cho model reviewer

Reviewer cần phản biện, không chỉ sửa câu chữ:
1. Regime four pivots có quá sparse/unstable? Outside/ties và simultaneous arrival
   có tạo trạng thái chưa định nghĩa? Nếu thay swing, version và fixture nào?
2. Breakout→3×5m hold→1m break→retest có còn đúng pullback hay xác nhận quá muộn?
   Có selection bias chỉ lấy retest? No-retst skip là intentional, đo thế nào?
3. TTL 45m, known_at và later-bar constraint có nhất quán với data latency?
4. Invalidation bằng trade vs closed-bar có kiểm thử được với nguồn dữ liệu đã có?
5. ATR/room/cost gates có làm không thể trade hoặc target không thể thực thi?
6. Stop toàn range có phù hợp luận điểm? Không được thu hẹp chỉ để đủ size.
7. ell/reserve/slippage/funding có double count hay thiếu phí stop/market impact?
8. Nguồn lịch sử book/fees/metadata/liq nào có thể lấy hợp pháp và đủ chất lượng?
   Nếu không có thì giai đoạn nào bắt buộc INSUFFICIENT_EVIDENCE?
9. Risk 0.25%, total 0.75%, notional 2x, drawdown 5% có nhất quán? Có nên giữ
   chuẩn ref-1 0.1%/0.5% thay vì profile mới? Cần phê duyệt tường minh.
10. Confidence/bootstrap/multiple testing, concentration và sample minimum có
    hợp lý với tần suất? Định nghĩa conservative bounds cho unknown fills đủ chưa?
11. Bộ tiêu chí có thực sự phân biệt edge với noise, hay có thể chọn lọc qua nhiều
    vòng thử để pass? Ai giữ tập test và ai phê duyệt experiment budget?
12. Liệt kê blockers và sửa normative text trước code. Kết luận GO_RESEARCH hoặc
    NEEDS_REVISION; không kết luận “trade có lãi chắc chắn”.

**Đề nghị review:** đánh giá tính xác định, khả năng triển khai, leakage, execution,
risk, chất lượng evidence; đề xuất sửa từng mục có lý do. Chưa code profile mới
cho đến khi người dùng chốt phiên bản solution sau review.

## 15. Kết quả review chuyên môn — 2026-12-03

**G0: `NEEDS_REVISION`.** Setup đáng kiểm chứng như một giả thuyết nghiên cứu.
Giữ cấu trúc 15m → 5m → 1m, stop toàn vùng pullback và cổng kỳ vọng ròng.
Chốt các quy tắc đề xuất dưới đây thành bản 0.2 trước khi triển khai detector
chính thức. Các ngưỡng gốc vẫn là tham số nghiên cứu chờ phê duyệt. Phần review
này dựa trên đặc tả, các điểm liên quan trong repo và tài liệu nguồn, chưa đo
coverage, tần suất setup hoặc expectancy.

### B1 — Đồng hồ, dữ liệu đến trễ và hủy setup (§3–6)

- Phân biệt `event_ms` của sàn với thời điểm hệ thống xử lý được dữ liệu.
  Lưu UTC nhận để audit, dùng clock monotonic cho timer và arrival sequence
  để replay. Ghi cả event timer vào journal. Khi timer đến hạn, dùng snapshot
  đã ingest đến timer theo sequence, với tuổi quote/mark tính từ thời điểm
  nguồn sau kiểm tra lệch clock. Ví dụ quote nhận trước timer 100 ms và còn
  fresh là hợp lệ. Quote tới sau timer không được quay lại thay snapshot.
- Chọn ngữ nghĩa cho later bar. Đề xuất giữ chủ đích ở §3.3: lấy cụm ba nến
  liền nhau đầu tiên có open ≥ `t0.known_at`; so close của nến đầu với C0 như
  §5.1. Với impulse finalize lúc 12:00:00.250, cụm đầu mở 12:05, 12:10, 12:15
  và hoàn tất từ 12:20. Trade vi phạm mức hold hoặc mức vô hiệu vẫn hủy trong
  khoảng chờ. Cụm đầu không đạt thì terminal. Đo riêng tỷ lệ trễ làm bỏ nến;
  với retest, deadline strict 3 phút có thể chỉ còn một nến đủ điều kiện khi
  finalize trễ dưới 1 phút. Fixture phải mô phỏng độ trễ dương.
- Định nghĩa riêng ngưỡng gap/lateness và phạm vi recovery cho nến, LAST,
  mark và book. Watermark có timeout cố định. Gap nến gây warmup lại cho
  symbol. Mất LAST/book hủy setup trước fill và cần đồng bộ lại feed.
  Khi đang có vị thế, vẫn theo dõi exit từ các feed còn hợp lệ; nếu thiếu
  coverage có thể bỏ lỡ stop/target, retain vị thế/reserve và đánh dấu
  outcome chưa xác định cho đến khi reconcile. Restart phục hồi ledger,
  daily latch, open exit intent và cooldown từ journal.
- Chốt một feed LAST có định danh và dedupe. Xử lý trade theo arrival;
  dữ liệu backfill chỉ phục vụ audit/reconcile. Chuẩn hóa equality của
  structural invalidation: đề xuất trước freeze hủy khi LONG trade < H0−b
  hoặc SHORT trade > L0+b để khớp biên hold của §5.1. Sau freeze và tại mức
  vô hiệu 15m, chạm mức là hủy. Chốt break-confirmed là event audit và
  retest-pending là state chờ tiếp theo, cùng một cập nhật atomic.
- Giữ bốn pivot strict trong bản đầu. Khi outside/tie khiến bốn pivot gần
  nhất không tạo được chuỗi hợp lệ, trả UNKNOWN theo đúng cửa sổ. Freeze
  danh sách cản từ 32 nến đã đóng *trước* nến 5m impulse, chỉ lấy pivot đã
  confirmed trước khi nến impulse mở. Đo regime occupancy, từng bước của
  funnel và no-retest riêng trên development để thấy setup sparse ở đâu.

### B2 — Mốc khớp, coverage và vòng đời vị thế (§6–7)

- Đề xuất `eligible_at = decision + latency`; tại timer đánh giá đúng một
  lần. TTL strict tại 10 giây tính từ decision, vì vậy latency đúng 10 giây
  hiện tạo zero fills. Muốn chạy stress 10 giây, phê duyệt riêng TTL stress
  dài hơn hoặc đổi quy tắc biên trước đăng ký. Báo riêng trường hợp không
  đủ fills cho stress. Định nghĩa spread là (ask−bid)/mid.
- Chốt latency exit riêng cho stop, target, timeout và cách quan sát LAST.
  Trigger hợp lệ đầu tiên tạo exit intent bền vững. Intent tiếp tục thoát
  khi quote đầu tiên đủ điều kiện sau latency, kể cả khi giá đã quay lại.
  Khi chưa khớp đủ size thì giữ vị thế/reserve. Một v1 all-or-none có thể
  dùng full sweep khi đủ depth, đồng thời báo số lần thiếu depth và độ trễ
  chờ exit. Cần fixture gap, trigger trùng timeout, repeated quote và restart.
- Tái dựng USD-M L2 bằng snapshot và diff stream: sự kiện đầu bao phủ ID
  snapshot, sau đó kiểm tra chuỗi `pu` và resync khi đứt. Lưu cả snapshot,
  sequence và arrival. Kline/trade archive hỗ trợ phát hiện khả thi và
  trình tự giá, chưa chứng minh có book/arrival/metadata lịch sử đủ cho G2.
  Lập manifest theo symbol và khoảng thời gian, kiểm tra chất lượng và quyền
  sử dụng trước khi gắn nhãn execution-grade.
  [Binance USD-M order book](https://developers.binance.com/en/docs/products/derivatives-trading-usds-futures/websocket-market-streams/How-to-manage-a-local-order-book-correctly)
  · [Binance Public Data](https://github.com/binance/binance-public-data).
- Trong repo, `weekly_backtest.get_rows` và `cached` chỉ là ứng viên reuse
  cho dữ liệu public sau khi kiểm tra timestamp/cấu trúc/coverage.
  `weekly_backtest.trade_path/account` có assumptions fill và isolated
  proxy riêng. `manual_trade_replay.evaluate` là replay OHLC, net estimate
  thiếu funding, gap/slippage execution và liquidation. Dùng chúng để đối
  chiếu feasibility có nhãn, không dùng làm oracle cho engine mới.
  Nếu thiếu L2 lịch sử, thu forward capture theo kế hoạch đăng ký trước.
  G2 giữ trạng thái thiếu bằng chứng đến khi có mẫu execution-grade đủ dài,
  hoặc phải phê duyệt và version lại đường nghiệm thu prospective trước
  khi quan sát kết quả.

### B3 — Sizing và kế toán (§7–8, §12)

- `e(q)` là VWAP sweep cho chính q. Từ cùng snapshot, lấy upper bound cho q
  theo lot, margin, notional và depth. Định nghĩa tập lot hữu hạn rồi chọn
  q lớn nhất thỏa tất cả gate bằng phép tìm kiếm có kiểm chứng. Chỉ dùng
  binary search cho ràng buộc đã chứng minh đơn điệu. Với q đã chọn, kiểm
  lại drift, khoảng stop, min notional, risk và net R:R sau rounding; reserve
  atomically. Đề xuất depth cap theo base quantity trên phía khớp, trong
  5 bps tính từ best quote cùng phía. Fixture cần L2 nhiều tầng và case
  best quote pass nhưng VWAP fail.
- Với `d=+1/-1` cho LONG/SHORT, dùng `e_w=e+d*de`,
  `s_w=s-d*ds`. Stressed loss mỗi đơn vị bằng
  `d*(e_w-s_w)+f_entry*e_w+f_exit*s_w+funding_debit_per_unit`.
  Giá stress phải dương. Dùng loss này cho reserve và mẫu số R freeze sau
  rounding; nếu dùng fee allowance bảo thủ khác, ghi công thức riêng.
  Tách fee, spread, book sweep, residual slippage và funding. Giá sweep
  đã phản ánh spread và depth. Chốt target exit allowance và một mốc
  tham chiếu độc lập để xác định tử số gate chi phí 25%; chốt double-cost
  stress ngay cả khi entry/exit không đổi vì fee thay đổi. Actual ledger
  chỉ tính actual simulated fills và funding một lần.
- Funding reserve theo các kỳ có thể chồng với thời gian nắm giữ và chờ
  exit. Hạch toán funding theo vị thế tại mốc settlement, với fixture fill
  và exit ngay cùng mốc. Hạch toán daily latch từ equity trước entry;
  midnight thiếu snapshot đủ chuẩn thì khóa entry và xử lý anchor theo
  chính sách đã đăng ký. Dùng mark sàn cho maintenance/liquidation và
  liquidation-value equity theo depth cho DD. Chốt freshness, margin
  headroom và thứ tự liquidation/exit. Thiếu giá định danh là coverage
  failure, không được bỏ đoạn DD.
- 0,25%/0,75% và 2x gross là baseline paper đề xuất; 5% DD là cổng
  quan sát trên equity path. Gap, tương quan và thanh khoản có thể làm
  loss vượt reserve. Giữ risk của ref-1 ngoài profile này. Owner cần
  duyệt sizing, giả định fee/funding và maintenance tier có nguồn trước G0.

### B4 — Thiết kế bằng chứng và quyết định (§9–12)

- 180 ngày với holdout 20% chỉ cho 36 ngày. Nếu giữ tỷ lệ này, đăng ký
  ít nhất 300 ngày *đủ điều kiện chia mẫu* để có 60 ngày test, cộng buffer
  và warmup, hoặc đăng ký ngày UTC cụ thể bảo đảm holdout đủ 60 ngày.
  Tách đuôi đóng vị thế khỏi cửa sổ mở lệnh. 105 phút chỉ bao phủ TTL và
  holding danh nghĩa; thêm trễ khớp/exit hoặc đánh dấu các vị thế chưa
  reconcile tại cutoff. Áp cutoff mở lệnh theo thời gian biết được trước
  để tránh loại có chọn lọc theo exit thực tế.
- Đăng ký trước hai giả thuyết LONG/SHORT và cách cấp quyền riêng từng
  side. Đề xuất CI 95% hai phía cho từng side, tính phân vị 2,5% của
  bootstrap làm lower bound. Với hai kiểm định một phía đăng ký trước,
  mức 2,5% mỗi phía cho sai số gia đình tối đa 5% theo Bonferroni nếu
  bootstrap được hiệu chỉnh phù hợp. Cố định estimand là ratio
  sum(net R)/count trên các trade, nhóm trade theo UTC ngày entry, giữ
  tất cả symbol và ngày zero-trade. Đăng ký seed, replicate count, block
  length chính và độ nhạy nhiều ngày trên development trước khi mở test.
  Defensible block count không đủ → INSUFFICIENT_EVIDENCE, kể cả khi đủ
  100 trades. Chốt quy tắc replicate zero-trade và cách xử lý trước test.
- Đăng ký replay LONG-only và SHORT-only cho gate từng side, cùng một
  replay combined với vốn thật sự chia sẻ để kiểm tra caps và DD danh mục.
  Quy định PF/DD/stress/concentration áp vào replay nào. Stress phí/latency
  phải rerun accept/reject, fills và accounting, báo thêm coverage, số fill
  và ngưỡng sample áp dụng. Bỏ top 3 thắng là kiểm tra concentration trên
  ledger frozen, không xóa giao dịch rồi diễn giải DD mới như kết quả
  khả thi. Định nghĩa gross positive PnL là tổng net PnL dương của các lệnh
  để phần đóng góp theo symbol nhất quán với báo cáo.
- Đóng băng holdout manifest, owner giữ test, code/config và điều kiện
  phân tích trước lần mở duy nhất. Forward có lịch đọc kết quả đã đăng
  ký trước; có thể kéo dài theo điều kiện sample/coverage, không kéo dài
  theo số lần CI chưa qua. Unknown outcome phải được reconcile hoặc đưa
  vào stress bound có giả định và dữ liệu hữu hạn. Nếu không thiết lập
  được bound, chặn nghiệm thu. Phân biệt DATA_INCOMPLETE khi thiếu coverage
  cần thiết, INSUFFICIENT_EVIDENCE khi sample đạt chất lượng nhưng chưa đủ,
  và REJECTED_NO_EDGE khi mẫu đủ mà không vượt cổng đã đăng ký.
- Trình tự freeze: phê duyệt spec, config, giả thuyết và evidence plan
  trước implementation; khóa code hash đã qua G1 trước khi mở holdout.
  Sửa code sau khi mở holdout cần ghi lý do và đánh giá ảnh hưởng đến
  tính độc lập của test.

### Bàn giao cho model triển khai

Chuyển B1–B4 thành quy tắc chuẩn trong các mục tương ứng sau khi owner duyệt.
Bổ sung fixtures vào T01–T20 cho finalize trễ dương, cùng mốc timer/quote,
LAST invalidation trong khoảng chờ, TTL stress 10s, VWAP theo q, funding cùng
mốc fill/exit, mất feed khi có vị thế, restart sau reserve và trước fill,
và purge không phụ thuộc outcome. Chạy independent numeric oracle cho hai
side. Sau G0, xây detector/ledger paper cô lập, kiểm G1 trước khi mở holdout.
Các cửa sổ đã xem, gồm BTC minh họa, chỉ dùng để minh họa hoặc debug.

## 16. Tín hiệu để người dùng tự đánh giá chart và vào lệnh thủ công

**Phạm vi đề xuất cho bản 0.2.** Có thể code fixture, mô phỏng và preview alert.
Detector chính thức chờ chốt G0. Kênh gửi thật cần bật riêng sau khi kiểm thử,
chỉ gửi thông tin để người dùng quyết định. Các ngưỡng và đòn bẩy dưới đây
là cấu hình paper chờ kiểm chứng.

- **Hai thời điểm thông báo.** `WATCH` sau break 1m hợp lệ để người dùng có
  thời gian mở chart, kèm level retest và deadline. `RETEST_CONFIRMED` sau
  retest đóng nến và kiểm tra execution ban đầu thành công. Cùng setup ID,
  mỗi trạng thái phát tối đa một lần. WATCH chưa có điểm vào đã xác nhận.
  Alert đến trễ phải hiện thời điểm quan sát và trạng thái hiện tại.
- **Điểm vào sẽ nằm ngay trong alert xác nhận.** Ghi close nến retest là
  giá tham chiếu, giá có thể khớp tại snapshot theo size, và biên chống
  đuổi giá. Nếu `c` là close retest và `D=min(0.1×ATR5m,0.001×c)`,
  LONG có trần `c+D` (round xuống tick), SHORT có sàn `c−D` (round lên
  tick). So sánh trên VWAP ask cho LONG, bid cho SHORT với size đang xét.
  Biên này chỉ là điều kiện giá. Trước khi cân nhắc entry, kiểm lại stop
  chưa bị chạm, setup chưa hủy, stop distance, spread/depth và net R:R
  từ giá hiện tại. Giữ stop và target đã công bố, tính lại size và R:R
  theo giá mới; skip nếu không còn đạt gate. Không đuổi giá, không tự
  nới stop hoặc dùng lại alert hết hạn khi giá quay về.
- **Thời gian xem chart là biến đo riêng.** TTL 10s ở §6.2 là cửa sổ paper
  baseline. Với luồng thủ công, đo thời gian từ decision đến nhận alert,
  mở chart và kiểm lại giá. Đăng ký trước stress theo độ trễ quan sát
  được, ví dụ 15s/30s/60s là các kịch bản thử. Khi chưa duyệt và kiểm
  định TTL thủ công, alert chỉ dùng để theo dõi hoặc paper. Khi có cấu
  hình thủ công, alert ghi giờ hết hạn tuyệt đối UTC+7 và phải có cách
  kiểm trạng thái, giá mới trước khi dùng. Nếu hệ thống chỉ gửi tin
  tĩnh và không kiểm được điều kiện hiện tại, trạng thái là WATCH_ONLY.
- **Đòn bẩy và size.** 3x isolated là baseline mô phỏng. Tính size từ
  equity, stop, phí, funding và slippage theo §8 với baseline 0,25%
  equity/lệnh, rồi kiểm tra margin, maintenance tier và khoảng cách
  thanh lý so với stop stress. Cấu hình thủ công nếu được phê duyệt sẽ
  chọn mức đòn bẩy thấp nhất trong tập đã đăng ký để đủ margin cho size
  trong giới hạn rủi ro. Nếu thiếu dữ liệu tài khoản hoặc tier, báo
  `LEVERAGE_UNVERIFIED`, chỉ hiển thị mô phỏng được gắn nhãn. Không nâng
  đòn bẩy để tăng size hoặc cứu setup fail. Dữ liệu Binance cho thấy
  leverage bracket có thể có hệ số riêng theo tài khoản.
  [Binance USD-M Account, Notional and Leverage Brackets](https://developers.binance.com/en/docs/catalog/core-trading-derivatives-trading-usd-s-m-futures/api/rest-api/account).
- **Nội dung alert.** Symbol, LONG/SHORT, setup ID, lý do 15m/5m/1m,
  thời điểm xác nhận, chart để mở, retest level, giá snapshot, trần
  LONG/sàn SHORT, stop, TP, net R:R, risk budget và size/margin paper
  nếu đủ dữ liệu, trạng thái leverage, giờ hết hạn và điều kiện bỏ qua.
  Kiểm thử render và chống gửi trùng bằng kênh giả trước. Sau khi có
  cấu hình nhận và quyền bật kênh riêng mới gửi thông báo thật.

G2/G3 vẫn là điều kiện đánh giá edge lịch sử và forward paper. Báo riêng
kết quả cho độ trễ thủ công với đầy đủ spread/depth/fees; một benchmark
paper 3s đạt cổng chưa đủ bằng chứng cho luồng mở chart rồi mới quyết định.
