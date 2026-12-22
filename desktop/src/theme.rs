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

pub fn build_themes(accent_hex: &str) -> (Theme, Theme) {
    let accent = parse_hex_color(accent_hex).unwrap_or_else(|| Color::hex(0xeb4f9a));
    let light = Theme::light()
        .with_base_color(BaseColor::Slate)
        .with_accent(accent)
        .with_radius(8.0);
    let dark = Theme::dark()
        .with_base_color(BaseColor::Slate)
        .with_accent(accent)
        .with_radius(8.0);
    (light, dark)
}

pub fn to_cpui_appearance(pref: AppearancePref) -> Appearance {
    match pref {
        AppearancePref::System => Appearance::System,
        AppearancePref::Light => Appearance::Light,
        AppearancePref::Dark => Appearance::Dark,
    }
}
