import { useEffect, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Alert,
  App,
  Button,
  Card,
  Col,
  DatePicker,
  Drawer,
  Empty,
  Form,
  Input,
  InputNumber,
  Modal,
  Popconfirm,
  Row,
  Select,
  Space,
  Table,
  Tag,
  Tooltip,
  Typography,
} from 'antd';
import {
  CopyOutlined,
  DownloadOutlined,
  EditOutlined,
  HistoryOutlined,
  LockOutlined,
  PauseCircleOutlined,
  PlayCircleOutlined,
  PlusOutlined,
  ReloadOutlined,
  SearchOutlined,
  StopOutlined,
  UndoOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import { licensesApi, type LicenseItem } from '@/api/licenses';
import { systemApi } from '@/api/system';
import { Permission } from '@/components/Permission';
import { useAuthStore } from '@/stores/authStore';
import {
  LICENSE_EVENT_META,
  LICENSE_STATUS_META,
  fmtDateTime,
} from '@/utils/labels';

const { Text } = Typography;

export function LicensesPage() {
  const { message } = App.useApp();
  const queryClient = useQueryClient();
  const currentUser = useAuthStore((s) => s.user);
  const canViewAll = Boolean(currentUser?.canViewAllData ?? currentUser?.isSuperuser);
  const canManageLicenses = canViewAll;

  const [keywordInput, setKeywordInput] = useState('');
  const [keyword, setKeyword] = useState('');
  const [status, setStatus] = useState<string | undefined>();
  const [ownerUserId, setOwnerUserId] = useState<number | undefined>();
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);

  const [createOpen, setCreateOpen] = useState(false);
  const [createdPlainKeys, setCreatedPlainKeys] = useState<LicenseItem[]>([]);
  const [editingLic, setEditingLic] = useState<LicenseItem | null>(null);
  const [revokingLic, setRevokingLic] = useState<LicenseItem | null>(null);
  const [revokeReason, setRevokeReason] = useState('');
  const [eventsLic, setEventsLic] = useState<LicenseItem | null>(null);
  const [isWideScreen, setIsWideScreen] = useState(() =>
    typeof window !== 'undefined' ? window.innerWidth >= 960 : true,
  );

  useEffect(() => {
    const onResize = () => setIsWideScreen(window.innerWidth >= 960);
    window.addEventListener('resize', onResize);
    return () => window.removeEventListener('resize', onResize);
  }, []);

  const [createForm] = Form.useForm();
  const [editForm] = Form.useForm();

  const userOptionsQuery = useQuery({
    queryKey: ['system-user-options'],
    queryFn: systemApi.listUserOptions,
    enabled: canViewAll,
  });

  const ownerSelectOptions = (userOptionsQuery.data || []).map((u) => ({
    value: u.id,
    label: u.realName ? `${u.username}（${u.realName}）` : u.username,
  }));

  useEffect(() => {
    if (createOpen) {
      createForm.setFieldsValue({
        count: 1,
        label: '',
        remark: '',
        expiresAt: null,
        ownerUserId: currentUser?.userId ? Number(currentUser.userId) : undefined,
      });
    }
  }, [createOpen, createForm, currentUser]);

  useEffect(() => {
    if (editingLic) {
      editForm.setFieldsValue({
        label: editingLic.label,
        remark: editingLic.remark,
        expiresAt: editingLic.expiresAt ? dayjs(editingLic.expiresAt) : null,
        ownerUserId: editingLic.ownerUserId ?? undefined,
      });
    }
  }, [editingLic, editForm]);

  const listQuery = useQuery({
    queryKey: ['admin-licenses', keyword, status, ownerUserId, page, pageSize],
    queryFn: () =>
      licensesApi.list({
        keyword: keyword || undefined,
        status,
        ownerUserId: canViewAll ? ownerUserId : undefined,
        page,
        pageSize,
      }),
  });
  const issueBatchMax = listQuery.data?.batchMax ?? 20;

  const eventsQuery = useQuery({
    queryKey: ['license-events', eventsLic?.id],
    queryFn: () => licensesApi.listEvents(eventsLic!.id),
    enabled: eventsLic !== null,
  });

  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: ['admin-licenses'] });
  };

  const activeFilterCount =
    (keyword ? 1 : 0) + (status ? 1 : 0) + (canViewAll && ownerUserId != null ? 1 : 0);

  const handleReset = () => {
    setKeywordInput('');
    setKeyword('');
    setStatus(undefined);
    setOwnerUserId(undefined);
    setPage(1);
  };

  const handleBatchCreate = async (values: {
    count: number;
    label?: string;
    remark?: string;
    expiresAt?: dayjs.Dayjs | null;
    ownerUserId?: number | null;
  }) => {
    try {
      const res = await licensesApi.batchCreate({
        count: values.count,
        label: values.label,
        remark: values.remark,
        expiresAt: values.expiresAt ? values.expiresAt.toISOString() : null,
        ownerUserId: canViewAll ? (values.ownerUserId ?? null) : undefined,
      });
      message.success(res.message);
      setCreateOpen(false);
      createForm.resetFields();
      setCreatedPlainKeys(res.data.items);
      refresh();
    } catch (err) {
      message.error(err instanceof Error ? err.message : '签发密钥失败');
    }
  };

  const handleSaveMeta = async (values: {
    label?: string;
    remark?: string;
    expiresAt?: dayjs.Dayjs | null;
    ownerUserId?: number | null;
  }) => {
    if (!editingLic) return;
    try {
      const res = await licensesApi.updateMeta(editingLic.id, {
        label: values.label,
        remark: values.remark,
        expiresAt: values.expiresAt ? values.expiresAt.toISOString() : null,
        ...(canViewAll && values.ownerUserId ? { ownerUserId: values.ownerUserId } : {}),
      });
      message.success(res.message);
      setEditingLic(null);
      refresh();
    } catch (err) {
      message.error(err instanceof Error ? err.message : '更新失败');
    }
  };

  const handleToggle = async (lic: LicenseItem, enabled: boolean) => {
    try {
      const res = await licensesApi.toggleStatus(lic.id, { enabled });
      message.success(res.message);
      refresh();
    } catch (err) {
      message.error(err instanceof Error ? err.message : '切换状态失败');
    }
  };

  const handleConfirmRevoke = async () => {
    if (!revokingLic) return;
    try {
      const res = await licensesApi.revoke(revokingLic.id, revokeReason);
      message.success(res.message);
      setRevokingLic(null);
      setRevokeReason('');
      refresh();
    } catch (err) {
      message.error(err instanceof Error ? err.message : '吊销失败');
    }
  };

  const copyAllKeys = async () => {
    const text = createdPlainKeys
      .map((k) => `${k.label ? `[${k.label}] ` : ''}${k.plaintextKey}`)
      .join('\n');
    await navigator.clipboard.writeText(text);
    message.success('已复制全部明文密钥');
  };

  const downloadKeysTxt = () => {
    const text = createdPlainKeys
      .map(
        (k) =>
          `${k.plaintextKey}\t${k.label || ''}\t到期:${k.expiresAt ? fmtDateTime(k.expiresAt) : '永久'}`,
      )
      .join('\n');
    const blob = new Blob([text], { type: 'text/plain;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `daxi-licenses-${dayjs().format('YYYYMMDD-HHmmss')}.txt`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const totalCount = listQuery.data?.total ?? 0;
  const quota = listQuery.data?.quota;

  return (
    <div className="admin-page">
      <div className="admin-page-head">
        <div className="admin-page-head-main">
          <div className="admin-page-title-row">
            <h1 className="admin-page-title">授权密钥</h1>
            <span className="admin-page-count-pill tabular-nums">
              共 {totalCount.toLocaleString()} 把
            </span>
          </div>
          <p className="admin-page-subtitle">
            管理桌面端激活密钥、设备硬件指纹永久绑定状态与校验审计流水
          </p>
        </div>

        <div className="admin-page-head-actions">
          <Button icon={<ReloadOutlined />} loading={listQuery.isFetching} onClick={refresh}>
            刷新
          </Button>
          {canManageLicenses && (
            <Permission code="license:create">
              <Button
                type="primary"
                icon={<PlusOutlined />}
                onClick={() => setCreateOpen(true)}
              >
                批量签发密钥
              </Button>
            </Permission>
          )}
        </div>
      </div>

      <div className="admin-info-banner">
        <div className="admin-info-banner-left">
          <span className="admin-info-banner-icon">
            <LockOutlined />
          </span>
          <div className="admin-info-banner-text">
            <span className="admin-info-banner-title">一机一密永久绑定策略</span>
            <span className="admin-info-banner-desc">
              {canViewAll
                ? '每把密钥首次激活即与设备硬件指纹永久绑定（不可解绑）；桌面端上报的演出与采集记录自动归属至密钥所属账号。'
                : '每把密钥首次激活即与设备硬件指纹永久绑定（不可解绑）；当前仅展示您名下密钥，签发与状态变更由超级管理员统一处理。'}
            </span>
          </div>
        </div>

        {quota && (
          <div className={`admin-quota-pill tabular-nums${quota.remaining <= 0 ? ' is-warn' : ''}`}>
            <span>配额 {quota.used} / {quota.limit}</span>
            <span>·</span>
            <span>剩余 {quota.remaining} 把</span>
          </div>
        )}
      </div>

      <Card className="page-card admin-table-card">
        <div className="admin-toolbar-strip">
          <div className="admin-toolbar-filters">
            <Space.Compact style={{ width: 300, maxWidth: '100%' }}>
              <Input
                allowClear
                prefix={<SearchOutlined className="admin-search-icon" />}
                placeholder={
                  canViewAll
                    ? '搜索掩码 / 标签 / 账号 / 设备 / IP'
                    : '搜索掩码 / 标签 / 设备名 / 指纹 / IP'
                }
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

            {canViewAll && (
              <Select
                allowClear
                showSearch
                optionFilterProp="label"
                placeholder="全部归属账号"
                style={{ width: 184 }}
                value={ownerUserId}
                onChange={(v) => {
                  setOwnerUserId(v);
                  setPage(1);
                }}
                options={ownerSelectOptions}
              />
            )}

            <Select
              allowClear
              placeholder="全部密钥状态"
              style={{ width: 140 }}
              value={status}
              onChange={(v) => {
                setStatus(v);
                setPage(1);
              }}
              options={Object.entries(LICENSE_STATUS_META).map(([value, m]) => ({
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
          </div>
        </div>

        <Table
          className="admin-table"
          rowKey="id"
          size="small"
          loading={listQuery.isLoading}
          dataSource={listQuery.data?.items || []}
          scroll={{ x: 1260 }}
          locale={{
            emptyText: (
              <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无符合条件的授权密钥" />
            ),
          }}
          pagination={{
            current: page,
            pageSize,
            total: totalCount,
            showSizeChanger: true,
            showTotal: (t) => `共 ${t} 把授权密钥`,
            onChange: (p, ps) => {
              setPage(p);
              setPageSize(ps);
            },
          }}
          columns={[
            {
              title: '密钥掩码 / 标签',
              width: 192,
              render: (_: unknown, r: LicenseItem) => (
                <div className="table-cell-stack">
                  <Text strong className="mono">
                    {r.keyMask}
                  </Text>
                  <span className="table-cell-sub">{r.label || '未设标签'}</span>
                </div>
              ),
            },
            ...(canViewAll
              ? [
                  {
                    title: '归属账号',
                    width: 152,
                    render: (_: unknown, r: LicenseItem) =>
                      r.ownerAdmin ? (
                        <Tag color="purple">
                          {r.ownerAdmin.realName
                            ? `${r.ownerAdmin.username}（${r.ownerAdmin.realName}）`
                            : r.ownerAdmin.username}
                        </Tag>
                      ) : (
                        <Text type="secondary">未分配</Text>
                      ),
                  },
                ]
              : []),
            {
              title: '当前状态',
              dataIndex: 'effectiveStatus',
              width: 100,
              render: (v: string) => {
                const m = LICENSE_STATUS_META[v] || { color: 'default', label: v };
                return <Tag color={m.color}>{m.label}</Tag>;
              },
            },
            {
              title: '永久绑定设备（不可解绑）',
              width: 220,
              render: (_: unknown, r: LicenseItem) =>
                r.boundDeviceFingerprint ? (
                  <div className="table-cell-stack">
                    <div className="table-cell-primary">
                      <span>{r.boundDeviceName || '未命名设备'}</span>
                      {r.boundAppVersion && (
                        <Tag color="geekblue" style={{ fontSize: 11 }}>
                          v{r.boundAppVersion}
                        </Tag>
                      )}
                    </div>
                    <span className="table-cell-sub mono">
                      {r.boundDeviceOs || '-'} · {r.boundDeviceFingerprint.slice(0, 14)}…
                    </span>
                  </div>
                ) : (
                  <Text type="secondary">待首次激活绑定</Text>
                ),
            },
            {
              title: '到期时间',
              dataIndex: 'expiresAt',
              width: 172,
              render: (v: string | null) =>
                v ? (
                  <span className="tabular-nums" style={{ whiteSpace: 'nowrap' }}>
                    {fmtDateTime(v)}
                  </span>
                ) : (
                  <Tag>永久有效</Tag>
                ),
            },
            {
              title: '最近在线 / IP',
              width: 172,
              render: (_: unknown, r: LicenseItem) => (
                <div className="table-cell-stack tabular-nums">
                  <span style={{ whiteSpace: 'nowrap' }}>{fmtDateTime(r.lastSeenAt)}</span>
                  <span className="table-cell-sub mono">{r.lastIp || '-'}</span>
                </div>
              ),
            },
            { title: '备注', dataIndex: 'remark', width: 120, ellipsis: true, render: (v) => v || '-' },
            {
              title: '操作',
              width: 224,
              fixed: isWideScreen ? 'right' : undefined,
              render: (_: unknown, r: LicenseItem) => (
                <div className="table-actions">
                  <Tooltip title="查看校验与拦截日志">
                    <Button
                      size="small"
                      type="link"
                      icon={<HistoryOutlined />}
                      onClick={() => setEventsLic(r)}
                    >
                      流水
                    </Button>
                  </Tooltip>
                  {canManageLicenses && (
                    <Permission code="license:toggle">
                      <Button
                        size="small"
                        type="link"
                        icon={<EditOutlined />}
                        onClick={() => setEditingLic(r)}
                      >
                        编辑
                      </Button>
                      {r.status !== 'revoked' && (
                        <Popconfirm
                          title={
                            r.status === 'disabled'
                              ? '恢复启用该密钥？'
                              : '停用该密钥？（不会解除设备绑定）'
                          }
                          onConfirm={() => handleToggle(r, r.status === 'disabled')}
                        >
                          <Button
                            size="small"
                            type="link"
                            icon={
                              r.status === 'disabled' ? (
                                <PlayCircleOutlined />
                              ) : (
                                <PauseCircleOutlined />
                              )
                            }
                          >
                            {r.status === 'disabled' ? '启用' : '停用'}
                          </Button>
                        </Popconfirm>
                      )}
                    </Permission>
                  )}
                  {canManageLicenses && (
                    <Permission code="license:revoke">
                      {r.status !== 'revoked' && (
                        <Button
                          size="small"
                          type="link"
                          danger
                          icon={<StopOutlined />}
                          onClick={() => {
                            setRevokingLic(r);
                            setRevokeReason('');
                          }}
                        >
                          吊销
                        </Button>
                      )}
                    </Permission>
                  )}
                </div>
              ),
            },
          ]}
        />
      </Card>

      {/* 批量签发 */}
      <Modal
        title="批量签发桌面端授权密钥"
        open={createOpen}
        width={520}
        onCancel={() => setCreateOpen(false)}
        onOk={() => createForm.submit()}
        destroyOnHidden
      >
        <Form form={createForm} layout="vertical" onFinish={handleBatchCreate} style={{ marginTop: 8 }}>
          <Row gutter={16}>
            <Col xs={24} sm={12}>
              <Form.Item
                name="count"
                label={`签发数量（1 ~ ${issueBatchMax}）`}
                rules={[{ required: true, message: '请输入数量' }]}
              >
                <InputNumber min={1} max={issueBatchMax} style={{ width: '100%' }} />
              </Form.Item>
            </Col>
            <Col xs={24} sm={12}>
              <Form.Item name="label" label="客户/用途标签">
                <Input placeholder="例如：北京剧院客户" />
              </Form.Item>
            </Col>
          </Row>
          {canViewAll && (
            <Form.Item
              name="ownerUserId"
              label="归属账号"
              rules={[{ required: true, message: '请选择归属账号' }]}
              extra="使用该密钥激活桌面端后，同步的演出与采集记录将归属到所选账号。"
            >
              <Select
                showSearch
                optionFilterProp="label"
                placeholder="选择密钥归属账号"
                options={ownerSelectOptions}
              />
            </Form.Item>
          )}
          <Form.Item name="expiresAt" label="到期时间（留空表示永久有效）">
            <DatePicker showTime style={{ width: '100%' }} />
          </Form.Item>
          <Form.Item name="remark" label="备注">
            <Input.TextArea rows={3} placeholder="可选填写交付说明" />
          </Form.Item>
        </Form>
      </Modal>

      {/* 一次性明文导出 */}
      <Modal
        title={`已签发 ${createdPlainKeys.length} 把新密钥（明文仅展示一次）`}
        open={createdPlainKeys.length > 0}
        width={640}
        onCancel={() => setCreatedPlainKeys([])}
        footer={
          <Space size={8}>
            <Button icon={<CopyOutlined />} onClick={copyAllKeys}>
              一键复制全部
            </Button>
            <Button icon={<DownloadOutlined />} onClick={downloadKeysTxt}>
              导出 TXT
            </Button>
            <Button type="primary" onClick={() => setCreatedPlainKeys([])}>
              我已妥善保存
            </Button>
          </Space>
        }
      >
        <Alert
          type="warning"
          showIcon
          style={{ marginBottom: 14 }}
          title="服务端仅保存密钥哈希摘要，关闭此弹窗后无法再次查看明文！"
        />
        <pre className="code-block">
          {createdPlainKeys
            .map((k) => `${k.plaintextKey}   ${k.label ? `# ${k.label}` : ''}`)
            .join('\n')}
        </pre>
      </Modal>

      {/* 编辑元信息 */}
      <Modal
        title={`编辑密钥信息 · ${editingLic?.keyMask || ''}`}
        open={editingLic !== null}
        width={500}
        onCancel={() => setEditingLic(null)}
        onOk={() => editForm.submit()}
        destroyOnHidden
      >
        <Form form={editForm} layout="vertical" onFinish={handleSaveMeta} style={{ marginTop: 8 }}>
          {canViewAll && (
            <Form.Item
              name="ownerUserId"
              label="归属账号"
              rules={[{ required: true, message: '请选择归属账号' }]}
              extra="调整归属账号后，该密钥及关联采集/演出记录会平滑归属到新账号。"
            >
              <Select
                showSearch
                optionFilterProp="label"
                placeholder="选择密钥归属账号"
                options={ownerSelectOptions}
              />
            </Form.Item>
          )}
          <Form.Item name="label" label="标签">
            <Input />
          </Form.Item>
          <Form.Item name="expiresAt" label="到期时间（清空即永久有效）">
            <DatePicker showTime style={{ width: '100%' }} />
          </Form.Item>
          <Form.Item name="remark" label="备注">
            <Input.TextArea rows={3} />
          </Form.Item>
        </Form>
      </Modal>

      {/* 永久吊销 */}
      <Modal
        title={`永久吊销密钥 · ${revokingLic?.keyMask || ''}`}
        open={revokingLic !== null}
        width={480}
        onCancel={() => setRevokingLic(null)}
        onOk={handleConfirmRevoke}
        okText="确认永久吊销"
        okButtonProps={{ danger: true }}
      >
        <Alert
          type="error"
          showIcon
          style={{ marginBottom: 14 }}
          title="吊销后该密钥永久作废不可恢复，关联桌面端下次校验将立即锁定。"
        />
        <Input.TextArea
          rows={3}
          placeholder="请输入吊销原因（例如：客户换机重签 / 终止合作）"
          value={revokeReason}
          onChange={(e) => setRevokeReason(e.target.value)}
        />
      </Modal>

      {/* 校验事件抽屉 */}
      <Drawer
        rootClassName="admin-drawer"
        title={
          <div className="admin-drawer-title">
            <span className="admin-drawer-title-main">
              授权校验事件流水 · {eventsLic?.keyMask || ''}
            </span>
            {eventsLic?.label && (
              <span className="admin-drawer-title-sub">标签：{eventsLic.label}</span>
            )}
          </div>
        }
        size="min(700px, 96vw)"
        open={eventsLic !== null}
        onClose={() => setEventsLic(null)}
      >
        <div className="admin-drawer-panel--flush">
          <Table
            className="admin-table"
            rowKey="id"
            size="small"
            loading={eventsQuery.isLoading}
            dataSource={eventsQuery.data || []}
            pagination={{ pageSize: 20 }}
            locale={{
              emptyText: (
                <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无校验事件流水" />
              ),
            }}
            columns={[
              {
                title: '事件',
                dataIndex: 'eventType',
                width: 148,
                render: (v: string) => {
                  const m = LICENSE_EVENT_META[v] || { color: 'default', label: v };
                  return <Tag color={m.color}>{m.label}</Tag>;
                },
              },
              {
                title: '设备 / IP',
                width: 162,
                render: (_: unknown, r) => (
                  <div className="table-cell-stack">
                    <span>{r.deviceName || '-'}</span>
                    <span className="table-cell-sub mono">{r.ip || '-'}</span>
                  </div>
                ),
              },
              { title: '详情', dataIndex: 'message' },
              {
                title: '时间',
                dataIndex: 'createdAt',
                width: 158,
                render: (v: string) => <span className="tabular-nums">{fmtDateTime(v)}</span>,
              },
            ]}
          />
        </div>
      </Drawer>
    </div>
  );
}
