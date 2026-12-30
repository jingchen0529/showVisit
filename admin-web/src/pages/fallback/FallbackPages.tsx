import { Button, Card, Result } from 'antd';
import { useNavigate } from 'react-router-dom';
import { useAuthStore } from '@/stores/authStore';

export function ForbiddenPage() {
  const navigate = useNavigate();
  const homePath = useAuthStore((s) => s.user?.homePath || '/dashboard/overview');
  return (
    <Card className="page-card admin-fallback-card">
      <Result
        status="403"
        title="403 · 暂无访问权限"
        subTitle="当前账号所属角色未分配该页面权限，如需开通请联系超级管理员在「角色权限」中授权。"
        extra={
          <Button type="primary" onClick={() => navigate(homePath, { replace: true })}>
            返回工作台首页
          </Button>
        }
      />
    </Card>
  );
}

export function NotFoundPage() {
  const navigate = useNavigate();
  const homePath = useAuthStore((s) => s.user?.homePath || '/dashboard/overview');
  return (
    <Card className="page-card admin-fallback-card">
      <Result
        status="404"
        title="404 · 页面不存在"
        subTitle="访问的路由未在菜单权限表中注册或路径有误。"
        extra={
          <Button type="primary" onClick={() => navigate(homePath, { replace: true })}>
            返回工作台首页
          </Button>
        }
      />
    </Card>
  );
}
