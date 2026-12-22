<script lang="ts" setup>
import type { DashboardOverview } from '#/api/dashboard';

import { computed, onMounted, ref } from 'vue';
import { useRouter } from 'vue-router';

import { Page } from '@vben/common-ui';
import { IconifyIcon } from '@vben/icons';
import { useUserStore } from '@vben/stores';

import {
  Button,
  Card,
  Col,
  Progress,
  Row,
  Space,
  Statistic,
  Table,
  Tag,
} from 'ant-design-vue';

import { getDashboardOverviewApi } from '#/api/dashboard';
import {
  fmtDateTime,
  LICENSE_EVENT_META,
  SOURCE_LABELS,
} from '#/utils/labels';

defineOptions({ name: 'DashboardOverview' });

const router = useRouter();
const userStore = useUserStore();

const loading = ref(false);
const overview = ref<DashboardOverview | null>(null);

const greeting = computed(() => {
  const hour = new Date().getHours();
  if (hour < 12) return '上午好';
  if (hour < 18) return '下午好';
  return '晚上好';
});

const adminDisplayName = computed(
  () => userStore.userInfo?.realName || userStore.userInfo?.username || '管理员',
);

const todayLabel = computed(() => {
  const d = new Date();
  const weekdays = ['星期日', '星期一', '星期二', '星期三', '星期四', '星期五', '星期六'];
  return `${d.getFullYear()} 年 ${d.getMonth() + 1} 月 ${d.getDate()} 日 · ${weekdays[d.getDay()]}`;
});

async function fetchOverview() {
  loading.value = true;
  try {
    overview.value = await getDashboardOverviewApi();
  } finally {
    loading.value = false;
  }
}

onMounted(fetchOverview);
</script>

<template>
  <Page :title="undefined">
    <div class="flex flex-col gap-4">
      <!-- 顶部欢迎与快捷入口横幅 -->
      <Card :body-style="{ padding: '20px 24px' }">
      <div class="flex flex-wrap items-center justify-between gap-4">
        <div class="flex items-center gap-4">
          <div
            class="flex size-12 shrink-0 items-center justify-center rounded-xl bg-blue-600 text-white shadow-sm"
          >
            <IconifyIcon class="size-6" icon="lucide:ticket" />
          </div>
          <div>
            <div class="text-lg font-semibold">
              {{ greeting }}，{{ adminDisplayName }}
            </div>
            <div class="mt-0.5 text-xs text-gray-500">
              {{ todayLabel }} · 云端演出数据中心与桌面端授权服务运行正常
            </div>
          </div>
        </div>
        <Space wrap>
          <Button @click="router.push('/ticket/shows')">演出管理</Button>
          <Button @click="router.push('/ticket/cities')">城市管理</Button>
          <Button type="primary" @click="router.push('/license/list')">
            签发与管理密钥
          </Button>
          <Button :loading="loading" @click="fetchOverview">刷新数据</Button>
        </Space>
      </div>
    </Card>

    <!-- 四大核心指标卡 -->
    <Row :gutter="[16, 16]">
      <Col :lg="6" :sm="12" :xs="24">
        <Card :loading="loading" class="h-full">
          <div class="flex items-start justify-between">
            <Statistic
              :value="overview?.shows.total ?? 0"
              title="云端演出总场次"
            />
            <div
              class="flex size-10 items-center justify-center rounded-lg bg-blue-50 text-blue-600 dark:bg-blue-950/60"
            >
              <IconifyIcon class="size-5" icon="lucide:database" />
            </div>
          </div>
          <div class="mt-3 flex flex-wrap gap-2">
            <Tag color="blue">今日新增 {{ overview?.shows.todayNew ?? 0 }}</Tag>
            <Tag color="green">
              今日确认 {{ overview?.shows.todayConfirmed ?? 0 }}
            </Tag>
          </div>
        </Card>
      </Col>

      <Col :lg="6" :sm="12" :xs="24">
        <Card :loading="loading" class="h-full">
          <div class="flex items-start justify-between">
            <Statistic
              :value="overview?.licenses.bound ?? 0"
              title="已绑定授权设备"
            >
              <template #suffix>
                <span class="text-sm text-gray-400">
                  / {{ overview?.licenses.total ?? 0 }}
                </span>
              </template>
            </Statistic>
            <div
              class="flex size-10 items-center justify-center rounded-lg bg-emerald-50 text-emerald-600 dark:bg-emerald-950/60"
            >
              <IconifyIcon class="size-5" icon="lucide:shield-check" />
            </div>
          </div>
          <div class="mt-3 flex flex-wrap gap-2">
            <Tag color="cyan">
              近一日活跃 {{ overview?.licenses.active24h ?? 0 }}
            </Tag>
            <Tag color="default">
              未激活 {{ overview?.licenses.unused ?? 0 }}
            </Tag>
          </div>
        </Card>
      </Col>

      <Col :lg="6" :sm="12" :xs="24">
        <Card :loading="loading" class="h-full">
          <div class="flex items-start justify-between">
            <Statistic
              :value="overview?.meta.citiesEnabled ?? 0"
              title="启用城市主数据"
            >
              <template #suffix>
                <span class="text-sm text-gray-400">
                  / {{ overview?.meta.citiesTotal ?? 0 }}
                </span>
              </template>
            </Statistic>
            <div
              class="flex size-10 items-center justify-center rounded-lg bg-purple-50 text-purple-600 dark:bg-purple-950/60"
            >
              <IconifyIcon class="size-5" icon="lucide:map-pin" />
            </div>
          </div>
          <div class="mt-3 flex flex-wrap gap-2">
            <Tag color="purple">
              接入票务平台 {{ overview?.meta.platformsTotal ?? 0 }} 个
            </Tag>
          </div>
        </Card>
      </Col>

      <Col :lg="6" :sm="12" :xs="24">
        <Card :loading="loading" class="h-full">
          <div class="flex items-start justify-between">
            <Statistic
              :value="overview?.shows.pendingDetail ?? 0"
              title="待补全详情场次"
            />
            <div
              class="flex size-10 items-center justify-center rounded-lg bg-amber-50 text-amber-600 dark:bg-amber-950/60"
            >
              <IconifyIcon class="size-5" icon="lucide:key-round" />
            </div>
          </div>
          <div class="mt-3 flex flex-wrap gap-2">
            <Tag color="orange">
              已停用密钥 {{ overview?.licenses.disabled ?? 0 }}
            </Tag>
            <Tag color="red">
              已吊销密钥 {{ overview?.licenses.revoked ?? 0 }}
            </Tag>
          </div>
        </Card>
      </Col>
    </Row>

    <!-- 分布与排行 -->
    <Row :gutter="[16, 16]">
      <Col :lg="12" :xs="24">
        <Card :loading="loading" class="h-full" title="各平台演出入库分布">
          <div v-if="overview?.shows.bySource.length" class="space-y-3">
            <div
              v-for="item in overview.shows.bySource"
              :key="item.source"
              class="flex items-center gap-3"
            >
              <div class="w-28 shrink-0 text-xs font-medium">
                {{ SOURCE_LABELS[item.source] || item.source }}
              </div>
              <Progress
                :percent="
                  overview.shows.total > 0
                    ? Math.round((item.count / overview.shows.total) * 100)
                    : 0
                "
                :show-info="false"
                class="flex-1"
                size="small"
              />
              <div class="w-16 text-right text-xs font-semibold">
                {{ item.count }} 场
              </div>
            </div>
          </div>
          <div v-else class="py-10 text-center text-xs text-gray-400">
            暂无云端演出数据，可由已授权桌面端采集或在「演出管理」中导入历史库
          </div>
        </Card>
      </Col>

      <Col :lg="12" :xs="24">
        <Card :loading="loading" class="h-full" title="热门城市演出数量（前十二名）">
          <div
            v-if="overview?.shows.byCity.length"
            class="grid grid-cols-2 gap-3 sm:grid-cols-3"
          >
            <div
              v-for="(item, idx) in overview.shows.byCity"
              :key="item.city"
              class="flex items-center justify-between rounded-lg border border-gray-100 bg-gray-50/70 px-3 py-2.5 text-xs dark:border-gray-800 dark:bg-gray-900/60"
            >
              <span class="truncate font-medium">
                <span class="mr-1.5 text-gray-400">{{ idx + 1 }}.</span>
                {{ item.city }}
              </span>
              <span class="font-semibold text-blue-600">{{ item.count }}</span>
            </div>
          </div>
          <div v-else class="py-10 text-center text-xs text-gray-400">
            暂无城市演出排行数据
          </div>
        </Card>
      </Col>
    </Row>

    <!-- 近期授权安全事件 -->
    <Card :loading="loading" title="近期桌面端授权与安全动态">
      <template #extra>
        <Button size="small" type="link" @click="router.push('/license/list')">
          查看全部密钥
        </Button>
      </template>
      <Table
        :columns="[
          { title: '发生时间', dataIndex: 'createdAt', width: 170 },
          { title: '事件类型', dataIndex: 'eventType', width: 150 },
          { title: '密钥编号', dataIndex: 'licenseId', width: 95 },
          { title: '设备名称', dataIndex: 'deviceName', width: 180 },
          { title: '来源地址', dataIndex: 'ip', width: 135 },
          { title: '详细说明', dataIndex: 'message' },
        ]"
        :data-source="overview?.recentLicenseEvents ?? []"
        :locale="{ emptyText: '暂无授权动态记录' }"
        :pagination="false"
        row-key="id"
        size="middle"
      >
        <template #bodyCell="{ column, record }">
          <template v-if="column.dataIndex === 'createdAt'">
            {{ fmtDateTime(record.createdAt) }}
          </template>
          <template v-else-if="column.dataIndex === 'eventType'">
            <Tag :color="LICENSE_EVENT_META[record.eventType]?.color || 'default'">
              {{ LICENSE_EVENT_META[record.eventType]?.label || record.eventType }}
            </Tag>
          </template>
          <template v-else-if="column.dataIndex === 'licenseId'">
            {{ record.licenseId ?? '-' }}
          </template>
          <template v-else-if="column.dataIndex === 'deviceName'">
            {{ record.deviceName || '-' }}
          </template>
          <template v-else-if="column.dataIndex === 'ip'">
            {{ record.ip || '-' }}
          </template>
        </template>
      </Table>
    </Card>
    </div>
  </Page>
</template>
