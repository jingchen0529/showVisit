<script lang="ts" setup>
import type { AuditLogItem } from '#/api/system';

import { onMounted, reactive, ref } from 'vue';

import { Page } from '@vben/common-ui';

import { Button, Card, Input, Select, Space, Table, Tag } from 'ant-design-vue';

import { listAuditLogsApi } from '#/api/system';
import {
  AUDIT_ACTION_LABELS,
  AUDIT_TARGET_LABELS,
  fmtDateTime,
  formatAuditDetail,
} from '#/utils/labels';

defineOptions({ name: 'SystemAudit' });

const loading = ref(false);
const items = ref<AuditLogItem[]>([]);
const total = ref(0);

const query = reactive({
  action: undefined as string | undefined,
  page: 1,
  pageSize: 20,
  targetType: undefined as string | undefined,
  username: '',
});

const actionOptions = Object.entries(AUDIT_ACTION_LABELS).map(
  ([value, meta]) => ({
    label: meta.label,
    value,
  }),
);

const targetOptions = Object.entries(AUDIT_TARGET_LABELS).map(
  ([value, label]) => ({
    label,
    value,
  }),
);

async function fetchLogs() {
  loading.value = true;
  try {
    const res = await listAuditLogsApi({
      action: query.action || undefined,
      page: query.page,
      pageSize: query.pageSize,
      targetType: query.targetType || undefined,
      username: query.username || undefined,
    });
    items.value = res.items;
    total.value = res.total;
  } finally {
    loading.value = false;
  }
}

function resetSearch() {
  query.username = '';
  query.action = undefined;
  query.targetType = undefined;
  query.page = 1;
  fetchLogs();
}

onMounted(fetchLogs);
</script>

<template>
  <Page
    description="完整追溯管理员登录、权限分配、密钥签发与云端数据变更记录"
    title="操作日志"
  >
    <template #extra>
      <Button @click="fetchLogs">刷新</Button>
    </template>

    <Card>
      <div class="mb-4 flex flex-wrap items-center gap-3">
        <Input
          v-model:value="query.username"
          allow-clear
          class="w-44"
          placeholder="操作人账号"
          @press-enter="
            query.page = 1;
            fetchLogs();
          "
        />
        <Select
          v-model:value="query.action"
          allow-clear
          class="w-44"
          placeholder="操作行为"
          show-search
          :options="actionOptions"
        />
        <Select
          v-model:value="query.targetType"
          allow-clear
          class="w-36"
          placeholder="操作对象"
          :options="targetOptions"
        />
        <Space>
          <Button
            type="primary"
            @click="
              query.page = 1;
              fetchLogs();
            "
          >
            查询
          </Button>
          <Button @click="resetSearch">重置</Button>
        </Space>
      </div>

      <Table
        :columns="[
          { title: '操作时间', dataIndex: 'createdAt', width: 170 },
          { title: '操作人', dataIndex: 'username', width: 120 },
          { title: '操作行为', dataIndex: 'action', width: 145 },
          { title: '操作对象', dataIndex: 'targetType', width: 120 },
          { title: '来源地址', dataIndex: 'ip', width: 135 },
          { title: '操作详情', dataIndex: 'detail' },
        ]"
        :data-source="items"
        :loading="loading"
        :pagination="{
          current: query.page,
          pageSize: query.pageSize,
          total,
          showTotal: (t: number) => `共 ${t} 条日志`,
          onChange: (p: number, ps: number) => {
            query.page = p;
            query.pageSize = ps;
            fetchLogs();
          },
        }"
        row-key="id"
        size="middle"
      >
        <template #bodyCell="{ column, record }">
          <template v-if="column.dataIndex === 'createdAt'">
            <span class="text-xs text-gray-600">
              {{ fmtDateTime(record.createdAt) }}
            </span>
          </template>
          <template v-else-if="column.dataIndex === 'action'">
            <Tag :color="AUDIT_ACTION_LABELS[record.action]?.color || 'default'">
              {{ AUDIT_ACTION_LABELS[record.action]?.label || record.action }}
            </Tag>
          </template>
          <template v-else-if="column.dataIndex === 'targetType'">
            <span>
              {{
                AUDIT_TARGET_LABELS[record.targetType] ||
                record.targetType ||
                '-'
              }}
            </span>
          </template>
          <template v-else-if="column.dataIndex === 'ip'">
            <span class="text-xs text-gray-500">{{ record.ip || '-' }}</span>
          </template>
          <template v-else-if="column.dataIndex === 'detail'">
            <span class="text-xs text-gray-600">
              {{ formatAuditDetail(record.detail) }}
            </span>
          </template>
        </template>
      </Table>
    </Card>
  </Page>
</template>
