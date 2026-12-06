// shitposts98 승인 버튼 Worker
//
// Slack [승인][반려] 버튼 콜백만 받는다. 렌더·게시는 GitHub Actions가 하므로
// 이 Worker는 Instagram을 부르지 않는다.
// 1) Slack 서명을 검증하고 바로 200을 돌려준다(Slack은 3초 안에 응답을 요구한다).
// 2) 메시지에서 버튼을 바로 없애 "처리 중"으로 바꾼다. 버튼은 되살리지 않는다.
// 3) 레포의 review.yml을 workflow_dispatch(item, decision, user)로 실행한다.
//    review.yml은 같은 밈을 두 번 처리하지 않으므로(이미 처리됐으면 아무것도 안 함) 연타해도 안전하다.
// 그 뒤 승인/반려 반영, 게시, 메시지 최종 상태(게시 완료 링크 등)는 Actions가 한다.

export interface Env {
  SLACK_SIGNING_SECRET: string;
  SLACK_BOT_TOKEN: string;
  /** fine-grained PAT: 이 레포만, Actions read/write. */
  GITHUB_TOKEN: string;
  GITHUB_REPO: string;
}

type Block = Record<string, unknown> & { type: string; block_id?: string };

interface SlackAction {
  type: string;
  user: { id: string };
  channel: { id: string };
  message: { ts: string; blocks: Block[] };
  actions: { action_id: string; value: string }[];
}

// 버튼 value = queue/review/ 파일 이름(확장자 제외). 예: 20261206104225219784-00-2eee3d
export const ITEM_PATTERN = /^\d{20}-\d{2}-[0-9a-f]{6}$/;
const REVIEW_BLOCK_ID = "sp98_review";
const STATUS_BLOCK_ID = "sp98_status";
const MAX_SKEW_SECONDS = 60 * 5;

export default {
  async fetch(request: Request, env: Env, ctx: ExecutionContext): Promise<Response> {
    if (request.method !== "POST") return new Response("shitposts98 worker", { status: 200 });
    const body = await request.text();
    const valid = await verifySlackSignature(
      env.SLACK_SIGNING_SECRET,
      request.headers.get("X-Slack-Request-Timestamp"),
      body,
      request.headers.get("X-Slack-Signature"),
    );
    if (!valid) return new Response("invalid signature", { status: 401 });

    const raw = new URLSearchParams(body).get("payload");
    if (!raw) return new Response("", { status: 200 });
    const payload = JSON.parse(raw) as SlackAction;
    const action = payload.actions?.[0];
    if (payload.type === "block_actions" && action) {
      ctx.waitUntil(handleAction(env, action.action_id, action.value, payload));
    }
    return new Response("", { status: 200 });
  },
};

export async function handleAction(env: Env, actionId: string, item: string, payload: SlackAction): Promise<void> {
  const decision = actionId === "sp98_approve" ? "approve" : actionId === "sp98_reject" ? "reject" : null;
  if (!decision || !ITEM_PATTERN.test(item)) return;
  // 이미 처리 중인 메시지(버튼이 없어진 메시지)에서 온 늦은 클릭은 무시한다.
  if (!(payload.message.blocks ?? []).some((b) => b.block_id === REVIEW_BLOCK_ID)) return;

  const user = payload.user.id;
  const base = baseBlocks(payload.message.blocks ?? []);
  const update = (status: string) =>
    updateMessage(env.SLACK_BOT_TOKEN, payload.channel.id, payload.message.ts, status, [
      ...base,
      { type: "context", block_id: STATUS_BLOCK_ID, elements: [{ type: "mrkdwn", text: status }] },
    ]);

  await update(decision === "approve" ? `⏳ 승인 처리 중… · <@${user}>` : `⏳ 반려 처리 중… · <@${user}>`);

  let error = "";
  if (!env.GITHUB_TOKEN) {
    error = "Worker에 GITHUB_TOKEN 시크릿이 없어요";
  } else {
    const res = await fetch(`https://api.github.com/repos/${env.GITHUB_REPO}/actions/workflows/review.yml/dispatches`, {
      method: "POST",
      headers: {
        Authorization: `Bearer ${env.GITHUB_TOKEN}`,
        Accept: "application/vnd.github+json",
        "User-Agent": "shitposts98-worker",
        "Content-Type": "application/json",
      },
      body: JSON.stringify({ ref: "main", inputs: { item, decision, user } }),
    });
    console.log("dispatch", item, decision, res.status);
    if (res.status !== 204) error = `GitHub ${res.status}`;
  }
  if (error) {
    await update(
      `⚠️ 처리하지 못했어요 (${error}). GitHub Actions → review → Run workflow에서 item=${item}, decision=${decision}로 실행해 주세요.`,
    );
  }
}

/** 버튼·상태 블록을 빼고, 이미지 블록은 chat.update가 받는 필드만 남긴다. */
export function baseBlocks(blocks: Block[]): Block[] {
  return blocks
    .filter((b) => b.block_id !== REVIEW_BLOCK_ID && b.block_id !== STATUS_BLOCK_ID)
    .map((b) => {
      if (b.type !== "image") return b;
      const { type, block_id, image_url, alt_text } = b;
      return { type, block_id, image_url, alt_text } as Block;
    });
}

async function updateMessage(token: string, channel: string, ts: string, text: string, blocks: Block[]): Promise<void> {
  const response = await fetch("https://slack.com/api/chat.update", {
    method: "POST",
    headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json; charset=utf-8" },
    body: JSON.stringify({ channel, ts, text, blocks }),
  });
  const result = (await response.json()) as { ok: boolean; error?: string };
  if (!result.ok) console.error("chat.update failed", result.error);
}

/** https://api.slack.com/authentication/verifying-requests-from-slack */
export async function verifySlackSignature(
  secret: string,
  timestamp: string | null,
  body: string,
  signature: string | null,
  nowSeconds = Date.now() / 1000,
): Promise<boolean> {
  if (!timestamp || !signature) return false;
  if (Math.abs(nowSeconds - Number(timestamp)) > MAX_SKEW_SECONDS) return false;
  const key = await crypto.subtle.importKey("raw", new TextEncoder().encode(secret), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  const mac = await crypto.subtle.sign("HMAC", key, new TextEncoder().encode(`v0:${timestamp}:${body}`));
  const expected = "v0=" + [...new Uint8Array(mac)].map((b) => b.toString(16).padStart(2, "0")).join("");
  if (expected.length !== signature.length) return false;
  let diff = 0;
  for (let i = 0; i < expected.length; i++) diff |= expected.charCodeAt(i) ^ signature.charCodeAt(i);
  return diff === 0;
}
