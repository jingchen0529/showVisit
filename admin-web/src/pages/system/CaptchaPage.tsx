import { useEffect } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Alert,
  App,
  Button,
  Card,
  Col,
  Divider,
  Form,
  Input,
  InputNumber,
  Row,
  Select,
  Space,
  Switch,
  Tag,
  Typography,
} from 'antd';
import {
  CheckCircleOutlined,
  CloudDownloadOutlined,
  KeyOutlined,
  LockOutlined,
  ReloadOutlined,
  SaveOutlined,
  SafetyCertificateOutlined,
  SettingOutlined,
} from '@ant-design/icons';
import { systemApi, type CaptchaConfig } from '@/api/system';
import { Permission } from '@/components/Permission';
import { fmtDateTime } from '@/utils/labels';

const { Text } = Typography;

interface CaptchaFormValues {
  provider: string;
  username: string;
  password?: string;
  clearPassword: boolean;
  apiKey: string;
  softId: string;
  auto: boolean;
  allowManual: boolean;
  fruitCaptchaType: number;
  fruitStrategy: string;
  fruitMaxRounds: number;
}

const EMPTY_CONFIG: CaptchaConfig = {
  provider: 'local_slider',
  username: '',
  hasPassword: false,
  hasApiKey: false,
  softId: '',
  auto: true,
  allowManual: true,
  fruitCaptchaType: 1358,
  fruitStrategy: 'provider_first',
  fruitMaxRounds: 3,
  updatedAt: null,
};

const PROVIDER_OPTIONS = [
  { value: 'bingtop', label: '冰拓 Bingtop' },
  { value: 'local_slider', label: '本地滑块算法' },
  { value: 'chaojiying', label: '超级鹰' },
  { value: 'yunma', label: '云码' },
  { value: 'none', label: '关闭自动打码' },
];

const STRATEGY_OPTIONS = [
  { value: 'provider_first', label: '优先平台，失败回退本地' },
  { value: 'local_first', label: '优先本地，失败调用平台' },
  { value: 'provider_only', label: '仅调用打码平台' },
  { value: 'local_only', label: '仅使用本地算法' },
];

function formValues(config: CaptchaConfig): CaptchaFormValues {
  return {
    provider: config.provider || EMPTY_CONFIG.provider,
    username: config.username || '',
    password: '',
    clearPassword: false,
    apiKey: '',
    softId: config.softId || '',
    auto: config.auto !== false,
    allowManual: config.allowManual !== false,
    fruitCaptchaType: config.fruitCaptchaType || EMPTY_CONFIG.fruitCaptchaType,
    fruitStrategy: config.fruitStrategy || EMPTY_CONFIG.fruitStrategy,
    fruitMaxRounds: config.fruitMaxRounds || EMPTY_CONFIG.fruitMaxRounds,
  };
}

function providerLabel(value: string): string {
  return PROVIDER_OPTIONS.find((option) => option.value === value)?.label || value;
}

function strategyLabel(value: string): string {
  return STRATEGY_OPTIONS.find((option) => option.value === value)?.label || value;
}

function ConfigStat({ label, value, detail }: { label: string; value: string; detail?: string }) {
  return (
    <div className="system-config-stat">
      <Text className="system-config-stat-label">{label}</Text>
      <Text className="system-config-stat-value">{value}</Text>
      {detail && <Text className="system-config-stat-detail">{detail}</Text>}
    </div>
  );
}

export function CaptchaPage() {
  const { message } = App.useApp();
  const queryClient = useQueryClient();
  const [form] = Form.useForm<CaptchaFormValues>();
  const captchaQuery = useQuery({
    queryKey: ['system-captcha-config'],
    queryFn: systemApi.getCaptchaConfig,
  });
  const config = captchaQuery.data || EMPTY_CONFIG;

  useEffect(() => {
    if (captchaQuery.data) form.setFieldsValue(formValues(captchaQuery.data));
  }, [captchaQuery.data, form]);

  const handleSave = async (values: CaptchaFormValues) => {
    try {
      const res = await systemApi.updateCaptchaConfig({
        provider: values.provider,
        username: values.username.trim(),
        password: values.password?.trim() || undefined,
        clearPassword: values.clearPassword,
        apiKey: values.apiKey.trim(),
        softId: values.softId.trim(),
        auto: values.auto,
        allowManual: values.allowManual,
        fruitCaptchaType: values.fruitCaptchaType,
        fruitStrategy: values.fruitStrategy,
        fruitMaxRounds: values.fruitMaxRounds,
      });
      message.success(res.message);
      form.setFieldsValue(formValues(res.data));
      queryClient.setQueryData(['system-captcha-config'], res.data);
    } catch (err) {
      message.error(err instanceof Error ? err.message : '保存系统配置失败');
    }
  };

  return (
    <div className="system-config-page">
      <Card className="page-card system-config-header" loading={captchaQuery.isLoading}>
        <div className="system-config-header-main">
          <div style={{ display: 'flex', alignItems: 'center', gap: 14, minWidth: 0 }}>
            <div className="system-config-header-icon">
              <SettingOutlined />
            </div>
            <div className="admin-page-head-main">
              <div className="admin-page-title-row">
                <h1 className="admin-page-title">系统配置</h1>
                <Tag icon={<CloudDownloadOutlined />} color="blue" style={{ marginInlineEnd: 0 }}>
                  后台统一下发
                </Tag>
              </div>
              <p className="admin-page-subtitle">
                统一管理桌面端运行所需的打码服务凭据与验证码识别策略
              </p>
            </div>
          </div>

          <div className="admin-page-head-actions">
            <Button
              icon={<ReloadOutlined />}
              loading={captchaQuery.isFetching}
              onClick={() => void captchaQuery.refetch()}
            >
              刷新
            </Button>
          </div>
        </div>

        <div className="system-config-summary">
          <ConfigStat
            label="打码服务商"
            value={providerLabel(config.provider)}
            detail={config.username ? `账号 ${config.username}` : '尚未配置账号'}
          />
          <ConfigStat
            label="运行模式"
            value={config.auto ? '自动过码' : '人工过码'}
            detail={config.allowManual ? '允许人工兜底' : '禁止人工兜底'}
          />
          <ConfigStat
            label="水果滑块策略"
            value={strategyLabel(config.fruitStrategy)}
            detail={`类型 ${config.fruitCaptchaType} · 最多 ${config.fruitMaxRounds} 题`}
          />
          <ConfigStat
            label="凭据状态"
            value={config.hasPassword || config.hasApiKey ? '已配置' : '待配置'}
            detail={
              config.updatedAt ? `更新于 ${fmtDateTime(config.updatedAt)}` : '保存后下发至桌面端'
            }
          />
        </div>
      </Card>

      <Form<CaptchaFormValues>
        form={form}
        layout="vertical"
        initialValues={formValues(config)}
        onFinish={handleSave}
      >
        <Card
          className="page-card system-config-card"
          title={
            <Space size={8}>
              <KeyOutlined className="system-config-title-icon" />
              <span>大麦打码</span>
              <Tag
                color={config.hasPassword || config.hasApiKey ? 'green' : 'default'}
                style={{ marginInlineEnd: 0 }}
              >
                {config.hasPassword || config.hasApiKey ? '已配置' : '未配置'}
              </Tag>
            </Space>
          }
          extra={
            <Text type="secondary" style={{ fontSize: 12.5 }}>
              桌面端只读取此处的统一配置
            </Text>
          }
        >
          <div className="system-config-card-body">
            <Alert
              className="system-config-security"
              type="info"
              showIcon
              icon={<SafetyCertificateOutlined />}
              title="敏感凭据加密保存"
              description="密码和 Token 不会回显。留空会保留原值，只有打开清除开关并保存才会删除。"
            />

            <div className="system-config-section">
              <div className="system-config-section-heading">
                <div>
                  <Text strong>服务连接</Text>
                  <Text type="secondary">选择打码服务商并填写账号信息</Text>
                </div>
              </div>
              <Row gutter={[18, 0]}>
                <Col xs={24} md={12}>
                  <Form.Item name="provider" label="打码服务商" rules={[{ required: true }]}>
                    <Select options={PROVIDER_OPTIONS} />
                  </Form.Item>
                </Col>
                <Col xs={24} md={12}>
                  <Form.Item name="username" label="打码账号">
                    <Input placeholder="例如冰拓账号" />
                  </Form.Item>
                </Col>
                <Col xs={24} md={12}>
                  <Form.Item
                    name="password"
                    label={config.hasPassword ? '打码密码（已配置）' : '打码密码'}
                    extra={config.hasPassword ? '留空保留当前密码' : '只在首次配置时填写'}
                  >
                    <Input.Password
                      placeholder={config.hasPassword ? '留空保留原密码' : '请输入打码密码'}
                    />
                  </Form.Item>
                </Col>
                <Col xs={24} md={12}>
                  <Form.Item
                    name="apiKey"
                    label="Token / API Key"
                    extra={config.hasApiKey ? '已配置，留空保留当前值' : '可选'}
                  >
                    <Input.Password
                      placeholder={config.hasApiKey ? '留空保留原值' : '按服务商要求填写'}
                    />
                  </Form.Item>
                </Col>
                <Col xs={24} md={12}>
                  <Form.Item name="softId" label="超级鹰 Soft ID" extra="仅超级鹰服务商需要">
                    <Input placeholder="可选" />
                  </Form.Item>
                </Col>
              </Row>
              <div className="system-config-inline-option">
                <LockOutlined />
                <Text style={{ fontSize: 12.5 }}>保存时清除已存密码</Text>
                <Form.Item name="clearPassword" valuePropName="checked" noStyle>
                  <Switch size="small" />
                </Form.Item>
              </div>
            </div>

            <Divider className="system-config-divider" />

            <div className="system-config-section">
              <div className="system-config-section-heading">
                <div>
                  <Text strong>识别策略</Text>
                  <Text type="secondary">控制自动识别、人工兜底和请求预算</Text>
                </div>
              </div>
              <Row gutter={[18, 0]}>
                <Col xs={24} md={12}>
                  <Form.Item name="fruitStrategy" label="水果滑块策略">
                    <Select options={STRATEGY_OPTIONS} />
                  </Form.Item>
                </Col>
                <Col xs={24} md={12}>
                  <Form.Item name="fruitCaptchaType" label="水果滑块类型">
                    <InputNumber min={1357} max={1359} precision={0} style={{ width: '100%' }} />
                  </Form.Item>
                </Col>
                <Col xs={24} md={12}>
                  <Form.Item name="fruitMaxRounds" label="最多自动尝试题数">
                    <InputNumber min={1} max={5} precision={0} style={{ width: '100%' }} />
                  </Form.Item>
                </Col>
              </Row>
              <div className="system-config-toggle-row">
                <div className="system-config-toggle-item">
                  <div>
                    <Text strong>自动过码</Text>
                    <Text type="secondary">优先按策略自动完成滑块</Text>
                  </div>
                  <Form.Item name="auto" valuePropName="checked" noStyle>
                    <Switch checkedChildren="开" unCheckedChildren="关" />
                  </Form.Item>
                </div>
                <div className="system-config-toggle-item">
                  <div>
                    <Text strong>允许人工兜底</Text>
                    <Text type="secondary">自动识别失败后允许手动完成</Text>
                  </div>
                  <Form.Item name="allowManual" valuePropName="checked" noStyle>
                    <Switch checkedChildren="开" unCheckedChildren="关" />
                  </Form.Item>
                </div>
              </div>
            </div>
          </div>

          <div className="system-config-footer">
            <Space size={8}>
              <CheckCircleOutlined className="system-config-footer-icon" />
              <Text type="secondary" style={{ fontSize: 12.5 }}>
                保存后将下发给已激活的桌面端
              </Text>
            </Space>
            <Permission code="system:captcha:manage">
              <Button type="primary" htmlType="submit" icon={<SaveOutlined />}>
                保存系统配置
              </Button>
            </Permission>
          </div>
        </Card>
      </Form>
    </div>
  );
}
