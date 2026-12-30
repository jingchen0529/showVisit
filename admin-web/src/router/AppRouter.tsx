import { useEffect, type ReactNode } from 'react';
import { BrowserRouter, Navigate, Route, Routes, useLocation } from 'react-router-dom';
import { Spin } from 'antd';
import { AdminLayout } from '@/layouts/AdminLayout';
import { DashboardPage } from '@/pages/dashboard/DashboardPage';
import { ForbiddenPage, NotFoundPage } from '@/pages/fallback/FallbackPages';
import { LicensesPage } from '@/pages/license/LicensesPage';
import { LoginPage } from '@/pages/login/LoginPage';
import { ProfilePage } from '@/pages/profile/ProfilePage';
import { ReleasesPage } from '@/pages/release/ReleasesPage';
import { AuditLogsPage } from '@/pages/system/AuditLogsPage';
import { CaptchaPage } from '@/pages/system/CaptchaPage';
import { MenusPage } from '@/pages/system/MenusPage';
import { RolesPage } from '@/pages/system/RolesPage';
import { UsersPage } from '@/pages/system/UsersPage';
import { CitiesPage } from '@/pages/ticket/CitiesPage';
import { CrawlRunsPage } from '@/pages/ticket/CrawlRunsPage';
import { PlatformsPage } from '@/pages/ticket/PlatformsPage';
import { ShowsPage } from '@/pages/ticket/ShowsPage';
import { useAuthStore } from '@/stores/authStore';

function RequireAuth({ children }: { children: ReactNode }) {
  const location = useLocation();
  const initialized = useAuthStore((s) => s.initialized);
  const user = useAuthStore((s) => s.user);

  if (!initialized) {
    return (
      <div
        style={{
          minHeight: '100vh',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
        }}
      >
        <Spin size="large" description="正在加载权限上下文…" />
      </div>
    );
  }

  if (!user) {
    return <Navigate to="/login" state={{ from: location.pathname }} replace />;
  }

  return <>{children}</>;
}

function GuardedPage({ path, element }: { path: string; element: ReactNode }) {
  const canAccess = useAuthStore((s) => s.canAccessPath(path));
  return canAccess ? <>{element}</> : <ForbiddenPage />;
}

function HomeRedirect() {
  const homePath = useAuthStore((s) => s.user?.homePath || '/dashboard/overview');
  return <Navigate to={homePath} replace />;
}

export function AppRouter() {
  const bootstrap = useAuthStore((s) => s.bootstrap);

  useEffect(() => {
    void bootstrap();
  }, [bootstrap]);

  return (
    <BrowserRouter>
      <Routes>
        <Route path="/login" element={<LoginPage />} />

        <Route
          path="/"
          element={
            <RequireAuth>
              <AdminLayout />
            </RequireAuth>
          }
        >
          <Route index element={<HomeRedirect />} />
          <Route
            path="/dashboard/overview"
            element={<GuardedPage path="/dashboard/overview" element={<DashboardPage />} />}
          />
          <Route
            path="/ticket/shows"
            element={<GuardedPage path="/ticket/shows" element={<ShowsPage />} />}
          />
          <Route
            path="/ticket/crawl-runs"
            element={<GuardedPage path="/ticket/crawl-runs" element={<CrawlRunsPage />} />}
          />
          <Route
            path="/ticket/cities"
            element={<GuardedPage path="/ticket/cities" element={<CitiesPage />} />}
          />
          <Route
            path="/ticket/platforms"
            element={<GuardedPage path="/ticket/platforms" element={<PlatformsPage />} />}
          />
          <Route
            path="/release/list"
            element={<GuardedPage path="/release/list" element={<ReleasesPage />} />}
          />
          <Route
            path="/license/list"
            element={<GuardedPage path="/license/list" element={<LicensesPage />} />}
          />
          <Route
            path="/system/user"
            element={<GuardedPage path="/system/user" element={<UsersPage />} />}
          />
          <Route
            path="/system/role"
            element={<GuardedPage path="/system/role" element={<RolesPage />} />}
          />
          <Route
            path="/system/menu"
            element={<GuardedPage path="/system/menu" element={<MenusPage />} />}
          />
          <Route
            path="/system/audit"
            element={<GuardedPage path="/system/audit" element={<AuditLogsPage />} />}
          />
          <Route
            path="/system/captcha"
            element={<GuardedPage path="/system/captcha" element={<CaptchaPage />} />}
          />
          <Route
            path="/system/settings"
            element={<GuardedPage path="/system/captcha" element={<CaptchaPage />} />}
          />
          <Route path="/profile" element={<ProfilePage />} />
          <Route path="/403" element={<ForbiddenPage />} />
          <Route path="*" element={<NotFoundPage />} />
        </Route>
      </Routes>
    </BrowserRouter>
  );
}
