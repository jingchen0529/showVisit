<script lang="ts" setup>
import type { AdminUserItem } from '#/api/system';

import { computed, onMounted, reactive, ref } from 'vue';

import { useAccess } from '@vben/access';
import { Page } from '@vben/common-ui';

import {
  Button,
  Card,
  Form,
  Input,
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
  createAdminUserApi,
  deleteAdminUserApi,
  listAdminUsersApi,
  listRoleOptionsApi,
  resetAdminPasswordApi,
  updateAdminUserApi,
} from '#/api/system';
import { fmtDateTime } from '#/utils/labels';

defineOptions({ name: 'SystemUser' });

const { hasAccessByCodes } = useAccess();

const loading = ref(false);
const items = ref<AdminUserItem[]>([]);
const total = ref(0);
const roleOptions = ref<
  Array<{ code: string; id: number; name: string; status: number }>
>([]);

const query = reactive({
  keyword: '',
  page: 1,
  pageSize: 20,
  status: undefined as number | undefined,
});

const enabledCount = computed(
  () => items.value.filter((u) => u.status === 1).length,
);

async function fetchUsers() {
  loading.value = true;
  try {
    const res = await listAdminUsersApi({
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

async function fetchRoles() {
  roleOptions.value = await listRoleOptionsApi();
}

function resetSearch() {
  query.keyword = '';
  query.status = undefined;
  query.page = 1;
  fetchUsers();
}

// --- 新增 / 编辑管理员 ---
const modalOpen = ref(false);
const modalSubmitting = ref(false);
const editingId = ref<null | number>(null);
const form = reactive({
  email: '',
  isSuperuser: false,
  password: '',
  phone: '',
  realName: '',
  remark: '',
  roleIds: [] as number[],
  status: 1,
  username: '',
});

function openCreate() {
  editingId.value = null;
  form.username = '';
  form.password = '';
  form.realName = '';
  form.email = '';
  form.phone = '';
  form.status = 1;
  form.isSuperuser = false;
  form.remark = '';
  form.roleIds = [];
  modalOpen.value = true;
}

function openEdit(record: AdminUserItem) {
  editingId.value = record.id;
  form.username = record.username;
  form.password = '';
  form.realName = record.realName;
  form.email = record.email;
  form.phone = record.phone;
  form.status = record.status;
  form.isSuperuser = record.isSuperuser;
  form.remark = record.remark;
  form.roleIds = [...record.roleIds];
  modalOpen.value = true;
}

async function handleSave() {
  if (!form.username.trim()) {
    message.warning('请输入登录账号');
    return;
  }
  if (editingId.value === null && form.password.length < 6) {
    message.warning('初始密码长度至少为 6 位');
    return;
  }
  modalSubmitting.value = true;
  try {
    if (editingId.value === null) {
      await createAdminUserApi({
        email: form.email,
        isSuperuser: form.isSuperuser,
        password: form.password,
        phone: form.phone,
        realName: form.realName,
        remark: form.remark,
        roleIds: form.roleIds,
        status: form.status,
        username: form.username,
      });
      message.success('管理员已创建');
    } else {
      await updateAdminUserApi(editingId.value, {
        email: form.email,
        isSuperuser: form.isSuperuser,
        phone: form.phone,
        realName: form.realName,
        remark: form.remark,
        roleIds: form.roleIds,
        status: form.status,
      });
      message.success('管理员信息已更新');
    }
    modalOpen.value = false;
    await fetchUsers();
  } finally {
    modalSubmitting.value = false;
  }
}

// --- 重置密码 ---
const pwdOpen = ref(false);
const pwdSubmitting = ref(false);
const pwdTarget = ref<AdminUserItem | null>(null);
const newPassword = ref('');

function openResetPwd(record: AdminUserItem) {
  pwdTarget.value = record;
  newPassword.value = '';
  pwdOpen.value = true;
}

async function handleResetPwd() {
  if (!pwdTarget.value) return;
  if (newPassword.value.length < 6) {
    message.warning('新密码长度至少为 6 位');
    return;
  }
  pwdSubmitting.value = true;
  try {
    await resetAdminPasswordApi(pwdTarget.value.id, newPassword.value);
    message.success('登录密码重置成功');
    pwdOpen.value = false;
  } finally {
    pwdSubmitting.value = false;
  }
}

async function handleDelete(id: number) {
  await deleteAdminUserApi(id);
  message.success('管理员已删除');
  await fetchUsers();
}

onMounted(async () => {
  await Promise.all([fetchRoles(), fetchUsers()]);
});
</script>

<template>
  <Page
    description="统一管理后台操作账号、岗位角色分配、启停状态与密码安全"
    title="管理员"
  >
    <template #extra>
      <Space>
        <Tag color="blue">共 {{ total }} 位</Tag>
        <Tag color="green">当前页启用 {{ enabledCount }} 位</Tag>
        <Button @click="fetchUsers">刷新</Button>
        <Button
          v-if="hasAccessByCodes(['system:user:create'])"
          type="primary"
          @click="openCreate"
        >
          新增管理员
        </Button>
      </Space>
    </template>

    <Card>
      <div class="mb-4 flex flex-wrap items-center gap-3">
        <Input
          v-model:value="query.keyword"
          allow-clear
          class="w-64"
          placeholder="搜索账号、姓名、邮箱或手机号"
          @press-enter="
            query.page = 1;
            fetchUsers();
          "
        />
        <Select
          v-model:value="query.status"
          allow-clear
          class="w-32"
          placeholder="账号状态"
          :options="[
            { label: '启用', value: 1 },
            { label: '禁用', value: 0 },
          ]"
        />
        <Button
          type="primary"
          @click="
            query.page = 1;
            fetchUsers();
          "
        >
          查询
        </Button>
        <Button @click="resetSearch">重置</Button>
      </div>

      <Table
        :columns="[
          { title: '编号', dataIndex: 'id', width: 72 },
          { title: '登录账号', dataIndex: 'username', width: 160 },
          { title: '姓名', dataIndex: 'realName', width: 130 },
          { title: '所属角色', dataIndex: 'roleNames', width: 220 },
          { title: '状态', dataIndex: 'status', width: 90 },
          { title: '联系方式', dataIndex: 'email', width: 190 },
          { title: '最近登录', dataIndex: 'lastLoginAt', width: 170 },
          { title: '操作', dataIndex: 'actions', fixed: 'right', width: 210 },
        ]"
        :data-source="items"
        :loading="loading"
        :pagination="{
          current: query.page,
          pageSize: query.pageSize,
          total,
          showTotal: (t: number) => `共 ${t} 位管理员`,
          onChange: (p: number, ps: number) => {
            query.page = p;
            query.pageSize = ps;
            fetchUsers();
          },
        }"
        row-key="id"
        size="middle"
      >
        <template #bodyCell="{ column, record }">
          <template v-if="column.dataIndex === 'username'">
            <span class="font-medium">{{ record.username }}</span>
            <Tag v-if="record.isSuperuser" class="ml-1.5" color="gold">
              超级管理员
            </Tag>
          </template>
          <template v-else-if="column.dataIndex === 'roleNames'">
            <Space size="small" wrap>
              <Tag
                v-for="rname in record.roleNames"
                :key="rname"
                color="blue"
              >
                {{ rname }}
              </Tag>
              <span
                v-if="!record.roleNames?.length"
                class="text-xs text-gray-400"
              >
                未分配角色
              </span>
            </Space>
          </template>
          <template v-else-if="column.dataIndex === 'status'">
            <Tag :color="record.status === 1 ? 'green' : 'red'">
              {{ record.status === 1 ? '启用' : '禁用' }}
            </Tag>
          </template>
          <template v-else-if="column.dataIndex === 'email'">
            <div class="text-xs">{{ record.email || '-' }}</div>
            <div class="text-xs text-gray-400">{{ record.phone || '' }}</div>
          </template>
          <template v-else-if="column.dataIndex === 'lastLoginAt'">
            <span class="text-xs text-gray-600">
              {{ fmtDateTime(record.lastLoginAt) }}
            </span>
          </template>
          <template v-else-if="column.dataIndex === 'actions'">
            <Space size="small">
              <Button
                v-if="hasAccessByCodes(['system:user:edit'])"
                size="small"
                type="link"
                @click="openEdit(record as AdminUserItem)"
              >
                编辑
              </Button>
              <Button
                v-if="hasAccessByCodes(['system:user:reset_password'])"
                size="small"
                type="link"
                @click="openResetPwd(record as AdminUserItem)"
              >
                重置密码
              </Button>
              <Popconfirm
                v-if="
                  hasAccessByCodes(['system:user:delete']) && !record.isSuperuser
                "
                title="确认删除该管理员账号？"
                @confirm="handleDelete(record.id)"
              >
                <Button danger size="small" type="link">删除</Button>
              </Popconfirm>
            </Space>
          </template>
        </template>
      </Table>
    </Card>

    <Modal
      v-model:open="modalOpen"
      :confirm-loading="modalSubmitting"
      :title="editingId === null ? '新增管理员' : '编辑管理员'"
      @ok="handleSave"
    >
      <Form layout="vertical">
        <Form.Item label="登录账号" required>
          <Input
            v-model:value="form.username"
            :disabled="editingId !== null"
            placeholder="用于登录系统的账号名"
          />
        </Form.Item>
        <Form.Item v-if="editingId === null" label="初始密码" required>
          <Input.Password
            v-model:value="form.password"
            placeholder="请输入至少 6 位登录密码"
          />
        </Form.Item>
        <Form.Item label="真实姓名">
          <Input v-model:value="form.realName" placeholder="在后台显示的姓名" />
        </Form.Item>
        <Form.Item label="分配角色">
          <Select
            v-model:value="form.roleIds"
            mode="multiple"
            placeholder="请选择一个或多个角色"
            :options="
              roleOptions.map((r) => ({
                label: r.name,
                value: r.id,
              }))
            "
          />
        </Form.Item>
        <div class="grid grid-cols-2 gap-3">
          <Form.Item label="联系邮箱">
            <Input v-model:value="form.email" placeholder="选填" />
          </Form.Item>
          <Form.Item label="联系电话">
            <Input v-model:value="form.phone" placeholder="选填" />
          </Form.Item>
        </div>
        <div class="grid grid-cols-2 gap-3">
          <Form.Item label="账号状态">
            <Switch
              :checked="form.status === 1"
              checked-children="启用"
              un-checked-children="禁用"
              @change="(v: any) => (form.status = v ? 1 : 0)"
            />
          </Form.Item>
          <Form.Item label="超级管理员权限">
            <Switch
              v-model:checked="form.isSuperuser"
              checked-children="是"
              un-checked-children="否"
            />
          </Form.Item>
        </div>
        <Form.Item label="备注说明">
          <Input.TextArea
            v-model:value="form.remark"
            :rows="2"
            placeholder="选填：记录所属部门或职责说明"
          />
        </Form.Item>
      </Form>
    </Modal>

    <Modal
      v-model:open="pwdOpen"
      :confirm-loading="pwdSubmitting"
      :title="`重置密码 · ${pwdTarget?.realName || pwdTarget?.username || ''}`"
      @ok="handleResetPwd"
    >
      <Form layout="vertical">
        <Form.Item label="新登录密码" required>
          <Input.Password
            v-model:value="newPassword"
            placeholder="请输入至少 6 位新密码"
          />
        </Form.Item>
      </Form>
    </Modal>
  </Page>
</template>
