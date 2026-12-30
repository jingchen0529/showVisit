import { useEffect, useMemo, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Alert,
  App,
  Badge,
  Button,
  Card,
  Col,
  Descriptions,
  Drawer,
  Empty,
  Form,
  Input,
  Modal,
  Popconfirm,
  Progress,
  Row,
  Select,
  Space,
  Switch,
  Table,
  Tabs,
  Tag,
  Tooltip,
  Typography,
  Upload,
} from 'antd';
import type { UploadProps } from 'antd';
import {
  CheckCircleOutlined,
  ClearOutlined,
  CloudUploadOutlined,
  CodeOutlined,
  CopyOutlined,
  DeleteOutlined,
  DesktopOutlined,
  DownloadOutlined,
  EditOutlined,
  FileTextOutlined,
  HddOutlined,
  InboxOutlined,
  PlusOutlined,
  ReloadOutlined,
  RocketOutlined,
  SafetyCertificateOutlined,
  SearchOutlined,
  StopOutlined,
  UndoOutlined,
  WarningOutlined,
} from '@ant-design/icons';
import type { EChartsOption } from 'echarts';
import {
  releasesApi,
  type ManifestPreview,
  type ReleaseAssetItem,
  type ReleaseItem,
} from '@/api/releases';
import { EChartBox } from '@/components/EChartBox';
import { Permission } from '@/components/Permission';
import {
  RELEASE_ASSET_KIND_META,
  RELEASE_PLATFORM_META,
  RELEASE_STATUS_META,
  fmtDateTime,
  formatBytes,
} from '@/utils/labels';

const { Text, Paragraph } = Typography;

export function ReleasesPage() {
  const { message, modal } = App.useApp();
  const queryClient = useQueryClient();

  const [activeTab, setActiveTab] = useState('releases');
  const [keywordInput, setKeywordInput] = useState('');
  const [keyword, setKeyword] = useState('');
  const [statusFilter, setStatusFilter] = useState<string | undefined>();
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);

  // 弹窗与抽屉状态
  const [createOpen, setCreateOpen] = useState(false);
  const [editingRelease, setEditingRelease] = useState<ReleaseItem | null>(null);
  const [detailReleaseId, setDetailReleaseId] = useState<number | null>(null);
  const [policyOpen, setPolicyOpen] = useState(false);
  const [manifestOpen, setManifestOpen] = useState(false);
  const [manifestData, setManifestData] = useState<ManifestPreview | null>(null);
  const [ciGuideOpen, setCiGuideOpen] = useState(false);

  // 产物上传状态
  const [uploadPlatform, setUploadPlatform] = useState<string | undefined>();
  const [uploadKind, setUploadKind] = useState<string | undefined>();
  const [uploadSignature, setUploadSignature] = useState('');
  const [uploading, setUploading] = useState(false);
  const [uploadPercent, setUploadPercent] = useState(0);

  const [createForm] = Form.useForm();
  const [editForm] = Form.useForm();
  const [policyForm] = Form.useForm();

  const listQuery = useQuery({
    queryKey: ['releases-list', keyword, statusFilter, page, pageSize],
    queryFn: () =>
      releasesApi.list({
        keyword: keyword || undefined,
        status: statusFilter,
        page,
        pageSize,
      }),
  });

  const { data: publishedRelease } = useQuery({
    queryKey: ['releases-list', 'published'],
    queryFn: async () =>
      (await releasesApi.list({ status: 'published', pageSize: 1 })).items[0] ?? null,
  });

  const policyQuery = useQuery({
    queryKey: ['releases-policy'],
    queryFn: releasesApi.getPolicy,
  });

  const devicesQuery = useQuery({
    queryKey: ['releases-devices'],
    queryFn: releasesApi.getDevices,
  });

  const detailQuery = useQuery({
    queryKey: ['release-detail', detailReleaseId],
    queryFn: () => releasesApi.getDetail(detailReleaseId as number),
    enabled: detailReleaseId !== null,
  });

  useEffect(() => {
    if (editingRelease) {
      editForm.setFieldsValue({
        title: editingRelease.title,
        notes: editingRelease.notes,
        isPrerelease: editingRelease.isPrerelease,
        commitSha: editingRelease.commitSha,
      });
    }
  }, [editingRelease, editForm]);

  useEffect(() => {
    if (policyOpen) {
      policyForm.setFieldsValue({
        minSupportedVersion: policyQuery.data?.minSupportedVersion || '',
        minVersionMessage: policyQuery.data?.minVersionMessage || '',
      });
    }
  }, [policyOpen, policyQuery.data, policyForm]);

  const refreshAll = () => {
    void queryClient.invalidateQueries({ queryKey: ['releases-list'] });
    void queryClient.invalidateQueries({ queryKey: ['releases-policy'] });
    void queryClient.invalidateQueries({ queryKey: ['releases-devices'] });
    void queryClient.invalidateQueries({ queryKey: ['release-detail'] });
  };

  const activeFilterCount = (keyword ? 1 : 0) + (statusFilter ? 1 : 0);

  const handleReset = () => {
    setKeywordInput('');
    setKeyword('');
    setStatusFilter(undefined);
    setPage(1);
  };

  const totalLocalSize = useMemo(
    () => (listQuery.data?.items || []).reduce((acc, r) => acc + (r.totalSize || 0), 0),
    [listQuery.data],
  );

  const totalDownloads = useMemo(
    () => (listQuery.data?.items || []).reduce((acc, r) => acc + (r.totalDownloads || 0), 0),
    [listQuery.data],
  );

  const copyText = async (text: string, label = '已复制到剪贴板') => {
    try {
      await navigator.clipboard.writeText(text);
      message.success(label);
    } catch {
      message.warning('复制失败，请手动选中复制');
    }
  };

  const handleCreate = async (values: {
    version: string;
    tag?: string;
    title?: string;
    notes?: string;
    isPrerelease?: boolean;
    commitSha?: string;
  }) => {
    try {
      const res = await releasesApi.create(values);
      message.success(res.message);
      setCreateOpen(false);
      createForm.resetFields();
      refreshAll();
      setDetailReleaseId(res.data.id);
    } catch (err) {
      message.error(err instanceof Error ? err.message : '创建版本失败');
    }
  };

  const handleUpdate = async (values: {
    title?: string;
    notes?: string;
    isPrerelease?: boolean;
    commitSha?: string;
  }) => {
    if (!editingRelease) return;
    try {
      const res = await releasesApi.update(editingRelease.id, values);
      message.success(res.message);
      setEditingRelease(null);
      refreshAll();
    } catch (err) {
      message.error(err instanceof Error ? err.message : '更新版本失败');
    }
  };

  const publishButton = (rel: ReleaseItem, inDrawer = false) => {
    const pendingCI =
      rel.source === 'github_actions' &&
      (rel.assetCount < 5 ||
        !['windows-x86_64', 'darwin-aarch64'].every((p) => rel.manifestPlatforms.includes(p)));
    const incomplete = pendingCI || !rel.assetCount || rel.assets.some((a) => !a.fileExists);
    return (
      <Tooltip title={incomplete ? '请先补齐安装包及所需的更新签名' : undefined}>
        <Button
          type={inDrawer ? 'primary' : 'link'}
          size={inDrawer ? 'middle' : 'small'}
          icon={<RocketOutlined />}
          disabled={incomplete || uploading}
          onClick={() =>
            modal.confirm({
              title: `确认发布 ${rel.tag}？`,
              zIndex: 1200,
              okText: '确认发布',
              cancelText: '取消',
              content: (
                <>
                  <Paragraph>
                    上线后将永久删除旧版安装包和更新包。
                    {publishedRelease &&
                      `当前线上版本 ${publishedRelease.tag} 占用 ${formatBytes(publishedRelease.totalSize)}。`}
                  </Paragraph>
                  保留版本记录和其他草稿。回滚需重新上传原包。
                </>
              ),
              onOk: async () => {
                try {
                  const res = await releasesApi.publish(rel.id);
                  message.info(res.message, 6);
                } catch (err) {
                  message.error(err instanceof Error ? err.message : '发布失败');
                } finally {
                  refreshAll();
                }
              },
            })
          }
        >
          {rel.status === 'draft' ? '发布上线' : '重新上线'}
        </Button>
      </Tooltip>
    );
  };

  const handleYank = async (rel: ReleaseItem) => {
    try {
      const res = await releasesApi.yank(rel.id);
      message.success(res.message);
      refreshAll();
    } catch (err) {
      message.error(err instanceof Error ? err.message : '撤回失败');
    }
  };

  const handlePurgeFiles = async (rel: ReleaseItem) => {
    try {
      const res = await releasesApi.purgeFiles(rel.id);
      message.info(`${res.message}（释放 ${formatBytes(res.data.freedBytes)}）`);
      refreshAll();
    } catch (err) {
      message.error(err instanceof Error ? err.message : '清理文件失败');
    }
  };

  const handleDeleteRelease = async (rel: ReleaseItem) => {
    try {
      const res = await releasesApi.remove(rel.id);
      message.success(res.message);
      if (detailReleaseId === rel.id) setDetailReleaseId(null);
      refreshAll();
    } catch (err) {
      message.error(err instanceof Error ? err.message : '删除版本失败');
    }
  };

  const handleDeleteAsset = async (releaseId: number, asset: ReleaseAssetItem) => {
    try {
      const res = await releasesApi.deleteAsset(releaseId, asset.id);
      message.success(res.message);
      refreshAll();
    } catch (err) {
      message.error(err instanceof Error ? err.message : '删除产物失败');
    }
  };

  const openManifestPreview = async (releaseId?: number) => {
    try {
      const preview = await releasesApi.previewManifest(releaseId);
      setManifestData(preview);
      setManifestOpen(true);
    } catch (err) {
      message.error(err instanceof Error ? err.message : '读取更新清单失败');
    }
  };

  const handleSavePolicy = async (values: {
    minSupportedVersion: string;
    minVersionMessage: string;
  }) => {
    try {
      const res = await releasesApi.updatePolicy({
        minSupportedVersion: values.minSupportedVersion || '',
        minVersionMessage: values.minVersionMessage || '',
      });
      message.success(res.message);
      setPolicyOpen(false);
      refreshAll();
    } catch (err) {
      message.error(err instanceof Error ? err.message : '保存策略失败');
    }
  };

  const handleCustomUpload: UploadProps['customRequest'] = async (options) => {
    if (detailReleaseId === null) return;
    const file = options.file as File;
    setUploading(true);
    setUploadPercent(0);
    try {
      const res = await releasesApi.uploadAsset(
        detailReleaseId,
        {
          file,
          platform: uploadPlatform,
          assetKind: uploadKind,
          signature: uploadSignature.trim() || undefined,
        },
        (pct) => setUploadPercent(pct),
      );
      setUploadPercent(100);
      message.success(res.message);
      setUploadSignature('');
      setUploadPlatform(undefined);
      setUploadKind(undefined);
      refreshAll();
      options.onSuccess?.(res.data);
    } catch (err) {
      const msg = err instanceof Error ? err.message : '产物上传失败';
      message.error(msg);
      options.onError?.(err as Error);
    } finally {
      setUploading(false);
    }
  };

  const deviceChartOption = useMemo<EChartsOption>(() => {
    const rows = devicesQuery.data?.byVersion || [];
    return {
      tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
      grid: { left: 16, right: 20, top: 18, bottom: 16, containLabel: true },
      xAxis: { type: 'category', data: rows.map((r) => r.version) },
      yAxis: { type: 'value', minInterval: 1 },
      series: [
        {
          name: '绑定终端数',
          type: 'bar',
          barMaxWidth: 38,
          itemStyle: { borderRadius: [5, 5, 0, 0], color: '#2563eb' },
          data: rows.map((r) => r.count),
        },
      ],
    };
  }, [devicesQuery.data]);

  const currentOrigin = typeof window !== 'undefined' ? window.location.origin : '';
  const outdatedCount = devicesQuery.data?.outdatedCount ?? 0;
  const totalBoundDevices = devicesQuery.data?.totalBoundDevices ?? 0;

  return (
    <div className="admin-page">
      <div className="admin-page-head">
        <div className="admin-page-head-main">
          <div className="admin-page-title-row">
            <h1 className="admin-page-title">版本发布</h1>
            <span className="admin-page-count-pill tabular-nums">
              共 {listQuery.data?.total ?? 0} 个版本
            </span>
          </div>
          <p className="admin-page-subtitle">
            管理桌面端多平台安装包草稿、自动更新清单（latest.json）与最低兼容版本强更门禁
          </p>
        </div>

        <div className="admin-page-head-actions">
          <Button icon={<FileTextOutlined />} onClick={() => openManifestPreview()}>
            latest.json
          </Button>
          <Button icon={<CodeOutlined />} onClick={() => setCiGuideOpen(true)}>
            CI 接入
          </Button>
          <Permission code="release:policy">
            <Button icon={<SafetyCertificateOutlined />} onClick={() => setPolicyOpen(true)}>
              最低版本门禁
            </Button>
          </Permission>
          <Permission code="release:create">
            <Button
              type="primary"
              icon={<PlusOutlined />}
              onClick={() => setCreateOpen(true)}
            >
              新建版本草稿
            </Button>
          </Permission>
        </div>
      </div>

      <div className="admin-kpi-grid">
        <div className="admin-kpi-card">
          <div className="admin-kpi-top">
            <span className="admin-kpi-label">当前线上生效版本</span>
            <span className="admin-kpi-icon admin-kpi-icon--green">
              <RocketOutlined />
            </span>
          </div>
          <div className="admin-kpi-value mono">{publishedRelease?.tag || '未发布'}</div>
          <div className="admin-kpi-meta">
            {publishedRelease ? (
              <span className="admin-kpi-chip admin-kpi-chip--success">
                更新平台 {publishedRelease.manifestPlatforms.length} 个
              </span>
            ) : (
              <span className="admin-kpi-chip">等待草稿审核发布</span>
            )}
          </div>
        </div>

        <div className="admin-kpi-card">
          <div className="admin-kpi-top">
            <span className="admin-kpi-label">版本记录 / 服务器占用</span>
            <span className="admin-kpi-icon admin-kpi-icon--blue">
              <HddOutlined />
            </span>
          </div>
          <div className="admin-kpi-value">{listQuery.data?.total ?? 0} 个版本</div>
          <div className="admin-kpi-meta">
            <span className="admin-kpi-chip admin-kpi-chip--accent tabular-nums">
              本页 {formatBytes(totalLocalSize)}
            </span>
            <span className="admin-kpi-chip tabular-nums">下载 {totalDownloads}</span>
          </div>
        </div>

        <div className="admin-kpi-card">
          <div className="admin-kpi-top">
            <span className="admin-kpi-label">最低版本兼容门禁</span>
            <span
              className={`admin-kpi-icon ${
                policyQuery.data?.minSupportedVersion
                  ? 'admin-kpi-icon--amber'
                  : 'admin-kpi-icon--cyan'
              }`}
            >
              <SafetyCertificateOutlined />
            </span>
          </div>
          <div className="admin-kpi-value mono">
            {policyQuery.data?.minSupportedVersion
              ? `>= v${policyQuery.data.minSupportedVersion}`
              : '未启用'}
          </div>
          <div className="admin-kpi-meta">
            <span
              className={`admin-kpi-chip tabular-nums ${
                outdatedCount > 0 ? 'admin-kpi-chip--danger' : 'admin-kpi-chip--success'
              }`}
            >
              过旧终端 {outdatedCount} / {totalBoundDevices}
            </span>
          </div>
        </div>

        <div className="admin-kpi-card">
          <div className="admin-kpi-top">
            <span className="admin-kpi-label">已绑定活跃终端</span>
            <span className="admin-kpi-icon admin-kpi-icon--purple">
              <DesktopOutlined />
            </span>
          </div>
          <div className="admin-kpi-value">{totalBoundDevices.toLocaleString()}</div>
          <div className="admin-kpi-meta">
            <span>覆盖 {devicesQuery.data?.byVersion?.length ?? 0} 个上报版本</span>
          </div>
        </div>
      </div>

      <Card className="page-card admin-table-card">
        <Tabs
          activeKey={activeTab}
          onChange={setActiveTab}
          items={[
            {
              key: 'releases',
              label: '版本发布列表',
              children: (
                <>
                  <div className="admin-toolbar-strip">
                    <div className="admin-toolbar-filters">
                      <Space.Compact style={{ width: 280, maxWidth: '100%' }}>
                        <Input
                          allowClear
                          prefix={<SearchOutlined className="admin-search-icon" />}
                          placeholder="搜索版本号 / Tag / 更新说明"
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
                        placeholder="全部版本状态"
                        style={{ width: 150 }}
                        value={statusFilter}
                        onChange={(val) => {
                          setStatusFilter(val);
                          setPage(1);
                        }}
                        options={Object.entries(RELEASE_STATUS_META).map(([value, m]) => ({
                          value,
                          label: m.label,
                        }))}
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
                      <Button
                        icon={<ReloadOutlined />}
                        loading={listQuery.isFetching}
                        onClick={refreshAll}
                      >
                        刷新
                      </Button>
                    </div>
                  </div>

                  <Table
                    className="admin-table"
                    rowKey="id"
                    size="small"
                    loading={listQuery.isLoading}
                    dataSource={listQuery.data?.items || []}
                    scroll={{ x: 1120 }}
                    locale={{
                      emptyText: (
                        <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无版本发布记录" />
                      ),
                    }}
                    pagination={{
                      current: page,
                      pageSize,
                      total: listQuery.data?.total || 0,
                      showSizeChanger: true,
                      showTotal: (t) => `共 ${t} 个版本`,
                      onChange: (p, ps) => {
                        setPage(p);
                        setPageSize(ps);
                      },
                    }}
                    columns={[
                      {
                        title: '版本 / Tag',
                        width: 164,
                        render: (_: unknown, r: ReleaseItem) => (
                          <div className="table-cell-stack">
                            <div className="table-cell-primary">
                              <span className="mono">{r.tag || `v${r.version}`}</span>
                              {r.isPrerelease && <Tag color="purple">预发布</Tag>}
                            </div>
                            <span className="table-cell-sub">{r.title}</span>
                          </div>
                        ),
                      },
                      {
                        title: '状态',
                        dataIndex: 'status',
                        width: 96,
                        render: (st: string) => {
                          const meta = RELEASE_STATUS_META[st] || {
                            color: 'default',
                            label: st,
                          };
                          return <Tag color={meta.color}>{meta.label}</Tag>;
                        },
                      },
                      {
                        title: '来源',
                        dataIndex: 'source',
                        width: 126,
                        render: (src: string) => (
                          <Tag color={src === 'github_actions' ? 'geekblue' : 'default'}>
                            {src === 'github_actions' ? 'GitHub Actions' : '后台手动'}
                          </Tag>
                        ),
                      },
                      {
                        title: '安装包与自动更新',
                        width: 230,
                        render: (_: unknown, r: ReleaseItem) =>
                          r.assets.length > 0 && !r.assetCount ? (
                            <Text type="secondary">文件已清理 · 0 B</Text>
                          ) : (
                            <div className="table-cell-stack">
                              <span style={{ fontSize: 12.5 }}>
                                共 <strong>{r.assetCount}</strong> 个文件 ·{' '}
                                <span className="tabular-nums">{formatBytes(r.totalSize)}</span>
                              </span>
                              <div className="admin-tag-list">
                                {r.manifestPlatforms.length > 0 ? (
                                  r.manifestPlatforms.map((p) => (
                                    <Tag key={p} color="green" style={{ fontSize: 11 }}>
                                      {RELEASE_PLATFORM_META[p]?.label || p}
                                    </Tag>
                                  ))
                                ) : (
                                  <span className="table-cell-sub">暂无带签名自动更新包</span>
                                )}
                              </div>
                            </div>
                          ),
                      },
                      {
                        title: '下载量',
                        dataIndex: 'totalDownloads',
                        width: 78,
                        align: 'right',
                        render: (v: number) => <span className="tabular-nums">{v}</span>,
                      },
                      {
                        title: '发布 / 创建时间',
                        width: 196,
                        render: (_: unknown, r: ReleaseItem) => (
                          <div className="table-cell-stack tabular-nums">
                            <span style={{ whiteSpace: 'nowrap' }}>发：{fmtDateTime(r.publishedAt)}</span>
                            <span className="table-cell-sub">建：{fmtDateTime(r.createdAt)}</span>
                          </div>
                        ),
                      },
                      {
                        title: '操作',
                        width: 248,
                        render: (_: unknown, r: ReleaseItem) => (
                          <div className="table-actions">
                            <Button
                              size="small"
                              type="link"
                              icon={<CloudUploadOutlined />}
                              onClick={() => setDetailReleaseId(r.id)}
                            >
                              产物 ({r.assetCount})
                            </Button>

                            <Permission code="release:edit">
                              <Button
                                size="small"
                                type="link"
                                icon={<EditOutlined />}
                                onClick={() => setEditingRelease(r)}
                              >
                                编辑
                              </Button>
                            </Permission>

                            <Permission code="release:publish">
                              {r.status !== 'published' ? (
                                publishButton(r)
                              ) : (
                                <Popconfirm
                                  title={`确认撤回线上版本 ${r.tag}？`}
                                  description="撤回后 latest.json 将暂停返回该版本，直到重新发布其他版本。"
                                  onConfirm={() => handleYank(r)}
                                >
                                  <Button
                                    size="small"
                                    type="link"
                                    danger
                                    icon={<StopOutlined />}
                                  >
                                    撤回
                                  </Button>
                                </Popconfirm>
                              )}
                            </Permission>

                            <Permission code="release:delete">
                              {r.status !== 'published' && r.totalSize > 0 && (
                                <Popconfirm
                                  title="清理该版本的本地安装包文件？"
                                  description="仅删除服务器硬盘上的安装包以释放空间，保留数据库历史版本记录。"
                                  onConfirm={() => handlePurgeFiles(r)}
                                >
                                  <Tooltip title="清理本地包释放硬盘">
                                    <Button size="small" type="link" icon={<ClearOutlined />} />
                                  </Tooltip>
                                </Popconfirm>
                              )}
                              {r.status !== 'published' && (
                                <Popconfirm
                                  title={`永久删除版本 ${r.tag}？`}
                                  description="将同步删除数据库记录与本地硬盘上的全部安装包。"
                                  onConfirm={() => handleDeleteRelease(r)}
                                >
                                  <Button
                                    size="small"
                                    type="link"
                                    danger
                                    icon={<DeleteOutlined />}
                                  />
                                </Popconfirm>
                              )}
                            </Permission>
                          </div>
                        ),
                      },
                    ]}
                  />
                </>
              ),
            },
            {
              key: 'devices',
              label: (
                <Space size={6}>
                  <span>终端版本分布</span>
                  {outdatedCount > 0 && <Badge count={outdatedCount} size="small" />}
                </Space>
              ),
              children: (
                <div className="admin-tab-pane-body">
                  {devicesQuery.data?.byVersion?.length ? (
                    <div className="admin-drawer-panel">
                      <EChartBox option={deviceChartOption} height={240} />
                    </div>
                  ) : (
                    <Empty
                      image={Empty.PRESENTED_IMAGE_SIMPLE}
                      description="暂无已激活终端的版本上报数据"
                    />
                  )}

                  <div className="admin-drawer-panel--flush">
                    <Table
                      className="admin-table"
                      rowKey="licenseId"
                      size="small"
                      loading={devicesQuery.isLoading}
                      dataSource={devicesQuery.data?.devices || []}
                      scroll={{ x: 820 }}
                      locale={{
                        emptyText: (
                          <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无已绑定设备" />
                        ),
                      }}
                      pagination={{ pageSize: 20, showTotal: (t) => `共 ${t} 台已绑定设备` }}
                      columns={[
                        {
                          title: '密钥掩码',
                          dataIndex: 'keyMask',
                          width: 192,
                          render: (v: string) => <span className="mono">{v}</span>,
                        },
                        {
                          title: '客户标签',
                          dataIndex: 'label',
                          width: 150,
                          render: (v) => v || '-',
                        },
                        {
                          title: '设备名称 / 系统',
                          render: (_: unknown, r) => (
                            <div className="table-cell-stack">
                              <span>{r.deviceName || '-'}</span>
                              <span className="table-cell-sub">{r.deviceOs || '-'}</span>
                            </div>
                          ),
                        },
                        {
                          title: '当前版本',
                          dataIndex: 'appVersion',
                          width: 150,
                          render: (v: string, r) => (
                            <Space size={6}>
                              <Tag color={r.outdated ? 'volcano' : 'green'} className="mono">
                                {v}
                              </Tag>
                              {r.outdated && (
                                <Tooltip title="低于当前配置的最低支持版本">
                                  <WarningOutlined style={{ color: '#fa541c' }} />
                                </Tooltip>
                              )}
                            </Space>
                          ),
                        },
                        {
                          title: '最近 IP',
                          dataIndex: 'lastIp',
                          width: 136,
                          render: (v) => <span className="mono">{v || '-'}</span>,
                        },
                        {
                          title: '最近在线时间',
                          dataIndex: 'lastSeenAt',
                          width: 168,
                          render: (v: string | null) => (
                            <span className="tabular-nums">{fmtDateTime(v)}</span>
                          ),
                        },
                      ]}
                    />
                  </div>
                </div>
              ),
            },
          ]}
        />
      </Card>

      {/* 版本产物详情与上传抽屉 */}
      <Drawer
        rootClassName="admin-drawer"
        title={
          <div className="admin-drawer-title">
            <span className="admin-drawer-title-main">
              {detailQuery.data ? `版本产物管理 · ${detailQuery.data.tag}` : '版本产物管理'}
            </span>
            {detailQuery.data && (
              <span className="admin-drawer-title-sub">
                状态：{RELEASE_STATUS_META[detailQuery.data.status]?.label || detailQuery.data.status}
                {detailQuery.data.commitSha
                  ? ` · Commit ${detailQuery.data.commitSha.slice(0, 8)}`
                  : ''}
              </span>
            )}
          </div>
        }
        size="min(920px, 96vw)"
        open={detailReleaseId !== null}
        onClose={() => setDetailReleaseId(null)}
        extra={
          detailQuery.data && (
            <Space size={8}>
              <Button
                icon={<FileTextOutlined />}
                onClick={() => openManifestPreview(detailQuery.data?.id)}
              >
                预览清单
              </Button>
              <Permission code="release:publish">
                {detailQuery.data.status !== 'published' && publishButton(detailQuery.data, true)}
              </Permission>
            </Space>
          )
        }
      >
        {detailQuery.data && (
          <div className="admin-drawer-stack">
            <div className="admin-drawer-section">
              <h3 className="admin-drawer-section-title">版本信息</h3>
              <Descriptions size="small" bordered column={{ xs: 1, sm: 2 }}>
                <Descriptions.Item label="版本号">
                  <Text strong className="mono">
                    {detailQuery.data.version}
                  </Text>
                </Descriptions.Item>
                <Descriptions.Item label="来源">
                  {detailQuery.data.source === 'github_actions' ? 'GitHub Actions' : '后台手动'}
                </Descriptions.Item>
                <Descriptions.Item label="Commit SHA">
                  <span className="mono">{detailQuery.data.commitSha || '-'}</span>
                </Descriptions.Item>
                <Descriptions.Item label="发布时间">
                  <span className="tabular-nums">{fmtDateTime(detailQuery.data.publishedAt)}</span>
                </Descriptions.Item>
                <Descriptions.Item label="更新说明" span={2}>
                  <pre
                    style={{
                      margin: 0,
                      whiteSpace: 'pre-wrap',
                      fontFamily: 'inherit',
                      fontSize: 13,
                      lineHeight: 1.6,
                    }}
                  >
                    {detailQuery.data.notes || '暂无更新说明'}
                  </pre>
                </Descriptions.Item>
              </Descriptions>
            </div>

            <Permission code="release:upload">
              <div className="admin-drawer-section">
                <div className="admin-drawer-section-head">
                  <h3 className="admin-drawer-section-title">上传本地安装包 / 自动更新包</h3>
                  <Text type="secondary" style={{ fontSize: 12 }}>
                    支持最高 1GB 流式落盘，同名产物幂等覆盖
                  </Text>
                </div>
                <div className="admin-drawer-panel">
                  <Row gutter={[12, 12]} style={{ marginBottom: 12 }}>
                    <Col xs={24} sm={12}>
                      <Select
                        allowClear
                        style={{ width: '100%' }}
                        placeholder="目标平台（留空按文件名自动识别）"
                        value={uploadPlatform}
                        onChange={setUploadPlatform}
                        options={Object.entries(RELEASE_PLATFORM_META).map(([value, m]) => ({
                          value,
                          label: m.label,
                        }))}
                      />
                    </Col>
                    <Col xs={24} sm={12}>
                      <Select
                        allowClear
                        style={{ width: '100%' }}
                        placeholder="产物类型（留空按扩展名自动识别）"
                        value={uploadKind}
                        onChange={setUploadKind}
                        options={Object.entries(RELEASE_ASSET_KIND_META).map(([value, m]) => ({
                          value,
                          label: m.label,
                        }))}
                      />
                    </Col>
                    <Col span={24}>
                      <Input.TextArea
                        rows={2}
                        placeholder="可选：粘贴对应 .sig 文件中的 minisign 签名（仅自动更新包 .app.tar.gz / .exe 需要，用于写入 latest.json）"
                        value={uploadSignature}
                        onChange={(e) => setUploadSignature(e.target.value)}
                      />
                    </Col>
                  </Row>

                  <Upload.Dragger
                    multiple={false}
                    showUploadList={false}
                    disabled={uploading}
                    customRequest={handleCustomUpload}
                  >
                    <p className="ant-upload-drag-icon">
                      <InboxOutlined />
                    </p>
                    <p className="ant-upload-text">
                      点击或拖拽 .dmg / .exe / .deb / .AppImage / .app.tar.gz 到此上传
                    </p>
                    <p className="ant-upload-hint">
                      文件将直接流式写入服务器本地磁盘并自动计算 SHA-256
                    </p>
                  </Upload.Dragger>

                  {uploading && (
                    <Progress percent={uploadPercent} status="active" style={{ marginTop: 12 }} />
                  )}
                </div>
              </div>
            </Permission>

            <div className="admin-drawer-section">
              <h3 className="admin-drawer-section-title">
                产物列表（{detailQuery.data.assets?.length || 0}）
              </h3>
              <div className="admin-drawer-panel--flush">
                <Table
                  className="admin-table"
                  rowKey="id"
                  size="small"
                  pagination={false}
                  dataSource={detailQuery.data.assets || []}
                  scroll={{ x: 760 }}
                  locale={{
                    emptyText: (
                      <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="尚未上传安装包产物" />
                    ),
                  }}
                  columns={[
                    {
                      title: '文件名',
                      dataIndex: 'fileName',
                      render: (v: string, a: ReleaseAssetItem) => (
                        <div className="table-cell-stack">
                          <Text strong className="mono" style={{ fontSize: 12.5 }}>
                            {v}
                          </Text>
                          <div style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                            <span className="table-cell-sub mono">
                              SHA256: {a.sha256.slice(0, 16)}…
                            </span>
                            <Button
                              size="small"
                              type="link"
                              style={{ paddingInline: 2, height: 20 }}
                              icon={<CopyOutlined />}
                              onClick={() => copyText(a.sha256, '已复制完整 SHA-256')}
                            />
                          </div>
                        </div>
                      ),
                    },
                    {
                      title: '平台 / 类型',
                      width: 190,
                      render: (_: unknown, a: ReleaseAssetItem) => (
                        <div className="table-cell-stack">
                          <div>
                            <Tag color={RELEASE_PLATFORM_META[a.platform]?.color || 'default'}>
                              {RELEASE_PLATFORM_META[a.platform]?.label || a.platform}
                            </Tag>
                          </div>
                          <div className="admin-tag-list">
                            <Tag color={RELEASE_ASSET_KIND_META[a.assetKind]?.color || 'default'}>
                              {RELEASE_ASSET_KIND_META[a.assetKind]?.label || a.assetKind}
                            </Tag>
                            {a.hasSignature && (
                              <Tooltip title="已附带 minisign 签名，可纳入 latest.json">
                                <Tag icon={<CheckCircleOutlined />} color="green">
                                  已签名
                                </Tag>
                              </Tooltip>
                            )}
                          </div>
                        </div>
                      ),
                    },
                    {
                      title: '大小 / 状态',
                      width: 124,
                      render: (_: unknown, a: ReleaseAssetItem) => (
                        <div className="table-cell-stack">
                          <span className="tabular-nums">{formatBytes(a.fileSize)}</span>
                          <div>
                            <Tag color={a.fileExists ? 'green' : 'default'}>
                              {a.fileExists ? '本地已落盘' : '已清理'}
                            </Tag>
                          </div>
                        </div>
                      ),
                    },
                    {
                      title: '下载',
                      dataIndex: 'downloadCount',
                      width: 68,
                      align: 'right',
                      render: (v: number) => <span className="tabular-nums">{v}</span>,
                    },
                    {
                      title: '操作',
                      width: 132,
                      render: (_: unknown, a: ReleaseAssetItem) => (
                        <div className="table-actions">
                          <Tooltip title="复制下载链接">
                            <Button
                              size="small"
                              type="link"
                              icon={<CopyOutlined />}
                              disabled={!a.fileExists}
                              onClick={() => copyText(a.downloadUrl, '已复制安装包下载链接')}
                            />
                          </Tooltip>
                          <Tooltip title="直接下载">
                            <Button
                              size="small"
                              type="link"
                              icon={<DownloadOutlined />}
                              disabled={!a.fileExists}
                              href={a.downloadUrl}
                              target="_blank"
                            />
                          </Tooltip>
                          <Permission code="release:delete">
                            <Popconfirm
                              title={`删除产物 ${a.fileName}？`}
                              onConfirm={() => handleDeleteAsset(detailQuery.data!.id, a)}
                            >
                              <Button size="small" type="link" danger icon={<DeleteOutlined />} />
                            </Popconfirm>
                          </Permission>
                        </div>
                      ),
                    },
                  ]}
                />
              </div>
            </div>
          </div>
        )}
      </Drawer>

      {/* 新建版本草稿 */}
      <Modal
        title="新建客户端版本草稿"
        open={createOpen}
        width={520}
        onCancel={() => setCreateOpen(false)}
        onOk={() => createForm.submit()}
        destroyOnHidden
      >
        <Form form={createForm} layout="vertical" onFinish={handleCreate} style={{ marginTop: 8 }}>
          <Row gutter={16}>
            <Col xs={24} sm={12}>
              <Form.Item
                name="version"
                label="版本号（SemVer）"
                rules={[{ required: true, message: '请输入如 1.0.37 的版本号' }]}
              >
                <Input className="mono" placeholder="例如：1.0.37" />
              </Form.Item>
            </Col>
            <Col xs={24} sm={12}>
              <Form.Item name="tag" label="Git Tag（可选）">
                <Input className="mono" placeholder="默认自动补 v 前缀" />
              </Form.Item>
            </Col>
          </Row>
          <Form.Item name="title" label="版本标题">
            <Input placeholder="例如：Daolue v1.0.37" />
          </Form.Item>
          <Form.Item name="notes" label="更新说明（支持 Markdown）">
            <Input.TextArea rows={4} placeholder="填写本版本新增功能与修复说明…" />
          </Form.Item>
          <div className="admin-form-switch-row">
            <Form.Item name="isPrerelease" label="预发布版本" valuePropName="checked">
              <Switch />
            </Form.Item>
          </div>
        </Form>
      </Modal>

      {/* 编辑版本信息 */}
      <Modal
        title={`编辑版本说明 · ${editingRelease?.tag || ''}`}
        open={editingRelease !== null}
        width={520}
        onCancel={() => setEditingRelease(null)}
        onOk={() => editForm.submit()}
        destroyOnHidden
      >
        <Form form={editForm} layout="vertical" onFinish={handleUpdate} style={{ marginTop: 8 }}>
          <Form.Item name="title" label="版本标题" rules={[{ required: true }]}>
            <Input />
          </Form.Item>
          <Form.Item name="notes" label="更新说明">
            <Input.TextArea rows={5} />
          </Form.Item>
          <Form.Item name="commitSha" label="Commit SHA">
            <Input className="mono" />
          </Form.Item>
          <div className="admin-form-switch-row">
            <Form.Item name="isPrerelease" label="预发布版本" valuePropName="checked">
              <Switch />
            </Form.Item>
          </div>
        </Form>
      </Modal>

      {/* 最低版本门禁弹窗 */}
      <Modal
        title="最低兼容版本强更门禁"
        open={policyOpen}
        width={520}
        onCancel={() => setPolicyOpen(false)}
        onOk={() => policyForm.submit()}
        destroyOnHidden
      >
        <Alert
          type="info"
          showIcon
          style={{ marginBottom: 16 }}
          title="无需修改桌面端代码即可生效"
          description="桌面端每次在线校验授权时都会上报 app_version。配置最低版本后，低于该版本的旧客户端会被自动拦截并直接弹出下方提示语；留空表示关闭门禁。"
        />
        <Form form={policyForm} layout="vertical" onFinish={handleSavePolicy}>
          <Form.Item name="minSupportedVersion" label="最低允许版本号（留空关闭）">
            <Input className="mono" placeholder="例如：1.0.36" />
          </Form.Item>
          <Form.Item name="minVersionMessage" label="拦截提示文案（可选）">
            <Input.TextArea
              rows={3}
              placeholder="例如：当前桌面客户端版本过旧，请前往管理后台获取最新安装包升级后继续使用。"
            />
          </Form.Item>
        </Form>
      </Modal>

      {/* latest.json 实时预览 */}
      <Modal
        title="自动更新清单（latest.json）实时预览"
        open={manifestOpen}
        width={720}
        zIndex={1200}
        footer={
          <Space size={8}>
            {manifestData?.latestUrl && (
              <Button
                icon={<CopyOutlined />}
                onClick={() => copyText(manifestData.latestUrl, '已复制 latest.json 地址')}
              >
                复制清单 URL
              </Button>
            )}
            <Button type="primary" onClick={() => setManifestOpen(false)}>
              关闭
            </Button>
          </Space>
        }
        onCancel={() => setManifestOpen(false)}
      >
        {manifestData && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
            <Alert
              type={manifestData.published ? 'success' : 'warning'}
              showIcon
              title={
                manifestData.published
                  ? `公开更新接口地址：${manifestData.latestUrl}`
                  : '当前尚无线上已发布版本（或正在预览草稿），公开接口将在发布后生效'
              }
            />
            <pre className="code-block">
              {manifestData.manifest
                ? JSON.stringify(manifestData.manifest, null, 2)
                : '// 暂无可生成的更新清单'}
            </pre>
          </div>
        )}
      </Modal>

      {/* GitHub Actions 对接指引 */}
      <Modal
        title="GitHub Actions 自动上传对接指南"
        open={ciGuideOpen}
        width={740}
        footer={
          <Button type="primary" onClick={() => setCiGuideOpen(false)}>
            知道了
          </Button>
        }
        onCancel={() => setCiGuideOpen(false)}
      >
        <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
          <Alert
            type="info"
            showIcon
            title="打 Tag 自动推送安装包到本服务器本地，无需阿里云 OSS"
            description="在 GitHub 仓库 Settings → Secrets and variables → Actions 中配置以下两个 Secret，后续推送 v* 标签即可自动将全部平台安装包与 .sig 签名上传到本后台生成草稿，审核后一键发布上线。"
          />
          <Descriptions bordered size="small" column={1}>
            <Descriptions.Item label="DAXI_ADMIN_SERVER_URL">
              <Space size={6}>
                <span className="mono">{currentOrigin || 'https://你的后台域名'}</span>
                {currentOrigin && (
                  <Button
                    size="small"
                    type="link"
                    icon={<CopyOutlined />}
                    onClick={() => copyText(currentOrigin, '已复制服务器地址')}
                  />
                )}
              </Space>
            </Descriptions.Item>
            <Descriptions.Item label="DAXI_CI_UPLOAD_TOKEN">
              与服务器环境变量 <Text code>DAXI_SERVER_CI_UPLOAD_TOKEN</Text> 保持一致的随机长密钥
            </Descriptions.Item>
          </Descriptions>
          <div>
            <Paragraph strong style={{ marginBottom: 8 }}>
              也可在本地命令行手动推送构建目录：
            </Paragraph>
            <pre className="code-block">{`python3 scripts/upload_release_to_admin.py \\
  --server-url "${currentOrigin || 'https://admin.example.com'}" \\
  --token "$DAXI_CI_UPLOAD_TOKEN" \\
  --tag v1.0.37 \\
  --assets-dir ./release-assets \\
  --notes-file ./release-notes.md`}</pre>
          </div>
        </div>
      </Modal>
    </div>
  );
}
