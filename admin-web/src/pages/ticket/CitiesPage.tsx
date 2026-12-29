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
  Popconfirm,
  Select,
  Space,
  Switch,
  Table,
  Tag,
} from 'antd';
import { DeleteOutlined, EditOutlined, PlusOutlined, ReloadOutlined } from '@ant-design/icons';
import { citiesApi, type CityItem } from '@/api/cities';
import { Permission, usePermission } from '@/components/Permission';
import { fmtDateTime } from '@/utils/labels';

export function CitiesPage() {
  const { message } = App.useApp();
  const queryClient = useQueryClient();
  const canEdit = usePermission('ticket:city:edit');

  const [selectedPlatform, setSelectedPlatform] = useState<string | undefined>();
  const [keyword, setKeyword] = useState('');
  const [enabledFilter, setEnabledFilter] = useState<boolean | undefined>();
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(50);

  const [modalOpen, setModalOpen] = useState(false);
  const [editingCity, setEditingCity] = useState<CityItem | null>(null);
  const [form] = Form.useForm();

  const platformsQuery = useQuery({
    queryKey: ['admin-platforms'],
    queryFn: citiesApi.listPlatforms,
  });

  const citiesQuery = useQuery({
    queryKey: ['admin-cities', selectedPlatform, keyword, enabledFilter, page, pageSize],
    queryFn: () =>
      citiesApi.listCities({
        platform: selectedPlatform,
        keyword: keyword || undefined,
        enabled: enabledFilter,
        page,
        pageSize,
      }),
  });

  useEffect(() => {
    if (!modalOpen) return;
    if (editingCity) {
      form.setFieldsValue(editingCity);
    } else {
      form.resetFields();
      form.setFieldsValue({
        platformCode: selectedPlatform || platformsQuery.data?.[0]?.code || 'damai',
        enabled: true,
        isHot: false,
        sortOrder: 999,
      });
    }
  }, [modalOpen, editingCity, selectedPlatform, platformsQuery.data, form]);

  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: ['admin-platforms'] });
    queryClient.invalidateQueries({ queryKey: ['admin-cities'] });
  };

  const handleQuickToggle = async (city: CityItem, patch: { enabled?: boolean; isHot?: boolean }) => {
    try {
      const res = await citiesApi.updateCity(city.id, patch);
      message.success(res.message);
      refresh();
    } catch (err) {
      message.error(err instanceof Error ? err.message : '更新失败');
    }
  };

  const handleSave = async (values: {
    platformCode: string;
    name: string;
    externalId?: string;
    pinyin?: string;
    isHot?: boolean;
    enabled?: boolean;
    sortOrder?: number;
  }) => {
    try {
      if (editingCity) {
        const res = await citiesApi.updateCity(editingCity.id, values);
        message.success(res.message);
      } else {
        const res = await citiesApi.createCity(values);
        message.success(res.message);
      }
      setModalOpen(false);
      setEditingCity(null);
      form.resetFields();
      refresh();
    } catch (err) {
      message.error(err instanceof Error ? err.message : '保存城市失败');
    }
  };

  const handleDelete = async (city: CityItem) => {
    try {
      const res = await citiesApi.deleteCity(city.id);
      message.success(res.message);
      refresh();
    } catch (err) {
      message.error(err instanceof Error ? err.message : '删除失败');
    }
  };

  return (
    <>
      <Card
        className="page-card"
        title="城市主数据维护"
        extra={
          <Button
            size="small"
            icon={<ReloadOutlined />}
            loading={platformsQuery.isFetching || citiesQuery.isFetching}
            onClick={refresh}
          >
            刷新
          </Button>
        }
      >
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
              placeholder="搜索城市名称 / 拼音 / 外部 ID"
              style={{ width: 240 }}
              onSearch={(v) => {
                setKeyword(v.trim());
                setPage(1);
              }}
            />
            <Select
              allowClear
              placeholder="所属平台"
              style={{ width: 150 }}
              value={selectedPlatform}
              onChange={(value) => {
                setSelectedPlatform(value);
                setPage(1);
              }}
              options={(platformsQuery.data || []).map((platform) => ({
                value: platform.code,
                label: `${platform.name} (${platform.code})`,
              }))}
            />
            <Select
              allowClear
              placeholder="启用状态"
              style={{ width: 120 }}
              value={enabledFilter === undefined ? undefined : enabledFilter ? '1' : '0'}
              onChange={(v) => {
                setEnabledFilter(v === undefined ? undefined : v === '1');
                setPage(1);
              }}
              options={[
                { value: '1', label: '已启用' },
                { value: '0', label: '已停用' },
              ]}
            />
          </Space>

          <Permission code="ticket:city:edit">
            <Button
              type="primary"
              icon={<PlusOutlined />}
              onClick={() => {
                setEditingCity(null);
                setModalOpen(true);
              }}
            >
              新增城市
            </Button>
          </Permission>
        </div>

        <Table
          rowKey="id"
          loading={citiesQuery.isLoading}
          dataSource={citiesQuery.data?.items || []}
          scroll={{ x: 900 }}
          pagination={{
            current: page,
            pageSize,
            total: citiesQuery.data?.total || 0,
            showSizeChanger: true,
            showTotal: (t) => `共 ${t} 条城市主数据`,
            onChange: (p, ps) => {
              setPage(p);
              setPageSize(ps);
            },
          }}
          columns={[
            {
              title: '所属平台',
              dataIndex: 'platformName',
              width: 140,
              render: (v: string, r: CityItem) => <Tag color="blue">{v || r.platformCode}</Tag>,
            },
            { title: '城市名称', dataIndex: 'name', width: 120 },
            {
              title: '平台外部 ID',
              dataIndex: 'externalId',
              width: 140,
              render: (v: string) => <span className="mono">{v || '-'}</span>,
            },
            { title: '拼音', dataIndex: 'pinyin', width: 140, render: (v) => v || '-' },
            {
              title: '热门',
              dataIndex: 'isHot',
              width: 85,
              render: (v: boolean, r: CityItem) => (
                <Switch
                  size="small"
                  checked={v}
                  disabled={!canEdit}
                  onChange={(checked) => handleQuickToggle(r, { isHot: checked })}
                />
              ),
            },
            {
              title: '启用',
              dataIndex: 'enabled',
              width: 85,
              render: (v: boolean, r: CityItem) => (
                <Switch
                  size="small"
                  checked={v}
                  disabled={!canEdit}
                  onChange={(checked) => handleQuickToggle(r, { enabled: checked })}
                />
              ),
            },
            { title: '排序', dataIndex: 'sortOrder', width: 75 },
            {
              title: '最近同步',
              dataIndex: 'syncedAt',
              width: 165,
              render: (v: string) => <span className="tabular-nums">{fmtDateTime(v)}</span>,
            },
            {
              title: '操作',
              width: 120,
              fixed: 'right',
              render: (_: unknown, r: CityItem) => (
                <Permission code="ticket:city:edit">
                  <Space size={2}>
                    <Button
                      size="small"
                      type="link"
                      icon={<EditOutlined />}
                      onClick={() => {
                        setEditingCity(r);
                        setModalOpen(true);
                      }}
                    >
                      编辑
                    </Button>
                    <Popconfirm
                      title={`确认删除城市 ${r.name}？`}
                      onConfirm={() => handleDelete(r)}
                    >
                      <Button size="small" type="link" danger icon={<DeleteOutlined />} />
                    </Popconfirm>
                  </Space>
                </Permission>
              ),
            },
          ]}
        />
      </Card>

      <Modal
        title={editingCity ? `编辑城市 · ${editingCity.name}` : '新增城市主数据'}
        open={modalOpen}
        onCancel={() => setModalOpen(false)}
        onOk={() => form.submit()}
        destroyOnHidden
      >
        <Form form={form} layout="vertical" onFinish={handleSave}>
          <Form.Item name="platformCode" label="所属平台" rules={[{ required: true }]}>
            <Select
              disabled={editingCity !== null}
              options={(platformsQuery.data || []).map((p) => ({
                value: p.code,
                label: `${p.name} (${p.code})`,
              }))}
            />
          </Form.Item>
          <Form.Item name="name" label="城市名称" rules={[{ required: true }]}>
            <Input />
          </Form.Item>
          <Form.Item name="externalId" label="平台外部 ID">
            <Input />
          </Form.Item>
          <Form.Item name="pinyin" label="拼音">
            <Input />
          </Form.Item>
          <Form.Item name="sortOrder" label="排序（越小越靠前）">
            <InputNumber style={{ width: '100%' }} />
          </Form.Item>
          <Space size={24}>
            <Form.Item name="isHot" label="热门城市" valuePropName="checked">
              <Switch />
            </Form.Item>
            <Form.Item name="enabled" label="启用状态" valuePropName="checked">
              <Switch />
            </Form.Item>
          </Space>
        </Form>
      </Modal>
    </>
  );
}
