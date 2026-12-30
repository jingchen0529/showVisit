import { useEffect, useMemo, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  App,
  Button,
  Card,
  Col,
  Drawer,
  Empty,
  Form,
  Input,
  Popconfirm,
  Row,
  Space,
  Switch,
  Table,
  Tag,
  Tree,
  Typography,
} from 'antd';
import type { DataNode } from 'antd/es/tree';
import {
  DeleteOutlined,
  EditOutlined,
  PlusOutlined,
  ReloadOutlined,
  SafetyOutlined,
  SearchOutlined,
  UndoOutlined,
} from '@ant-design/icons';
import { systemApi, type SystemMenuNode, type SystemRoleItem } from '@/api/system';
import { Permission } from '@/components/Permission';
import { useAuthStore } from '@/stores/authStore';
import { ROLE_TYPE_LABELS, fmtDateTime } from '@/utils/labels';

const { Text } = Typography;

const MENU_TYPE_TAG: Record<string, { color: string; text: string }> = {
  catalog: { color: 'blue', text: '目录' },
  menu: { color: 'green', text: '页面' },
  button: { color: 'orange', text: '按钮' },
};

function convertToTreeData(nodes: SystemMenuNode[]): DataNode[] {
  return nodes.map((n) => {
    const tag = MENU_TYPE_TAG[n.type] || { color: 'default', text: n.type };
    return {
      key: n.id,
      title: (
        <Space size={6}>
          <Tag color={tag.color} style={{ fontSize: 11, marginInlineEnd: 0 }}>
            {tag.text}
          </Tag>
          <span>{n.title}</span>
          {n.authCode && (
            <Text type="secondary" className="mono" style={{ fontSize: 11.5 }}>
              {n.authCode}
            </Text>
          )}
        </Space>
      ),
      children: n.children ? convertToTreeData(n.children) : undefined,
    };
  });
}

function collectAllNodeIds(nodes: SystemMenuNode[]): number[] {
  const ids: number[] = [];
  for (const n of nodes) {
    ids.push(n.id);
    if (n.children) ids.push(...collectAllNodeIds(n.children));
  }
  return ids;
}

export function RolesPage() {
  const { message } = App.useApp();
  const queryClient = useQueryClient();
  const refreshAuthContext = useAuthStore((s) => s.refreshContext);

  const [keywordInput, setKeywordInput] = useState('');
  const [keyword, setKeyword] = useState('');
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [editingRole, setEditingRole] = useState<SystemRoleItem | null>(null);
  const [checkedMenuIds, setCheckedMenuIds] = useState<number[]>([]);
  const [saving, setSaving] = useState(false);
  const [form] = Form.useForm();

  const rolesQuery = useQuery({
    queryKey: ['system-roles', keyword],
    queryFn: () => systemApi.listRoles({ keyword: keyword || undefined }),
  });

  const menuTreeQuery = useQuery({
    queryKey: ['system-menu-tree-roles'],
    queryFn: systemApi.getMenuTreeForRoles,
  });

  const treeData = useMemo(
    () => convertToTreeData(menuTreeQuery.data || []),
    [menuTreeQuery.data],
  );
  const allMenuIds = useMemo(
    () => collectAllNodeIds(menuTreeQuery.data || []),
    [menuTreeQuery.data],
  );

  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: ['system-roles'] });
    void queryClient.invalidateQueries({ queryKey: ['system-role-options'] });
  };

  const openCreate = () => {
    setEditingRole(null);
    setCheckedMenuIds([]);
    setDrawerOpen(true);
  };

  const openEdit = (role: SystemRoleItem) => {
    setEditingRole(role);
    setCheckedMenuIds(role.menuIds || []);
    setDrawerOpen(true);
  };

  useEffect(() => {
    if (!drawerOpen) return;
    if (editingRole) {
      form.setFieldsValue({
        code: editingRole.code,
        name: editingRole.name,
        status: editingRole.status === 1,
        remark: editingRole.remark,
      });
    } else {
      form.resetFields();
      form.setFieldsValue({ status: true });
    }
  }, [drawerOpen, editingRole, form]);

  const handleSave = async (values: {
    code: string;
    name: string;
    status: boolean;
    remark?: string;
  }) => {
    setSaving(true);
    try {
      if (editingRole) {
        const res = await systemApi.updateRole(editingRole.id, {
          name: values.name,
          status: values.status ? 1 : 0,
          remark: values.remark,
          menuIds: checkedMenuIds,
        });
        message.success(res.message);
      } else {
        const res = await systemApi.createRole({
          code: values.code,
          name: values.name,
          status: values.status ? 1 : 0,
          remark: values.remark,
          menuIds: checkedMenuIds,
        });
        message.success(res.message);
      }
      setDrawerOpen(false);
      refresh();
      await refreshAuthContext();
    } catch (err) {
      message.error(err instanceof Error ? err.message : '保存角色失败');
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async (role: SystemRoleItem) => {
    try {
      const res = await systemApi.deleteRole(role.id);
      message.success(res.message);
      refresh();
    } catch (err) {
      message.error(err instanceof Error ? err.message : '删除失败');
    }
  };

  const roleItems = rolesQuery.data?.items || [];

  return (
    <div className="admin-page">
      <div className="admin-page-head">
        <div className="admin-page-head-main">
          <div className="admin-page-title-row">
            <h1 className="admin-page-title">角色权限</h1>
            <span className="admin-page-count-pill tabular-nums">共 {roleItems.length} 个角色</span>
          </div>
          <p className="admin-page-subtitle">
            通过 RBAC 角色矩阵配置各岗位的页面访问范围与按钮/接口操作权限
          </p>
        </div>

        <div className="admin-page-head-actions">
          <Button icon={<ReloadOutlined />} loading={rolesQuery.isFetching} onClick={refresh}>
            刷新
          </Button>
          <Permission code="system:role:create">
            <Button type="primary" icon={<PlusOutlined />} onClick={openCreate}>
              新增角色
            </Button>
          </Permission>
        </div>
      </div>

      <Card className="page-card admin-table-card">
        <div className="admin-toolbar-strip">
          <div className="admin-toolbar-filters">
            <Space.Compact style={{ width: 268, maxWidth: '100%' }}>
              <Input
                allowClear
                prefix={<SearchOutlined className="admin-search-icon" />}
                placeholder="搜索角色名称或编码"
                value={keywordInput}
                onChange={(e) => {
                  const v = e.target.value;
                  setKeywordInput(v);
                  if (!v) setKeyword('');
                }}
                onPressEnter={() => setKeyword(keywordInput.trim())}
              />
              <Button onClick={() => setKeyword(keywordInput.trim())}>搜索</Button>
            </Space.Compact>
          </div>

          <div className="admin-toolbar-actions">
            <Button
              icon={<UndoOutlined />}
              disabled={!keyword}
              className={`show-reset-btn${keyword ? ' is-active' : ''}`}
              onClick={() => {
                setKeywordInput('');
                setKeyword('');
              }}
            >
              重置
            </Button>
          </div>
        </div>

        <Table
          className="admin-table"
          rowKey="id"
          size="small"
          loading={rolesQuery.isLoading}
          dataSource={roleItems}
          pagination={false}
          scroll={{ x: 960 }}
          locale={{
            emptyText: (
              <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无符合条件的角色记录" />
            ),
          }}
          columns={[
            {
              title: '角色名称 / 编码',
              width: 230,
              render: (_: unknown, r: SystemRoleItem) => (
                <div className="table-cell-stack">
                  <div className="table-cell-primary">
                    <span>{r.name}</span>
                    {ROLE_TYPE_LABELS[r.code] && (
                      <Tag color={ROLE_TYPE_LABELS[r.code].color}>
                        {ROLE_TYPE_LABELS[r.code].label}
                      </Tag>
                    )}
                  </div>
                  <span className="table-cell-sub mono">{r.code}</span>
                </div>
              ),
            },
            {
              title: '已授权限节点',
              width: 132,
              render: (_: unknown, r: SystemRoleItem) => (
                <Tag color="geekblue" className="tabular-nums">
                  {r.menuIds?.length || 0} 项权限
                </Tag>
              ),
            },
            {
              title: '绑定人数',
              dataIndex: 'userCount',
              width: 100,
              render: (v: number) => <span className="tabular-nums">{v} 人</span>,
            },
            {
              title: '状态',
              dataIndex: 'status',
              width: 90,
              render: (st: number) => (
                <Tag color={st === 1 ? 'green' : 'default'}>{st === 1 ? '启用' : '停用'}</Tag>
              ),
            },
            { title: '说明', dataIndex: 'remark', ellipsis: true, render: (v) => v || '-' },
            {
              title: '更新时间',
              dataIndex: 'updatedAt',
              width: 168,
              render: (v: string) => <span className="tabular-nums">{fmtDateTime(v)}</span>,
            },
            {
              title: '操作',
              width: 168,
              render: (_: unknown, r: SystemRoleItem) => (
                <div className="table-actions">
                  <Permission code="system:role:edit">
                    <Button
                      size="small"
                      type="link"
                      icon={<EditOutlined />}
                      onClick={() => openEdit(r)}
                    >
                      分配权限
                    </Button>
                  </Permission>
                  <Permission code="system:role:delete">
                    {r.code !== 'super_admin' && (
                      <Popconfirm
                        title={`确认删除角色 ${r.name}？`}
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

      <Drawer
        rootClassName="admin-drawer"
        title={
          <div className="admin-drawer-title">
            <span className="admin-drawer-title-main">
              {editingRole ? `角色与权限分配 · ${editingRole.name}` : '新增角色与权限分配'}
            </span>
            <span className="admin-drawer-title-sub">
              勾选目录、页面与操作按钮节点，保存后立即同步到在线账号权限上下文
            </span>
          </div>
        }
        size="min(600px, 96vw)"
        open={drawerOpen}
        onClose={() => setDrawerOpen(false)}
        footer={
          <div className="admin-drawer-footer">
            <Text type="secondary" style={{ fontSize: 12.5 }}>
              已勾选 <strong className="tabular-nums">{checkedMenuIds.length}</strong> /{' '}
              <span className="tabular-nums">{allMenuIds.length}</span> 项权限
            </Text>
            <Space size={8}>
              <Button onClick={() => setDrawerOpen(false)}>取消</Button>
              <Button type="primary" loading={saving} onClick={() => form.submit()}>
                保存角色与权限
              </Button>
            </Space>
          </div>
        }
      >
        <Form form={form} layout="vertical" onFinish={handleSave}>
          <div className="admin-form-section">
            <div className="admin-form-section-title">角色信息</div>
            <Row gutter={14}>
              <Col xs={24} sm={12}>
                <Form.Item
                  name="code"
                  label="角色标识编码"
                  rules={[
                    { required: true, min: 2, message: '请输入英文角色编码，如 release_manager' },
                  ]}
                >
                  <Input
                    className="mono"
                    disabled={editingRole !== null}
                    placeholder="例如：release_manager"
                  />
                </Form.Item>
              </Col>
              <Col xs={24} sm={12}>
                <Form.Item name="name" label="角色显示名称" rules={[{ required: true }]}>
                  <Input placeholder="例如：版本发布管理员" />
                </Form.Item>
              </Col>
            </Row>

            <div className="admin-form-switch-row">
              <Form.Item name="status" label="启用状态" valuePropName="checked">
                <Switch disabled={editingRole?.code === 'super_admin'} />
              </Form.Item>
            </div>

            <Form.Item name="remark" label="说明" style={{ marginBottom: 0 }}>
              <Input.TextArea rows={2} placeholder="可选填写该角色职责边界" />
            </Form.Item>
          </div>

          <div className="admin-drawer-section">
            <div className="admin-drawer-section-head">
              <h3 className="admin-drawer-section-title">
                <SafetyOutlined />
                <span>菜单与按钮权限矩阵</span>
              </h3>
              <Space size={6}>
                <Button size="small" onClick={() => setCheckedMenuIds(allMenuIds)}>
                  全选
                </Button>
                <Button size="small" onClick={() => setCheckedMenuIds([])}>
                  清空
                </Button>
              </Space>
            </div>

            <div className="admin-permission-box">
              <Tree
                checkable
                checkStrictly
                defaultExpandAll
                treeData={treeData}
                checkedKeys={checkedMenuIds}
                onCheck={(checked) => {
                  const arr = Array.isArray(checked) ? checked : checked.checked;
                  setCheckedMenuIds(arr.map(Number));
                }}
              />
            </div>
          </div>
        </Form>
      </Drawer>
    </div>
  );
}
