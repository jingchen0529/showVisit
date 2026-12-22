import { requestClient } from '#/api/request';

export interface PlatformSummary {
  baseUrl: string;
  cityEnabled: number;
  cityTotal: number;
  code: string;
  enabled: boolean;
  id: number;
  lastSyncedAt: string;
  name: string;
  sortOrder: number;
  syncSupported: boolean;
}

export interface CloudCityItem {
  enabled: boolean;
  externalId: string;
  id: number;
  isHot: boolean;
  name: string;
  pinyin: string;
  platformCode: string;
  platformId: number;
  platformName: string;
  sortOrder: number;
  syncedAt: string;
}

export async function listShowsApi(params: Record<string, any>) {
  return requestClient.get<{
    items: Record<string, any>[];
    page: number;
    pageSize: number;
    total: number;
  }>('/shows', { params });
}

export async function getShowStatsApi() {
  return requestClient.get<{
    today_confirmed_shows: number;
    today_shows: number;
    total_shows: number;
  }>('/shows/stats');
}

export async function getShowFacetsApi() {
  return requestClient.get<{
    category: string[];
    city: string[];
    source: string[];
    status: string[];
  }>('/shows/facets');
}

export async function updateShowApi(
  showId: string,
  patch: Record<string, any>,
) {
  return requestClient.request<Record<string, any>>(
    `/shows/${encodeURIComponent(showId)}`,
    { data: patch, method: 'PATCH' },
  );
}

export async function previewClearShowsApi(payload: Record<string, any>) {
  return requestClient.post<{
    channel_rows: number;
    events: number;
    raw_items: number;
    scope: string;
  }>('/shows/clear/preview', payload);
}

export async function clearShowsApi(payload: Record<string, any>) {
  return requestClient.post<{
    deleted: Record<string, number>;
    scope: string;
  }>('/shows/clear', payload);
}

export async function listPlatformsApi() {
  return requestClient.get<PlatformSummary[]>('/cities/platforms');
}

export async function listCitiesApi(params: Record<string, any>) {
  return requestClient.get<{
    items: CloudCityItem[];
    page: number;
    pageSize: number;
    total: number;
  }>('/cities', { params });
}

export async function createCityApi(data: {
  enabled?: boolean;
  externalId?: string;
  isHot?: boolean;
  name: string;
  pinyin?: string;
  platformCode: string;
  sortOrder?: number;
}) {
  return requestClient.post<CloudCityItem>('/cities', data);
}

export async function updateCityApi(
  id: number,
  data: Partial<{
    enabled: boolean;
    externalId: string;
    isHot: boolean;
    name: string;
    pinyin: string;
    sortOrder: number;
  }>,
) {
  return requestClient.put<CloudCityItem>(`/cities/${id}`, data);
}

export async function deleteCityApi(id: number) {
  return requestClient.delete(`/cities/${id}`);
}

export async function syncPlatformCitiesApi(platform: string) {
  return requestClient.post<Record<string, any>>(
    `/cities/sync/${encodeURIComponent(platform)}`,
  );
}
