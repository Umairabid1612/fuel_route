export interface ApiResult {
  status: number;
  payload: unknown;
}

async function readJson(response: Response): Promise<unknown> {
  const text = await response.text();
  if (!text) return null;
  try {
    return JSON.parse(text) as unknown;
  } catch {
    return null;
  }
}

export async function postOptimize(body: unknown, signal: AbortSignal): Promise<ApiResult> {
  const response = await fetch("/api/v1/routes/optimize/", {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "application/json" },
    body: JSON.stringify(body),
    signal,
  });
  return { status: response.status, payload: await readJson(response) };
}

export async function getSharedPlan(token: string, signal: AbortSignal): Promise<ApiResult> {
  const response = await fetch(`/api/v1/routes/plans/${encodeURIComponent(token)}/`, {
    headers: { Accept: "application/json" },
    signal,
  });
  return { status: response.status, payload: await readJson(response) };
}
