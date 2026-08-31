import assert from "node:assert/strict";
import { afterEach, beforeEach, test, vi } from "vitest";

import { ApiError, api } from "./api";

const originalFetch = globalThis.fetch;
const originalOperatorFlag = process.env.NEXT_PUBLIC_REQUIRE_OPERATOR_TOKEN;

beforeEach(() => {
  process.env.NEXT_PUBLIC_REQUIRE_OPERATOR_TOKEN = "true";
  window.sessionStorage.clear();
});

afterEach(() => {
  globalThis.fetch = originalFetch;
  if (originalOperatorFlag === undefined) delete process.env.NEXT_PUBLIC_REQUIRE_OPERATOR_TOKEN;
  else process.env.NEXT_PUBLIC_REQUIRE_OPERATOR_TOKEN = originalOperatorFlag;
  vi.restoreAllMocks();
});

test("a public mutation asks once for an operator token and reuses it for the browser session", async () => {
  const prompt = vi.spyOn(window, "prompt").mockReturnValue("judge-demo-token");
  const seenHeaders: Headers[] = [];
  globalThis.fetch = async (_input, init) => {
    seenHeaders.push(new Headers(init?.headers));
    return new Response(JSON.stringify({ goal_id: "goal-1", status: "paused" }), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    });
  };

  await api.pauseGoal("goal-1");
  await api.resumeGoal("goal-1");

  assert.equal(prompt.mock.calls.length, 1);
  assert.equal(seenHeaders.length, 2);
  assert.equal(seenHeaders[0].get("X-Margvia-Operator"), "judge-demo-token");
  assert.equal(seenHeaders[1].get("X-Margvia-Operator"), "judge-demo-token");
  assert.equal(window.localStorage.getItem("margvia.operator-token"), null);
});

test("read requests never ask for or send the operator token", async () => {
  const prompt = vi.spyOn(window, "prompt").mockReturnValue("must-not-be-used");
  let seenHeaders = new Headers();
  globalThis.fetch = async (_input, init) => {
    seenHeaders = new Headers(init?.headers);
    return new Response(JSON.stringify({ status: "ok", service: "commerce", mode: "gcp" }), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    });
  };

  await api.health();

  assert.equal(prompt.mock.calls.length, 0);
  assert.equal(seenHeaders.has("X-Margvia-Operator"), false);
});

test("cancelling the operator prompt blocks the mutation before it reaches the API", async () => {
  vi.spyOn(window, "prompt").mockReturnValue(null);
  let fetched = false;
  globalThis.fetch = async () => {
    fetched = true;
    return new Response("{}", { status: 200 });
  };

  await assert.rejects(
    () => api.pauseGoal("goal-1"),
    (error: unknown) => error instanceof ApiError && error.status === 401,
  );
  assert.equal(fetched, false);
});

test("an invalid saved operator token is cleared so the next action can ask again", async () => {
  window.sessionStorage.setItem("margvia.operator-token", "wrong-token");
  vi.spyOn(window, "prompt").mockReturnValue("unused-on-first-attempt");
  globalThis.fetch = async () =>
    new Response(JSON.stringify({ detail: "invalid or missing operator token" }), {
      status: 401,
      headers: { "Content-Type": "application/json" },
    });

  await assert.rejects(
    () => api.pauseGoal("goal-1"),
    (error: unknown) => error instanceof ApiError && error.status === 401,
  );

  assert.equal(window.sessionStorage.getItem("margvia.operator-token"), null);
});
