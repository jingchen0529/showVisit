import { apiRequest } from './client';
import type { ShowLicenseAdmin } from './shows';

export interface CrawlRunItem {
  id: number;
  ownerUserId?: number | null;
  licenseId: number | null;
  licenseAdmin: ShowLicenseAdmin | null;
  keyMask: string;
  deviceName: string;
  deviceOs: string;
  deviceFingerprint: string;
  status: 'succeeded' | 'partial' | 'failed';
  mode: string;
  paceProfile: string;
  sources: string[];
  cities: string[];
  keywords: string[];
  category: string;
  subcategory: string;
  maxPages: number;
  rawCount: number;
  showCount: number;
  ledgerVisibleCount: number | null;
  ledgerHiddenCount: number | null;
  duplicateCount: number | null;
  newCount: number | null;
  dbRowsBefore: number | null;
  dbRowsAfter: number | null;
  bySource: Record<string, number>;
  errors: string[];
  startedAt: string | null;
  finishedAt: string | null;
  durationSeconds: number | null;
  createdAt: string | null;
  payload?: Record<string, unknown>;
}

export interface CrawlRunsSummary {
  totalRuns: number;
  todayRuns: number;
  todayShows: number;
  partialRuns: number;
  failedRuns: number;
  licenses: Array<{
    id: number;
    label: string;
    keyMask: string;
    deviceName: string;
  }>;
}

export interface CrawlRunsListParams {
  owner_user_id?: number;
  license_id?: number;
  source?: string;
  status?: 'succeeded' | 'partial' | 'failed';
  keyword?: string;
  date_from?: string;
  date_to?: string;
  page?: number;
  pageSize?: number;
}

export const crawlRunsApi = {
  getSummary: (ownerUserId?: number) =>
    apiRequest<CrawlRunsSummary>({
      url: '/crawl-runs/summary',
      method: 'GET',
      params: ownerUserId != null ? { owner_user_id: ownerUserId } : undefined,
    }),

  list: (params: CrawlRunsListParams) =>
    apiRequest<{
      items: CrawlRunItem[];
      total: number;
      page: number;
      pageSize: number;
    }>({
      url: '/crawl-runs',
      method: 'GET',
      params,
    }),

  getDetail: (runId: number) =>
    apiRequest<CrawlRunItem>({
      url: `/crawl-runs/${runId}`,
      method: 'GET',
    }),
};
