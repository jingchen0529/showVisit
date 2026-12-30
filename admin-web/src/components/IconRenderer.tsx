import type { ReactNode } from 'react';
import {
  ApartmentOutlined,
  AppstoreOutlined,
  AuditOutlined,
  CloudUploadOutlined,
  DashboardOutlined,
  DatabaseOutlined,
  EnvironmentOutlined,
  HistoryOutlined,
  KeyOutlined,
  LineChartOutlined,
  RocketOutlined,
  SafetyCertificateOutlined,
  SafetyOutlined,
  SettingOutlined,
  SlidersOutlined,
  TagsOutlined,
  TeamOutlined,
} from '@ant-design/icons';

const ICON_MAP: Record<string, ReactNode> = {
  'lucide:layout-dashboard': <DashboardOutlined />,
  'lucide:activity': <LineChartOutlined />,
  'lucide:ticket': <TagsOutlined />,
  'lucide:database': <DatabaseOutlined />,
  'lucide:history': <HistoryOutlined />,
  'lucide:layers-3': <AppstoreOutlined />,
  'lucide:map-pin': <EnvironmentOutlined />,
  'lucide:package-check': <CloudUploadOutlined />,
  'lucide:rocket': <RocketOutlined />,
  'lucide:key-round': <KeyOutlined />,
  'lucide:shield-check': <SafetyCertificateOutlined />,
  'lucide:settings': <SettingOutlined />,
  'lucide:badge-check': <SlidersOutlined />,
  'lucide:users': <TeamOutlined />,
  'lucide:shield': <SafetyOutlined />,
  'lucide:list-tree': <ApartmentOutlined />,
  'lucide:file-clock': <AuditOutlined />,
};

export function renderMenuIcon(iconName?: string): ReactNode {
  if (!iconName) return <AppstoreOutlined />;
  return ICON_MAP[iconName] || <AppstoreOutlined />;
}
