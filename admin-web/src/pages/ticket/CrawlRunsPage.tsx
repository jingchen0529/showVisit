import { useMemo, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import dayjs, { type Dayjs } from 'dayjs';
import {
  Alert,
  Button,
  Card,
  Collapse,
  DatePicker,
  Descriptions,
  Drawer,
  Empty,
  Input,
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
  SearchOutlined,
  UndoOutlined,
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

  const activeFilterCount = useMemo(() => {
    let count = 0;
    if (keyword) count += 1;
    if (effectiveOwnerId != null) count += 1;
    if (licenseId != null) count += 1;
    if (source) count += 1;
    if (status) count += 1;
    if (dateFrom || dateTo) count += 1;
    return count;
  }, [keyword, effectiveOwnerId, licenseId, source, status, dateFrom, dateTo]);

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
  const totalCount = listQuery.data?.total ?? 0;

  return (
    <div className="admin-page">
      <div className="admin-page-head">
        <div className="admin-page-head-main">
          <div className="admin-page-title-row">
            <h1 className="admin-page-title">采集记录</h1>
            <span className="admin-page-count-pill tabular-nums">
              共 {totalCount.toLocaleString()} 条
            </span>
          </div>
          <p className="admin-page-subtitle">
            追踪桌面端上报的采集任务耗时、入库增量、分平台明细与异常报错
          </p>
        </div>
        <div className="admin-page-head-actions">
          <Button
            icon={<ReloadOutlined />}
            loading={listQuery.isFetching || summaryQuery.isFetching}
            onClick={refresh}
          >
            刷新
          </Button>
        </div>
      </div>

      <div className="admin-kpi-grid">
        <div className="admin-kpi-card">
          <div className="admin-kpi-top">
            <span className="admin-kpi-label">累计采集任务</span>
            <span className="admin-kpi-icon admin-kpi-icon--blue">
              <HistoryOutlined />
            </span>
          </div>
          <div className="admin-kpi-value">{(summary?.totalRuns ?? 0).toLocaleString()}</div>
          <div className="admin-kpi-meta">
            <span>覆盖全部已上报桌面端任务</span>
          </div>
        </div>

        <div className="admin-kpi-card">
          <div className="admin-kpi-top">
            <span className="admin-kpi-label">今日上报任务</span>
            <span className="admin-kpi-icon admin-kpi-icon--cyan">
              <ClockCircleOutlined />
            </span>
          </div>
          <div className="admin-kpi-value">{(summary?.todayRuns ?? 0).toLocaleString()}</div>
          <div className="admin-kpi-meta">
            <span>按当前时区自然日统计</span>
          </div>
        </div>

        <div className="admin-kpi-card">
          <div className="admin-kpi-top">
            <span className="admin-kpi-label">今日入库场次</span>
            <span className="admin-kpi-icon admin-kpi-icon--green">
              <DatabaseOutlined />
            </span>
          </div>
          <div className="admin-kpi-value">{(summary?.todayShows ?? 0).toLocaleString()}</div>
          <div className="admin-kpi-meta">
            <span>已完成规范化清洗入库</span>
          </div>
        </div>

        <div className="admin-kpi-card">
          <div className="admin-kpi-top">
            <span className="admin-kpi-label">异常 / 部分完成</span>
            <span
              className={`admin-kpi-icon ${
                abnormalCount > 0 ? 'admin-kpi-icon--amber' : 'admin-kpi-icon--green'
              }`}
            >
              {abnormalCount > 0 ? <WarningOutlined /> : <CheckCircleOutlined />}
            </span>
          </div>
          <div className="admin-kpi-value">{abnormalCount.toLocaleString()}</div>
          <div className="admin-kpi-meta">
            {abnormalCount > 0 ? (
              <>
                {(summary?.partialRuns ?? 0) > 0 && (
                  <span className="admin-kpi-chip admin-kpi-chip--warn">
                    部分 {summary?.partialRuns}
                  </span>
                )}
                {(summary?.failedRuns ?? 0) > 0 && (
                  <span className="admin-kpi-chip admin-kpi-chip--danger">
                    失败 {summary?.failedRuns}
                  </span>
                )}
              </>
            ) : (
              <span className="admin-kpi-chip admin-kpi-chip--success">运行正常</span>
            )}
          </div>
        </div>
      </div>

      <Card className="page-card admin-filter-card">
        <div className="admin-filter-body">
          <div className="admin-filter-top">
            <div className="admin-filter-primary">
              <Space.Compact className="admin-search-box">
                <Input
                  allowClear
                  prefix={<SearchOutlined className="admin-search-icon" />}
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
                  onPressEnter={() => {
                    setKeyword(keywordInput.trim());
                    setPage(1);
                  }}
                />
                <Button
                  type="primary"
                  onClick={() => {
                    setKeyword(keywordInput.trim());
                    setPage(1);
                  }}
                >
                  搜索
                </Button>
              </Space.Compact>

              <RangePicker
                allowClear
                value={pickerValue}
                presets={rangePresets}
                placeholder={['上报开始日期', '上报结束日期']}
                style={{ width: 268, maxWidth: '100%' }}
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
            </div>

            <div className="admin-filter-actions">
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

          <div className={`admin-filter-grid${canViewAll ? ' cols-4' : ''}`}>
            {canViewAll && (
              <Select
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
              />
            )}

            <Select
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
            />

            <Select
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
            />

            <Select
              allowClear
              placeholder="全部执行状态"
              value={status}
              onChange={(v) => {
                setStatus(v);
                setPage(1);
              }}
              options={Object.entries(RUN_STATUS_META).map(([value, m]) => ({
                value,
                label: m.label,
              }))}
            />
          </div>
        </div>
      </Card>

      <Card className="page-card admin-table-card">
        <Table<CrawlRunItem>
          className="admin-table"
          rowKey="id"
          size="small"
          loading={listQuery.isLoading || listQuery.isFetching}
          dataSource={listQuery.data?.items || []}
          tableLayout="fixed"
          scroll={{ x: 1080 }}
          locale={{
            emptyText: (
              <Empty
                image={Empty.PRESENTED_IMAGE_SIMPLE}
                description="暂无符合条件的采集记录"
              />
            ),
          }}
          pagination={{
            current: page,
            pageSize,
            total: totalCount,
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
              width: 72,
              render: (id: number) => <span className="mono">#{id}</span>,
            },
            {
              title: '上报时间',
              dataIndex: 'createdAt',
              width: 156,
              render: (v: string | null) => (
                <span className="tabular-nums">{formatUtcToLocal(v) || '-'}</span>
              ),
            },
            {
              title: '归属账号 / 设备',
              width: 184,
              render: (_: unknown, r: CrawlRunItem) => {
                const adminText = formatLicenseAdmin(r.licenseAdmin);
                const deviceText =
                  r.deviceName ||
                  (r.deviceFingerprint ? `${r.deviceFingerprint.slice(0, 12)}…` : '');
                return (
                  <div className="table-cell-stack">
                    <div>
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
                    </div>
                    {deviceText && (
                      <div className="table-cell-sub" title={deviceText}>
                        {deviceText}
                      </div>
                    )}
                  </div>
                );
              },
            },
            {
              title: '采集平台',
              width: 186,
              render: (_: unknown, r: CrawlRunItem) => {
                if (r.sources.length === 0) return <span className="show-muted-dash">-</span>;
                const shown = r.sources.slice(0, 2);
                const rest = r.sources.length - shown.length;
                const allLabels = r.sources.map((s) => sourceLabel(s)).join('、');
                return (
                  <Tooltip title={allLabels}>
                    <div className="admin-tag-list">
                      {shown.map((s) => (
                        <Tag key={s} color="geekblue" className="show-source-tag">
                          {sourceLabel(s)}
                        </Tag>
                      ))}
                      {rest > 0 && <Tag>+{rest}</Tag>}
                    </div>
                  </Tooltip>
                );
              },
            },
            {
              title: '城市与范围',
              width: 152,
              render: (_: unknown, r: CrawlRunItem) => {
                const citiesText =
                  r.cities.length > 0
                    ? r.cities.length <= 3
                      ? r.cities.join('、')
                      : `${r.cities.slice(0, 3).join('、')} 等 ${r.cities.length} 城`
                    : '未指定城市';
                return (
                  <div className="table-cell-stack">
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
                    {(r.mode === 'resume_detail' || r.category) && (
                      <div className="admin-tag-list">
                        {r.mode === 'resume_detail' && <Tag color="cyan">断点续采</Tag>}
                        {r.category && (
                          <span className="table-cell-sub">
                            {r.subcategory ? `${r.category}/${r.subcategory}` : r.category}
                          </span>
                        )}
                      </div>
                    )}
                  </div>
                );
              },
            },
            {
              title: '采集结果',
              width: 150,
              render: (_: unknown, r: CrawlRunItem) => (
                <div className="table-cell-stack tabular-nums">
                  <div>
                    <Text strong>入库 {r.showCount}</Text>
                    <Text type="secondary" style={{ fontSize: 12 }}>
                      {' '}
                      / 原始 {r.rawCount}
                    </Text>
                  </div>
                  {(r.newCount != null || r.duplicateCount != null) && (
                    <span className="table-cell-sub">
                      新增 {r.newCount ?? 0} · 重复 {r.duplicateCount ?? 0}
                    </span>
                  )}
                </div>
              ),
            },
            {
              title: '耗时',
              dataIndex: 'durationSeconds',
              width: 96,
              render: (v: number | null) => (
                <span className="tabular-nums" style={{ whiteSpace: 'nowrap' }}>
                  {formatDuration(v)}
                </span>
              ),
            },
            {
              title: '状态',
              dataIndex: 'status',
              width: 88,
              render: (st: CrawlRunItem['status'], r: CrawlRunItem) => {
                const meta = RUN_STATUS_META[st] || RUN_STATUS_META.succeeded;
                return (
                  <Tooltip
                    title={r.errors.length > 0 ? r.errors.slice(0, 3).join('；') : undefined}
                  >
                    <Tag color={meta.color}>{meta.label}</Tag>
                  </Tooltip>
                );
              },
            },
            {
              title: '操作',
              width: 82,
              render: (_: unknown, r: CrawlRunItem) => (
                <div className="table-actions">
                  <Button
                    size="small"
                    type="link"
                    icon={<EyeOutlined />}
                    onClick={() => void openDetail(r)}
                  >
                    详情
                  </Button>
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
              采集记录详情 {detailRun ? `#${detailRun.id}` : ''}
            </span>
            {detailRun && (
              <span className="admin-drawer-title-sub">
                上报时间：{formatUtcToLocal(detailRun.createdAt) || '-'}
              </span>
            )}
          </div>
        }
        size="min(760px, 96vw)"
        open={detailRun !== null}
        onClose={() => setDetailRun(null)}
        footer={
          <div className="admin-drawer-footer admin-drawer-footer--end">
            <Button onClick={() => setDetailRun(null)}>关闭窗口</Button>
          </div>
        }
      >
        {detailRun && (
          <div className="admin-drawer-stack">
            <div className="admin-drawer-section">
              <h3 className="admin-drawer-section-title">任务概况</h3>
              <Descriptions bordered size="small" column={{ xs: 1, sm: 2 }}>
                <Descriptions.Item label="执行状态">
                  <Tag color={RUN_STATUS_META[detailRun.status].color} style={{ marginInlineEnd: 0 }}>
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
                    {detailRun.deviceFingerprint
                      ? `${detailRun.deviceFingerprint.slice(0, 16)}…`
                      : '-'}
                  </span>
                </Descriptions.Item>
                <Descriptions.Item label="开始时间">
                  <span className="tabular-nums">
                    {formatUtcToLocal(detailRun.startedAt) || '-'}
                  </span>
                </Descriptions.Item>
                <Descriptions.Item label="结束时间">
                  <span className="tabular-nums">
                    {formatUtcToLocal(detailRun.finishedAt) || '-'}
                  </span>
                </Descriptions.Item>
                <Descriptions.Item label="任务耗时">
                  <span className="tabular-nums">{formatDuration(detailRun.durationSeconds)}</span>
                </Descriptions.Item>
                <Descriptions.Item label="页数上限">
                  {detailRun.maxPages > 0 ? `每城最多 ${detailRun.maxPages} 页` : '不限制'}
                </Descriptions.Item>
                <Descriptions.Item label="采集平台" span={2}>
                  <div className="admin-tag-list">
                    {detailRun.sources.length > 0
                      ? detailRun.sources.map((s) => (
                          <Tag key={s} color="geekblue">
                            {sourceLabel(s)}
                          </Tag>
                        ))
                      : '-'}
                  </div>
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
                      detailRun.keywords.length > 0
                        ? `关键词：${detailRun.keywords.join('、')}`
                        : '',
                    ]
                      .filter(Boolean)
                      .join(' ｜ ')}
                  </Descriptions.Item>
                )}
              </Descriptions>
            </div>

            <div className="admin-drawer-section">
              <h3 className="admin-drawer-section-title">入库与库存对照</h3>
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
            </div>

            {Object.keys(detailRun.bySource).length > 0 && (
              <div className="admin-drawer-section">
                <h3 className="admin-drawer-section-title">分平台采集明细</h3>
                <div className="admin-drawer-panel--flush">
                  <Table
                    className="admin-table"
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
                </div>
              </div>
            )}

            {detailRun.errors.length > 0 && (
              <div className="admin-drawer-section">
                <h3 className="admin-drawer-section-title">
                  异常报错（{detailRun.errors.length} 条）
                </h3>
                <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                  {detailRun.errors.map((err, idx) => (
                    <Alert key={idx} type="error" showIcon title={err} />
                  ))}
                </div>
              </div>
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
          </div>
        )}
      </Drawer>
    </div>
  );
}
