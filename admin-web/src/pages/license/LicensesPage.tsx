import { useEffect, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Alert,
  App,
  Button,
  Card,
  DatePicker,
  Drawer,
  Form,
  Input,
  InputNumber,
  Modal,
  Popconfirm,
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
  StopOutlined,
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
    queryClient.invalidateQueries({ queryKey: ['admin-licenses'] });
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

  return (
    <Space orientation="vertical" size={16} style={{ width: '100%' }}>
      <Alert
        type="info"
        showIcon
        icon={<LockOutlined />}
        title="一机一密永久绑定策略"
        description={
          canViewAll
            ? '每把授权密钥在首次激活时与桌面设备硬件指纹永久锁定（不可解绑）。管理员可查看全部账号密钥并指定归属账号；桌面端采集的演出与记录均独立归属到密钥所属账号。'
            : '每把授权密钥在首次激活时与桌面设备硬件指纹永久锁定（不可解绑）。当前仅展示您账号名下的授权密钥，签发、停用、吊销和编辑由超级管理员处理。'
        }
      />

      {listQuery.data?.quota && (
        <Alert
          type={listQuery.data.quota.remaining > 0 ? 'info' : 'warning'}
          showIcon
          title={`当前账号授权配额 ${listQuery.data.quota.used} / ${listQuery.data.quota.limit}，剩余 ${listQuery.data.quota.remaining} 把`}
        />
      )}

      <Card className="page-card">
        <div className="page-toolbar">
          <div className="toolbar-group">
            <Input.Search
              allowClear
              placeholder={canViewAll ? '搜索掩码 / 标签 / 账号 / 设备 / IP' : '搜索掩码 / 标签 / 设备名 / 指纹 / IP'}
              style={{ width: 280 }}
              onSearch={(v) => {
                setKeyword(v.trim());
                setPage(1);
              }}
            />
            {canViewAll && (
              <Select
                allowClear
                showSearch
                optionFilterProp="label"
                placeholder="全部归属账号"
                style={{ width: 180 }}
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
              placeholder="密钥状态"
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
            <Button icon={<ReloadOutlined />} loading={listQuery.isFetching} onClick={refresh}>
              刷新
            </Button>
          </div>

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

        <Table
          rowKey="id"
          loading={listQuery.isLoading}
          dataSource={listQuery.data?.items || []}
          scroll={{ x: 1160 }}
          pagination={{
            current: page,
            pageSize,
            total: listQuery.data?.total || 0,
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
              width: 190,
              render: (_: unknown, r: LicenseItem) => (
                <div>
                  <Text strong className="mono">
                    {r.keyMask}
                  </Text>
                  <div style={{ fontSize: 12, color: 'var(--daxi-text-muted)' }}>
                    {r.label || '未设标签'}
                  </div>
                </div>
              ),
            },
            ...(canViewAll
              ? [
                  {
                    title: '归属账号',
                    width: 150,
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
              width: 102,
              render: (v: string) => {
                const m = LICENSE_STATUS_META[v] || { color: 'default', label: v };
                return <Tag color={m.color}>{m.label}</Tag>;
              },
            },
            {
              title: '永久绑定设备（不可解绑）',
              width: 214,
              render: (_: unknown, r: LicenseItem) =>
                r.boundDeviceFingerprint ? (
                  <div>
                    <div>
                      {r.boundDeviceName || '未命名设备'}{' '}
                      {r.boundAppVersion && (
                        <Tag color="geekblue" style={{ fontSize: 11 }}>
                          v{r.boundAppVersion}
                        </Tag>
                      )}
                    </div>
                    <Text type="secondary" style={{ fontSize: 11.5 }} className="mono">
                      {r.boundDeviceOs || '-'} · {r.boundDeviceFingerprint.slice(0, 14)}…
                    </Text>
                  </div>
                ) : (
                  <Text type="secondary">待首次激活绑定</Text>
                ),
            },
            {
              title: '到期时间',
              dataIndex: 'expiresAt',
              width: 160,
              render: (v: string | null) =>
                v ? <span className="tabular-nums">{fmtDateTime(v)}</span> : <Tag>永久有效</Tag>,
            },
            {
              title: '最近在线 / IP',
              width: 150,
              render: (_: unknown, r: LicenseItem) => (
                <div style={{ fontSize: 12 }} className="tabular-nums">
                  <div>{fmtDateTime(r.lastSeenAt)}</div>
                  <div style={{ color: 'var(--daxi-text-muted)' }}>{r.lastIp || '-'}</div>
                </div>
              ),
            },
            { title: '备注', dataIndex: 'remark', ellipsis: true, render: (v) => v || '-' },
            {
              title: '操作',
              width: 240,
              render: (_: unknown, r: LicenseItem) => (
                <Space size={2}>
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
                </Space>
              ),
            },
          ]}
        />
      </Card>

      {/* 批量签发 */}
      <Modal
        title="批量签发桌面端授权密钥"
        open={createOpen}
        onCancel={() => setCreateOpen(false)}
        onOk={() => createForm.submit()}
        destroyOnHidden
      >
        <Form form={createForm} layout="vertical" onFinish={handleBatchCreate}>
          <Form.Item
            name="count"
            label={`签发数量（1 ~ ${issueBatchMax}）`}
            rules={[{ required: true, message: '请输入数量' }]}
          >
            <InputNumber min={1} max={issueBatchMax} style={{ width: '100%' }} />
          </Form.Item>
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
          <Form.Item name="label" label="客户/用途标签">
            <Input placeholder="例如：北京剧院客户" />
          </Form.Item>
          <Form.Item name="expiresAt" label="到期时间（留空表示永久有效）">
            <DatePicker showTime style={{ width: '100%' }} />
          </Form.Item>
          <Form.Item name="remark" label="备注">
            <Input.TextArea rows={3} />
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
          <Space>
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
        onCancel={() => setEditingLic(null)}
        onOk={() => editForm.submit()}
        destroyOnHidden
      >
        <Form form={editForm} layout="vertical" onFinish={handleSaveMeta}>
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
        title={`授权校验事件流水 · ${eventsLic?.keyMask || ''}`}
        size={680}
        open={eventsLic !== null}
        onClose={() => setEventsLic(null)}
      >
        <Table
          rowKey="id"
          size="small"
          loading={eventsQuery.isLoading}
          dataSource={eventsQuery.data || []}
          pagination={{ pageSize: 20 }}
          columns={[
            {
              title: '事件',
              dataIndex: 'eventType',
              width: 150,
              render: (v: string) => {
                const m = LICENSE_EVENT_META[v] || { color: 'default', label: v };
                return <Tag color={m.color}>{m.label}</Tag>;
              },
            },
            { title: '设备 / IP', width: 150, render: (_: unknown, r) => `${r.deviceName || '-'} / ${r.ip || '-'}` },
            { title: '详情', dataIndex: 'message' },
            {
              title: '时间',
              dataIndex: 'createdAt',
              width: 155,
              render: (v: string) => <span className="tabular-nums">{fmtDateTime(v)}</span>,
            },
          ]}
        />
      </Drawer>
    </Space>
  );
}
