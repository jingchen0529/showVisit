<script lang="ts" setup>
import type { AdminMenuNode } from '#/api/system';

import { computed, onMounted, reactive, ref } from 'vue';

import { useAccess } from '@vben/access';
import { Page } from '@vben/common-ui';
import { IconifyIcon } from '@vben/icons';

import {
  Button,
  Card,
  Collapse,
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
  TreeSelect,
} from 'ant-design-vue';

import {
  createAdminMenuApi,
  deleteAdminMenuApi,
  listMenuTreeApi,
  updateAdminMenuApi,
} from '#/api/system';
import {
  MENU_COMPONENT_LABELS,
  MENU_ICON_OPTIONS,
  MENU_PAGE_PRESETS,
} from '#/utils/labels';

defineOptions({ name: 'SystemMenu' });

const { hasAccessByCodes } = useAccess();

const loading = ref(false);
const tree = ref<AdminMenuNode[]>([]);

const TYPE_META: Record<string, { color: string; label: string }> = {
  button: { color: 'orange', label: '操作按钮' },
  catalog: { color: 'purple', label: '导航目录' },
  menu: { color: 'blue', label: '功能页面' },
};

function toTreeSelect(nodes: AdminMenuNode[]): any[] {
  return nodes
    .filter((n) => n.type !== 'button')
    .map((n) => ({
      children: n.children?.length ? toTreeSelect(n.children) : undefined,
      title: `${n.title}（${TYPE_META[n.type]?.label || '节点'}）`,
      value: n.id,
    }));
}

const parentSelectData = computed(() => toTreeSelect(tree.value));

async function fetchMenus() {
  loading.value = true;
  try {
    tree.value = await listMenuTreeApi();
  } finally {
    loading.value = false;
  }
}

const modalOpen = ref(false);
const modalSubmitting = ref(false);
const editingId = ref<null | number>(null);
const advancedKeys = ref<string[]>([]);

const form = reactive({
  authCode: '',
  component: '',
  hidden: false,
  icon: 'lucide:layout-dashboard',
  keepAlive: true,
  name: '',
  parentId: undefined as number | undefined,
  path: '',
  redirect: '',
  sortOrder: 10,
  status: 1,
  title: '',
  type: 'menu' as 'button' | 'catalog' | 'menu',
});

function openCreate(parentId?: number) {
  editingId.value = null;
  advancedKeys.value = [];
  form.parentId = parentId;
  form.type = parentId ? 'menu' : 'catalog';
  form.name = '';
  form.title = '';
  form.path = '';
  form.component = parentId ? '' : 'BasicLayout';
  form.redirect = '';
  form.icon = parentId ? 'lucide:database' : 'lucide:layout-dashboard';
  form.authCode = '';
  form.sortOrder = 10;
  form.status = 1;
  form.hidden = false;
  form.keepAlive = true;
  modalOpen.value = true;
}

function openEdit(record: AdminMenuNode) {
  editingId.value = record.id;
  advancedKeys.value = [];
  form.parentId = record.parentId ?? undefined;
  form.type = record.type;
  form.name = record.name;
  form.title = record.title;
  form.path = record.path;
  form.component = record.component;
  form.redirect = record.redirect;
  form.icon = record.icon;
  form.authCode = record.authCode;
  form.sortOrder = record.sortOrder;
  form.status = record.status;
  form.hidden = record.hidden;
  form.keepAlive = record.keepAlive;
  modalOpen.value = true;
}

function handlePresetSelect(componentPath: any) {
  const preset = MENU_PAGE_PRESETS.find((p) => p.component === componentPath);
  if (preset) {
    form.component = preset.component;
    if (!form.path) form.path = preset.path;
    if (!form.title) form.title = preset.label.replace(/页$/, '');
  }
}

async function handleSave() {
  if (!form.title.trim()) {
    message.warning('请输入菜单显示名称');
    return;
  }
  modalSubmitting.value = true;
  try {
    const autoName =
      form.name.trim() || `Menu_${Date.now().toString(36).toUpperCase()}`;
    const payload = {
      authCode: form.authCode.trim(),
      component:
        form.type === 'catalog'
          ? 'BasicLayout'
          : form.type === 'button'
            ? ''
            : form.component.trim(),
      hidden: form.hidden,
      icon: form.type === 'button' ? '' : form.icon.trim(),
      keepAlive: form.keepAlive,
      name: autoName,
      parentId: form.parentId ?? null,
      path: form.type === 'button' ? '' : form.path.trim(),
      redirect: form.redirect.trim(),
      sortOrder: form.sortOrder,
      status: form.status,
      title: form.title.trim(),
      type: form.type,
    };
    if (editingId.value === null) {
      await createAdminMenuApi(payload);
      message.success('菜单节点已新增');
    } else {
      await updateAdminMenuApi(editingId.value, payload);
      message.success('菜单配置已更新，刷新页面后侧边栏同步生效');
    }
    modalOpen.value = false;
    await fetchMenus();
  } finally {
    modalSubmitting.value = false;
  }
}

async function handleDelete(id: number) {
  await deleteAdminMenuApi(id);
  message.success('菜单节点已删除');
  await fetchMenus();
}

onMounted(fetchMenus);
</script>

<template>
  <Page
    description="维护后台侧边栏导航结构、显示顺序、隐藏策略与按钮级功能权限"
    title="菜单管理"
  >
    <template #extra>
      <Space>
        <Button @click="fetchMenus">刷新</Button>
        <Button
          v-if="hasAccessByCodes(['system:menu:create'])"
          type="primary"
          @click="openCreate()"
        >
          新增菜单
        </Button>
      </Space>
    </template>

    <Card>
      <Table
        :columns="[
          { title: '菜单名称', dataIndex: 'title', width: 220 },
          { title: '类型', dataIndex: 'type', width: 110 },
          { title: '图标', dataIndex: 'icon', width: 70 },
          { title: '对应功能模块', dataIndex: 'component', width: 170 },
          { title: '排序', dataIndex: 'sortOrder', width: 80 },
          { title: '导航显示', dataIndex: 'hidden', width: 100 },
          { title: '启用状态', dataIndex: 'status', width: 100 },
          { title: '操作', dataIndex: 'actions', fixed: 'right', width: 210 },
        ]"
        :data-source="tree"
        :default-expand-all-rows="true"
        :loading="loading"
        :pagination="false"
        row-key="id"
        size="middle"
      >
        <template #bodyCell="{ column, record }">
          <template v-if="column.dataIndex === 'title'">
            <span class="font-medium">{{ record.title }}</span>
          </template>
          <template v-else-if="column.dataIndex === 'type'">
            <Tag :color="TYPE_META[record.type]?.color || 'default'">
              {{ TYPE_META[record.type]?.label || record.type }}
            </Tag>
          </template>
          <template v-else-if="column.dataIndex === 'icon'">
            <IconifyIcon
              v-if="record.icon"
              :icon="record.icon"
              class="size-4 text-gray-600"
            />
            <span v-else class="text-gray-300">-</span>
          </template>
          <template v-else-if="column.dataIndex === 'component'">
            <span class="text-xs text-gray-600">
              {{
                record.type === 'button'
                  ? '按钮操作权限'
                  : MENU_COMPONENT_LABELS[record.component] || '自定义模块'
              }}
            </span>
          </template>
          <template v-else-if="column.dataIndex === 'hidden'">
            <Tag v-if="record.type === 'button'" color="default">不适用</Tag>
            <Tag v-else :color="record.hidden ? 'default' : 'cyan'">
              {{ record.hidden ? '已隐藏' : '侧栏显示' }}
            </Tag>
          </template>
          <template v-else-if="column.dataIndex === 'status'">
            <Tag :color="record.status === 1 ? 'green' : 'red'">
              {{ record.status === 1 ? '启用' : '停用' }}
            </Tag>
          </template>
          <template v-else-if="column.dataIndex === 'actions'">
            <Space size="small">
              <Button
                v-if="
                  hasAccessByCodes(['system:menu:create']) &&
                  record.type !== 'button'
                "
                size="small"
                type="link"
                @click="openCreate(record.id)"
              >
                新增子项
              </Button>
              <Button
                v-if="hasAccessByCodes(['system:menu:edit'])"
                size="small"
                type="link"
                @click="openEdit(record as AdminMenuNode)"
              >
                编辑
              </Button>
              <Popconfirm
                v-if="hasAccessByCodes(['system:menu:delete'])"
                title="删除该节点将同步移除下级子节点，确认删除？"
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
      :title="editingId === null ? '新增菜单节点' : '编辑菜单节点'"
      width="580px"
      @ok="handleSave"
    >
      <Form layout="vertical">
        <div class="grid grid-cols-2 gap-3">
          <Form.Item label="上级菜单">
            <TreeSelect
              v-model:value="form.parentId"
              :tree-data="parentSelectData"
              allow-clear
              placeholder="留空表示顶级菜单"
              tree-default-expand-all
            />
          </Form.Item>
          <Form.Item label="节点类型" required>
            <Select
              v-model:value="form.type"
              :options="[
                { label: '导航目录', value: 'catalog' },
                { label: '功能页面', value: 'menu' },
                { label: '操作按钮', value: 'button' },
              ]"
            />
          </Form.Item>
        </div>

        <div class="grid grid-cols-2 gap-3">
          <Form.Item label="显示名称" required>
            <Input v-model:value="form.title" placeholder="例如：演出管理" />
          </Form.Item>
          <Form.Item v-if="form.type !== 'button'" label="导航图标">
            <Select
              v-model:value="form.icon"
              allow-clear
              placeholder="请选择图标"
              :options="MENU_ICON_OPTIONS"
            />
          </Form.Item>
        </div>

        <Form.Item v-if="form.type === 'menu'" label="绑定功能页面">
          <Select
            :value="form.component || undefined"
            allow-clear
            placeholder="选择对应的后台业务页面"
            :options="
              MENU_PAGE_PRESETS.map((p) => ({
                label: p.label,
                value: p.component,
              }))
            "
            @change="handlePresetSelect"
          />
        </Form.Item>

        <div class="grid grid-cols-4 gap-3">
          <Form.Item label="排序权重">
            <InputNumber v-model:value="form.sortOrder" class="w-full" />
          </Form.Item>
          <Form.Item label="启用状态">
            <Switch
              :checked="form.status === 1"
              checked-children="启用"
              un-checked-children="停用"
              @change="(v: any) => (form.status = v ? 1 : 0)"
            />
          </Form.Item>
          <Form.Item v-if="form.type !== 'button'" label="隐藏菜单">
            <Switch
              v-model:checked="form.hidden"
              checked-children="隐藏"
              un-checked-children="显示"
            />
          </Form.Item>
          <Form.Item v-if="form.type === 'menu'" label="页面缓存">
            <Switch
              v-model:checked="form.keepAlive"
              checked-children="开启"
              un-checked-children="关闭"
            />
          </Form.Item>
        </div>

        <Collapse v-model:active-key="advancedKeys" ghost size="small">
          <Collapse.Panel key="adv" header="高级配置（仅开发扩展新页面时修改）">
            <div class="grid grid-cols-2 gap-3">
              <Form.Item label="访问地址">
                <Input v-model:value="form.path" placeholder="如：/ticket/shows" />
              </Form.Item>
              <Form.Item label="权限标识">
                <Input v-model:value="form.authCode" placeholder="用于后端接口鉴权" />
              </Form.Item>
            </div>
          </Collapse.Panel>
        </Collapse>
      </Form>
    </Modal>
  </Page>
</template>
