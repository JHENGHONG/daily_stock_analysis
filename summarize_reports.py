import glob
import json
import os
import urllib.request
from datetime import datetime, timedelta, timezone
import yfinance as yf

# 每檔股票的專屬色條（十六進位 RGB，可依喜好自行更換）
STOCK_COLORS = {
    "0050.TW": 0x1E88E5,  # 藍
    "2330.TW": 0xE53935,  # 紅
    "2454.TW": 0xFB8C00,  # 橘
    "2317.TW": 0x8E24AA,  # 紫
    "SOXQ":    0x00ACC1,  # 青
    "QQQ":     0x43A047,  # 綠
    "NVDA":    0x76B900,  # 輝達綠
    "TSM":     0xD81B60,  # 桃紅
}

def get_fx_snapshot() -> str:
    pairs = {
        "USD/TWD": "TWD=X",
        "USD/JPY": "JPY=X",
        "JPY/TWD": "JPYTWD=X",
    }
    lines = ["💱 **匯率快照**"]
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

def summarize_with_gemini(raw_text: str) -> dict:
    api_key = os.environ["GEMINI_API_KEY"]
    model = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")

    prompt = f"""你是台美股盤前摘要助手。請將以下報告整理成 JSON 格式，不要加任何多餘說明或 markdown 標記：
{{
  "stocks": [
    {{
      "code": "股票代碼（例如 2330.TW 或 NVDA）",
      "name": "簡短中文名稱",
      "trend": "偏多/中性/偏空（評分）",
      "advice": "一句話核心操作結論",
      "levels": "支撐 XX / 壓力 XX（無明確數值則寫暫無）"
    }}
  ],
  "risks": [
    "今日最該留意的風險或事件（3～5 條）"
  ]
}}
要求：一律使用台灣慣用繁體中文（停損、均線、本益比、報酬率），不要出現簡體字。

{raw_text}"""

    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json"},
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        result = json.loads(resp.read().decode("utf-8"))

    raw_json = result["candidates"][0]["content"]["parts"][0]["text"].strip()
    return json.loads(raw_json)

def send_discord_embeds(fx_text: str, data: dict):
    webhook_url = os.environ["DISCORD_WEBHOOK_URL"]
    tw_now = datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M")

    embeds = []
    # 每檔股票一張專屬顏色卡片（Discord 單則最多 10 張 Embed，8 檔＋1 張風險剛剛好）
    for s in data.get("stocks", [])[:8]:
        code = s.get("code", "").strip()
        color = STOCK_COLORS.get(code, 0x607D8B)
        embeds.append({
            "title": f"{code} {s.get('name', '')}".strip(),
            "color": color,
            "description": (
                f"**趨勢：** {s.get('trend', '暫無')}\n"
                f"**建議：** {s.get('advice', '暫無')}\n"
                f"**點位：** {s.get('levels', '暫無')}"
            ),
        })

    # 最後一張放今日關鍵留意（黃色警示色條）
    risks = data.get("risks", [])
    if risks:
        embeds.append({
            "title": "⚠️ 今日關鍵留意",
            "color": 0xFBC02D,
            "description": "\n".join(f"• {r}" for r in risks),
        })

    payload = {
        "content": f"📊 **台美股每日精簡摘要（{tw_now}）**\n{fx_text}",
        "embeds": embeds,
    }
    req = urllib.request.Request(
        webhook_url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "User-Agent": "daily-stock-analysis-bot",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        print("Discord Embed 推送狀態:", resp.status)

if __name__ == "__main__":
    fx = get_fx_snapshot()
    raw = load_latest_reports("reports")
    summary_data = summarize_with_gemini(raw)
    if os.environ.get("DISCORD_WEBHOOK_URL"):
        send_discord_embeds(fx, summary_data)
