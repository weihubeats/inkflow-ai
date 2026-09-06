/** 统一 fetch 封装：JSON 序列化、{detail} 错误信封、全局错误回调。 */

export class ApiError extends Error {
  status: number

  constructor(message: string, status: number) {
    super(message)
    this.status = status
  }
}

type ErrorListener = (err: ApiError) => void

let errorListener: ErrorListener | null = null

/** App 挂载后注册全局错误提示（NMessage）。 */
export function onApiError(listener: ErrorListener): void {
  errorListener = listener
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const options: RequestInit = { method, headers: {} }
  if (body !== undefined) {
    options.headers = { 'Content-Type': 'application/json' }
    options.body = JSON.stringify(body)
  }
  let resp: Response
  try {
    resp = await fetch(path, options)
  } catch {
    const err = new ApiError('无法连接到服务，请确认后端已启动', 0)
    errorListener?.(err)
    throw err
  }
  if (!resp.ok) {
    let detail = `请求失败（HTTP ${resp.status}）`
    try {
      const data = await resp.json()
      if (data && typeof data.detail === 'string') detail = data.detail
    } catch {
      /* 非 JSON 响应保持默认 message */
    }
    const err = new ApiError(detail, resp.status)
    errorListener?.(err)
    throw err
  }
  if (resp.status === 204) return undefined as T
  return (await resp.json()) as T
}

export const api = {
  get: <T>(path: string) => request<T>('GET', path),
  post: <T>(path: string, body?: unknown) => request<T>('POST', path, body ?? {}),
  put: <T>(path: string, body?: unknown) => request<T>('PUT', path, body ?? {}),
  patch: <T>(path: string, body?: unknown) => request<T>('PATCH', path, body ?? {}),
  del: <T>(path: string) => request<T>('DELETE', path),
  /** FormData 上传（图片库），不走 JSON 序列化。 */
  async upload<T>(path: string, form: FormData): Promise<T> {
    let resp: Response
    try {
      resp = await fetch(path, { method: 'POST', body: form })
    } catch {
      const err = new ApiError('无法连接到服务，请确认后端已启动', 0)
      errorListener?.(err)
      throw err
    }
    if (!resp.ok) {
      let detail = `请求失败（HTTP ${resp.status}）`
      try {
        const data = await resp.json()
        if (data && typeof data.detail === 'string') detail = data.detail
      } catch {
        /* 非 JSON 响应保持默认 message */
      }
      const err = new ApiError(detail, resp.status)
      errorListener?.(err)
      throw err
    }
    return (await resp.json()) as T
  },
}
