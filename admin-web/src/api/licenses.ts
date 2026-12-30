import { apiRequest, apiRequestWithMessage } from './client';

export interface LicenseOwnerAdmin {
  id: number;
  username: string;
  realName: string;
}

export interface LicenseItem {
  id: number;
  keyMask: string;
  plaintextKey?: string;
  label: string;
  remark: string;
  status: string;
  effectiveStatus: string;
  expiresAt: string | null;
  boundDeviceFingerprint: string | null;
  boundDeviceName: string;
  boundDeviceOs: string;
  boundAppVersion: string;
  boundAt: string | null;
  lastSeenAt: string | null;
  lastIp: string;
  revokedAt: string | null;
  revokeReason: string;
  ownerUserId: number | null;
  ownerAdmin?: LicenseOwnerAdmin | null;
  createdBy: number | null;
  createdAt: string;
  updatedAt: string;
  unbindable: boolean;
}

export interface LicenseEventItem {
  id: number;
  licenseId: number | null;
  eventType: string;
  deviceFingerprint: string;
  deviceName: string;
  ip: string;
  message: string;
  createdAt: string;
}

export interface LicenseQuota {
  limit: number;
  used: number;
  remaining: number;
}

export const licensesApi = {
  list: (params: {
    keyword?: string;
    status?: string;
    ownerUserId?: number;
    page?: number;
    pageSize?: number;
  }) =>
    apiRequest<{
      items: LicenseItem[];
      total: number;
      page: number;
      pageSize: number;
      batchMax: number;
      quota: LicenseQuota | null;
    }>({
      url: '/licenses',
      method: 'GET',
      params,
    }),

  batchCreate: (payload: {
    count: number;
    label?: string;
    remark?: string;
    expiresAt?: string | null;
    ownerUserId?: number | null;
  }) =>
    apiRequestWithMessage<{ items: LicenseItem[]; count: number; quota: LicenseQuota }>({
      url: '/licenses/batch',
      method: 'POST',
      data: payload,
    }),

  updateMeta: (
    licenseId: number,
    payload: {
      label?: string;
      remark?: string;
      expiresAt?: string | null;
      ownerUserId?: number | null;
    },
  ) =>
    apiRequestWithMessage<LicenseItem>({
      url: `/licenses/${licenseId}`,
      method: 'PUT',
      data: payload,
    }),

  toggleStatus: (licenseId: number, payload: { enabled: boolean; reason?: string }) =>
    apiRequestWithMessage<LicenseItem>({
      url: `/licenses/${licenseId}/status`,
      method: 'POST',
      data: payload,
    }),

  revoke: (licenseId: number, reason: string) =>
    apiRequestWithMessage<LicenseItem>({
      url: `/licenses/${licenseId}/revoke`,
      method: 'POST',
      data: { reason },
    }),

  listEvents: (licenseId: number, limit = 100) =>
    apiRequest<LicenseEventItem[]>({
      url: `/licenses/${licenseId}/events`,
      method: 'GET',
      params: { limit },
    }),
};
