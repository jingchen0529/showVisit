import { Button, Card, Descriptions, Divider, Drawer, Space, Tag, Typography } from 'antd';
import { ExportOutlined, PictureOutlined } from '@ant-design/icons';
import type { ShowRecord } from '@/api/shows';
import { PERF_STATE_DISPLAY_META } from '@/utils/labels';
import {
  cleanPosterUrl,
  cleanText,
  extraStr,
  extraStringList,
  formatLicenseAdmin,
  formatPerformers,
  formatPriceLadder,
  formatShowTime,
  formatUtcToLocal,
  normalizeTitle,
  otherChannelOffers,
  parsePriceChips,
  sourceLabel,
  ticketView,
} from '@/utils/showFormatters';

const { Text, Title } = Typography;

interface ShowDetailDrawerProps {
  show: ShowRecord | null;
  onClose: () => void;
  onPreviewImage: (url: string, title: string) => void;
}

function orDash(val?: string | null): string {
  const s = (val || '').trim();
  return s || '-';
}

export function ShowDetailDrawer({ show, onClose, onPreviewImage }: ShowDetailDrawerProps) {
  const sourceText = show ? sourceLabel(show.source) : '未知来源';
  const title = show ? cleanText(show.title) : '';
  const normTitle = show ? cleanText(extraStr(show, 'norm_title') || normalizeTitle(show.title)) : '';
  const city = show ? cleanText(show.venue?.city) : '';
  const venueName = show ? cleanText(show.venue?.name) : '';
  const venueAddr = show ? cleanText(show.venue?.address) : '';
  const normVenue = show ? cleanText(extraStr(show, 'norm_venue')) || venueName : '';
  const poster = show ? cleanPosterUrl(show.poster_url) : '';
  const stateMeta = show?.perf_state ? PERF_STATE_DISPLAY_META[show.perf_state] : null;
  const priceChips = show ? parsePriceChips(formatPriceLadder(show)) : [];
  const ticketSessions = (show?.sessions || []).filter(
    (s) => (s.ticket_tiers || []).length > 0,
  );
  const otherOffers = show ? otherChannelOffers(show) : [];
  const pictures = show
    ? extraStringList(show, 'pictures')
        .map((u) => cleanPosterUrl(u))
        .filter(Boolean)
    : [];

  const troupe = show
    ? cleanText(extraStr(show, 'troupe')) || show.artists?.[0] || ''
    : '';
  const performers = show ? cleanText(formatPerformers(show)) : '';
  const organizer = show ? cleanText(extraStr(show, 'organizer')) : '';
  const sessionCount = show
    ? show.sessions && show.sessions.length > 0
      ? String(show.sessions.length)
      : extraStr(show, 'session_count') || '1'
    : '0';
  const linkedAdmin = show
    ? formatLicenseAdmin(show.owner_admin || show.last_license_admin)
    : '';

  return (
    <Drawer
      title={
        <div>
          <div style={{ fontSize: 16, fontWeight: 600 }}>演出详情页</div>
          <Text type="secondary" style={{ fontSize: 12, fontWeight: 400 }}>
            数据源：{sourceText}
          </Text>
        </div>
      }
      size="min(780px, 96vw)"
      open={show !== null}
      onClose={onClose}
      footer={
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <Text type="secondary" style={{ fontSize: 12.5 }}>
            数据源：{sourceText}
          </Text>
          <Button onClick={onClose}>关闭窗口</Button>
        </div>
      }
    >
      {show && (
        <Space orientation="vertical" size={16} style={{ width: '100%' }}>
          <div className="show-detail-hero">
            <div className="show-detail-poster-col">
              {poster ? (
                <button
                  type="button"
                  className="show-detail-poster-btn"
                  onClick={() => onPreviewImage(poster, title || '海报预览')}
                  title="点击查看大图"
                >
                  <img
                    src={poster}
                    alt={title}
                    referrerPolicy="no-referrer"
                    className="show-detail-poster-img"
                  />
                </button>
              ) : (
                <div className="show-detail-poster-empty">
                  <PictureOutlined style={{ fontSize: 28, color: 'var(--daxi-text-muted)' }} />
                  <Text type="secondary" style={{ fontSize: 12.5 }}>
                    暂无海报
                  </Text>
                </div>
              )}
              {show.url && (
                <Button
                  type="link"
                  size="small"
                  icon={<ExportOutlined />}
                  href={show.url}
                  target="_blank"
                  rel="noreferrer"
                >
                  前往原始售票页面
                </Button>
              )}
            </div>

            <div className="show-detail-info-col">
              <div className="show-detail-title-row">
                {stateMeta && <Tag color={stateMeta.color}>{stateMeta.label}</Tag>}
                <Title level={4} style={{ margin: 0, lineHeight: 1.4 }}>
                  【{city || '-'}】{normTitle || title}
                </Title>
              </div>

              {title && title !== normTitle && (
                <Text type="secondary" style={{ fontSize: 13 }}>
                  原名称：{title}
                </Text>
              )}

              <div className="show-detail-meta-lines">
                <div>
                  <Text strong>时间：</Text>
                  <span className="tabular-nums">
                    {formatShowTime(show.start_time) || '暂无时间'}
                  </span>
                </div>
                {show.end_time && (
                  <div>
                    <Text strong>结束：</Text>
                    <span className="tabular-nums">{formatShowTime(show.end_time)}</span>
                  </div>
                )}
                <div>
                  <Text strong>场馆：</Text>
                  {[city, normVenue].filter(Boolean).join(' | ') || '剧场'}
                </div>
                {venueAddr && (
                  <Text type="secondary" style={{ fontSize: 12.5 }}>
                    地址：{venueAddr}
                  </Text>
                )}
                {extraStr(show, 'venue_contact') && (
                  <Text type="secondary" style={{ fontSize: 12.5 }}>
                    联系：{extraStr(show, 'venue_contact')}
                  </Text>
                )}
                {show.venue?.lat != null && show.venue?.lng != null && (
                  <Text type="secondary" className="mono" style={{ fontSize: 12 }}>
                    坐标：{show.venue.lat}, {show.venue.lng}
                  </Text>
                )}
                <Text type="secondary" style={{ fontSize: 12 }}>
                  场次时间均为演出当地时间
                </Text>
              </div>

              <div style={{ marginTop: 4 }}>
                <Text type="secondary" strong style={{ fontSize: 12.5, display: 'block', marginBottom: 6 }}>
                  票档
                </Text>
                <Space size={[6, 6]} wrap>
                  {priceChips.map((chip, idx) => (
                    <Tag
                      key={`${chip.text}-${idx}`}
                      color={chip.isHui ? 'blue' : chip.isSoldout ? 'orange' : 'default'}
                    >
                      {chip.tag ? `${chip.text} (${chip.tag})` : chip.text}
                    </Tag>
                  ))}
                </Space>
              </div>
            </div>
          </div>

          {ticketSessions.length > 0 && (
            <>
              <Divider style={{ margin: '4px 0' }} />
              <div style={{ display: 'grid', gap: 10 }}>
                <div>
                  <Text strong style={{ fontSize: 14 }}>
                    场次票档详情（{ticketSessions.length} 场）
                  </Text>
                  <div>
                    <Text type="secondary" style={{ fontSize: 12 }}>
                      票面金额可能包含已售罄、学生或优惠票档；套票金额为整套价格。可售资格与最终结算价以原始售票页面为准。
                    </Text>
                  </div>
                </div>
                {ticketSessions.map((session, sIdx) => (
                  <Card
                    key={session.session_id || session.id || sIdx}
                    size="small"
                    title={
                      <span className="tabular-nums">
                        {session.start_time
                          ? formatShowTime(session.start_time)
                          : session.name || `场次 ${sIdx + 1}`}
                      </span>
                    }
                  >
                    <div className="show-tier-list">
                      {(session.ticket_tiers || []).map((tier, tIdx) => {
                        const tv = ticketView(tier);
                        const metaParts = [tv.statusLabel, tv.kindLabel];
                        if (tv.countLabel) metaParts.push(tv.countLabel);
                        return (
                          <div key={tier.sku_id || tier.id || tIdx} className="show-tier-card">
                            <Text strong style={{ fontSize: 13 }}>
                              {tier.name || '票档'} · {tv.priceLabel}
                            </Text>
                            <Text type="secondary" style={{ fontSize: 12 }}>
                              {metaParts.join(' · ')}
                            </Text>
                            {tier.original_price != null && (
                              <Text type="secondary" style={{ fontSize: 12 }}>
                                原票面金额：{tier.original_price} 元
                              </Text>
                            )}
                            {tier.sale_start_time && (
                              <Text type="secondary" style={{ fontSize: 12 }}>
                                开售：{formatShowTime(tier.sale_start_time)}
                              </Text>
                            )}
                            {tier.sale_end_time && (
                              <Text type="secondary" style={{ fontSize: 12 }}>
                                停售：{formatShowTime(tier.sale_end_time)}
                              </Text>
                            )}
                            {tier.instruction && (
                              <Text type="secondary" style={{ fontSize: 12 }}>
                                说明：{tier.instruction}
                              </Text>
                            )}
                          </div>
                        );
                      })}
                    </div>
                  </Card>
                ))}
              </div>
            </>
          )}

          {otherOffers.length > 0 && (
            <>
              <Divider style={{ margin: '4px 0' }} />
              <div style={{ display: 'grid', gap: 10 }}>
                <div>
                  <Text strong style={{ fontSize: 14 }}>
                    同场其他渠道（{otherOffers.length}）
                  </Text>
                  <div>
                    <Text type="secondary" style={{ fontSize: 12 }}>
                      各渠道独立保留票价与售票状态，更新时间可能不同。
                    </Text>
                  </div>
                </div>
                {otherOffers.map((offer, oIdx) => (
                  <Card
                    key={offer.id || `${offer.source}-${oIdx}`}
                    size="small"
                    title={sourceLabel(offer.source)}
                    extra={
                      offer.url && (
                        <Button
                          type="link"
                          size="small"
                          href={offer.url}
                          target="_blank"
                          rel="noreferrer"
                        >
                          查看该渠道售票页 ↗
                        </Button>
                      )
                    }
                  >
                    {(offer.last_confirmed_at || offer.crawled_at) && (
                      <Text type="secondary" style={{ fontSize: 12, display: 'block', marginBottom: 6 }}>
                        最近确认：{formatUtcToLocal(offer.last_confirmed_at || offer.crawled_at)}
                      </Text>
                    )}
                    {!offer.sessions || offer.sessions.length === 0 ? (
                      <Text type="secondary" style={{ fontSize: 12.5 }}>
                        该渠道尚未获取场次票档。
                      </Text>
                    ) : (
                      <Space orientation="vertical" size={6} style={{ width: '100%' }}>
                        {offer.sessions.map((s, sIdx) => (
                          <div key={s.session_id || sIdx}>
                            <Text strong style={{ fontSize: 12.5 }}>
                              {formatShowTime(s.start_time) || s.name || '场次时间待确认'}
                            </Text>
                            {(s.ticket_tiers || []).map((t, tIdx) => {
                              const tv = ticketView(t);
                              return (
                                <div key={tIdx} style={{ fontSize: 12, color: 'var(--daxi-text-muted)' }}>
                                  • {t.name || '票档'} — {tv.priceLabel} ({tv.statusLabel} / {tv.kindLabel})
                                </div>
                              );
                            })}
                          </div>
                        ))}
                      </Space>
                    )}
                  </Card>
                ))}
              </div>
            </>
          )}

          <Divider style={{ margin: '4px 0' }} />
          <div>
            <div
              style={{
                display: 'flex',
                justifyContent: 'space-between',
                alignItems: 'center',
                marginBottom: 10,
                gap: 8,
                flexWrap: 'wrap',
              }}
            >
              <Text strong style={{ fontSize: 14 }}>
                演出项目详细档案参数
              </Text>
              <Text type="secondary" className="mono" style={{ fontSize: 12 }}>
                编号：{show.id}
              </Text>
            </div>
            <Descriptions bordered size="small" column={{ xs: 1, sm: 2 }}>
              <Descriptions.Item label="演出大类">{show.category || '未分类'}</Descriptions.Item>
              <Descriptions.Item label="二级分类">
                {orDash(cleanText(extraStr(show, 'subcategory')))}
              </Descriptions.Item>
              <Descriptions.Item label="演出团体">{orDash(troupe)}</Descriptions.Item>
              <Descriptions.Item label="团体城市">
                {orDash(cleanText(extraStr(show, 'group_city')))}
              </Descriptions.Item>
              <Descriptions.Item label="主办城市">
                {orDash(cleanText(extraStr(show, 'organizer_city')))}
              </Descriptions.Item>
              <Descriptions.Item label="院团属性">
                {orDash(cleanText(extraStr(show, 'troupe_attr')))}
              </Descriptions.Item>
              <Descriptions.Item label="港澳台属性">
                {orDash(cleanText(extraStr(show, 'hk_mo_tw')))}
              </Descriptions.Item>
              <Descriptions.Item label="总场次数">{sessionCount} 场</Descriptions.Item>
              <Descriptions.Item label="节假日">{show.holiday || '无'}</Descriptions.Item>
              <Descriptions.Item label="主办单位">{orDash(organizer)}</Descriptions.Item>
              <Descriptions.Item label="主要演员" span={2}>
                {orDash(performers)}
              </Descriptions.Item>
              <Descriptions.Item label="采集日期">
                <span className="tabular-nums">{formatUtcToLocal(show.crawled_at) || '-'}</span>
              </Descriptions.Item>
              <Descriptions.Item label="最近确认时间">
                <span className="tabular-nums">
                  {formatUtcToLocal(show.last_confirmed_at || show.crawled_at) || '-'}
                </span>
              </Descriptions.Item>
              <Descriptions.Item label="归属账号" span={2}>
                {linkedAdmin || '未分配账号'}
              </Descriptions.Item>
            </Descriptions>
          </div>

          {show.description && show.description.trim() && (
            <Card size="small" title="项目说明" className="show-detail-desc-card">
              <div style={{ whiteSpace: 'pre-wrap', fontSize: 13, lineHeight: 1.7 }}>
                {show.description}
              </div>
            </Card>
          )}

          {pictures.length > 0 && (
            <div>
              <Text type="secondary" strong style={{ fontSize: 12.5, display: 'block', marginBottom: 8 }}>
                现场图片
              </Text>
              <Space size={8} wrap>
                {pictures.map((pic, idx) => (
                  <button
                    key={pic}
                    type="button"
                    className="show-detail-gallery-btn"
                    onClick={() => onPreviewImage(pic, `${title} 图片 ${idx + 1}`)}
                  >
                    <img src={pic} alt={`${title} ${idx + 1}`} referrerPolicy="no-referrer" />
                  </button>
                ))}
              </Space>
            </div>
          )}
        </Space>
      )}
    </Drawer>
  );
}
