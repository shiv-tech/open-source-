import { useQuery } from "@tanstack/react-query";

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}
export function csrf() {
  const cookie = document.cookie
    .split("; ")
    .find((val) => val.startsWith("sf_csrf="));
  return { "X-CSRF-Token": cookie?.slice("sf_csrf=".length) ?? "" };
}
export async function checkResponse(response: Response, path: string) {
  if (response.ok) return;
  const data = await response.json().catch(() => null);
  if (response.status === 401 && path !== "auth/login" && path !== "auth/me") {
    window.dispatchEvent(new Event("sessionexpired"));
  }
  throw new ApiError(
    response.status,
    data?.error?.message ?? "Request failed (" + response.status + ")",
  );
}

export async function request<T>(
  path: string,
  body?: unknown,
  signal?: AbortSignal,
): Promise<T> {
  const response = await fetch(
    "/api/v1/" + path,
    body === undefined
      ? signal
        ? { signal }
        : {}
      : {
          method: "POST",
          headers: { "Content-Type": "application/json", ...csrf() },
          body: JSON.stringify(body),
        },
  );
  await checkResponse(response, path);
  return response.json();
}

export function useResource<T>(
  path: string,
  interval: number | false = false,
  enabled = true,
) {
  return useQuery({
    queryKey: [path],
    queryFn: ({ signal }) => request<T>(path, undefined, signal),
    refetchInterval: interval,
    enabled,
  });
}
