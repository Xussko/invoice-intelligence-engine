import assert from "node:assert/strict";
import test from "node:test";

const storage = new Map();
globalThis.sessionStorage = {
  getItem: (key) => storage.get(key),
  setItem: (key, value) => storage.set(key, value),
  removeItem: (key) => storage.delete(key),
};
let target;
globalThis.location = {
  origin: "https://demo.example",
  assign: (url) => {
    target = new URL(url);
  },
  pathname: "/",
  search: "",
};
globalThis.history = {
  replaceState: () => {
    location.search = "";
  },
};
process.env.NEXT_PUBLIC_COGNITO_ORIGIN = "https://identity.example";
process.env.NEXT_PUBLIC_COGNITO_CLIENT = "public-test";
process.env.NEXT_PUBLIC_API = "https://api.example";
const auth = await import("../app/auth.ts");
test("PKCE binds the code to this tab, rejects changed state and clears access", async () => {
  let calls = 0;
  globalThis.fetch = async (url, options) => {
    calls++;
    assert.equal(url, "https://identity.example/oauth2/token");
    assert.equal(options.body.get("grant_type"), "authorization_code");
    assert.equal(options.body.has("client_secret"), false);
    const verifier = options.body.get("code_verifier");
    const hashed = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(verifier));
    assert.equal(Buffer.from(hashed).toString("base64url"), target.searchParams.get("code_challenge"));
    return Response.json({ access_token: "test-session", expires_in: 300 });
  };
  await auth.signIn();
  assert.equal(target.searchParams.get("code_challenge_method"), "S256");
  location.search = "?code=example&state=incorrect";
  await assert.rejects(auth.session(), /state mismatch/);
  assert.equal(calls, 0);
  await auth.signIn();
  location.search = "?code=example&state=" + target.searchParams.get("state");
  assert.equal(await auth.session(), true);
  assert.equal(calls, 1);
  assert.equal(auth.access(), "test-session");
  auth.signOut();
  assert.equal(auth.access(), "");
  assert.equal(target.pathname, "/logout");
});

test("Expired and malformed tab sessions are discarded before API requests", async () => {
  const key = "ledgerleaf.session";
  for (const value of [
    "{",
    JSON.stringify({ token: "example" }),
    JSON.stringify({ token: "example", until: Date.now() - 1000 }),
    JSON.stringify({ token: 12, until: Date.now() + 300000 }),
  ]) {
    storage.set(key, value);
    assert.equal(auth.access(), "");
    assert.equal(storage.has(key), false);
  }
  location.search = "?code=example";
  storage.set("ledgerleaf.oauth", "{");
  await assert.rejects(auth.session(), /state mismatch/);
  assert.equal(location.search, "");
  assert.equal(storage.has("ledgerleaf.oauth"), false);
});
