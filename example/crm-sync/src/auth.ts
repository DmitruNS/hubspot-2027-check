import { Client } from "@hubspot/api-client";

const hubspot = new Client();

export async function exchangeCode(code: string): Promise<string> {
  const res = await fetch("https://api.hubapi.com/oauth/v1/token", {
    method: "POST",
    headers: { "content-type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams({ grant_type: "authorization_code", code }),
  });
  return (await res.json()).access_token;
}

export async function whoOwnsToken(token: string) {
  return hubspot.oauth.accessTokensApi.get(token);
}
