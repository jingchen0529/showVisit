import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Alert, App, Button, Drawer, Popconfirm, Space, Table, Tag, Typography } from 'antd';
import { HistoryOutlined } from '@ant-design/icons';
import { apiRequest } from '@/api/client';
import { Permission } from '@/components/Permission';
import type { ShowPrice } from '@/api/shows';

type Stats = Record<string, number>;
type Job = {
  id: string;
  customer: string;
  owner_user_id?: number | null;
  owner_admin?: { username?: string | null; real_name?: string | null } | null;
  license_id: number | null;
  counts: Stats;
  batches: number;
  status: string;
  summary: Stats;
  updated_at: string;
  origin: string;
};
type Issue = {
  id: string;
  title: string;
  start_time?: string;
  cloud_price?: ShowPrice;
  incoming_price: ShowPrice;
  decision: 'pending' | 'accept' | 'keep';
};
type Batch = {
  number: number;
  summary: Stats;
  issues: Issue[];
  failures: Array<{ table: string; row: string; reason: string }>;
  rollback?: Stats;
};
type Page<T> = { items: T[]; total: number };

const statuses: Record<string, [string, string]> = {
  completed: ['已完成', 'green'],
  uploading: ['待续传', 'processing'],
  review: ['待审核', 'orange'],
  partial: ['部分失败', 'red'],
  partial_rollback: ['部分回滚', 'orange'],
  rolled_back: ['已回滚', 'default'],
};
const sources: Record<string, string> = {
  desktop: '桌面端', admin: '后台导入', cli: '命令行', legacy: '旧客户端',
};
const invalid = (s: Stats) => s.shows_invalid + s.raw_invalid + s.runs_invalid;
const received = (s: Stats) => s.shows_received + s.raw_received + s.runs_received;
const price = (p?: ShowPrice) => {
  const values = [...new Set([p?.min_price, p?.max_price].filter((v) => v != null))];
  return values.length ? '¥' + values.join(' – ') : p?.raw || '暂无报价';
};

export function MigrationManager({ refresh, retry, ownerUserId, size = 'middle' }: {
  refresh: () => void;
  retry: (license: number | null) => void;
  ownerUserId?: number;
  size?: 'small' | 'middle' | 'large';
}) {
  const [open, setOpen] = useState(false);
  const [jobId, setJobId] = useState('');
  const [page, setPage] = useState(1);
  const [batchPage, setBatchPage] = useState(1);
  const [saving, setSaving] = useState(false);
  const { message } = App.useApp();
  const cache = useQueryClient();
  const list = useQuery({
    queryKey: ['migrations', 'list', page, ownerUserId],
    queryFn: () =>
      apiRequest<Page<Job>>({
        url: '/migrations',
        params: { page, ...(ownerUserId != null ? { owner_user_id: ownerUserId } : {}) },
      }),
    enabled: open, refetchInterval: open ? 10000 : false,
  });
  const detail = useQuery({
    queryKey: ['migrations', jobId, batchPage],
    queryFn: () => apiRequest<Page<Batch>>({
      url: '/migrations/' + jobId, params: { page: batchPage },
    }),
    enabled: !!jobId,
  });

  async function act(batch: Batch, decision: 'keep' | 'accept' | 'rollback', index?: number) {
    const rollback = decision === 'rollback';
    setSaving(true);
    try {
      const data = await apiRequest<Stats>({
        method: 'POST',
        url: '/migrations/' + jobId + '/batches/' + batch.number + (rollback ? '/rollback' : '/review'),
        data: rollback ? { confirm: true } : { index, decision },
      });
      if (rollback) {
        message.info('已恢复 ' + data.restored + ' 项，保留后续改动 ' + data.skipped + ' 项');
      } else {
        message.success(decision === 'accept' ? '已采用人工修订' : '已保留云端价格');
      }
      refresh();
    } catch (err) {
      message.error(err instanceof Error ? err.message : '操作失败，请刷新后重试');
    } finally {
      await cache.invalidateQueries({ queryKey: ['migrations'] });
      setSaving(false);
    }
  }

  return (
    <>
      <Button size={size} icon={<HistoryOutlined />} onClick={() => setOpen(true)}>
        数据迁移管理
      </Button>
      <Drawer
        rootClassName="admin-drawer"
        title={
          <div className="admin-drawer-title">
            <span className="admin-drawer-title-main">数据迁移管理</span>
            <span className="admin-drawer-title-sub">
              查看桌面端与历史 SQLite 的导入进度、价格冲突审核与批次回滚
            </span>
          </div>
        }
        open={open}
        size="min(1160px, 98vw)"
        onClose={() => setOpen(false)}
        extra={
          <Button loading={list.isFetching} onClick={() => list.refetch()}>
            刷新
          </Button>
        }
      >
        <div className="admin-drawer-stack">
          <Alert
            type="info"
            showIcon
            title="演出、人工修订与采集记录按归属账号独立保存"
            description="进度按旧库原始行数核对，一条演出可以拆成多场。中断后请在原电脑继续上传。无效记录需修正原库再补传。"
          />
          {list.error && <Alert type="error" showIcon title={list.error.message} />}
          <div className="admin-drawer-panel--flush">
            <Table<Job>
              className="admin-table"
              size="small"
              rowKey="id"
              dataSource={list.data?.items}
              loading={list.isLoading}
              scroll={{ x: 1030 }}
              pagination={{
                current: page,
                total: list.data?.total,
                pageSize: 20,
                onChange: setPage,
                showSizeChanger: false,
              }}
              columns={[
                {
                  title: '账号 / 来源',
                  render: (_, j) => {
                    const ownerLabel = j.owner_admin?.username
                      ? j.owner_admin.real_name
                        ? `${j.owner_admin.username}（${j.owner_admin.real_name}）`
                        : j.owner_admin.username
                      : '';
                    return (
                      <div className="table-cell-stack">
                        <div className="table-cell-primary">
                          {ownerLabel ||
                            j.customer ||
                            (j.license_id ? `授权 #${j.license_id}` : '独立离线库')}
                        </div>
                        <div className="table-cell-sub">
                          {sources[j.origin]} · {j.id.slice(0, 8)}
                          {j.customer && ownerLabel ? ` · ${j.customer}` : ''}
                        </div>
                      </div>
                    );
                  },
                },
                {
                  title: '最近更新',
                  render: (_, j) => (
                    <span className="tabular-nums">
                      {new Date(`${j.updated_at}Z`).toLocaleString()}
                    </span>
                  ),
                },
                {
                  title: '接收 / 总行数',
                  render: (_, j) => (
                    <span className="tabular-nums">
                      {received(j.summary)} /{' '}
                      {j.counts.shows + j.counts.raw_items + j.counts.crawl_runs}
                    </span>
                  ),
                },
                {
                  title: '新增 / 更新场次',
                  render: (_, j) => (
                    <span className="tabular-nums">
                      {j.summary.shows_inserted} / {j.summary.shows_updated}
                    </span>
                  ),
                },
                {
                  title: '待审',
                  render: (_, j) => <span className="tabular-nums">{j.summary.conflicts}</span>,
                },
                {
                  title: '失败',
                  render: (_, j) => <span className="tabular-nums">{invalid(j.summary)}</span>,
                },
                {
                  title: '状态',
                  render: (_, j) => (
                    <Tag color={statuses[j.status]?.[1]}>{statuses[j.status]?.[0]}</Tag>
                  ),
                },
                {
                  title: '操作',
                  render: (_, j) => (
                    <Space size={6}>
                      <Button
                        size="small"
                        onClick={() => {
                          setBatchPage(1);
                          setJobId(j.id);
                        }}
                      >
                        批次明细
                      </Button>
                      {j.status === 'partial' && (
                        <Button
                          size="small"
                          onClick={() => {
                            setOpen(false);
                            retry(j.license_id);
                          }}
                        >
                          补传修正库
                        </Button>
                      )}
                    </Space>
                  ),
                },
              ]}
            />
          </div>
        </div>

        <Drawer
          rootClassName="admin-drawer"
          title={`批次明细 · ${jobId.slice(0, 8)}`}
          open={!!jobId}
          size="min(920px, 96vw)"
          onClose={() => setJobId('')}
          extra={<Button onClick={() => detail.refetch()}>刷新</Button>}
        >
          <div className="admin-drawer-stack">
            {detail.error && <Alert type="error" showIcon title={detail.error.message} />}
            <div className="admin-drawer-panel--flush">
              <Table<Batch>
                className="admin-table"
                size="small"
                rowKey="number"
                loading={detail.isLoading}
                dataSource={detail.data?.items}
                pagination={{
                  current: batchPage,
                  total: detail.data?.total,
                  pageSize: 10,
                  onChange: setBatchPage,
                  showSizeChanger: false,
                }}
                expandable={{
                  rowExpandable: (b) => b.issues.length > 0 || invalid(b.summary) > 0,
                  expandedRowRender: (b) => (
                    <div style={{ display: 'flex', flexDirection: 'column', gap: 10, padding: '6px 0' }}>
                      {invalid(b.summary) > 0 && (
                        <Alert
                          type="warning"
                          showIcon
                          title={`无效记录：演出 ${b.summary.shows_invalid}，详情 ${b.summary.raw_invalid}，采集记录 ${b.summary.runs_invalid}。请修正原文件后补传。`}
                        />
                      )}
                      {b.failures.map((f, i) => (
                        <Typography.Text key={i} copyable className="mono" style={{ fontSize: 12 }}>
                          {f.table} · {f.row || '旧版未提供编号'} · {f.reason}
                        </Typography.Text>
                      ))}
                      {b.issues.map((issue, i) => (
                        <div key={i} className="admin-migration-issue">
                          <div>
                            <strong>{issue.title}</strong>{' '}
                            <Typography.Text type="secondary" className="tabular-nums">
                              {issue.start_time?.replace('T', ' ')}
                            </Typography.Text>
                          </div>
                          <Space wrap size={8}>
                            <span className="tabular-nums">
                              云端 {price(issue.cloud_price)} · 人工修订{' '}
                              {price(issue.incoming_price)}
                            </span>
                            {b.rollback ? (
                              <Tag>已处理回滚</Tag>
                            ) : issue.decision === 'pending' ? (
                              <>
                                <Button
                                  size="small"
                                  disabled={saving}
                                  onClick={() => act(b, 'keep', i)}
                                >
                                  保留云端
                                </Button>
                                <Popconfirm
                                  title="将人工价格应用到共享演出？"
                                  onConfirm={() => act(b, 'accept', i)}
                                >
                                  <Button type="primary" disabled={saving} size="small">
                                    采用修订
                                  </Button>
                                </Popconfirm>
                              </>
                            ) : (
                              <Tag>
                                {issue.decision === 'keep' ? '已保留云端' : '已采用修订'}
                              </Tag>
                            )}
                          </Space>
                        </div>
                      ))}
                    </div>
                  ),
                }}
                columns={[
                  {
                    title: '批次',
                    dataIndex: 'number',
                    render: (v: number) => <span className="tabular-nums">#{v}</span>,
                  },
                  {
                    title: '演出 / 详情 / 采集',
                    render: (_, b) => (
                      <span className="tabular-nums">
                        {[
                          b.summary.shows_received,
                          b.summary.raw_received,
                          b.summary.runs_received,
                        ].join(' / ')}
                      </span>
                    ),
                  },
                  {
                    title: '未变 / 保护',
                    render: (_, b) => (
                      <span className="tabular-nums">
                        {b.summary.shows_unchanged} / {b.summary.shows_protected}
                      </span>
                    ),
                  },
                  {
                    title: '待审 / 失败',
                    render: (_, b) => (
                      <span className="tabular-nums">
                        {b.rollback
                          ? 0
                          : b.issues.filter((i) => i.decision === 'pending').length}{' '}
                        / {invalid(b.summary)}
                      </span>
                    ),
                  },
                  {
                    title: '操作',
                    render: (_, b) =>
                      b.rollback ? (
                        `已恢复 ${b.rollback.restored}，跳过 ${b.rollback.skipped}`
                      ) : (
                        <Permission code="ticket:show:delete">
                          <Popconfirm
                            title={`确认回滚第 ${b.number} 批？`}
                            description="会撤销该批新增和修改，并停止本任务续传。后续修改的记录将保留。"
                            onConfirm={() => act(b, 'rollback')}
                          >
                            <Button danger size="small" disabled={saving}>
                              回滚此批
                            </Button>
                          </Popconfirm>
                        </Permission>
                      ),
                  },
                ]}
              />
            </div>
          </div>
        </Drawer>
      </Drawer>
    </>
  );
}
