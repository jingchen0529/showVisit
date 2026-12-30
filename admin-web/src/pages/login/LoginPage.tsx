import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { App, Button, Card, Form, Input, Space, Typography } from 'antd';
import { DatabaseOutlined, LockOutlined, SafetyCertificateOutlined, UserOutlined } from '@ant-design/icons';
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
    <div
      style={{
        minHeight: '100vh',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        padding: 24,
        background:
          'radial-gradient(circle at 18% 20%, rgba(37,99,235,0.14), transparent 42%), radial-gradient(circle at 82% 80%, rgba(14,165,233,0.12), transparent 40%), var(--daxi-bg)',
      }}
    >
      <Card
        style={{
          width: '100%',
          maxWidth: 420,
          borderRadius: 14,
          boxShadow: '0 20px 50px rgba(15, 23, 42, 0.08)',
        }}
        styles={{ body: { padding: '36px 32px 30px' } }}
      >
        <Space orientation="vertical" size={6} style={{ width: '100%', marginBottom: 28 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            <span className="admin-brand-mark" style={{ width: 38, height: 38, fontSize: 17 }}>
              <DatabaseOutlined />
            </span>
            <div>
              <Title level={4} style={{ margin: 0 }}>
                采集平台
              </Title>
              <Text type="secondary" style={{ fontSize: 12.5 }}>
                演出数据 · 版本发布 · 一机一密授权 · RBAC 权限中心
              </Text>
            </div>
          </div>
        </Space>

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
              prefix={<UserOutlined style={{ color: '#94a3b8' }} />}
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
              prefix={<LockOutlined style={{ color: '#94a3b8' }} />}
              placeholder="请输入密码"
              autoComplete="current-password"
            />
          </Form.Item>

          <Form.Item style={{ marginTop: 20, marginBottom: 12 }}>
            <Button type="primary" htmlType="submit" block loading={submitting}>
              登录管理控制台
            </Button>
          </Form.Item>
        </Form>

        <div
          style={{
            marginTop: 12,
            paddingTop: 14,
            borderTop: '1px solid var(--daxi-border)',
            display: 'flex',
            alignItems: 'center',
            gap: 6,
            fontSize: 12,
            color: 'var(--daxi-text-muted)',
          }}
        >
          <SafetyCertificateOutlined />
          <span>全站操作受 RBAC 菜单/按钮权限控制并记录审计日志</span>
        </div>
      </Card>
    </div>
  );
}
