<script lang="ts" setup>
import { computed, reactive, ref, watch } from 'vue';

import { AuthenticationLoginExpiredModal } from '@vben/common-ui';
import { useWatermark } from '@vben/hooks';
import { BasicLayout, UserDropdown } from '@vben/layouts';
import { preferences, usePreferences } from '@vben/preferences';
import { useAccessStore, useUserStore } from '@vben/stores';

import { Descriptions, Form, Input, message, Modal, Tag } from 'ant-design-vue';

import { changePasswordApi } from '#/api/core/auth';
import { useAuthStore } from '#/store';
import LoginForm from '#/views/_core/authentication/login.vue';

const userStore = useUserStore();
const authStore = useAuthStore();
const accessStore = useAccessStore();
const { destroyWatermark, updateWatermark } = useWatermark();
const { isDark } = usePreferences();

const profileOpen = ref(false);
const pwdOpen = ref(false);
const pwdSubmitting = ref(false);
const pwdForm = reactive({
  confirmPassword: '',
  newPassword: '',
  oldPassword: '',
});

const userInfoAny = computed<Record<string, any>>(
  () => (userStore.userInfo as Record<string, any>) || {},
);

const roleLabelText = computed(() => {
  const names = userInfoAny.value.roleNames;
  if (Array.isArray(names) && names.length > 0) {
    return names.join(' / ');
  }
  return userInfoAny.value.isSuperuser ? '超级管理员' : '系统管理员';
});

const menus = computed(() => [
  {
    handler: () => {
      profileOpen.value = true;
    },
    icon: 'lucide:user',
    text: '个人资料',
  },
  {
    handler: () => {
      pwdForm.oldPassword = '';
      pwdForm.newPassword = '';
      pwdForm.confirmPassword = '';
      pwdOpen.value = true;
    },
    icon: 'lucide:key-round',
    text: '修改密码',
  },
]);

const avatar = computed(() => {
  return userStore.userInfo?.avatar || preferences.app.defaultAvatar;
});

async function handleLogout() {
  await authStore.logout(false);
}

async function handleChangePassword() {
  if (!pwdForm.oldPassword) {
    message.warning('请输入当前原密码');
    return;
  }
  if (pwdForm.newPassword.length < 6) {
    message.warning('新密码长度至少为 6 位');
    return;
  }
  if (pwdForm.newPassword !== pwdForm.confirmPassword) {
    message.warning('两次输入的新密码不一致');
    return;
  }
  pwdSubmitting.value = true;
  try {
    await changePasswordApi({
      newPassword: pwdForm.newPassword,
      oldPassword: pwdForm.oldPassword,
    });
    message.success('密码已修改，请妥善保管新密码');
    pwdOpen.value = false;
  } finally {
    pwdSubmitting.value = false;
  }
}

watch(
  () => ({
    content: preferences.app.watermarkContent,
    enable: preferences.app.watermark,
    isDark: isDark.value,
  }),
  async ({ content, enable, isDark: isDarkValue }) => {
    if (enable) {
      const watermarkColor = isDarkValue
        ? 'rgba(255, 255, 255, 0.12)'
        : 'rgba(0, 0, 0, 0.12)';

      await updateWatermark({
        advancedStyle: {
          colorStops: [
            { color: watermarkColor, offset: 0 },
            { color: watermarkColor, offset: 1 },
          ],
          type: 'linear',
        },
        content:
          content ||
          `${userStore.userInfo?.realName || userStore.userInfo?.username}`,
      });
    } else {
      destroyWatermark();
    }
  },
  { immediate: true },
);
</script>

<template>
  <BasicLayout @clear-preferences-and-logout="handleLogout">
    <template #user-dropdown>
      <UserDropdown
        :avatar="avatar"
        :description="roleLabelText"
        :menus="menus"
        :text="userStore.userInfo?.realName || userStore.userInfo?.username"
        tag-text="在线"
        @clear-preferences-and-logout="handleLogout"
        @logout="handleLogout"
      />
    </template>
    <template #extra>
      <AuthenticationLoginExpiredModal
        v-model:open="accessStore.loginExpired"
        :avatar="avatar"
      >
        <LoginForm />
      </AuthenticationLoginExpiredModal>
    </template>
  </BasicLayout>

  <!-- 个人资料弹窗 -->
  <Modal
    v-model:open="profileOpen"
    :footer="null"
    title="个人资料"
    width="480px"
  >
    <Descriptions :column="1" bordered size="small">
      <Descriptions.Item label="登录账号">
        {{ userInfoAny.username || '-' }}
      </Descriptions.Item>
      <Descriptions.Item label="真实姓名">
        {{ userInfoAny.realName || '-' }}
      </Descriptions.Item>
      <Descriptions.Item label="当前角色">
        <Tag color="blue">{{ roleLabelText }}</Tag>
      </Descriptions.Item>
      <Descriptions.Item label="联系邮箱">
        {{ userInfoAny.email || '未填写' }}
      </Descriptions.Item>
      <Descriptions.Item label="联系电话">
        {{ userInfoAny.phone || '未填写' }}
      </Descriptions.Item>
    </Descriptions>
  </Modal>

  <!-- 修改密码弹窗 -->
  <Modal
    v-model:open="pwdOpen"
    :confirm-loading="pwdSubmitting"
    ok-text="确认修改"
    title="修改登录密码"
    width="440px"
    @ok="handleChangePassword"
  >
    <Form layout="vertical">
      <Form.Item label="当前原密码" required>
        <Input.Password
          v-model:value="pwdForm.oldPassword"
          placeholder="请输入当前正在使用的密码"
        />
      </Form.Item>
      <Form.Item label="新密码" required>
        <Input.Password
          v-model:value="pwdForm.newPassword"
          placeholder="请输入至少 6 位新密码"
        />
      </Form.Item>
      <Form.Item label="确认新密码" required>
        <Input.Password
          v-model:value="pwdForm.confirmPassword"
          placeholder="请再次输入新密码"
        />
      </Form.Item>
    </Form>
  </Modal>
</template>
