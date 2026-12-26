// Only the explicit cloud build contacts an identity provider. No browser client secret.
const domain = process.env.NEXT_PUBLIC_COGNITO_ORIGIN || "";
const client = process.env.NEXT_PUBLIC_COGNITO_CLIENT || "";
export const cloud = Boolean(domain || client);
const storageKey = "ledgerleaf.oauth";
const tokenKey = "ledgerleaf.session";
function encoded(bytes: Uint8Array) {
  return btoa(String.fromCharCode(...bytes))
    .replaceAll("+", "-")
    .replaceAll("/", "_")
    .replace(/=+$/, "");
}
function setup() {
  if (
    !domain.startsWith("https://") ||
    new URL(domain).origin !== domain ||
    !client ||
    !process.env.NEXT_PUBLIC_API?.startsWith("https://")
  )
    throw new Error("Invalid cloud configuration");
  return { client_id: client, redirect_uri: location.origin + "/" };
}
export async function signIn() {
  const config = setup();
  const verifier = encoded(crypto.getRandomValues(new Uint8Array(48)));
  const state = crypto.randomUUID();
  const challenge = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(verifier));
  sessionStorage.setItem(storageKey, JSON.stringify({ state, verifier }));
  const params = new URLSearchParams({
    ...config,
    state,
    code_challenge: encoded(new Uint8Array(challenge)),
    code_challenge_method: "S256",
    response_type: "code",
    scope: "openid",
  });
  location.assign(domain + "/oauth2/authorize?" + params);
}
export function signOut() {
  sessionStorage.removeItem(tokenKey);
  sessionStorage.removeItem(storageKey);
  const { client_id, redirect_uri } = setup();
  location.assign(domain + "/logout?" + new URLSearchParams({ client_id, logout_uri: redirect_uri }));
}
export function access() {
  if (!cloud) return "";
  const record = JSON.parse(sessionStorage.getItem(tokenKey) || "null");
  if (!record || record.until < Date.now() + 10000) return "";
  return record.token as string;
}
let exchange: Promise<boolean> | undefined;
export async function session(): Promise<boolean> {
  if (!cloud) return true;
  if (exchange) return exchange;
  const params = new URLSearchParams(location.search);
  const code = params.get("code");
  if (!code) return !!access();
  const saved = JSON.parse(sessionStorage.getItem(storageKey) || "null");
  history.replaceState(null, "", location.pathname);
  sessionStorage.removeItem(storageKey);
  if (!saved || params.get("state") !== saved.state)
    throw new Error("Sign-in state mismatch. Start again.");
  exchange = (async () => {
    const body = new URLSearchParams({
      ...setup(),
      code,
      code_verifier: saved.verifier,
      grant_type: "authorization_code",
    });
    const response = await fetch(domain + "/oauth2/token", {
      method: "POST",
      body,
      redirect: "error",
      cache: "no-store",
    });
    if (!response.ok) throw new Error("Sign-in failed. Start again.");
    const result = await response.json();
    if (!result.access_token || !Number.isFinite(result.expires_in))
      throw new Error("Invalid token response");
    sessionStorage.setItem(
      tokenKey,
      JSON.stringify({ token: result.access_token, until: Date.now() + result.expires_in * 1000 }),
    );
    return true;
  })();
  try {
    return await exchange;
  } finally {
    exchange = undefined;
  }
}
