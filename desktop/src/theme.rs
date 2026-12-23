//! 主题配色系统：与原 6 套预设调色盘与自定义 Hex 保持一致，并支持浅色/深色/跟随系统。

use cpui::{Appearance, BaseColor, Color, Theme};

use crate::config::AppearancePref;

#[derive(Debug, Clone, Copy)]
pub struct ThemePreset {
    pub name: &'static str,
    pub hex: &'static str,
}

pub const THEME_PRESETS: &[ThemePreset] = &[
    ThemePreset { name: "冰拓粉", hex: "#eb4f9a" },
    ThemePreset { name: "极光紫", hex: "#8b5cf6" },
    ThemePreset { name: "科技蓝", hex: "#3b82f6" },
    ThemePreset { name: "翡翠绿", hex: "#10b981" },
    ThemePreset { name: "活力橙", hex: "#f97316" },
    ThemePreset { name: "暗夜黑", hex: "#334155" },
];

pub fn parse_hex_color(hex: &str) -> Option<Color> {
    let clean = hex.trim().trim_start_matches('#');
    if clean.len() == 6
        && let Ok(val) = u32::from_str_radix(clean, 16)
    {
        return Some(Color::hex(val));
    }
    if clean.len() == 3 {
        let mut expanded = String::with_capacity(6);
        for ch in clean.chars() {
            expanded.push(ch);
            expanded.push(ch);
        }
        if let Ok(val) = u32::from_str_radix(&expanded, 16) {
            return Some(Color::hex(val));
        }
    }
    None
}

pub fn color_to_hex(color: Color) -> String {
    let r = (color.r.clamp(0.0, 1.0) * 255.0).round() as u8;
    let g = (color.g.clamp(0.0, 1.0) * 255.0).round() as u8;
    let b = (color.b.clamp(0.0, 1.0) * 255.0).round() as u8;
    format!("#{:02x}{:02x}{:02x}", r, g, b)
}

fn relative_luminance(c: Color) -> f32 {
    let linear = |v: f32| {
        let v = v.clamp(0.0, 1.0);
        if v <= 0.04045 {
            v / 12.92
        } else {
            ((v + 0.055) / 1.055).powf(2.4)
        }
    };
    0.2126 * linear(c.r) + 0.7152 * linear(c.g) + 0.0722 * linear(c.b)
}

pub fn contrast_ratio(a: Color, b: Color) -> f32 {
    let (la, lb) = (relative_luminance(a), relative_luminance(b));
    (la.max(lb) + 0.05) / (la.min(lb) + 0.05)
}

/// 将用户选择的品牌主色校准为在按钮/徽章上具备 >= 4.5:1 可读对比度的填充色与前景色。
/// 保留原始色相的同时，避免中等饱和度品牌色（如 #eb4f9a / #3b82f6）被自动配上纯黑文字。
fn calibrate_accent(raw: Color, is_dark: bool) -> (Color, Color, Color, Color) {
    let white = Color::hex(0xffffff);
    let dark_ink = Color::hex(0x0f172a);
    let lum = relative_luminance(raw);

    if is_dark {
        // 深色模式下如果选了暗夜黑等极深主色，适度提亮以保证在深色卡片上清晰可辨
        let lifted = if lum < 0.08 {
            raw.mix(Color::hex(0xcbd5e1), 0.42)
        } else {
            raw
        };
        if relative_luminance(lifted) >= 0.48 {
            let hover = lifted.mix(white, 0.14);
            let active = lifted.mix(dark_ink, 0.14);
            (lifted, hover, active, dark_ink)
        } else {
            let mut fill = lifted;
            for step in 1..=20 {
                if contrast_ratio(fill, white) >= 4.5 {
                    break;
                }
                fill = lifted.mix(dark_ink, (step as f32) * 0.025);
            }
            let hover = fill.mix(white, 0.14);
            let active = fill.mix(dark_ink, 0.16);
            (fill, hover, active, white)
        }
    } else if lum >= 0.56 {
        // 极浅自定义色（如明黄/浅青）保留原色并配深色文字
        let hover = raw.mix(dark_ink, 0.10);
        let active = raw.mix(dark_ink, 0.20);
        (raw, hover, active, dark_ink)
    } else {
        // 常规品牌主色向深墨微调至与纯白达到 WCAG AA (>= 4.5:1)
        let mut fill = raw;
        for step in 1..=24 {
            if contrast_ratio(fill, white) >= 4.5 {
                break;
            }
            fill = raw.mix(dark_ink, (step as f32) * 0.02);
        }
        let hover = fill.mix(dark_ink, 0.12);
        let active = fill.mix(dark_ink, 0.24);
        (fill, hover, active, white)
    }
}

/// 柔和主色底（用于卡片图标底块、选中态选项背景等），与当前主题色自然呼应。
pub fn accent_soft_bg(t: &Theme) -> Color {
    t.surface
        .mix(t.accent, if t.is_dark() { 0.18 } else { 0.09 })
}

/// 柔和主色描边（用于图标底块与选中态卡片外框）。
pub fn accent_soft_border(t: &Theme) -> Color {
    t.border
        .mix(t.accent, if t.is_dark() { 0.45 } else { 0.30 })
}

/// 在卡片 `surface` 上始终满足 >= 4.5:1 对比度的主色文本/图标色。
pub fn accent_text(t: &Theme) -> Color {
    readable_on(t.accent, t.surface, t.foreground)
}

/// 卡片内次级信息块（如授权信息 tile、状态栏）底色：轻盈通透，与纯白卡片和浅灰画布形成清晰三层结构。
pub fn tile_surface(t: &Theme) -> Color {
    t.surface
        .mix(t.muted, if t.is_dark() { 0.58 } else { 0.55 })
}

/// 卡片内次级信息块细描边。
pub fn tile_border(t: &Theme) -> Color {
    t.border
        .mix(t.surface, if t.is_dark() { 0.05 } else { 0.18 })
}

/// 语义柔底色（成功/警告/危险提示面板）。
pub fn status_soft_bg(t: &Theme, tone_color: Color) -> Color {
    t.surface
        .mix(tone_color, if t.is_dark() { 0.16 } else { 0.08 })
}

/// 语义柔描边。
pub fn status_soft_border(t: &Theme, tone_color: Color) -> Color {
    t.border
        .mix(tone_color, if t.is_dark() { 0.42 } else { 0.32 })
}

/// 将前景色向回退文字色微调，确保在指定背景上达到 WCAG AA (>= 4.5:1) 对比度。
pub fn readable_on(color: Color, bg: Color, fallback_fg: Color) -> Color {
    for step in 0..=12 {
        let candidate = color.mix(fallback_fg, step as f32 / 12.0);
        if contrast_ratio(candidate, bg) >= 4.5 {
            return candidate;
        }
    }
    fallback_fg
}

pub fn build_themes(accent_hex: &str) -> (Theme, Theme) {
    let raw_accent = parse_hex_color(accent_hex).unwrap_or_else(|| Color::hex(0xeb4f9a));

    let (light_accent, light_hover, light_active, light_fg) = calibrate_accent(raw_accent, false);
    let base_light = Theme::light()
        .with_base_color(BaseColor::Slate)
        .with_radius(8.0);
    let light = Theme {
        background: Color::hex(0xf5f6fa),
        foreground: Color::hex(0x0f172a),
        surface: Color::hex(0xffffff),
        muted: Color::hex(0xf1f4f9),
        muted_foreground: Color::hex(0x64748b),
        border: Color::hex(0xe5e9f0),
        border_strong: Color::hex(0xcbd5e1),
        secondary: Color::hex(0xeef2f7),
        secondary_foreground: Color::hex(0x1e293b),
        accent: light_accent,
        accent_hover: light_hover,
        accent_active: light_active,
        accent_foreground: light_fg,
        ring: light_accent.alpha(0.28),
        selection: light_accent.alpha(0.20),
        shadow: Color::hex(0x0f172a).alpha(0.045),
        ..base_light
    };

    let (dark_accent, dark_hover, dark_active, dark_fg) = calibrate_accent(raw_accent, true);
    let base_dark = Theme::dark()
        .with_base_color(BaseColor::Slate)
        .with_radius(8.0);
    let dark = Theme {
        background: Color::hex(0x0d121d),
        foreground: Color::hex(0xf1f5f9),
        surface: Color::hex(0x151d2e),
        muted: Color::hex(0x1d283a),
        muted_foreground: Color::hex(0x94a3b8),
        border: Color::hex(0x253247),
        border_strong: Color::hex(0x3a4d6b),
        secondary: Color::hex(0x233046),
        secondary_foreground: Color::hex(0xf1f5f9),
        accent: dark_accent,
        accent_hover: dark_hover,
        accent_active: dark_active,
        accent_foreground: dark_fg,
        ring: dark_accent.alpha(0.40),
        selection: dark_accent.alpha(0.32),
        shadow: Color::hex(0x000000).alpha(0.32),
        ..base_dark
    };

    (light, dark)
}

pub fn to_cpui_appearance(pref: AppearancePref) -> Appearance {
    match pref {
        AppearancePref::System => Appearance::System,
        AppearancePref::Light => Appearance::Light,
        AppearancePref::Dark => Appearance::Dark,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn all_presets_meet_wcag_aa_contrast_on_primary_buttons() {
        for preset in THEME_PRESETS {
            let (light, dark) = build_themes(preset.hex);
            let c_light = contrast_ratio(light.accent, light.accent_foreground);
            let c_dark = contrast_ratio(dark.accent, dark.accent_foreground);
            assert!(
                c_light >= 4.5,
                "light preset {} contrast too low: {c_light:.2}",
                preset.name
            );
            assert!(
                c_dark >= 4.5,
                "dark preset {} contrast too low: {c_dark:.2}",
                preset.name
            );
            assert_ne!(light.background, light.surface, "light canvas and card surface must separate");
        }
    }
}
