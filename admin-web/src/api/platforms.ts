import { apiRequest, apiRequestWithMessage } from './client';

export interface PlatformItem {
  id: number;
  code: string;
  name: string;
  baseUrl: string;
  enabled: boolean;
  sortOrder: number;
  cityTotal: number;
  cityEnabled: number;
  lastSyncedAt: string;
  syncSupported: boolean;
}

export const platformsApi = {
  list: () =>
    apiRequest<PlatformItem[]>({
      url: '/platforms',
      method: 'GET',
    }),

  update: (
    platformId: number,
    payload: Partial<Pick<PlatformItem, 'name' | 'baseUrl' | 'enabled' | 'sortOrder'>>,
  ) =>
    apiRequestWithMessage<PlatformItem>({
      url: `/platforms/${platformId}`,
      method: 'PUT',
      data: payload,
    }),
};
