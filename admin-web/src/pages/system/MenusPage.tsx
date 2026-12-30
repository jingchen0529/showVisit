import { useEffect, useMemo, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  App,
  Button,
  Card,
  Col,
  Empty,
  Form,
  Input,
  InputNumber,
  Modal,
  Popconfirm,
  Radio,
  Row,
  Select,
  Space,
  Switch,
  Table,
  Tag,
  TreeSelect,
  Typography,
} from 'antd';
import {
  DeleteOutlined,
  EditOutlined,
  PlusOutlined,
  ReloadOutlined,
} from '@ant-design/icons';
import { systemApi, type SystemMenuNode } from '@/api/system';
import { renderMenuIcon } from '@/components/IconRenderer';
import { Permission } from '@/components/Permission';
import { useAuthStore } from '@/stores/authStore';
import {
  MENU_COMPONENT_LABELS,
  MENU_ICON_OPTIONS,
  MENU_PAGE_PRESETS,
} from '@/utils/labels';

const { Text } = Typography;

const TYPE_META = {
  catalog: { color: 'blue', label: '导航目录' },
  menu: { color: 'green', label: '功能页面' },
  button: { color: 'orange', label: '按钮权限' },
};

interface ParentTreeOption {
  value: number;
  title: string;
  children?: ParentTreeOption[];
}

function buildParentTree(nodes: SystemMenuNode[]): ParentTreeOption[] {
  return nodes
    .filter((n) => n.type !== 'button')
    .map((n) => ({
      value: n.id,
      title: `${n.title} (${TYPE_META[n.type]?.label || n.type})`,
      children: n.children ? buildParentTree(n.children) : undefined,
    }));
}

function countTreeNodes(nodes: SystemMenuNode[]): number {
  let count = 0;
  for (const n of nodes) {
    count += 1;
    if (n.children) count += countTreeNodes(n.children);
  }
  return count;
}

export function MenusPage() {
  const { message } = App.useApp();
  const queryClient = useQueryClient();
  const refreshAuthContext = useAuthStore((s) => s.refreshContext);

  const [modalOpen, setModalOpen] = useState(false);
  const [editingMenu, setEditingMenu] = useState<SystemMenuNode | null>(null);
  const [draftInit, setDraftInit] = useState<{
    parentId: number | null;
    type: 'catalog' | 'menu' | 'button';
  }>({ parentId: null, type: 'menu' });
  const [form] = Form.useForm();
  const selectedType = Form.useWatch('type', form) || 'menu';

  const menusQuery = useQuery({
    queryKey: ['system-menus'],
    queryFn: systemApi.listMenus,
  });

  const parentOptions = useMemo(
    () => buildParentTree(menusQuery.data || []),
    [menusQuery.data],
  );

  const totalNodeCount = useMemo(
    () => countTreeNodes(menusQuery.data || []),
    [menusQuery.data],
  );

  const refresh = async () => {
    void queryClient.invalidateQueries({ queryKey: ['system-menus'] });
    void queryClient.invalidateQueries({ queryKey: ['system-menu-tree-roles'] });
    await refreshAuthContext();
  };

  const openCreate = (
    parentId: number | null = null,
    type: 'catalog' | 'menu' | 'button' = 'menu',
  ) => {
    setEditingMenu(null);
    setDraftInit({ parentId, type });
    setModalOpen(true);
  };

  const openEdit = (node: SystemMenuNode) => {
    setEditingMenu(node);
    setModalOpen(true);
  };

  useEffect(() => {
    if (!modalOpen) return;
    if (editingMenu) {
      form.setFieldsValue({
        parentId: editingMenu.parentId,
        type: editingMenu.type,
        name: editingMenu.name,
        title: editingMenu.title,
        path: editingMenu.path,
        component: editingMenu.component,
        redirect: editingMenu.redirect,
        icon: editingMenu.icon || undefined,
        authCode: editingMenu.authCode,
        sortOrder: editingMenu.sortOrder,
        status: editingMenu.status === 1,
        hidden: editingMenu.hidden,
        keepAlive: editingMenu.keepAlive,
      });
    } else {
      form.resetFields();
      form.setFieldsValue({
        parentId: draftInit.parentId,
        type: draftInit.type,
        sortOrder: 10,
        status: true,
        hidden: false,
        keepAlive: true,
      });
    }
  }, [modalOpen, editingMenu, draftInit, form]);

  const handleSave = async (values: {
    parentId?: number | null;
    type: 'catalog' | 'menu' | 'button';
    name: string;
    title: string;
    path?: string;
    component?: string;
    redirect?: string;
    icon?: string;
    authCode?: string;
    sortOrder?: number;
    status: boolean;
    hidden?: boolean;
    keepAlive?: boolean;
  }) => {
    const payload = {
      parentId: values.parentId ?? null,
      type: values.type,
      name: values.name,
      title: values.title,
      path: values.type === 'button' ? '' : values.path || '',
      component:
        values.type === 'catalog'
          ? values.component || 'BasicLayout'
          : values.type === 'menu'
            ? values.component || ''
            : '',
      redirect: values.type === 'catalog' ? values.redirect || '' : '',
      icon: values.type === 'button' ? '' : values.icon || '',
      authCode: values.authCode || '',
      sortOrder: values.sortOrder ?? 0,
      status: values.status ? 1 : 0,
      hidden: Boolean(values.hidden),
      keepAlive: values.keepAlive !== false,
    };

    try {
      if (editingMenu) {
        const res = await systemApi.updateMenu(editingMenu.id, payload);
        message.success(res.message);
      } else {
        const res = await systemApi.createMenu(payload);
        message.success(res.message);
      }
      setModalOpen(false);
      await refresh();
    } catch (err) {
      message.error(err instanceof Error ? err.message : '保存菜单节点失败');
    }
  };

  const handleDelete = async (node: SystemMenuNode) => {
    try {
      const res = await systemApi.deleteMenu(node.id);
      message.success(res.message);
      await refresh();
    } catch (err) {
      message.error(err instanceof Error ? err.message : '删除失败');
    }
  };

  return (
    <div className="admin-page">
      <div className="admin-page-head">
        <div className="admin-page-head-main">
          <div className="admin-page-title-row">
            <h1 className="admin-page-title">菜单权限</h1>
            <span className="admin-page-count-pill tabular-nums">
              共 {totalNodeCount} 个节点
            </span>
          </div>
          <p className="admin-page-subtitle">
            配置侧边导航目录、功能页面路由及细粒度按钮/接口权限标识（authCode）
          </p>
        </div>

        <div className="admin-page-head-actions">
          <Button icon={<ReloadOutlined />} loading={menusQuery.isFetching} onClick={refresh}>
            刷新菜单树
          </Button>
          <Permission code="system:menu:create">
            <Button
              type="primary"
              icon={<PlusOutlined />}
              onClick={() => openCreate(null, 'catalog')}
            >
              新增菜单 / 权限节点
            </Button>
          </Permission>
        </div>
      </div>

      <Card className="page-card admin-table-card">
        <Table
          className="admin-table"
          key={menusQuery.data?.length || 0}
          rowKey="id"
          size="small"
          loading={menusQuery.isLoading}
          dataSource={menusQuery.data || []}
          pagination={false}
          expandable={{ defaultExpandAllRows: true }}
          tableLayout="fixed"
          scroll={{ x: 1180 }}
          locale={{
            emptyText: (
              <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无菜单权限节点" />
            ),
          }}
          columns={[
            {
              title: '菜单名称',
              dataIndex: 'title',
              width: 210,
              render: (title: string, r: SystemMenuNode) => (
                <Space size={6}>
                  {r.type !== 'button' && renderMenuIcon(r.icon)}
                  <Text strong={r.type !== 'button'}>{title}</Text>
                </Space>
              ),
            },
            {
              title: '类型',
              dataIndex: 'type',
              width: 92,
              render: (t: 'catalog' | 'menu' | 'button') => (
                <Tag color={TYPE_META[t]?.color}>{TYPE_META[t]?.label || t}</Tag>
              ),
            },
            {
              title: '权限标识（authCode）',
              dataIndex: 'authCode',
              width: 206,
              render: (v: string) => (v ? <Tag className="mono">{v}</Tag> : '-'),
            },
            {
              title: '路由路径',
              dataIndex: 'path',
              width: 162,
              render: (v: string) => <span className="mono">{v || '-'}</span>,
            },
            {
              title: '对应页面组件',
              dataIndex: 'component',
              width: 132,
              render: (v: string) =>
                v ? MENU_COMPONENT_LABELS[v] || <span className="mono">{v}</span> : '-',
            },
            {
              title: '排序',
              dataIndex: 'sortOrder',
              width: 62,
              align: 'center',
              render: (v: number) => <span className="tabular-nums">{v}</span>,
            },
            {
              title: '状态',
              width: 98,
              render: (_: unknown, r: SystemMenuNode) => (
                <div className="admin-tag-list">
                  <Tag color={r.status === 1 ? 'green' : 'default'}>
                    {r.status === 1 ? '启用' : '停用'}
                  </Tag>
                  {r.hidden && <Tag color="orange">隐藏</Tag>}
                </div>
              ),
            },
            {
              title: '操作',
              width: 212,
              render: (_: unknown, r: SystemMenuNode) => (
                <div className="table-actions">
                  <Permission code="system:menu:create">
                    {r.type !== 'button' && (
                      <Button
                        size="small"
                        type="link"
                        icon={<PlusOutlined />}
                        onClick={() => openCreate(r.id, r.type === 'catalog' ? 'menu' : 'button')}
                      >
                        加子项
                      </Button>
                    )}
                  </Permission>
                  <Permission code="system:menu:edit">
                    <Button
                      size="small"
                      type="link"
                      icon={<EditOutlined />}
                      onClick={() => openEdit(r)}
                    >
                      编辑
                    </Button>
                  </Permission>
                  <Permission code="system:menu:delete">
                    <Popconfirm
                      title={`确认删除「${r.title}」及其全部子节点？`}
                      onConfirm={() => handleDelete(r)}
                    >
                      <Button size="small" type="link" danger icon={<DeleteOutlined />} />
                    </Popconfirm>
                  </Permission>
                </div>
              ),
            },
          ]}
        />
      </Card>

      <Modal
        title={editingMenu ? `编辑节点 · ${editingMenu.title}` : '新增菜单 / 按钮权限节点'}
        open={modalOpen}
        width={600}
        onCancel={() => setModalOpen(false)}
        onOk={() => form.submit()}
        destroyOnHidden
      >
        <Form form={form} layout="vertical" onFinish={handleSave} style={{ marginTop: 8 }}>
          <Form.Item name="type" label="节点类型" rules={[{ required: true }]}>
            <Radio.Group
              optionType="button"
              buttonStyle="solid"
              options={[
                { value: 'catalog', label: '导航目录' },
                { value: 'menu', label: '功能页面' },
                { value: 'button', label: '按钮 / 接口权限' },
              ]}
            />
          </Form.Item>

          <Form.Item name="parentId" label="上级节点（留空为顶级）">
            <TreeSelect
              allowClear
              treeDefaultExpandAll
              placeholder="选择上级目录或页面"
              treeData={parentOptions}
            />
          </Form.Item>

          <Row gutter={16}>
            <Col xs={24} sm={12}>
              <Form.Item
                name="title"
                label="显示名称"
                rules={[{ required: true, message: '请输入显示名称' }]}
              >
                <Input placeholder="例如：版本发布" />
              </Form.Item>
            </Col>
            <Col xs={24} sm={12}>
              <Form.Item
                name="name"
                label="唯一路由标识（英文）"
                rules={[{ required: true, message: '请输入唯一标识' }]}
              >
                <Input className="mono" placeholder="例如：ReleaseList" />
              </Form.Item>
            </Col>
          </Row>

          {selectedType === 'menu' && (
            <Form.Item label="快速选用内置页面模板（可选）">
              <Select
                allowClear
                placeholder="选中后自动填充路径和组件"
                options={MENU_PAGE_PRESETS.map((p) => ({
                  value: p.component,
                  label: `${p.label}（${p.path}）`,
                }))}
                onChange={(comp) => {
                  const preset = MENU_PAGE_PRESETS.find((p) => p.component === comp);
                  if (preset) {
                    form.setFieldsValue({ path: preset.path, component: preset.component });
                  }
                }}
              />
            </Form.Item>
          )}

          {selectedType !== 'button' && (
            <Row gutter={16}>
              <Col xs={24} sm={12}>
                <Form.Item name="path" label="路由路径">
                  <Input className="mono" placeholder="例如：/release/list" />
                </Form.Item>
              </Col>
              <Col xs={24} sm={12}>
                <Form.Item name="component" label="组件路径">
                  <Input
                    className="mono"
                    placeholder={
                      selectedType === 'catalog' ? 'BasicLayout' : '/release/list/index'
                    }
                  />
                </Form.Item>
              </Col>
            </Row>
          )}

          <Row gutter={16}>
            <Col xs={24} sm={16}>
              <Form.Item name="authCode" label="权限码（authCode）">
                <Input className="mono" placeholder="例如：release:publish" />
              </Form.Item>
            </Col>
            <Col xs={24} sm={8}>
              <Form.Item name="sortOrder" label="排序">
                <InputNumber style={{ width: '100%' }} />
              </Form.Item>
            </Col>
          </Row>

          {selectedType !== 'button' && (
            <Form.Item name="icon" label="菜单图标">
              <Select
                allowClear
                placeholder="选择菜单图标"
                options={MENU_ICON_OPTIONS.map((opt) => ({
                  value: opt.value,
                  label: (
                    <Space size={8}>
                      {renderMenuIcon(opt.value)}
                      <span>{opt.label}</span>
                    </Space>
                  ),
                }))}
              />
            </Form.Item>
          )}

          <div className="admin-form-switch-row" style={{ marginBottom: 0 }}>
            <Form.Item name="status" label="启用状态" valuePropName="checked">
              <Switch />
            </Form.Item>
            {selectedType !== 'button' && (
              <Form.Item name="hidden" label="在侧边栏隐藏" valuePropName="checked">
                <Switch />
              </Form.Item>
            )}
          </div>
        </Form>
      </Modal>
    </div>
  );
}
