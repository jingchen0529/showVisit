import { requestClient } from '#/api/request';

export interface LicenseItem {
  boundAppVersion: string;
  boundAt: null | string;
  boundDeviceFingerprint: null | string;
  boundDeviceName: string;
  boundDeviceOs: string;
  createdAt: string;
  createdBy: null | number;
  effectiveStatus: string;
  expiresAt: null | string;
  id: number;
  keyMask: string;
  label: string;
  lastIp: string;
  lastSeenAt: null | string;
  plaintextKey?: string;
  remark: string;
  revokedAt: null | string;
  revokeReason: string;
  status: string;
  unbindable: boolean;
  updatedAt: string;
}

export interface LicenseEventItem {
  createdAt: string;
  deviceFingerprint: string;
  deviceName: string;
  eventType: string;
  id: number;
  ip: string;
  licenseId: null | number;
  message: string;
}

export async function listLicensesApi(params?: {
  keyword?: string;
  page?: number;
  pageSize?: number;
  status?: string;
}) {
  return requestClient.get<{
    items: LicenseItem[];
    page: number;
    pageSize: number;
    total: number;
  }>('/licenses', { params });
}

export async function batchCreateLicensesApi(data: {
  count: number;
  expiresAt?: null | string;
  label?: string;
  remark?: string;
}) {
  return requestClient.post<{ count: number; items: LicenseItem[] }>(
    '/licenses/batch',
    data,
  );
}

export async function updateLicenseMetaApi(
  id: number,
  data: { expiresAt?: null | string; label?: string; remark?: string },
) {
  return requestClient.put<LicenseItem>(`/licenses/${id}`, data);
}

export async function toggleLicenseStatusApi(
  id: number,
  data: { enabled: boolean; reason?: string },
) {
  return requestClient.post<LicenseItem>(`/licenses/${id}/status`, data);
}

export async function revokeLicenseApi(id: number, data: { reason?: string }) {
  return requestClient.post<LicenseItem>(`/licenses/${id}/revoke`, data);
}

export async function listLicenseEventsApi(id: number, limit = 100) {
  return requestClient.get<LicenseEventItem[]>(`/licenses/${id}/events`, {
    params: { limit },
  });
}
