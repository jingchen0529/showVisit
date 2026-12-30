import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { App, Button, Card, Form, Input, Typography } from 'antd';
import {
  DatabaseOutlined,
  LockOutlined,
  SafetyCertificateOutlined,
  UserOutlined,
} from '@ant-design/icons';
import { useAuthStore } from '@/stores/authStore';

const { Title, Text } = Typography;

export function LoginPage() {
  const navigate = useNavigate();
  const { message } = App.useApp();
  const login = useAuthStore((s) => s.login);
  const [submitting, setSubmitting] = useState(false);

  const handleFinish = async (values: { username: string; password: string }) => {
    setSubmitting(true);
    try {
      const user = await login(values.username, values.password);
      message.success(`欢迎回来，${user.realName || user.username}`);
      navigate(user.homePath || '/dashboard/overview', { replace: true });
    } catch (err) {
      message.error(err instanceof Error ? err.message : '登录失败，请检查账号密码');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="admin-login-shell">
      <Card className="admin-login-card" styles={{ body: { padding: '34px 32px 28px' } }}>
        <div className="admin-login-brand">
          <span className="admin-brand-mark" style={{ width: 40, height: 40, fontSize: 18 }}>
            <DatabaseOutlined />
          </span>
          <div>
            <Title level={4} style={{ margin: 0, lineHeight: 1.3 }}>
              采集平台
            </Title>
            <Text type="secondary" style={{ fontSize: 12.5 }}>
              演出数据 · 版本发布 · 一机一密授权 · RBAC 权限中心
            </Text>
          </div>
        </div>

        <Form
          layout="vertical"
          size="large"
          onFinish={handleFinish}
          initialValues={{ username: '', password: '' }}
        >
          <Form.Item
            name="username"
            label="管理员账号"
            rules={[{ required: true, message: '请输入管理员用户名' }]}
          >
            <Input
              prefix={<UserOutlined className="admin-search-icon" />}
              placeholder="请输入用户名"
              autoComplete="username"
              autoFocus
            />
          </Form.Item>

          <Form.Item
            name="password"
            label="登录密码"
            rules={[{ required: true, message: '请输入登录密码' }]}
          >
            <Input.Password
              prefix={<LockOutlined className="admin-search-icon" />}
              placeholder="请输入密码"
              autoComplete="current-password"
            />
          </Form.Item>

          <Form.Item style={{ marginTop: 22, marginBottom: 10 }}>
            <Button type="primary" htmlType="submit" block loading={submitting}>
              登录管理控制台
            </Button>
          </Form.Item>
        </Form>

        <div className="admin-login-footer">
          <SafetyCertificateOutlined />
          <span>全站操作受 RBAC 菜单/按钮权限控制并记录审计日志</span>
        </div>
      </Card>
    </div>
  );
}
