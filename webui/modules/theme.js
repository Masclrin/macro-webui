import { apiCall } from './core/api.js';

const THEME_KEY = 'ui_theme';          // 旧键（light/dark），保留兼容
const THEME_ID_KEY = 'ui_theme_id';    // 新键（主题 id）
const THEME_LIGHT = 'light';
const THEME_DARK = 'dark';

/**
 * 主题清单。
 * family = 'light' 的主题会自动带上 `theme-light` class（复用既有的亮色覆盖层），
 * 再由 styles.css 末尾的「主题层」按 data-theme 精调调色板。
 */
export const THEMES = [
  { id: 'dark', label: '深海青', family: 'dark', swatch: ['#0f1720', '#0eb6a4'] },
  { id: 'midnight', label: '午夜紫', family: 'dark', swatch: ['#12101c', '#8b5cf6'] },
  { id: 'forest', label: '墨绿', family: 'dark', swatch: ['#0e1613', '#22c55e'] },
  { id: 'nord', label: '极简灰蓝', family: 'dark', swatch: ['#1b2028', '#88c0d0'] },
  { id: 'light', label: '亮色', family: 'light', swatch: ['#e4e8ec', '#0eb6a4'] },
  { id: 'paper', label: '暖纸', family: 'light', swatch: ['#f3efe6', '#b45309'] },
];

export function getThemeById(id) {
  return THEMES.find((t) => t.id === id) || null;
}

export function readStoredThemeId() {
  try {
    const id = localStorage.getItem(THEME_ID_KEY);
    if (id && getThemeById(id)) return id;
    // 旧键回退：只有 light/dark 两态
    return localStorage.getItem(THEME_KEY) === THEME_LIGHT ? THEME_LIGHT : THEME_DARK;
  } catch (e) {
    return THEME_DARK;
  }
}

/** 应用主题（写 <html data-theme> + 亮色家族补 theme-light class）。 */
export function applyThemeById(id) {
  const theme = getThemeById(id) || THEMES[0];
  const root = document.documentElement;
  root.dataset.theme = theme.id;
  const isLight = theme.family === 'light';
  root.classList.toggle('theme-light', isLight);
  try {
    localStorage.setItem(THEME_ID_KEY, theme.id);
    localStorage.setItem(THEME_KEY, isLight ? THEME_LIGHT : THEME_DARK);
  } catch (e) { /* 无痕模式等：忽略 */ }
  notifyAutomationEditor(theme, isLight);
  notifyThemeChange(theme);
  return theme;
}

/** 兼容旧接口：布尔值 → light / dark。 */
export function applyTheme(isLight) {
  return applyThemeById(isLight ? THEME_LIGHT : THEME_DARK);
}

export function readLocalTheme() {
  return getThemeById(readStoredThemeId()).family === 'light';
}

const themeListeners = new Set();

/** 订阅主题变化（主题切换器用它刷新选中态）。 */
export function onThemeChanged(fn) {
  themeListeners.add(fn);
  return () => themeListeners.delete(fn);
}

function notifyThemeChange(theme) {
  themeListeners.forEach((fn) => {
    try { fn(theme); } catch (e) { console.error(e); }
  });
}

function notifyAutomationEditor(theme, isLight) {
  try {
    const frame = document.getElementById('automationFrame');
    if (frame && frame.contentWindow) {
      frame.contentWindow.postMessage({
        source: 'macro-forge-host',
        type: 'theme-change',
        theme: isLight ? THEME_LIGHT : THEME_DARK,
        themeId: theme.id,
      }, '*');
    }
  } catch (e) { /* 忽略 */ }
}

/**
 * 启动时定主题。
 *
 * **真相源是后端参数 `webui.UI_THEME`**（全局参数 → WebUI 行为 → 界面主题）。
 * 前端只把它当"首帧防闪烁缓存"用：index.html 头部脚本先按 localStorage 上色，
 * 这里拿到后端值后立刻覆盖 —— 所以「保存并写入配置」后重开软件一定保持主题。
 *
 * API 不可用（静态预览 / 后端未起）时回退到缓存值。
 */
export async function initThemeFromServer() {
  try {
    const data = await apiCall('get_global_params');
    const webuiSection = data && data.sections && data.sections.webui;
    const row = webuiSection
      ? (webuiSection.rows || []).find((r) => r.key === 'UI_THEME')
      : null;
    if (row && getThemeById(String(row.value))) {
      applyThemeById(String(row.value));
      return;
    }
  } catch (e) {
    /* 后端不可用 → 用缓存 */
  }
  applyThemeById(readStoredThemeId());
}

/** 预览用的「未保存」标记：params.js 改了主题下拉但还没点保存时置位。 */
let previewDirty = false;

export function setThemePreviewDirty(dirty) {
  previewDirty = Boolean(dirty);
}

export function isThemePreviewDirty() {
  return previewDirty;
}
