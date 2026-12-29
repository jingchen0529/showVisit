import { apiRequest, apiRequestWithMessage } from './client';

export interface ReleaseAssetItem {
  id: number;
  releaseId: number;
  platform: string;
  assetKind: 'installer' | 'updater';
  fileName: string;
  storagePath: string;
  contentType: string;
  fileSize: number;
  sha256: string;
  signature: string;
  hasSignature: boolean;
  downloadCount: number;
  fileExists: boolean;
  downloadUrl: string;
  createdAt: string;
  updatedAt: string;
}

export interface ReleaseItem {
  id: number;
  version: string;
  tag: string;
  title: string;
  notes: string;
  status: 'draft' | 'published' | 'archived' | 'yanked';
  isPrerelease: boolean;
  source: 'github_actions' | 'manual';
  commitSha: string;
  assetCount: number;
  totalSize: number;
  totalDownloads: number;
  manifestPlatforms: string[];
  updaterReady: boolean;
  publishedAt: string | null;
  publishedBy: number | null;
  createdBy: number | null;
  createdAt: string;
  updatedAt: string;
  assets: ReleaseAssetItem[];
  manifest?: Record<string, unknown>;
}

export interface ReleasePolicy {
  minSupportedVersion: string;
  minVersionMessage: string;
  updatedAt: string | null;
}

export interface ClientVersionDistribution {
  totalBoundDevices: number;
  outdatedCount: number;
  minSupportedVersion: string;
  byVersion: Array<{ version: string; count: number }>;
  byOs: Array<{ os: string; count: number }>;
  devices: Array<{
    licenseId: number;
    keyMask: string;
    label: string;
    status: string;
    deviceName: string;
    deviceOs: string;
    appVersion: string;
    outdated: boolean;
    lastSeenAt: string | null;
    lastIp: string;
  }>;
}

export interface ManifestPreview {
  published: boolean;
  releaseId?: number;
  version?: string;
  latestUrl: string;
  manifest: Record<string, unknown> | null;
}

export const releasesApi = {
  list: (params: {
    keyword?: string;
    status?: string;
    page?: number;
    pageSize?: number;
  }) =>
    apiRequest<{ items: ReleaseItem[]; total: number; page: number; pageSize: number }>({
      url: '/releases',
      method: 'GET',
      params,
    }),

  getDetail: (releaseId: number) =>
    apiRequest<ReleaseItem>({
      url: `/releases/${releaseId}`,
      method: 'GET',
    }),

  create: (payload: {
    version: string;
    tag?: string;
    title?: string;
    notes?: string;
    isPrerelease?: boolean;
    commitSha?: string;
  }) =>
    apiRequestWithMessage<ReleaseItem>({
      url: '/releases',
      method: 'POST',
      data: payload,
    }),

  update: (
    releaseId: number,
    payload: {
      title?: string;
      notes?: string;
      isPrerelease?: boolean;
      commitSha?: string;
    },
  ) =>
    apiRequestWithMessage<ReleaseItem>({
      url: `/releases/${releaseId}`,
      method: 'PUT',
      data: payload,
    }),

  uploadAsset: (
    releaseId: number,
    payload: {
      file: File;
      platform?: string;
      assetKind?: string;
      signature?: string;
    },
    onProgress?: (percent: number) => void,
  ) => {
    const form = new FormData();
    form.append('file', payload.file);
    if (payload.platform) form.append('platform', payload.platform);
    if (payload.assetKind) form.append('assetKind', payload.assetKind);
    if (payload.signature) form.append('signature', payload.signature);
    return apiRequestWithMessage<ReleaseAssetItem>({
      url: `/releases/${releaseId}/assets`,
      method: 'POST',
      data: form,
      timeout: 600_000,
      onUploadProgress: (evt) => {
        if (onProgress && evt.total) {
          onProgress(Math.min(99, Math.round((evt.loaded * 100) / evt.total)));
        }
      },
    });
  },

  deleteAsset: (releaseId: number, assetId: number) =>
    apiRequestWithMessage<{ deleted: boolean; id: number }>({
      url: `/releases/${releaseId}/assets/${assetId}`,
      method: 'DELETE',
    }),

  publish: (releaseId: number) =>
    apiRequestWithMessage<ReleaseItem>({
      url: `/releases/${releaseId}/publish`,
      method: 'POST',
    }),

  yank: (releaseId: number) =>
    apiRequestWithMessage<ReleaseItem>({
      url: `/releases/${releaseId}/yank`,
      method: 'POST',
    }),

  purgeFiles: (releaseId: number) =>
    apiRequestWithMessage<{ removedFiles: number; freedBytes: number }>({
      url: `/releases/${releaseId}/purge-files`,
      method: 'POST',
    }),

  remove: (releaseId: number) =>
    apiRequestWithMessage<{ deleted: boolean; id: number }>({
      url: `/releases/${releaseId}`,
      method: 'DELETE',
    }),

  getPolicy: () =>
    apiRequest<ReleasePolicy>({
      url: '/releases/policy',
      method: 'GET',
    }),

  updatePolicy: (payload: { minSupportedVersion: string; minVersionMessage: string }) =>
    apiRequestWithMessage<ReleasePolicy>({
      url: '/releases/policy',
      method: 'PUT',
      data: payload,
    }),

  getDevices: () =>
    apiRequest<ClientVersionDistribution>({
      url: '/releases/devices',
      method: 'GET',
    }),

  previewManifest: (releaseId?: number) =>
    apiRequest<ManifestPreview>({
      url: '/releases/manifest/preview',
      method: 'GET',
      params: releaseId ? { releaseId } : undefined,
    }),
};
