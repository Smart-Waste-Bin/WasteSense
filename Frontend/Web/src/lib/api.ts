import { getAccessToken, readApiError, refreshSession } from "@/auth"
import { config } from "./config"

// A failed request. status is the HTTP status, so callers can treat e.g. 404 differently.
export class ApiError extends Error {
  status: number

  constructor(status: number, message: string) {
    super(message)
    this.name = "ApiError"
    this.status = status
  }
}

function send(path: string, method = "GET") {
  const token = getAccessToken()
  return fetch(`${config.apiUrl}${path}`, {
    method,
    headers: token ? { Authorization: `Bearer ${token}` } : undefined,
  })
}

// Send a request as the logged-in user. An expired access token is refreshed once.
async function request<T>(path: string, method: string): Promise<T> {
  let response = await send(path, method)
  if (response.status === 401) {
    await refreshSession()
    response = await send(path, method)
  }
  if (!response.ok) throw new ApiError(response.status, await readApiError(response))
  return (await response.json()) as T
}

// GET a JSON endpoint as the logged-in user.
export function apiGet<T>(path: string): Promise<T> {
  return request<T>(path, "GET")
}

// POST with no body (an action such as acknowledge) as the logged-in user.
export function apiPost<T>(path: string): Promise<T> {
  return request<T>(path, "POST")
}
