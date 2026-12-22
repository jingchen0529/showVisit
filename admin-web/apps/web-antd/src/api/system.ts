import { requestClient } from '#/api/request';

export interface AdminUserItem {
  avatar: string;
  createdAt: string;
  email: string;
  id: number;
  isSuperuser: boolean;
  lastLoginAt: null | string;
  phone: string;
  realName: string;
  remark: string;
  roleCodes: string[];
  roleIds: number[];
  roleNames: string[];
  status: number;
  updatedAt: string;
  username: string;
}

export interface AdminRoleItem {
  code: string;
  createdAt: string;
  id: number;
  menuIds: number[];
  name: string;
  remark: string;
  status: number;
  updatedAt: string;
  userCount: number;
}

export interface AdminMenuNode {
  authCode: string;
  children?: AdminMenuNode[];
  component: string;
  createdAt: string;
  hidden: boolean;
  icon: string;
  id: number;
  keepAlive: boolean;
  metaJson: Record<string, any>;
  name: string;
  parentId: null | number;
  path: string;
  redirect: string;
  sortOrder: number;
  status: number;
  title: string;
  type: 'button' | 'catalog' | 'menu';
  updatedAt: string;
}

export interface AuditLogItem {
  action: string;
  adminId: null | number;
  createdAt: string;
  detail: Record<string, any>;
  id: number;
  ip: string;
  targetId: string;
  targetType: string;
  username: string;
}

// --- 管理员管理 ---
export async function listAdminUsersApi(params?: {
  keyword?: string;
  page?: number;
  pageSize?: number;
  status?: number;
}) {
  return requestClient.get<{
    items: AdminUserItem[];
    page: number;
    pageSize: number;
    total: number;
  }>('/system/users', { params });
}

export async function createAdminUserApi(data: {
  email?: string;
  isSuperuser?: boolean;
  password: string;
  phone?: string;
  realName?: string;
  remark?: string;
  roleIds?: number[];
  status?: number;
  username: string;
}) {
  return requestClient.post<AdminUserItem>('/system/users', data);
}

export async function updateAdminUserApi(
  id: number,
  data: Partial<{
    email: string;
    isSuperuser: boolean;
    password: string;
    phone: string;
    realName: string;
    remark: string;
    roleIds: number[];
    status: number;
  }>,
) {
  return requestClient.put<AdminUserItem>(`/system/users/${id}`, data);
}

export async function resetAdminPasswordApi(id: number, password: string) {
  return requestClient.post(`/system/users/${id}/reset-password`, { password });
}

export async function deleteAdminUserApi(id: number) {
  return requestClient.delete(`/system/users/${id}`);
}

// --- 角色与权限管理 ---
export async function listRoleOptionsApi() {
  return requestClient.get<
    Array<{ code: string; id: number; name: string; status: number }>
  >('/system/roles/options');
}

export async function listAdminRolesApi(params?: {
  keyword?: string;
  status?: number;
}) {
  return requestClient.get<{ items: AdminRoleItem[]; total: number }>(
    '/system/roles',
    { params },
  );
}

export async function createAdminRoleApi(data: {
  code: string;
  menuIds: number[];
  name: string;
  remark?: string;
  status?: number;
}) {
  return requestClient.post<AdminRoleItem>('/system/roles', data);
}

export async function updateAdminRoleApi(
  id: number,
  data: Partial<{
    menuIds: number[];
    name: string;
    remark: string;
    status: number;
  }>,
) {
  return requestClient.put<AdminRoleItem>(`/system/roles/${id}`, data);
}

export async function deleteAdminRoleApi(id: number) {
  return requestClient.delete(`/system/roles/${id}`);
}

// --- 动态菜单树管理 ---
export async function listMenuTreeApi() {
  return requestClient.get<AdminMenuNode[]>('/system/menus');
}

export async function listMenuTreeForRolesApi() {
  return requestClient.get<AdminMenuNode[]>('/system/menus/tree');
}

export async function createAdminMenuApi(data: Partial<AdminMenuNode>) {
  return requestClient.post<AdminMenuNode>('/system/menus', data);
}

export async function updateAdminMenuApi(
  id: number,
  data: Partial<AdminMenuNode>,
) {
  return requestClient.put<AdminMenuNode>(`/system/menus/${id}`, data);
}

export async function deleteAdminMenuApi(id: number) {
  return requestClient.delete(`/system/menus/${id}`);
}

// --- 操作审计日志 ---
export async function listAuditLogsApi(params?: {
  action?: string;
  page?: number;
  pageSize?: number;
  targetType?: string;
  username?: string;
}) {
  return requestClient.get<{
    items: AuditLogItem[];
    page: number;
    pageSize: number;
    total: number;
  }>('/system/audit-logs', { params });
}
