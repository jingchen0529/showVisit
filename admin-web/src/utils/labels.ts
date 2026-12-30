/** 管理后台统一中文语义映射与格式化工具。 */

export const SOURCE_LABELS: Record<string, string> = {
  bjetysjy: '北京儿童艺术剧院',
  bjmlfdjy: '梅兰芳大剧院',
  bjrmjc: '北京人民剧场',
  bjry: '北京人艺',
  bjjxxys: '吉祥大戏院',
  bjyyt: '北京音乐厅',
  cadxy: '长安大戏院',
  chinaopera: '中央歌剧院',
  cntc: '中国儿童艺术剧院',
  daeyes: '大眼睛票务',
  damai: '大麦网',
  fcchbj: '中山公园音乐堂',
  maoyan: '猫眼演出',
  mahua: '开心麻花',
  ailehui: '爱乐汇',
  tongminghu: '通明湖中演大剧院',
  ncpa: '国家大剧院',
  poly: '保利票务',
  showstart: '秀动',
  tqpac: '天桥艺术中心',
  zgmoys: '中国木偶艺术剧院',
};

export const SHOW_STATUS_META: Record<string, { color: string; label: string }> = {
  onsale: { color: 'green', label: '在售' },
  presale: { color: 'blue', label: '预售' },
  sold_out: { color: 'orange', label: '售罄' },
  off_sale: { color: 'default', label: '下架' },
  cancelled: { color: 'red', label: '已取消' },
  unknown: { color: 'default', label: '未知' },
};

export const PERF_STATE_META: Record<string, { color: string; label: string }> = {
  upcoming: { color: 'processing', label: '未演出' },
  ongoing: { color: 'green', label: '演出中' },
  done: { color: 'default', label: '已演出' },
  cancelled: { color: 'red', label: '取消' },
};

export const PERF_STATE_DISPLAY_META: Record<string, { color: string; label: string }> = {
  ...PERF_STATE_META,
  未演出: { color: 'processing', label: '未演出' },
  演出中: { color: 'green', label: '演出中' },
  已演出: { color: 'default', label: '已演出' },
  取消: { color: 'red', label: '取消' },
  ended: { color: 'default', label: '已演出' },
};

export const ROLE_TYPE_LABELS: Record<string, { color: string; label: string }> = {
  super_admin: { color: 'gold', label: '内置角色 · 超管' },
  operator: { color: 'blue', label: '内置角色 · 运营' },
  viewer: { color: 'cyan', label: '内置角色 · 只读' },
};

export const LICENSE_STATUS_META: Record<string, { color: string; label: string }> = {
  bound: { color: 'green', label: '已永久绑定' },
  disabled: { color: 'orange', label: '已停用' },
  expired: { color: 'volcano', label: '已过期' },
  revoked: { color: 'red', label: '已永久吊销' },
  unused: { color: 'blue', label: '未激活' },
};

export const LICENSE_EVENT_META: Record<string, { color: string; label: string }> = {
  activate: { color: 'green', label: '首次激活绑定' },
  disable: { color: 'orange', label: '停用密钥' },
  enable: { color: 'blue', label: '恢复启用' },
  reject_disabled: { color: 'orange', label: '拦截（已停用）' },
  reject_expired: { color: 'volcano', label: '拦截（已过期）' },
  reject_invalid: { color: 'red', label: '拦截（无效密钥）' },
  reject_other_device: { color: 'red', label: '拦截（跨设备尝试）' },
  reject_outdated_version: { color: 'volcano', label: '拦截（版本过低）' },
  reject_revoked: { color: 'magenta', label: '拦截（已吊销）' },
  revoke: { color: 'red', label: '永久吊销' },
  verify: { color: 'cyan', label: '在线校验通过' },
};

export const RELEASE_STATUS_META: Record<string, { color: string; label: string }> = {
  draft: { color: 'blue', label: '草稿' },
  published: { color: 'green', label: '线上生效' },
  archived: { color: 'default', label: '历史归档' },
  yanked: { color: 'red', label: '已撤回' },
};

export const RELEASE_PLATFORM_META: Record<string, { color: string; label: string }> = {
  'darwin-aarch64': { color: 'geekblue', label: 'macOS (Apple Silicon)' },
  'darwin-x86_64': { color: 'blue', label: 'macOS (Intel)' },
  'windows-x86_64': { color: 'cyan', label: 'Windows (x64)' },
  'linux-x86_64': { color: 'purple', label: 'Linux (x64)' },
  other: { color: 'default', label: '其他平台' },
};

export const RELEASE_ASSET_KIND_META: Record<string, { color: string; label: string }> = {
  installer: { color: 'default', label: '完整安装包' },
  updater: { color: 'green', label: '自动更新包' },
};

export const AUDIT_ACTION_LABELS: Record<string, { color: string; label: string }> = {
  'admin.change_password': { color: 'cyan', label: '修改登录密码' },
  'admin.login': { color: 'blue', label: '管理员登录' },
  'license.batch_create': { color: 'green', label: '签发新密钥' },
  'license.disable': { color: 'orange', label: '停用密钥' },
  'license.enable': { color: 'blue', label: '恢复启用密钥' },
  'license.revoke': { color: 'red', label: '永久吊销密钥' },
  'license.update_meta': { color: 'geekblue', label: '编辑密钥信息' },
  'release.asset.delete': { color: 'red', label: '删除版本产物' },
  'release.asset.upload': { color: 'purple', label: '上传版本产物' },
  'release.ci.upload_asset': { color: 'purple', label: 'CI 自动上传产物' },
  'release.ci.upsert': { color: 'blue', label: 'CI 同步版本草稿' },
  'release.create': { color: 'green', label: '新建版本草稿' },
  'release.delete': { color: 'red', label: '删除版本' },
  'release.policy.update': { color: 'gold', label: '更新最低版本门禁' },
  'release.publish': { color: 'green', label: '发布版本上线' },
  'release.purge_files': { color: 'orange', label: '清理本地安装包' },
  'release.rollback': { color: 'orange', label: '回滚上线历史版本' },
  'release.update': { color: 'geekblue', label: '编辑版本说明' },
  'release.yank': { color: 'red', label: '撤回版本下线' },
  'system.menu.create': { color: 'green', label: '新增菜单' },
  'system.menu.delete': { color: 'red', label: '删除菜单' },
  'system.menu.update': { color: 'geekblue', label: '编辑菜单' },
  'system.captcha.update': { color: 'purple', label: '更新大麦打码配置' },
  'system.settings.update': { color: 'purple', label: '更新系统配置' },
  'system.role.create': { color: 'green', label: '新增角色' },
  'system.role.delete': { color: 'red', label: '删除角色' },
  'system.role.update': { color: 'geekblue', label: '调整角色权限' },
  'system.user.create': { color: 'green', label: '新增管理员' },
  'system.user.delete': { color: 'red', label: '删除管理员' },
  'system.user.reset_password': { color: 'orange', label: '重置管理员密码' },
  'system.user.update': { color: 'geekblue', label: '编辑管理员' },
  'ticket.city.create': { color: 'green', label: '新增城市' },
  'ticket.city.delete': { color: 'red', label: '删除城市' },
  'ticket.city.sync': { color: 'purple', label: '同步线上城市' },
  'ticket.city.update': { color: 'geekblue', label: '编辑城市' },
  'ticket.show.clear': { color: 'red', label: '清除演出数据' },
  'ticket.show.import_sqlite': { color: 'purple', label: '导入历史库' },
  'ticket.show.update': { color: 'geekblue', label: '编辑演出记录' },
};

export const AUDIT_TARGET_LABELS: Record<string, string> = {
  admin_menu: '菜单权限',
  admin_role: '角色',
  admin_user: '管理员',
  app_release: '客户端版本',
  city: '城市主数据',
  license_key: '授权密钥',
  platform: '票务平台',
  release_policy: '版本兼容策略',
  show: '演出数据',
  system_setting: '系统设置',
  sqlite_import: '历史数据库',
};

const DETAIL_KEY_LABELS: Record<string, string> = {
  assetKind: '产物类型',
  authCode: '权限项',
  code: '标识',
  count: '数量',
  deleted: '已清除',
  enabled: '启用状态',
  expiresAt: '到期时间',
  fields: '变更字段',
  fileName: '文件名',
  fileSize: '文件大小',
  freedBytes: '释放空间',
  keyMask: '密钥掩码',
  label: '标签',
  menuCount: '权限节点数',
  minSupportedVersion: '最低兼容版本',
  name: '名称',
  platform: '平台',
  raw_written: '写入原始详情',
  reason: '原因',
  removedFiles: '清理文件数',
  roleIds: '关联角色数',
  runs_inserted: '新增采集记录',
  scope: '操作范围',
  shows_inserted: '新增演出',
  shows_protected: '防劣化保留',
  shows_unchanged: '未变跳过',
  shows_updated: '更新演出',
  status: '状态',
  tag: '版本标签',
  title: '标题',
  type: '类型',
  username: '账号',
  version: '版本号',
};

const MENU_TYPE_CN: Record<string, string> = {
  button: '操作按钮',
  catalog: '导航目录',
  menu: '功能页面',
};

const SCOPE_CN: Record<string, string> = {
  all: '全部云端数据',
  filtered: '当前筛选结果',
  selected: '已勾选记录',
};

export function formatBytes(bytes?: number | null): string {
  const n = Number(bytes || 0);
  if (!Number.isFinite(n) || n <= 0) return '0 B';
  const units = ['B', 'KB', 'MB', 'GB', 'TB'];
  let idx = 0;
  let val = n;
  while (val >= 1024 && idx < units.length - 1) {
    val /= 1024;
    idx += 1;
  }
  return `${val >= 100 || idx === 0 ? val.toFixed(0) : val.toFixed(1)} ${units[idx]}`;
}

export function fmtDateTime(val?: string | null): string {
  if (!val) return '-';
  return String(val).replace('T', ' ').replace('Z', '').slice(0, 19);
}

export function formatAuditDetail(detail: Record<string, unknown> | null): string {
  if (!detail || typeof detail !== 'object') return '-';
  const parts: string[] = [];
  for (const [key, val] of Object.entries(detail)) {
    if (val === undefined || val === null || val === '') continue;
    const label = DETAIL_KEY_LABELS[key];
    if (!label) continue;
    if (key === 'roleIds' && Array.isArray(val)) {
      parts.push(`${label}：${val.length} 个`);
    } else if (key === 'status') {
      parts.push(`${label}：${val === 1 ? '启用' : val === 0 ? '禁用' : String(val)}`);
    } else if (key === 'enabled') {
      parts.push(`${label}：${val ? '启用' : '停用'}`);
    } else if (key === 'fileSize' || key === 'freedBytes') {
      parts.push(`${label}：${formatBytes(Number(val))}`);
    } else if (key === 'type' && MENU_TYPE_CN[String(val)]) {
      parts.push(`${label}：${MENU_TYPE_CN[String(val)]}`);
    } else if (key === 'scope' && SCOPE_CN[String(val)]) {
      parts.push(`${label}：${SCOPE_CN[String(val)]}`);
    } else if (key === 'platform') {
      parts.push(
        `${label}：${SOURCE_LABELS[String(val)] || RELEASE_PLATFORM_META[String(val)]?.label || String(val)}`,
      );
    } else if (key === 'deleted' && typeof val === 'object') {
      const d = val as Record<string, unknown>;
      parts.push(`清除演出 ${d.shows ?? 0} 条、原始详情 ${d.raw_items ?? 0} 条`);
    } else if (Array.isArray(val)) {
      parts.push(`${label}：${val.length} 项`);
    } else if (typeof val !== 'object') {
      parts.push(`${label}：${String(val)}`);
    }
  }
  return parts.length > 0 ? parts.join('；') : '常规操作完成';
}

export const MENU_PAGE_PRESETS = [
  { component: '/dashboard/overview/index', label: '数据总览页', path: '/dashboard/overview' },
  { component: '/ticket/shows/index', label: '演出数据页', path: '/ticket/shows' },
  { component: '/ticket/crawl-runs/index', label: '采集记录页', path: '/ticket/crawl-runs' },
  { component: '/ticket/platforms/index', label: '平台管理页', path: '/ticket/platforms' },
  { component: '/ticket/cities/index', label: '城市管理页', path: '/ticket/cities' },
  { component: '/license/list/index', label: '授权管理页', path: '/license/list' },
  { component: '/release/list/index', label: '版本发布页', path: '/release/list' },
  { component: '/system/captcha/index', label: '系统配置页', path: '/system/captcha' },
  { component: '/system/user/index', label: '账号管理页', path: '/system/user' },
  { component: '/system/role/index', label: '角色权限页', path: '/system/role' },
  { component: '/system/menu/index', label: '菜单管理页', path: '/system/menu' },
  { component: '/system/audit/index', label: '操作日志页', path: '/system/audit' },
];

export const MENU_ICON_OPTIONS = [
  { label: '仪表盘', value: 'lucide:layout-dashboard' },
  { label: '数据趋势', value: 'lucide:activity' },
  { label: '演出票券', value: 'lucide:ticket' },
  { label: '数据库', value: 'lucide:database' },
  { label: '采集记录', value: 'lucide:history' },
  { label: '平台分组', value: 'lucide:layers-3' },
  { label: '城市定位', value: 'lucide:map-pin' },
  { label: '版本发布', value: 'lucide:package-check' },
  { label: '发版火箭', value: 'lucide:rocket' },
  { label: '授权密钥', value: 'lucide:key-round' },
  { label: '安全认证', value: 'lucide:shield-check' },
  { label: '系统设置', value: 'lucide:settings' },
  { label: '参数配置', value: 'lucide:badge-check' },
  { label: '账号团队', value: 'lucide:users' },
  { label: '角色权限', value: 'lucide:shield' },
  { label: '菜单结构', value: 'lucide:list-tree' },
  { label: '操作日志', value: 'lucide:file-clock' },
];

export const MENU_COMPONENT_LABELS: Record<string, string> = {
  ...Object.fromEntries(MENU_PAGE_PRESETS.map((p) => [p.component, p.label])),
  BasicLayout: '导航目录容器',
};
