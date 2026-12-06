import { afterEach, describe, expect, it, vi } from "vitest";
import worker, { Env, handleAction, verifySlackSignature } from "../src/index";

const ITEM = "20261206104225219784-00-2eee3d";
const SECRET = "test-secret";
const env: Env = { SLACK_SIGNING_SECRET: SECRET, SLACK_BOT_TOKEN: "x", GITHUB_TOKEN: "g", GITHUB_REPO: "plt8172/shitposts98" };

const payload = (blocks = [
  { type: "image", block_id: "img", image_url: "https://raw.example/x.jpg", alt_text: "a", image_width: 1 },
  { type: "actions", block_id: "sp98_review", elements: [] },
]) => ({ type: "block_actions", user: { id: "U1" }, channel: { id: "C9" }, message: { ts: "1.2", blocks }, actions: [] });

function mock(status = 204) {
  const calls: { url: string; body: string }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    calls.push({ url: String(url), body: String(init?.body ?? "") });
    if (String(url).includes("api.github.com")) return new Response(null, { status });
    return new Response(JSON.stringify({ ok: true }), { status: 200 });
  }));
  return calls;
}

async function sign(body: string, ts: string) {
  const key = await crypto.subtle.importKey("raw", new TextEncoder().encode(SECRET), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  const mac = await crypto.subtle.sign("HMAC", key, new TextEncoder().encode(`v0:${ts}:${body}`));
  return "v0=" + [...new Uint8Array(mac)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

afterEach(() => vi.unstubAllGlobals());

describe("shitposts98 worker", () => {
  it("removes the buttons and dispatches review.yml", async () => {
    const calls = mock();
    await handleAction(env, "sp98_approve", ITEM, payload());
    const gh = calls.filter((c) => c.url.includes("api.github.com"));
    expect(gh).toHaveLength(1);
    expect(gh[0].url).toBe("https://api.github.com/repos/plt8172/shitposts98/actions/workflows/review.yml/dispatches");
    expect(JSON.parse(gh[0].body)).toEqual({ ref: "main", inputs: { item: ITEM, decision: "approve", user: "U1" } });
    const update = JSON.parse(calls.find((c) => c.url.includes("chat.update"))!.body);
    expect(update.blocks.some((b: { type: string }) => b.type === "actions")).toBe(false);
    expect(update.blocks[0]).toEqual({ type: "image", block_id: "img", image_url: "https://raw.example/x.jpg", alt_text: "a" });
  });

  it("ignores bad values, unknown actions and clicks on an already-handled message", async () => {
    const calls = mock();
    await handleAction(env, "sp98_approve", "../../etc", payload());
    await handleAction(env, "delete", ITEM, payload());
    await handleAction(env, "sp98_reject", ITEM, payload([{ type: "context", block_id: "sp98_status", elements: [] }]));
    expect(calls).toHaveLength(0);
  });

  it("says so in Slack when GitHub refuses", async () => {
    const calls = mock(404);
    await handleAction(env, "sp98_reject", ITEM, payload());
    expect(calls.at(-1)!.body).toContain("처리하지 못했어요");
  });

  it("rejects unsigned requests", async () => {
    mock();
    const res = await worker.fetch(new Request("https://w/", { method: "POST", body: "payload=%7B%7D" }), env, { waitUntil() {} } as unknown as ExecutionContext);
    expect(res.status).toBe(401);
    const ts = String(Math.floor(Date.now() / 1000));
    expect(await verifySlackSignature(SECRET, ts, "a=b", await sign("a=b", ts))).toBe(true);
    expect(await verifySlackSignature(SECRET, String(Number(ts) - 600), "a=b", await sign("a=b", String(Number(ts) - 600)))).toBe(false);
  });
});
