import { useEffect, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  App,
  Button,
  Card,
  Form,
  Input,
  Modal,
  Popconfirm,
  Select,
  Space,
  Switch,
  Table,
  Tag,
  Typography,
} from 'antd';
import {
  DeleteOutlined,
  EditOutlined,
  KeyOutlined,
  PlusOutlined,
  ReloadOutlined,
} from '@ant-design/icons';
import { systemApi, type SystemUserItem } from '@/api/system';
import { Permission, usePermission } from '@/components/Permission';
import { useAuthStore } from '@/stores/authStore';
import { fmtDateTime } from '@/utils/labels';

const { Text } = Typography;

export function UsersPage() {
  const { message } = App.useApp();
  const queryClient = useQueryClient();
  const currentUser = useAuthStore((s) => s.user);
  const canEdit = usePermission('system:user:edit');

  const [keyword, setKeyword] = useState('');
  const [status, setStatus] = useState<number | undefined>();
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);

  const [modalOpen, setModalOpen] = useState(false);
  const [editingUser, setEditingUser] = useState<SystemUserItem | null>(null);
  const [resetTarget, setResetTarget] = useState<SystemUserItem | null>(null);
  const [newPassword, setNewPassword] = useState('');

  const [form] = Form.useForm();

  useEffect(() => {
    if (!modalOpen) return;
    if (editingUser) {
      form.setFieldsValue({
        username: editingUser.username,
        realName: editingUser.realName,
        email: editingUser.email,
        phone: editingUser.phone,
        status: editingUser.status === 1,
        isSuperuser: editingUser.isSuperuser,
        remark: editingUser.remark,
        roleIds: editingUser.roleIds,
      });
    } else {
      form.resetFields();
      form.setFieldsValue({ status: true, isSuperuser: false, roleIds: [] });
    }
  }, [modalOpen, editingUser, form]);

  const usersQuery = useQuery({
    queryKey: ['system-users', keyword, status, page, pageSize],
    queryFn: () =>
      systemApi.listUsers({
        keyword: keyword || undefined,
        status,
        page,
        pageSize,
      }),
  });

  const roleOptionsQuery = useQuery({
    queryKey: ['system-role-options'],
    queryFn: systemApi.listRoleOptions,
  });

  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: ['system-users'] });
  };

  const handleSave = async (values: {
    username: string;
    password?: string;
    realName?: string;
    email?: string;
    phone?: string;
    status: boolean;
    isSuperuser?: boolean;
    remark?: string;
    roleIds?: number[];
  }) => {
    try {
      if (editingUser) {
        const res = await systemApi.updateUser(editingUser.id, {
          realName: values.realName,
          email: values.email,
          phone: values.phone,
          status: values.status ? 1 : 0,
          isSuperuser: values.isSuperuser,
          remark: values.remark,
          roleIds: values.roleIds || [],
        });
        message.success(res.message);
      } else {
        const res = await systemApi.createUser({
          username: values.username,
          password: values.password || '',
          realName: values.realName,
          email: values.email,
          phone: values.phone,
          status: values.status ? 1 : 0,
          isSuperuser: values.isSuperuser,
          remark: values.remark,
          roleIds: values.roleIds || [],
        });
        message.success(res.message);
      }
      setModalOpen(false);
      setEditingUser(null);
      form.resetFields();
      refresh();
    } catch (err) {
      message.error(err instanceof Error ? err.message : '保存管理员失败');
    }
  };

  const handleToggleStatus = async (user: SystemUserItem, enabled: boolean) => {
    try {
      const res = await systemApi.updateUser(user.id, { status: enabled ? 1 : 0 });
      message.success(res.message);
      refresh();
    } catch (err) {
      message.error(err instanceof Error ? err.message : '切换状态失败');
    }
  };

  const handleResetPassword = async () => {
    if (!resetTarget || newPassword.length < 6) {
      message.warning('新密码长度至少 6 位');
      return;
    }
    try {
      const res = await systemApi.resetUserPassword(resetTarget.id, newPassword);
      message.success(res.message);
      setResetTarget(null);
      setNewPassword('');
    } catch (err) {
      message.error(err instanceof Error ? err.message : '重置密码失败');
    }
  };

  const handleDelete = async (user: SystemUserItem) => {
    try {
      const res = await systemApi.deleteUser(user.id);
      message.success(res.message);
      refresh();
    } catch (err) {
      message.error(err instanceof Error ? err.message : '删除失败');
    }
  };

  return (
    <Card className="page-card">
      <div
        style={{
          display: 'flex',
          justifyContent: 'space-between',
          flexWrap: 'wrap',
          gap: 10,
          marginBottom: 14,
        }}
      >
        <Space wrap>
          <Input.Search
            allowClear
            placeholder="搜索用户名 / 姓名 / 邮箱 / 手机"
            style={{ width: 260 }}
            onSearch={(v) => {
              setKeyword(v.trim());
              setPage(1);
            }}
          />
          <Select
            allowClear
            placeholder="账号状态"
            style={{ width: 120 }}
            value={status}
            onChange={(v) => {
              setStatus(v);
              setPage(1);
            }}
            options={[
              { value: 1, label: '正常启用' },
              { value: 0, label: '已禁用' },
            ]}
          />
          <Button icon={<ReloadOutlined />} loading={usersQuery.isFetching} onClick={refresh}>
            刷新
          </Button>
        </Space>

        <Permission code="system:user:create">
          <Button
            type="primary"
            icon={<PlusOutlined />}
            onClick={() => {
              setEditingUser(null);
              setModalOpen(true);
            }}
          >
            新增管理员
          </Button>
        </Permission>
      </div>

      <Table
        rowKey="id"
        loading={usersQuery.isLoading}
        dataSource={usersQuery.data?.items || []}
        scroll={{ x: 960 }}
        pagination={{
          current: page,
          pageSize,
          total: usersQuery.data?.total || 0,
          showSizeChanger: true,
          showTotal: (t) => `共 ${t} 位管理员`,
          onChange: (p, ps) => {
            setPage(p);
            setPageSize(ps);
          },
        }}
        columns={[
          {
            title: '账号 / 姓名',
            width: 190,
            render: (_: unknown, r: SystemUserItem) => (
              <div>
                <Space size={6}>
                  <Text strong>{r.username}</Text>
                  {r.isSuperuser && <Tag color="gold">超管</Tag>}
                </Space>
                <div style={{ fontSize: 12, color: 'var(--daxi-text-muted)' }}>
                  {r.realName || '-'}
                </div>
              </div>
            ),
          },
          {
            title: '关联角色',
            dataIndex: 'roleNames',
            width: 200,
            render: (roles: string[]) =>
              roles?.length ? (
                <Space size={4} wrap>
                  {roles.map((name) => (
                    <Tag key={name} color="blue">
                      {name}
                    </Tag>
                  ))}
                </Space>
              ) : (
                <Text type="secondary">未分配角色</Text>
              ),
          },
          {
            title: '联系方式',
            width: 190,
            render: (_: unknown, r: SystemUserItem) => (
              <div style={{ fontSize: 12.5 }}>
                <div>{r.email || '-'}</div>
                <Text type="secondary">{r.phone || ''}</Text>
              </div>
            ),
          },
          {
            title: '状态',
            dataIndex: 'status',
            width: 90,
            render: (st: number, r: SystemUserItem) => (
              <Switch
                size="small"
                checked={st === 1}
                disabled={!canEdit || String(r.id) === currentUser?.userId}
                onChange={(checked) => handleToggleStatus(r, checked)}
              />
            ),
          },
          {
            title: '最近登录',
            dataIndex: 'lastLoginAt',
            width: 165,
            render: (v: string | null) => <span className="tabular-nums">{fmtDateTime(v)}</span>,
          },
          { title: '备注', dataIndex: 'remark', ellipsis: true, render: (v) => v || '-' },
          {
            title: '操作',
            fixed: 'right',
            width: 210,
            render: (_: unknown, r: SystemUserItem) => (
              <Space size={2}>
                <Permission code="system:user:edit">
                  <Button
                    size="small"
                    type="link"
                    icon={<EditOutlined />}
                    onClick={() => {
                      setEditingUser(r);
                      setModalOpen(true);
                    }}
                  >
                    编辑
                  </Button>
                </Permission>
                <Permission code="system:user:reset_password">
                  <Button
                    size="small"
                    type="link"
                    icon={<KeyOutlined />}
                    onClick={() => {
                      setResetTarget(r);
                      setNewPassword('');
                    }}
                  >
                    改密
                  </Button>
                </Permission>
                <Permission code="system:user:delete">
                  {!r.isSuperuser && String(r.id) !== currentUser?.userId && (
                    <Popconfirm
                      title={`确认删除管理员 ${r.username}？`}
                      onConfirm={() => handleDelete(r)}
                    >
                      <Button size="small" type="link" danger icon={<DeleteOutlined />} />
                    </Popconfirm>
                  )}
                </Permission>
              </Space>
            ),
          },
        ]}
      />

      <Modal
        title={editingUser ? `编辑管理员 · ${editingUser.username}` : '新增管理员账号'}
        open={modalOpen}
        onCancel={() => setModalOpen(false)}
        onOk={() => form.submit()}
        destroyOnHidden
      >
        <Form form={form} layout="vertical" onFinish={handleSave}>
          <Form.Item
            name="username"
            label="登录用户名"
            rules={[{ required: true, min: 2, message: '用户名至少 2 个字符' }]}
          >
            <Input disabled={editingUser !== null} placeholder="例如：ops_zhang" />
          </Form.Item>
          {editingUser === null && (
            <Form.Item
              name="password"
              label="初始密码"
              rules={[{ required: true, min: 6, message: '密码至少 6 位' }]}
            >
              <Input.Password placeholder="至少 6 位字符" />
            </Form.Item>
          )}
          <Form.Item name="realName" label="姓名 / 昵称">
            <Input />
          </Form.Item>
          <Form.Item name="roleIds" label="分配角色">
            <Select
              mode="multiple"
              placeholder="请选择一个或多个角色"
              options={(roleOptionsQuery.data || []).map((r) => ({
                value: r.id,
                label: `${r.name} (${r.code})`,
              }))}
            />
          </Form.Item>
          <Form.Item name="email" label="邮箱">
            <Input />
          </Form.Item>
          <Form.Item name="phone" label="手机号">
            <Input />
          </Form.Item>
          <Space size={24}>
            <Form.Item name="status" label="启用账号" valuePropName="checked">
              <Switch />
            </Form.Item>
            {currentUser?.isSuperuser && (
              <Form.Item name="isSuperuser" label="超级管理员" valuePropName="checked">
                <Switch />
              </Form.Item>
            )}
          </Space>
          <Form.Item name="remark" label="备注">
            <Input.TextArea rows={2} />
          </Form.Item>
        </Form>
      </Modal>

      <Modal
        title={`重置密码 · ${resetTarget?.username || ''}`}
        open={resetTarget !== null}
        onCancel={() => setResetTarget(null)}
        onOk={handleResetPassword}
        destroyOnHidden
      >
        <Input.Password
          placeholder="请输入至少 6 位新密码"
          value={newPassword}
          onChange={(e) => setNewPassword(e.target.value)}
        />
      </Modal>
    </Card>
  );
}
