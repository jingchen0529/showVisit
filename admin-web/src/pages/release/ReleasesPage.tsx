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
  DownloadOutlined,
  EditOutlined,
  FileTextOutlined,
  InboxOutlined,
  PlusOutlined,
  ReloadOutlined,
  RocketOutlined,
  RollbackOutlined,
  SafetyCertificateOutlined,
  StopOutlined,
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
  const { message } = App.useApp();
  const queryClient = useQueryClient();

  const [activeTab, setActiveTab] = useState('releases');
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
    queryClient.invalidateQueries({ queryKey: ['releases-list'] });
    queryClient.invalidateQueries({ queryKey: ['releases-policy'] });
    queryClient.invalidateQueries({ queryKey: ['releases-devices'] });
    if (detailReleaseId !== null) {
      queryClient.invalidateQueries({ queryKey: ['release-detail', detailReleaseId] });
    }
  };

  const publishedRelease = useMemo(
    () => (listQuery.data?.items || []).find((r) => r.status === 'published') || null,
    [listQuery.data],
  );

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

  const handlePublish = async (rel: ReleaseItem) => {
    try {
      const res = await releasesApi.publish(rel.id);
      message.success(res.message);
      refreshAll();
    } catch (err) {
      message.error(err instanceof Error ? err.message : '发布失败');
    }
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
      message.success(
        `${res.message}（释放 ${formatBytes(res.data.freedBytes)}）`,
      );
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

  return (
    <Space orientation="vertical" size={16} style={{ width: '100%' }}>
      <Row gutter={[16, 16]}>
        <Col xs={24} sm={12} xl={6}>
          <Card className="kpi-card" style={{ height: '100%' }} styles={{ body: { padding: '16px 20px' } }}>
            <Text type="secondary">当前线上生效版本</Text>
            <div className="kpi-value mono" style={{ marginTop: 6 }}>
              {publishedRelease?.tag || '未发布'}
            </div>
            <div style={{ marginTop: 8 }}>
              {publishedRelease ? (
                <Tag color="green">
                  更新平台：{publishedRelease.manifestPlatforms.length} 个
                </Tag>
              ) : (
                <Tag color="default">等待草稿审核发布</Tag>
              )}
            </div>
          </Card>
        </Col>

        <Col xs={24} sm={12} xl={6}>
          <Card className="kpi-card" style={{ height: '100%' }} styles={{ body: { padding: '16px 20px' } }}>
            <Text type="secondary">本地已存版本 / 体积</Text>
            <div className="kpi-value" style={{ marginTop: 6 }}>
              {listQuery.data?.total ?? 0} 个版本
            </div>
            <div style={{ marginTop: 8 }}>
              <Tag color="blue">本页占用 {formatBytes(totalLocalSize)}</Tag>
              <Tag>累计下载 {totalDownloads}</Tag>
            </div>
          </Card>
        </Col>

        <Col xs={24} sm={12} xl={6}>
          <Card className="kpi-card" style={{ height: '100%' }} styles={{ body: { padding: '16px 20px' } }}>
            <Text type="secondary">最低版本兼容门禁</Text>
            <div className="kpi-value mono" style={{ marginTop: 6 }}>
              {policyQuery.data?.minSupportedVersion
                ? `>= v${policyQuery.data.minSupportedVersion}`
                : '未启用'}
            </div>
            <div style={{ marginTop: 8 }}>
              <Tag
                color={
                  (devicesQuery.data?.outdatedCount || 0) > 0 ? 'volcano' : 'green'
                }
              >
                过旧终端 {devicesQuery.data?.outdatedCount ?? 0} /{' '}
                {devicesQuery.data?.totalBoundDevices ?? 0}
              </Tag>
            </div>
          </Card>
        </Col>

        <Col xs={24} sm={12} xl={6}>
          <Card className="kpi-card" style={{ height: '100%' }} styles={{ body: { padding: '16px 20px' } }}>
            <Text type="secondary">自动更新与 CI 入口</Text>
            <Space style={{ marginTop: 12 }} wrap>
              <Button
                size="small"
                icon={<FileTextOutlined />}
                onClick={() => openManifestPreview()}
              >
                查看 latest.json
              </Button>
              <Button
                size="small"
                icon={<CodeOutlined />}
                onClick={() => setCiGuideOpen(true)}
              >
                CI 上传配置
              </Button>
            </Space>
          </Card>
        </Col>
      </Row>

      <Card className="page-card">
        <Tabs
          activeKey={activeTab}
          onChange={setActiveTab}
          tabBarExtraContent={
            <Space wrap>
              <Permission code="release:policy">
                <Button
                  icon={<SafetyCertificateOutlined />}
                  onClick={() => setPolicyOpen(true)}
                >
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
            </Space>
          }
          items={[
            {
              key: 'releases',
              label: '版本发布列表',
              children: (
                <>
                  <div className="filter-toolbar">
                    <Input.Search
                      allowClear
                      placeholder="搜索版本号 / Tag / 更新说明"
                      style={{ width: 260 }}
                      onSearch={(val) => {
                        setKeyword(val.trim());
                        setPage(1);
                      }}
                    />
                    <Select
                      allowClear
                      placeholder="版本状态"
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
                    <Button
                      icon={<ReloadOutlined />}
                      loading={listQuery.isFetching}
                      onClick={refreshAll}
                    >
                      刷新
                    </Button>
                  </div>

                  <Table
                    rowKey="id"
                    loading={listQuery.isLoading}
                    dataSource={listQuery.data?.items || []}
                    scroll={{ x: 1040 }}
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
                        width: 155,
                        render: (_: unknown, r: ReleaseItem) => (
                          <div>
                            <Space size={6}>
                              <Text strong className="mono">
                                {r.tag || `v${r.version}`}
                              </Text>
                              {r.isPrerelease && <Tag color="purple">预发布</Tag>}
                            </Space>
                            <div style={{ fontSize: 12, color: 'var(--daxi-text-muted)' }}>
                              {r.title}
                            </div>
                          </div>
                        ),
                      },
                      {
                        title: '状态',
                        dataIndex: 'status',
                        width: 95,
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
                        width: 120,
                        render: (src: string) => (
                          <Tag color={src === 'github_actions' ? 'geekblue' : 'default'}>
                            {src === 'github_actions' ? 'GitHub Actions' : '后台手动'}
                          </Tag>
                        ),
                      },
                      {
                        title: '产物与自动更新就绪',
                        width: 215,
                        render: (_: unknown, r: ReleaseItem) => (
                          <Space orientation="vertical" size={2}>
                            <Text style={{ fontSize: 12.5 }}>
                              共 <strong>{r.assetCount}</strong> 个文件 ·{' '}
                              {formatBytes(r.totalSize)}
                            </Text>
                            <Space size={4} wrap>
                              {r.manifestPlatforms.length > 0 ? (
                                r.manifestPlatforms.map((p) => (
                                  <Tag key={p} color="green" style={{ fontSize: 11 }}>
                                    {RELEASE_PLATFORM_META[p]?.label || p}
                                  </Tag>
                                ))
                              ) : (
                                <Text type="secondary" style={{ fontSize: 11.5 }}>
                                  暂无带签名自动更新包
                                </Text>
                              )}
                            </Space>
                          </Space>
                        ),
                      },
                      {
                        title: '下载量',
                        dataIndex: 'totalDownloads',
                        width: 72,
                        align: 'right',
                        render: (v: number) => <span className="tabular-nums">{v}</span>,
                      },
                      {
                        title: '发布 / 创建时间',
                        width: 165,
                        render: (_: unknown, r: ReleaseItem) => (
                          <div style={{ fontSize: 12 }} className="tabular-nums">
                            <div>发：{fmtDateTime(r.publishedAt)}</div>
                            <div style={{ color: 'var(--daxi-text-muted)' }}>
                              建：{fmtDateTime(r.createdAt)}
                            </div>
                          </div>
                        ),
                      },
                      {
                        title: '操作',
                        fixed: 'right',
                        width: 235,
                        render: (_: unknown, r: ReleaseItem) => (
                          <Space size={4} wrap>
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
                                <Popconfirm
                                  title={
                                    r.status === 'draft'
                                      ? `确认发布 ${r.tag} 为线上生效版本？`
                                      : `确认回滚并重新上线 ${r.tag}？`
                                  }
                                  description="发布后 /api/releases/latest.json 将立即指向该版本，原线上版本将自动归档。"
                                  onConfirm={() => handlePublish(r)}
                                >
                                  <Button
                                    size="small"
                                    type="link"
                                    icon={
                                      r.status === 'draft' ? (
                                        <RocketOutlined />
                                      ) : (
                                        <RollbackOutlined />
                                      )
                                    }
                                  >
                                    {r.status === 'draft' ? '发布上线' : '一键回滚'}
                                  </Button>
                                </Popconfirm>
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
                          </Space>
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
                  {(devicesQuery.data?.outdatedCount || 0) > 0 && (
                    <Badge count={devicesQuery.data?.outdatedCount} size="small" />
                  )}
                </Space>
              ),
              children: (
                <Space orientation="vertical" size={16} style={{ width: '100%' }}>
                  {devicesQuery.data?.byVersion?.length ? (
                    <EChartBox option={deviceChartOption} height={240} />
                  ) : (
                    <Empty description="暂无已激活终端的版本上报数据" />
                  )}

                  <Table
                    rowKey="licenseId"
                    size="small"
                    loading={devicesQuery.isLoading}
                    dataSource={devicesQuery.data?.devices || []}
                    pagination={{ pageSize: 20, showTotal: (t) => `共 ${t} 台已绑定设备` }}
                    columns={[
                      {
                        title: '密钥掩码',
                        dataIndex: 'keyMask',
                        width: 190,
                        render: (v: string) => <span className="mono">{v}</span>,
                      },
                      { title: '客户标签', dataIndex: 'label', width: 150, render: (v) => v || '-' },
                      {
                        title: '设备名称 / 系统',
                        render: (_: unknown, r) => (
                          <div>
                            <div>{r.deviceName || '-'}</div>
                            <Text type="secondary" style={{ fontSize: 12 }}>
                              {r.deviceOs}
                            </Text>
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
                      { title: '最近 IP', dataIndex: 'lastIp', width: 130, render: (v) => v || '-' },
                      {
                        title: '最近在线时间',
                        dataIndex: 'lastSeenAt',
                        width: 165,
                        render: (v: string | null) => (
                          <span className="tabular-nums">{fmtDateTime(v)}</span>
                        ),
                      },
                    ]}
                  />
                </Space>
              ),
            },
          ]}
        />
      </Card>

      {/* 版本产物详情与上传抽屉 */}
      <Drawer
        title={
          detailQuery.data
            ? `版本产物管理 · ${detailQuery.data.tag}（${RELEASE_STATUS_META[detailQuery.data.status]?.label || detailQuery.data.status}）`
            : '版本产物管理'
        }
        size={920}
        open={detailReleaseId !== null}
        onClose={() => setDetailReleaseId(null)}
        extra={
          detailQuery.data && (
            <Space>
              <Button
                icon={<FileTextOutlined />}
                onClick={() => openManifestPreview(detailQuery.data?.id)}
              >
                预览清单
              </Button>
              <Permission code="release:publish">
                {detailQuery.data.status !== 'published' && (
                  <Popconfirm
                    title={`确认发布 ${detailQuery.data.tag} 上线？`}
                    onConfirm={() => handlePublish(detailQuery.data!)}
                  >
                    <Button type="primary" icon={<RocketOutlined />}>
                      发布上线
                    </Button>
                  </Popconfirm>
                )}
              </Permission>
            </Space>
          )
        }
      >
        {detailQuery.data && (
          <Space orientation="vertical" size={18} style={{ width: '100%' }}>
            <Descriptions size="small" bordered column={2}>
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
                {fmtDateTime(detailQuery.data.publishedAt)}
              </Descriptions.Item>
              <Descriptions.Item label="更新说明" span={2}>
                <pre
                  style={{
                    margin: 0,
                    whiteSpace: 'pre-wrap',
                    fontFamily: 'inherit',
                    fontSize: 13,
                  }}
                >
                  {detailQuery.data.notes || '暂无更新说明'}
                </pre>
              </Descriptions.Item>
            </Descriptions>

            <Permission code="release:upload">
              <Card size="small" title="上传本地安装包 / 自动更新包（支持最高 1GB 流式落盘）">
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
                    文件将直接流式写入服务器本地磁盘并自动计算 SHA-256，同名产物自动幂等覆盖
                  </p>
                </Upload.Dragger>

                {uploading && (
                  <Progress percent={uploadPercent} status="active" style={{ marginTop: 10 }} />
                )}
              </Card>
            </Permission>

            <Table
              rowKey="id"
              size="small"
              pagination={false}
              dataSource={detailQuery.data.assets || []}
              scroll={{ x: 780 }}
              columns={[
                {
                  title: '文件名',
                  dataIndex: 'fileName',
                  render: (v: string, a: ReleaseAssetItem) => (
                    <div>
                      <Text strong className="mono" style={{ fontSize: 12.5 }}>
                        {v}
                      </Text>
                      <div style={{ fontSize: 11.5, color: 'var(--daxi-text-muted)' }}>
                        SHA256: <span className="mono">{a.sha256.slice(0, 16)}…</span>
                        <Button
                          size="small"
                          type="link"
                          icon={<CopyOutlined />}
                          onClick={() => copyText(a.sha256, '已复制完整 SHA-256')}
                        />
                      </div>
                    </div>
                  ),
                },
                {
                  title: '平台 / 类型',
                  width: 175,
                  render: (_: unknown, a: ReleaseAssetItem) => (
                    <Space orientation="vertical" size={4}>
                      <Tag color={RELEASE_PLATFORM_META[a.platform]?.color || 'default'}>
                        {RELEASE_PLATFORM_META[a.platform]?.label || a.platform}
                      </Tag>
                      <Space size={4}>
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
                      </Space>
                    </Space>
                  ),
                },
                {
                  title: '大小 / 状态',
                  width: 115,
                  render: (_: unknown, a: ReleaseAssetItem) => (
                    <div>
                      <div className="tabular-nums">{formatBytes(a.fileSize)}</div>
                      <Tag color={a.fileExists ? 'green' : 'default'} style={{ marginTop: 4 }}>
                        {a.fileExists ? '本地已落盘' : '已清理'}
                      </Tag>
                    </div>
                  ),
                },
                {
                  title: '下载',
                  dataIndex: 'downloadCount',
                  width: 65,
                  align: 'right',
                },
                {
                  title: '操作',
                  width: 165,
                  render: (_: unknown, a: ReleaseAssetItem) => (
                    <Space size={2}>
                      <Tooltip title="复制下载链接">
                        <Button
                          size="small"
                          type="link"
                          icon={<CopyOutlined />}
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
                    </Space>
                  ),
                },
              ]}
            />
          </Space>
        )}
      </Drawer>

      {/* 新建版本草稿 */}
      <Modal
        title="新建客户端版本草稿"
        open={createOpen}
        onCancel={() => setCreateOpen(false)}
        onOk={() => createForm.submit()}
        destroyOnHidden
      >
        <Form form={createForm} layout="vertical" onFinish={handleCreate}>
          <Form.Item
            name="version"
            label="版本号（SemVer）"
            rules={[{ required: true, message: '请输入如 1.0.37 的版本号' }]}
          >
            <Input placeholder="例如：1.0.37" />
          </Form.Item>
          <Form.Item name="tag" label="Git Tag（可选，默认自动补 v 前缀）">
            <Input placeholder="例如：v1.0.37" />
          </Form.Item>
          <Form.Item name="title" label="版本标题">
            <Input placeholder="例如：Daolue v1.0.37" />
          </Form.Item>
          <Form.Item name="notes" label="更新说明（支持 Markdown）">
            <Input.TextArea rows={4} placeholder="填写本版本新增功能与修复说明…" />
          </Form.Item>
          <Form.Item name="isPrerelease" label="预发布版本" valuePropName="checked">
            <Switch />
          </Form.Item>
        </Form>
      </Modal>

      {/* 编辑版本信息 */}
      <Modal
        title={`编辑版本说明 · ${editingRelease?.tag || ''}`}
        open={editingRelease !== null}
        onCancel={() => setEditingRelease(null)}
        onOk={() => editForm.submit()}
        destroyOnHidden
      >
        <Form form={editForm} layout="vertical" onFinish={handleUpdate}>
          <Form.Item name="title" label="版本标题" rules={[{ required: true }]}>
            <Input />
          </Form.Item>
          <Form.Item name="notes" label="更新说明">
            <Input.TextArea rows={5} />
          </Form.Item>
          <Form.Item name="commitSha" label="Commit SHA">
            <Input />
          </Form.Item>
          <Form.Item name="isPrerelease" label="预发布版本" valuePropName="checked">
            <Switch />
          </Form.Item>
        </Form>
      </Modal>

      {/* 最低版本门禁弹窗 */}
      <Modal
        title="最低兼容版本强更门禁"
        open={policyOpen}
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
            <Input placeholder="例如：1.0.36" />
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
        footer={
          <Space>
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
          <Space orientation="vertical" size={12} style={{ width: '100%' }}>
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
          </Space>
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
        <Space orientation="vertical" size={14} style={{ width: '100%' }}>
          <Alert
            type="info"
            showIcon
            title="打 Tag 自动推送安装包到本服务器本地，无需阿里云 OSS"
            description="在 GitHub 仓库 Settings → Secrets and variables → Actions 中配置以下两个 Secret，后续推送 v* 标签即可自动将全部平台安装包与 .sig 签名上传到本后台生成草稿，审核后一键发布上线。"
          />
          <Descriptions bordered size="small" column={1}>
            <Descriptions.Item label="DAXI_ADMIN_SERVER_URL">
              <Space>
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
            <Paragraph strong style={{ marginBottom: 6 }}>
              也可在本地命令行手动推送构建目录：
            </Paragraph>
            <pre className="code-block">{`python3 scripts/upload_release_to_admin.py \\
  --server-url "${currentOrigin || 'https://admin.example.com'}" \\
  --token "$DAXI_CI_UPLOAD_TOKEN" \\
  --tag v1.0.37 \\
  --assets-dir ./release-assets \\
  --notes-file ./release-notes.md`}</pre>
          </div>
        </Space>
      </Modal>
    </Space>
  );
}
