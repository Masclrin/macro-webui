// 多选 + 剪贴板 + 批量操作（2026-10-12）。
//
// 交互约定（用户确认版）：
//   · 左键点某一行            → 单选（原行为不变），同时清空多选块；
//                                这一行本身**仍算已选中**（可 Ctrl+C/X，也能与 Ctrl 混成块）
//   · Ctrl + 左键点某一行      → 切换该行是否被选中（可夹杂单击，凑出任意多选）
//   · Ctrl + 左键拖拽          → 拉出框选矩形，框住的动作行**追加**到现有选择
//   · 空白区左键拖拽           → **什么都不做**（不允许空白区框选；
//                                无修饰键的左键拖拽落在动作行上就是"单动作移动"）
//   · 选中 1~N 个后左键拖拽    → 整组移动（即"剪切到新位置"，同窗/跨窗均可）
//   · Ctrl+C / Ctrl+X / Ctrl+V → 复制 / 剪切（原动作置浅灰蒙版）/ 粘贴到点击位置
//   · Del / Backspace          → 删除选中（单选走原逻辑，多选批量删）
//   · Esc                      → 取消剪切蒙版与多选
//
// 数据模型：
//   view.selectedActionPaths : Set<pathKey>  多选真相源
//   view.selectedActionPath  : Array|null    锚点（保留，21 处旧代码继续用）
//   state.editorClipboard    : 剪贴板，**全局一份**（第五轮撤回"每小窗一份"）：
//                              { items, cutPaths, fromViewId, fromTabId, cut }
//     → A 窗多选 → Ctrl+C/X → 焦点切到 B 窗 → 选中某行 → Ctrl+V 粘到该行下方。
//     剪贴板同时是「待剪切浅灰蒙版」的唯一真相源。
//
// 路径规范：`pathKey` 用 "1.2" 表示 loop[1] 内的第 2 项。批量操作统一走
// `normalizePaths()`：① 丢掉"已选祖先的子孙"（选了 loop 头就连带其内部）；
//                       ② 删除/移动时按「深 → 浅、同层索引降序」排，保证 splice 不移位。

import { state } from '../core/state.js';
import { showToast } from '../core/dom.js';
import { pathKey, keyToPath, cloneAction, isLoopAction } from './action-model.js';
import {
  getActionAndContainerByPath,
  getContainerForTarget,
  resolveInsertTargetAfterSelection,
  isPathPrefix,
  clearExpandedLoopKeysByPrefix,
  setSelectedLine,
  shiftBreakpointsForInsert,
  shiftBreakpointsForRemove,
} from './action-ops.js';
import { pushUndoForView, beginUndoGroup, endUndoGroup } from './undo.js';
import { marksMapOf, persistMarks } from './marks.js';
import { renderView } from './render-bus.js';

export {
  getActionAndContainerByPath,
  getContainerForTarget,
  resolveInsertTargetAfterSelection,
  isPathPrefix,
  clearExpandedLoopKeysByPrefix,
  setSelectedLine,
} from './action-ops.js';

// ── 路径工具 ────────────────────────────────────────────────

/** 文档序：浅 → 深、同层索引升序（复制/收集用）。 */
function cmpDocOrder(a, b) {
  if (a.length !== b.length) return a.length - b.length;
  for (let i = 0; i < a.length; i += 1) {
    if (a[i] !== b[i]) return a[i] - b[i];
  }
  return 0;
}

/** 删除序：深 → 浅、同层索引降序（splice 不移位）。 */
function cmpRemovalOrder(a, b) {
  return cmpDocOrder(b, a);
}

/**
 * 规范化一组路径：
 *   ① 丢弃"已选祖先的子孙"（选了 loop 头就连带其内部，避免重复删/重复插）；
 *   ② 去重；
 *   ③ 输出文档序。
 */
export function normalizePaths(paths) {
  const seen = new Set();
  const uniq = [];
  (Array.isArray(paths) ? paths : []).forEach((p) => {
    if (!Array.isArray(p) || !p.length) return;
    const k = pathKey(p);
    if (seen.has(k)) return;
    seen.add(k);
    uniq.push([...p]);
  });
  uniq.sort(cmpDocOrder);
  const out = [];
  uniq.forEach((p) => {
    if (out.some((q) => isPathPrefix(q, p))) return; // 祖先已在结果里 → 丢子孙
    out.push(p);
  });
  return out;
}

function ensureSel(view) {
  if (!view) return null;
  if (!(view.selectedActionPaths instanceof Set)) view.selectedActionPaths = new Set();
  return view.selectedActionPaths;
}

// ── 选择 ────────────────────────────────────────────────────

/**
 * 当前选中的路径集合（文档序）。
 *
 * ⚠️ 兼容关键：`view.selectedActionPaths`（多选集合）可能为空，而用户只是
 * **普通单击**了某一行（只设置了锚点 `view.selectedActionPath`）。
 * 用户明确要求"单点选中动作后，此动作允许被剪切复制等操作"，
 * 所以这里要把锚点也算进选中集合 —— 否则普通单击后 Ctrl+C/X 什么都拿不到。
 */
export function selectedPaths(view) {
  if (!view) return [];
  const set = ensureSel(view);
  let keys = set && set.size ? Array.from(set) : [];
  if (!keys.length && Array.isArray(view.selectedActionPath) && view.selectedActionPath.length) {
    keys = [pathKey(view.selectedActionPath)];
  }
  return normalizePaths(keys.map(keyToPath));
}

/** 锚点（若多选集合为空则它是唯一选中项）。 */
function anchorPath(view) {
  return Array.isArray(view?.selectedActionPath) && view.selectedActionPath.length
    ? [...view.selectedActionPath] : null;
}

/** 多选集合 + 锚点（去重、规范化）——供"往现有选择里加"的场景用。 */
function currentSelectionSeeds(view) {
  const set = ensureSel(view);
  const seeds = set && set.size ? Array.from(set).map(keyToPath) : [];
  const anchor = anchorPath(view);
  if (anchor && !(set && set.has(pathKey(anchor)))) seeds.push(anchor);
  return seeds;
}

export function clearSelection(view) {
  const set = ensureSel(view);
  if (set) set.clear();
}

export function isSelected(view, path) {
  if (!view) return false;
  if (pathKey(anchorPath(view) || []) === pathKey(path)) return true;
  const set = ensureSel(view);
  return !!set && set.has(pathKey(path));
}

/** 全选当前小窗里所有**动作行**（含展开出来的 loop 内部行）。 */
export function selectAllInView(view) {
  const list = view && view.listEl;
  if (!list) return 0;
  const keys = [];
  list.querySelectorAll('li[data-line-kind="action"]').forEach((li) => {
    if (li.dataset.lineKey) keys.push(keyToPath(li.dataset.lineKey));
  });
  const paths = normalizePaths(keys);
  setSelection(view, paths);
  return paths.length;
}

/** 用一组路径覆盖当前选择（同时把锚点设成最后一个）。 */
export function setSelection(view, paths) {
  const set = ensureSel(view);
  if (!set) return;
  set.clear();
  const norm = normalizePaths(paths);
  norm.forEach((p) => set.add(pathKey(p)));
  if (norm.length) setSelectedLine(view, norm[norm.length - 1], 'action');
  else setSelectedLine(view, null, 'action');
}

/** 在现有选择的基础上**追加**一组路径（框选用：用户说"框选要能增加选择"）。 */
export function addToSelection(view, paths) {
  if (!view) return;
  setSelection(view, [...currentSelectionSeeds(view), ...(paths || [])]);
}

/** Ctrl+单击：切换某一行的选中态（会先带上锚点，普通单击过的行也能被混进来）。 */
export function toggleSelection(view, path) {
  const set = ensureSel(view);
  if (!set || !Array.isArray(path) || !path.length) return;
  const k = pathKey(path);
  if (set.has(k)) {
    set.delete(k);
    if (pathKey(anchorPath(view) || []) === k) {
      const first = Array.from(set)[0];
      setSelectedLine(view, first ? keyToPath(first) : null, 'action');
    }
    return;
  }
  // 普通单击过的行（只在锚点里）也要能混进块里 → 种子带上锚点
  const next = normalizePaths([...currentSelectionSeeds(view), path]);
  set.clear();
  next.forEach((p) => set.add(pathKey(p)));
  setSelectedLine(view, path, 'action');
}

// ── 收集 / 剪贴板（**全局一份**）────────────────────────────
//
// 2026-10-12 第五轮：用户实测后要求**撤回"每小窗独立剪贴板"**，恢复为全局一份。
// 目标用法就是：A 窗多选 → Ctrl+C/X → 焦点切到 B 窗 → 选中某行 → Ctrl+V
// 粘到 B 窗该行下方（跨窗粘贴必须可用）。

/** 当前剪贴板（全局一份）。 */
export function currentClipboard() {
  return state.editorClipboard || null;
}

/**
 * 收集当前选中项（深拷贝 + 文档序）。
 *
 * 颜色（行标记）**不在动作数据里**（那会污染宏文件），所以这里额外把每个动作
 * 当前的标记色一起收集起来 —— 剪贴板靠它把高亮"带过去"（用户要求：粘贴/剪切
 * 要同步高亮）。测试点不跟着走（用户明确要求不需要）。
 */
export function collectSelection(view) {
  const out = [];
  const markMap = marksMapOf(view);
  selectedPaths(view).forEach((p) => {
    const info = getActionAndContainerByPath(view, p);
    if (info) out.push({ path: p, action: cloneAction(info.action), color: markMap.get(info.action) || null });
  });
  return out;
}

export function clearCutMarks() {
  const clip = state.editorClipboard;
  if (clip && clip.cut) {
    clip.cut = false;
    clip.cutPaths = [];
  }
  refreshCutMarks();
}

/** 某个小窗当前应显示"待剪切"蒙版的 pathKey 集合（只给源标签所在的小窗打）。 */
export function cutKeysForView(view) {
  const clip = state.editorClipboard;
  if (!clip || !clip.cut || !view || view.tabId == null) return new Set();
  if (view.tabId !== clip.fromTabId) return new Set();
  if (!Array.isArray(clip.cutPaths) || !clip.cutPaths.length) return new Set();
  return new Set(clip.cutPaths);
}

function refreshCutMarks() {
  state.editorViews.forEach((v) => {
    if (!v || !v.listEl) return;
    const set = cutKeysForView(v);
    v.listEl.querySelectorAll('li[data-line-kind="action"]').forEach((li) => {
      li.classList.toggle('cut', set.has(li.dataset.lineKey));
    });
  });
}

export function isCutMarked(view, path) {
  return cutKeysForView(view).has(pathKey(path));
}

export function copySelection(view) {
  const items = collectSelection(view);
  if (!items.length) { showToast('请先选择要复制的动作（单击 / Ctrl+单击 / Ctrl+拖拽框选）'); return false; }
  state.editorClipboard = {
    items: items.map((i) => i.action),
    // 与 items 一一对应的高亮色（null = 该行没标记）；粘贴时写回新对象
    marks: items.map((i) => i.color || null),
    cutPaths: [],
    fromViewId: view.id,
    fromTabId: view.tabId,
    cut: false,
  };
  refreshCutMarks();
  showToast(`已复制 ${items.length} 个动作（可在任意小窗 Ctrl+V 粘贴）`);
  return true;
}

export function cutSelection(view) {
  const items = collectSelection(view);
  if (!items.length) { showToast('请先选择要剪切的动作（单击 / Ctrl+单击 / Ctrl+拖拽框选）'); return false; }
  state.editorClipboard = {
    items: items.map((i) => i.action),
    marks: items.map((i) => i.color || null),
    cutPaths: items.map((i) => pathKey(i.path)),
    fromViewId: view.id,
    fromTabId: view.tabId,
    cut: true,
  };
  // 原动作置浅灰蒙版（仍留在原处，粘贴时才真正移除）
  refreshCutMarks();
  showToast(`已剪切 ${items.length} 个动作（原动作置灰），到目标位置后按 Ctrl+V 粘贴`);
  return true;
}

// ── 删除 ────────────────────────────────────────────────────

export function deleteSelection(view) {
  const items = collectSelection(view);
  if (!items.length) return false;

  beginUndoGroup();
  try {
    // ⚠️ items 的元素是 { path, action } 对象，不是路径数组。
    // 直接 sort(cmpRemovalOrder) 会把对象喂给按数组比较的函数：
    // a.length 为 undefined → 比较恒返回 0 → 排序不生效 → 变成"按文档升序删除"。
    // 删掉靠前的行后后面的行整体前移，接下来的下标就落到**未选中的行**上，
    // 表现为"多选删除会额外删掉所选动作下方的若干未选动作"。
    // 必须显式按 path 比较（深 → 浅、同层索引降序），才能保证 splice 不移位。
    const ordered = [...items].sort((x, y) => cmpRemovalOrder(x.path, y.path));
    const rootRemoved = [];
    let minRoot = Infinity;
    ordered.forEach(({ path }) => {
      const info = getActionAndContainerByPath(view, path);
      if (!info) return;
      const wasRoot = info.container === view.rows;
      const idx = info.index;
      info.container.splice(idx, 1);
      if (wasRoot) {
        rootRemoved.push(idx);
        if (idx < minRoot) minRoot = idx;
        shiftBreakpointsForRemove(view, idx);
      }
      clearExpandedLoopKeysByPrefix(view, path);
    });
    // 测试点：上面已按删除序逐个 shift，无需再补
    clearSelection(view);
    // 被删的行可能正挂着"待剪切"蒙版 → 一并取消
    clearCutMarks();

    // 锚点落到"原最小被删下标"处（夹到末行）
    if (view.rows.length && Number.isFinite(minRoot)) {
      const idx = Math.max(0, Math.min(minRoot, view.rows.length - 1));
      setSelectedLine(view, [idx], 'action');
    } else if (!view.rows.length) {
      setSelectedLine(view, null, 'action');
    }
    refreshCutMarks();
  } finally {
    endUndoGroup();
    pushUndoForView(view);
  }
  return true;
}

// ── 粘贴 ────────────────────────────────────────────────────

/**
 * 定位"剪切源"。⚠️ 不能只认小窗：用户很可能把**同一个小窗**切到了别的宏
 * （表现为"跨标签剪切"），这时源标签只是没有小窗显示它，`tab.rows` 还在。
 * 返回 { rows, bpOwner, expandedOwner, view }；view 可能为 null。
 */
function resolveCutSource(clip) {
  let view = state.editorViews.find((v) => v.id === clip.fromViewId) || null;
  if (!view || view.tabId !== clip.fromTabId) {
    view = state.editorViews.find((v) => v.tabId === clip.fromTabId) || null;
  }
  if (view) {
    return { rows: view.rows, bpOwner: view, expandedOwner: view, view };
  }
  const tab = state.editorTabs.find((t) => t.id === clip.fromTabId) || null;
  if (tab) {
    // 直接操作 tab.rows；测试点挂在 tab 上（view.breakpoints === tab.breakpoints，同一引用）
    return { rows: tab.rows, bpOwner: tab, expandedOwner: null, view: null };
  }
  return null;
}

/** 源小窗若还看得到，必须重渲染（selection.js 不能反向 import 渲染模块 → 走 state 钩子）。 */
function rerender(view) {
  renderView(view);   // 走渲染总线（不能反向 import action-list-render，会循环依赖）
}

/**
 * 把剪贴板粘贴到 `view` 的当前插入目标（锚点行之后）。
 * 剪贴板是"剪切"来的 → 先把原动作从**源标签**里移除（下标同步平移）。
 * 剪贴板是**全局一份**：A 窗复制/剪切 → 焦点切到 B 窗 → Ctrl+V 就粘到 B 窗
 * （跨小窗 / 跨标签都走这条路）。
 */
export function pasteClipboard(view) {
  const clip = state.editorClipboard;
  if (!clip || !Array.isArray(clip.items) || !clip.items.length) {
    showToast('剪贴板为空（先用 Ctrl+C 复制或 Ctrl+X 剪切）');
    return false;
  }

  const target = resolveInsertTargetAfterSelection(view);
  const container = getContainerForTarget(view, target);
  if (!Array.isArray(container)) { showToast('粘贴目标无效'); return false; }

  beginUndoGroup();
  let ok = false;
  try {
    let insertIndex = Math.max(0, Math.min(Number(target.index) || 0, container.length));

    // ① 剪切语义：先把原动作从**源标签**里删掉
    //    （⚠️ 按 tab 找，而不是按小窗 —— 同一个小窗切到别的宏也算"跨标签剪切"）
    if (clip.cut) {
      const src = resolveCutSource(clip);
      if (src) {
        const pseudo = { rows: src.rows, expandedLoopPathKeys: src.expandedOwner
          ? src.expandedOwner.expandedLoopPathKeys : null };
        const paths = normalizePaths((clip.cutPaths || []).map(keyToPath));
        const ordered = [...paths].sort(cmpRemovalOrder);
        const rootRemoved = [];
        ordered.forEach((p) => {
          const info = getActionAndContainerByPath(pseudo, p);
          if (!info) return;
          // 源数组就是目标容器（同标签同层级）且被删行在落点之前 → 插入下标左移
          if (src.rows === container && info.index < insertIndex) insertIndex -= 1;
          const wasRoot = info.container === src.rows;
          const idx = info.index;
          info.container.splice(idx, 1);
          if (wasRoot) rootRemoved.push(idx);
          clearExpandedLoopKeysByPrefix(pseudo, p);
        });
        // 顶层删除 → 测试点左移（降序逐个 shift；tab 与 view 共享同一 Set）
        rootRemoved.sort((a, b) => b - a).forEach((i) => shiftBreakpointsForRemove(src.bpOwner, i));
        rerender(src.view);
      }
      // 找不到源（标签被关了）→ 退化成"只粘贴不删除"，不报错
      clearCutMarks();
    }

    // ② 插入（深拷贝，剪贴板可重复粘贴）
    //    高亮色在剪贴板里与 items 一一对应 → 写到新对象上（用户要求：粘贴/剪切同步高亮）。
    //    测试点**不跟着走**（它属于"执行配置"，用户明确要求不需要复制）。
    insertIndex = Math.max(0, Math.min(insertIndex, container.length));
    const inserted = [];
    const markMap = marksMapOf(view);
    let copiedMarks = 0;
    clip.items.forEach((action, i) => {
      const clone = cloneAction(action);
      container.splice(insertIndex + i, 0, clone);
      const color = Array.isArray(clip.marks) ? clip.marks[i] : null;
      if (color) { markMap.set(clone, color); copiedMarks += 1; }
      inserted.push([...(target.type === 'root' ? [] : target.loopPath), insertIndex + i]);
      if (target.type === 'root') shiftBreakpointsForInsert(view, insertIndex + i);
    });

    if (target.type === 'loop') view.expandedLoopPathKeys.add(pathKey(target.loopPath));

    // ③ 选中刚粘进来的这一组，方便连续操作
    setSelection(view, inserted);
    if (copiedMarks) persistMarks(view);   // 高亮随粘贴落盘

    // ④ 剪切粘贴完成后，这份剪贴板退化为"复制"（避免第二次粘贴又去删一遍）
    if (clip.cut) {
      clip.cut = false;
      clip.cutPaths = [];
      refreshCutMarks();
      // 剪切源可能少了几行 → 让它的标记文件也跟着更新（fp 锚点会自然丢弃已删行）
      const srcView = clip.fromTabId != null
        ? state.editorViews.find((v) => v.tabId === clip.fromTabId) : null;
      if (srcView && srcView !== view) persistMarks(srcView);
    }
    ok = true;
  } finally {
    endUndoGroup();
    if (ok) pushUndoForView(view);
  }
  return ok;
}

// ── 移动（整组） ────────────────────────────────────────────

/**
 * 把 srcView 里的一组路径整体移动到 dstView 的 target 位置。
 * srcView === dstView 时就是"同窗整组移动"；不同就是"跨窗移动"。
 * 与 `moveActionToTarget`（单动作）并存：单动作仍走老函数，行为完全不变。
 */
export function moveActions(srcView, paths, dstView, target) {
  if (!srcView || !dstView || !target) return false;
  const norm = normalizePaths(paths);
  if (!norm.length) return false;

  // 不允许把容器动作（loop / pack）拖进它自己的内部
  if (target.type === 'loop' && norm.some((p) => isPathPrefix(p, target.loopPath))) {
    showToast('不能把动作拖进它自己的内部');
    return false;
  }

  const container = getContainerForTarget(dstView, target);
  if (!Array.isArray(container)) return false;

  beginUndoGroup();
  let ok = false;
  try {
    // 先深拷贝要搬的内容（删了就拿不到了）
    // 颜色不在动作数据里 → 与 clones 一一对应另存一份，搬完再写回新对象
    const clones = [];
    const cloneColors = [];
    const srcMarks = marksMapOf(srcView);
    norm.forEach((p) => {
      const info = getActionAndContainerByPath(srcView, p);
      if (info) {
        clones.push(cloneAction(info.action));
        cloneColors.push(srcMarks.get(info.action) || null);
      }
    });
    if (!clones.length) return false;

    let insertIndex = Math.max(0, Math.min(Number(target.index) || 0, container.length));
    const ordered = [...norm].sort(cmpRemovalOrder);
    const rootRemovedSrc = [];
    ordered.forEach((p) => {
      const info = getActionAndContainerByPath(srcView, p);
      if (!info) return;
      if (srcView === dstView && info.container === container && info.index < insertIndex) {
        insertIndex -= 1;
      }
      const wasRoot = info.container === srcView.rows;
      const idx = info.index;
      info.container.splice(idx, 1);
      if (wasRoot) rootRemovedSrc.push(idx);
      clearExpandedLoopKeysByPrefix(srcView, p);
    });
    rootRemovedSrc.sort((a, b) => b - a).forEach((i) => shiftBreakpointsForRemove(srcView, i));

    insertIndex = Math.max(0, Math.min(insertIndex, container.length));
    const inserted = [];
    const dstMarks = marksMapOf(dstView);
    let movedMarks = 0;
    clones.forEach((action, i) => {
      container.splice(insertIndex + i, 0, action);
      if (cloneColors[i]) { dstMarks.set(action, cloneColors[i]); movedMarks += 1; }
      inserted.push([...(target.type === 'root' ? [] : target.loopPath), insertIndex + i]);
      if (target.type === 'root') shiftBreakpointsForInsert(dstView, insertIndex + i);
    });
    if (target.type === 'loop') dstView.expandedLoopPathKeys.add(pathKey(target.loopPath));

    // 源小窗清空选择；目标小窗选中刚搬过来的组
    clearSelection(srcView);
    setSelection(dstView, inserted);
    if (movedMarks) { persistMarks(srcView); persistMarks(dstView); }
    // 整组搬走后，挂着的"待剪切"蒙版已失去意义 → 取消
    clearCutMarks();
    ok = true;
  } finally {
    endUndoGroup();
    if (ok) { pushUndoForView(srcView); pushUndoForView(dstView); }
  }
  return ok;
}

/** 当前小窗的选中组整体移动到本窗 target（单窗便捷版）。 */
export function moveSelectionToTarget(view, target) {
  const paths = selectedPaths(view);
  if (!paths.length) return false;
  return moveActions(view, paths, view, target);
}
