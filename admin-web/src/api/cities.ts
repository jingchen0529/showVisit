import { apiRequest, apiRequestWithMessage } from './client';

export interface PlatformSummary {
  id: number;
  code: string;
  name: string;
  baseUrl: string;
  enabled: boolean;
  sortOrder: number;
  cityTotal: number;
  cityEnabled: number;
  lastSyncedAt: string;
  syncable?: boolean;
}

export interface CityItem {
  id: number;
  platformId: number;
  platformCode: string;
  platformName: string;
  name: string;
  externalId: string;
  pinyin: string;
  isHot: boolean;
  enabled: boolean;
  sortOrder: number;
  syncedAt: string;
}

export const citiesApi = {
  listPlatforms: () =>
    apiRequest<PlatformSummary[]>({
      url: '/cities/platforms',
      method: 'GET',
    }),

  listCities: (params: {
    platform?: string;
    keyword?: string;
    enabled?: boolean;
    isHot?: boolean;
    page?: number;
    pageSize?: number;
  }) =>
    apiRequest<{ items: CityItem[]; total: number; page: number; pageSize: number }>({
      url: '/cities',
      method: 'GET',
      params,
    }),

  createCity: (payload: {
    platformCode: string;
    name: string;
    externalId?: string;
    pinyin?: string;
    isHot?: boolean;
    enabled?: boolean;
    sortOrder?: number;
  }) =>
    apiRequestWithMessage<CityItem>({
      url: '/cities',
      method: 'POST',
      data: payload,
    }),

  updateCity: (
    cityId: number,
    payload: Partial<{
      name: string;
      externalId: string;
      pinyin: string;
      isHot: boolean;
      enabled: boolean;
      sortOrder: number;
    }>,
  ) =>
    apiRequestWithMessage<CityItem>({
      url: `/cities/${cityId}`,
      method: 'PUT',
      data: payload,
    }),

  deleteCity: (cityId: number) =>
    apiRequestWithMessage<{ deleted: boolean; id: number }>({
      url: `/cities/${cityId}`,
      method: 'DELETE',
    }),

  syncPlatform: (platform: string) =>
    apiRequestWithMessage<Record<string, unknown>>({
      url: `/cities/sync/${encodeURIComponent(platform)}`,
      method: 'POST',
      timeout: 120_000,
    }),
};
