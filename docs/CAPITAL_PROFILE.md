# Capital profile — 10 triệu VND

Status: **research planning profile, not a live risk certificate.** The profile
is implemented in `signaltrading/capital_profile.py` and used by the trend-regime
research runner. Exchange minimums, fee tiers and maintenance-margin tiers change;
re-check them before any real order.

## 1. Quy đổi và ngân sách

| Item | Value |
| --- | ---: |
| Vốn | 10.000.000 VND |
| Tỷ giá giả định | 26.300 VND/USDT |
| Vốn USDT | ≈ 380 USDT |
| Risk mỗi lệnh | 0,5% ≈ 1,90 USDT |
| Daily stop | 2% ≈ 7,60 USDT |
| Max drawdown | 10% ≈ 38 USDT |
| Max vị thế | 2 |
| Đòn bẩy sàn (isolated) | 5x |
| Max gross leverage | 1,0x |
| Maintenance margin giả định | 0,4% |
| Buffer stop/thanh lý | 0,5 |
| Min notional giả định | 5 USDT |
| Taker fee | 0,05% mỗi chiều |
| Slippage | 0,05% mỗi chiều |

## 2. Sizing theo rủi ro, không theo đòn bẩy sàn

Công thức:

```text
notional = equity * risk_per_trade / stop_distance
```

Ví dụ stop cách entry 4%:

| Item | Value |
| --- | ---: |
| Risk | 1,90 USDT |
| Notional | 47,50 USDT |
| Margin ở 5x | 9,50 USDT |
| Effective leverage | 0,125x |
| Round-trip cost ở 0,10% | 0,095 USDT |

Với stop 2%, notional tăng lên 95 USDT; với stop 8%, notional giảm còn 23,75 USDT.
Đòn bẩy hiệu dụng thường dưới 0,5x. Đây là mức đúng cho tài khoản nhỏ; dùng hết
x10/x20 chỉ làm tăng xác suất cháy tài khoản.

## 3. Liquidation buffer

Ở 5x isolated, khoảng cách thanh lý xấp xỉ:

```text
1 / 5 - 0,004 = 19,6%
```

Profile chỉ chấp nhận stop tối đa:

```text
19,6% * 0,5 = 9,8%
```

Nếu stop cấu trúc rộng hơn 9,8%, lệnh bị từ chối với lý do
`STOP_TOO_WIDE_FOR_LEVERAGE`. Không nới stop để “cho vừa lệnh”.

## 4. Min notional và hệ quả với 380 USDT

Nếu notional tính theo risk nhỏ hơn 5 USDT, lệnh bị từ chối với lý do
`BELOW_MIN_NOTIONAL`. Với vốn nhỏ, điều này xảy ra khi stop quá rộng hoặc
risk-per-trade quá thấp. Không được tăng risk chỉ để vượt min notional.

Hệ quả thực tế:

- Không nên chia vốn thành nhiều lệnh nhỏ.
- Không nên chạy basket 20 coin.
- Phí round-trip 0,2% (fee + slippage) là rào cản lớn; chiến lược giao dịch
  quá thường xuyên sẽ bị phí ăn hết lợi nhuận.
- Funding carry cần chia vốn spot/perp và có lợi nhuận tuyệt đối nhỏ; chưa phù
  hợp ở quy mô này.

## 5. Kiểm tra trước khi vào lệnh

1. Stop cách entry bao xa? Nếu > 9,8%, bỏ.
2. Notional theo risk có ≥ 5 USDT không? Nếu không, bỏ.
3. Tổng gross notional sau lệnh có ≤ 1,0x equity không?
4. Hôm nay đã lỗ ≥ 2% chưa? Nếu rồi, không vào mới.
5. Drawdown từ đỉnh có ≥ 10% chưa? Nếu rồi, dừng vào mới.
6. Có tin tức/thanh khoản bất thường không? Nếu có, giảm size hoặc đứng ngoài.

## 6. Giới hạn

- Đây là profile nghiên cứu, chưa phải cấu hình live.
- Chưa mô hình phí maker, funding bất thường, trượt giá khi thanh lý, lỗi API.
- Chưa có risk engine/reconciliation/kill switch.
- Không có cam kết lợi nhuận. Mục tiêu năm đầu là tồn tại và chứng minh quy trình.
