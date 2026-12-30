import { useEffect, useMemo } from 'react';
import { Outlet, useLocation, useNavigate } from 'react-router-dom';
import {
  Avatar,
  Breadcrumb,
  Button,
  Dropdown,
  Layout,
  Menu,
  Tabs,
  Tag,
  Tooltip,
  type MenuProps,
} from 'antd';
import {
  CloseOutlined,
  DatabaseOutlined,
  LogoutOutlined,
  MenuFoldOutlined,
  MenuUnfoldOutlined,
  MoonOutlined,
  ReloadOutlined,
  SunOutlined,
  UserOutlined,
} from '@ant-design/icons';
import type { BackendMenuRoute } from '@/api/auth';
import { renderMenuIcon } from '@/components/IconRenderer';
import { useAuthStore } from '@/stores/authStore';
import { useUiStore } from '@/stores/uiStore';

const { Header, Sider, Content } = Layout;

const CLIENT_OPS_ROOTS = new Set(['LicenseCenter', 'ReleaseCenter']);

function menuGroupKey(route: BackendMenuRoute): string {
  if (CLIENT_OPS_ROOTS.has(route.name)) return 'ClientOps';
  return route.name || route.path || 'default';
}

function buildAntdMenuItems(routes: BackendMenuRoute[]): MenuProps['items'] {
  const items: NonNullable<MenuProps['items']> = [];
  let prevGroup: string | null = null;

  const collectLeaves = (
    nodes: BackendMenuRoute[],
    inheritedIcon?: string,
  ): NonNullable<MenuProps['items']> => {
    const out: NonNullable<MenuProps['items']> = [];
    for (const r of nodes) {
      if (r.meta?.hideInMenu) continue;
      const icon = r.meta?.icon || inheritedIcon;
      const visibleChildren = (r.children || []).filter((c) => !c.meta?.hideInMenu);
      if (visibleChildren.length > 0) {
        out.push(...collectLeaves(visibleChildren, icon));
      } else if (r.path) {
        out.push({
          key: r.path,
          icon: renderMenuIcon(icon),
          label: r.meta?.title || r.name,
        });
      }
    }
    return out;
  };

  for (const root of routes) {
    if (root.meta?.hideInMenu) continue;
    const leaves = collectLeaves([root]);
    if (leaves.length === 0) continue;
    const group = menuGroupKey(root);
    if (prevGroup !== null && prevGroup !== group) {
      items.push({ type: 'divider' });
    }
    items.push(...leaves);
    prevGroup = group;
  }

  return items;
}

export function AdminLayout() {
  const location = useLocation();
  const navigate = useNavigate();

  const user = useAuthStore((s) => s.user);
  const menus = useAuthStore((s) => s.menus);
  const flatMenus = useAuthStore((s) => s.flatMenus);
  const logout = useAuthStore((s) => s.logout);

  const collapsed = useUiStore((s) => s.collapsed);
  const themeMode = useUiStore((s) => s.themeMode);
  const tabs = useUiStore((s) => s.tabs);
  const refreshKey = useUiStore((s) => s.refreshKey);
  const setCollapsed = useUiStore((s) => s.setCollapsed);
  const toggleTheme = useUiStore((s) => s.toggleTheme);
  const ensureTab = useUiStore((s) => s.ensureTab);
  const closeTab = useUiStore((s) => s.closeTab);
  const closeOtherTabs = useUiStore((s) => s.closeOtherTabs);
  const resetTabs = useUiStore((s) => s.resetTabs);
  const bumpRefresh = useUiStore((s) => s.bumpRefresh);

  const menuItems = useMemo(() => buildAntdMenuItems(menus), [menus]);

  const currentMenu = useMemo(
    () => flatMenus.find((m) => m.path === location.pathname),
    [flatMenus, location.pathname],
  );

  // 初始化固定页签（如数据总览）并随路由切换自动记录页签
  useEffect(() => {
    for (const m of flatMenus) {
      if (m.affixTab) {
        ensureTab({ path: m.path, title: m.title, closable: false });
      }
    }
  }, [flatMenus, ensureTab]);

  useEffect(() => {
    if (currentMenu) {
      ensureTab({
        path: currentMenu.path,
        title: currentMenu.title,
        closable: !currentMenu.affixTab,
      });
    } else if (location.pathname === '/profile') {
      ensureTab({ path: '/profile', title: '个人中心', closable: true });
    }
  }, [currentMenu, location.pathname, ensureTab]);

  const defaultOpenKeys = useMemo(() => {
    if (!currentMenu) return [];
    return currentMenu.parents.map((p) => p.path).filter(Boolean);
  }, [currentMenu]);

  const breadcrumbItems = useMemo(() => {
    if (location.pathname === '/profile') {
      return [{ title: '个人中心' }];
    }
    if (!currentMenu) {
      return [{ title: '工作台' }];
    }
    return [
      ...currentMenu.parents.map((p) => ({ title: p.title })),
      { title: currentMenu.title },
    ];
  }, [currentMenu, location.pathname]);

  const userDropdownItems: MenuProps['items'] = [
    {
      key: 'profile',
      icon: <UserOutlined />,
      label: '个人中心与密码',
      onClick: () => navigate('/profile'),
    },
    { type: 'divider' },
    {
      key: 'logout',
      icon: <LogoutOutlined />,
      danger: true,
      label: '退出登录',
      onClick: async () => {
        resetTabs();
        await logout();
        navigate('/login', { replace: true });
      },
    },
  ];

  const handleTabEdit = (
    targetKey: React.MouseEvent | React.KeyboardEvent | string,
    action: 'add' | 'remove',
  ) => {
    if (action === 'remove' && typeof targetKey === 'string') {
      const next = closeTab(targetKey);
      if (targetKey === location.pathname && next) {
        navigate(next);
      }
    }
  };

  return (
    <Layout style={{ minHeight: '100vh' }}>
      <Sider
        className="admin-shell-sider"
        collapsible
        trigger={null}
        collapsed={collapsed}
        breakpoint="lg"
        onCollapse={setCollapsed}
        width={232}
        collapsedWidth={68}
        style={{
          position: 'sticky',
          top: 0,
          height: '100vh',
          overflow: 'auto',
          zIndex: 30,
        }}
      >
        <div
          className="admin-brand"
          style={{ cursor: 'pointer' }}
          onClick={() => navigate(user?.homePath || '/dashboard/overview')}
        >
          <span className="admin-brand-mark">
            <DatabaseOutlined />
          </span>
          {!collapsed && <div className="admin-brand-title">采集平台</div>}
        </div>

        <Menu
          theme={themeMode === 'dark' ? 'dark' : 'light'}
          mode="inline"
          selectedKeys={[location.pathname]}
          defaultOpenKeys={defaultOpenKeys}
          items={menuItems}
          onClick={({ key }) => {
            if (key.startsWith('/')) {
              navigate(key);
            }
          }}
          style={{ borderInlineEnd: 0, padding: '8px 6px' }}
        />
      </Sider>

      <Layout>
        <Header className="admin-header">
          <div className="admin-header-left">
            <Button
              type="text"
              className="admin-header-icon-btn"
              icon={collapsed ? <MenuUnfoldOutlined /> : <MenuFoldOutlined />}
              onClick={() => setCollapsed(!collapsed)}
            />
            <Breadcrumb items={breadcrumbItems} />
          </div>

          <div className="admin-header-right">
            <Tooltip title="刷新当前页面">
              <Button
                type="text"
                className="admin-header-icon-btn"
                icon={<ReloadOutlined />}
                onClick={bumpRefresh}
              />
            </Tooltip>
            <Tooltip title={themeMode === 'dark' ? '切换浅色模式' : '切换暗色模式'}>
              <Button
                type="text"
                className="admin-header-icon-btn"
                icon={themeMode === 'dark' ? <SunOutlined /> : <MoonOutlined />}
                onClick={toggleTheme}
              />
            </Tooltip>
            <Dropdown menu={{ items: userDropdownItems }} placement="bottomRight">
              <div className="admin-account-trigger">
                <Avatar
                  size={28}
                  style={{ backgroundColor: 'var(--daxi-accent)', fontWeight: 600, fontSize: 13 }}
                >
                  {(user?.realName || user?.username || 'A').slice(0, 1).toUpperCase()}
                </Avatar>
                <span className="admin-account-name">
                  {user?.realName || user?.username}
                </span>
                {user?.isSuperuser && (
                  <Tag color="gold" style={{ marginInlineEnd: 0 }}>
                    超管
                  </Tag>
                )}
              </div>
            </Dropdown>
          </div>
        </Header>

        {tabs.length > 0 && (
          <div className="admin-tabs-bar">
            <Tabs
              type="editable-card"
              hideAdd
              size="small"
              activeKey={location.pathname}
              onChange={(key) => navigate(key)}
              onEdit={handleTabEdit}
              items={tabs.map((t) => ({
                key: t.path,
                label: t.title,
                closable: t.closable,
              }))}
            />
            {tabs.length > 1 && (
              <Tooltip title="关闭其他页签">
                <Button
                  size="small"
                  type="text"
                  className="admin-tabs-close-all"
                  icon={<CloseOutlined />}
                  onClick={() => closeOtherTabs(location.pathname)}
                />
              </Tooltip>
            )}
          </div>
        )}

        <Content className="admin-content">
          <div key={`${location.pathname}-${refreshKey}`}>
            <Outlet />
          </div>
        </Content>
      </Layout>
    </Layout>
  );
}
