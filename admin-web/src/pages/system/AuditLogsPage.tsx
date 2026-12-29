import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Button, Card, Input, Modal, Select, Space, Table, Tag, Typography } from 'antd';
import { EyeOutlined, ReloadOutlined } from '@ant-design/icons';
import { systemApi, type AuditLogItem } from '@/api/system';
import {
  AUDIT_ACTION_LABELS,
  AUDIT_TARGET_LABELS,
  fmtDateTime,
  formatAuditDetail,
} from '@/utils/labels';

const { Text } = Typography;

export function AuditLogsPage() {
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

  return (
    <Card className="page-card">
      <div className="filter-toolbar">
        <Input.Search
          allowClear
          placeholder="操作人用户名"
          style={{ width: 190 }}
          onSearch={(v) => {
            setUsername(v.trim());
            setPage(1);
          }}
        />
        <Select
          allowClear
          showSearch
          placeholder="操作动作"
          style={{ width: 200 }}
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
          placeholder="目标类型"
          style={{ width: 150 }}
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
        <Button
          icon={<ReloadOutlined />}
          loading={logsQuery.isFetching}
          onClick={() => logsQuery.refetch()}
        >
          刷新
        </Button>
      </div>

      <Table
        rowKey="id"
        size="middle"
        loading={logsQuery.isLoading}
        dataSource={logsQuery.data?.items || []}
        scroll={{ x: 1000 }}
        pagination={{
          current: page,
          pageSize,
          total: logsQuery.data?.total || 0,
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
            width: 165,
            render: (v: string) => <span className="tabular-nums">{fmtDateTime(v)}</span>,
          },
          {
            title: '操作人',
            dataIndex: 'username',
            width: 120,
            render: (v: string) => <Text strong>{v || 'CI / 系统'}</Text>,
          },
          {
            title: '操作动作',
            dataIndex: 'action',
            width: 170,
            render: (v: string) => {
              const meta = AUDIT_ACTION_LABELS[v] || { color: 'default', label: v };
              return <Tag color={meta.color}>{meta.label}</Tag>;
            },
          },
          {
            title: '目标对象',
            width: 170,
            render: (_: unknown, r: AuditLogItem) => (
              <Space size={4}>
                <Tag>{AUDIT_TARGET_LABELS[r.targetType] || r.targetType || '-'}</Tag>
                {r.targetId && (
                  <Text type="secondary" className="mono" style={{ fontSize: 12 }}>
                    #{r.targetId}
                  </Text>
                )}
              </Space>
            ),
          },
          {
            title: '变更摘要',
            dataIndex: 'detail',
            ellipsis: true,
            render: (d: Record<string, unknown>) => formatAuditDetail(d),
          },
          { title: '来源 IP', dataIndex: 'ip', width: 130, render: (v) => v || '-' },
          {
            title: '详情',
            width: 75,
            fixed: 'right',
            render: (_: unknown, r: AuditLogItem) => (
              <Button
                size="small"
                type="link"
                icon={<EyeOutlined />}
                onClick={() => setViewingLog(r)}
              />
            ),
          },
        ]}
      />

      <Modal
        title={`审计日志详情 #${viewingLog?.id || ''}`}
        open={viewingLog !== null}
        footer={
          <Button type="primary" onClick={() => setViewingLog(null)}>
            关闭
          </Button>
        }
        onCancel={() => setViewingLog(null)}
      >
        {viewingLog && (
          <pre className="code-block">{JSON.stringify(viewingLog, null, 2)}</pre>
        )}
      </Modal>
    </Card>
  );
}
