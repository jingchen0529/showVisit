import { apiRequest, apiRequestWithMessage, downloadAdminFile } from './client';

export interface ShowVenue {
  name?: string;
  city?: string;
  address?: string;
}

export interface ShowPrice {
  min_price?: number | null;
  max_price?: number | null;
  raw?: string | null;
}

export interface ShowTicketTier {
  name?: string;
  price?: number | null;
  available?: boolean | null;
}

export interface ShowSessionItem {
  session_id?: string;
  name?: string;
  start_time?: string;
  ticket_tiers?: ShowTicketTier[];
}

export interface ShowRecord {
  id: string;
  source: string;
  source_id: string;
  title: string;
  category?: string;
  artists?: string[];
  venue?: ShowVenue;
  price?: ShowPrice;
  status?: string;
  perf_state?: string;
  holiday?: string;
  start_time?: string;
  url?: string;
  poster_url?: string;
  sessions?: ShowSessionItem[];
  extras?: Record<string, unknown>;
  channel_offers?: Array<Record<string, unknown>>;
  crawled_at?: string;
  last_confirmed_at?: string;
  last_license_id?: number | null;
  last_license_admin?: {
    username?: string | null;
    real_name?: string | null;
  } | null;
}

export interface ShowListParams {
  source?: string;
  city?: string;
  category?: string;
  status?: string;
  perf_state?: string;
  keyword?: string;
  date_from?: string;
  date_to?: string;
  detail_pending?: boolean;
  dedupe?: boolean;
  sort_by?: string;
  desc?: boolean;
  page?: number;
  pageSize?: number;
}

export interface ShowFacets {
  sources: string[];
  cities: string[];
  categories: string[];
  statuses: string[];
}

export interface ClearPreviewResult {
  scope: 'all' | 'filtered' | 'selected';
  events: number;
  channel_rows: number;
  raw_items: number;
  sample_titles?: string[];
}

export const showsApi = {
  list: (params: ShowListParams) =>
    apiRequest<{ items: ShowRecord[]; total: number; page: number; pageSize: number }>({
      url: '/shows',
      method: 'GET',
      params,
    }),

  getFacets: () =>
    apiRequest<ShowFacets>({
      url: '/shows/facets',
      method: 'GET',
    }),

  getStats: () =>
    apiRequest<Record<string, number>>({
      url: '/shows/stats',
      method: 'GET',
    }),

  getDetail: (showId: string) =>
    apiRequest<ShowRecord>({
      url: `/shows/${encodeURIComponent(showId)}`,
      method: 'GET',
    }),

  update: (showId: string, patch: Record<string, unknown>) =>
    apiRequestWithMessage<ShowRecord>({
      url: `/shows/${encodeURIComponent(showId)}`,
      method: 'PATCH',
      data: patch,
    }),

  previewClear: (payload: Record<string, unknown>) =>
    apiRequest<ClearPreviewResult>({
      url: '/shows/clear/preview',
      method: 'POST',
      data: payload,
    }),

  clear: (payload: Record<string, unknown>) =>
    apiRequestWithMessage<{ scope: string; deleted: Record<string, number> }>({
      url: '/shows/clear',
      method: 'POST',
      data: { ...payload, confirm: true },
    }),

  importSqlite: (file: File, licenseId: number | null = null) => {
    const form = new FormData();
    form.append('file', file);
    if (licenseId) form.append('license_id', String(licenseId));
    return apiRequestWithMessage<{
      filename: string;
      summary: Record<string, number>;
    }>({
      url: '/shows/import-sqlite',
      method: 'POST',
      data: form,
      timeout: 300_000,
    });
  },

  exportShows: (format: 'xlsx' | 'csv' | 'json', params: Record<string, unknown>) =>
    downloadAdminFile('/shows/export', { format, ...params }, `shows.${format}`),
};
