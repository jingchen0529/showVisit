import { QueryClientProvider } from '@tanstack/react-query';
import { App as AntdApp, ConfigProvider, theme } from 'antd';
import zhCN from 'antd/locale/zh_CN';
import { queryClient } from '@/api/queryClient';
import { AppRouter } from '@/router/AppRouter';
import { useUiStore } from '@/stores/uiStore';

export function App() {
  const themeMode = useUiStore((s) => s.themeMode);
  const isDark = themeMode === 'dark';

  return (
    <QueryClientProvider client={queryClient}>
      <ConfigProvider
        locale={zhCN}
        button={{ autoInsertSpace: false }}
        modal={{ centered: true }}
        theme={{
          cssVar: { key: 'daxi' },
          algorithm: isDark ? theme.darkAlgorithm : theme.defaultAlgorithm,
          token: {
            colorPrimary: isDark ? '#3b82f6' : '#2563eb',
            borderRadius: 8,
            fontSize: 13.5,
            controlHeight: 32,
            colorBgLayout: isDark ? '#0b1120' : '#f5f7fa',
            colorBgContainer: isDark ? '#141c2f' : '#ffffff',
            colorBorder: isDark ? '#263450' : '#dfe5ef',
            colorBorderSecondary: isDark ? '#1f2b42' : '#e8ecf2',
          },
          components: {
            Layout: {
              siderBg: isDark ? '#0b1120' : '#f5f7fa',
              headerBg: isDark ? '#141c2f' : '#ffffff',
              bodyBg: isDark ? '#0b1120' : '#f5f7fa',
            },
            Card: {
              headerHeight: 48,
              headerFontSize: 14.5,
            },
            Table: {
              headerBg: isDark ? '#182235' : '#f8fafc',
              headerColor: isDark ? '#cbd5e1' : '#334155',
              borderColor: isDark ? '#222e46' : '#e8ecf2',
              rowHoverBg: isDark ? 'rgba(59, 130, 246, 0.1)' : 'rgba(37, 99, 235, 0.04)',
            },
            Menu: {
              itemHeight: 38,
              itemMarginBlock: 3,
              itemMarginInline: 6,
              itemBorderRadius: 8,
              darkItemSelectedBg: 'rgba(59, 130, 246, 0.18)',
              darkItemSelectedColor: '#93c5fd',
            },
          },
        }}
      >
        <AntdApp>
          <AppRouter />
        </AntdApp>
      </ConfigProvider>
    </QueryClientProvider>
  );
}
