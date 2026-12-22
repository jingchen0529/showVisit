<script lang="ts" setup>
import type { AdminMenuNode, AdminRoleItem } from '#/api/system';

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
  Space,
  Switch,
  Table,
  Tag,
  Tree,
} from 'ant-design-vue';

import {
  createAdminRoleApi,
  deleteAdminRoleApi,
  listAdminRolesApi,
  listMenuTreeForRolesApi,
  updateAdminRoleApi,
} from '#/api/system';
import { ROLE_TYPE_LABELS } from '#/utils/labels';

defineOptions({ name: 'SystemRole' });

const { hasAccessByCodes } = useAccess();

const loading = ref(false);
const roles = ref<AdminRoleItem[]>([]);
const menuTree = ref<AdminMenuNode[]>([]);
const keyword = ref('');

const NODE_PREFIX: Record<string, string> = {
  button: '【操作】',
  catalog: '【目录】',
  menu: '【页面】',
};

function convertTreeNodes(nodes: AdminMenuNode[]): any[] {
  return nodes.map((n) => ({
    children: n.children?.length ? convertTreeNodes(n.children) : undefined,
    key: n.id,
    title: `${NODE_PREFIX[n.type] || ''}${n.title}`,
  }));
}

const antTreeData = computed(() => convertTreeNodes(menuTree.value));

function collectAllMenuIds(nodes: AdminMenuNode[]): number[] {
  const out: number[] = [];
  for (const n of nodes) {
    out.push(n.id);
    if (n.children?.length) {
      out.push(...collectAllMenuIds(n.children));
    }
  }
  return out;
}

async function fetchAll() {
  loading.value = true;
  try {
    const [roleRes, tree] = await Promise.all([
      listAdminRolesApi({ keyword: keyword.value || undefined }),
      listMenuTreeForRolesApi(),
    ]);
    roles.value = roleRes.items;
    menuTree.value = tree;
  } finally {
    loading.value = false;
  }
}

const modalOpen = ref(false);
const modalSubmitting = ref(false);
const editingId = ref<null | number>(null);
const form = reactive({
  code: '',
  menuIds: [] as number[],
  name: '',
  remark: '',
  status: 1,
});

function openCreate() {
  editingId.value = null;
  form.code = '';
  form.name = '';
  form.remark = '';
  form.status = 1;
  form.menuIds = [];
  modalOpen.value = true;
}

function openEdit(record: AdminRoleItem) {
  editingId.value = record.id;
  form.code = record.code;
  form.name = record.name;
  form.remark = record.remark;
  form.status = record.status;
  form.menuIds = [...record.menuIds];
  modalOpen.value = true;
}

function onTreeCheck(checked: any) {
  const raw = Array.isArray(checked) ? checked : checked?.checked || [];
  form.menuIds = raw.map((x: any) => Number(x));
}

function selectAllPermissions() {
  form.menuIds = collectAllMenuIds(menuTree.value);
}

function clearAllPermissions() {
  form.menuIds = [];
}

async function handleSave() {
  if (!form.name.trim()) {
    message.warning('请输入角色名称');
    return;
  }
  modalSubmitting.value = true;
  try {
    if (editingId.value === null) {
      // 自动生成唯一内部编码，管理员无需手填英文标识
      const autoCode = `role_${Date.now().toString(36)}`;
      await createAdminRoleApi({
        code: autoCode,
        menuIds: form.menuIds,
        name: form.name.trim(),
        remark: form.remark,
        status: form.status,
      });
      message.success('角色已创建');
    } else {
      await updateAdminRoleApi(editingId.value, {
        menuIds: form.menuIds,
        name: form.name.trim(),
        remark: form.remark,
        status: form.status,
      });
      message.success('角色权限配置已更新');
    }
    modalOpen.value = false;
    await fetchAll();
  } finally {
    modalSubmitting.value = false;
  }
}

async function handleDelete(id: number) {
  await deleteAdminRoleApi(id);
  message.success('角色已删除');
  await fetchAll();
}

onMounted(fetchAll);
</script>

<template>
  <Page
    description="按岗位划分侧边栏菜单范围与按钮级操作权限，修改后实时生效"
    title="角色权限"
  >
    <template #extra>
      <Space>
        <Button @click="fetchAll">刷新</Button>
        <Button
          v-if="hasAccessByCodes(['system:role:create'])"
          type="primary"
          @click="openCreate"
        >
          新增角色
        </Button>
      </Space>
    </template>

    <Card>
      <div class="mb-4 flex items-center gap-3">
        <Input
          v-model:value="keyword"
          allow-clear
          class="w-60"
          placeholder="搜索角色名称"
          @press-enter="fetchAll"
        />
        <Button type="primary" @click="fetchAll">查询</Button>
      </div>

      <Table
        :columns="[
          { title: '编号', dataIndex: 'id', width: 72 },
          { title: '角色名称', dataIndex: 'name', width: 170 },
          { title: '角色类型', dataIndex: 'code', width: 160 },
          { title: '状态', dataIndex: 'status', width: 90 },
          { title: '关联管理员', dataIndex: 'userCount', width: 110 },
          { title: '已授权限', dataIndex: 'menuCount', width: 120 },
          { title: '职责说明', dataIndex: 'remark' },
          { title: '操作', dataIndex: 'actions', width: 180 },
        ]"
        :data-source="roles"
        :loading="loading"
        :pagination="false"
        row-key="id"
        size="middle"
      >
        <template #bodyCell="{ column, record }">
          <template v-if="column.dataIndex === 'name'">
            <span class="font-medium">{{ record.name }}</span>
          </template>
          <template v-else-if="column.dataIndex === 'code'">
            <Tag :color="ROLE_TYPE_LABELS[record.code]?.color || 'default'">
              {{ ROLE_TYPE_LABELS[record.code]?.label || '自定义角色' }}
            </Tag>
          </template>
          <template v-else-if="column.dataIndex === 'status'">
            <Tag :color="record.status === 1 ? 'green' : 'red'">
              {{ record.status === 1 ? '启用' : '禁用' }}
            </Tag>
          </template>
          <template v-else-if="column.dataIndex === 'userCount'">
            <span>{{ record.userCount ?? 0 }} 人</span>
          </template>
          <template v-else-if="column.dataIndex === 'menuCount'">
            <Tag color="blue">{{ record.menuIds?.length ?? 0 }} 项权限</Tag>
          </template>
          <template v-else-if="column.dataIndex === 'actions'">
            <Space size="small">
              <Button
                v-if="hasAccessByCodes(['system:role:edit'])"
                size="small"
                type="link"
                @click="openEdit(record as AdminRoleItem)"
              >
                分配权限
              </Button>
              <Popconfirm
                v-if="
                  hasAccessByCodes(['system:role:delete']) &&
                  record.code !== 'super_admin'
                "
                title="确认删除该角色？"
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
      :title="editingId === null ? '新增角色并分配权限' : '编辑角色与权限范围'"
      width="600px"
      @ok="handleSave"
    >
      <Form layout="vertical">
        <div class="grid grid-cols-2 gap-3">
          <Form.Item label="角色名称" required>
            <Input
              v-model:value="form.name"
              placeholder="例如：数据审核员、区域运营"
            />
          </Form.Item>
          <Form.Item label="启用状态">
            <Switch
              :checked="form.status === 1"
              :disabled="form.code === 'super_admin'"
              checked-children="启用"
              un-checked-children="禁用"
              @change="(v: any) => (form.status = v ? 1 : 0)"
            />
          </Form.Item>
        </div>
        <Form.Item label="职责说明">
          <Input
            v-model:value="form.remark"
            placeholder="选填：简要描述该岗位的业务职责"
          />
        </Form.Item>
        <Form.Item>
          <template #label>
            <div class="flex w-full items-center justify-between gap-4">
              <span>可访问菜单与操作权限（已选 {{ form.menuIds.length }} 项）</span>
              <Space size="small">
                <Button size="small" type="link" @click="selectAllPermissions">
                  全选
                </Button>
                <Button size="small" type="link" @click="clearAllPermissions">
                  清空
                </Button>
              </Space>
            </div>
          </template>
          <div class="max-h-80 overflow-y-auto rounded-lg border border-gray-200 p-3 dark:border-gray-700">
            <Tree
              :check-strictly="true"
              :checked-keys="{ checked: form.menuIds, halfChecked: [] }"
              :default-expand-all="true"
              :tree-data="antTreeData"
              checkable
              @check="onTreeCheck"
            />
          </div>
        </Form.Item>
      </Form>
    </Modal>
  </Page>
</template>
