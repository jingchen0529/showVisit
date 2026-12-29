import { useEffect, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  App,
  Button,
  Card,
  Form,
  Input,
  InputNumber,
  Modal,
  Space,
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

  return (
    <Card
      className="page-card"
      title="票务平台维护"
      extra={
        <Button icon={<ReloadOutlined />} loading={platformsQuery.isFetching} onClick={refresh}>
          刷新
        </Button>
      }
    >
      <Table
        rowKey="id"
        loading={platformsQuery.isLoading}
        dataSource={platformsQuery.data || []}
        scroll={{ x: 980 }}
        pagination={false}
        columns={[
          {
            title: '平台',
            width: 210,
            render: (_: unknown, platform: PlatformItem) => (
              <div>
                <Space size={6}>
                  <Text strong>{platform.name}</Text>
                  <Tag color={platform.enabled ? 'green' : 'default'}>
                    {platform.enabled ? '启用' : '停用'}
                  </Tag>
                </Space>
                <div className="mono" style={{ color: 'var(--daxi-text-muted)', fontSize: 12 }}>
                  {platform.code}
                </div>
              </div>
            ),
          },
          {
            title: '接口地址',
            dataIndex: 'baseUrl',
            width: 250,
            ellipsis: true,
            render: (value: string) => <Text ellipsis={{ tooltip: value }}>{value || '-'}</Text>,
          },
          {
            title: '城市数据',
            width: 130,
            render: (_: unknown, platform: PlatformItem) => (
              <Tag color={platform.cityEnabled > 0 ? 'blue' : 'default'}>
                {platform.cityEnabled}/{platform.cityTotal} 已启用
              </Tag>
            ),
          },
          {
            title: '最近同步',
            dataIndex: 'lastSyncedAt',
            width: 165,
            render: (value: string) => (
              <span className="tabular-nums">{fmtDateTime(value) || '尚未同步'}</span>
            ),
          },
          {
            title: '排序',
            dataIndex: 'sortOrder',
            width: 75,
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
            fixed: 'right',
            render: (_: unknown, platform: PlatformItem) => (
              <Space size={2}>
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
              </Space>
            ),
          },
        ]}
      />

      <Modal
        title={editingPlatform ? `编辑平台 · ${editingPlatform.name}` : '编辑平台'}
        open={modalOpen}
        onCancel={() => {
          setModalOpen(false);
          setEditingPlatform(null);
        }}
        onOk={() => void form.submit()}
        destroyOnHidden
      >
        <Form form={form} layout="vertical" onFinish={handleSave}>
          <Form.Item label="平台编码">
            <Input value={editingPlatform?.code || ''} disabled />
          </Form.Item>
          <Form.Item name="name" label="平台名称" rules={[{ required: true, message: '请输入平台名称' }]}>
            <Input maxLength={64} />
          </Form.Item>
          <Form.Item name="baseUrl" label="接口地址">
            <Input maxLength={255} />
          </Form.Item>
          <Form.Item name="sortOrder" label="排序（越小越靠前）" rules={[{ required: true }]}>
            <InputNumber style={{ width: '100%' }} min={0} />
          </Form.Item>
          <Form.Item name="enabled" label="启用状态" valuePropName="checked">
            <Switch />
          </Form.Item>
        </Form>
      </Modal>
    </Card>
  );
}
