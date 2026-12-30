import { useState } from 'react';
import { App, Button, Card, Col, Descriptions, Form, Input, Row, Tag } from 'antd';
import { LockOutlined } from '@ant-design/icons';
import { authApi } from '@/api/auth';
import { useAuthStore } from '@/stores/authStore';

export function ProfilePage() {
  const { message } = App.useApp();
  const user = useAuthStore((s) => s.user);
  const [form] = Form.useForm();
  const [saving, setSaving] = useState(false);

  const handleChangePassword = async (values: {
    oldPassword: string;
    newPassword: string;
    confirmPassword: string;
  }) => {
    setSaving(true);
    try {
      const res = await authApi.changePassword({
        oldPassword: values.oldPassword,
        newPassword: values.newPassword,
      });
      message.success(res.message);
      form.resetFields();
    } catch (err) {
      message.error(err instanceof Error ? err.message : '修改密码失败');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="admin-page">
      <div className="admin-page-head">
        <div className="admin-page-head-main">
          <div className="admin-page-title-row">
            <h1 className="admin-page-title">个人中心</h1>
          </div>
          <p className="admin-page-subtitle">
            查看当前账号档案、已授按钮权限清单并更新登录密码
          </p>
        </div>
      </div>

      <Row gutter={[16, 16]}>
        <Col xs={24} lg={14}>
          <Card title="账号档案与已授权限" className="page-card">
            <Descriptions column={1} bordered size="small">
              <Descriptions.Item label="用户名">{user?.username || '-'}</Descriptions.Item>
              <Descriptions.Item label="姓名">{user?.realName || '-'}</Descriptions.Item>
              <Descriptions.Item label="邮箱">{user?.email || '-'}</Descriptions.Item>
              <Descriptions.Item label="手机">
                <span className="tabular-nums">{user?.phone || '-'}</span>
              </Descriptions.Item>
              <Descriptions.Item label="角色">
                <div className="admin-tag-list">
                  {(user?.roleNames || []).map((r) => (
                    <Tag key={r} color="blue">
                      {r}
                    </Tag>
                  ))}
                  {user?.isSuperuser && <Tag color="gold">超级管理员</Tag>}
                </div>
              </Descriptions.Item>
              <Descriptions.Item label="备注">{user?.desc || '-'}</Descriptions.Item>
            </Descriptions>

            <div style={{ marginTop: 20 }}>
              <div style={{ fontWeight: 600, marginBottom: 10, fontSize: 13.5 }}>
                已获按钮 / 接口权限码（{user?.permissions?.length || 0} 项）
              </div>
              <div className="admin-tag-list">
                {(user?.permissions || []).map((code) => (
                  <Tag key={code} className="mono" style={{ fontSize: 11.5 }}>
                    {code}
                  </Tag>
                ))}
              </div>
            </div>
          </Card>
        </Col>

        <Col xs={24} lg={10}>
          <Card title="修改登录密码" className="page-card">
            <Form form={form} layout="vertical" onFinish={handleChangePassword}>
              <Form.Item
                name="oldPassword"
                label="当前原密码"
                rules={[{ required: true, message: '请输入当前原密码' }]}
              >
                <Input.Password prefix={<LockOutlined />} placeholder="请输入原密码" />
              </Form.Item>
              <Form.Item
                name="newPassword"
                label="新密码"
                rules={[
                  { required: true, message: '请输入新密码' },
                  { min: 6, message: '新密码长度至少 6 位' },
                ]}
              >
                <Input.Password prefix={<LockOutlined />} placeholder="至少 6 位字符" />
              </Form.Item>
              <Form.Item
                name="confirmPassword"
                label="确认新密码"
                dependencies={['newPassword']}
                rules={[
                  { required: true, message: '请再次输入新密码' },
                  ({ getFieldValue }) => ({
                    validator(_, value) {
                      if (!value || getFieldValue('newPassword') === value) {
                        return Promise.resolve();
                      }
                      return Promise.reject(new Error('两次输入的新密码不一致'));
                    },
                  }),
                ]}
              >
                <Input.Password prefix={<LockOutlined />} placeholder="再次确认新密码" />
              </Form.Item>
              <Button type="primary" htmlType="submit" loading={saving}>
                保存新密码
              </Button>
            </Form>
          </Card>
        </Col>
      </Row>
    </div>
  );
}
