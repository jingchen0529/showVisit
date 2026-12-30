import { useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { Button, Card, Col, Empty, Row, Select, Skeleton, Table, Tag, Typography } from 'antd';
import {
  DatabaseOutlined,
  EnvironmentOutlined,
  KeyOutlined,
  ReloadOutlined,
  RocketOutlined,
  WarningOutlined,
} from '@ant-design/icons';
import type { EChartsOption } from 'echarts';
import { dashboardApi } from '@/api/dashboard';
import { systemApi } from '@/api/system';
import { EChartBox } from '@/components/EChartBox';
import { useAuthStore } from '@/stores/authStore';
import {
  LICENSE_EVENT_META,
  SOURCE_LABELS,
  fmtDateTime,
  formatBytes,
} from '@/utils/labels';

const { Text } = Typography;

export function DashboardPage() {
  const navigate = useNavigate();
  const currentUser = useAuthStore((s) => s.user);
  const canViewAll = Boolean(currentUser?.canViewAllData ?? currentUser?.isSuperuser);
  const [ownerUserId, setOwnerUserId] = useState<number | undefined>();

  const userOptionsQuery = useQuery({
    queryKey: ['system-user-options'],
    queryFn: systemApi.listUserOptions,
    enabled: canViewAll,
  });

  const { data, isLoading, isFetching, refetch } = useQuery({
    queryKey: ['dashboard-overview', canViewAll ? ownerUserId : 'self'],
    queryFn: () => dashboardApi.getOverview(canViewAll ? ownerUserId : undefined),
  });

  const sourceChartOption = useMemo<EChartsOption>(() => {
    const rows = (data?.shows.bySource || []).slice(0, 12);
    return {
      tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
      grid: { left: 16, right: 20, top: 18, bottom: 16, containLabel: true },
      xAxis: {
        type: 'category',
        data: rows.map((r) => SOURCE_LABELS[r.source] || r.source),
        axisLabel: { rotate: rows.length > 6 ? 24 : 0, fontSize: 11.5 },
      },
      yAxis: { type: 'value', minInterval: 1 },
      series: [
        {
          name: '演出场次',
          type: 'bar',
          barMaxWidth: 34,
          itemStyle: { borderRadius: [5, 5, 0, 0], color: '#2563eb' },
          data: rows.map((r) => r.count),
        },
      ],
    };
  }, [data]);

  const versionChartOption = useMemo<EChartsOption>(() => {
    const rows = data?.releases?.byVersion || [];
    return {
      tooltip: { trigger: 'item', formatter: '{b}: {c} 台 ({d}%)' },
      legend: { bottom: 0, textStyle: { fontSize: 12 } },
      series: [
        {
          name: '客户端版本',
          type: 'pie',
          radius: ['42%', '70%'],
          center: ['50%', '44%'],
          itemStyle: { borderRadius: 6, borderWidth: 2 },
          label: { show: true, formatter: '{b}\n{c} 台', fontSize: 11.5 },
          data: rows.map((r) => ({ name: r.version, value: r.count })),
        },
      ],
    };
  }, [data]);

  if (isLoading || !data) {
    return (
      <div className="admin-page">
        <Card className="page-card">
          <Skeleton active paragraph={{ rows: 8 }} />
        </Card>
      </div>
    );
  }

  return (
    <div className="admin-page">
      <div className="admin-page-head">
        <div className="admin-page-head-main">
          <div className="admin-page-title-row">
            <h1 className="admin-page-title">平台运行总览</h1>
          </div>
          <p className="admin-page-subtitle">
            {canViewAll
              ? '实时汇总云端演出数据、客户端版本分发与桌面端一机一密授权状态（支持按账号筛选）'
              : '实时汇总当前账号名下的演出数据、授权密钥与设备校验状态'}
          </p>
        </div>

        <div className="admin-page-head-actions">
          {canViewAll && (
            <Select
              allowClear
              showSearch
              optionFilterProp="label"
              placeholder="全部账号（全局汇总）"
              style={{ width: 220 }}
              value={ownerUserId}
              onChange={(v) => setOwnerUserId(v)}
              options={(userOptionsQuery.data || []).map((u) => ({
                value: u.id,
                label: u.realName ? `${u.username}（${u.realName}）` : u.username,
              }))}
            />
          )}
          <Button icon={<ReloadOutlined />} loading={isFetching} onClick={() => refetch()}>
            刷新数据
          </Button>
        </div>
      </div>

      <div className="admin-kpi-grid">
        <div
          className="admin-kpi-card is-clickable"
          role="button"
          tabIndex={0}
          onClick={() => navigate('/ticket/shows')}
          onKeyDown={(e) => {
            if (e.key === 'Enter' || e.key === ' ') navigate('/ticket/shows');
          }}
        >
          <div className="admin-kpi-top">
            <span className="admin-kpi-label">云端演出总量</span>
            <span className="admin-kpi-icon admin-kpi-icon--blue">
              <DatabaseOutlined />
            </span>
          </div>
          <div className="admin-kpi-value">{data.shows.total.toLocaleString()}</div>
          <div className="admin-kpi-meta">
            <span className="admin-kpi-chip admin-kpi-chip--accent tabular-nums">
              今日新增 {data.shows.todayNew}
            </span>
            <span
              className={`admin-kpi-chip tabular-nums ${
                data.shows.pendingDetail > 0 ? 'admin-kpi-chip--warn' : 'admin-kpi-chip--success'
              }`}
            >
              待补详情 {data.shows.pendingDetail}
            </span>
          </div>
        </div>

        <div
          className="admin-kpi-card is-clickable"
          role="button"
          tabIndex={0}
          onClick={() => navigate('/release/list')}
          onKeyDown={(e) => {
            if (e.key === 'Enter' || e.key === ' ') navigate('/release/list');
          }}
        >
          <div className="admin-kpi-top">
            <span className="admin-kpi-label">当前线上版本</span>
            <span className="admin-kpi-icon admin-kpi-icon--green">
              <RocketOutlined />
            </span>
          </div>
          <div className="admin-kpi-value mono">{data.releases.publishedTag || '未发布'}</div>
          <div className="admin-kpi-meta">
            <span className="admin-kpi-chip admin-kpi-chip--success tabular-nums">
              下载 {data.releases.totalDownloads}
            </span>
            <span className="admin-kpi-chip tabular-nums">
              {formatBytes(data.releases.totalDiskBytes)}
            </span>
            {data.releases.outdatedDevices > 0 && (
              <span className="admin-kpi-chip admin-kpi-chip--danger tabular-nums">
                <WarningOutlined /> 旧版 {data.releases.outdatedDevices}
              </span>
            )}
          </div>
        </div>

        <div
          className="admin-kpi-card is-clickable"
          role="button"
          tabIndex={0}
          onClick={() => navigate('/license/list')}
          onKeyDown={(e) => {
            if (e.key === 'Enter' || e.key === ' ') navigate('/license/list');
          }}
        >
          <div className="admin-kpi-top">
            <span className="admin-kpi-label">桌面端授权密钥</span>
            <span className="admin-kpi-icon admin-kpi-icon--purple">
              <KeyOutlined />
            </span>
          </div>
          <div className="admin-kpi-value">{data.licenses.total.toLocaleString()}</div>
          <div className="admin-kpi-meta">
            <span className="admin-kpi-chip admin-kpi-chip--success tabular-nums">
              已绑 {data.licenses.bound}
            </span>
            <span className="admin-kpi-chip admin-kpi-chip--accent tabular-nums">
              24h活跃 {data.licenses.active24h}
            </span>
            <span className="admin-kpi-chip tabular-nums">未激活 {data.licenses.unused}</span>
          </div>
        </div>

        <div
          className="admin-kpi-card is-clickable"
          role="button"
          tabIndex={0}
          onClick={() => navigate('/ticket/cities')}
          onKeyDown={(e) => {
            if (e.key === 'Enter' || e.key === ' ') navigate('/ticket/cities');
          }}
        >
          <div className="admin-kpi-top">
            <span className="admin-kpi-label">票务平台与城市</span>
            <span className="admin-kpi-icon admin-kpi-icon--cyan">
              <EnvironmentOutlined />
            </span>
          </div>
          <div className="admin-kpi-value">{data.meta.platformsTotal} 个平台</div>
          <div className="admin-kpi-meta">
            <span className="admin-kpi-chip admin-kpi-chip--accent tabular-nums">
              启用城市 {data.meta.citiesEnabled}
            </span>
            <span className="admin-kpi-chip tabular-nums">总城市 {data.meta.citiesTotal}</span>
          </div>
        </div>
      </div>

      <Row gutter={[16, 16]}>
        <Col xs={24} lg={15}>
          <Card title="各票务来源演出分布（Top 12）" className="page-card">
            {data.shows.bySource.length > 0 ? (
              <EChartBox option={sourceChartOption} height={286} />
            ) : (
              <Empty
                image={Empty.PRESENTED_IMAGE_SIMPLE}
                description="暂无演出数据"
                style={{ padding: '48px 0' }}
              />
            )}
          </Card>
        </Col>

        <Col xs={24} lg={9}>
          <Card
            title="已绑定桌面端版本分布"
            className="page-card"
            extra={
              data.releases.minSupportedVersion ? (
                <Tag color="gold" style={{ marginInlineEnd: 0 }}>
                  最低门禁 v{data.releases.minSupportedVersion}
                </Tag>
              ) : (
                <Tag style={{ marginInlineEnd: 0 }}>门禁未启用</Tag>
              )
            }
          >
            {data.releases.byVersion.length > 0 ? (
              <EChartBox option={versionChartOption} height={286} />
            ) : (
              <Empty
                image={Empty.PRESENTED_IMAGE_SIMPLE}
                description="暂无已绑定设备版本上报"
                style={{ padding: '48px 0' }}
              />
            )}
          </Card>
        </Col>
      </Row>

      <Row gutter={[16, 16]}>
        <Col xs={24} lg={14}>
          <Card title="近期授权与设备校验事件" className="page-card admin-table-card">
            <Table
              className="admin-table"
              rowKey="id"
              size="small"
              pagination={false}
              dataSource={data.recentLicenseEvents}
              scroll={{ x: 640 }}
              locale={{
                emptyText: (
                  <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无校验事件记录" />
                ),
              }}
              columns={[
                {
                  title: '事件类型',
                  dataIndex: 'eventType',
                  width: 146,
                  render: (val: string) => {
                    const meta = LICENSE_EVENT_META[val] || { color: 'default', label: val };
                    return <Tag color={meta.color}>{meta.label}</Tag>;
                  },
                },
                {
                  title: '设备 / IP',
                  width: 174,
                  render: (_: unknown, r) => (
                    <div className="table-cell-stack">
                      <span>
                        {r.deviceName ||
                          (r.deviceFingerprint ? `${r.deviceFingerprint.slice(0, 10)}…` : '-')}
                      </span>
                      {r.ip && <span className="table-cell-sub mono">{r.ip}</span>}
                    </div>
                  ),
                },
                { title: '说明', dataIndex: 'message', ellipsis: true },
                {
                  title: '时间',
                  dataIndex: 'createdAt',
                  width: 174,
                  render: (v: string) => (
                    <span className="tabular-nums" style={{ whiteSpace: 'nowrap' }}>
                      {fmtDateTime(v)}
                    </span>
                  ),
                },
              ]}
            />
          </Card>
        </Col>

        <Col xs={24} lg={10}>
          <Card title="热门城市演出排行" className="page-card admin-table-card">
            <Table
              className="admin-table"
              rowKey="city"
              size="small"
              pagination={false}
              dataSource={data.shows.byCity}
              locale={{
                emptyText: (
                  <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无城市演出排行" />
                ),
              }}
              columns={[
                {
                  title: '城市',
                  dataIndex: 'city',
                  render: (city: string) => <span style={{ fontWeight: 550 }}>{city}</span>,
                },
                {
                  title: '场次数量',
                  dataIndex: 'count',
                  align: 'right',
                  render: (v: number) => (
                    <Text strong className="tabular-nums">
                      {v.toLocaleString()}
                    </Text>
                  ),
                },
              ]}
            />
          </Card>
        </Col>
      </Row>
    </div>
  );
}
