import { create } from 'zustand';

export interface WorkspaceTab {
  path: string;
  title: string;
  closable: boolean;
}

type ThemeMode = 'light' | 'dark';

const THEME_STORAGE_KEY = 'daxi_admin_theme';

function loadInitialTheme(): ThemeMode {
  const saved = localStorage.getItem(THEME_STORAGE_KEY);
  const mode: ThemeMode = saved === 'dark' ? 'dark' : 'light';
  document.documentElement.setAttribute('data-theme', mode);
  return mode;
}

interface UiState {
  collapsed: boolean;
  themeMode: ThemeMode;
  tabs: WorkspaceTab[];
  refreshKey: number;
  toggleCollapsed: () => void;
  toggleTheme: () => void;
  ensureTab: (tab: WorkspaceTab) => void;
  closeTab: (path: string) => string | null;
  closeOtherTabs: (keepPath: string) => void;
  resetTabs: () => void;
  bumpRefresh: () => void;
}

export const useUiStore = create<UiState>((set, get) => ({
  collapsed: false,
  themeMode: loadInitialTheme(),
  tabs: [],
  refreshKey: 0,

  toggleCollapsed: () => set((s) => ({ collapsed: !s.collapsed })),

  toggleTheme: () =>
    set((s) => {
      const next: ThemeMode = s.themeMode === 'light' ? 'dark' : 'light';
      localStorage.setItem(THEME_STORAGE_KEY, next);
      document.documentElement.setAttribute('data-theme', next);
      return { themeMode: next };
    }),

  ensureTab: (tab) =>
    set((s) => {
      const exists = s.tabs.find((t) => t.path === tab.path);
      if (exists) {
        if (exists.title !== tab.title) {
          return {
            tabs: s.tabs.map((t) => (t.path === tab.path ? { ...t, title: tab.title } : t)),
          };
        }
        return s;
      }
      return { tabs: [...s.tabs, tab] };
    }),

  closeTab: (path) => {
    const { tabs } = get();
    const idx = tabs.findIndex((t) => t.path === path);
    if (idx === -1) return null;
    const target = tabs[idx];
    if (!target.closable) return null;
    const nextTabs = tabs.filter((t) => t.path !== path);
    set({ tabs: nextTabs });
    const fallback = nextTabs[idx - 1] || nextTabs[idx] || nextTabs[0];
    return fallback?.path || null;
  },

  closeOtherTabs: (keepPath) =>
    set((s) => ({
      tabs: s.tabs.filter((t) => !t.closable || t.path === keepPath),
    })),

  resetTabs: () => set({ tabs: [] }),

  bumpRefresh: () => set((s) => ({ refreshKey: s.refreshKey + 1 })),
}));
