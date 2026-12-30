import { apiRequest } from './client';

export interface DashboardOverview {
  scope?: 'all' | 'user';
  ownerUserId?: number | null;
  shows: {
    total: number;
    todayNew: number;
    todayConfirmed: number;
    pendingDetail: number;
    bySource: Array<{ source: string; count: number }>;
    byCity: Array<{ city: string; count: number }>;
  };
  licenses: {
    total: number;
    unused: number;
    bound: number;
    disabled: number;
    revoked: number;
    expired: number;
    active24h: number;
  };
  meta: {
    platformsTotal: number;
    citiesTotal: number;
    citiesEnabled: number;
  };
  releases: {
    totalReleases: number;
    totalDownloads: number;
    totalDiskBytes: number;
    publishedVersion: string | null;
    publishedTag: string | null;
    publishedAt: string | null;
    minSupportedVersion: string;
    byVersion: Array<{ version: string; count: number }>;
    outdatedDevices: number;
  };
  recentRuns: Array<{
    id: number;
    licenseId: number | null;
    deviceFingerprint: string;
    payload: Record<string, unknown>;
    createdAt: string;
  }>;
  recentLicenseEvents: Array<{
    id: number;
    licenseId: number | null;
    eventType: string;
    deviceFingerprint: string;
    deviceName: string;
    ip: string;
    message: string;
    createdAt: string;
  }>;
}

export const dashboardApi = {
  getOverview: (ownerUserId?: number) =>
    apiRequest<DashboardOverview>({
      url: '/dashboard/overview',
      method: 'GET',
      params: ownerUserId != null ? { owner_user_id: ownerUserId } : undefined,
    }),
};
