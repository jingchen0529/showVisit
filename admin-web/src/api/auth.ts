import { apiRequest, apiRequestWithMessage } from './client';

export interface LoginPayload {
  username: string;
  password: string;
}

export interface LoginResult {
  accessToken: string;
  refreshToken: string;
  userId: string;
  username: string;
  realName: string;
  roles: string[];
}

export interface AdminUserInfo {
  userId: string;
  username: string;
  realName: string;
  avatar: string;
  email: string;
  phone: string;
  desc: string;
  homePath: string;
  isSuperuser: boolean;
  canViewAllData?: boolean;
  roles: string[];
  roleNames: string[];
  permissions: string[];
}

export interface BackendMenuRoute {
  name: string;
  path: string;
  component: string;
  redirect?: string;
  meta: {
    title: string;
    order?: number;
    icon?: string;
    hideInMenu?: boolean;
    hideChildrenInMenu?: boolean;
    affixTab?: boolean;
    keepAlive?: boolean;
    [key: string]: unknown;
  };
  children?: BackendMenuRoute[];
}

export const authApi = {
  login: (payload: LoginPayload) =>
    apiRequest<LoginResult>({
      url: '/auth/login',
      method: 'POST',
      data: payload,
    }),

  logout: () =>
    apiRequest<null>({
      url: '/auth/logout',
      method: 'POST',
    }),

  getUserInfo: () =>
    apiRequest<AdminUserInfo>({
      url: '/user/info',
      method: 'GET',
    }),

  getAccessCodes: () =>
    apiRequest<string[]>({
      url: '/auth/codes',
      method: 'GET',
    }),

  getMenuRoutes: () =>
    apiRequest<BackendMenuRoute[]>({
      url: '/menu/all',
      method: 'GET',
    }),

  changePassword: (payload: { oldPassword: string; newPassword: string }) =>
    apiRequestWithMessage<{ updated: boolean }>({
      url: '/auth/change-password',
      method: 'POST',
      data: payload,
    }),
};
