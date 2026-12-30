const BASE = "https://api.hubapi.com";

export async function listDeals(token: string) {
  return fetch(`${BASE}/crm/v3/objects/deals?limit=100`, { headers: { authorization: `Bearer ${token}` } });
}

export async function dealContacts(token: string, ids: string[]) {
  return fetch(BASE + "/crm/v4/associations/deals/contacts/batch/read", {
    method: "POST",
    headers: { authorization: `Bearer ${token}` },
    body: JSON.stringify({ inputs: ids.map((id) => ({ id })) }),
  });
}
