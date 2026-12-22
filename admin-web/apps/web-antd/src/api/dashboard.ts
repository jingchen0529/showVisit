import { requestClient } from '#/api/request';

export interface DashboardOverview {
  licenses: {
    active24h: number;
    bound: number;
    disabled: number;
    expired: number;
    revoked: number;
    total: number;
    unused: number;
  };
  meta: {
    citiesEnabled: number;
    citiesTotal: number;
    platformsTotal: number;
  };
  recentLicenseEvents: Array<{
    createdAt: string;
    deviceFingerprint: string;
    deviceName: string;
    eventType: string;
    id: number;
    ip: string;
    licenseId: null | number;
    message: string;
  }>;
  recentRuns: Array<{
    createdAt: string;
    deviceFingerprint: string;
    id: number;
    licenseId: null | number;
    payload: Record<string, any>;
  }>;
  shows: {
    byCity: Array<{ city: string; count: number }>;
    bySource: Array<{ count: number; source: string }>;
    pendingDetail: number;
    todayConfirmed: number;
    todayNew: number;
    total: number;
  };
}

export async function getDashboardOverviewApi() {
  return requestClient.get<DashboardOverview>('/dashboard/overview');
}
