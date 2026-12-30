import { useMemo, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import dayjs, { type Dayjs } from 'dayjs';
import {
  Alert,
  Button,
  Card,
  Col,
  Collapse,
  DatePicker,
  Descriptions,
  Drawer,
  Empty,
  Input,
  Row,
  Select,
  Space,
  Table,
  Tag,
  Tooltip,
  Typography,
} from 'antd';
import {
  CheckCircleOutlined,
  ClockCircleOutlined,
  DatabaseOutlined,
  EyeOutlined,
  HistoryOutlined,
  ReloadOutlined,
  WarningOutlined,
} from '@ant-design/icons';
import { crawlRunsApi, type CrawlRunItem } from '@/api/crawlRuns';
import { systemApi } from '@/api/system';
import { useAuthStore } from '@/stores/authStore';
import { SOURCE_LABELS } from '@/utils/labels';
import {
  computeDatePresetRange,
  formatLicenseAdmin,
  formatUtcToLocal,
  SHOW_DATE_PRESETS,
  sourceLabel,
} from '@/utils/showFormatters';

const { Text } = Typography;
const { RangePicker } = DatePicker;

const RUN_STATUS_META: Record<
  CrawlRunItem['status'],
  { color: string; label: string }
> = {
  succeeded: { color: 'green', label: '成功' },
  partial: { color: 'orange', label: '部分成功' },
  failed: { color: 'red', label: '失败' },
};

const PACE_LABELS: Record<string, string> = {
  safe: '超稳防封控',
  gentle: '稳妥',
  standard: '标准均衡',
};

function formatDuration(seconds: number | null): string {
  if (seconds == null || !Number.isFinite(seconds)) return '-';
  if (seconds < 60) return `${seconds}秒`;
  const mins = Math.floor(seconds / 60);
  const secs = seconds % 60;
  if (mins < 60) return secs > 0 ? `${mins}分${secs}秒` : `${mins}分钟`;
  const hrs = Math.floor(mins / 60);
  const remMins = mins % 60;
  return remMins > 0 ? `${hrs}小时${remMins}分` : `${hrs}小时`;
}

export function CrawlRunsPage() {
  const queryClient = useQueryClient();
  const currentUser = useAuthStore((s) => s.user);
  const canViewAll = Boolean(currentUser?.canViewAllData ?? currentUser?.isSuperuser);

  const [keywordInput, setKeywordInput] = useState('');
  const [keyword, setKeyword] = useState('');
  const [ownerUserId, setOwnerUserId] = useState<number | undefined>();
  const [licenseId, setLicenseId] = useState<number | undefined>();
  const [source, setSource] = useState<string | undefined>();
  const [status, setStatus] = useState<'succeeded' | 'partial' | 'failed' | undefined>();
  const [dateFrom, setDateFrom] = useState<string | undefined>();
  const [dateTo, setDateTo] = useState<string | undefined>();
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [detailRun, setDetailRun] = useState<CrawlRunItem | null>(null);

  const userOptionsQuery = useQuery({
    queryKey: ['system-user-options'],
    queryFn: systemApi.listUserOptions,
    enabled: canViewAll,
  });

  const effectiveOwnerId = canViewAll ? ownerUserId : undefined;

  const summaryQuery = useQuery({
    queryKey: ['crawl-runs-summary', effectiveOwnerId],
    queryFn: () => crawlRunsApi.getSummary(effectiveOwnerId),
  });

  const listParams = useMemo(
    () => ({
      owner_user_id: effectiveOwnerId,
      license_id: licenseId,
      source,
      status,
      keyword: keyword || undefined,
      date_from: dateFrom,
      date_to: dateTo,
      page,
      pageSize,
    }),
    [effectiveOwnerId, licenseId, source, status, keyword, dateFrom, dateTo, page, pageSize],
  );

  const listQuery = useQuery({
    queryKey: ['crawl-runs-list', listParams],
    queryFn: () => crawlRunsApi.list(listParams),
  });

  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: ['crawl-runs-summary'] });
    void queryClient.invalidateQueries({ queryKey: ['crawl-runs-list'] });
  };

  const rangePresets = useMemo(
    () =>
      SHOW_DATE_PRESETS.slice(0, 4).map((preset) => {
        const [f, t] = computeDatePresetRange(preset);
        return {
          label: preset.label,
          value: [dayjs(f), dayjs(t)] as [Dayjs, Dayjs],
        };
      }),
    [],
  );

  const pickerValue: [Dayjs, Dayjs] | null =
    dateFrom && dateTo ? [dayjs(dateFrom), dayjs(dateTo)] : null;

  const sourceOptions = useMemo(
    () =>
      Object.entries(SOURCE_LABELS).map(([value, label]) => ({
        value,
        label,
      })),
    [],
  );

  const licenseOptions = useMemo(
    () =>
      (summaryQuery.data?.licenses || []).map((lic) => ({
        value: lic.id,
        label: lic.deviceName ? `${lic.label} · ${lic.deviceName}` : `${lic.label} (${lic.keyMask})`,
      })),
    [summaryQuery.data?.licenses],
  );

  const handleReset = () => {
    setKeywordInput('');
    setKeyword('');
    setOwnerUserId(undefined);
    setLicenseId(undefined);
    setSource(undefined);
    setStatus(undefined);
    setDateFrom(undefined);
    setDateTo(undefined);
    setPage(1);
  };

  const openDetail = async (row: CrawlRunItem) => {
    try {
      const full = await crawlRunsApi.getDetail(row.id);
      setDetailRun(full);
    } catch {
      setDetailRun(row);
    }
  };

  const summary = summaryQuery.data;
  const abnormalCount = (summary?.failedRuns || 0) + (summary?.partialRuns || 0);

  return (
    <Space orientation="vertical" size={14} style={{ width: '100%' }}>
      <Row gutter={[12, 12]}>
        <Col xs={12} lg={6}>
          <Card className="kpi-card" styles={{ body: { padding: '14px 16px' } }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 6 }}>
              <Text type="secondary" style={{ fontSize: 12.5 }}>
                累计采集任务
              </Text>
              <HistoryOutlined style={{ color: '#2563eb' }} />
            </div>
            <div className="kpi-value">{(summary?.totalRuns ?? 0).toLocaleString()}</div>
          </Card>
        </Col>
        <Col xs={12} lg={6}>
          <Card className="kpi-card" styles={{ body: { padding: '14px 16px' } }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 6 }}>
              <Text type="secondary" style={{ fontSize: 12.5 }}>
                今日上报任务
              </Text>
              <ClockCircleOutlined style={{ color: '#0284c7' }} />
            </div>
            <div className="kpi-value">{(summary?.todayRuns ?? 0).toLocaleString()}</div>
          </Card>
        </Col>
        <Col xs={12} lg={6}>
          <Card className="kpi-card" styles={{ body: { padding: '14px 16px' } }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 6 }}>
              <Text type="secondary" style={{ fontSize: 12.5 }}>
                今日入库场次
              </Text>
              <DatabaseOutlined style={{ color: '#16a34a' }} />
            </div>
            <div className="kpi-value">{(summary?.todayShows ?? 0).toLocaleString()}</div>
          </Card>
        </Col>
        <Col xs={12} lg={6}>
          <Card className="kpi-card" styles={{ body: { padding: '14px 16px' } }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 6 }}>
              <Text type="secondary" style={{ fontSize: 12.5 }}>
                异常 / 部分完成
              </Text>
              {abnormalCount > 0 ? (
                <WarningOutlined style={{ color: '#d97706' }} />
              ) : (
                <CheckCircleOutlined style={{ color: '#16a34a' }} />
              )}
            </div>
            <div style={{ display: 'flex', alignItems: 'baseline', gap: 8, flexWrap: 'wrap' }}>
              <span className="kpi-value">{abnormalCount.toLocaleString()}</span>
              {abnormalCount > 0 && (
                <Space size={4}>
                  {(summary?.partialRuns ?? 0) > 0 && (
                    <Tag color="orange" style={{ marginInlineEnd: 0 }}>
                      部分 {summary?.partialRuns}
                    </Tag>
                  )}
                  {(summary?.failedRuns ?? 0) > 0 && (
                    <Tag color="red" style={{ marginInlineEnd: 0 }}>
                      失败 {summary?.failedRuns}
                    </Tag>
                  )}
                </Space>
              )}
            </div>
          </Card>
        </Col>
      </Row>

      <Card className="page-card">
        <div className="show-action-bar" style={{ marginBottom: 14 }}>
          <Input.Search
            size="small"
            allowClear
            placeholder={canViewAll ? '搜索账号、设备、城市或报错...' : '搜索设备、城市或报错...'}
            value={keywordInput}
            onChange={(e) => {
              const v = e.target.value;
              setKeywordInput(v);
              if (!v) {
                setKeyword('');
                setPage(1);
              }
            }}
            onSearch={(val) => {
              setKeyword(val.trim());
              setPage(1);
            }}
            style={{ width: 230, maxWidth: '100%' }}
          />

          {canViewAll && (
            <Select
              size="small"
              allowClear
              showSearch
              optionFilterProp="label"
              placeholder="全部归属账号"
              value={ownerUserId}
              onChange={(v) => {
                setOwnerUserId(v);
                setLicenseId(undefined);
                setPage(1);
              }}
              options={(userOptionsQuery.data || []).map((u) => ({
                value: u.id,
                label: u.realName ? `${u.username}（${u.realName}）` : u.username,
              }))}
              style={{ width: 170 }}
            />
          )}

          <Select
            size="small"
            allowClear
            showSearch
            optionFilterProp="label"
            placeholder="全部关联授权"
            value={licenseId}
            onChange={(v) => {
              setLicenseId(v);
              setPage(1);
            }}
            options={licenseOptions}
            style={{ width: 200 }}
          />

          <Select
            size="small"
            allowClear
            showSearch
            optionFilterProp="label"
            placeholder="全部采集平台"
            value={source}
            onChange={(v) => {
              setSource(v);
              setPage(1);
            }}
            options={sourceOptions}
            style={{ width: 152 }}
          />

          <Select
            size="small"
            allowClear
            placeholder="全部状态"
            value={status}
            onChange={(v) => {
              setStatus(v);
              setPage(1);
            }}
            options={Object.entries(RUN_STATUS_META).map(([value, m]) => ({
              value,
              label: m.label,
            }))}
            style={{ width: 112 }}
          />

          <RangePicker
            size="small"
            allowClear
            value={pickerValue}
            presets={rangePresets}
            placeholder={['上报开始日期', '上报结束日期']}
            onChange={(vals) => {
              if (vals?.[0] && vals?.[1]) {
                setDateFrom(vals[0].format('YYYY-MM-DD'));
                setDateTo(vals[1].format('YYYY-MM-DD'));
              } else {
                setDateFrom(undefined);
                setDateTo(undefined);
              }
              setPage(1);
            }}
          />

          <Button size="small" onClick={handleReset}>
            重置
          </Button>
          <Button
            size="small"
            icon={<ReloadOutlined />}
            loading={listQuery.isFetching}
            onClick={refresh}
          >
            刷新
          </Button>
        </div>

        <Table<CrawlRunItem>
          className="shows-desktop-table"
          rowKey="id"
          size="small"
          loading={listQuery.isLoading || listQuery.isFetching}
          dataSource={listQuery.data?.items || []}
          tableLayout="fixed"
          scroll={{ x: 1050 }}
          locale={{
            emptyText: (
              <Empty
                image={Empty.PRESENTED_IMAGE_SIMPLE}
                description="暂无桌面端上报的采集记录"
              />
            ),
          }}
          pagination={{
            current: page,
            pageSize,
            total: listQuery.data?.total ?? 0,
            showSizeChanger: true,
            pageSizeOptions: ['20', '50', '100'],
            showTotal: (t, range) =>
              t > 0
                ? `当前显示 ${range[0]}-${range[1]} / 共 ${t} 条采集记录`
                : '共 0 条采集记录',
            onChange: (p, ps) => {
              setPage(p);
              setPageSize(ps);
            },
          }}
          columns={[
            {
              title: '编号',
              dataIndex: 'id',
              width: 58,
              render: (id: number) => <span className="mono">#{id}</span>,
            },
            {
              title: '上报时间',
              dataIndex: 'createdAt',
              width: 142,
              render: (v: string | null) => (
                <span className="tabular-nums">{formatUtcToLocal(v) || '-'}</span>
              ),
            },
            {
              title: '归属账号 / 设备',
              width: 172,
              render: (_: unknown, r: CrawlRunItem) => {
                const adminText = formatLicenseAdmin(r.licenseAdmin);
                const deviceText =
                  r.deviceName ||
                  (r.deviceFingerprint ? `${r.deviceFingerprint.slice(0, 12)}…` : '');
                return (
                  <div style={{ minWidth: 0 }}>
                    {adminText ? (
                      <Tooltip title={adminText}>
                        <Tag color="purple" className="show-source-tag">
                          {adminText}
                        </Tag>
                      </Tooltip>
                    ) : (
                      <Tag className="show-source-tag">
                        {r.licenseId != null ? '未关联账号' : '独立离线导入'}
                      </Tag>
                    )}
                    {deviceText && (
                      <div
                        style={{
                          fontSize: 11.5,
                          color: 'var(--daxi-text-muted)',
                          overflow: 'hidden',
                          textOverflow: 'ellipsis',
                          whiteSpace: 'nowrap',
                          marginTop: 2,
                        }}
                        title={deviceText}
                      >
                        {deviceText}
                      </div>
                    )}
                  </div>
                );
              },
            },
            {
              title: '采集平台',
              width: 184,
              render: (_: unknown, r: CrawlRunItem) => {
                if (r.sources.length === 0) return <span className="show-muted-dash">-</span>;
                const shown = r.sources.slice(0, 2);
                const rest = r.sources.length - shown.length;
                const allLabels = r.sources.map((s) => sourceLabel(s)).join('、');
                return (
                  <Tooltip title={allLabels}>
                    <Space size={4} wrap>
                      {shown.map((s) => (
                        <Tag key={s} color="geekblue" className="show-source-tag">
                          {sourceLabel(s)}
                        </Tag>
                      ))}
                      {rest > 0 && <Tag style={{ marginInlineEnd: 0 }}>+{rest}</Tag>}
                    </Space>
                  </Tooltip>
                );
              },
            },
            {
              title: '城市与范围',
              width: 136,
              render: (_: unknown, r: CrawlRunItem) => {
                const citiesText =
                  r.cities.length > 0
                    ? r.cities.length <= 3
                      ? r.cities.join('、')
                      : `${r.cities.slice(0, 3).join('、')} 等 ${r.cities.length} 城`
                    : '未指定城市';
                return (
                  <div style={{ minWidth: 0 }}>
                    <div
                      style={{
                        overflow: 'hidden',
                        textOverflow: 'ellipsis',
                        whiteSpace: 'nowrap',
                      }}
                      title={r.cities.join('、')}
                    >
                      {citiesText}
                    </div>
                    <Space size={4} style={{ marginTop: 2 }} wrap>
                      {r.mode === 'resume_detail' && (
                        <Tag color="cyan" style={{ marginInlineEnd: 0 }}>
                          断点续采
                        </Tag>
                      )}
                      {r.category && (
                        <Text type="secondary" style={{ fontSize: 11.5 }}>
                          {r.subcategory ? `${r.category}/${r.subcategory}` : r.category}
                        </Text>
                      )}
                    </Space>
                  </div>
                );
              },
            },
            {
              title: '采集结果',
              width: 142,
              render: (_: unknown, r: CrawlRunItem) => (
                <div className="tabular-nums">
                  <div>
                    <Text strong>入库 {r.showCount}</Text>
                    <Text type="secondary" style={{ fontSize: 12 }}>
                      {' '}
                      / 原始 {r.rawCount}
                    </Text>
                  </div>
                  {(r.newCount != null || r.duplicateCount != null) && (
                    <Text type="secondary" style={{ fontSize: 11.5 }}>
                      新增 {r.newCount ?? 0} · 重复 {r.duplicateCount ?? 0}
                    </Text>
                  )}
                </div>
              ),
            },
            {
              title: '耗时',
              dataIndex: 'durationSeconds',
              width: 66,
              render: (v: number | null) => (
                <span className="tabular-nums">{formatDuration(v)}</span>
              ),
            },
            {
              title: '状态',
              dataIndex: 'status',
              width: 78,
              render: (st: CrawlRunItem['status'], r: CrawlRunItem) => {
                const meta = RUN_STATUS_META[st] || RUN_STATUS_META.succeeded;
                return (
                  <Tooltip
                    title={r.errors.length > 0 ? r.errors.slice(0, 3).join('；') : undefined}
                  >
                    <Tag color={meta.color} style={{ marginInlineEnd: 0 }}>
                      {meta.label}
                    </Tag>
                  </Tooltip>
                );
              },
            },
            {
              title: '操作',
              width: 72,
              render: (_: unknown, r: CrawlRunItem) => (
                <Button
                  size="small"
                  type="link"
                  style={{ paddingInline: 4 }}
                  icon={<EyeOutlined />}
                  onClick={() => void openDetail(r)}
                >
                  详情
                </Button>
              ),
            },
          ]}
        />
      </Card>

      <Drawer
        title={
          <div>
            <div style={{ fontSize: 16, fontWeight: 600 }}>
              采集记录详情 {detailRun ? `#${detailRun.id}` : ''}
            </div>
            {detailRun && (
              <Text type="secondary" style={{ fontSize: 12, fontWeight: 400 }}>
                上报时间：{formatUtcToLocal(detailRun.createdAt) || '-'}
              </Text>
            )}
          </div>
        }
        size="min(760px, 96vw)"
        open={detailRun !== null}
        onClose={() => setDetailRun(null)}
        footer={
          <div style={{ display: 'flex', justifyContent: 'flex-end' }}>
            <Button onClick={() => setDetailRun(null)}>关闭窗口</Button>
          </div>
        }
      >
        {detailRun && (
          <Space orientation="vertical" size={16} style={{ width: '100%' }}>
            <Descriptions bordered size="small" column={{ xs: 1, sm: 2 }}>
              <Descriptions.Item label="执行状态">
                <Tag color={RUN_STATUS_META[detailRun.status].color}>
                  {RUN_STATUS_META[detailRun.status].label}
                </Tag>
              </Descriptions.Item>
              <Descriptions.Item label="任务模式">
                {detailRun.mode === 'resume_detail' ? '大麦断点续采' : '全量采集'}
                {detailRun.paceProfile
                  ? ` · ${PACE_LABELS[detailRun.paceProfile] || detailRun.paceProfile}`
                  : ''}
              </Descriptions.Item>
              <Descriptions.Item label="归属账号">
                {formatLicenseAdmin(detailRun.licenseAdmin) ||
                  (detailRun.licenseId != null ? '未关联账号' : '独立离线导入')}
              </Descriptions.Item>
              <Descriptions.Item label="密钥掩码">
                <span className="mono">{detailRun.keyMask || '-'}</span>
              </Descriptions.Item>
              <Descriptions.Item label="设备名称">
                {detailRun.deviceName || '-'}
                {detailRun.deviceOs ? ` (${detailRun.deviceOs})` : ''}
              </Descriptions.Item>
              <Descriptions.Item label="设备指纹">
                <span className="mono">
                  {detailRun.deviceFingerprint ? `${detailRun.deviceFingerprint.slice(0, 16)}…` : '-'}
                </span>
              </Descriptions.Item>
              <Descriptions.Item label="开始时间">
                <span className="tabular-nums">{formatUtcToLocal(detailRun.startedAt) || '-'}</span>
              </Descriptions.Item>
              <Descriptions.Item label="结束时间">
                <span className="tabular-nums">{formatUtcToLocal(detailRun.finishedAt) || '-'}</span>
              </Descriptions.Item>
              <Descriptions.Item label="任务耗时">
                <span className="tabular-nums">{formatDuration(detailRun.durationSeconds)}</span>
              </Descriptions.Item>
              <Descriptions.Item label="页数上限">
                {detailRun.maxPages > 0 ? `每城最多 ${detailRun.maxPages} 页` : '不限制'}
              </Descriptions.Item>
              <Descriptions.Item label="采集平台" span={2}>
                <Space size={[4, 4]} wrap>
                  {detailRun.sources.length > 0
                    ? detailRun.sources.map((s) => (
                        <Tag key={s} color="geekblue">
                          {sourceLabel(s)}
                        </Tag>
                      ))
                    : '-'}
                </Space>
              </Descriptions.Item>
              <Descriptions.Item label="采集城市" span={2}>
                {detailRun.cities.length > 0 ? detailRun.cities.join('、') : '未指定'}
              </Descriptions.Item>
              {(detailRun.category || detailRun.keywords.length > 0) && (
                <Descriptions.Item label="分类 / 关键词" span={2}>
                  {[
                    detailRun.category
                      ? detailRun.subcategory
                        ? `${detailRun.category}/${detailRun.subcategory}`
                        : detailRun.category
                      : '',
                    detailRun.keywords.length > 0 ? `关键词：${detailRun.keywords.join('、')}` : '',
                  ]
                    .filter(Boolean)
                    .join(' ｜ ')}
                </Descriptions.Item>
              )}
            </Descriptions>

            <Card size="small" title="入库与库存对照统计">
              <Descriptions bordered size="small" column={{ xs: 1, sm: 3 }}>
                <Descriptions.Item label="原始抓取">
                  <span className="tabular-nums">{detailRun.rawCount} 条</span>
                </Descriptions.Item>
                <Descriptions.Item label="规范化入库">
                  <span className="tabular-nums">{detailRun.showCount} 场</span>
                </Descriptions.Item>
                <Descriptions.Item label="台账可见 / 隐藏">
                  <span className="tabular-nums">
                    {detailRun.ledgerVisibleCount ?? '-'} / {detailRun.ledgerHiddenCount ?? '-'}
                  </span>
                </Descriptions.Item>
                <Descriptions.Item label="本次新增">
                  <span className="tabular-nums">
                    {detailRun.newCount != null ? `${detailRun.newCount} 场` : '-'}
                  </span>
                </Descriptions.Item>
                <Descriptions.Item label="重采确认（重复）">
                  <span className="tabular-nums">
                    {detailRun.duplicateCount != null ? `${detailRun.duplicateCount} 场` : '-'}
                  </span>
                </Descriptions.Item>
                <Descriptions.Item label="采集前后库存">
                  <span className="tabular-nums">
                    {detailRun.dbRowsBefore != null && detailRun.dbRowsAfter != null
                      ? `${detailRun.dbRowsBefore} → ${detailRun.dbRowsAfter}`
                      : '-'}
                  </span>
                </Descriptions.Item>
              </Descriptions>
            </Card>

            {Object.keys(detailRun.bySource).length > 0 && (
              <Card size="small" title="分平台采集明细">
                <Table
                  rowKey="source"
                  size="small"
                  pagination={false}
                  dataSource={Object.entries(detailRun.bySource).map(([s, count]) => ({
                    source: s,
                    label: sourceLabel(s),
                    count,
                  }))}
                  columns={[
                    { title: '平台', dataIndex: 'label' },
                    {
                      title: '原始抓取条数',
                      dataIndex: 'count',
                      align: 'right',
                      render: (v: number) => <strong className="tabular-nums">{v}</strong>,
                    },
                  ]}
                />
              </Card>
            )}

            {detailRun.errors.length > 0 && (
              <Card size="small" title={`异常报错（${detailRun.errors.length} 条）`}>
                <Space orientation="vertical" size={8} style={{ width: '100%' }}>
                  {detailRun.errors.map((err, idx) => (
                    <Alert key={idx} type="error" showIcon title={err} />
                  ))}
                </Space>
              </Card>
            )}

            {detailRun.payload && (
              <Collapse
                size="small"
                items={[
                  {
                    key: 'raw-json',
                    label: '查看原始上报报文（JSON）',
                    children: (
                      <pre className="code-block">
                        {JSON.stringify(detailRun.payload, null, 2)}
                      </pre>
                    ),
                  },
                ]}
              />
            )}
          </Space>
        )}
      </Drawer>
    </Space>
  );
}
