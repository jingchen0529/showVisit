import { defineOverridesPreferences } from '@vben/preferences';

/**
 * 票务云端管理中心全局默认外观与功能配置。
 */
export const overridesPreferences = defineOverridesPreferences({
  app: {
    accessMode: 'backend',
    defaultAvatar: '/avatar.svg',
    defaultHomePath: '/dashboard/overview',
    enableCheckUpdates: false,
    enablePreferences: false,
    enableRefreshToken: true,
    locale: 'zh-CN',
    name: import.meta.env.VITE_APP_TITLE || '票务云端管理中心',
  },
  copyright: {
    companyName: '票务云端数据中心',
    companySiteLink: '',
    date: '2026',
    enable: false,
    settingShow: false,
  },
  logo: {
    enable: true,
    fit: 'contain',
    source: '/logo.svg',
  },
  sidebar: {
    width: 212,
  },
  theme: {
    mode: 'light',
    semiDarkSidebar: false,
  },
  widget: {
    fullscreen: true,
    globalSearch: true,
    languageToggle: false,
    lockScreen: false,
    notification: false,
    refresh: true,
    sidebarToggle: true,
    themeToggle: true,
    timezone: false,
  },
});
