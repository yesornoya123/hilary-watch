"""
ヒラリー・ハーン来日公演（2027/6/29 東京芸術劇場）e+ 販売状況のチェック（GitHub Actions 用）

GitHub Actions から定期的に 1 回ずつ実行される。
  1. e+ の公演ページを開いて販売状況（受付中 / 予定枚数終了 など）を読む
  2. state.json に保存してある前回の状況と比べる
  3. 変わっていたら ntfy でスマホに通知する（「受付中」なら最優先）
  4. その日最初の実行なら「今日も監視中」の控えめな通知を送る
  5. 3 回続けてページを読めなかったら、その旨を通知する
  6. 今回の状況を state.json に書き戻す（ワークフローがコミットする）

ntfy のトピック名は GitHub の Secrets（NTFY_TOPIC）から受け取る。
"""

import datetime
import json
import os
import re
import urllib.request
from zoneinfo import ZoneInfo

from playwright.sync_api import sync_playwright


EPLUS_PAGE_URL = "https://eplus.jp/sf/detail/0997360003-P0030024P021002?P1=0175"
NTFY_PUBLISH_URL = "https://ntfy.sh/"
STATE_FILE_PATH = "state.json"
CONSECUTIVE_FAILURE_LIMIT = 3
SALE_STATUS_WORDS = ["受付中", "予定枚数終了", "受付終了", "受付前"]
JAPAN_TIME = ZoneInfo("Asia/Tokyo")


def send_notification_to_phone(title, message, priority=3, tags=None):
    """ntfy にメッセージを送る。priority は 1（最小）〜 5（最大）"""
    notification = {
        "topic": os.environ["NTFY_TOPIC"],
        "title": title,
        "message": message,
        "priority": priority,
        "tags": tags or [],
        "click": EPLUS_PAGE_URL,   # 通知をタップすると e+ のページが開く
    }
    request = urllib.request.Request(
        NTFY_PUBLISH_URL,
        data=json.dumps(notification).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    urllib.request.urlopen(request, timeout=30)


def read_sale_status_words_from_eplus_page():
    """
    e+ のページを開き、受付ごとの販売状況を「状況（受付期間）」の形で並べて返す。
    例: ["予定枚数終了（2026/12/20(日)10:00～2027/6/25(金)18:00）"]

    ページ上部には絞り込み用の「受付前 / 受付中 / 予定枚数終了 / 受付終了」という
    メニューがあるので、そこは拾わず、「受付期間:」から「詳細を表示する」までの
    ブロックの中だけを見る。
    """
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page(locale="ja-JP")
        response = page.goto(EPLUS_PAGE_URL, wait_until="domcontentloaded", timeout=60_000)
        page.wait_for_timeout(5_000)   # 販売状況が JavaScript で描画されるのを待つ
        page_text = page.inner_text("body")
        browser.close()

    print(f"HTTP ステータス: {response.status if response else '不明'}")

    if "ヒラリー" not in page_text:
        raise ValueError("ページにヒラリー・ハーンの公演情報が見つからない（アクセス拒否かページ構成の変更）")

    sale_status_words = []
    status_pattern = "|".join(SALE_STATUS_WORDS)
    for sale_block in re.finditer(r"受付期間:(.*?)詳細を表示する", page_text, flags=re.DOTALL):
        sale_block_text = sale_block.group(1)
        sale_period = sale_block_text.strip().splitlines()[0].strip()
        status_found = re.search(status_pattern, sale_block_text)
        status_word = status_found.group(0) if status_found else "状況不明"
        sale_status_words.append(f"{status_word}（{sale_period}）")

    if not sale_status_words:
        raise ValueError("受付期間のブロックが見つからない（ページ構成が変わった可能性）")
    return sale_status_words


def main():
    with open(STATE_FILE_PATH, encoding="utf-8") as state_file:
        state = json.load(state_file)

    previous_sale_status_words = state.get("sale_status_words")
    consecutive_failure_count = state.get("consecutive_failure_count", 0)
    today_in_japan = datetime.datetime.now(JAPAN_TIME).date().isoformat()

    try:
        sale_status_words = read_sale_status_words_from_eplus_page()
        print(f"販売状況: {sale_status_words}")

        if consecutive_failure_count >= CONSECUTIVE_FAILURE_LIMIT:
            send_notification_to_phone(
                "🎻 ヒラリー監視: 復旧しました",
                f"e+ のページをまた読めるようになりました。現在: {' / '.join(sale_status_words)}",
                priority=2,
            )
        state["consecutive_failure_count"] = 0

        # 状況が変わったら通知する
        if previous_sale_status_words is not None and sale_status_words != previous_sale_status_words:
            if any(status.startswith("受付中") for status in sale_status_words):
                send_notification_to_phone(
                    "🎻🔥 ヒラリー・ハーン e+ で受付再開！",
                    f"6/29 東京芸術劇場（メンデルスゾーン）。"
                    f"表示: {' / '.join(previous_sale_status_words)} → {' / '.join(sale_status_words)}\n"
                    f"タップして e+ を開いてください。",
                    priority=5,
                    tags=["rotating_light"],
                )
            else:
                send_notification_to_phone(
                    "🎻 ヒラリー: e+ の表示が変わりました",
                    f"{' / '.join(previous_sale_status_words)} → {' / '.join(sale_status_words)}",
                    priority=4,
                )

        # その日最初の実行なら、動いていることを知らせる
        if state.get("last_morning_report_date") != today_in_japan:
            send_notification_to_phone(
                "🎻 ヒラリー監視: 今日も監視中",
                f"現在の e+ の表示: {' / '.join(sale_status_words)}",
                priority=1,
            )
            state["last_morning_report_date"] = today_in_japan

        state["sale_status_words"] = sale_status_words

    except Exception as error:
        consecutive_failure_count += 1
        state["consecutive_failure_count"] = consecutive_failure_count
        print(f"取得失敗（{consecutive_failure_count} 回連続）: {error}")
        if consecutive_failure_count == CONSECUTIVE_FAILURE_LIMIT:
            send_notification_to_phone(
                "🎻 ヒラリー監視: e+ を読めません",
                f"{CONSECUTIVE_FAILURE_LIMIT} 回続けて失敗しました。"
                f"アクセス制限かページ構成の変更かもしれません。\n最後のエラー: {error}",
                priority=4,
            )

    with open(STATE_FILE_PATH, "w", encoding="utf-8") as state_file:
        json.dump(state, state_file, ensure_ascii=False, indent=2)
        state_file.write("\n")


if __name__ == "__main__":
    main()
