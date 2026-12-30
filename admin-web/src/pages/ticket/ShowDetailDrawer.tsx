import { useEffect, useMemo, useState } from 'react';
import { App, Button, Drawer, Tag, Tooltip } from 'antd';
import {
  CalendarOutlined,
  CheckOutlined,
  CopyOutlined,
  DownOutlined,
  EditOutlined,
  EnvironmentOutlined,
  ExportOutlined,
  EyeOutlined,
  PhoneOutlined,
  PictureOutlined,
  TeamOutlined,
  UpOutlined,
  UserOutlined,
} from '@ant-design/icons';
import type { ShowRecord, ShowTicketTier } from '@/api/shows';
import { Permission } from '@/components/Permission';
import { PERF_STATE_DISPLAY_META } from '@/utils/labels';
import {
  cleanPosterUrl,
  cleanText,
  extraBool,
  extraStr,
  extraStringList,
  fmtPriceNumber,
  formatLicenseAdmin,
  formatPerformers,
  formatPriceLadder,
  formatShowTime,
  formatUtcToLocal,
  normalizeTitle,
  otherChannelOffers,
  parsePriceChips,
  parseShowDateParts,
  sourceLabel,
  ticketView,
} from '@/utils/showFormatters';

interface ShowDetailDrawerProps {
  show: ShowRecord | null;
  onClose: () => void;
  onPreviewImage: (url: string, title: string) => void;
  onEdit?: (show: ShowRecord) => void;
}

type TierTone = 'onsale' | 'presale' | 'soldout' | 'offsale' | 'unknown';

function getTierTone(tier: ShowTicketTier): TierTone {
  if (tier.status === 'onsale') return 'onsale';
  if (tier.status === 'presale') return 'presale';
  if (tier.status === 'sold_out') return 'soldout';
  if (tier.status === 'off_sale') return 'offsale';
  if (tier.available === true) return 'onsale';
  if (tier.available === false) return 'soldout';
  return 'unknown';
}

function computePriceHeadline(
  show: ShowRecord,
  fallbackText: string,
): { text: string; isNumeric: boolean } {
  const nums: number[] = [];
  for (const s of show.sessions || []) {
    for (const t of s.ticket_tiers || []) {
      if (typeof t.price === 'number' && Number.isFinite(t.price)) {
        nums.push(t.price);
      }
    }
  }
  if (nums.length > 0) {
    const min = Math.min(...nums);
    const max = Math.max(...nums);
    return {
      text:
        Math.abs(min - max) < 1e-9
          ? `¥${fmtPriceNumber(min)}`
          : `¥${fmtPriceNumber(min)} – ¥${fmtPriceNumber(max)}`,
      isNumeric: true,
    };
  }
  const minP = show.price?.min_price;
  const maxP = show.price?.max_price;
  if (minP != null && maxP != null && Number.isFinite(minP) && Number.isFinite(maxP)) {
    return {
      text:
        Math.abs(minP - maxP) < 1e-9
          ? `¥${fmtPriceNumber(minP)}`
          : `¥${fmtPriceNumber(minP)} – ¥${fmtPriceNumber(maxP)}`,
      isNumeric: true,
    };
  }
  if (minP != null && Number.isFinite(minP)) {
    return { text: `¥${fmtPriceNumber(minP)} 起`, isNumeric: true };
  }
  return { text: fallbackText || '暂无票价数据', isNumeric: false };
}

function MetaCell({
  label,
  value,
  spanFull = false,
  mono = false,
  tabular = false,
  icon,
}: {
  label: string;
  value?: string | null;
  spanFull?: boolean;
  mono?: boolean;
  tabular?: boolean;
  icon?: React.ReactNode;
}) {
  const trimmed = (value || '').trim();
  const isEmpty = !trimmed;
  return (
    <div className={`show-meta-cell${spanFull ? ' is-full' : ''}`}>
      <span className="show-meta-label">{label}</span>
      <span
        className={`show-meta-value${isEmpty ? ' is-empty' : ''}${mono ? ' mono' : ''}${tabular ? ' tabular-nums' : ''}`}
      >
        {!isEmpty && icon && <span className="show-meta-icon">{icon}</span>}
        {isEmpty ? '—' : trimmed}
      </span>
    </div>
  );
}

export function ShowDetailDrawer({
  show,
  onClose,
  onPreviewImage,
  onEdit,
}: ShowDetailDrawerProps) {
  const { message } = App.useApp();
  const [posterFailed, setPosterFailed] = useState(false);
  const [activeSessionIdx, setActiveSessionIdx] = useState<number | null>(null);
  const [descExpanded, setDescExpanded] = useState(false);
  const [copiedId, setCopiedId] = useState(false);

  const poster = show ? cleanPosterUrl(show.poster_url) : '';

  useEffect(() => {
    setPosterFailed(false);
  }, [poster]);

  useEffect(() => {
    setActiveSessionIdx(null);
    setDescExpanded(false);
    setCopiedId(false);
  }, [show?.id, show?.record_id]);

  const sourceText = show ? sourceLabel(show.source) : '未知来源';
  const title = show ? cleanText(show.title) : '';
  const normTitle = show
    ? cleanText(extraStr(show, 'norm_title') || normalizeTitle(show.title))
    : '';
  const displayTitle = normTitle || title || '未命名演出';
  const city = show ? cleanText(show.venue?.city) : '';
  const venueName = show ? cleanText(show.venue?.name) : '';
  const venueAddr = show ? cleanText(show.venue?.address) : '';
  const venueContact = show ? cleanText(extraStr(show, 'venue_contact')) : '';
  const normVenue = show ? cleanText(extraStr(show, 'norm_venue')) || venueName : '';
  const stateMeta = show?.perf_state ? PERF_STATE_DISPLAY_META[show.perf_state] : null;
  const isDetailPending = show ? extraBool(show, 'detail_pending') : false;

  const priceChips = useMemo(
    () => (show ? parsePriceChips(formatPriceLadder(show)) : []),
    [show],
  );
  const priceHeadline = useMemo(
    () => (show ? computePriceHeadline(show, priceChips[0]?.text || '') : { text: '', isNumeric: false }),
    [show, priceChips],
  );
  const showChipsRow =
    priceChips.length > 1 || (priceChips.length === 1 && !priceChips[0].raw && !priceHeadline.isNumeric);

  const ticketSessions = useMemo(
    () => (show?.sessions || []).filter((s) => (s.ticket_tiers || []).length > 0),
    [show],
  );
  const totalTierCount = useMemo(
    () => ticketSessions.reduce((acc, s) => acc + (s.ticket_tiers?.length || 0), 0),
    [ticketSessions],
  );
  const visibleSessions =
    activeSessionIdx != null && ticketSessions[activeSessionIdx]
      ? [{ session: ticketSessions[activeSessionIdx], origIdx: activeSessionIdx }]
      : ticketSessions.map((session, origIdx) => ({ session, origIdx }));

  const otherOffers = useMemo(() => (show ? otherChannelOffers(show) : []), [show]);
  const pictures = useMemo(
    () =>
      show
        ? extraStringList(show, 'pictures')
            .map((u) => cleanPosterUrl(u))
            .filter(Boolean)
        : [],
    [show],
  );

  const troupe = show ? cleanText(extraStr(show, 'troupe')) || show.artists?.[0] || '' : '';
  const performers = show ? cleanText(formatPerformers(show)) : '';
  const organizer = show ? cleanText(extraStr(show, 'organizer')) : '';
  const subcategory = show ? cleanText(extraStr(show, 'subcategory')) : '';
  const sessionCount = show
    ? show.sessions && show.sessions.length > 0
      ? String(show.sessions.length)
      : extraStr(show, 'session_count') || '1'
    : '0';
  const linkedAdmin = show
    ? formatLicenseAdmin(show.owner_admin || show.last_license_admin)
    : '';
  const startParts = show ? parseShowDateParts(show.start_time) : null;
  const holidayText = show ? cleanText(extraStr(show, 'holiday') || show.holiday) : '';
  const descriptionText = (show?.description || '').trim();
  const isLongDesc = descriptionText.length > 560;
  const shownDescription =
    isLongDesc && !descExpanded ? `${descriptionText.slice(0, 560).trimEnd()}…` : descriptionText;

  const handleCopyId = async () => {
    if (!show?.id) return;
    try {
      await navigator.clipboard.writeText(show.id);
      setCopiedId(true);
      message.success('已复制演出编号');
      window.setTimeout(() => setCopiedId(false), 1800);
    } catch {
      message.warning('复制失败，请手动选中复制');
    }
  };

  return (
    <Drawer
      rootClassName="show-detail-drawer"
      title={
        <div className="show-detail-drawer-title">
          <span className="show-detail-drawer-title-text">演出详情</span>
          <span className="show-detail-source-pill">{sourceText}</span>
          {stateMeta && (
            <Tag color={stateMeta.color} style={{ marginInlineEnd: 0 }}>
              {stateMeta.label}
            </Tag>
          )}
          {isDetailPending && (
            <Tag color="orange" style={{ marginInlineEnd: 0 }}>
              待补详情
            </Tag>
          )}
        </div>
      }
      extra={
        show && (
          <div className="show-detail-header-actions">
            {onEdit && (
              <Permission code="ticket:show:edit">
                <Button size="small" icon={<EditOutlined />} onClick={() => onEdit(show)}>
                  编辑
                </Button>
              </Permission>
            )}
            {show.url && (
              <Button
                size="small"
                className="show-detail-origin-btn"
                icon={<ExportOutlined />}
                href={show.url}
                target="_blank"
                rel="noreferrer"
              >
                原始售票页
              </Button>
            )}
          </div>
        )
      }
      size="min(820px, 96vw)"
      open={show !== null}
      onClose={onClose}
      footer={
        show && (
          <div className="show-detail-footer">
            <div className="show-detail-footer-meta">
              <Tooltip title="点击复制记录编号">
                <button
                  type="button"
                  className="show-detail-id-btn mono"
                  onClick={() => void handleCopyId()}
                >
                  <span>ID {show.id}</span>
                  {copiedId ? <CheckOutlined /> : <CopyOutlined />}
                </button>
              </Tooltip>
              {(show.last_confirmed_at || show.crawled_at) && (
                <span className="show-detail-footer-time tabular-nums">
                  确认于 {formatUtcToLocal(show.last_confirmed_at || show.crawled_at)}
                </span>
              )}
            </div>
            <Button autoInsertSpace={false} onClick={onClose}>
              关闭
            </Button>
          </div>
        )
      }
    >
      {show && (
        <div className="show-detail-stack">
          {/* 头部核心信息面板 */}
          <section className="show-detail-hero-panel">
            <div className="show-detail-poster-col">
              {poster && !posterFailed ? (
                <button
                  type="button"
                  className="show-detail-poster-btn"
                  onClick={() => onPreviewImage(poster, displayTitle)}
                  title="点击查看大图"
                >
                  <img
                    src={poster}
                    alt={displayTitle}
                    referrerPolicy="no-referrer"
                    className="show-detail-poster-img"
                    onError={() => setPosterFailed(true)}
                  />
                  <span className="show-detail-poster-hover">
                    <EyeOutlined />
                    <span>查看大图</span>
                  </span>
                </button>
              ) : (
                <div className="show-detail-poster-empty">
                  <PictureOutlined style={{ fontSize: 26 }} />
                  <span>暂无海报</span>
                </div>
              )}
            </div>

            <div className="show-detail-hero-main">
              <div className="show-detail-title-block">
                <h2 className="show-detail-heading">
                  {city && <span className="show-detail-city-chip">{city}</span>}
                  <span>{displayTitle}</span>
                </h2>
                {title && title !== displayTitle && (
                  <p className="show-detail-orig-title">原名称：{title}</p>
                )}
              </div>

              <div className="show-detail-facts">
                <div className="show-detail-fact-row">
                  <CalendarOutlined className="show-detail-fact-icon" />
                  <div className="show-detail-fact-body">
                    <div className="show-detail-fact-main tabular-nums">
                      <span>{formatShowTime(show.start_time) || '演出时间待公布'}</span>
                      {startParts?.weekday && (
                        <span className="show-detail-fact-muted">{startParts.weekday}</span>
                      )}
                      {show.end_time && (
                        <span className="show-detail-fact-muted">
                          至 {formatShowTime(show.end_time)}
                        </span>
                      )}
                      {holidayText && (
                        <Tag color="geekblue" style={{ marginInlineEnd: 0 }}>
                          {holidayText}
                        </Tag>
                      )}
                    </div>
                    <div className="show-detail-fact-sub">场次时间均为演出当地时间</div>
                  </div>
                </div>

                <div className="show-detail-fact-row">
                  <EnvironmentOutlined className="show-detail-fact-icon" />
                  <div className="show-detail-fact-body">
                    <div className="show-detail-fact-main">
                      {[city, normVenue].filter(Boolean).join(' · ') || '场馆待定'}
                    </div>
                    {(venueAddr || venueContact || (show.venue?.lat != null && show.venue?.lng != null)) && (
                      <div className="show-detail-fact-sub-list">
                        {venueAddr && <span>{venueAddr}</span>}
                        {venueContact && (
                          <span className="show-detail-inline-meta">
                            <PhoneOutlined /> {venueContact}
                          </span>
                        )}
                        {show.venue?.lat != null && show.venue?.lng != null && (
                          <span className="show-detail-coord mono">
                            {show.venue.lat}, {show.venue.lng}
                          </span>
                        )}
                      </div>
                    )}
                  </div>
                </div>

                {(show.category || troupe || organizer) && (
                  <div className="show-detail-fact-row">
                    <TeamOutlined className="show-detail-fact-icon" />
                    <div className="show-detail-fact-body">
                      <div className="show-detail-fact-main">
                        {[
                          [show.category, subcategory].filter(Boolean).join(' / '),
                          troupe,
                        ]
                          .filter(Boolean)
                          .join(' · ') || organizer}
                      </div>
                      {organizer && troupe && organizer !== troupe && (
                        <div className="show-detail-fact-sub">主办：{organizer}</div>
                      )}
                    </div>
                  </div>
                )}
              </div>

              <div className="show-detail-price-box">
                <div className="show-detail-price-head">
                  <div className="show-detail-price-summary">
                    <span className="show-detail-price-caption">票价区间</span>
                    <span
                      className={`show-detail-price-figure${priceHeadline.isNumeric ? ' tabular-nums' : ' is-text'}`}
                    >
                      {priceHeadline.text}
                    </span>
                  </div>
                  <div className="show-detail-quick-stats tabular-nums">
                    <span>共 {sessionCount} 场</span>
                    {otherOffers.length > 0 && (
                      <span className="show-detail-stat-accent">
                        +{otherOffers.length} 渠道
                      </span>
                    )}
                  </div>
                </div>

                {showChipsRow && (
                  <div className="show-detail-price-chips">
                    {priceChips.map((chip, idx) => (
                      <span
                        key={`${chip.text}-${idx}`}
                        className={`show-price-chip tabular-nums${
                          chip.isHui
                            ? ' is-hui'
                            : chip.isSoldout
                              ? ' is-soldout'
                              : ''
                        }`}
                      >
                        <span>{chip.text}</span>
                        {chip.tag && <span className="show-price-chip-tag">{chip.tag}</span>}
                      </span>
                    ))}
                  </div>
                )}
              </div>
            </div>
          </section>

          {/* 场次与票档明细 */}
          {ticketSessions.length > 0 && (
            <section className="show-detail-section">
              <div className="show-detail-section-head">
                <div className="show-detail-section-title-row">
                  <h3 className="show-detail-section-title">场次与票档明细</h3>
                  <span className="show-detail-count-pill tabular-nums">
                    {ticketSessions.length} 场 · {totalTierCount} 档
                  </span>
                </div>
                <p className="show-detail-section-note">
                  票面金额可能包含已售罄、学生或优惠票档，套票为整套价，最终可售与结算以原售票页为准。
                </p>
              </div>

              {ticketSessions.length > 3 && (
                <div className="show-session-switcher" role="tablist" aria-label="场次筛选">
                  <button
                    type="button"
                    role="tab"
                    aria-selected={activeSessionIdx === null}
                    className={`show-session-tab${activeSessionIdx === null ? ' is-active' : ''}`}
                    onClick={() => setActiveSessionIdx(null)}
                  >
                    全部场次 ({ticketSessions.length})
                  </button>
                  {ticketSessions.map((s, idx) => {
                    const label = s.start_time
                      ? formatShowTime(s.start_time)
                      : s.name || `场次 ${idx + 1}`;
                    return (
                      <button
                        key={s.session_id || s.id || idx}
                        type="button"
                        role="tab"
                        aria-selected={activeSessionIdx === idx}
                        className={`show-session-tab tabular-nums${activeSessionIdx === idx ? ' is-active' : ''}`}
                        onClick={() => setActiveSessionIdx(idx)}
                      >
                        {label}
                      </button>
                    );
                  })}
                </div>
              )}

              <div className="show-sessions-list">
                {visibleSessions.map(({ session, origIdx }) => {
                  const tiers = session.ticket_tiers || [];
                  const onsaleCount = tiers.filter((t) => {
                    const tone = getTierTone(t);
                    return tone === 'onsale' || tone === 'presale';
                  }).length;
                  const sParts = parseShowDateParts(session.start_time);

                  return (
                    <div
                      key={session.session_id || session.id || origIdx}
                      className="show-session-block"
                    >
                      <div className="show-session-head">
                        <div className="show-session-time tabular-nums">
                          <span>
                            {session.start_time
                              ? formatShowTime(session.start_time)
                              : session.name || `场次 ${origIdx + 1}`}
                          </span>
                          {sParts.weekday && (
                            <span className="show-session-weekday">{sParts.weekday}</span>
                          )}
                          {session.name && session.start_time && session.name !== session.start_time && (
                            <span className="show-session-subname">{session.name}</span>
                          )}
                        </div>
                        <span className="show-session-summary tabular-nums">
                          在售 {onsaleCount} / 共 {tiers.length} 档
                        </span>
                      </div>

                      <div className="show-tier-grid">
                        {tiers.map((tier, tIdx) => {
                          const tv = ticketView(tier);
                          const tone = getTierTone(tier);
                          const isMuted = tone === 'soldout' || tone === 'offsale';
                          const showOrigPrice =
                            tier.original_price != null &&
                            Number.isFinite(tier.original_price) &&
                            tier.original_price !== tier.price;

                          return (
                            <div
                              key={tier.sku_id || tier.id || tIdx}
                              className={`show-tier-item${isMuted ? ' is-muted' : ''}`}
                            >
                              <div className="show-tier-top">
                                <span className="show-tier-name">{tier.name || '标准票档'}</span>
                                <span className="show-tier-price-group tabular-nums">
                                  {showOrigPrice && (
                                    <span className="show-tier-orig-price">
                                      ¥{fmtPriceNumber(tier.original_price!)}
                                    </span>
                                  )}
                                  <span className="show-tier-price">{tv.priceLabel}</span>
                                </span>
                              </div>

                              <div className="show-tier-badges">
                                <span className={`show-tier-status is-${tone}`}>
                                  <span className="show-tier-dot" aria-hidden="true" />
                                  {tv.statusLabel}
                                </span>
                                <span className="show-tier-kind">{tv.kindLabel}</span>
                                {tv.countLabel && (
                                  <span className="show-tier-kind">{tv.countLabel}</span>
                                )}
                              </div>

                              {(tier.sale_start_time || tier.sale_end_time || tier.instruction) && (
                                <div className="show-tier-notes">
                                  {tier.sale_start_time && (
                                    <span className="tabular-nums">
                                      开售：{formatShowTime(tier.sale_start_time)}
                                    </span>
                                  )}
                                  {tier.sale_end_time && (
                                    <span className="tabular-nums">
                                      停售：{formatShowTime(tier.sale_end_time)}
                                    </span>
                                  )}
                                  {tier.instruction && <span>{tier.instruction}</span>}
                                </div>
                              )}
                            </div>
                          );
                        })}
                      </div>
                    </div>
                  );
                })}
              </div>
            </section>
          )}

          {/* 同场多渠道对比 */}
          {otherOffers.length > 0 && (
            <section className="show-detail-section">
              <div className="show-detail-section-head">
                <div className="show-detail-section-title-row">
                  <h3 className="show-detail-section-title">同场其他渠道</h3>
                  <span className="show-detail-count-pill tabular-nums">
                    {otherOffers.length} 个渠道
                  </span>
                </div>
                <p className="show-detail-section-note">
                  各渠道独立保留票价与售票状态，采集确认时间可能存在差异。
                </p>
              </div>

              <div className="show-channel-list">
                {otherOffers.map((offer, oIdx) => (
                  <div
                    key={offer.id || `${offer.source}-${oIdx}`}
                    className="show-channel-block"
                  >
                    <div className="show-channel-head">
                      <div className="show-channel-head-left">
                        <span className="show-detail-source-pill">{sourceLabel(offer.source)}</span>
                        {(offer.last_confirmed_at || offer.crawled_at) && (
                          <span className="show-channel-time tabular-nums">
                            最近确认 {formatUtcToLocal(offer.last_confirmed_at || offer.crawled_at)}
                          </span>
                        )}
                      </div>
                      {offer.url && (
                        <Button
                          type="link"
                          size="small"
                          icon={<ExportOutlined />}
                          href={offer.url}
                          target="_blank"
                          rel="noreferrer"
                          style={{ paddingInline: 0 }}
                        >
                          查看售票页
                        </Button>
                      )}
                    </div>

                    {!offer.sessions || offer.sessions.length === 0 ? (
                      <div className="show-channel-empty">该渠道尚未获取场次票档。</div>
                    ) : (
                      <div className="show-channel-sessions">
                        {offer.sessions.map((s, sIdx) => (
                          <div key={s.session_id || sIdx} className="show-channel-session-row">
                            <div className="show-channel-session-time tabular-nums">
                              {formatShowTime(s.start_time) || s.name || '场次时间待确认'}
                            </div>
                            <div className="show-channel-tier-chips">
                              {(s.ticket_tiers || []).map((t, tIdx) => {
                                const tv = ticketView(t);
                                const tone = getTierTone(t);
                                return (
                                  <span
                                    key={t.sku_id || t.id || tIdx}
                                    className={`show-channel-tier-chip is-${tone}`}
                                  >
                                    <span className="show-channel-tier-price tabular-nums">
                                      {tv.priceLabel}
                                    </span>
                                    {t.name && t.name !== tv.priceLabel && (
                                      <span className="show-channel-tier-name">{t.name}</span>
                                    )}
                                    <span className="show-channel-tier-state">{tv.statusLabel}</span>
                                  </span>
                                );
                              })}
                            </div>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                ))}
              </div>
            </section>
          )}

          {/* 项目档案与采集信息 */}
          <section className="show-detail-section">
            <div className="show-detail-section-head">
              <div className="show-detail-section-title-row">
                <h3 className="show-detail-section-title">项目档案与采集信息</h3>
              </div>
            </div>

            <div className="show-meta-panel">
              <div className="show-meta-grid">
                <MetaCell label="演出大类" value={show.category || '未分类'} />
                <MetaCell label="二级分类" value={subcategory} />
                <MetaCell label="演出团体" value={troupe} />
                <MetaCell label="团体城市" value={cleanText(extraStr(show, 'group_city'))} />
                <MetaCell label="院团属性" value={cleanText(extraStr(show, 'troupe_attr'))} />
                <MetaCell label="港澳台属性" value={cleanText(extraStr(show, 'hk_mo_tw'))} />
                <MetaCell label="主办单位" value={organizer} />
                <MetaCell label="主办城市" value={cleanText(extraStr(show, 'organizer_city'))} />
                <MetaCell label="总场次数" value={`${sessionCount} 场`} tabular />
                <MetaCell label="节假日" value={holidayText || '无'} />
                <MetaCell label="主要演员" value={performers} spanFull />
              </div>

              <div className="show-meta-divider" />

              <div className="show-meta-grid">
                <MetaCell
                  label="归属账号"
                  value={linkedAdmin || '未分配账号'}
                  icon={<UserOutlined />}
                />
                <MetaCell label="记录编号" value={show.id} mono />
                <MetaCell
                  label="首次采集时间"
                  value={formatUtcToLocal(show.crawled_at)}
                  tabular
                />
                <MetaCell
                  label="最近确认时间"
                  value={formatUtcToLocal(show.last_confirmed_at || show.crawled_at)}
                  tabular
                />
              </div>
            </div>
          </section>

          {/* 项目说明 */}
          {descriptionText && (
            <section className="show-detail-section">
              <div className="show-detail-section-head">
                <div className="show-detail-section-title-row">
                  <h3 className="show-detail-section-title">项目说明</h3>
                </div>
              </div>
              <div className="show-detail-desc-box">
                <div className="show-detail-desc-text">{shownDescription}</div>
                {isLongDesc && (
                  <button
                    type="button"
                    className="show-detail-desc-toggle"
                    onClick={() => setDescExpanded((v) => !v)}
                  >
                    <span>{descExpanded ? '收起说明' : '展开全部说明'}</span>
                    {descExpanded ? <UpOutlined /> : <DownOutlined />}
                  </button>
                )}
              </div>
            </section>
          )}

          {/* 现场图片 */}
          {pictures.length > 0 && (
            <section className="show-detail-section">
              <div className="show-detail-section-head">
                <div className="show-detail-section-title-row">
                  <h3 className="show-detail-section-title">现场图片</h3>
                  <span className="show-detail-count-pill tabular-nums">
                    {pictures.length} 张
                  </span>
                </div>
              </div>
              <div className="show-detail-gallery-grid">
                {pictures.map((pic, idx) => (
                  <button
                    key={`${pic}-${idx}`}
                    type="button"
                    className="show-detail-gallery-btn"
                    onClick={() => onPreviewImage(pic, `${displayTitle} · 图 ${idx + 1}`)}
                    title="点击查看大图"
                  >
                    <img
                      src={pic}
                      alt={`${displayTitle} ${idx + 1}`}
                      loading="lazy"
                      referrerPolicy="no-referrer"
                    />
                  </button>
                ))}
              </div>
            </section>
          )}
        </div>
      )}
    </Drawer>
  );
}
