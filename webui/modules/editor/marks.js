// 动作行颜色标记（highlight marks）—— 前端半边。
//
// 目标：在很长的宏里给动作/注释行"上色"，方便肉眼定位"这段是重点 / 这段待改 /
// 这段已验证"。标记**纯阅读辅助**：不写进宏文件、不参与执行、不影响引擎。
//
// 存储（与测试点同构，但**独立文件**）
//   宏/xxx.json  →  宏/.xxx.macrostyl.json
//   { marks: [{path:[..], fp:"动作指纹", color:"red", label:"kd a 10"}] }
//   · 后端 read_marks 会按 fp 把 path 重新对齐到**当前磁盘行**；
//   · 为什么不用 .macrotest.json：那个文件参与执行切片，改个颜色不该让引擎
//     把预编译缓存判脏（引擎按伴生文件 mtime 判过期）。
//
// 内存模型（关键设计）
//   tab.marksByAction : WeakMap<动作对象, colorId>
//   直接把颜色挂在 **动作对象本身** 上，而不是挂在行号/路径上：
//     · 插入/删除 → 其他行的 path 会整体漂移，但对象引用不变，标记自动跟随；
//     · 拖动整组、跨窗移动 → 搬的就是同一个对象引用，标记跟着走；
//     · 删除该动作 → 对象被回收，标记自然消失（WeakMap 不泄漏）；
//     · 复制/粘贴出来的是 cloneAction 的新对象 → 不继承标记（符合"标注针对
//       某个具体动作"的直觉，避免一粘贴就到处都是颜色）。
//   只有"写盘"和"从盘里读"才需要路径 —— 用 walkRowsWithPath() 现场推导。
//
// 交互
//   右键动作行 → 弹出 6 色取色盘 + "清除标记"；Esc / 点空白关闭。
//   （不用快捷键占用，避免和 c 注释、Ctrl+C/X/V、Del 冲突）

import { state } from '../core/state.js';
import { apiCall } from '../core/api.js';
import { showToast } from '../core/dom.js';
import { renderView } from './render-bus.js';

/** 色板 id —— 必须与后端 macro_io.marks.MARK_COLORS 一致，具体色值在 CSS 里。 */
export const MARK_COLORS = ['red', 'orange', 'yellow', 'green', 'blue', 'purple'];

export const MARK_LABELS = {
  red: '红 · 重点/危险',
  orange: '橙 · 待改',
  yellow: '黄 · 注意',
  green: '绿 · 已验证',
  blue: '蓝 · 参考',
  purple: '紫 · 疑问',
};

// ── 内存模型 ────────────────────────────────────────────────

/** 取某个 view（或 tab）的「动作对象 → 颜色」表。挂 tab 上，多小窗共享同一份。 */
export function marksMapOf(view) {
  if (!view) return new WeakMap();
  let owner = view;
  if (view.tabId) {
    const tab = state.editorTabs.find((t) => t.id === view.tabId);
    if (tab) owner = tab;
  }
  if (!(owner.marksByAction instanceof WeakMap)) owner.marksByAction = new WeakMap();
  return owner.marksByAction;
}

/** 深度优先摊平：[[path, action], ...]（容器动作 loop/pack 先产出自身，再下钻其块）。 */
export function walkRowsWithPath(rows, parentPath = [], out = []) {
  (Array.isArray(rows) ? rows : []).forEach((action, index) => {
    const path = [...parentPath, index];
    out.push([path, action]);
    if (Array.isArray(action) && (action[0] === 'loop' || action[0] === 'pack') && Array.isArray(action[2])) {
      walkRowsWithPath(action[2], path, out);
    }
  });
  return out;
}

/** 当前 view/tab 里被标记的项：[{path, color, row}]（写盘用，row 供后端算指纹）。 */
export function collectMarks(owner) {
  return collectMarkEntries(owner).map(({ path, color, row }) => ({ path, color, row }));
}

/** 写盘条目：必须从一个稳定的 owner（tab）取，不能用已切到别的宏的 view。 */
function collectMarkEntries(owner) {
  if (!owner) return [];
  const map = owner.marksByAction instanceof WeakMap ? owner.marksByAction : marksMapOf(owner);
  const out = [];
  walkRowsWithPath(owner.rows).forEach(([path, action]) => {
    const color = map.get(action);
    if (color) out.push({ path, color, row: action });
  });
  return out;
}

function tabFor(owner) {
  if (!owner) return null;
  if (Array.isArray(state.editorTabs) && state.editorTabs.includes(owner)) return owner;
  if (owner.tabId) return state.editorTabs.find((t) => t.id === owner.tabId) || null;
  return null;
}

// ── 标记搬迁（2026-10-19）──────────────────────────────────
//
// 颜色挂在**对象**上，所以凡是"旧对象被换掉/克隆成新对象"的地方，都必须显式过继，
// 否则颜色就丢了。需要过继的四类路径：
//   · 粘贴（复制/剪切 → cloneAction → 新对象）
//   · 整组移动 / 跨窗拖拽（先 clone 再删源）
//   · 注释 ⇄ 恢复（整行动作被替换成 note / 被还原）
//   · 修改动作内容（表单保存时 info.container[i] = 新的 action）
// 撤销/重做不走这里 —— undo 快照里直接存了 path→颜色（见 undo.js）。

/** 读某个动作对象的颜色（没有标记返回 null）。 */
export function markOf(view, action) {
  return marksMapOf(view).get(action) || null;
}

/** 把 fromAction 的标记过继给 toAction（同值替换场景：注释⇄恢复、改内容）。 */
export function inheritMark(view, fromAction, toAction) {
  if (!view || !fromAction || !toAction || fromAction === toAction) return null;
  const map = marksMapOf(view);
  const color = map.get(fromAction);
  if (!color) return null;
  map.set(toAction, color);
  return color;
}

/** 批量写入颜色（粘贴 / 移动后调用）：pairs = [[动作对象, 颜色], ...]。 */
export function applyMarkColors(view, pairs) {
  if (!view || !Array.isArray(pairs) || !pairs.length) return 0;
  const map = marksMapOf(view);
  let n = 0;
  pairs.forEach(([action, color]) => {
    if (action && color) { map.set(action, color); n += 1; }
  });
  return n;
}

/** 把 tab 里的标记导成可序列化列表（undo 快照用）：[[pathKey, color], ...]。 */
export function collectMarksOfTab(tab) {
  const out = [];
  if (!tab) return out;
  const map = tab.marksByAction instanceof WeakMap ? tab.marksByAction : null;
  if (!map) return out;
  walkRowsWithPath(tab.rows).forEach(([path, action]) => {
    const color = map.get(action);
    if (color) out.push([path.join('.'), color]);
  });
  return out;
}

/** 按 pathKey 列表重建 tab 的标记表（undo/redo 恢复快照时调用）。 */
export function restoreMarksForTab(tab, list) {
  const map = new WeakMap();
  if (tab && Array.isArray(list) && list.length) {
    const byPath = new Map();
    walkRowsWithPath(tab.rows).forEach(([p, action]) => byPath.set(p.join('.'), action));
    list.forEach((pair) => {
      if (!Array.isArray(pair) || pair.length < 2) return;
      const action = byPath.get(String(pair[0]));
      if (action && pair[1]) map.set(action, pair[1]);
    });
  }
  if (tab) tab.marksByAction = map;
  return map;
}

// ── 读 / 写 ─────────────────────────────────────────────────

/**
 * 从伴生文件读取标记并挂到动作对象上。
 * 打开宏 / 重新加载时调用；失败视为"没有标记"，不打断打开流程。
 */
export async function loadMarksForTab(tab) {
  if (!tab || !tab.path) return [];
  let marks = [];
  try {
    // ★ 把编辑器当前行一起传过去：锚点匹配必须基于「用户看到的那份数据」，
    //   不能用磁盘原始行（大小写/默认值/未保存改动会让 fp 永远对不上）。
    const ret = await apiCall('read_marks', tab.path, tab.rows);
    marks = Array.isArray(ret && ret.marks) ? ret.marks : [];
  } catch (e) {
    marks = [];
  }
  const map = new WeakMap();
  if (marks.length) {
    // path 已是后端按当前磁盘行解析过的结果 → 按 path 找到动作对象挂色
    const byPath = new Map();
    walkRowsWithPath(tab.rows).forEach(([p, action]) => byPath.set(p.join('.'), action));
    marks.forEach((m) => {
      const action = byPath.get((m.path || []).join('.'));
      if (action) map.set(action, m.color);
    });
  }
  tab.marksByAction = map;
  return marks;
}

const _saveTimers = new Map();

/** 去抖写盘（连续点几次颜色只发一次请求）。 */
export function persistMarks(view, { silent = true } = {}) {
  const tab = tabFor(view);
  if (!tab || !tab.path) return;
  const path = tab.path;
  const prev = _saveTimers.get(path);
  if (prev) clearTimeout(prev);

  // ⚠️ 闭包捕获的是 tab，不是 view：350ms 内用户切了小窗，view.tabId 已变，
  //    继续用 view 会把 B 的标记写进 A 的文件（或把 A 写成空 → 删伴生文件）。
  _saveTimers.set(path, setTimeout(async () => {
    _saveTimers.delete(path);
    if (!(state.editorTabs || []).includes(tab)) return; // 标签已关，别写空文件
    try {
      const entries = collectMarkEntries(tab);
      await apiCall('save_marks', path, entries, tab.rows);
      if (!silent) showToast(entries.length ? `已保存 ${entries.length} 个行标记` : '已清除全部行标记');
    } catch (e) {
      showToast(`保存行标记失败: ${e.message}`);
    }
  }, 350));
}

/** 立即写盘（试运行 / 关闭标签前调用）。 */
export async function persistMarksNow(view) {
  const tab = tabFor(view);
  if (!tab || !tab.path) return;   // 没有 tab 绝不写空列表，否则会删掉别人的伴生文件
  const path = tab.path;
  const prev = _saveTimers.get(path);
  if (prev) {
    clearTimeout(prev);
    _saveTimers.delete(path);
  }
  try {
    const entries = collectMarkEntries(tab);
    await apiCall('save_marks', path, entries, tab.rows);
  } catch (e) {
    /* 关闭/运行前静默失败即可 */
  }
}

/** flush 所有标签的待写标记（引擎启动前 / 保存重载 / 关闭标签前调用）。 */
export async function flushAllPendingMarks() {
  const tabs = (state && state.editorTabs) || [];
  await Promise.all(tabs.filter((t) => t && t.path).map((t) => persistMarksNow(t)));
}

// ── 交互：右键取色盘 ────────────────────────────────────────

let menuEl = null;

function closeMenu() {
  if (menuEl && menuEl.parentElement) menuEl.parentElement.removeChild(menuEl);
  menuEl = null;
  document.removeEventListener('keydown', onMenuKey, true);
  document.removeEventListener('mousedown', onDocMouseDown, true);
}

function onMenuKey(e) {
  if (e.key === 'Escape') {
    e.preventDefault();
    e.stopPropagation();
    closeMenu();
  }
}

function onDocMouseDown(e) {
  if (menuEl && !menuEl.contains(e.target)) closeMenu();
}

function buildMenu() {
  const el = document.createElement('div');
  el.className = 'mark-menu';
  const title = document.createElement('div');
  title.className = 'mark-menu-title';
  title.textContent = '行标记';
  el.appendChild(title);

  const grid = document.createElement('div');
  grid.className = 'mark-menu-grid';
  MARK_COLORS.forEach((id) => {
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'mark-swatch';
    b.dataset.markColor = id;
    b.title = MARK_LABELS[id] || id;
    b.textContent = '';
    grid.appendChild(b);
  });
  el.appendChild(grid);

  const clear = document.createElement('button');
  clear.type = 'button';
  clear.className = 'mark-menu-clear';
  clear.dataset.markClear = '1';
  clear.textContent = '清除标记';
  el.appendChild(clear);
  return el;
}

/**
 * 在窗格容器上做右键事件委托（每个 view 一行动作）。
 * 与 action-list-render 的其它委托监听并存：这里只在右键时接管。
 */
export function initMarkMenu(container, resolveView, onMarkChanged) {
  if (!container || container.dataset.markMenuReady === '1') return;
  container.dataset.markMenuReady = '1';

  container.addEventListener('contextmenu', (e) => {
    const tel = e.target instanceof Element ? e.target : (e.target && e.target.parentElement);
    const li = tel && tel.closest('li');
    const paneEl = tel && tel.closest('.editor-pane');
    // ⚠️ resolveView 收的是**小窗 DOM**（内部读 paneEl.dataset.viewId），不是 id 字符串
    const view = paneEl ? resolveView(paneEl) : null;
    if (!view || !li || !li.dataset.lineKey || li.dataset.lineKind !== 'action') return;
    if (li.classList.contains('action-inline-editor')) return;

    e.preventDefault();
    e.stopPropagation();

    const key = li.dataset.lineKey;
    const path = key.split('.').map((n) => parseInt(n, 10)).filter((n) => Number.isInteger(n));
    const action = (() => {
      let container2 = view.rows;
      for (let i = 0; i < path.length; i += 1) {
        if (!Array.isArray(container2)) return null;
        const cur = container2[path[i]];
        if (i === path.length - 1) return cur;
        if (!Array.isArray(cur) || (cur[0] !== 'loop' && cur[0] !== 'pack')) return null;
        container2 = cur[2];
      }
      return null;
    })();

    closeMenu();
    menuEl = buildMenu();
    menuEl.dataset.markFor = key;
    document.body.appendChild(menuEl);

    // 贴着鼠标弹出，并夹取到视口内
    const rect = menuEl.getBoundingClientRect();
    const left = Math.min(e.clientX, window.innerWidth - rect.width - 8);
    const top = Math.min(e.clientY, window.innerHeight - rect.height - 8);
    menuEl.style.left = `${Math.max(8, left)}px`;
    menuEl.style.top = `${Math.max(8, top)}px`;

    menuEl.addEventListener('mousedown', (ev) => ev.stopPropagation());
    menuEl.addEventListener('click', (ev) => {
      const sw = ev.target.closest('.mark-swatch');
      const clearBtn = ev.target.closest('[data-mark-clear]');
      if (!sw && !clearBtn) return;
      ev.preventDefault();
      ev.stopPropagation();
      const map = marksMapOf(view);
      if (clearBtn) map.delete(action);
      else map.set(action, sw.dataset.markColor);
      closeMenu();
      renderView(view);
      // 颜色变化也算"一步编辑"：由调用方压撤销栈 + 落盘
      // （不在这里直接 import undo.js —— undo.js 依赖本模块，会形成环）
      if (typeof onMarkChanged === 'function') onMarkChanged(view);
      else persistMarks(view);
    });

    document.addEventListener('keydown', onMenuKey, true);
    document.addEventListener('mousedown', onDocMouseDown, true);
  });
}

/** Esc 时若菜单开着就关掉（供编辑器统一 Esc 处理调用）。 */
export function dismissMarkMenu() {
  if (menuEl) closeMenu();
  return true;
}
