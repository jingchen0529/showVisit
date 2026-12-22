<script lang="ts" setup>
import type { CloudCityItem, PlatformSummary } from '#/api/ticket';

import { onMounted, reactive, ref } from 'vue';

import { useAccess } from '@vben/access';
import { Page } from '@vben/common-ui';

import {
  Button,
  Card,
  Form,
  Input,
  InputNumber,
  message,
  Modal,
  Popconfirm,
  Select,
  Space,
  Switch,
  Table,
  Tag,
} from 'ant-design-vue';

import {
  createCityApi,
  deleteCityApi,
  listCitiesApi,
  listPlatformsApi,
  syncPlatformCitiesApi,
  updateCityApi,
} from '#/api/ticket';
import { fmtDateTime, SOURCE_LABELS } from '#/utils/labels';

defineOptions({ name: 'TicketCities' });

const { hasAccessByCodes } = useAccess();

const platforms = ref<PlatformSummary[]>([]);
const activePlatform = ref<string>('damai');
const syncingCode = ref('');

const loading = ref(false);
const cities = ref<CloudCityItem[]>([]);
const total = ref(0);

const query = reactive({
  enabled: undefined as string | undefined,
  isHot: undefined as string | undefined,
  keyword: '',
  page: 1,
  pageSize: 50,
});

async function fetchPlatforms() {
  platforms.value = await listPlatformsApi();
}

async function fetchCities() {
  loading.value = true;
  try {
    const res = await listCitiesApi({
      enabled:
        query.enabled === undefined ? undefined : query.enabled === 'true',
      isHot: query.isHot === undefined ? undefined : query.isHot === 'true',
      keyword: query.keyword || undefined,
      page: query.page,
      pageSize: query.pageSize,
      platform: activePlatform.value || undefined,
    });
    cities.value = res.items;
    total.value = res.total;
  } finally {
    loading.value = false;
  }
}

function selectPlatform(code: string) {
  activePlatform.value = code;
  query.page = 1;
  fetchCities();
}

async function handleSync(code: string) {
  syncingCode.value = code;
  try {
    const res = await syncPlatformCitiesApi(code);
    const label = SOURCE_LABELS[code] || code;
    message.success(
      `${label}同步完成：获取 ${res.cities?.fetched ?? 0} 个城市（新增 ${res.cities?.added ?? 0}，更新 ${res.cities?.updated ?? 0}）`,
    );
    await Promise.all([fetchPlatforms(), fetchCities()]);
  } finally {
    syncingCode.value = '';
  }
}

async function toggleEnabled(record: CloudCityItem, enabled: boolean) {
  await updateCityApi(record.id, { enabled });
  record.enabled = enabled;
  message.success(`城市「${record.name}」已${enabled ? '启用' : '停用'}`);
  await fetchPlatforms();
}

async function toggleHot(record: CloudCityItem, isHot: boolean) {
  await updateCityApi(record.id, { isHot });
  record.isHot = isHot;
}

// --- 新增/编辑城市 ---
const modalOpen = ref(false);
const modalSubmitting = ref(false);
const editingId = ref<null | number>(null);
const cityForm = reactive({
  enabled: true,
  externalId: '',
  isHot: false,
  name: '',
  pinyin: '',
  platformCode: 'damai',
  sortOrder: 999,
});

function openCreate() {
  editingId.value = null;
  cityForm.platformCode = activePlatform.value || 'damai';
  cityForm.name = '';
  cityForm.externalId = '';
  cityForm.pinyin = '';
  cityForm.isHot = false;
  cityForm.enabled = true;
  cityForm.sortOrder = 999;
  modalOpen.value = true;
}

function openEdit(record: CloudCityItem) {
  editingId.value = record.id;
  cityForm.platformCode = record.platformCode;
  cityForm.name = record.name;
  cityForm.externalId = record.externalId;
  cityForm.pinyin = record.pinyin;
  cityForm.isHot = record.isHot;
  cityForm.enabled = record.enabled;
  cityForm.sortOrder = record.sortOrder;
  modalOpen.value = true;
}

async function handleSaveCity() {
  if (!cityForm.name.trim()) {
    message.warning('请输入城市名称');
    return;
  }
  modalSubmitting.value = true;
  try {
    if (editingId.value === null) {
      await createCityApi({ ...cityForm });
      message.success('城市已新增');
    } else {
      await updateCityApi(editingId.value, {
        enabled: cityForm.enabled,
        externalId: cityForm.externalId,
        isHot: cityForm.isHot,
        name: cityForm.name,
        pinyin: cityForm.pinyin,
        sortOrder: cityForm.sortOrder,
      });
      message.success('城市信息已更新');
    }
    modalOpen.value = false;
    await Promise.all([fetchPlatforms(), fetchCities()]);
  } finally {
    modalSubmitting.value = false;
  }
}

async function handleDeleteCity(id: number) {
  await deleteCityApi(id);
  message.success('城市已删除');
  await Promise.all([fetchPlatforms(), fetchCities()]);
}

onMounted(async () => {
  await fetchPlatforms();
  await fetchCities();
});
</script>

<template>
  <Page
    description="集中维护全部票务平台的城市主数据与启用状态，所有授权桌面端实时同步生效"
    title="城市管理"
  >
    <template #extra>
      <Space>
        <Button
          v-if="hasAccessByCodes(['ticket:city:sync']) && activePlatform"
          :loading="syncingCode === activePlatform"
          @click="handleSync(activePlatform)"
        >
          同步当前平台线上城市
        </Button>
        <Button
          v-if="hasAccessByCodes(['ticket:city:edit'])"
          type="primary"
          @click="openCreate"
        >
          新增城市
        </Button>
      </Space>
    </template>

    <div class="flex flex-col gap-4">
      <!-- 平台切换卡片条 -->
      <div class="grid grid-cols-2 gap-2.5 sm:grid-cols-4 lg:grid-cols-7">
      <div
        v-for="p in platforms"
        :key="p.code"
        class="cursor-pointer rounded-lg border px-3 py-2.5 transition"
        :class="
          activePlatform === p.code
            ? 'border-blue-500 bg-blue-50/70 dark:bg-blue-950/30'
            : 'border-gray-200 bg-white hover:border-blue-300 dark:border-gray-800 dark:bg-gray-900'
        "
        @click="selectPlatform(p.code)"
      >
        <div class="flex items-center justify-between gap-1">
          <span class="truncate text-xs font-semibold">{{ p.name }}</span>
          <Tag class="mr-0 text-[10px]" color="blue">
            {{ p.cityEnabled }}/{{ p.cityTotal }}
          </Tag>
        </div>
        <div class="mt-1 flex items-center justify-between text-[11px] text-gray-400">
          <span>{{ p.lastSyncedAt ? '已同步' : '内置城市' }}</span>
          <Button
            v-if="p.syncSupported && hasAccessByCodes(['ticket:city:sync'])"
            :loading="syncingCode === p.code"
            class="h-auto p-0 text-[11px]"
            size="small"
            type="link"
            @click.stop="handleSync(p.code)"
          >
            同步
          </Button>
        </div>
      </div>
    </div>

    <Card>
      <div class="mb-4 flex flex-wrap items-center gap-3">
        <Input
          v-model:value="query.keyword"
          allow-clear
          class="w-60"
          placeholder="搜索城市名称、拼音或编码"
          @press-enter="
            query.page = 1;
            fetchCities();
          "
        />
        <Select
          v-model:value="query.enabled"
          allow-clear
          class="w-32"
          placeholder="启用状态"
          :options="[
            { label: '已启用', value: 'true' },
            { label: '已停用', value: 'false' },
          ]"
        />
        <Select
          v-model:value="query.isHot"
          allow-clear
          class="w-32"
          placeholder="热门标记"
          :options="[
            { label: '热门城市', value: 'true' },
            { label: '普通城市', value: 'false' },
          ]"
        />
        <Button
          type="primary"
          @click="
            query.page = 1;
            fetchCities();
          "
        >
          查询
        </Button>
      </div>

      <Table
        :columns="[
          { title: '所属平台', dataIndex: 'platformName', width: 135 },
          { title: '城市名称', dataIndex: 'name', width: 140 },
          { title: '平台编码', dataIndex: 'externalId', width: 120 },
          { title: '拼音索引', dataIndex: 'pinyin', width: 150 },
          { title: '热门', dataIndex: 'isHot', width: 85 },
          { title: '启用', dataIndex: 'enabled', width: 90 },
          { title: '排序', dataIndex: 'sortOrder', width: 80 },
          { title: '最近同步', dataIndex: 'syncedAt', width: 170 },
          { title: '操作', dataIndex: 'actions', width: 130 },
        ]"
        :data-source="cities"
        :loading="loading"
        :pagination="{
          current: query.page,
          pageSize: query.pageSize,
          total,
          showTotal: (t: number) => `共 ${t} 个城市`,
          onChange: (p: number, ps: number) => {
            query.page = p;
            query.pageSize = ps;
            fetchCities();
          },
        }"
        row-key="id"
        size="middle"
      >
        <template #bodyCell="{ column, record }">
          <template v-if="column.dataIndex === 'externalId'">
            <span class="text-xs text-gray-500">
              {{ record.externalId || '-' }}
            </span>
          </template>
          <template v-else-if="column.dataIndex === 'isHot'">
            <Switch
              :checked="record.isHot"
              :disabled="!hasAccessByCodes(['ticket:city:edit'])"
              size="small"
              @change="(v: any) => toggleHot(record as CloudCityItem, Boolean(v))"
            />
          </template>
          <template v-else-if="column.dataIndex === 'enabled'">
            <Switch
              :checked="record.enabled"
              :disabled="!hasAccessByCodes(['ticket:city:edit'])"
              size="small"
              @change="(v: any) => toggleEnabled(record as CloudCityItem, Boolean(v))"
            />
          </template>
          <template v-else-if="column.dataIndex === 'syncedAt'">
            <span class="text-xs text-gray-500">
              {{ record.syncedAt ? fmtDateTime(record.syncedAt) : '内置数据' }}
            </span>
          </template>
          <template v-else-if="column.dataIndex === 'actions'">
            <Space v-if="hasAccessByCodes(['ticket:city:edit'])" size="small">
              <Button
                size="small"
                type="link"
                @click="openEdit(record as CloudCityItem)"
              >
                编辑
              </Button>
              <Popconfirm
                title="确认删除该城市记录？"
                @confirm="handleDeleteCity(record.id)"
              >
                <Button danger size="small" type="link">删除</Button>
              </Popconfirm>
            </Space>
          </template>
        </template>
      </Table>
      </Card>
    </div>

    <Modal
      v-model:open="modalOpen"
      :confirm-loading="modalSubmitting"
      :title="editingId === null ? '新增城市' : '编辑城市'"
      @ok="handleSaveCity"
    >
      <Form layout="vertical">
        <Form.Item label="所属平台">
          <Select
            v-model:value="cityForm.platformCode"
            :disabled="editingId !== null"
            :options="platforms.map((p) => ({ label: p.name, value: p.code }))"
          />
        </Form.Item>
        <Form.Item label="城市名称" required>
          <Input v-model:value="cityForm.name" placeholder="例如：北京" />
        </Form.Item>
        <div class="grid grid-cols-2 gap-3">
          <Form.Item label="平台城市编码">
            <Input v-model:value="cityForm.externalId" placeholder="选填" />
          </Form.Item>
          <Form.Item label="拼音索引">
            <Input v-model:value="cityForm.pinyin" placeholder="选填，用于字母排序" />
          </Form.Item>
        </div>
        <div class="grid grid-cols-3 gap-3">
          <Form.Item label="排序权重">
            <InputNumber v-model:value="cityForm.sortOrder" class="w-full" />
          </Form.Item>
          <Form.Item label="热门城市">
            <Switch v-model:checked="cityForm.isHot" />
          </Form.Item>
          <Form.Item label="启用状态">
            <Switch v-model:checked="cityForm.enabled" />
          </Form.Item>
        </div>
      </Form>
    </Modal>
  </Page>
</template>
