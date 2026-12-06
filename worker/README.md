# shitposts98 승인 버튼 Worker

Slack 밈 검토 메시지의 **[승인] [반려]** 버튼만 받는 작은 Worker예요. 누르면 버튼을 바로 없애고 이 레포의 `review` workflow를 실행해요. 렌더·게시·메시지 최종 상태는 GitHub Actions가 해요(`scripts/slack_review.py`). Instagram은 부르지 않고, KV도 없어요.

## 처음 한 번 (Cloudflare 대시보드)

1. Workers & Pages → Create → **Import a repository** → `plt8172/shitposts98`
   - Project name `shitposts98`, Root directory `/worker`, Deploy command `npx wrangler deploy`
2. 배포가 끝나면 주소가 `https://shitposts98.plutofeed.workers.dev`가 돼요.
3. Settings → Variables and secrets에 Secret 3개:

| 이름 | 값 |
| --- | --- |
| `SLACK_SIGNING_SECRET` | Slack 앱 → Basic Information → Signing Secret |
| `SLACK_BOT_TOKEN` | Slack 앱 → OAuth & Permissions → Bot User OAuth Token (xoxb-…) |
| `GITHUB_TOKEN` | GitHub fine-grained token: Repository access `plt8172/shitposts98`만, Permissions → Actions: Read and write |

이후에는 `main`에 push하면 자동으로 다시 배포돼요. Secret은 배포해도 유지돼요. 로그는 Observability 탭에서 봐요.
