import { useEffect, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  App,
  Button,
  Card,
  Col,
  Empty,
  Form,
  Input,
  Modal,
  Popconfirm,
  Row,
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
  SearchOutlined,
  UndoOutlined,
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

  const [keywordInput, setKeywordInput] = useState('');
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
    void queryClient.invalidateQueries({ queryKey: ['system-users'] });
  };

  const activeFilterCount = (keyword ? 1 : 0) + (status !== undefined ? 1 : 0);

  const handleReset = () => {
    setKeywordInput('');
    setKeyword('');
    setStatus(undefined);
    setPage(1);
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

  const totalCount = usersQuery.data?.total ?? 0;

  return (
    <div className="admin-page">
      <div className="admin-page-head">
        <div className="admin-page-head-main">
          <div className="admin-page-title-row">
            <h1 className="admin-page-title">账号管理</h1>
            <span className="admin-page-count-pill tabular-nums">
              共 {totalCount.toLocaleString()} 位
            </span>
          </div>
          <p className="admin-page-subtitle">
            管理后台操作账号、角色分配、启停状态与登录密码重置
          </p>
        </div>

        <div className="admin-page-head-actions">
          <Button icon={<ReloadOutlined />} loading={usersQuery.isFetching} onClick={refresh}>
            刷新
          </Button>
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
      </div>

      <Card className="page-card admin-table-card">
        <div className="admin-toolbar-strip">
          <div className="admin-toolbar-filters">
            <Space.Compact style={{ width: 280, maxWidth: '100%' }}>
              <Input
                allowClear
                prefix={<SearchOutlined className="admin-search-icon" />}
                placeholder="搜索用户名 / 姓名 / 邮箱 / 手机"
                value={keywordInput}
                onChange={(e) => {
                  const v = e.target.value;
                  setKeywordInput(v);
                  if (!v) {
                    setKeyword('');
                    setPage(1);
                  }
                }}
                onPressEnter={() => {
                  setKeyword(keywordInput.trim());
                  setPage(1);
                }}
              />
              <Button
                onClick={() => {
                  setKeyword(keywordInput.trim());
                  setPage(1);
                }}
              >
                搜索
              </Button>
            </Space.Compact>

            <Select
              allowClear
              placeholder="全部账号状态"
              style={{ width: 140 }}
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
          </div>

          <div className="admin-toolbar-actions">
            <Button
              icon={<UndoOutlined />}
              disabled={activeFilterCount === 0}
              className={`show-reset-btn${activeFilterCount > 0 ? ' is-active' : ''}`}
              onClick={handleReset}
            >
              重置{activeFilterCount > 0 ? ` (${activeFilterCount})` : ''}
            </Button>
          </div>
        </div>

        <Table
          className="admin-table"
          rowKey="id"
          size="small"
          loading={usersQuery.isLoading}
          dataSource={usersQuery.data?.items || []}
          scroll={{ x: 1030 }}
          locale={{
            emptyText: (
              <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无符合条件的管理员账号" />
            ),
          }}
          pagination={{
            current: page,
            pageSize,
            total: totalCount,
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
              width: 170,
              render: (_: unknown, r: SystemUserItem) => (
                <div className="table-cell-stack">
                  <div className="table-cell-primary">
                    <span>{r.username}</span>
                    {r.isSuperuser && <Tag color="gold">超管</Tag>}
                  </div>
                  <span className="table-cell-sub">{r.realName || '-'}</span>
                </div>
              ),
            },
            {
              title: '关联角色',
              dataIndex: 'roleNames',
              width: 170,
              render: (roles: string[]) =>
                roles?.length ? (
                  <div className="admin-tag-list">
                    {roles.map((name) => (
                      <Tag key={name} color="blue">
                        {name}
                      </Tag>
                    ))}
                  </div>
                ) : (
                  <Text type="secondary">未分配角色</Text>
                ),
            },
            {
              title: '联系方式',
              width: 170,
              render: (_: unknown, r: SystemUserItem) => (
                <div className="table-cell-stack">
                  <span>{r.email || '-'}</span>
                  {r.phone && <span className="table-cell-sub tabular-nums">{r.phone}</span>}
                </div>
              ),
            },
            {
              title: '状态',
              dataIndex: 'status',
              width: 84,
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
              width: 168,
              render: (v: string | null) => <span className="tabular-nums">{fmtDateTime(v)}</span>,
            },
            { title: '备注', dataIndex: 'remark', ellipsis: true, render: (v) => v || '-' },
            {
              title: '操作',
              width: 205,
              render: (_: unknown, r: SystemUserItem) => (
                <div className="table-actions">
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
                </div>
              ),
            },
          ]}
        />
      </Card>

      <Modal
        title={editingUser ? `编辑管理员 · ${editingUser.username}` : '新增管理员账号'}
        open={modalOpen}
        width={540}
        onCancel={() => setModalOpen(false)}
        onOk={() => form.submit()}
        destroyOnHidden
      >
        <Form form={form} layout="vertical" onFinish={handleSave} style={{ marginTop: 8 }}>
          <Row gutter={16}>
            <Col xs={24} sm={12}>
              <Form.Item
                name="username"
                label="登录用户名"
                rules={[{ required: true, min: 2, message: '用户名至少 2 个字符' }]}
              >
                <Input disabled={editingUser !== null} placeholder="例如：ops_zhang" />
              </Form.Item>
            </Col>
            <Col xs={24} sm={12}>
              <Form.Item name="realName" label="姓名 / 昵称">
                <Input placeholder="例如：张运营" />
              </Form.Item>
            </Col>
          </Row>

          {editingUser === null && (
            <Form.Item
              name="password"
              label="初始密码"
              rules={[{ required: true, min: 6, message: '密码至少 6 位' }]}
            >
              <Input.Password placeholder="至少 6 位字符" />
            </Form.Item>
          )}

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

          <Row gutter={16}>
            <Col xs={24} sm={12}>
              <Form.Item name="email" label="邮箱">
                <Input placeholder="可选" />
              </Form.Item>
            </Col>
            <Col xs={24} sm={12}>
              <Form.Item name="phone" label="手机号">
                <Input placeholder="可选" />
              </Form.Item>
            </Col>
          </Row>

          <div className="admin-form-switch-row">
            <Form.Item name="status" label="启用账号" valuePropName="checked">
              <Switch />
            </Form.Item>
            {currentUser?.isSuperuser && (
              <Form.Item name="isSuperuser" label="超级管理员" valuePropName="checked">
                <Switch />
              </Form.Item>
            )}
          </div>

          <Form.Item name="remark" label="备注" style={{ marginBottom: 0 }}>
            <Input.TextArea rows={2} placeholder="可选填写账号用途说明" />
          </Form.Item>
        </Form>
      </Modal>

      <Modal
        title={`重置密码 · ${resetTarget?.username || ''}`}
        open={resetTarget !== null}
        width={420}
        onCancel={() => setResetTarget(null)}
        onOk={handleResetPassword}
        destroyOnHidden
      >
        <div style={{ display: 'flex', flexDirection: 'column', gap: 8, marginTop: 8 }}>
          <Text type="secondary" style={{ fontSize: 12.5 }}>
            重置后立即生效，该管理员需使用新密码重新登录。
          </Text>
          <Input.Password
            placeholder="请输入至少 6 位新密码"
            value={newPassword}
            onChange={(e) => setNewPassword(e.target.value)}
          />
        </div>
      </Modal>
    </div>
  );
}
