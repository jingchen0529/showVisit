import { useEffect, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  App,
  Button,
  Card,
  Empty,
  Form,
  Input,
  InputNumber,
  Modal,
  Switch,
  Table,
  Tag,
  Typography,
} from 'antd';
import { EditOutlined, ReloadOutlined, SyncOutlined } from '@ant-design/icons';
import { platformsApi, type PlatformItem } from '@/api/platforms';
import { citiesApi } from '@/api/cities';
import { Permission, usePermission } from '@/components/Permission';
import { fmtDateTime } from '@/utils/labels';

const { Text } = Typography;

export function PlatformsPage() {
  const { message } = App.useApp();
  const queryClient = useQueryClient();
  const canEdit = usePermission('ticket:platform:edit');
  const [editingPlatform, setEditingPlatform] = useState<PlatformItem | null>(null);
  const [modalOpen, setModalOpen] = useState(false);
  const [syncingPlatform, setSyncingPlatform] = useState<string | null>(null);
  const [form] = Form.useForm();

  const platformsQuery = useQuery({
    queryKey: ['admin-platforms'],
    queryFn: platformsApi.list,
  });

  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: ['admin-platforms'] });
    void queryClient.invalidateQueries({ queryKey: ['admin-cities'] });
  };

  useEffect(() => {
    if (!modalOpen || !editingPlatform) return;
    form.setFieldsValue({
      name: editingPlatform.name,
      baseUrl: editingPlatform.baseUrl,
      enabled: editingPlatform.enabled,
      sortOrder: editingPlatform.sortOrder,
    });
  }, [editingPlatform, form, modalOpen]);

  const handleSync = async (platform: PlatformItem) => {
    setSyncingPlatform(platform.code);
    try {
      const res = await citiesApi.syncPlatform(platform.code);
      message.success(res.message);
      refresh();
    } catch (err) {
      message.error(err instanceof Error ? err.message : '同步平台城市失败');
    } finally {
      setSyncingPlatform(null);
    }
  };

  const handleSave = async (values: {
    name: string;
    baseUrl?: string;
    enabled: boolean;
    sortOrder: number;
  }) => {
    if (!editingPlatform) return;
    try {
      const res = await platformsApi.update(editingPlatform.id, values);
      message.success(res.message);
      setModalOpen(false);
      setEditingPlatform(null);
      refresh();
    } catch (err) {
      message.error(err instanceof Error ? err.message : '保存平台失败');
    }
  };

  const handleToggle = async (platform: PlatformItem, enabled: boolean) => {
    try {
      const res = await platformsApi.update(platform.id, { enabled });
      message.success(res.message);
      refresh();
    } catch (err) {
      message.error(err instanceof Error ? err.message : '更新平台状态失败');
    }
  };

  const platforms = platformsQuery.data || [];
  const enabledCount = platforms.filter((p) => p.enabled).length;

  return (
    <div className="admin-page">
      <div className="admin-page-head">
        <div className="admin-page-head-main">
          <div className="admin-page-title-row">
            <h1 className="admin-page-title">票务平台</h1>
            <span className="admin-page-count-pill tabular-nums">
              已启用 {enabledCount} / {platforms.length}
            </span>
          </div>
          <p className="admin-page-subtitle">
            配置采集支持的票务来源、接口基址与城市主数据同步入口
          </p>
        </div>

        <div className="admin-page-head-actions">
          <Button icon={<ReloadOutlined />} loading={platformsQuery.isFetching} onClick={refresh}>
            刷新
          </Button>
        </div>
      </div>

      <Card className="page-card admin-table-card">
        <Table
          className="admin-table"
          rowKey="id"
          size="small"
          loading={platformsQuery.isLoading}
          dataSource={platforms}
          scroll={{ x: 960 }}
          pagination={false}
          locale={{
            emptyText: (
              <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无票务平台配置" />
            ),
          }}
          columns={[
            {
              title: '平台',
              width: 220,
              render: (_: unknown, platform: PlatformItem) => (
                <div className="table-cell-stack">
                  <div className="table-cell-primary">
                    <span>{platform.name}</span>
                    <Tag color={platform.enabled ? 'green' : 'default'}>
                      {platform.enabled ? '启用' : '停用'}
                    </Tag>
                  </div>
                  <div className="table-cell-sub mono">{platform.code}</div>
                </div>
              ),
            },
            {
              title: '接口地址',
              dataIndex: 'baseUrl',
              width: 220,
              ellipsis: true,
              render: (value: string) => (
                <Text ellipsis={{ tooltip: value }} className={value ? 'mono' : undefined}>
                  {value || '-'}
                </Text>
              ),
            },
            {
              title: '城市数据',
              width: 140,
              render: (_: unknown, platform: PlatformItem) => (
                <Tag color={platform.cityEnabled > 0 ? 'blue' : 'default'} className="tabular-nums">
                  {platform.cityEnabled} / {platform.cityTotal} 已启用
                </Tag>
              ),
            },
            {
              title: '最近同步',
              dataIndex: 'lastSyncedAt',
              width: 168,
              render: (value: string) => (
                <span className="tabular-nums">{fmtDateTime(value) || '尚未同步'}</span>
              ),
            },
            {
              title: '排序',
              dataIndex: 'sortOrder',
              width: 76,
              render: (v: number) => <span className="tabular-nums">{v}</span>,
            },
            {
              title: '启用',
              width: 80,
              render: (_: unknown, platform: PlatformItem) => (
                <Switch
                  size="small"
                  checked={platform.enabled}
                  disabled={!canEdit}
                  onChange={(checked) => handleToggle(platform, checked)}
                />
              ),
            },
            {
              title: '操作',
              width: 185,
              render: (_: unknown, platform: PlatformItem) => (
                <div className="table-actions">
                  <Permission code="ticket:city:sync">
                    <Button
                      size="small"
                      type="link"
                      icon={<SyncOutlined spin={syncingPlatform === platform.code} />}
                      disabled={
                        !platform.syncSupported ||
                        (syncingPlatform !== null && syncingPlatform !== platform.code)
                      }
                      onClick={() => void handleSync(platform)}
                    >
                      同步城市
                    </Button>
                  </Permission>
                  <Permission code="ticket:platform:edit">
                    <Button
                      size="small"
                      type="link"
                      icon={<EditOutlined />}
                      onClick={() => {
                        setEditingPlatform(platform);
                        setModalOpen(true);
                      }}
                    >
                      编辑
                    </Button>
                  </Permission>
                </div>
              ),
            },
          ]}
        />
      </Card>

      <Modal
        title={editingPlatform ? `编辑平台 · ${editingPlatform.name}` : '编辑平台'}
        open={modalOpen}
        width={480}
        onCancel={() => {
          setModalOpen(false);
          setEditingPlatform(null);
        }}
        onOk={() => void form.submit()}
        destroyOnHidden
      >
        <Form form={form} layout="vertical" onFinish={handleSave} style={{ marginTop: 8 }}>
          <Form.Item label="平台编码">
            <Input className="mono" value={editingPlatform?.code || ''} disabled />
          </Form.Item>
          <Form.Item
            name="name"
            label="平台名称"
            rules={[{ required: true, message: '请输入平台名称' }]}
          >
            <Input maxLength={64} />
          </Form.Item>
          <Form.Item name="baseUrl" label="接口地址">
            <Input className="mono" maxLength={255} />
          </Form.Item>
          <Form.Item name="sortOrder" label="排序（越小越靠前）" rules={[{ required: true }]}>
            <InputNumber style={{ width: '100%' }} min={0} />
          </Form.Item>
          <div className="admin-form-switch-row">
            <Form.Item name="enabled" label="启用状态" valuePropName="checked">
              <Switch />
            </Form.Item>
          </div>
        </Form>
      </Modal>
    </div>
  );
}
