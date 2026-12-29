#!/bin/bash
# 重跑因為沒分到機器而失敗的 WebRTC Release，直到分到機器或用完次數。
# 需要環境變數：GH_TOKEN、GITHUB_REPOSITORY、RUN_ID
set -euo pipefail

MAX_RETRIES=${MAX_RETRIES:-5}
RETRY_WAIT=${RETRY_WAIT:-1800}
POLL_WAIT=${POLL_WAIT:-60}
MAX_POLLS=${MAX_POLLS:-30}
RUN_API="repos/$GITHUB_REPOSITORY/actions/runs/$RUN_ID"

# 最近一次執行有 job 沒分到機器時回傳 0
notAcquired() {
    local jobs job messages
    jobs=$(gh api "$RUN_API/jobs" --jq '.jobs[] | select(.conclusion != "success" and .conclusion != "skipped") | .id') || exit 1
    for job in $jobs; do
        messages=$(gh api "repos/$GITHUB_REPOSITORY/check-runs/$job/annotations" --jq '.[].message') || exit 1
        if [[ "$messages" == *"was not acquired by Runner"* ]]; then
            return 0
        fi
    done
    return 1
}

if ! notAcquired; then
    echo "ℹ️ 不是沒分到機器造成的失敗，不重跑"
    exit 0
fi

for ((i = 1; i <= MAX_RETRIES; i++)); do
    echo "➡️ 沒分到機器，${RETRY_WAIT} 秒後重跑（$i/$MAX_RETRIES）"
    sleep "$RETRY_WAIT"
    previous=$(gh api "$RUN_API" --jq '.run_attempt')
    gh api -X POST "$RUN_API/rerun" > /dev/null

    for ((p = 1; p <= MAX_POLLS; p++)); do
        sleep "$POLL_WAIT"
        # 查詢偶爾失敗就等下一輪
        state=$(gh api "$RUN_API" --jq '"\(.run_attempt) \(.status) \(.conclusion)"') || continue
        read -r attempt status conclusion <<< "$state"
        if ((attempt <= previous)); then
            status=""
            continue
        fi
        runner=$(gh api "$RUN_API/jobs" --jq '.jobs[] | select(.name == "Build-Script") | .runner_name // ""') || continue
        if [[ -n "$runner" ]]; then
            echo "✅ 已分到 macOS 機器，開始 build"
            exit 0
        fi
        if [[ "$status" == "completed" ]]; then
            break
        fi
    done

    if [[ "${status:-}" != "completed" ]]; then
        echo "❌ 重跑後一直沒有結果，停止重試"
        exit 1
    fi
    if [[ "$conclusion" == "success" ]]; then
        echo "✅ 重跑成功"
        exit 0
    fi
    if ! notAcquired; then
        echo "❌ 重跑後因為其他原因失敗，停止重試"
        exit 1
    fi
done

echo "❌ 重跑 $MAX_RETRIES 次都沒分到機器，等下次排程"
exit 1
