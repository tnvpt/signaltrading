# Kết quả Session VWAP mở rộng — 05/12/2026

**Kết luận: không có biến thể phát sinh lệnh nào dương PnL ở chi phí cơ sở.**
Đây là mô phỏng, không phải giao dịch thật hay bằng chứng có thể kiếm lời.

## Phạm vi đã chạy

- 01/05/2026–31/10/2026 UTC; BTC, SOL, XRP, DOGE, ADA, LINK USDT perpetual.
- 36 ZIP tháng khớp SHA256 công bố; 1,589,760 nến 1m, 317,952 nến 5m.
- Tháng 5–8 development; tháng 9 validation; tháng 10 holdout theo thời gian.
- Không thay bộ quy tắc/chi phí sau khi xem PnL; chưa có mã Pine gốc để đối chiếu.
- Rủi ro mô hình tối đa 10 USDT/lệnh trước gap/funding; notional tối đa 1000 USDT.
- Phí giả định 0,05% mỗi chiều; trượt giá bất lợi 0,1% mỗi chiều; funding lịch sử.
- Tài khoản độc lập theo coin/biến thể: KHÔNG cộng các biến thể thành lợi nhuận danh mục.

## Toàn kỳ — chi phí cơ sở

| Biến thể | Lệnh | Thắng | PnL ròng USDT | Profit factor | PnL TB/lệnh |
|---|---:|---:|---:|---:|---:|
| Hồi quy / VWAP | 0 | 0 | 0.00 | — | — |
| Hồi quy / dải 2σ đối diện | 20 | 4 | -45.47 | 0.21 | -2.27 |
| Hồi quy / 2R cố định | 23 | 6 | -46.34 | 0.23 | -2.01 |
| Tiếp diễn retest / 2R | 4 | 2 | -13.82 | 0.31 | -3.45 |

## PnL theo từng phân kỳ — chi phí cơ sở

| Biến thể | Development | Validation | Holdout tháng 10 |
|---|---:|---:|---:|
| Hồi quy / VWAP | 0.00 (0 lệnh) | 0.00 (0 lệnh) | 0.00 (0 lệnh) |
| Hồi quy / dải 2σ đối diện | -33.80 (14 lệnh) | -0.95 (2 lệnh) | -10.71 (4 lệnh) |
| Hồi quy / 2R cố định | -32.04 (15 lệnh) | -11.46 (6 lệnh) | -2.84 (2 lệnh) |
| Tiếp diễn retest / 2R | -13.82 (4 lệnh) | 0.00 (0 lệnh) | 0.00 (0 lệnh) |

## Chi phí gấp đôi — phải đọc cùng số lệnh

| Biến thể | Lệnh | PnL ròng USDT |
|---|---:|---:|
| Hồi quy / VWAP | 0 | 0.00 |
| Hồi quy / dải 2σ đối diện | 2 | 4.60 |
| Hồi quy / 2R cố định | 3 | 3.35 |
| Tiếp diễn retest / 2R | 1 | -10.00 |

Stress CHẠY LẠI bộ lọc chứ không giữ cùng tập lệnh. Hai dòng dương chỉ còn 2–3 lệnh;
không thể kết luận tăng phí cải thiện chiến lược. Holdout stress không có lệnh.

## Phân tích, không chọn lọc kết quả

- 352 setup ứng viên: 279 hồi quy, 73 tiếp diễn, trước các cổng thực thi.
- Hồi quy 2R: Long 8 lệnh, -3.79 USDT; Short 15 lệnh, -42.55 USDT.
- Tiếp diễn: Long 6.18 USDT với 2 lệnh; Short -20.00 USDT với 2 lệnh.
  Không được chọn riêng 2 lệnh Long rồi công bố chiến lược đã có lợi thế.
- Hồi quy 2R: 20/23 lệnh hết thời gian giữ, 3 stop; 0 chạm target 2R.
- PnL hồi quy 2R trước phí nhưng SAU slippage -33.21 USDT; phí 13.13 USDT.
  Không chỉ do phí: biến thể này vẫn âm trước phí ở mô hình slippage đã chốt.
- Funding đã đọc/kiểm tra, nhưng tổng funding các lệnh được nhận bằng 0;
  không suy ra funding không quan trọng với cấu hình khác.
- Bootstrap theo ngày của hồi quy 2R toàn kỳ: CI95% PnL TB/lệnh xấp xỉ
  [-3,93; -0,10] USDT, chỉ 20 ngày có lệnh. Đây là thống kê thăm dò,
  không hiệu chỉnh thử nhiều biến thể, không phải chứng nhận độ tin cậy.
- Các phân kỳ/biến thể còn lại thiếu số ngày hoạt động để báo CI theo ngưỡng đặt trước.

## Kiểm chứng và giới hạn

- 80 hash đầu vào, 4 hash mã/đặc tả khớp.
- 18 kiểm tra prefix và 18 đối chiếu VWAP/sigma độc lập.
- 53 dòng sổ lệnh qua mọi biến thể/chi phí được đối soát; không phải 53 lệnh độc lập.
- PnL theo tháng/coin/chiều và toàn kỳ khớp sổ lệnh. Tín hiệu không vào trước quyết định.
- 183 unit tests đạt tại lúc tạo báo cáo; test không chứng minh mô hình khớp lệnh thực tế.
- Chưa có bid/ask/depth lịch sử, lot/min-notional, vốn danh mục, liquidation,
  drawdown đánh dấu theo thị trường hay forward paper. Tick là giả định.
- 6 coin được chọn, đều còn dữ liệu; có selection/survivorship bias. Holdout lịch sử
  có thể đã dùng trong nghiên cứu khác, KHÔNG gọi là test hoàn toàn chưa thấy.

## Quyết định

Giữ trạng thái RESEARCH_ONLY, không bật alert vào lệnh/giao dịch thật.
Không nới cổng chi phí, kéo dài giữ lệnh, tắt Short hoặc đổi mục tiêu chỉ để sửa kết quả này.
Nếu nghiên cứu tiếp: mã Pine gốc + dữ liệu chi phí thực tế, giả thuyết mới đăng ký
trước, đối chứng đơn giản và một giai đoạn forward mới. Bản hiện tại chưa đạt.

## Tệp bằng chứng

- Báo cáo JSON: `/home/tuan/project/myproject/signalcryto/data/session-vwap-expanded-01.json`
- Sổ vào/thoát lệnh CSV: `/home/tuan/project/myproject/signalcryto/data/session-vwap-expanded-trades-01.csv`
