<script lang="ts" setup>
import type { LicenseEventItem, LicenseItem } from '#/api/license';

import { onMounted, reactive, ref } from 'vue';

import { useAccess } from '@vben/access';
import { Page } from '@vben/common-ui';

import {
  Alert,
  Button,
  Card,
  DatePicker,
  Drawer,
  Form,
  Input,
  InputNumber,
  message,
  Modal,
  Select,
  Space,
  Table,
  Tag,
} from 'ant-design-vue';

import {
  batchCreateLicensesApi,
  listLicenseEventsApi,
  listLicensesApi,
  revokeLicenseApi,
  toggleLicenseStatusApi,
  updateLicenseMetaApi,
} from '#/api/license';
import {
  fmtDateTime,
  LICENSE_EVENT_META,
  LICENSE_STATUS_META,
} from '#/utils/labels';

defineOptions({ name: 'LicenseList' });

const { hasAccessByCodes } = useAccess();

const loading = ref(false);
const items = ref<LicenseItem[]>([]);
const total = ref(0);

const query = reactive({
  keyword: '',
  page: 1,
  pageSize: 20,
  status: undefined as string | undefined,
});

async function fetchList() {
  loading.value = true;
  try {
    const res = await listLicensesApi({
      keyword: query.keyword || undefined,
      page: query.page,
      pageSize: query.pageSize,
      status: query.status,
    });
    items.value = res.items;
    total.value = res.total;
  } finally {
    loading.value = false;
  }
}

function resetSearch() {
  query.keyword = '';
  query.status = undefined;
  query.page = 1;
  fetchList();
}

// --- 签发新密钥弹窗 ---
const createOpen = ref(false);
const createSubmitting = ref(false);
const createForm = reactive({
  count: 1,
  expiresAt: '' as string,
  label: '',
  remark: '',
});

const issuedKeysOpen = ref(false);
const issuedKeys = ref<LicenseItem[]>([]);

async function handleCreate() {
  createSubmitting.value = true;
  try {
    const res = await batchCreateLicensesApi({
      count: createForm.count,
      expiresAt: createForm.expiresAt ? createForm.expiresAt.trim() : null,
      label: createForm.label,
      remark: createForm.remark,
    });
    createOpen.value = false;
    issuedKeys.value = res.items;
    issuedKeysOpen.value = true;
    createForm.count = 1;
    createForm.label = '';
    createForm.remark = '';
    createForm.expiresAt = '';
    await fetchList();
  } finally {
    createSubmitting.value = false;
  }
}

async function copyText(text: string, tip = '已复制到剪贴板') {
  try {
    await navigator.clipboard.writeText(text);
    message.success(tip);
  } catch {
    message.warning('复制失败，请手动选中复制');
  }
}

function downloadIssuedKeys() {
  const lines = [
    '密钥明文,标签,到期时间,备注',
    ...issuedKeys.value.map(
      (k) =>
        `${k.plaintextKey || ''},${k.label || ''},${k.expiresAt || '长期有效'},${k.remark || ''}`,
    ),
  ];
  const blob = new Blob([`\uFEFF${lines.join('\n')}`], {
    type: 'text/csv;charset=utf-8',
  });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = `桌面端授权密钥-${Date.now()}.csv`;
  a.click();
  URL.revokeObjectURL(url);
}

// --- 编辑备注 / 有效期弹窗（不提供任何设备解绑字段） ---
const editOpen = ref(false);
const editSubmitting = ref(false);
const editForm = reactive({
  expiresAt: '' as string,
  id: 0,
  keyMask: '',
  label: '',
  remark: '',
});

function openEdit(record: LicenseItem) {
  editForm.id = record.id;
  editForm.keyMask = record.keyMask;
  editForm.label = record.label || '';
  editForm.remark = record.remark || '';
  editForm.expiresAt = record.expiresAt ? record.expiresAt.slice(0, 19) : '';
  editOpen.value = true;
}

async function handleEditSave() {
  editSubmitting.value = true;
  try {
    await updateLicenseMetaApi(editForm.id, {
      expiresAt: editForm.expiresAt ? editForm.expiresAt.trim() : null,
      label: editForm.label,
      remark: editForm.remark,
    });
    message.success('密钥备注与有效期已更新');
    editOpen.value = false;
    await fetchList();
  } finally {
    editSubmitting.value = false;
  }
}

// --- 停用/恢复 ---
async function handleToggle(record: LicenseItem) {
  const enable = record.status === 'disabled';
  await toggleLicenseStatusApi(record.id, {
    enabled: enable,
    reason: enable ? '管理员恢复启用' : '管理员停用密钥',
  });
  message.success(enable ? '密钥已恢复启用' : '密钥已停用（绑定设备保持锁定）');
  await fetchList();
}

// --- 永久吊销弹窗 ---
const revokeOpen = ref(false);
const revokeSubmitting = ref(false);
const revokeTarget = ref<LicenseItem | null>(null);
const revokeReason = ref('');

function openRevoke(record: LicenseItem) {
  revokeTarget.value = record;
  revokeReason.value = '';
  revokeOpen.value = true;
}

async function handleRevokeConfirm() {
  if (!revokeTarget.value) return;
  revokeSubmitting.value = true;
  try {
    await revokeLicenseApi(revokeTarget.value.id, {
      reason: revokeReason.value || '管理员吊销换机',
    });
    message.success('密钥已永久吊销，如需换机请签发新密钥');
    revokeOpen.value = false;
    await fetchList();
  } finally {
    revokeSubmitting.value = false;
  }
}

// --- 审计事件抽屉 ---
const eventsOpen = ref(false);
const eventsLoading = ref(false);
const eventsTitle = ref('');
const eventsList = ref<LicenseEventItem[]>([]);

async function openEvents(record: LicenseItem) {
  eventsTitle.value = `授权记录 · ${record.keyMask}`;
  eventsOpen.value = true;
  eventsLoading.value = true;
  try {
    eventsList.value = await listLicenseEventsApi(record.id, 100);
  } finally {
    eventsLoading.value = false;
  }
}

onMounted(fetchList);
</script>

<template>
  <Page
    description="一机一密硬件指纹永久绑定：激活后由数据库底层锁定，不可解绑或跨设备使用"
    title="授权管理"
  >
    <template #extra>
      <Space>
        <Button @click="fetchList">刷新</Button>
        <Button
          v-if="hasAccessByCodes(['license:create'])"
          type="primary"
          @click="createOpen = true"
        >
          签发新密钥
        </Button>
      </Space>
    </template>

    <div class="flex flex-col gap-4">
      <Alert
        description="每个密钥首次在桌面端激活后将永久锁定该电脑的硬件指纹，系统不提供解绑功能。若客户更换电脑，请永久吊销旧密钥并重新签发新密钥。"
        message="一机一密不可解绑安全策略"
        show-icon
        type="warning"
      />

      <Card>
      <div class="mb-4 flex flex-wrap items-center gap-3">
        <Input
          v-model:value="query.keyword"
          allow-clear
          class="w-64"
          placeholder="搜索密钥、标签、设备名或地址"
          @press-enter="
            query.page = 1;
            fetchList();
          "
        />
        <Select
          v-model:value="query.status"
          allow-clear
          class="w-40"
          placeholder="密钥状态"
          :options="[
            { label: '未激活', value: 'unused' },
            { label: '已永久绑定', value: 'bound' },
            { label: '已停用', value: 'disabled' },
            { label: '已永久吊销', value: 'revoked' },
            { label: '已过期', value: 'expired' },
          ]"
        />
        <Button
          type="primary"
          @click="
            query.page = 1;
            fetchList();
          "
        >
          查询
        </Button>
        <Button @click="resetSearch">重置</Button>
      </div>

      <Table
        :columns="[
          { title: '编号', dataIndex: 'id', width: 70 },
          { title: '密钥掩码', dataIndex: 'keyMask', width: 210 },
          { title: '归属标签', dataIndex: 'label', width: 170 },
          { title: '状态', dataIndex: 'effectiveStatus', width: 110 },
          { title: '永久绑定设备', dataIndex: 'boundDeviceName', width: 230 },
          { title: '最近在线与地址', dataIndex: 'lastSeenAt', width: 175 },
          { title: '有效期至', dataIndex: 'expiresAt', width: 165 },
          { title: '操作', dataIndex: 'actions', fixed: 'right', width: 235 },
        ]"
        :data-source="items"
        :loading="loading"
        :pagination="{
          current: query.page,
          pageSize: query.pageSize,
          total,
          showTotal: (t: number) => `共 ${t} 条密钥`,
          onChange: (p: number, ps: number) => {
            query.page = p;
            query.pageSize = ps;
            fetchList();
          },
        }"
        :scroll="{ x: 1320 }"
        row-key="id"
        size="middle"
      >
        <template #bodyCell="{ column, record }">
          <template v-if="column.dataIndex === 'keyMask'">
            <div class="font-mono text-xs font-semibold">
              {{ record.keyMask }}
            </div>
            <div class="text-[11px] text-gray-400">
              签发于 {{ fmtDateTime(record.createdAt) }}
            </div>
          </template>

          <template v-else-if="column.dataIndex === 'label'">
            <div class="font-medium">{{ record.label || '-' }}</div>
            <div v-if="record.remark" class="truncate text-xs text-gray-400">
              {{ record.remark }}
            </div>
          </template>

          <template v-else-if="column.dataIndex === 'effectiveStatus'">
            <Tag :color="LICENSE_STATUS_META[record.effectiveStatus]?.color || 'default'">
              {{
                LICENSE_STATUS_META[record.effectiveStatus]?.label ||
                record.effectiveStatus
              }}
            </Tag>
          </template>

          <template v-else-if="column.dataIndex === 'boundDeviceName'">
            <template v-if="record.boundDeviceFingerprint">
              <div class="text-xs font-medium">
                {{ record.boundDeviceName || '未知设备' }}
              </div>
              <div class="flex items-center gap-1 font-mono text-[11px] text-gray-500">
                <span>{{ record.boundDeviceFingerprint.slice(0, 16) }}…</span>
                <Button
                  size="small"
                  type="link"
                  @click="copyText(record.boundDeviceFingerprint, '已复制硬件指纹')"
                >
                  复制
                </Button>
              </div>
            </template>
            <span v-else class="text-xs text-gray-400">尚未激活绑定</span>
          </template>

          <template v-else-if="column.dataIndex === 'lastSeenAt'">
            <div class="text-xs">{{ fmtDateTime(record.lastSeenAt) }}</div>
            <div class="text-[11px] text-gray-400">
              {{ record.lastIp || '-' }}
            </div>
          </template>

          <template v-else-if="column.dataIndex === 'expiresAt'">
            <span class="text-xs">
              {{ record.expiresAt ? fmtDateTime(record.expiresAt) : '长期有效' }}
            </span>
          </template>

          <template v-else-if="column.dataIndex === 'actions'">
            <Space size="small" wrap>
              <Button
                size="small"
                type="link"
                @click="openEvents(record as LicenseItem)"
              >
                记录
              </Button>
              <Button
                v-if="hasAccessByCodes(['license:toggle']) && record.status !== 'revoked'"
                size="small"
                type="link"
                @click="openEdit(record as LicenseItem)"
              >
                编辑
              </Button>
              <Button
                v-if="hasAccessByCodes(['license:toggle']) && record.status !== 'revoked'"
                size="small"
                type="link"
                @click="handleToggle(record as LicenseItem)"
              >
                {{ record.status === 'disabled' ? '恢复' : '停用' }}
              </Button>
              <Button
                v-if="hasAccessByCodes(['license:revoke']) && record.status !== 'revoked'"
                danger
                size="small"
                type="link"
                @click="openRevoke(record as LicenseItem)"
              >
                吊销
              </Button>
            </Space>
          </template>
        </template>
      </Table>
      </Card>
    </div>

    <!-- 批量签发密钥弹窗 -->
    <Modal
      v-model:open="createOpen"
      :confirm-loading="createSubmitting"
      ok-text="立即签发"
      title="签发桌面端授权密钥"
      @ok="handleCreate"
    >
      <Form layout="vertical">
        <Form.Item label="签发数量（单次最多 200 个）">
          <InputNumber
            v-model:value="createForm.count"
            :max="200"
            :min="1"
            class="w-full"
          />
        </Form.Item>
        <Form.Item label="归属标签（客户或团队名称）">
          <Input
            v-model:value="createForm.label"
            placeholder="例如：北京运营组"
          />
        </Form.Item>
        <Form.Item label="有效期截止（留空表示长期有效）">
          <DatePicker
            v-model:value="createForm.expiresAt"
            class="w-full"
            placeholder="选择到期时间，留空为长期有效"
            show-time
            value-format="YYYY-MM-DDTHH:mm:ss"
          />
        </Form.Item>
        <Form.Item label="备注说明">
          <Input.TextArea
            v-model:value="createForm.remark"
            :rows="2"
            placeholder="选填：记录发放对象或用途"
          />
        </Form.Item>
      </Form>
    </Modal>

    <!-- 一次性明文交付弹窗 -->
    <Modal
      v-model:open="issuedKeysOpen"
      :footer="null"
      title="新密钥签发成功（明文仅展示这一次）"
      width="640px"
    >
      <div class="flex flex-col gap-4">
        <Alert
          description="系统仅保存密钥加密摘要，关闭本窗口后无法再次查看完整明文。请立即复制或导出妥善保存。"
          message="请立即保存以下明文密钥"
          show-icon
          type="info"
        />
        <div class="flex justify-end gap-2">
          <Button
            @click="
              copyText(
                issuedKeys.map((k) => k.plaintextKey).join('\n'),
                '已复制全部明文密钥',
              )
            "
          >
            复制全部
          </Button>
          <Button type="primary" @click="downloadIssuedKeys">导出清单</Button>
        </div>
        <div class="max-h-72 space-y-2 overflow-y-auto">
          <div
            v-for="k in issuedKeys"
            :key="k.id"
            class="flex items-center justify-between rounded border border-gray-200 px-3 py-2 dark:border-gray-700"
          >
            <div>
              <div class="font-mono text-sm font-bold">{{ k.plaintextKey }}</div>
              <div class="text-xs text-gray-400">
                {{ k.label || '无标签' }} ·
                {{ k.expiresAt ? `至 ${fmtDateTime(k.expiresAt)}` : '长期有效' }}
              </div>
            </div>
            <Button
              size="small"
              @click="copyText(k.plaintextKey || '', '已复制密钥')"
            >
              复制
            </Button>
          </div>
        </div>
      </div>
    </Modal>

    <!-- 编辑备注/有效期 -->
    <Modal
      v-model:open="editOpen"
      :confirm-loading="editSubmitting"
      ok-text="保存"
      title="编辑密钥备注与有效期"
      @ok="handleEditSave"
    >
      <Form layout="vertical">
        <Form.Item label="密钥掩码">
          <Input :value="editForm.keyMask" disabled />
        </Form.Item>
        <Form.Item label="归属标签">
          <Input v-model:value="editForm.label" />
        </Form.Item>
        <Form.Item label="有效期截止（留空为长期有效）">
          <DatePicker
            v-model:value="editForm.expiresAt"
            class="w-full"
            placeholder="选择到期时间，留空为长期有效"
            show-time
            value-format="YYYY-MM-DDTHH:mm:ss"
          />
        </Form.Item>
        <Form.Item label="备注说明">
          <Input.TextArea v-model:value="editForm.remark" :rows="2" />
        </Form.Item>
      </Form>
    </Modal>

    <!-- 永久吊销确认 -->
    <Modal
      v-model:open="revokeOpen"
      :confirm-loading="revokeSubmitting"
      :ok-button-props="{ danger: true }"
      ok-text="确认永久吊销"
      title="确认永久吊销密钥"
      @ok="handleRevokeConfirm"
    >
      <div class="flex flex-col gap-4">
        <Alert
          description="吊销操作不可撤销，被吊销的桌面端将在下一次请求时立即锁定。若用户需换机，请吊销后签发全新密钥。"
          :message="`即将永久吊销：${revokeTarget?.keyMask || ''}`"
          show-icon
          type="error"
        />
        <Form layout="vertical">
          <Form.Item label="吊销原因">
            <Input
              v-model:value="revokeReason"
              placeholder="例如：人员变动、电脑更换重签"
            />
          </Form.Item>
        </Form>
      </div>
    </Modal>

    <!-- 授权事件日志抽屉 -->
    <Drawer v-model:open="eventsOpen" :title="eventsTitle" width="680">
      <Table
        :columns="[
          { title: '发生时间', dataIndex: 'createdAt', width: 165 },
          { title: '事件类型', dataIndex: 'eventType', width: 140 },
          { title: '设备与地址', dataIndex: 'deviceName', width: 155 },
          { title: '说明', dataIndex: 'message' },
        ]"
        :data-source="eventsList"
        :loading="eventsLoading"
        :locale="{ emptyText: '暂无授权使用记录' }"
        :pagination="false"
        row-key="id"
        size="small"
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
          <template v-else-if="column.dataIndex === 'deviceName'">
            <div class="text-xs">{{ record.deviceName || '-' }}</div>
            <div class="text-[11px] text-gray-400">
              {{ record.ip || '-' }}
            </div>
          </template>
        </template>
      </Table>
    </Drawer>
  </Page>
</template>
