import glob
import json
import os
import urllib.request
from datetime import datetime, timedelta, timezone
import yfinance as yf

def get_fx_snapshot() -> str:
    pairs = {
        "USD/TWD": "TWD=X",
        "USD/JPY": "JPY=X",
        "JPY/TWD": "JPYTWD=X",
    }
    lines = ["💱 匯率快照"]
    for label, ticker in pairs.items():
        try:
            hist = yf.Ticker(ticker).history(period="5d")
            if len(hist) >= 2:
                last, prev = hist["Close"].iloc[-1], hist["Close"].iloc[-2]
                pct = (last - prev) / prev * 100
                lines.append(f"• {label}：{last:.3f}（{pct:+.2f}%）")
            elif len(hist) == 1:
                lines.append(f"• {label}：{hist['Close'].iloc[-1]:.3f}")
        except Exception:
            lines.append(f"• {label}：暫無資料")
    return "\n".join(lines)

def load_latest_reports(report_dir: str = "reports", max_chars: int = 25000) -> str:
    files = glob.glob(os.path.join(report_dir, "**", "*.md"), recursive=True)
    if not files:
        raise FileNotFoundError(f"在 {report_dir}/ 找不到任何 .md 報告檔案")
    files.sort(key=os.path.getmtime, reverse=True)
    newest_mtime = os.path.getmtime(files[0])
    recent = [f for f in files if newest_mtime - os.path.getmtime(f) < 3600]

    chunks, total = [], 0
    for path in recent:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            text = f.read().strip()
        if not text:
            continue
        block = f"\n\n--- {os.path.basename(path)} ---\n{text}"
        if total + len(block) > max_chars:
            break
        chunks.append(block)
        total += len(block)
    return "".join(chunks)

def summarize_with_gemini(raw_text: str) -> str:
    api_key = os.environ["GEMINI_API_KEY"]
    model = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
    tw_now = datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M")

    prompt = f"""你是台美股盤前摘要助手。請將以下報告整理成適合 Discord 閱讀的「每日台美股精簡總覽」：
1. 一律使用台灣慣用繁體中文（停損、均線、本益比、報酬率），不要出現簡體字。
2. 先列出精簡 Markdown 表格，欄位為：代碼 | 趨勢/評分 | 核心建議 | 支撐/壓力。
3. 表格下方條列 3～5 個今日最該留意的風險或關鍵事件。
4. 總字數控制在 1,500 字以內。

{raw_text}"""

    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
    req = urllib.request.Request(
        url,
        data=json.dumps({"contents": [{"parts": [{"text": prompt}]}]}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        result = json.loads(resp.read().decode("utf-8"))
    text = result["candidates"][0]["content"]["parts"][0]["text"].strip()
    return f"📊 台美股每日精簡摘要（{tw_now}）\n\n{text}"

def send_discord(msg: str):
    webhook_url = os.environ["DISCORD_WEBHOOK_URL"]
    # Discord 單則上限 2000 字元，每 1900 字自動分段送出
    for i in range(0, len(msg), 1900):
        chunk = msg[i : i + 1900]
        req = urllib.request.Request(
            webhook_url,
            data=json.dumps({"content": chunk}).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "User-Agent": "daily-stock-analysis-bot",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            print("Discord 推送狀態:", resp.status)

if __name__ == "__main__":
    fx = get_fx_snapshot()
    raw = load_latest_reports("reports")
    summary = f"{fx}\n\n{summarize_with_gemini(raw)}"
    print(summary)
    if os.environ.get("DISCORD_WEBHOOK_URL"):
        send_discord(summary)
