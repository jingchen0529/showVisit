import { apiRequest, apiRequestWithMessage } from './client';

export interface SystemUserItem {
  id: number;
  username: string;
  realName: string;
  email: string;
  phone: string;
  avatar: string;
  status: number;
  isSuperuser: boolean;
  remark: string;
  roleIds: number[];
  roleCodes: string[];
  roleNames: string[];
  lastLoginAt: string | null;
  createdAt: string;
  updatedAt: string;
}

export interface UserOption {
  id: number;
  username: string;
  realName: string;
  status: number;
  isSuperuser: boolean;
}

export interface RoleOption {
  id: number;
  code: string;
  name: string;
  status: number;
}

export interface SystemRoleItem {
  id: number;
  code: string;
  name: string;
  status: number;
  remark: string;
  menuIds: number[];
  userCount: number;
  createdAt: string;
  updatedAt: string;
}

export interface SystemMenuNode {
  id: number;
  parentId: number | null;
  type: 'catalog' | 'menu' | 'button';
  name: string;
  title: string;
  path: string;
  component: string;
  redirect: string;
  icon: string;
  authCode: string;
  sortOrder: number;
  status: number;
  hidden: boolean;
  keepAlive: boolean;
  metaJson: Record<string, unknown>;
  createdAt: string;
  updatedAt: string;
  children?: SystemMenuNode[];
}

export interface AuditLogItem {
  id: number;
  adminId: number | null;
  username: string;
  action: string;
  targetType: string;
  targetId: string;
  detail: Record<string, unknown>;
  ip: string;
  createdAt: string;
}

export interface CaptchaConfig {
  provider: string;
  username: string;
  hasPassword: boolean;
  hasApiKey: boolean;
  softId: string;
  auto: boolean;
  allowManual: boolean;
  fruitCaptchaType: number;
  fruitStrategy: string;
  fruitMaxRounds: number;
  updatedAt: string | null;
}

export const systemApi = {
  getCaptchaConfig: async () => {
    const result = await apiRequest<{ captcha: CaptchaConfig }>({
      url: '/system/settings',
      method: 'GET',
    });
    return result.captcha;
  },

  updateCaptchaConfig: (payload: {
    provider: string;
    username: string;
    password?: string;
    clearPassword?: boolean;
    apiKey?: string;
    softId?: string;
    auto: boolean;
    allowManual: boolean;
    fruitCaptchaType: number;
    fruitStrategy: string;
    fruitMaxRounds: number;
  }) =>
    apiRequestWithMessage<{ captcha: CaptchaConfig }>({
      url: '/system/settings',
      method: 'PUT',
      data: { captcha: payload },
    }).then((result) => ({ data: result.data.captcha, message: result.message })),

  // 管理员
  listUserOptions: () =>
    apiRequest<UserOption[]>({
      url: '/system/users/options',
      method: 'GET',
    }),

  listUsers: (params: {
    keyword?: string;
    status?: number;
    page?: number;
    pageSize?: number;
  }) =>
    apiRequest<{ items: SystemUserItem[]; total: number; page: number; pageSize: number }>({
      url: '/system/users',
      method: 'GET',
      params,
    }),

  createUser: (payload: {
    username: string;
    password: string;
    realName?: string;
    email?: string;
    phone?: string;
    status?: number;
    isSuperuser?: boolean;
    remark?: string;
    roleIds?: number[];
  }) =>
    apiRequestWithMessage<SystemUserItem>({
      url: '/system/users',
      method: 'POST',
      data: payload,
    }),

  updateUser: (
    userId: number,
    payload: Partial<{
      realName: string;
      email: string;
      phone: string;
      status: number;
      isSuperuser: boolean;
      remark: string;
      roleIds: number[];
      password: string;
    }>,
  ) =>
    apiRequestWithMessage<SystemUserItem>({
      url: `/system/users/${userId}`,
      method: 'PUT',
      data: payload,
    }),

  resetUserPassword: (userId: number, password: string) =>
    apiRequestWithMessage<{ id: number }>({
      url: `/system/users/${userId}/reset-password`,
      method: 'POST',
      data: { password },
    }),

  deleteUser: (userId: number) =>
    apiRequestWithMessage<{ deleted: boolean; id: number }>({
      url: `/system/users/${userId}`,
      method: 'DELETE',
    }),

  // 角色
  listRoleOptions: () =>
    apiRequest<RoleOption[]>({
      url: '/system/roles/options',
      method: 'GET',
    }),

  listRoles: (params?: { keyword?: string; status?: number }) =>
    apiRequest<{ items: SystemRoleItem[]; total: number }>({
      url: '/system/roles',
      method: 'GET',
      params,
    }),

  createRole: (payload: {
    code: string;
    name: string;
    status?: number;
    remark?: string;
    menuIds?: number[];
  }) =>
    apiRequestWithMessage<SystemRoleItem>({
      url: '/system/roles',
      method: 'POST',
      data: payload,
    }),

  updateRole: (
    roleId: number,
    payload: Partial<{
      name: string;
      status: number;
      remark: string;
      menuIds: number[];
    }>,
  ) =>
    apiRequestWithMessage<SystemRoleItem>({
      url: `/system/roles/${roleId}`,
      method: 'PUT',
      data: payload,
    }),

  deleteRole: (roleId: number) =>
    apiRequestWithMessage<{ deleted: boolean; id: number }>({
      url: `/system/roles/${roleId}`,
      method: 'DELETE',
    }),

  // 菜单
  getMenuTreeForRoles: () =>
    apiRequest<SystemMenuNode[]>({
      url: '/system/menus/tree',
      method: 'GET',
    }),

  listMenus: () =>
    apiRequest<SystemMenuNode[]>({
      url: '/system/menus',
      method: 'GET',
    }),

  createMenu: (payload: {
    parentId?: number | null;
    type: 'catalog' | 'menu' | 'button';
    name: string;
    title: string;
    path?: string;
    component?: string;
    redirect?: string;
    icon?: string;
    authCode?: string;
    sortOrder?: number;
    status?: number;
    hidden?: boolean;
    keepAlive?: boolean;
    metaJson?: Record<string, unknown>;
  }) =>
    apiRequestWithMessage<SystemMenuNode>({
      url: '/system/menus',
      method: 'POST',
      data: payload,
    }),

  updateMenu: (
    menuId: number,
    payload: Partial<{
      parentId: number | null;
      type: 'catalog' | 'menu' | 'button';
      name: string;
      title: string;
      path: string;
      component: string;
      redirect: string;
      icon: string;
      authCode: string;
      sortOrder: number;
      status: number;
      hidden: boolean;
      keepAlive: boolean;
      metaJson: Record<string, unknown>;
    }>,
  ) =>
    apiRequestWithMessage<SystemMenuNode>({
      url: `/system/menus/${menuId}`,
      method: 'PUT',
      data: payload,
    }),

  deleteMenu: (menuId: number) =>
    apiRequestWithMessage<{ deleted: boolean; id: number }>({
      url: `/system/menus/${menuId}`,
      method: 'DELETE',
    }),

  // 操作审计日志
  listAuditLogs: (params: {
    username?: string;
    action?: string;
    targetType?: string;
    page?: number;
    pageSize?: number;
  }) =>
    apiRequest<{ items: AuditLogItem[]; total: number; page: number; pageSize: number }>({
      url: '/system/audit-logs',
      method: 'GET',
      params,
    }),
};
