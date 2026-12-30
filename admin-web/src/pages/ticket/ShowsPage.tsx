import { useEffect, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Alert,
  App,
  Badge,
  Button,
  Card,
  Descriptions,
  Drawer,
  Dropdown,
  Form,
  Input,
  InputNumber,
  Modal,
  Radio,
  Select,
  Space,
  Switch,
  Table,
  Tag,
  Typography,
  Upload,
} from 'antd';
import type { MenuProps } from 'antd';
import {
  ClearOutlined,
  DownloadOutlined,
  EditOutlined,
  EyeOutlined,
  InboxOutlined,
  ReloadOutlined,
  UploadOutlined,
} from '@ant-design/icons';
import { showsApi, type ClearPreviewResult, type ShowRecord } from '@/api/shows';
import { Permission } from '@/components/Permission';
import { MigrationManager } from './MigrationManager';
import {
  PERF_STATE_META,
  SHOW_STATUS_META,
  SOURCE_LABELS,
  fmtDateTime,
} from '@/utils/labels';

const { Text } = Typography;

export function ShowsPage() {
  const { message } = App.useApp();
  const queryClient = useQueryClient();

  const [keyword, setKeyword] = useState('');
  const [source, setSource] = useState<string | undefined>();
  const [city, setCity] = useState<string | undefined>();
  const [category, setCategory] = useState<string | undefined>();
  const [status, setStatus] = useState<string | undefined>();
  const [perfState, setPerfState] = useState<string | undefined>();
  const [detailPending, setDetailPending] = useState<boolean | undefined>();
  const [dedupe, setDedupe] = useState(true);
  const [sortBy, setSortBy] = useState('last_confirmed_at');
  const [desc, setDesc] = useState(true);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(50);
  const [selectedRowKeys, setSelectedRowKeys] = useState<React.Key[]>([]);

  const [detailShow, setDetailShow] = useState<ShowRecord | null>(null);
  const [editingShow, setEditingShow] = useState<ShowRecord | null>(null);
  const [importOpen, setImportOpen] = useState(false);
  const [importLicense, setImportLicense] = useState<number | null>(null);
  const [importing, setImporting] = useState(false);
  const [clearOpen, setClearOpen] = useState(false);
  const [clearScope, setClearScope] = useState<'selected' | 'filtered' | 'all'>('filtered');
  const [clearPreview, setClearPreview] = useState<ClearPreviewResult | null>(null);
  const [clearing, setClearing] = useState(false);
  const [exporting, setExporting] = useState(false);

  const [editForm] = Form.useForm();

  useEffect(() => {
    if (editingShow) {
      editForm.setFieldsValue({
        title: editingShow.title,
        category: editingShow.category,
        status: editingShow.status,
        city: editingShow.venue?.city,
        venue_name: editingShow.venue?.name,
        min_price: editingShow.price?.min_price,
        max_price: editingShow.price?.max_price,
      });
    }
  }, [editingShow, editForm]);

  const filterParams = {
    source,
    city,
    category,
    status,
    perf_state: perfState,
    keyword: keyword || undefined,
    detail_pending: detailPending,
    dedupe,
  };

  const facetsQuery = useQuery({
    queryKey: ['shows-facets'],
    queryFn: showsApi.getFacets,
  });

  const listQuery = useQuery({
    queryKey: ['shows-list', filterParams, sortBy, desc, page, pageSize],
    queryFn: () =>
      showsApi.list({
        ...filterParams,
        sort_by: sortBy,
        desc,
        page,
        pageSize,
      }),
  });

  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: ['shows-list'] });
    queryClient.invalidateQueries({ queryKey: ['shows-facets'] });
  };

  const handleExport = async (fmt: 'xlsx' | 'csv' | 'json') => {
    setExporting(true);
    try {
      await showsApi.exportShows(fmt, {
        ...filterParams,
        ids: selectedRowKeys.length > 0 ? selectedRowKeys.map(String) : undefined,
      });
      message.success(`已开始下载 ${fmt.toUpperCase()} 导出文件`);
    } catch (err) {
      message.error(err instanceof Error ? err.message : '导出失败');
    } finally {
      setExporting(false);
    }
  };

  const exportMenu: MenuProps['items'] = [
    { key: 'xlsx', label: '导出 Excel（36 列标准台账）', onClick: () => handleExport('xlsx') },
    { key: 'csv', label: '导出 CSV', onClick: () => handleExport('csv') },
    { key: 'json', label: '导出 JSON', onClick: () => handleExport('json') },
  ];

  const loadClearPreview = async (scope: 'selected' | 'filtered' | 'all') => {
    setClearScope(scope);
    try {
      const res = await showsApi.previewClear({
        ...filterParams,
        scope,
        ids: scope === 'selected' ? selectedRowKeys.map(String) : [],
      });
      setClearPreview(res);
    } catch (err) {
      message.error(err instanceof Error ? err.message : '计算清除范围失败');
    }
  };

  const handleOpenClear = () => {
    const initialScope = selectedRowKeys.length > 0 ? 'selected' : 'filtered';
    setClearOpen(true);
    loadClearPreview(initialScope);
  };

  const handleConfirmClear = async () => {
    setClearing(true);
    try {
      const res = await showsApi.clear({
        ...filterParams,
        scope: clearScope,
        ids: clearScope === 'selected' ? selectedRowKeys.map(String) : [],
      });
      message.success(res.message);
      setClearOpen(false);
      setSelectedRowKeys([]);
      refresh();
    } catch (err) {
      message.error(err instanceof Error ? err.message : '清除数据失败');
    } finally {
      setClearing(false);
    }
  };

  const handleSaveEdit = async (values: {
    title: string;
    category?: string;
    status?: string;
    city?: string;
    venue_name?: string;
    min_price?: number;
    max_price?: number;
  }) => {
    if (!editingShow) return;
    try {
      const patch: Record<string, unknown> = {
        title: values.title,
        category: values.category,
        status: values.status,
        venue: {
          ...(editingShow.venue || {}),
          city: values.city,
          name: values.venue_name,
        },
        price: {
          ...(editingShow.price || {}),
          min_price: values.min_price ?? null,
          max_price: values.max_price ?? null,
        },
      };
      const res = await showsApi.update(editingShow.id, patch);
      message.success(res.message);
      setEditingShow(null);
      refresh();
    } catch (err) {
      message.error(err instanceof Error ? err.message : '保存修改失败');
    }
  };

  const formatPrice = (p?: ShowRecord['price']) => {
    if (!p) return '-';
    if (p.min_price != null && p.max_price != null) {
      return p.min_price === p.max_price
        ? `¥${p.min_price}`
        : `¥${p.min_price} ~ ¥${p.max_price}`;
    }
    if (p.min_price != null) return `¥${p.min_price} 起`;
    return p.raw || '-';
  };

  return (
    <Card className="page-card">
      <div className="filter-toolbar show-filters">
        <Input.Search
          allowClear
          placeholder="搜索演出标题关键词"
          onSearch={(val) => {
            setKeyword(val.trim());
            setPage(1);
          }}
        />
        <Select
          allowClear
          showSearch
          placeholder="票务来源"
          value={source}
          onChange={(v) => {
            setSource(v);
            setPage(1);
          }}
          options={(facetsQuery.data?.sources || Object.keys(SOURCE_LABELS)).map((s) => ({
            value: s,
            label: SOURCE_LABELS[s] || s,
          }))}
        />
        <Select
          allowClear
          showSearch
          placeholder="城市"
          value={city}
          onChange={(v) => {
            setCity(v);
            setPage(1);
          }}
          options={(facetsQuery.data?.cities || []).map((c) => ({ value: c, label: c }))}
        />
        <Select
          allowClear
          showSearch
          placeholder="分类"
          value={category}
          onChange={(v) => {
            setCategory(v);
            setPage(1);
          }}
          options={(facetsQuery.data?.categories || []).map((c) => ({ value: c, label: c }))}
        />
        <Select
          allowClear
          placeholder="售票状态"
          value={status}
          onChange={(v) => {
            setStatus(v);
            setPage(1);
          }}
          options={Object.entries(SHOW_STATUS_META).map(([value, m]) => ({
            value,
            label: m.label,
          }))}
        />
        <Select
          allowClear
          placeholder="演出进程"
          value={perfState}
          onChange={(v) => {
            setPerfState(v);
            setPage(1);
          }}
          options={Object.entries(PERF_STATE_META).map(([value, m]) => ({
            value,
            label: m.label,
          }))}
        />
        <Select
          allowClear
          placeholder="详情完整度"
          value={detailPending === undefined ? undefined : detailPending ? 'pending' : 'complete'}
          onChange={(v) => {
            setDetailPending(v === undefined ? undefined : v === 'pending');
            setPage(1);
          }}
          options={[
            { value: 'complete', label: '详情完整' },
            { value: 'pending', label: '待补详情' },
          ]}
        />
        <Space size={6}>
          <Text type="secondary" style={{ fontSize: 12.5 }}>
            跨渠道去重
          </Text>
          <Switch
            size="small"
            checked={dedupe}
            onChange={(checked) => {
              setDedupe(checked);
              setPage(1);
            }}
          />
        </Space>
      </div>

      <div className="page-toolbar">
        <div className="toolbar-group">
          <Button icon={<ReloadOutlined />} loading={listQuery.isFetching} onClick={refresh}>
            刷新
          </Button>
          {selectedRowKeys.length > 0 && (
            <Tag color="blue">已勾选 {selectedRowKeys.length} 条记录</Tag>
          )}
        </div>

        <div className="toolbar-group">
          <Permission code="ticket:show:edit">
            <MigrationManager refresh={refresh} retry={(license) => {
              setImportLicense(license);
              setImportOpen(true);
            }} />
            <Button icon={<UploadOutlined />} onClick={() => { setImportLicense(null); setImportOpen(true); }}>
              导入历史 SQLite
            </Button>
          </Permission>
          <Permission code="ticket:show:export">
            <Dropdown menu={{ items: exportMenu }}>
              <Button type="primary" icon={<DownloadOutlined />} loading={exporting}>
                导出台账
              </Button>
            </Dropdown>
          </Permission>
          <Permission code="ticket:show:delete">
            <Button danger icon={<ClearOutlined />} onClick={handleOpenClear}>
              清除数据
            </Button>
          </Permission>
        </div>
      </div>

      <Table
        rowKey="id"
        size="middle"
        loading={listQuery.isLoading}
        dataSource={listQuery.data?.items || []}
        tableLayout="fixed"
        scroll={{ x: 1180 }}
        rowSelection={{
          selectedRowKeys,
          onChange: (keys) => setSelectedRowKeys(keys),
        }}
        onChange={(_pag, _filters, sorter) => {
          const s = Array.isArray(sorter) ? sorter[0] : sorter;
          if (s?.field) {
            setSortBy(String(s.field));
            setDesc(s.order === 'descend');
          }
        }}
        pagination={{
          current: page,
          pageSize,
          total: listQuery.data?.total || 0,
          showSizeChanger: true,
          pageSizeOptions: ['20', '50', '100', '200'],
          showTotal: (t) => `共 ${t} 条演出记录`,
          onChange: (p, ps) => {
            setPage(p);
            setPageSize(ps);
          },
        }}
        columns={[
          {
            title: '演出标题',
            dataIndex: 'title',
            render: (title: string, r: ShowRecord) => (
              <div>
                <Space size={6} wrap>
                  <Text strong>{title}</Text>
                  {(r.channel_offers?.length || 0) > 1 && (
                    <Badge
                      count={`${r.channel_offers?.length}渠道`}
                      style={{ backgroundColor: '#2563eb' }}
                    />
                  )}
                </Space>
                <div style={{ fontSize: 12, color: 'var(--daxi-text-muted)' }}>
                  {r.venue?.name || '-'}
                </div>
              </div>
            ),
          },
          {
            title: '来源',
            dataIndex: 'source',
            width: 100,
            render: (v: string) => <Tag color="geekblue">{SOURCE_LABELS[v] || v}</Tag>,
          },
          {
            title: '城市 / 分类',
            width: 108,
            render: (_: unknown, r: ShowRecord) => (
              <div>
                <div>{r.venue?.city || '-'}</div>
                <Text type="secondary" style={{ fontSize: 12 }}>
                  {r.category || '-'}
                </Text>
              </div>
            ),
          },
          {
            title: '演出时间',
            dataIndex: 'start_time',
            sorter: true,
            width: 156,
            render: (v?: string) => <span className="tabular-nums">{fmtDateTime(v)}</span>,
          },
          {
            title: '票价区间',
            dataIndex: 'min_price',
            sorter: true,
            width: 112,
            render: (_: unknown, r: ShowRecord) => (
              <span className="tabular-nums">{formatPrice(r.price)}</span>
            ),
          },
          {
            title: '状态',
            width: 100,
            render: (_: unknown, r: ShowRecord) => {
              const st = SHOW_STATUS_META[r.status || 'unknown'] || SHOW_STATUS_META.unknown;
              const ps = r.perf_state ? PERF_STATE_META[r.perf_state] : null;
              return (
                <Space size={4} wrap>
                  <Tag color={st.color}>{st.label}</Tag>
                  {ps && <Tag color={ps.color}>{ps.label}</Tag>}
                </Space>
              );
            },
          },
          {
            title: '最近确认时间',
            dataIndex: 'last_confirmed_at',
            sorter: true,
            width: 156,
            render: (_: unknown, r: ShowRecord) => (
              <span className="tabular-nums">
                {fmtDateTime(r.last_confirmed_at || r.crawled_at)}
              </span>
            ),
          },
          {
            title: '关联管理员',
            width: 148,
            render: (_: unknown, r: ShowRecord) => (
              <Space size={4} wrap>
                {r.last_license_admin?.username ? (
                  <Tag color="purple">
                    {r.last_license_admin.username}
                    {r.last_license_admin.real_name &&
                      `（${r.last_license_admin.real_name}）`}
                  </Tag>
                ) : (
                  <Text type="secondary">未关联管理员</Text>
                )}
              </Space>
            ),
          },
          {
            title: '操作',
            width: 144,
            render: (_: unknown, r: ShowRecord) => (
              <Space size={2}>
                <Button
                  size="small"
                  type="link"
                  icon={<EyeOutlined />}
                  onClick={async () => {
                    try {
                      const full = await showsApi.getDetail(r.id);
                      setDetailShow(full);
                    } catch {
                      setDetailShow(r);
                    }
                  }}
                >
                  详情
                </Button>
                <Permission code="ticket:show:edit">
                  <Button
                    size="small"
                    type="link"
                    icon={<EditOutlined />}
                    onClick={() => setEditingShow(r)}
                  >
                    编辑
                  </Button>
                </Permission>
              </Space>
            ),
          },
        ]}
      />

      {/* 详情抽屉 */}
      <Drawer
        title={detailShow?.title || '演出详情'}
        size={760}
        open={detailShow !== null}
        onClose={() => setDetailShow(null)}
      >
        {detailShow && (
          <Space orientation="vertical" size={16} style={{ width: '100%' }}>
            <Descriptions bordered size="small" column={2}>
              <Descriptions.Item label="内部 ID" span={2}>
                <span className="mono">{detailShow.id}</span>
              </Descriptions.Item>
              <Descriptions.Item label="来源平台">
                {SOURCE_LABELS[detailShow.source] || detailShow.source}
              </Descriptions.Item>
              <Descriptions.Item label="分类">{detailShow.category || '-'}</Descriptions.Item>
              <Descriptions.Item label="城市">{detailShow.venue?.city || '-'}</Descriptions.Item>
              <Descriptions.Item label="场馆">{detailShow.venue?.name || '-'}</Descriptions.Item>
              <Descriptions.Item label="演出时间">
                {fmtDateTime(detailShow.start_time)}
              </Descriptions.Item>
              <Descriptions.Item label="票价区间">
                {formatPrice(detailShow.price)}
              </Descriptions.Item>
              <Descriptions.Item label="节假日">{detailShow.holiday || '-'}</Descriptions.Item>
              <Descriptions.Item label="详情链接">
                {detailShow.url ? (
                  <a href={detailShow.url} target="_blank" rel="noreferrer">
                    打开原站页面
                  </a>
                ) : (
                  '-'
                )}
              </Descriptions.Item>
            </Descriptions>

            {detailShow.sessions && detailShow.sessions.length > 0 && (
              <Card size="small" title={`场次与票档明细（${detailShow.sessions.length} 场）`}>
                <Table
                  rowKey={(s, idx) => `${s.session_id || idx}`}
                  size="small"
                  pagination={false}
                  dataSource={detailShow.sessions}
                  columns={[
                    { title: '场次名称', dataIndex: 'name', width: 200 },
                    {
                      title: '开演时间',
                      dataIndex: 'start_time',
                      width: 160,
                      render: (v?: string) => fmtDateTime(v),
                    },
                    {
                      title: '票档',
                      render: (_: unknown, s) => (
                        <Space size={4} wrap>
                          {(s.ticket_tiers || []).map((t, i) => (
                            <Tag key={i} color={t.available === false ? 'default' : 'blue'}>
                              {t.name || (t.price != null ? `¥${t.price}` : '未知票档')}
                            </Tag>
                          ))}
                        </Space>
                      ),
                    },
                  ]}
                />
              </Card>
            )}
          </Space>
        )}
      </Drawer>

      {/* 编辑演出 */}
      <Modal
        title="编辑演出信息"
        open={editingShow !== null}
        onCancel={() => setEditingShow(null)}
        onOk={() => editForm.submit()}
        destroyOnHidden
      >
        <Form form={editForm} layout="vertical" onFinish={handleSaveEdit}>
          <Form.Item name="title" label="演出标题" rules={[{ required: true }]}>
            <Input />
          </Form.Item>
          <Form.Item name="category" label="分类">
            <Input />
          </Form.Item>
          <Form.Item name="status" label="售票状态">
            <Select
              options={Object.entries(SHOW_STATUS_META).map(([value, m]) => ({
                value,
                label: m.label,
              }))}
            />
          </Form.Item>
          <Form.Item name="city" label="城市">
            <Input />
          </Form.Item>
          <Form.Item name="venue_name" label="场馆">
            <Input />
          </Form.Item>
          <Space style={{ width: '100%' }}>
            <Form.Item name="min_price" label="最低票价">
              <InputNumber min={0} />
            </Form.Item>
            <Form.Item name="max_price" label="最高票价">
              <InputNumber min={0} />
            </Form.Item>
          </Space>
        </Form>
      </Modal>

      {/* 导入历史 SQLite */}
      <Modal
        title="导入本地历史 SQLite（daxi.sqlite3）"
        open={importOpen}
        onCancel={() => !importing && setImportOpen(false)}
        footer={null}
      >
        <Alert
          type="info"
          showIcon
          style={{ marginBottom: 14 }}
          title="历史演出将合并到共享库"
          description="此处上传整个文件。请先关闭旧客户端，确认客户已授权并保留备份。系统按场次合并，人工修订也会共享，采集记录按客户保存。单文件上限 200 MB。"
        />
        <InputNumber value={importLicense} min={1} precision={0} disabled={importing}
          style={{ width: '100%', marginBottom: 14 }} onChange={setImportLicense}
          placeholder="客户授权编号（非密钥），留空将按独立离线库保存" />
        <Upload.Dragger
          accept=".sqlite3,.db,.sqlite"
          multiple={false}
          showUploadList={false}
          disabled={importing}
          customRequest={async (opts) => {
            setImporting(true);
            try {
              const res = await showsApi.importSqlite(opts.file as File, importLicense);
              void queryClient.invalidateQueries({ queryKey: ['migrations'] });
              const s = res.data.summary;
              if (s.shows_invalid || s.raw_invalid || s.runs_invalid || s.conflicts) {
                message.warning(res.message, 10);
              } else {
                message.success(res.message);
                setImportOpen(false);
              }
              refresh();
              opts.onSuccess?.(res.data);
            } catch (err) {
              message.error(err instanceof Error ? err.message : '导入失败');
              opts.onError?.(err as Error);
            } finally {
              setImporting(false);
            }
          }}
        >
          <p className="ant-upload-drag-icon">
            <InboxOutlined />
          </p>
          <p className="ant-upload-text">点击或拖拽 daxi.sqlite3 到此上传合并</p>
        </Upload.Dragger>
      </Modal>

      {/* 安全预览清除 */}
      <Modal
        title="安全预览并清除云端演出数据"
        open={clearOpen}
        onCancel={() => setClearOpen(false)}
        onOk={handleConfirmClear}
        okText="确认永久清除"
        okButtonProps={{ danger: true, loading: clearing, disabled: !clearPreview }}
      >
        <Space orientation="vertical" size={14} style={{ width: '100%' }}>
          <Radio.Group
            value={clearScope}
            onChange={(e) => loadClearPreview(e.target.value)}
            options={[
              {
                label: `已勾选记录 (${selectedRowKeys.length})`,
                value: 'selected',
                disabled: selectedRowKeys.length === 0,
              },
              { label: '当前筛选结果', value: 'filtered' },
              { label: '全部云端演出库', value: 'all' },
            ]}
          />

          {clearPreview && (
            <Alert
              type="warning"
              showIcon
              title={`本次清除预计影响 ${clearPreview.events} 个去重事件 / ${clearPreview.channel_rows} 条场次记录 / ${clearPreview.raw_items} 条原始详情`}
              description="清除操作不可撤销，请仔细核对影响数量后再确认。"
            />
          )}
        </Space>
      </Modal>
    </Card>
  );
}
