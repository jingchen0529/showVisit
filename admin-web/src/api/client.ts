import axios, { AxiosError, type AxiosRequestConfig } from 'axios';

export interface ApiEnvelope<T> {
  code: number;
  data: T;
  error: string | null;
  message: string;
}

export class ApiError extends Error {
  status: number;
  code: number;

  constructor(message: string, status = 400, code = -1) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
  }
}

const ACCESS_TOKEN_KEY = 'daxi_admin_access_token';
const REFRESH_TOKEN_KEY = 'daxi_admin_refresh_token';

export function getAccessToken(): string | null {
  return localStorage.getItem(ACCESS_TOKEN_KEY);
}

export function getRefreshToken(): string | null {
  return localStorage.getItem(REFRESH_TOKEN_KEY);
}

export function setAuthTokens(accessToken: string, refreshToken?: string): void {
  localStorage.setItem(ACCESS_TOKEN_KEY, accessToken);
  if (refreshToken) {
    localStorage.setItem(REFRESH_TOKEN_KEY, refreshToken);
  }
}

export function clearAuthTokens(): void {
  localStorage.removeItem(ACCESS_TOKEN_KEY);
  localStorage.removeItem(REFRESH_TOKEN_KEY);
}

export const http = axios.create({
  baseURL: '/api/admin',
  timeout: 60_000,
  withCredentials: true,
});

http.interceptors.request.use((config) => {
  const token = getAccessToken();
  if (token) {
    config.headers = config.headers || {};
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

let refreshingPromise: Promise<string> | null = null;

async function refreshAccessToken(): Promise<string> {
  if (!refreshingPromise) {
    refreshingPromise = axios
      .post<ApiEnvelope<{ accessToken: string }>>(
        '/api/admin/auth/refresh',
        { refreshToken: getRefreshToken() },
        { withCredentials: true },
      )
      .then((res) => {
        const next = res.data?.data?.accessToken;
        if (!next) throw new Error('刷新令牌未返回有效 accessToken');
        setAuthTokens(next);
        return next;
      })
      .finally(() => {
        refreshingPromise = null;
      });
  }
  return refreshingPromise;
}

http.interceptors.response.use(
  (response) => response,
  async (error: AxiosError<ApiEnvelope<unknown> & { detail?: string }>) => {
    const original = error.config as (AxiosRequestConfig & { _retry?: boolean }) | undefined;
    const status = error.response?.status ?? 0;

    if (
      status === 401 &&
      original &&
      !original._retry &&
      !String(original.url || '').includes('/auth/login') &&
      !String(original.url || '').includes('/auth/refresh') &&
      getRefreshToken()
    ) {
      original._retry = true;
      try {
        const nextToken = await refreshAccessToken();
        original.headers = {
          ...(original.headers || {}),
          Authorization: `Bearer ${nextToken}`,
        };
        return http(original);
      } catch {
        clearAuthTokens();
        if (window.location.pathname !== '/login') {
          window.location.replace('/login');
        }
      }
    }

    const msg =
      error.response?.data?.message ||
      error.response?.data?.detail ||
      error.response?.data?.error ||
      error.message ||
      '请求失败，请稍后重试';
    const code = error.response?.data?.code ?? status;
    return Promise.reject(new ApiError(msg, status, code));
  },
);

export async function apiRequest<T>(config: AxiosRequestConfig): Promise<T> {
  const res = await http.request<ApiEnvelope<T>>(config);
  const body = res.data;
  if (body && typeof body === 'object' && 'code' in body) {
    if (body.code !== 0) {
      throw new ApiError(body.message || body.error || '操作失败', res.status, body.code);
    }
    return body.data;
  }
  return body as unknown as T;
}

export async function apiRequestWithMessage<T>(
  config: AxiosRequestConfig,
): Promise<{ data: T; message: string }> {
  const res = await http.request<ApiEnvelope<T>>(config);
  const body = res.data;
  if (body && typeof body === 'object' && 'code' in body) {
    if (body.code !== 0) {
      throw new ApiError(body.message || body.error || '操作失败', res.status, body.code);
    }
    return { data: body.data, message: body.message || '操作成功' };
  }
  return { data: body as unknown as T, message: '操作成功' };
}

export async function downloadAdminFile(
  url: string,
  params?: Record<string, unknown>,
  fallbackName = 'export.xlsx',
): Promise<void> {
  const res = await http.get<Blob>(url, {
    params,
    paramsSerializer: { indexes: null },
    responseType: 'blob',
    timeout: 120_000,
  });
  const disposition = String(res.headers['content-disposition'] || '');
  let filename = fallbackName;
  const utf8Match = disposition.match(/filename\*=UTF-8''([^;]+)/i);
  const asciiMatch = disposition.match(/filename="?([^";]+)"?/i);
  if (utf8Match?.[1]) {
    filename = decodeURIComponent(utf8Match[1]);
  } else if (asciiMatch?.[1]) {
    filename = asciiMatch[1];
  }
  const blobUrl = URL.createObjectURL(res.data);
  const anchor = document.createElement('a');
  anchor.href = blobUrl;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  URL.revokeObjectURL(blobUrl);
}
