import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import {
  Button,
  Card,
  Descriptions,
  Empty,
  Input,
  Modal,
  Select,
  Space,
  Table,
  Tag,
  Typography,
} from 'antd';
import { EyeOutlined, ReloadOutlined, SearchOutlined, UndoOutlined } from '@ant-design/icons';
import { systemApi, type AuditLogItem } from '@/api/system';
import {
  AUDIT_ACTION_LABELS,
  AUDIT_TARGET_LABELS,
  fmtDateTime,
  formatAuditDetail,
} from '@/utils/labels';

const { Text } = Typography;

export function AuditLogsPage() {
  const [usernameInput, setUsernameInput] = useState('');
  const [username, setUsername] = useState('');
  const [action, setAction] = useState<string | undefined>();
  const [targetType, setTargetType] = useState<string | undefined>();
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [viewingLog, setViewingLog] = useState<AuditLogItem | null>(null);

  const logsQuery = useQuery({
    queryKey: ['system-audit-logs', username, action, targetType, page, pageSize],
    queryFn: () =>
      systemApi.listAuditLogs({
        username: username || undefined,
        action,
        targetType,
        page,
        pageSize,
      }),
  });

  const activeFilterCount = (username ? 1 : 0) + (action ? 1 : 0) + (targetType ? 1 : 0);

  const handleReset = () => {
    setUsernameInput('');
    setUsername('');
    setAction(undefined);
    setTargetType(undefined);
    setPage(1);
  };

  const totalCount = logsQuery.data?.total ?? 0;

  return (
    <div className="admin-page">
      <div className="admin-page-head">
        <div className="admin-page-head-main">
          <div className="admin-page-title-row">
            <h1 className="admin-page-title">审计日志</h1>
            <span className="admin-page-count-pill tabular-nums">
              共 {totalCount.toLocaleString()} 条
            </span>
          </div>
          <p className="admin-page-subtitle">
            全站账号管理、密钥签发吊销、版本发布与数据变更操作留痕
          </p>
        </div>

        <div className="admin-page-head-actions">
          <Button
            icon={<ReloadOutlined />}
            loading={logsQuery.isFetching}
            onClick={() => void logsQuery.refetch()}
          >
            刷新
          </Button>
        </div>
      </div>

      <Card className="page-card admin-table-card">
        <div className="admin-toolbar-strip">
          <div className="admin-toolbar-filters">
            <Space.Compact style={{ width: 240, maxWidth: '100%' }}>
              <Input
                allowClear
                prefix={<SearchOutlined className="admin-search-icon" />}
                placeholder="操作人用户名"
                value={usernameInput}
                onChange={(e) => {
                  const v = e.target.value;
                  setUsernameInput(v);
                  if (!v) {
                    setUsername('');
                    setPage(1);
                  }
                }}
                onPressEnter={() => {
                  setUsername(usernameInput.trim());
                  setPage(1);
                }}
              />
              <Button
                onClick={() => {
                  setUsername(usernameInput.trim());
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
              placeholder="全部操作动作"
              style={{ width: 204 }}
              value={action}
              onChange={(v) => {
                setAction(v);
                setPage(1);
              }}
              options={Object.entries(AUDIT_ACTION_LABELS).map(([value, m]) => ({
                value,
                label: m.label,
              }))}
            />

            <Select
              allowClear
              placeholder="全部目标类型"
              style={{ width: 156 }}
              value={targetType}
              onChange={(v) => {
                setTargetType(v);
                setPage(1);
              }}
              options={Object.entries(AUDIT_TARGET_LABELS).map(([value, label]) => ({
                value,
                label,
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
          loading={logsQuery.isLoading}
          dataSource={logsQuery.data?.items || []}
          scroll={{ x: 1000 }}
          locale={{
            emptyText: (
              <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无符合条件的审计日志" />
            ),
          }}
          pagination={{
            current: page,
            pageSize,
            total: totalCount,
            showSizeChanger: true,
            showTotal: (t) => `共 ${t} 条审计记录`,
            onChange: (p, ps) => {
              setPage(p);
              setPageSize(ps);
            },
          }}
          columns={[
            {
              title: '时间',
              dataIndex: 'createdAt',
              width: 178,
              render: (v: string) => (
                <span className="tabular-nums" style={{ whiteSpace: 'nowrap' }}>
                  {fmtDateTime(v)}
                </span>
              ),
            },
            {
              title: '操作人',
              dataIndex: 'username',
              width: 126,
              render: (v: string) => <Text strong>{v || 'CI / 系统'}</Text>,
            },
            {
              title: '操作动作',
              dataIndex: 'action',
              width: 174,
              render: (v: string) => {
                const meta = AUDIT_ACTION_LABELS[v] || { color: 'default', label: v };
                return <Tag color={meta.color}>{meta.label}</Tag>;
              },
            },
            {
              title: '目标对象',
              width: 174,
              render: (_: unknown, r: AuditLogItem) => (
                <div className="admin-tag-list">
                  <Tag>{AUDIT_TARGET_LABELS[r.targetType] || r.targetType || '-'}</Tag>
                  {r.targetId && (
                    <Text type="secondary" className="mono" style={{ fontSize: 12 }}>
                      #{r.targetId}
                    </Text>
                  )}
                </div>
              ),
            },
            {
              title: '变更摘要',
              dataIndex: 'detail',
              ellipsis: true,
              render: (d: Record<string, unknown>) => formatAuditDetail(d),
            },
            {
              title: '来源 IP',
              dataIndex: 'ip',
              width: 136,
              render: (v) => <span className="mono">{v || '-'}</span>,
            },
            {
              title: '详情',
              width: 82,
              render: (_: unknown, r: AuditLogItem) => (
                <div className="table-actions">
                  <Button
                    size="small"
                    type="link"
                    icon={<EyeOutlined />}
                    onClick={() => setViewingLog(r)}
                  >
                    查看
                  </Button>
                </div>
              ),
            },
          ]}
        />
      </Card>

      <Modal
        title={`审计日志详情 #${viewingLog?.id || ''}`}
        open={viewingLog !== null}
        width={640}
        footer={
          <Button type="primary" onClick={() => setViewingLog(null)}>
            关闭
          </Button>
        }
        onCancel={() => setViewingLog(null)}
      >
        {viewingLog && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 14, marginTop: 8 }}>
            <Descriptions bordered size="small" column={{ xs: 1, sm: 2 }}>
              <Descriptions.Item label="操作时间">
                <span className="tabular-nums">{fmtDateTime(viewingLog.createdAt)}</span>
              </Descriptions.Item>
              <Descriptions.Item label="操作人">
                {viewingLog.username || 'CI / 系统'}
              </Descriptions.Item>
              <Descriptions.Item label="操作动作">
                <Tag
                  color={AUDIT_ACTION_LABELS[viewingLog.action]?.color || 'default'}
                  style={{ marginInlineEnd: 0 }}
                >
                  {AUDIT_ACTION_LABELS[viewingLog.action]?.label || viewingLog.action}
                </Tag>
              </Descriptions.Item>
              <Descriptions.Item label="来源 IP">
                <span className="mono">{viewingLog.ip || '-'}</span>
              </Descriptions.Item>
            </Descriptions>
            <pre className="code-block">{JSON.stringify(viewingLog, null, 2)}</pre>
          </div>
        )}
      </Modal>
    </div>
  );
}
