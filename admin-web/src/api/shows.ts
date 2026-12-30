import { apiRequest, apiRequestWithMessage, downloadAdminFile } from './client';

export interface ShowVenue {
  name?: string;
  city?: string;
  address?: string;
  lat?: number | null;
  lng?: number | null;
}

export interface ShowPrice {
  currency?: string;
  min_price?: number | null;
  max_price?: number | null;
  raw?: string | null;
}

export interface ShowTicketTier {
  id?: string;
  sku_id?: string;
  name?: string;
  price?: number | null;
  original_price?: number | null;
  available?: boolean | null;
  status?: string;
  price_kind?: string;
  ticket_count?: number | null;
  salable?: boolean | null;
  sale_start_time?: string;
  sale_end_time?: string;
  instruction?: string;
}

export interface ShowSessionItem {
  id?: string;
  session_id?: string;
  name?: string;
  start_time?: string;
  end_time?: string;
  ticket_tiers?: ShowTicketTier[];
}

export interface ShowChannelOffer {
  id?: string;
  source: string;
  source_id?: string;
  url?: string;
  title?: string;
  sessions?: ShowSessionItem[];
  price?: ShowPrice;
  status?: string;
  crawled_at?: string;
  last_confirmed_at?: string;
}

export interface ShowLicenseAdmin {
  id?: number;
  username?: string | null;
  real_name?: string | null;
}

export interface ShowRecord {
  id: string;
  record_id?: string;
  show_id?: string;
  owner_user_id?: number | null;
  owner_admin?: ShowLicenseAdmin | null;
  source: string;
  source_id: string;
  title: string;
  subtitle?: string;
  category?: string;
  artists?: string[];
  venue?: ShowVenue;
  price?: ShowPrice;
  status?: string;
  perf_state?: string;
  holiday?: string;
  start_time?: string;
  end_time?: string;
  description?: string;
  url?: string;
  poster_url?: string;
  sessions?: ShowSessionItem[];
  extras?: Record<string, unknown>;
  channel_offers?: ShowChannelOffer[];
  crawled_at?: string;
  last_confirmed_at?: string;
  last_license_id?: number | null;
  last_license_admin?: ShowLicenseAdmin | null;
}

export interface ShowListParams {
  owner_user_id?: number;
  source?: string;
  city?: string;
  category?: string;
  status?: string;
  perf_state?: string;
  keyword?: string;
  date?: string;
  date_from?: string;
  date_to?: string;
  confirmed_from?: string;
  confirmed_to?: string;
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

interface RawShowFacets {
  source?: string[];
  city?: string[];
  category?: string[];
  status?: string[];
  sources?: string[];
  cities?: string[];
  categories?: string[];
  statuses?: string[];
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
    apiRequest<{
      items: ShowRecord[];
      total: number;
      channel_total?: number;
      page: number;
      pageSize: number;
    }>({
      url: '/shows',
      method: 'GET',
      params,
    }),

  getFacets: async (ownerUserId?: number): Promise<ShowFacets> => {
    const raw = await apiRequest<RawShowFacets>({
      url: '/shows/facets',
      method: 'GET',
      params: ownerUserId != null ? { owner_user_id: ownerUserId } : undefined,
    });
    return {
      sources: raw.sources || raw.source || [],
      cities: raw.cities || raw.city || [],
      categories: raw.categories || raw.category || [],
      statuses: raw.statuses || raw.status || [],
    };
  },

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

  importSqlite: (
    file: File,
    licenseId: number | null = null,
    ownerUserId: number | null = null,
  ) => {
    const form = new FormData();
    form.append('file', file);
    if (licenseId) form.append('license_id', String(licenseId));
    if (ownerUserId) form.append('owner_user_id', String(ownerUserId));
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
