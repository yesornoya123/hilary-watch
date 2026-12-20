# hilary-watch

ヒラリー・ハーン来日公演（2027/6/29 東京芸術劇場）の e+ 販売状況を GitHub Actions で監視し、
表示が変わったら ntfy でスマホに通知する。

- 実行: 日本時間 7:07〜23:37、30 分ごと（`.github/workflows/watch.yml`）
- 本体: `check_eplus_status.py`
- 前回の状態: `state.json`（ワークフローが自動でコミットする）
- ntfy のトピック名: リポジトリの Secrets `NTFY_TOPIC`
