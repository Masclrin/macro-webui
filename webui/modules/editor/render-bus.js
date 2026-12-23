// 渲染总线 —— 让 `selection.js` 这类"比 action-list-render 更底层"的模块
// 也能请求"重渲染某个小窗"，而又不产生循环依赖。
//
// 背景（2026-10-12 踩到的坑）：
// `selection.js` 不能 `import { renderViewList } from './action-list-render.js'`
// —— action-list-render 又要 import selection（框选/多选），会形成循环依赖。
// 之前图省事用了 `state.renderActionList(view)`，结果 index.js 里那个钩子被覆盖成
// `() => { const v = getFocusedView(); if (v) renderViewList(v); }`
// ——**忽略传入的小窗、永远只渲染"聚焦小窗"**。
// 于是跨窗剪切时"源小窗"永远刷不到新数据，界面上看就是"源没被移除"（实际数据已删）。
//
// 这个模块只有 10 行、不 import 任何东西，作为中间人最安全：
//   · action-list-render.js 在定义完 renderViewList 后 `setViewRenderer(renderViewList)`；
//   · 任何模块都可以 `renderView(view)` 请求重渲染指定小窗。
let viewRenderer = null;

export function setViewRenderer(fn) {
  viewRenderer = typeof fn === 'function' ? fn : null;
}

/** 请求重渲染指定小窗（未注册渲染器时静默忽略；传空则不做事）。 */
export function renderView(view) {
  if (!view || typeof viewRenderer !== 'function') return false;
  viewRenderer(view);
  return true;
}
