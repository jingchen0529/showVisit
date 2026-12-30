import { useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { Button, Card, Col, Empty, Row, Select, Skeleton, Space, Table, Tag, Typography } from 'antd';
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
      <Card className="page-card">
        <Skeleton active paragraph={{ rows: 8 }} />
      </Card>
    );
  }

  return (
    <Space orientation="vertical" size={16} style={{ width: '100%' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 12 }}>
        <div>
          <Text strong style={{ fontSize: 16 }}>
            平台运行总览
          </Text>
          <div>
            <Text type="secondary" style={{ fontSize: 12.5 }}>
              {canViewAll
                ? '实时汇总云端演出数据、客户端版本分发与桌面端一机一密授权状态（支持按账号筛选）'
                : '实时汇总当前账号名下的演出数据、授权密钥与设备校验状态'}
            </Text>
          </div>
        </div>
        <Space wrap>
          {canViewAll && (
            <Select
              allowClear
              showSearch
              optionFilterProp="label"
              placeholder="全部账号（全局汇总）"
              style={{ width: 210 }}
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
        </Space>
      </div>

      <Row gutter={[16, 16]}>
        <Col xs={24} sm={12} xl={6}>
          <Card
            className="kpi-card"
            hoverable
            onClick={() => navigate('/ticket/shows')}
            style={{ height: '100%' }}
            styles={{ body: { padding: '18px 20px' } }}
          >
            <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 8 }}>
              <Text type="secondary">云端演出总量</Text>
              <DatabaseOutlined style={{ color: '#2563eb', fontSize: 18 }} />
            </div>
            <div className="kpi-value">{data.shows.total.toLocaleString()}</div>
            <Space size={8} style={{ marginTop: 10 }} wrap>
              <Tag color="blue">今日新增 {data.shows.todayNew}</Tag>
              <Tag color={data.shows.pendingDetail > 0 ? 'orange' : 'green'}>
                待补详情 {data.shows.pendingDetail}
              </Tag>
            </Space>
          </Card>
        </Col>

        <Col xs={24} sm={12} xl={6}>
          <Card
            className="kpi-card"
            hoverable
            onClick={() => navigate('/release/list')}
            style={{ height: '100%' }}
            styles={{ body: { padding: '18px 20px' } }}
          >
            <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 8 }}>
              <Text type="secondary">当前线上版本</Text>
              <RocketOutlined style={{ color: '#16a34a', fontSize: 18 }} />
            </div>
            <div className="kpi-value mono">
              {data.releases.publishedTag || '未发布'}
            </div>
            <Space size={8} style={{ marginTop: 10 }} wrap>
              <Tag color="green">累计下载 {data.releases.totalDownloads}</Tag>
              <Tag>{formatBytes(data.releases.totalDiskBytes)}</Tag>
              {data.releases.outdatedDevices > 0 && (
                <Tag icon={<WarningOutlined />} color="volcano">
                  旧版终端 {data.releases.outdatedDevices}
                </Tag>
              )}
            </Space>
          </Card>
        </Col>

        <Col xs={24} sm={12} xl={6}>
          <Card
            className="kpi-card"
            hoverable
            onClick={() => navigate('/license/list')}
            style={{ height: '100%' }}
            styles={{ body: { padding: '18px 20px' } }}
          >
            <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 8 }}>
              <Text type="secondary">桌面端授权密钥</Text>
              <KeyOutlined style={{ color: '#7c3aed', fontSize: 18 }} />
            </div>
            <div className="kpi-value">{data.licenses.total.toLocaleString()}</div>
            <Space size={8} style={{ marginTop: 10 }} wrap>
              <Tag color="green">已绑定 {data.licenses.bound}</Tag>
              <Tag color="cyan">24h 活跃 {data.licenses.active24h}</Tag>
              <Tag color="blue">未激活 {data.licenses.unused}</Tag>
            </Space>
          </Card>
        </Col>

        <Col xs={24} sm={12} xl={6}>
          <Card
            className="kpi-card"
            hoverable
            onClick={() => navigate('/ticket/cities')}
            style={{ height: '100%' }}
            styles={{ body: { padding: '18px 20px' } }}
          >
            <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 8 }}>
              <Text type="secondary">票务平台与城市</Text>
              <EnvironmentOutlined style={{ color: '#0284c7', fontSize: 18 }} />
            </div>
            <div className="kpi-value">{data.meta.platformsTotal} 个平台</div>
            <Space size={8} style={{ marginTop: 10 }} wrap>
              <Tag color="geekblue">启用城市 {data.meta.citiesEnabled}</Tag>
              <Tag>总城市 {data.meta.citiesTotal}</Tag>
            </Space>
          </Card>
        </Col>
      </Row>

      <Row gutter={[16, 16]}>
        <Col xs={24} lg={15}>
          <Card title="各票务来源演出分布（Top 12）" className="page-card">
            {data.shows.bySource.length > 0 ? (
              <EChartBox option={sourceChartOption} height={290} />
            ) : (
              <Empty description="暂无演出数据" style={{ padding: '48px 0' }} />
            )}
          </Card>
        </Col>

        <Col xs={24} lg={9}>
          <Card
            title="已绑定桌面端版本分布"
            className="page-card"
            extra={
              data.releases.minSupportedVersion ? (
                <Tag color="gold">最低门禁 v{data.releases.minSupportedVersion}</Tag>
              ) : (
                <Tag>门禁未启用</Tag>
              )
            }
          >
            {data.releases.byVersion.length > 0 ? (
              <EChartBox option={versionChartOption} height={290} />
            ) : (
              <Empty description="暂无已绑定设备版本上报" style={{ padding: '48px 0' }} />
            )}
          </Card>
        </Col>
      </Row>

      <Row gutter={[16, 16]}>
        <Col xs={24} lg={14}>
          <Card title="近期授权与设备校验事件" className="page-card">
            <Table
              rowKey="id"
              size="small"
              pagination={false}
              dataSource={data.recentLicenseEvents}
              scroll={{ x: 640 }}
              columns={[
                {
                  title: '事件类型',
                  dataIndex: 'eventType',
                  width: 150,
                  render: (val: string) => {
                    const meta = LICENSE_EVENT_META[val] || { color: 'default', label: val };
                    return <Tag color={meta.color}>{meta.label}</Tag>;
                  },
                },
                {
                  title: '设备 / IP',
                  width: 170,
                  render: (_: unknown, r) => (
                    <span>
                      {r.deviceName || (r.deviceFingerprint ? `${r.deviceFingerprint.slice(0, 10)}…` : '-')}
                      {r.ip && (
                        <Text type="secondary" style={{ fontSize: 12, display: 'block' }}>
                          {r.ip}
                        </Text>
                      )}
                    </span>
                  ),
                },
                { title: '说明', dataIndex: 'message', ellipsis: true },
                {
                  title: '时间',
                  dataIndex: 'createdAt',
                  width: 155,
                  render: (v: string) => <span className="tabular-nums">{fmtDateTime(v)}</span>,
                },
              ]}
            />
          </Card>
        </Col>

        <Col xs={24} lg={10}>
          <Card title="热门城市演出排行" className="page-card">
            <Table
              rowKey="city"
              size="small"
              pagination={false}
              dataSource={data.shows.byCity}
              columns={[
                { title: '城市', dataIndex: 'city' },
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
    </Space>
  );
}
