const TOKEN_KEY = "localmcp-token";

/** Le jeton arrive dans le fragment de l'URL, qui n'est jamais envoyé au serveur. */
function readToken(): string {
  const token = new URLSearchParams(location.hash.slice(1)).get("token");
  if (token) {
    sessionStorage.setItem(TOKEN_KEY, token);
    history.replaceState(null, "", location.pathname);
  }
  return token ?? sessionStorage.getItem(TOKEN_KEY) ?? "";
}

const token = readToken();

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
  }
}

async function request(method: string, path: string, body?: unknown, signal?: AbortSignal): Promise<Response> {
  let response: Response;
  try {
    response = await fetch(path, {
      method,
      signal,
      headers: {
        Authorization: `Bearer ${token}`,
 ...(body === undefined ? {} : { "Content-Type": "application/json" }),
      },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch (error) {
    if (signal?.aborted) throw error;
    throw new ApiError("Le gestionnaire est injoignable.", 0);
  }
  if (!response.ok) {
    const answer = await response.json().catch(() => null);
    throw new ApiError(answer?.error ?? `Erreur HTTP ${response.status}`, response.status);
  }
  return response;
}

async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
  return (await request(method, path, body)).json();
}

export const api = {
  get: <T>(path: string) => call<T>("GET", path),
  post: <T>(path: string, body?: unknown) => call<T>("POST", path, body),
  put: <T>(path: string, body: unknown) => call<T>("PUT", path, body),
  patch: <T>(path: string, body: unknown) => call<T>("PATCH", path, body),
  delete: <T>(path: string) => call<T>("DELETE", path),
};

/** Lit une réponse progressive ligne par ligne. */
export async function readLines(
  method: "GET" | "POST",
  path: string,
  onLine: (line: string) => void,
  options: { body?: unknown; signal?: AbortSignal; onOpen?: () => void } = {},
): Promise<void> {
  const response = await request(method, path, options.body, options.signal);
  options.onOpen?.();
  const reader = response.body!.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { done, value } = await reader.read();
    buffer += decoder.decode(value, { stream: !done });
    const lines = buffer.split("\n");
    buffer = lines.pop() ?? "";
    lines.forEach(onLine);
    if (done) {
      if (buffer) onLine(buffer);
      return;
    }
  }
}
