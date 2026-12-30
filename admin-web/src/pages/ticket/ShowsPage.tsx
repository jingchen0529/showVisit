import { useEffect, useMemo, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import dayjs, { type Dayjs } from 'dayjs';
import {
  Alert,
  App,
  Badge,
  Button,
  Card,
  DatePicker,
  Dropdown,
  Empty,
  Input,
  InputNumber,
  Modal,
  Radio,
  Select,
  Space,
  Switch,
  Table,
  Tag,
  Tooltip,
  Typography,
  Upload,
} from 'antd';
import type { ColumnsType } from 'antd/es/table';
import type { MenuProps } from 'antd';
import {
  CheckCircleOutlined,
  ClearOutlined,
  ClockCircleOutlined,
  DeleteOutlined,
  DownOutlined,
  DownloadOutlined,
  EditOutlined,
  EnvironmentOutlined,
  ExportOutlined,
  EyeOutlined,
  InboxOutlined,
  ReloadOutlined,
  SearchOutlined,
  TableOutlined,
  UndoOutlined,
  UpOutlined,
  UploadOutlined,
} from '@ant-design/icons';
import { showsApi, type ClearPreviewResult, type ShowRecord } from '@/api/shows';
import { systemApi } from '@/api/system';
import { Permission } from '@/components/Permission';
import { useAuthStore } from '@/stores/authStore';
import { MigrationManager } from './MigrationManager';
import { ShowColumnConfigDrawer } from './ShowColumnConfigDrawer';
import { ShowDetailDrawer } from './ShowDetailDrawer';
import { ShowEditDrawer } from './ShowEditDrawer';
import {
  PERF_STATE_DISPLAY_META,
  PERF_STATE_META,
  SOURCE_LABELS,
} from '@/utils/labels';
import {
  cleanPosterUrl,
  computeDatePresetRange,
  extraBool,
  formatLicenseAdmin,
  getShowCellValue,
  loadVisibleColumnsMap,
  saveVisibleColumnsMap,
  SHOW_DATE_PRESETS,
  SHOW_TABLE_COLUMNS,
  sourceLabel,
  todayDateString,
} from '@/utils/showFormatters';

const { Text } = Typography;
const { RangePicker } = DatePicker;

function PosterThumb({
  url,
  title,
  onPreview,
}: {
  url?: string;
  title: string;
  onPreview: (cleanUrl: string, title: string) => void;
}) {
  const [failed, setFailed] = useState(false);
  const cleanUrl = cleanPosterUrl(url);

  useEffect(() => {
    setFailed(false);
  }, [cleanUrl]);

  if (!cleanUrl || failed) {
    return <span className="show-muted-dash">—</span>;
  }

  return (
    <button
      type="button"
      className="show-poster-thumb-btn"
      title="点击预览海报"
      onClick={() => onPreview(cleanUrl, title)}
    >
      <img
        src={cleanUrl}
        alt={title}
        loading="lazy"
        referrerPolicy="no-referrer"
        className="show-poster-thumb-img"
        onError={() => setFailed(true)}
      />
    </button>
  );
}

function showRecordKey(row: ShowRecord): string {
  return row.record_id || row.id;
}

export function ShowsPage() {
  const { message } = App.useApp();
  const queryClient = useQueryClient();
  const currentUser = useAuthStore((s) => s.user);
  const canViewAll = Boolean(currentUser?.canViewAllData ?? currentUser?.isSuperuser);

  const [keywordInput, setKeywordInput] = useState('');
  const [keyword, setKeyword] = useState('');
  const [ownerUserId, setOwnerUserId] = useState<number | undefined>();
  const [source, setSource] = useState<string | undefined>();
  const [city, setCity] = useState<string | undefined>();
  const [category, setCategory] = useState<string | undefined>();
  const [perfState, setPerfState] = useState<string | undefined>();
  const [dateFrom, setDateFrom] = useState<string | undefined>();
  const [dateTo, setDateTo] = useState<string | undefined>();
  const [confirmedFrom, setConfirmedFrom] = useState<string | undefined>();
  const [confirmedTo, setConfirmedTo] = useState<string | undefined>();
  const [detailPending, setDetailPending] = useState<boolean | undefined>();
  const [dedupe, setDedupe] = useState(true);
  const [savedDateRange, setSavedDateRange] = useState<[string | undefined, string | undefined] | null>(
    null,
  );

  const [cityExpanded, setCityExpanded] = useState(false);
  const [citySearch, setCitySearch] = useState('');

  const [sortBy, setSortBy] = useState('last_confirmed_at');
  const [desc, setDesc] = useState(true);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(50);
  const [selectedRowKeys, setSelectedRowKeys] = useState<React.Key[]>([]);

  const [visibleColumns, setVisibleColumns] = useState<Record<string, boolean>>(loadVisibleColumnsMap);
  const [colConfigOpen, setColConfigOpen] = useState(false);

  const [isWideScreen, setIsWideScreen] = useState(() =>
    typeof window !== 'undefined' ? window.innerWidth >= 960 : true,
  );
  useEffect(() => {
    const onResize = () => setIsWideScreen(window.innerWidth >= 960);
    window.addEventListener('resize', onResize);
    return () => window.removeEventListener('resize', onResize);
  }, []);

  const [detailShow, setDetailShow] = useState<ShowRecord | null>(null);
  const [editingShow, setEditingShow] = useState<ShowRecord | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<ShowRecord | null>(null);
  const [deletingSingle, setDeletingSingle] = useState(false);
  const [previewImage, setPreviewImage] = useState<{ url: string; title: string } | null>(null);
  const [importOpen, setImportOpen] = useState(false);
  const [importLicense, setImportLicense] = useState<number | null>(null);
  const [importOwnerUserId, setImportOwnerUserId] = useState<number | null>(null);
  const [importing, setImporting] = useState(false);
  const [clearOpen, setClearOpen] = useState(false);
  const [clearScope, setClearScope] = useState<'selected' | 'filtered' | 'all'>('filtered');
  const [clearPreview, setClearPreview] = useState<ClearPreviewResult | null>(null);
  const [clearing, setClearing] = useState(false);
  const [exporting, setExporting] = useState(false);

  const userOptionsQuery = useQuery({
    queryKey: ['system-user-options'],
    queryFn: systemApi.listUserOptions,
    enabled: canViewAll,
  });

  const ownerSelectOptions = useMemo(
    () =>
      (userOptionsQuery.data || []).map((u) => ({
        value: u.id,
        label: u.realName ? `${u.username}（${u.realName}）` : u.username,
      })),
    [userOptionsQuery.data],
  );

  const effectiveOwnerId = canViewAll ? ownerUserId : undefined;

  const filterParams = useMemo(
    () => ({
      owner_user_id: effectiveOwnerId,
      source,
      city,
      category,
      perf_state: perfState,
      keyword: keyword || undefined,
      date_from: dateFrom,
      date_to: dateTo,
      confirmed_from: confirmedFrom,
      confirmed_to: confirmedTo,
      detail_pending: detailPending,
      dedupe,
    }),
    [
      effectiveOwnerId,
      source,
      city,
      category,
      perfState,
      keyword,
      dateFrom,
      dateTo,
      confirmedFrom,
      confirmedTo,
      detailPending,
      dedupe,
    ],
  );

  const facetsQuery = useQuery({
    queryKey: ['shows-facets', effectiveOwnerId],
    queryFn: () => showsApi.getFacets(effectiveOwnerId),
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
    void queryClient.invalidateQueries({ queryKey: ['shows-list'] });
    void queryClient.invalidateQueries({ queryKey: ['shows-facets'] });
  };

  const allCities = useMemo(() => {
    const seen = new Set<string>();
    const out: string[] = [];
    for (const c of facetsQuery.data?.cities || []) {
      const trimmed = (c || '').trim();
      if (trimmed && trimmed !== '全部' && !seen.has(trimmed)) {
        seen.add(trimmed);
        out.push(trimmed);
      }
    }
    return out;
  }, [facetsQuery.data?.cities]);

  const hotCities = useMemo(() => allCities.slice(0, 21), [allCities]);

  const filteredExpandedCities = useMemo(() => {
    const q = citySearch.trim().toLowerCase();
    if (!q) return allCities;
    return allCities.filter((c) => c.toLowerCase().includes(q));
  }, [allCities, citySearch]);

  const sourceOptions = useMemo(() => {
    const ordered = Array.from(
      new Set([...(facetsQuery.data?.sources || []), ...Object.keys(SOURCE_LABELS)]),
    );
    return ordered.map((code) => ({
      value: code,
      label: SOURCE_LABELS[code] || code,
    }));
  }, [facetsQuery.data?.sources]);

  const today = todayDateString();
  const confirmedTodayActive = confirmedFrom === today && confirmedTo === today;
  const detailPendingActive = detailPending === true;

  const pickerValue: [Dayjs, Dayjs] | null =
    dateFrom && dateTo ? [dayjs(dateFrom), dayjs(dateTo)] : null;

  const rangePresets = useMemo(
    () =>
      SHOW_DATE_PRESETS.map((preset) => {
        const [f, t] = computeDatePresetRange(preset);
        return {
          label: preset.label,
          value: [dayjs(f), dayjs(t)] as [Dayjs, Dayjs],
        };
      }),
    [],
  );

  const resetPageAndSelection = () => {
    setPage(1);
    setSelectedRowKeys([]);
  };

  const handleToggleConfirmedToday = () => {
    if (confirmedTodayActive) {
      setConfirmedFrom(undefined);
      setConfirmedTo(undefined);
      if (savedDateRange) {
        setDateFrom(savedDateRange[0]);
        setDateTo(savedDateRange[1]);
        setSavedDateRange(null);
      }
    } else {
      if (detailPendingActive) {
        setDetailPending(undefined);
      } else {
        setSavedDateRange([dateFrom, dateTo]);
      }
      setDateFrom(undefined);
      setDateTo(undefined);
      setConfirmedFrom(today);
      setConfirmedTo(today);
    }
    resetPageAndSelection();
  };

  const handleToggleDetailPending = () => {
    if (detailPendingActive) {
      setDetailPending(undefined);
      if (savedDateRange) {
        setDateFrom(savedDateRange[0]);
        setDateTo(savedDateRange[1]);
        setSavedDateRange(null);
      }
    } else {
      if (confirmedTodayActive) {
        setConfirmedFrom(undefined);
        setConfirmedTo(undefined);
      } else {
        setSavedDateRange([dateFrom, dateTo]);
      }
      setDateFrom(undefined);
      setDateTo(undefined);
      setDetailPending(true);
    }
    resetPageAndSelection();
  };

  const handleResetFilters = () => {
    setKeywordInput('');
    setKeyword('');
    setOwnerUserId(undefined);
    setSource(undefined);
    setCity(undefined);
    setCategory(undefined);
    setPerfState(undefined);
    setDateFrom(undefined);
    setDateTo(undefined);
    setConfirmedFrom(undefined);
    setConfirmedTo(undefined);
    setDetailPending(undefined);
    setSavedDateRange(null);
    setSortBy('last_confirmed_at');
    setDesc(true);
    resetPageAndSelection();
  };

  const handleExport = async (fmt: 'xlsx' | 'csv' | 'json', onlySelected = false) => {
    setExporting(true);
    try {
      await showsApi.exportShows(fmt, {
        ...filterParams,
        ids: onlySelected && selectedRowKeys.length > 0 ? selectedRowKeys.map(String) : undefined,
      });
      message.success(`已开始下载 ${fmt.toUpperCase()} 导出文件`);
    } catch (err) {
      message.error(err instanceof Error ? err.message : '导出失败');
    } finally {
      setExporting(false);
    }
  };

  const exportMenu: MenuProps['items'] = [
    ...(selectedRowKeys.length > 0
      ? [
          {
            key: 'xlsx-selected',
            label: `导出勾选的 ${selectedRowKeys.length} 条（Excel 36 列台账）`,
            onClick: () => handleExport('xlsx', true),
          },
          { type: 'divider' as const },
        ]
      : []),
    {
      key: 'xlsx-all',
      label: `导出筛选全部 ${listQuery.data?.total ?? 0} 条（Excel 36 列台账）`,
      onClick: () => handleExport('xlsx', false),
    },
    {
      key: 'csv',
      label: '导出 CSV',
      onClick: () => handleExport('csv', selectedRowKeys.length > 0),
    },
    {
      key: 'json',
      label: '导出 JSON',
      onClick: () => handleExport('json', selectedRowKeys.length > 0),
    },
  ];

  const loadClearPreview = async (scope: 'selected' | 'filtered' | 'all') => {
    setClearScope(scope);
    setClearPreview(null);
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
    void loadClearPreview(initialScope);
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

  const handleConfirmSingleDelete = async () => {
    if (!deleteTarget) return;
    const targetKey = showRecordKey(deleteTarget);
    setDeletingSingle(true);
    try {
      await showsApi.clear({
        owner_user_id: effectiveOwnerId,
        scope: 'selected',
        ids: [targetKey],
      });
      message.success('已删除该条演出记录');
      setSelectedRowKeys((prev) => prev.filter((k) => String(k) !== targetKey));
      setDeleteTarget(null);
      refresh();
    } catch (err) {
      message.error(err instanceof Error ? err.message : '删除失败');
    } finally {
      setDeletingSingle(false);
    }
  };

  const openDetail = async (row: ShowRecord) => {
    try {
      const full = await showsApi.getDetail(showRecordKey(row));
      setDetailShow(full);
    } catch {
      setDetailShow(row);
    }
  };

  const openEdit = async (row: ShowRecord) => {
    try {
      const full = await showsApi.getDetail(showRecordKey(row));
      setEditingShow(full);
    } catch {
      setEditingShow(row);
    }
  };

  const enabledColCount = useMemo(
    () => SHOW_TABLE_COLUMNS.filter((c) => visibleColumns[c.key]).length,
    [visibleColumns],
  );

  const { tableColumns, totalScrollX } = useMemo(() => {
    const activeDefs = SHOW_TABLE_COLUMNS.filter((c) => visibleColumns[c.key]);
    const scrollX = activeDefs.reduce((acc, c) => acc + c.width, 48);

    const cols: ColumnsType<ShowRecord> = activeDefs.map((col) => {
      const sortOrder =
        col.sorterField && sortBy === col.sorterField
          ? desc
            ? ('descend' as const)
            : ('ascend' as const)
          : null;

      if (col.key === 'poster') {
        return {
          key: col.key,
          title: col.title,
          width: col.width,
          align: 'center',
          render: (_: unknown, r: ShowRecord) => (
            <PosterThumb
              url={r.poster_url}
              title={r.title}
              onPreview={(url, title) => setPreviewImage({ url, title })}
            />
          ),
        };
      }

      if (col.key === 'source') {
        return {
          key: col.key,
          title: col.title,
          dataIndex: 'source',
          width: col.width,
          render: (val: string) => {
            const label = sourceLabel(val);
            return (
              <Tooltip title={label}>
                <Tag color="geekblue" className="show-source-tag">
                  {label}
                </Tag>
              </Tooltip>
            );
          },
        };
      }

      if (col.key === 'last_admin') {
        return {
          key: col.key,
          title: col.title,
          width: col.width,
          render: (_: unknown, r: ShowRecord) => {
            const label = formatLicenseAdmin(r.owner_admin || r.last_license_admin);
            if (!label) return <span className="show-muted-dash">未分配账号</span>;
            return (
              <Tooltip title={label}>
                <Tag color="purple" className="show-source-tag">
                  {label}
                </Tag>
              </Tooltip>
            );
          },
        };
      }

      if (col.key === 'title') {
        return {
          key: col.key,
          title: col.title,
          dataIndex: 'title',
          width: col.width,
          render: (title: string, r: ShowRecord) => {
            const isPending = extraBool(r, 'detail_pending');
            const offerCount = r.channel_offers?.length || 0;
            return (
              <div className="show-title-cell">
                <Tooltip title={title}>
                  <Text strong className="show-title-text">
                    {title || '-'}
                  </Text>
                </Tooltip>
                {isPending && (
                  <Tag color="orange" className="show-inline-badge">
                    待补
                  </Tag>
                )}
                {offerCount > 1 && (
                  <Badge
                    count={`${offerCount}渠道`}
                    style={{ backgroundColor: '#2563eb', flexShrink: 0 }}
                  />
                )}
              </div>
            );
          },
        };
      }

      if (col.key === 'status') {
        return {
          key: col.key,
          title: col.title,
          width: col.width,
          render: (_: unknown, r: ShowRecord) => {
            const raw = r.perf_state;
            if (raw) {
              const meta = PERF_STATE_DISPLAY_META[raw] || { color: 'default', label: raw };
              return <Tag color={meta.color}>{meta.label}</Tag>;
            }
            if (extraBool(r, 'detail_pending')) {
              return <Tag color="orange">待补详情</Tag>;
            }
            return <span className="show-muted-dash">-</span>;
          },
        };
      }

      if (col.key === 'url') {
        return {
          key: col.key,
          title: col.title,
          width: col.width,
          render: (_: unknown, r: ShowRecord) =>
            r.url ? (
              <Button
                type="link"
                size="small"
                style={{ padding: 0 }}
                icon={<ExportOutlined />}
                href={r.url}
                target="_blank"
                rel="noreferrer"
              >
                打开链接
              </Button>
            ) : (
              <span className="show-muted-dash">-</span>
            ),
        };
      }

      if (col.key === 'actions') {
        return {
          key: col.key,
          title: col.title,
          width: col.width,
          fixed: isWideScreen ? 'right' : undefined,
          render: (_: unknown, r: ShowRecord) => (
            <Space size={4}>
              <Button
                size="small"
                type="link"
                style={{ paddingInline: 4 }}
                icon={<EyeOutlined />}
                onClick={() => void openDetail(r)}
              >
                详情
              </Button>
              <Permission code="ticket:show:edit">
                <Button
                  size="small"
                  type="link"
                  style={{ paddingInline: 4 }}
                  icon={<EditOutlined />}
                  onClick={() => void openEdit(r)}
                >
                  编辑
                </Button>
              </Permission>
              <Permission code="ticket:show:delete">
                <Button
                  size="small"
                  type="link"
                  danger
                  style={{ paddingInline: 4 }}
                  icon={<DeleteOutlined />}
                  onClick={() => setDeleteTarget(r)}
                >
                  删除
                </Button>
              </Permission>
            </Space>
          ),
        };
      }

      const isTabular =
        col.key === 'seq' ||
        col.key === 'start_time' ||
        col.key === 'year' ||
        col.key === 'month' ||
        col.key === 'quarter' ||
        col.key === 'day' ||
        col.key === 'session_count' ||
        col.key === 'price' ||
        col.key === 'crawled_at' ||
        col.key === 'last_confirmed_at';

      return {
        key: col.key,
        title: col.title,
        dataIndex: col.sorterField || col.key,
        width: col.width,
        sorter: Boolean(col.sorterField),
        sortOrder,
        ellipsis: { showTitle: true },
        render: (_: unknown, r: ShowRecord, index: number) => {
          const seqNumber = (page - 1) * pageSize + index + 1;
          const val = getShowCellValue(r, col.key, seqNumber);
          if (!val) return <span className="show-muted-dash">-</span>;
          return (
            <span className={col.key === 'id' ? 'mono' : isTabular ? 'tabular-nums' : undefined}>
              {val}
            </span>
          );
        },
      };
    });

    return { tableColumns: cols, totalScrollX: scrollX };
  }, [visibleColumns, sortBy, desc, page, pageSize, isWideScreen]);

  const totalCount = listQuery.data?.total ?? 0;
  const channelTotal = listQuery.data?.channel_total;

  const activeFilterCount = useMemo(() => {
    let count = 0;
    if (keyword) count += 1;
    if (effectiveOwnerId != null) count += 1;
    if (source) count += 1;
    if (city) count += 1;
    if (category) count += 1;
    if (perfState) count += 1;
    if (dateFrom || dateTo) count += 1;
    if (confirmedTodayActive) count += 1;
    if (detailPendingActive) count += 1;
    return count;
  }, [
    keyword,
    effectiveOwnerId,
    source,
    city,
    category,
    perfState,
    dateFrom,
    dateTo,
    confirmedTodayActive,
    detailPendingActive,
  ]);

  return (
    <div className="admin-page">
      <Card className="page-card show-filter-card">
        <div className="show-filter-body">
          {/* 第一层：核心关键词检索 + 快捷状态筛选 + 右侧高频操作 */}
          <div className="show-search-top">
            <div className="show-search-primary">
              <Space.Compact className="show-search-compact">
                <Input
                  allowClear
                  prefix={<SearchOutlined className="show-search-icon" />}
                  placeholder="搜索演出标题、剧场或关键词..."
                  value={keywordInput}
                  onChange={(e) => {
                    const v = e.target.value;
                    setKeywordInput(v);
                    if (!v) {
                      setKeyword('');
                      resetPageAndSelection();
                    }
                  }}
                  onPressEnter={() => {
                    setKeyword(keywordInput.trim());
                    resetPageAndSelection();
                  }}
                />
                <Button
                  type="primary"
                  autoInsertSpace={false}
                  onClick={() => {
                    setKeyword(keywordInput.trim());
                    resetPageAndSelection();
                  }}
                >
                  搜索
                </Button>
              </Space.Compact>

              <div className="show-quick-pills" role="group" aria-label="快捷筛选">
                <button
                  type="button"
                  aria-pressed={confirmedTodayActive}
                  className={`show-quick-pill${confirmedTodayActive ? ' is-active' : ''}`}
                  onClick={handleToggleConfirmedToday}
                >
                  <CheckCircleOutlined />
                  <span>今天确认过</span>
                </button>
                <button
                  type="button"
                  aria-pressed={detailPendingActive}
                  className={`show-quick-pill show-quick-pill--warn${detailPendingActive ? ' is-active' : ''}`}
                  onClick={handleToggleDetailPending}
                >
                  <ClockCircleOutlined />
                  <span>待补详情</span>
                </button>
              </div>
            </div>

            <div className="show-top-actions">
              <Tooltip title="刷新列表与筛选项">
                <Button
                  icon={<ReloadOutlined />}
                  loading={listQuery.isFetching}
                  onClick={refresh}
                >
                  刷新
                </Button>
              </Tooltip>

              <Permission code="ticket:show:export">
                <Dropdown menu={{ items: exportMenu }}>
                  <Button icon={<DownloadOutlined />} loading={exporting}>
                    导出数据
                    {selectedRowKeys.length > 0 && (
                      <span className="show-btn-count">{selectedRowKeys.length}</span>
                    )}
                    <DownOutlined className="show-btn-caret" />
                  </Button>
                </Dropdown>
              </Permission>

              <Button
                icon={<TableOutlined />}
                onClick={() => setColConfigOpen(true)}
              >
                列设置
                <span className="show-btn-count tabular-nums">{enabledColCount}</span>
              </Button>
            </div>
          </div>

          {/* 第二层：日期范围与多维下拉条件（等宽对齐网格，零孤立换行） */}
          <div className={`show-facets-grid${canViewAll ? ' has-owner' : ''}`}>
            <RangePicker
              allowClear
              value={pickerValue}
              presets={rangePresets}
              placeholder={['采集开始日期', '采集结束日期']}
              className="show-facet-date"
              onChange={(vals) => {
                setConfirmedFrom(undefined);
                setConfirmedTo(undefined);
                setSavedDateRange(null);
                if (vals?.[0] && vals?.[1]) {
                  setDateFrom(vals[0].format('YYYY-MM-DD'));
                  setDateTo(vals[1].format('YYYY-MM-DD'));
                } else {
                  setDateFrom(undefined);
                  setDateTo(undefined);
                }
                resetPageAndSelection();
              }}
            />

            {canViewAll && (
              <Select
                allowClear
                showSearch
                optionFilterProp="label"
                placeholder="全部归属账号"
                value={ownerUserId}
                onChange={(v) => {
                  setOwnerUserId(v);
                  resetPageAndSelection();
                }}
                options={ownerSelectOptions}
              />
            )}

            <Select
              allowClear
              showSearch
              optionFilterProp="label"
              placeholder="全部平台"
              value={source}
              onChange={(v) => {
                setSource(v);
                resetPageAndSelection();
              }}
              options={sourceOptions}
            />

            <Select
              allowClear
              showSearch
              placeholder="全部分类"
              value={category}
              onChange={(v) => {
                setCategory(v);
                resetPageAndSelection();
              }}
              options={(facetsQuery.data?.categories || []).map((c) => ({ value: c, label: c }))}
            />

            <Select
              allowClear
              placeholder="全部状态"
              value={perfState}
              onChange={(v) => {
                setPerfState(v);
                resetPageAndSelection();
              }}
              options={Object.entries(PERF_STATE_META).map(([value, m]) => ({
                value,
                label: m.label,
              }))}
            />

            <Button
              icon={<UndoOutlined />}
              disabled={activeFilterCount === 0}
              className={`show-reset-btn${activeFilterCount > 0 ? ' is-active' : ''}`}
              onClick={handleResetFilters}
            >
              重置{activeFilterCount > 0 ? ` (${activeFilterCount})` : ''}
            </Button>
          </div>

          {/* 第三层：演出城市快速切换带 */}
          <div className="show-city-section">
            <div className="show-city-bar">
              <div className="show-city-bar-left">
                <span className="show-city-label">
                  <EnvironmentOutlined />
                  <span>演出城市</span>
                </span>
                <div className="show-city-chips">
                  <button
                    type="button"
                    aria-pressed={!city}
                    className={`show-city-pill${!city ? ' is-active' : ''}`}
                    onClick={() => {
                      setCity(undefined);
                      resetPageAndSelection();
                    }}
                  >
                    全部
                  </button>
                  {city && !hotCities.includes(city) && (
                    <button
                      type="button"
                      aria-pressed
                      className="show-city-pill is-active is-custom"
                      title="点击取消该城市筛选"
                      onClick={() => {
                        setCity(undefined);
                        resetPageAndSelection();
                      }}
                    >
                      <span>{city}</span>
                      <span className="show-city-pill-x" aria-hidden="true">×</span>
                    </button>
                  )}
                  {hotCities.map((c) => (
                    <button
                      key={c}
                      type="button"
                      aria-pressed={city === c}
                      className={`show-city-pill${city === c ? ' is-active' : ''}`}
                      onClick={() => {
                        setCity(c);
                        resetPageAndSelection();
                      }}
                    >
                      {c}
                    </button>
                  ))}
                </div>
              </div>

              {allCities.length > hotCities.length && (
                <button
                  type="button"
                  aria-expanded={cityExpanded}
                  className={`show-city-expand-btn${cityExpanded ? ' is-open' : ''}`}
                  onClick={() => setCityExpanded((v) => !v)}
                >
                  <span>{cityExpanded ? '收起' : `全部 (${allCities.length})`}</span>
                  {cityExpanded ? <UpOutlined /> : <DownOutlined />}
                </button>
              )}
              {allCities.length <= hotCities.length && allCities.length > 0 && (
                <button
                  type="button"
                  aria-expanded={cityExpanded}
                  className={`show-city-expand-btn${cityExpanded ? ' is-open' : ''}`}
                  onClick={() => setCityExpanded((v) => !v)}
                >
                  <span>{cityExpanded ? '收起' : '筛选'}</span>
                  {cityExpanded ? <UpOutlined /> : <DownOutlined />}
                </button>
              )}
            </div>

            {cityExpanded && (
              <div className="show-city-expanded-panel">
                <div className="show-city-expanded-head">
                  <Input
                    size="small"
                    allowClear
                    prefix={<SearchOutlined className="show-search-icon" />}
                    placeholder="按城市名称检索..."
                    value={citySearch}
                    onChange={(e) => setCitySearch(e.target.value)}
                    style={{ width: 228, maxWidth: '100%' }}
                  />
                  <Text type="secondary" style={{ fontSize: 12 }}>
                    共收录 <span className="tabular-nums">{allCities.length}</span> 个城市
                  </Text>
                </div>
                <div className="show-city-expanded-grid">
                  {filteredExpandedCities.map((c) => (
                    <button
                      key={c}
                      type="button"
                      aria-pressed={city === c}
                      className={`show-city-pill show-city-pill--tray${city === c ? ' is-active' : ''}`}
                      onClick={() => {
                        setCity(c);
                        setCityExpanded(false);
                        setCitySearch('');
                        resetPageAndSelection();
                      }}
                    >
                      {c}
                    </button>
                  ))}
                  {filteredExpandedCities.length === 0 && (
                    <Text type="secondary" style={{ fontSize: 12.5 }}>
                      未找到匹配城市
                    </Text>
                  )}
                </div>
              </div>
            )}
          </div>
        </div>

        {/* 第四层：底部数据汇总、去重开关与运维工具栏 */}
        <div className="show-filter-footer">
          <div className="show-filter-footer-left">
            <span className="show-result-summary">
              共 <strong className="tabular-nums">{totalCount.toLocaleString()}</strong> 条演出
            </span>
            <span className="show-footer-sep" aria-hidden="true" />
            <label className="show-dedupe-toggle">
              <span>跨渠道去重</span>
              <Switch
                size="small"
                checked={dedupe}
                onChange={(checked) => {
                  setDedupe(checked);
                  resetPageAndSelection();
                }}
              />
            </label>
            {dedupe && channelTotal != null && channelTotal > totalCount && (
              <span className="show-merge-badge tabular-nums">
                合并 {channelTotal.toLocaleString()} 条原始渠道记录
              </span>
            )}
            {selectedRowKeys.length > 0 && (
              <Tag
                color="blue"
                closable
                onClose={() => setSelectedRowKeys([])}
                style={{ marginInlineEnd: 0 }}
              >
                已勾选 {selectedRowKeys.length} 项
              </Tag>
            )}
          </div>

          <div className="show-admin-actions">
            <Permission code="ticket:show:edit">
              <MigrationManager
                size="small"
                ownerUserId={effectiveOwnerId}
                refresh={refresh}
                retry={(license) => {
                  setImportLicense(license);
                  setImportOwnerUserId(effectiveOwnerId ?? null);
                  setImportOpen(true);
                }}
              />
              <Button
                size="small"
                icon={<UploadOutlined />}
                onClick={() => {
                  setImportLicense(null);
                  setImportOwnerUserId(effectiveOwnerId ?? null);
                  setImportOpen(true);
                }}
              >
                导入历史 SQLite
              </Button>
            </Permission>
            <Permission code="ticket:show:delete">
              <span className="show-footer-sep" aria-hidden="true" />
              <Button
                size="small"
                danger
                icon={<ClearOutlined />}
                onClick={handleOpenClear}
              >
                清除数据
              </Button>
            </Permission>
          </div>
        </div>
      </Card>

      <Card className="page-card show-table-card">
        <Table<ShowRecord>
          className="shows-desktop-table"
          rowKey={showRecordKey}
          size="small"
          loading={listQuery.isLoading || listQuery.isFetching}
          dataSource={listQuery.data?.items || []}
          columns={tableColumns}
          tableLayout="fixed"
          scroll={{ x: totalScrollX }}
          rowClassName={(record, idx) => {
            const selected = selectedRowKeys.includes(showRecordKey(record));
            if (selected) return 'show-row-selected';
            return idx % 2 === 1 ? 'show-row-stripe' : '';
          }}
          locale={{
            emptyText: (
              <Empty
                image={Empty.PRESENTED_IMAGE_SIMPLE}
                description="暂无符合条件的演出记录"
              />
            ),
          }}
          rowSelection={{
            columnWidth: 44,
            selectedRowKeys,
            onChange: (keys) => setSelectedRowKeys(keys),
          }}
          onChange={(_pag, _filters, sorter) => {
            const s = Array.isArray(sorter) ? sorter[0] : sorter;
            if (s?.field && s.order) {
              setSortBy(String(s.field));
              setDesc(s.order === 'descend');
            } else {
              setSortBy('last_confirmed_at');
              setDesc(true);
            }
          }}
          pagination={{
            current: page,
            pageSize,
            total: totalCount,
            showSizeChanger: true,
            pageSizeOptions: ['20', '50', '100', '200'],
            showTotal: (t, range) =>
              t > 0
                ? `当前显示 ${range[0]}-${range[1]} / 共 ${t} 条记录`
                : '共 0 条记录',
            onChange: (p, ps) => {
              setPage(p);
              setPageSize(ps);
            },
          }}
        />
      </Card>

      <ShowDetailDrawer
        show={detailShow}
        onClose={() => setDetailShow(null)}
        onPreviewImage={(url, title) => setPreviewImage({ url, title })}
        onEdit={(record) => {
          setDetailShow(null);
          setEditingShow(record);
        }}
      />

      <ShowEditDrawer
        show={editingShow}
        onClose={() => setEditingShow(null)}
        onSaved={refresh}
      />

      <ShowColumnConfigDrawer
        open={colConfigOpen}
        visibleMap={visibleColumns}
        onClose={() => setColConfigOpen(false)}
        onSave={(next) => {
          setVisibleColumns(next);
          saveVisibleColumnsMap(next);
          message.success('列显示配置已保存');
        }}
      />

      <Modal
        title={previewImage?.title || '海报预览'}
        open={previewImage !== null}
        footer={null}
        width={640}
        zIndex={1200}
        destroyOnHidden
        onCancel={() => setPreviewImage(null)}
        centered
      >
        {previewImage && (
          <div style={{ textAlign: 'center', padding: '8px 0' }}>
            <img
              src={previewImage.url}
              alt={previewImage.title}
              referrerPolicy="no-referrer"
              style={{
                maxWidth: '100%',
                maxHeight: 'min(76vh, calc(100dvh - 148px))',
                borderRadius: 8,
                objectFit: 'contain',
              }}
            />
          </div>
        )}
      </Modal>

      <Modal
        title="确认删除该条演出记录？"
        open={deleteTarget !== null}
        zIndex={1200}
        onCancel={() => !deletingSingle && setDeleteTarget(null)}
        onOk={handleConfirmSingleDelete}
        okText="确认删除"
        okButtonProps={{ danger: true, loading: deletingSingle }}
      >
        <Space orientation="vertical" size={12} style={{ width: '100%' }}>
          <Text>您即将彻底删除演出项目：</Text>
          {deleteTarget && <Alert type="error" showIcon title={deleteTarget.title} />}
          <Text type="secondary" style={{ fontSize: 12.5 }}>
            此删除操作不可撤销，删除后该记录将从该账号的云端数据中移除。
          </Text>
        </Space>
      </Modal>

      <Modal
        title="导入本地历史 SQLite（daxi.sqlite3）"
        open={importOpen}
        zIndex={1200}
        onCancel={() => !importing && setImportOpen(false)}
        footer={null}
      >
        <Alert
          type="info"
          showIcon
          style={{ marginBottom: 14 }}
          title="历史演出将导入对应账号的独立空间"
          description="此处上传整个文件。请先关闭旧客户端并保留备份。指定授权编号时归属到该密钥所属账号；留空时归属到下方选定账号（普通账号默认归属本人）。单文件上限 200 MB。"
        />
        <InputNumber
          value={importLicense}
          min={1}
          precision={0}
          disabled={importing}
          style={{ width: '100%', marginBottom: canViewAll ? 10 : 14 }}
          onChange={setImportLicense}
          placeholder="客户授权编号（非密钥，可选）"
        />
        {canViewAll && (
          <Select
            allowClear
            showSearch
            optionFilterProp="label"
            disabled={importing || importLicense != null}
            value={importOwnerUserId ?? undefined}
            onChange={(v) => setImportOwnerUserId(v ?? null)}
            options={ownerSelectOptions}
            style={{ width: '100%', marginBottom: 14 }}
            placeholder="未填授权编号时指定归属账号（默认当前管理员）"
          />
        )}
        <Upload.Dragger
          accept=".sqlite3,.db,.sqlite"
          multiple={false}
          showUploadList={false}
          disabled={importing}
          customRequest={async (opts) => {
            setImporting(true);
            try {
              const res = await showsApi.importSqlite(
                opts.file as File,
                importLicense,
                canViewAll && importLicense == null ? importOwnerUserId : null,
              );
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

      <Modal
        title="批量清除云端演出数据确认"
        open={clearOpen}
        zIndex={1200}
        onCancel={() => !clearing && setClearOpen(false)}
        onOk={handleConfirmClear}
        okText="确认永久清除"
        okButtonProps={{ danger: true, loading: clearing, disabled: !clearPreview }}
      >
        <Space orientation="vertical" size={14} style={{ width: '100%' }}>
          <Radio.Group
            value={clearScope}
            onChange={(e) => void loadClearPreview(e.target.value)}
            options={[
              {
                label: `已勾选记录 (${selectedRowKeys.length})`,
                value: 'selected',
                disabled: selectedRowKeys.length === 0,
              },
              { label: '当前筛选结果', value: 'filtered' },
              {
                label: canViewAll
                  ? effectiveOwnerId != null
                    ? '该账号全部演出库'
                    : '全部账号演出库'
                  : '我的全部演出库',
                value: 'all',
              },
            ]}
          />

          {clearPreview && (
            <Alert
              type="warning"
              showIcon
              title={`本次清除预计影响 ${clearPreview.events} 场演出 / ${clearPreview.channel_rows} 条渠道记录 / ${clearPreview.raw_items} 条原始详情`}
              description="清除操作不可撤销，请仔细核对影响数量后再确认。"
            />
          )}
        </Space>
      </Modal>
    </div>
  );
}
