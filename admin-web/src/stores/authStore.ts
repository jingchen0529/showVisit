import { create } from 'zustand';
import { authApi, type AdminUserInfo, type BackendMenuRoute } from '@/api/auth';
import { clearAuthTokens, getAccessToken, setAuthTokens } from '@/api/client';
import { queryClient } from '@/api/queryClient';

export interface FlatMenuItem {
  name: string;
  path: string;
  title: string;
  icon?: string;
  component: string;
  affixTab?: boolean;
  parents: Array<{ title: string; path: string }>;
}

function flattenMenus(
  routes: BackendMenuRoute[],
  parents: Array<{ title: string; path: string }> = [],
): FlatMenuItem[] {
  const result: FlatMenuItem[] = [];
  for (const r of routes) {
    const title = r.meta?.title || r.name;
    const hideChildren = Boolean(r.meta?.hideChildrenInMenu);
    if (r.children && r.children.length > 0) {
      const nextParents = hideChildren ? parents : [...parents, { title, path: r.path }];
      result.push(...flattenMenus(r.children, nextParents));
    } else if (r.path) {
      result.push({
        name: r.name,
        path: r.path,
        title,
        icon: r.meta?.icon,
        component: r.component,
        affixTab: Boolean(r.meta?.affixTab),
        parents,
      });
    }
  }
  return result;
}

interface AuthState {
  initialized: boolean;
  loading: boolean;
  user: AdminUserInfo | null;
  menus: BackendMenuRoute[];
  flatMenus: FlatMenuItem[];
  allowedPaths: Set<string>;
  permissions: Set<string>;
  login: (username: string, password: string) => Promise<AdminUserInfo>;
  bootstrap: () => Promise<boolean>;
  refreshContext: () => Promise<void>;
  logout: () => Promise<void>;
  hasPermission: (code?: string | string[]) => boolean;
  canAccessPath: (path: string) => boolean;
}

export const useAuthStore = create<AuthState>((set, get) => ({
  initialized: false,
  loading: false,
  user: null,
  menus: [],
  flatMenus: [],
  allowedPaths: new Set<string>(),
  permissions: new Set<string>(),

  login: async (username, password) => {
    set({ loading: true });
    try {
      queryClient.clear();
      const res = await authApi.login({ username, password });
      setAuthTokens(res.accessToken, res.refreshToken);
      await get().refreshContext();
      const user = get().user;
      if (!user) throw new Error('获取用户信息失败');
      return user;
    } finally {
      set({ loading: false });
    }
  },

  refreshContext: async () => {
    const [user, menus, codes] = await Promise.all([
      authApi.getUserInfo(),
      authApi.getMenuRoutes(),
      authApi.getAccessCodes(),
    ]);
    const flatMenus = flattenMenus(menus);
    const allowedPaths = new Set<string>(flatMenus.map((m) => m.path));
    set({
      initialized: true,
      user,
      menus,
      flatMenus,
      allowedPaths,
      permissions: new Set<string>(codes || user.permissions || []),
    });
  },

  bootstrap: async () => {
    const token = getAccessToken();
    if (!token) {
      set({
        initialized: true,
        user: null,
        menus: [],
        flatMenus: [],
        allowedPaths: new Set(),
        permissions: new Set(),
      });
      return false;
    }
    set({ loading: true });
    try {
      await get().refreshContext();
      return true;
    } catch {
      clearAuthTokens();
      set({
        initialized: true,
        user: null,
        menus: [],
        flatMenus: [],
        allowedPaths: new Set(),
        permissions: new Set(),
      });
      return false;
    } finally {
      set({ loading: false });
    }
  },

  logout: async () => {
    try {
      await authApi.logout();
    } catch {
      // ignore network error on logout
    } finally {
      clearAuthTokens();
      queryClient.clear();
      set({
        initialized: true,
        user: null,
        menus: [],
        flatMenus: [],
        allowedPaths: new Set(),
        permissions: new Set(),
      });
    }
  },

  hasPermission: (code) => {
    if (!code) return true;
    const { user, permissions } = get();
    if (!user) return false;
    if (user.isSuperuser) return true;
    if (Array.isArray(code)) {
      return code.some((c) => permissions.has(c));
    }
    return permissions.has(code);
  },

  canAccessPath: (path) => {
    const { user, allowedPaths } = get();
    if (!user) return false;
    if (path === '/profile' || path === '/403' || path === '/404') return true;
    if (user.isSuperuser) return true;
    return allowedPaths.has(path);
  },
}));
