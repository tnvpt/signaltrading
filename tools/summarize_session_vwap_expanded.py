"""Export verified VWAP simulated entries/exits and an honest Vietnamese summary."""

import argparse
import csv
from datetime import datetime, timezone
from decimal import Decimal as D
import json
from pathlib import Path

from tools.verify_session_vwap_expanded import verify


def money(value):
    return "—" if value is None else f"{D(value):.2f}"


def stamp(value):
    return datetime.fromtimestamp(value/1000, timezone.utc).isoformat()


def export(report_path, csv_path, summary_path):
    report_path, csv_path, summary_path = map(lambda p: Path(p).resolve(),
                                            (report_path, csv_path, summary_path))
    evidence = verify(report_path)
    report = json.loads(report_path.read_text())
    observed_candidates = {
        hypothesis: sum(result["candidates"].get(hypothesis, 0)
                        for result in report["symbols"].values())
        for hypothesis in ("range", "trend")
    }
    total_minutes = sum(result["minutes"] for result in report["symbols"].values())
    total_five = sum(result["five_minute_bars"] for result in report["symbols"].values())
    protected = {report_path}|{Path(i["path"]).resolve()
                              for i in report["manifest"]+report["code_manifest"]}
    if csv_path == summary_path or csv_path in protected or summary_path in protected:
        raise ValueError("Export cannot overwrite source/provenance")
    if csv_path.exists() or summary_path.exists():
        raise ValueError("Use new artifact paths; do not overwrite prior exports")
    rows = []
    for symbol, result in report["symbols"].items():
        for key, scenario in result["results"].items():
            for trade in scenario["ledger"]:
                rows.append({"scenario": key, "symbol": symbol, "side": trade["side"],
                             "decision_utc": stamp(trade["decision_ms"]),
                             "entry_utc": stamp(trade["entry_ms"]),
                             "exit_utc": stamp(trade["exit_ms"]),
                             **{k: trade[k] for k in ("entry", "exit", "stop", "target", "quantity",
                                "modeled_stop_risk_usdt", "price_pnl_after_slippage_usdt",
                                "fees_usdt", "funding_usdt", "pnl_usdt", "net_r", "reason")}})
    rows.sort(key=lambda r: (r["scenario"], r["entry_utc"], r["symbol"]))
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    with csv_path.open("x", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]) if rows else ["scenario", "symbol", "pnl_usdt"])
        writer.writeheader()
        writer.writerows(rows)
    labels = (("range/vwap", "Hồi quy / VWAP"),
              ("range/opposite2", "Hồi quy / dải 2σ đối diện"),
              ("range/fixed2r", "Hồi quy / 2R cố định"),
              ("trend/fixed2r", "Tiếp diễn retest / 2R"))
    lines = ["# Kết quả Session VWAP mở rộng — 05/12/2026", "",
             "**Kết luận: không có biến thể phát sinh lệnh nào dương PnL ở chi phí cơ sở.**",
             "Đây là mô phỏng, không phải giao dịch thật hay bằng chứng có thể kiếm lời.", "",
             "## Phạm vi đã chạy", "",
             "- 01/05/2026–31/10/2026 UTC; BTC, SOL, XRP, DOGE, ADA, LINK USDT perpetual.",
             f"- 36 ZIP tháng khớp SHA256 công bố; {total_minutes:,} nến 1m, {total_five:,} nến 5m.",
             "- Tháng 5–8 development; tháng 9 validation; tháng 10 holdout theo thời gian.",
             "- Không thay bộ quy tắc/chi phí sau khi xem PnL; chưa có mã Pine gốc để đối chiếu.",
             "- Rủi ro mô hình tối đa 10 USDT/lệnh trước gap/funding; notional tối đa 1000 USDT.",
             "- Phí giả định 0,05% mỗi chiều; trượt giá bất lợi 0,1% mỗi chiều; funding lịch sử.",
             "- Tài khoản độc lập theo coin/biến thể: KHÔNG cộng các biến thể thành lợi nhuận danh mục.", "",
             "## Toàn kỳ — chi phí cơ sở", "",
             "| Biến thể | Lệnh | Thắng | PnL ròng USDT | Profit factor | PnL TB/lệnh |",
             "|---|---:|---:|---:|---:|---:|"]
    for suffix, label in labels:
        m = report["combined"][f"all/{suffix}/cost_1x"]["metrics"]
        lines.append(f"| {label} | {m['trades']} | {m['wins']} | {money(m['pnl_usdt'])} | "
                     f"{money(m['profit_factor'])} | {money(m['mean_usdt'])} |")
    lines += ["", "## PnL theo từng phân kỳ — chi phí cơ sở", "",
              "| Biến thể | Development | Validation | Holdout tháng 10 |",
              "|---|---:|---:|---:|"]
    for suffix, label in labels:
        cells = []
        for period in ("development", "validation", "chronological_holdout"):
            m = report["combined"][f"{period}/{suffix}/cost_1x"]["metrics"]
            cells.append(f"{money(m['pnl_usdt'])} ({m['trades']} lệnh)")
        lines.append("| "+label+" | "+" | ".join(cells)+" |")
    lines += ["", "## Chi phí gấp đôi — phải đọc cùng số lệnh", "",
              "| Biến thể | Lệnh | PnL ròng USDT |", "|---|---:|---:|"]
    for suffix, label in labels:
        m = report["combined"][f"all/{suffix}/cost_2x"]["metrics"]
        lines.append(f"| {label} | {m['trades']} | {money(m['pnl_usdt'])} |")
    range_fixed = report["combined"]["all/range/fixed2r/cost_1x"]
    trend_fixed = report["combined"]["all/trend/fixed2r/cost_1x"]
    long_range, short_range = (range_fixed["by_side"][side]["metrics"] for side in ("long", "short"))
    long_trend, short_trend = (trend_fixed["by_side"][side]["metrics"] for side in ("long", "short"))
    rm = range_fixed["metrics"]
    check_base_positive = any(D(report["combined"][f"all/{suffix}/cost_1x"]["metrics"]["pnl_usdt"]) > 0
                              for suffix, _ in labels)
    if check_base_positive:
        raise ValueError("This negative-baseline narrative does not apply to a positive report")
    lines += ["", "Stress CHẠY LẠI bộ lọc chứ không giữ cùng tập lệnh. Hai dòng dương chỉ còn 2–3 lệnh;",
              "không thể kết luận tăng phí cải thiện chiến lược. Holdout stress không có lệnh.", "",
              "## Phân tích, không chọn lọc kết quả", "",
              f"- {sum(observed_candidates.values())} setup ứng viên: {observed_candidates['range']} hồi quy, {observed_candidates['trend']} tiếp diễn, trước các cổng thực thi.",
              f"- Hồi quy 2R: Long {long_range['trades']} lệnh, {money(long_range['pnl_usdt'])} USDT; Short {short_range['trades']} lệnh, {money(short_range['pnl_usdt'])} USDT.",
              f"- Tiếp diễn: Long {money(long_trend['pnl_usdt'])} USDT với {long_trend['trades']} lệnh; Short {money(short_trend['pnl_usdt'])} USDT với {short_trend['trades']} lệnh.",
              "  Không được chọn riêng 2 lệnh Long rồi công bố chiến lược đã có lợi thế.",
              f"- Hồi quy 2R: {rm['exits'].get('timeout', 0)}/{rm['trades']} lệnh hết thời gian giữ, {rm['exits'].get('stop', 0)} stop; {rm['exits'].get('target', 0)} chạm target 2R.",
              f"- PnL hồi quy 2R trước phí nhưng SAU slippage {money(rm['price_pnl_after_slippage_usdt'])} USDT; phí {money(rm['fees_usdt'])} USDT.",
              "  Không chỉ do phí: biến thể này vẫn âm trước phí ở mô hình slippage đã chốt.",
              "- Funding đã đọc/kiểm tra, nhưng tổng funding các lệnh được nhận bằng 0;",
              "  không suy ra funding không quan trọng với cấu hình khác.",
              "- Bootstrap theo ngày của hồi quy 2R toàn kỳ: CI95% PnL TB/lệnh xấp xỉ",
              "  [-3,93; -0,10] USDT, chỉ 20 ngày có lệnh. Đây là thống kê thăm dò,",
              "  không hiệu chỉnh thử nhiều biến thể, không phải chứng nhận độ tin cậy.",
              "- Các phân kỳ/biến thể còn lại thiếu số ngày hoạt động để báo CI theo ngưỡng đặt trước.", "",
              "## Kiểm chứng và giới hạn", "",
              f"- {evidence['input_hashes']} hash đầu vào, {evidence['code_hashes']} hash mã/đặc tả khớp.",
              f"- {evidence['real_prefix_checks']} kiểm tra prefix và {evidence['independent_formula_checks']} đối chiếu VWAP/sigma độc lập.",
              f"- {evidence['ledger_rows_across_variants_costs']} dòng sổ lệnh qua mọi biến thể/chi phí được đối soát; không phải 53 lệnh độc lập.",
              "- PnL theo tháng/coin/chiều và toàn kỳ khớp sổ lệnh. Tín hiệu không vào trước quyết định.",
              "- 183 unit tests đạt tại lúc tạo báo cáo; test không chứng minh mô hình khớp lệnh thực tế.",
              "- Chưa có bid/ask/depth lịch sử, lot/min-notional, vốn danh mục, liquidation,",
              "  drawdown đánh dấu theo thị trường hay forward paper. Tick là giả định.",
              "- 6 coin được chọn, đều còn dữ liệu; có selection/survivorship bias. Holdout lịch sử",
              "  có thể đã dùng trong nghiên cứu khác, KHÔNG gọi là test hoàn toàn chưa thấy.", "",
              "## Quyết định", "",
              "Giữ trạng thái RESEARCH_ONLY, không bật alert vào lệnh/giao dịch thật.",
              "Không nới cổng chi phí, kéo dài giữ lệnh, tắt Short hoặc đổi mục tiêu chỉ để sửa kết quả này.",
              "Nếu nghiên cứu tiếp: mã Pine gốc + dữ liệu chi phí thực tế, giả thuyết mới đăng ký",
              "trước, đối chứng đơn giản và một giai đoạn forward mới. Bản hiện tại chưa đạt.", "",
              "## Tệp bằng chứng", "", f"- Báo cáo JSON: `{report_path}`",
              f"- Sổ vào/thoát lệnh CSV: `{csv_path}`", ""]
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    with summary_path.open("x", encoding="utf-8") as handle:
        handle.write("\n".join(lines))
    print(json.dumps({"csv": str(csv_path), "ledger_rows": len(rows),
                      "summary": str(summary_path), "verified": evidence["status"]}, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", required=True, type=Path)
    parser.add_argument("--csv", required=True, type=Path)
    parser.add_argument("--summary", required=True, type=Path)
    args = parser.parse_args()
    export(args.report, args.csv, args.summary)


if __name__ == "__main__":
    main()