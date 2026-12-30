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
  InputNumber,
  Modal,
  Popconfirm,
  Row,
  Select,
  Space,
  Switch,
  Table,
  Tag,
} from 'antd';
import {
  DeleteOutlined,
  EditOutlined,
  PlusOutlined,
  ReloadOutlined,
  SearchOutlined,
  UndoOutlined,
} from '@ant-design/icons';
import { citiesApi, type CityItem } from '@/api/cities';
import { Permission, usePermission } from '@/components/Permission';
import { fmtDateTime } from '@/utils/labels';

export function CitiesPage() {
  const { message } = App.useApp();
  const queryClient = useQueryClient();
  const canEdit = usePermission('ticket:city:edit');

  const [selectedPlatform, setSelectedPlatform] = useState<string | undefined>();
  const [keywordInput, setKeywordInput] = useState('');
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
    void queryClient.invalidateQueries({ queryKey: ['admin-platforms'] });
    void queryClient.invalidateQueries({ queryKey: ['admin-cities'] });
  };

  const activeFilterCount =
    (keyword ? 1 : 0) + (selectedPlatform ? 1 : 0) + (enabledFilter !== undefined ? 1 : 0);

  const handleReset = () => {
    setKeywordInput('');
    setKeyword('');
    setSelectedPlatform(undefined);
    setEnabledFilter(undefined);
    setPage(1);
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

  const totalCount = citiesQuery.data?.total ?? 0;

  return (
    <div className="admin-page">
      <div className="admin-page-head">
        <div className="admin-page-head-main">
          <div className="admin-page-title-row">
            <h1 className="admin-page-title">城市主数据</h1>
            <span className="admin-page-count-pill tabular-nums">
              共 {totalCount.toLocaleString()} 条
            </span>
          </div>
          <p className="admin-page-subtitle">
            维护各票务平台的城市映射、外部编码、热门标识与采集启用状态
          </p>
        </div>

        <div className="admin-page-head-actions">
          <Button
            icon={<ReloadOutlined />}
            loading={platformsQuery.isFetching || citiesQuery.isFetching}
            onClick={refresh}
          >
            刷新
          </Button>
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
      </div>

      <Card className="page-card admin-table-card">
        <div className="admin-toolbar-strip">
          <div className="admin-toolbar-filters">
            <Space.Compact style={{ width: 280, maxWidth: '100%' }}>
              <Input
                allowClear
                prefix={<SearchOutlined className="admin-search-icon" />}
                placeholder="搜索城市名称 / 拼音 / 外部 ID"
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
              showSearch
              optionFilterProp="label"
              placeholder="所属平台"
              style={{ width: 176 }}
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
              style={{ width: 128 }}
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
          loading={citiesQuery.isLoading}
          dataSource={citiesQuery.data?.items || []}
          scroll={{ x: 920 }}
          locale={{
            emptyText: (
              <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无符合条件的城市记录" />
            ),
          }}
          pagination={{
            current: page,
            pageSize,
            total: totalCount,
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
              width: 148,
              render: (v: string, r: CityItem) => <Tag color="blue">{v || r.platformCode}</Tag>,
            },
            {
              title: '城市名称',
              dataIndex: 'name',
              width: 128,
              render: (v: string) => <span style={{ fontWeight: 550 }}>{v}</span>,
            },
            {
              title: '平台外部 ID',
              dataIndex: 'externalId',
              width: 142,
              render: (v: string) => <span className="mono">{v || '-'}</span>,
            },
            { title: '拼音', dataIndex: 'pinyin', width: 140, render: (v) => v || '-' },
            {
              title: '热门',
              dataIndex: 'isHot',
              width: 76,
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
              width: 76,
              render: (v: boolean, r: CityItem) => (
                <Switch
                  size="small"
                  checked={v}
                  disabled={!canEdit}
                  onChange={(checked) => handleQuickToggle(r, { enabled: checked })}
                />
              ),
            },
            {
              title: '排序',
              dataIndex: 'sortOrder',
              width: 76,
              render: (v: number) => <span className="tabular-nums">{v}</span>,
            },
            {
              title: '最近同步',
              dataIndex: 'syncedAt',
              width: 168,
              render: (v: string) => <span className="tabular-nums">{fmtDateTime(v)}</span>,
            },
            {
              title: '操作',
              width: 120,
              render: (_: unknown, r: CityItem) => (
                <Permission code="ticket:city:edit">
                  <div className="table-actions">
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
                  </div>
                </Permission>
              ),
            },
          ]}
        />
      </Card>

      <Modal
        title={editingCity ? `编辑城市 · ${editingCity.name}` : '新增城市主数据'}
        open={modalOpen}
        width={520}
        onCancel={() => setModalOpen(false)}
        onOk={() => form.submit()}
        destroyOnHidden
      >
        <Form form={form} layout="vertical" onFinish={handleSave} style={{ marginTop: 8 }}>
          <Row gutter={16}>
            <Col xs={24} sm={12}>
              <Form.Item name="platformCode" label="所属平台" rules={[{ required: true }]}>
                <Select
                  disabled={editingCity !== null}
                  options={(platformsQuery.data || []).map((p) => ({
                    value: p.code,
                    label: `${p.name} (${p.code})`,
                  }))}
                />
              </Form.Item>
            </Col>
            <Col xs={24} sm={12}>
              <Form.Item name="name" label="城市名称" rules={[{ required: true }]}>
                <Input placeholder="例如：北京" />
              </Form.Item>
            </Col>
            <Col xs={24} sm={12}>
              <Form.Item name="externalId" label="平台外部 ID">
                <Input className="mono" placeholder="可选" />
              </Form.Item>
            </Col>
            <Col xs={24} sm={12}>
              <Form.Item name="pinyin" label="拼音">
                <Input placeholder="例如：beijing" />
              </Form.Item>
            </Col>
          </Row>
          <Form.Item name="sortOrder" label="排序（越小越靠前）">
            <InputNumber style={{ width: '100%' }} />
          </Form.Item>
          <div className="admin-form-switch-row">
            <Form.Item name="isHot" label="热门城市" valuePropName="checked">
              <Switch />
            </Form.Item>
            <Form.Item name="enabled" label="启用状态" valuePropName="checked">
              <Switch />
            </Form.Item>
          </div>
        </Form>
      </Modal>
    </div>
  );
}
