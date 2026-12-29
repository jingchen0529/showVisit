import { useEffect, useMemo, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  App,
  Button,
  Card,
  Drawer,
  Form,
  Input,
  Popconfirm,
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
    queryClient.invalidateQueries({ queryKey: ['system-roles'] });
    queryClient.invalidateQueries({ queryKey: ['system-role-options'] });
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
            placeholder="搜索角色名称或编码"
            style={{ width: 240 }}
            onSearch={(v) => setKeyword(v.trim())}
          />
          <Button icon={<ReloadOutlined />} loading={rolesQuery.isFetching} onClick={refresh}>
            刷新
          </Button>
        </Space>

        <Permission code="system:role:create">
          <Button type="primary" icon={<PlusOutlined />} onClick={openCreate}>
            新增角色
          </Button>
        </Permission>
      </div>

      <Table
        rowKey="id"
        loading={rolesQuery.isLoading}
        dataSource={rolesQuery.data?.items || []}
        pagination={false}
        scroll={{ x: 860 }}
        columns={[
          {
            title: '角色名称 / 编码',
            width: 220,
            render: (_: unknown, r: SystemRoleItem) => (
              <div>
                <Space size={6}>
                  <Text strong>{r.name}</Text>
                  {ROLE_TYPE_LABELS[r.code] && (
                    <Tag color={ROLE_TYPE_LABELS[r.code].color}>
                      {ROLE_TYPE_LABELS[r.code].label}
                    </Tag>
                  )}
                </Space>
                <div className="mono" style={{ fontSize: 12, color: 'var(--daxi-text-muted)' }}>
                  {r.code}
                </div>
              </div>
            ),
          },
          {
            title: '已授权限节点',
            width: 130,
            render: (_: unknown, r: SystemRoleItem) => (
              <Tag color="geekblue">{r.menuIds?.length || 0} 项权限</Tag>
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
            width: 165,
            render: (v: string) => <span className="tabular-nums">{fmtDateTime(v)}</span>,
          },
          {
            title: '操作',
            fixed: 'right',
            width: 180,
            render: (_: unknown, r: SystemRoleItem) => (
              <Space size={4}>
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
              </Space>
            ),
          },
        ]}
      />

      <Drawer
        title={editingRole ? `角色与权限分配 · ${editingRole.name}` : '新增角色与权限分配'}
        size={580}
        open={drawerOpen}
        onClose={() => setDrawerOpen(false)}
        extra={
          <Space>
            <Button onClick={() => setDrawerOpen(false)}>取消</Button>
            <Button type="primary" loading={saving} onClick={() => form.submit()}>
              保存角色与权限
            </Button>
          </Space>
        }
      >
        <Form form={form} layout="vertical" onFinish={handleSave}>
          <Form.Item
            name="code"
            label="角色标识编码"
            rules={[{ required: true, min: 2, message: '请输入英文角色编码，如 release_manager' }]}
          >
            <Input disabled={editingRole !== null} placeholder="例如：release_manager" />
          </Form.Item>
          <Form.Item name="name" label="角色显示名称" rules={[{ required: true }]}>
            <Input placeholder="例如：版本发布管理员" />
          </Form.Item>
          <Form.Item name="status" label="启用状态" valuePropName="checked">
            <Switch disabled={editingRole?.code === 'super_admin'} />
          </Form.Item>
          <Form.Item name="remark" label="说明">
            <Input.TextArea rows={2} />
          </Form.Item>

          <div style={{ marginTop: 12 }}>
            <div
              style={{
                display: 'flex',
                justifyContent: 'space-between',
                alignItems: 'center',
                marginBottom: 10,
              }}
            >
              <Space size={6}>
                <SafetyOutlined />
                <Text strong>菜单与按钮权限矩阵（已勾选 {checkedMenuIds.length} 项）</Text>
              </Space>
              <Space size={6}>
                <Button size="small" onClick={() => setCheckedMenuIds(allMenuIds)}>
                  全选
                </Button>
                <Button size="small" onClick={() => setCheckedMenuIds([])}>
                  清空
                </Button>
              </Space>
            </div>

            <div
              style={{
                border: '1px solid var(--daxi-border)',
                borderRadius: 8,
                padding: '10px 12px',
                maxHeight: 440,
                overflow: 'auto',
              }}
            >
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
    </Card>
  );
}
