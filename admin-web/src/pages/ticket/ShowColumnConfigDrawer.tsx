import { useEffect, useState } from 'react';
import { Button, Checkbox, Drawer, Space, Typography } from 'antd';
import { defaultVisibleColumnsMap, SHOW_TABLE_COLUMNS } from '@/utils/showFormatters';

const { Text } = Typography;

interface ShowColumnConfigDrawerProps {
  open: boolean;
  visibleMap: Record<string, boolean>;
  onClose: () => void;
  onSave: (next: Record<string, boolean>) => void;
}

export function ShowColumnConfigDrawer({
  open,
  visibleMap,
  onClose,
  onSave,
}: ShowColumnConfigDrawerProps) {
  const [draft, setDraft] = useState<Record<string, boolean>>(visibleMap);

  useEffect(() => {
    if (open) {
      setDraft({ ...visibleMap });
    }
  }, [open, visibleMap]);

  const visibleCount = SHOW_TABLE_COLUMNS.filter((c) => draft[c.key]).length;
  const totalCount = SHOW_TABLE_COLUMNS.length;

  return (
    <Drawer
      title={
        <div>
          <div style={{ fontSize: 16, fontWeight: 600 }}>
            列显示与隐藏设置（{visibleCount}/{totalCount}）
          </div>
          <Text type="secondary" style={{ fontSize: 12, fontWeight: 400 }}>
            勾选决定表格是否展示该数据列，保存后自动记忆配置。
          </Text>
        </div>
      }
      size="min(560px, 96vw)"
      open={open}
      onClose={onClose}
      footer={
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <Text type="secondary" style={{ fontSize: 12.5 }}>
            已有 {visibleCount} 个字段生效
          </Text>
          <Space>
            <Button onClick={onClose}>关闭</Button>
            <Button
              type="primary"
              onClick={() => {
                onSave(draft);
                onClose();
              }}
            >
              保存配置
            </Button>
          </Space>
        </div>
      }
    >
      <Space size={8} style={{ marginBottom: 14 }} wrap>
        <Button
          size="small"
          onClick={() => {
            const all: Record<string, boolean> = {};
            for (const c of SHOW_TABLE_COLUMNS) all[c.key] = true;
            setDraft(all);
          }}
        >
          全选所有字段
        </Button>
        <Button
          size="small"
          onClick={() => {
            const next: Record<string, boolean> = {};
            for (const c of SHOW_TABLE_COLUMNS) next[c.key] = !draft[c.key];
            setDraft(next);
          }}
        >
          反选
        </Button>
        <Button
          size="small"
          type="text"
          onClick={() => setDraft(defaultVisibleColumnsMap())}
        >
          重置默认
        </Button>
      </Space>

      <div className="show-col-config-grid">
        {SHOW_TABLE_COLUMNS.map((col) => (
          <label key={col.key} className="show-col-config-item">
            <Checkbox
              checked={Boolean(draft[col.key])}
              onChange={(e) =>
                setDraft((prev) => ({
                  ...prev,
                  [col.key]: e.target.checked,
                }))
              }
            >
              <span>
                {col.title}{' '}
                <Text type="secondary" className="mono" style={{ fontSize: 11.5 }}>
                  ({col.key})
                </Text>
              </span>
            </Checkbox>
          </label>
        ))}
      </div>
    </Drawer>
  );
}
