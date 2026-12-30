import { useEffect, useMemo, useState } from 'react';
import { App, Button, Col, Drawer, Form, Input, Row, Select, Space, Tag, Typography } from 'antd';
import { showsApi, type ShowRecord } from '@/api/shows';
import { SHOW_STATUS_META } from '@/utils/labels';
import {
  buildShowEditPatch,
  parseShowDateParts,
  showToEditFormValues,
  type ShowEditFormValues,
} from '@/utils/showFormatters';

const { Text } = Typography;

interface ShowEditDrawerProps {
  show: ShowRecord | null;
  onClose: () => void;
  onSaved: () => void;
}

export function ShowEditDrawer({ show, onClose, onSaved }: ShowEditDrawerProps) {
  const { message } = App.useApp();
  const [form] = Form.useForm<ShowEditFormValues>();
  const [saving, setSaving] = useState(false);

  const startTimeVal = Form.useWatch('start_time', form);
  const derived = useMemo(() => parseShowDateParts(startTimeVal), [startTimeVal]);

  useEffect(() => {
    if (show) {
      form.setFieldsValue(showToEditFormValues(show));
    }
  }, [show, form]);

  const handleFinish = async (values: ShowEditFormValues) => {
    if (!show) return;
    let patch: Record<string, unknown>;
    try {
      patch = buildShowEditPatch(values);
    } catch (err) {
      message.error(err instanceof Error ? err.message : '字段格式校验失败');
      return;
    }
    setSaving(true);
    try {
      const res = await showsApi.update(show.record_id || show.id, patch);
      message.success(res.message);
      onSaved();
      onClose();
    } catch (err) {
      message.error(err instanceof Error ? err.message : '保存修改失败');
    } finally {
      setSaving(false);
    }
  };

  return (
    <Drawer
      rootClassName="admin-drawer"
      title={
        <div className="admin-drawer-title">
          <span className="admin-drawer-title-main">
            全量演出数据编辑 {show ? `(ID: ${show.show_id || show.id})` : ''}
          </span>
          <span className="admin-drawer-title-sub">
            与表格全量字段对齐，修改后点击底部保存生效
          </span>
        </div>
      }
      size="min(700px, 96vw)"
      open={show !== null}
      onClose={() => !saving && onClose()}
      destroyOnHidden
      footer={
        <div className="admin-drawer-footer">
          <Text type="secondary" style={{ fontSize: 12.5 }}>
            修改直接作用于该账号名下的云端演出数据
          </Text>
          <Space size={8}>
            <Button disabled={saving} onClick={onClose}>
              取消
            </Button>
            <Button type="primary" loading={saving} onClick={() => form.submit()}>
              保存全量变更
            </Button>
          </Space>
        </div>
      }
    >
      <Form form={form} layout="vertical" onFinish={handleFinish}>
        <div className="admin-form-section">
          <div className="admin-form-section-title">项目与时间</div>
          <Form.Item
            name="title"
            label="原项目名称"
            rules={[{ required: true, message: '请输入原项目名称' }]}
          >
            <Input placeholder="输入原项目名称..." />
          </Form.Item>
          <Form.Item name="norm_title" label="规范剧目名称">
            <Input placeholder="输入规范剧目名称..." />
          </Form.Item>
          <Row gutter={14}>
            <Col xs={24} sm={12}>
              <Form.Item name="start_time" label="演出时间">
                <Input className="mono" placeholder="YYYY-MM-DD HH:mm..." />
              </Form.Item>
            </Col>
            <Col xs={24} sm={12}>
              <Form.Item name="status" label="售票状态">
                <Select
                  options={Object.entries(SHOW_STATUS_META).map(([value, m]) => ({
                    value,
                    label: m.label,
                  }))}
                />
              </Form.Item>
            </Col>
          </Row>
          <div className="admin-tag-list">
            <Text type="secondary" style={{ fontSize: 12.5 }}>
              自动派生：
            </Text>
            {derived.year && (
              <Tag>
                {derived.year}年 {derived.month}月 {derived.quarter} {derived.day}日 {derived.weekday}
              </Tag>
            )}
            {show?.holiday && <Tag>节假日: {show.holiday}</Tag>}
            {show && <Tag>场次: {show.sessions?.length || 0}</Tag>}
          </div>
        </div>

        <div className="admin-form-section">
          <div className="admin-form-section-title">场馆与区位</div>
          <Row gutter={14}>
            <Col xs={24} sm={12}>
              <Form.Item name="city" label="城市">
                <Input placeholder="输入城市..." />
              </Form.Item>
            </Col>
            <Col xs={24} sm={12}>
              <Form.Item name="district" label="所在区">
                <Input placeholder="输入所在行政区..." />
              </Form.Item>
            </Col>
            <Col xs={24} sm={12}>
              <Form.Item name="venue_name" label="原始剧场">
                <Input placeholder="输入原始剧场名称..." />
              </Form.Item>
            </Col>
            <Col xs={24} sm={12}>
              <Form.Item name="norm_venue" label="规范剧场">
                <Input placeholder="输入规范剧场名称..." />
              </Form.Item>
            </Col>
            <Col xs={24} sm={12}>
              <Form.Item name="venue_complex" label="场馆综合体">
                <Input placeholder="输入场馆综合体..." />
              </Form.Item>
            </Col>
            <Col xs={24} sm={12}>
              <Form.Item name="venue_seats" label="场馆座位数">
                <Input placeholder="输入场馆座位数..." />
              </Form.Item>
            </Col>
            <Col xs={24} sm={12}>
              <Form.Item name="venue_type" label="场馆类型（新标准）">
                <Input placeholder="输入场馆类型..." />
              </Form.Item>
            </Col>
            <Col xs={24} sm={12}>
              <Form.Item name="area_code" label="区号">
                <Input placeholder="输入区号..." />
              </Form.Item>
            </Col>
            <Col xs={24} sm={12}>
              <Form.Item name="yanyi_cluster" label="演艺集聚区">
                <Input placeholder="输入演艺集聚区..." />
              </Form.Item>
            </Col>
            <Col xs={24} sm={12}>
              <Form.Item name="venue_address" label="场馆地址">
                <Input placeholder="输入场馆详细地址..." />
              </Form.Item>
            </Col>
          </Row>
        </div>

        <div className="admin-form-section">
          <div className="admin-form-section-title">分类与演艺属性</div>
          <Row gutter={14}>
            <Col xs={24} sm={12}>
              <Form.Item name="category" label="演出大类">
                <Input placeholder="输入演出大类..." />
              </Form.Item>
            </Col>
            <Col xs={24} sm={12}>
              <Form.Item name="subcategory" label="演出二级分类">
                <Input placeholder="输入二级分类..." />
              </Form.Item>
            </Col>
            <Col xs={24} sm={12}>
              <Form.Item name="sub_sub_category" label="演出三级分类">
                <Input placeholder="输入三级分类..." />
              </Form.Item>
            </Col>
            <Col xs={24} sm={12}>
              <Form.Item name="yanyi_capital_cat" label="演艺之都分类">
                <Input placeholder="输入演艺之都分类..." />
              </Form.Item>
            </Col>
            <Col xs={24} sm={12}>
              <Form.Item name="cat_order" label="类型顺序">
                <Input placeholder="输入类型顺序..." />
              </Form.Item>
            </Col>
            <Col xs={24} sm={12}>
              <Form.Item name="troupe" label="演出团体">
                <Input placeholder="输入演出团体..." />
              </Form.Item>
            </Col>
            <Col xs={24} sm={12}>
              <Form.Item name="group_city" label="团体城市">
                <Input placeholder="输入团体城市..." />
              </Form.Item>
            </Col>
            <Col xs={24} sm={12}>
              <Form.Item name="troupe_attr" label="院团属性">
                <Input placeholder="输入院团属性..." />
              </Form.Item>
            </Col>
            <Col xs={24} sm={12}>
              <Form.Item name="hk_mo_tw" label="港澳台">
                <Input placeholder="输入港澳台属性..." />
              </Form.Item>
            </Col>
            <Col xs={24} sm={12}>
              <Form.Item name="organizer_city" label="主办方城市">
                <Input placeholder="输入主办方城市..." />
              </Form.Item>
            </Col>
          </Row>
          <Form.Item name="organizer" label="出品/主办方名称">
            <Input placeholder="输入主办方名称..." />
          </Form.Item>
          <Form.Item name="performers" label="演员/演职人员（逗号分隔）">
            <Input placeholder="输入主要演员/艺人..." />
          </Form.Item>
        </div>

        <div className="admin-form-section">
          <div className="admin-form-section-title">票价与来源链接</div>
          <Row gutter={14}>
            <Col xs={24} sm={12}>
              <Form.Item name="min_price" label="最低票价">
                <Input className="mono" placeholder="数字或留空" />
              </Form.Item>
            </Col>
            <Col xs={24} sm={12}>
              <Form.Item name="max_price" label="最高票价">
                <Input className="mono" placeholder="数字或留空" />
              </Form.Item>
            </Col>
          </Row>
          <Form.Item name="price_raw" label="票价档位">
            <Input className="mono" placeholder="例如: 120|280|680" />
          </Form.Item>
          <Form.Item name="url" label="项目详情链接">
            <Input className="mono" placeholder="https://..." />
          </Form.Item>
          <Form.Item name="poster_url" label="海报链接">
            <Input className="mono" placeholder="https://..." />
          </Form.Item>
        </div>
      </Form>
    </Drawer>
  );
}
