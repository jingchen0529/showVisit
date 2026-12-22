<script lang="ts" setup>
import { computed, onMounted, reactive, ref } from 'vue';

import { useAccess } from '@vben/access';
import { Page } from '@vben/common-ui';
import { useAccessStore } from '@vben/stores';

import {
  Alert,
  Button,
  Card,
  Descriptions,
  Drawer,
  Form,
  Input,
  message,
  Modal,
  Select,
  Space,
  Switch,
  Table,
  Tag,
  Upload,
} from 'ant-design-vue';

import {
  clearShowsApi,
  getShowFacetsApi,
  getShowStatsApi,
  listShowsApi,
  previewClearShowsApi,
  updateShowApi,
} from '#/api/ticket';
import { fmtDateTime, SOURCE_LABELS } from '#/utils/labels';

defineOptions({ name: 'TicketShows' });

const { hasAccessByCodes } = useAccess();
const accessStore = useAccessStore();

const loading = ref(false);
const items = ref<Record<string, any>[]>([]);
const total = ref(0);
const stats = ref({
  today_confirmed_shows: 0,
  today_shows: 0,
  total_shows: 0,
});
const facets = ref({
  category: [] as string[],
  city: [] as string[],
  source: [] as string[],
  status: [] as string[],
});

const draftFilters = reactive({
  category: undefined as string | undefined,
  city: undefined as string | undefined,
  dedupe: true,
  keyword: '',
  perf_state: undefined as string | undefined,
  source: undefined as string | undefined,
  status: undefined as string | undefined,
});

const appliedFilters = ref<Record<string, any>>({ dedupe: true });
const page = ref(1);
const pageSize = ref(20);
const selectedRowKeys = ref<string[]>([]);

const hasActiveFilters = computed(() => {
  const f = appliedFilters.value;
  return Boolean(
    f.source || f.city || f.category || f.status || f.perf_state || f.keyword,
  );
});

const SHOW_STATUS_LABELS: Record<string, string> = {
  cancelled: '已取消',
  onsale: '在售',
  presale: '预售',
  sold_out: '已售罄',
  unknown: '状态未知',
  upcoming: '即将开票',
};

function currentAppliedPayload() {
  const out: Record<string, any> = {};
  for (const [k, v] of Object.entries(appliedFilters.value)) {
    if (v !== undefined && v !== null && v !== '') {
      out[k] = v;
    }
  }
  return out;
}

async function fetchMeta() {
  const [st, fa] = await Promise.all([getShowStatsApi(), getShowFacetsApi()]);
  stats.value = st;
  facets.value = fa;
}

async function fetchShows() {
  loading.value = true;
  try {
    const res = await listShowsApi({
      ...currentAppliedPayload(),
      page: page.value,
      pageSize: pageSize.value,
    });
    items.value = res.items;
    total.value = res.total;
  } finally {
    loading.value = false;
  }
}

function applySearch() {
  appliedFilters.value = {
    category: draftFilters.category,
    city: draftFilters.city,
    dedupe: draftFilters.dedupe,
    keyword: draftFilters.keyword.trim() || undefined,
    perf_state: draftFilters.perf_state,
    source: draftFilters.source,
    status: draftFilters.status,
  };
  page.value = 1;
  selectedRowKeys.value = [];
  fetchShows();
}

function resetSearch() {
  draftFilters.source = undefined;
  draftFilters.city = undefined;
  draftFilters.category = undefined;
  draftFilters.status = undefined;
  draftFilters.perf_state = undefined;
  draftFilters.keyword = '';
  draftFilters.dedupe = true;
  applySearch();
}

function formatPrice(record: Record<string, any>) {
  if (record.extras?.session_price_missing) return '票价待公布';
  const minP = record.price?.min_price;
  const maxP = record.price?.max_price;
  if (minP == null && maxP == null) return '票价待公布';
  if (minP === maxP) return `¥${minP}`;
  return `¥${minP ?? '?'} ~ ¥${maxP ?? '?'}`;
}

// --- 详情抽屉 ---
const detailOpen = ref(false);
const detailRecord = ref<Record<string, any> | null>(null);
function openDetail(record: Record<string, any>) {
  detailRecord.value = record;
  detailOpen.value = true;
}

// --- 编辑弹窗 ---
const editOpen = ref(false);
const editSubmitting = ref(false);
const editForm = reactive({
  category: '',
  city: '',
  id: '',
  max_price: '',
  min_price: '',
  title: '',
  venue_name: '',
});

function openEdit(record: Record<string, any>) {
  editForm.id = record.id;
  editForm.title = record.title || '';
  editForm.category = record.category || '';
  editForm.city = record.venue?.city || '';
  editForm.venue_name = record.venue?.name || '';
  editForm.min_price =
    record.price?.min_price != null ? String(record.price.min_price) : '';
  editForm.max_price =
    record.price?.max_price != null ? String(record.price.max_price) : '';
  editOpen.value = true;
}

async function handleEditSave() {
  editSubmitting.value = true;
  try {
    const patch: Record<string, any> = {
      category: editForm.category || null,
      title: editForm.title,
      venue: {
        city: editForm.city || null,
        name: editForm.venue_name || null,
      },
    };
    if (editForm.min_price !== '' || editForm.max_price !== '') {
      patch.price = {
        max_price:
          editForm.max_price === '' ? null : Number(editForm.max_price),
        min_price:
          editForm.min_price === '' ? null : Number(editForm.min_price),
      };
    }
    await updateShowApi(editForm.id, patch);
    message.success('演出数据已更新');
    editOpen.value = false;
    await fetchShows();
  } finally {
    editSubmitting.value = false;
  }
}

// --- 安全清除 ---
const clearOpen = ref(false);
const clearLoading = ref(false);
const clearPreview = ref<{
  channel_rows: number;
  events: number;
  raw_items: number;
  scope: string;
} | null>(null);
const clearPayload = ref<Record<string, any>>({});

async function openClearModal(scope: 'all' | 'filtered' | 'selected') {
  const payload: Record<string, any> =
    scope === 'selected'
      ? { ids: selectedRowKeys.value, scope }
      : scope === 'filtered'
        ? { ...currentAppliedPayload(), scope }
        : { scope };
  delete payload.dedupe;
  clearPayload.value = payload;
  clearPreview.value = await previewClearShowsApi(payload);
  clearOpen.value = true;
}

async function confirmClear() {
  clearLoading.value = true;
  try {
    const res = await clearShowsApi({ ...clearPayload.value, confirm: true });
    message.success(
      `已清除演出 ${res.deleted.shows ?? 0} 条，原始记录 ${res.deleted.raw_items ?? 0} 条`,
    );
    clearOpen.value = false;
    selectedRowKeys.value = [];
    await Promise.all([fetchMeta(), fetchShows()]);
  } finally {
    clearLoading.value = false;
  }
}

// --- 导入客户本地历史数据库 ---
const importOpen = ref(false);
const importUploading = ref(false);
const importFileList = ref<any[]>([]);
const importResult = ref<Record<string, any> | null>(null);

function openImportModal() {
  importFileList.value = [];
  importResult.value = null;
  importOpen.value = true;
}

function beforeImportUpload(file: any) {
  importFileList.value = [file];
  importResult.value = null;
  return false;
}

async function handleImportSqlite() {
  const fileObj =
    importFileList.value[0]?.originFileObj || importFileList.value[0];
  if (!fileObj) {
    message.warning('请先选择客户的本地历史数据库文件');
    return;
  }
  importUploading.value = true;
  try {
    const formData = new FormData();
    formData.append('file', fileObj);
    const resp = await fetch('/api/admin/shows/import-sqlite', {
      body: formData,
      headers: {
        Authorization: `Bearer ${accessStore.accessToken || ''}`,
      },
      method: 'POST',
    });
    const body = await resp.json().catch(() => ({}));
    if (!resp.ok || (body.code !== undefined && body.code !== 0)) {
      message.error(body.message || body.detail || '导入失败，请检查文件格式');
      return;
    }
    importResult.value = body.data;
    message.success(body.message || '历史数据库导入完成');
    await Promise.all([fetchMeta(), fetchShows()]);
  } finally {
    importUploading.value = false;
  }
}

// --- 导出 ---
async function handleExport(format: 'csv' | 'xlsx') {
  const params = new URLSearchParams({ format });
  for (const [k, v] of Object.entries(currentAppliedPayload())) {
    params.set(k, String(v));
  }
  for (const id of selectedRowKeys.value) {
    params.append('ids', id);
  }
  const resp = await fetch(`/api/admin/shows/export?${params.toString()}`, {
    headers: {
      Authorization: `Bearer ${accessStore.accessToken || ''}`,
    },
  });
  if (!resp.ok) {
    message.error('导出失败，请稍后重试');
    return;
  }
  const blob = await resp.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = `演出台账-${Date.now()}.${format}`;
  a.click();
  URL.revokeObjectURL(url);
}

onMounted(async () => {
  await Promise.all([fetchMeta(), fetchShows()]);
});
</script>

<template>
  <Page
    description="集中查看和管理各授权客户端汇聚的云端演出台账，支持跨渠道合并、人工修正与历史库导入"
    title="演出管理"
  >
    <template #extra>
      <Space wrap>
        <Tag color="blue">总记录 {{ stats.total_shows }}</Tag>
        <Tag color="green">今日新增 {{ stats.today_shows }}</Tag>
        <Tag color="cyan">今日确认 {{ stats.today_confirmed_shows }}</Tag>
        <Button
          v-if="hasAccessByCodes(['ticket:show:edit'])"
          @click="openImportModal"
        >
          导入历史库
        </Button>
        <Button
          v-if="hasAccessByCodes(['ticket:show:export'])"
          @click="handleExport('csv')"
        >
          导出文本表格
        </Button>
        <Button
          v-if="hasAccessByCodes(['ticket:show:export'])"
          type="primary"
          @click="handleExport('xlsx')"
        >
          导出电子表格
        </Button>
      </Space>
    </template>

    <Card>
      <div class="mb-4 flex flex-wrap items-center gap-3">
        <Input
          v-model:value="draftFilters.keyword"
          allow-clear
          class="w-56"
          placeholder="搜索演出标题"
          @press-enter="applySearch"
        />
        <Select
          v-model:value="draftFilters.source"
          allow-clear
          class="w-36"
          placeholder="来源平台"
          :options="
            facets.source.map((s) => ({
              label: SOURCE_LABELS[s] || s,
              value: s,
            }))
          "
        />
        <Select
          v-model:value="draftFilters.city"
          allow-clear
          class="w-36"
          placeholder="城市"
          show-search
          :options="facets.city.map((c) => ({ label: c, value: c }))"
        />
        <Select
          v-model:value="draftFilters.category"
          allow-clear
          class="w-36"
          placeholder="演出大类"
          :options="facets.category.map((c) => ({ label: c, value: c }))"
        />
        <Select
          v-model:value="draftFilters.perf_state"
          allow-clear
          class="w-32"
          placeholder="演出状态"
          :options="[
            { label: '未开演', value: 'upcoming' },
            { label: '进行中', value: 'ongoing' },
            { label: '已结束', value: 'done' },
            { label: '已取消', value: 'cancelled' },
          ]"
        />
        <div class="flex items-center gap-1.5 text-xs">
          <span>跨渠道合并</span>
          <Switch v-model:checked="draftFilters.dedupe" size="small" />
        </div>
        <Button type="primary" @click="applySearch">筛选</Button>
        <Button @click="resetSearch">重置</Button>
      </div>

      <div
        v-if="hasAccessByCodes(['ticket:show:delete'])"
        class="mb-3 flex flex-wrap items-center justify-between gap-2 rounded-lg bg-gray-50 px-3 py-2 text-xs dark:bg-gray-900/50"
      >
        <span class="text-gray-500">
          当前已勾选 {{ selectedRowKeys.length }} 条，已生效筛选命中 {{ total }} 场
        </span>
        <Space>
          <Button
            :disabled="selectedRowKeys.length === 0"
            danger
            size="small"
            @click="openClearModal('selected')"
          >
            清除已勾选 ({{ selectedRowKeys.length }})
          </Button>
          <Button
            :disabled="!hasActiveFilters || total === 0"
            danger
            size="small"
            @click="openClearModal('filtered')"
          >
            清除筛选结果
          </Button>
          <Button
            :disabled="stats.total_shows === 0"
            danger
            size="small"
            type="dashed"
            @click="openClearModal('all')"
          >
            清空全部云端数据
          </Button>
        </Space>
      </div>

      <Table
        :columns="[
          { title: '演出标题', dataIndex: 'title', width: 280 },
          { title: '来源平台', dataIndex: 'source', width: 115 },
          { title: '城市与场馆', dataIndex: 'venue', width: 200 },
          { title: '演出大类', dataIndex: 'category', width: 100 },
          { title: '开演时间', dataIndex: 'start_time', width: 165 },
          { title: '票价区间', dataIndex: 'price', width: 135 },
          { title: '首采与确认时间', dataIndex: 'crawled_at', width: 170 },
          { title: '操作', dataIndex: 'actions', fixed: 'right', width: 130 },
        ]"
        :data-source="items"
        :loading="loading"
        :locale="{ emptyText: '暂无云端演出记录' }"
        :pagination="{
          current: page,
          pageSize,
          total,
          showSizeChanger: true,
          showTotal: (t: number) => `共 ${t} 场演出`,
          onChange: (p: number, ps: number) => {
            page = p;
            pageSize = ps;
            fetchShows();
          },
        }"
        :row-selection="{
          selectedRowKeys,
          onChange: (keys: any[]) => {
            selectedRowKeys = keys.map(String);
          },
        }"
        :scroll="{ x: 1300 }"
        row-key="id"
        size="middle"
      >
        <template #bodyCell="{ column, record }">
          <template v-if="column.dataIndex === 'title'">
            <div class="font-medium">{{ record.title }}</div>
            <div class="mt-0.5 flex gap-1">
              <Tag v-if="record.channel_offers?.length > 1" color="purple">
                {{ record.channel_offers.length }} 个渠道
              </Tag>
              <Tag v-if="record.extras?.detail_pending" color="orange">
                待补详情
              </Tag>
            </div>
          </template>
          <template v-else-if="column.dataIndex === 'source'">
            <Tag>{{ SOURCE_LABELS[record.source] || record.source }}</Tag>
          </template>
          <template v-else-if="column.dataIndex === 'venue'">
            <div class="text-xs font-medium">
              {{ record.venue?.city || '-' }}
            </div>
            <div class="truncate text-xs text-gray-400">
              {{ record.venue?.name || '-' }}
            </div>
          </template>
          <template v-else-if="column.dataIndex === 'start_time'">
            <span class="text-xs">{{ fmtDateTime(record.start_time) }}</span>
          </template>
          <template v-else-if="column.dataIndex === 'price'">
            <span class="text-xs font-medium">{{ formatPrice(record) }}</span>
          </template>
          <template v-else-if="column.dataIndex === 'crawled_at'">
            <div class="text-[11px]">{{ fmtDateTime(record.crawled_at) }}</div>
            <div class="text-[11px] text-gray-400">
              确认：{{ fmtDateTime(record.last_confirmed_at) }}
            </div>
          </template>
          <template v-else-if="column.dataIndex === 'actions'">
            <Space size="small">
              <Button size="small" type="link" @click="openDetail(record)">
                详情
              </Button>
              <Button
                v-if="hasAccessByCodes(['ticket:show:edit'])"
                size="small"
                type="link"
                @click="openEdit(record)"
              >
                编辑
              </Button>
            </Space>
          </template>
        </template>
      </Table>
    </Card>

    <!-- 演出详情抽屉 -->
    <Drawer v-model:open="detailOpen" title="演出详情与多渠道报价" width="660">
      <template v-if="detailRecord">
        <Descriptions :column="2" bordered size="small">
          <Descriptions.Item :span="2" label="演出标题">
            {{ detailRecord.title }}
          </Descriptions.Item>
          <Descriptions.Item label="来源平台">
            {{ SOURCE_LABELS[detailRecord.source] || detailRecord.source }}
          </Descriptions.Item>
          <Descriptions.Item label="演出大类">
            {{ detailRecord.category || '-' }}
          </Descriptions.Item>
          <Descriptions.Item label="城市">
            {{ detailRecord.venue?.city || '-' }}
          </Descriptions.Item>
          <Descriptions.Item label="演出场馆">
            {{ detailRecord.venue?.name || '-' }}
          </Descriptions.Item>
          <Descriptions.Item label="开演时间">
            {{ fmtDateTime(detailRecord.start_time) }}
          </Descriptions.Item>
          <Descriptions.Item label="票价区间">
            {{ formatPrice(detailRecord) }}
          </Descriptions.Item>
          <Descriptions.Item :span="2" label="来源页面链接">
            <a
              v-if="detailRecord.url"
              :href="detailRecord.url"
              rel="noreferrer"
              target="_blank"
            >
              {{ detailRecord.url }}
            </a>
            <span v-else>-</span>
          </Descriptions.Item>
        </Descriptions>

        <div v-if="detailRecord.channel_offers?.length > 1" class="mt-4">
          <h4 class="mb-2 text-sm font-semibold">同场次多渠道报价</h4>
          <Table
            :columns="[
              { title: '销售渠道', dataIndex: 'source', width: 120 },
              { title: '演出标题', dataIndex: 'title' },
              { title: '销售状态', dataIndex: 'status', width: 95 },
            ]"
            :data-source="detailRecord.channel_offers"
            :pagination="false"
            row-key="id"
            size="small"
          >
            <template #bodyCell="{ column, record }">
              <template v-if="column.dataIndex === 'source'">
                {{ SOURCE_LABELS[record.source] || record.source }}
              </template>
              <template v-else-if="column.dataIndex === 'status'">
                {{ SHOW_STATUS_LABELS[record.status] || record.status || '-' }}
              </template>
            </template>
          </Table>
        </div>
      </template>
    </Drawer>

    <!-- 编辑演出弹窗 -->
    <Modal
      v-model:open="editOpen"
      :confirm-loading="editSubmitting"
      ok-text="保存修改"
      title="编辑云端演出记录"
      @ok="handleEditSave"
    >
      <Form layout="vertical">
        <Form.Item label="演出标题">
          <Input v-model:value="editForm.title" />
        </Form.Item>
        <Form.Item label="演出大类">
          <Input v-model:value="editForm.category" />
        </Form.Item>
        <Form.Item label="城市">
          <Input v-model:value="editForm.city" />
        </Form.Item>
        <Form.Item label="场馆名称">
          <Input v-model:value="editForm.venue_name" />
        </Form.Item>
        <div class="grid grid-cols-2 gap-3">
          <Form.Item label="最低票价">
            <Input v-model:value="editForm.min_price" placeholder="如 80" />
          </Form.Item>
          <Form.Item label="最高票价">
            <Input v-model:value="editForm.max_price" placeholder="如 580" />
          </Form.Item>
        </div>
      </Form>
    </Modal>

    <!-- 导入客户本地历史库弹窗 -->
    <Modal
      v-model:open="importOpen"
      :confirm-loading="importUploading"
      ok-text="开始导入合并"
      title="导入客户本地历史数据库"
      width="560px"
      @ok="handleImportSqlite"
    >
      <div class="flex flex-col gap-4">
        <Alert
          description="上传客户本地留存的历史数据库文件（单文件最大 200 兆），系统将自动合并演出、原始详情与采集记录，保留原首采与确认时间，并按防劣化规则去重，不会用旧快照覆盖云端更完整的详情。"
          message="安全无损合并规则"
          show-icon
          type="info"
        />
        <Upload.Dragger
          :before-upload="beforeImportUpload"
          :file-list="importFileList"
          :max-count="1"
          accept=".sqlite3,.sqlite,.db"
          @remove="
            () => {
              importFileList = [];
            }
          "
        >
          <p class="text-sm font-medium">点击或拖拽客户本地数据库文件到此处</p>
          <p class="mt-1 text-xs text-gray-400">
            支持旧版桌面端生成的本地数据库文件，可安全重复导入
          </p>
        </Upload.Dragger>
        <Alert
          v-if="importResult?.summary"
          :description="`演出：新增 ${importResult.summary.shows_inserted} 条、更新 ${importResult.summary.shows_updated} 条、未变跳过 ${importResult.summary.shows_unchanged} 条、防劣化保留 ${importResult.summary.shows_protected} 条；原始详情写入 ${importResult.summary.raw_written} 条；采集记录新增 ${importResult.summary.runs_inserted} 条。`"
          message="历史数据库导入完成"
          show-icon
          type="success"
        />
      </div>
    </Modal>

    <!-- 精确范围清除确认弹窗 -->
    <Modal
      v-model:open="clearOpen"
      :confirm-loading="clearLoading"
      :ok-button-props="{ danger: true }"
      ok-text="确认清除"
      title="确认清除云端演出数据"
      @ok="confirmClear"
    >
      <Alert
        v-if="clearPreview"
        :description="`本次操作将影响 ${clearPreview.events} 场演出，实际删除 ${clearPreview.channel_rows} 条渠道演出记录及 ${clearPreview.raw_items} 条关联原始记录。清除后不可恢复。`"
        message="请核对实际影响范围"
        show-icon
        type="warning"
      />
    </Modal>
  </Page>
</template>
