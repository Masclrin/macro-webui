import { state } from '../core/state.js';
import { q, showToast } from '../core/dom.js';
import { apiCall } from '../core/api.js';
import { renderMacroTreeList, getTreeSelection, setTreeSelection } from '../macro-tree.js';
import { normalizeMacroRows, pathKey, cloneAction } from './action-model.js';
import { setSelectedLine, insertActionAtTarget, resolveInsertTargetAfterSelection, getActionAndContainerByPath, getActionAtPath, clearExpandedLoopKeysByPrefix, shiftBreakpointsForInsert, shiftBreakpointsForRemove } from './action-ops.js';
import { fillActionEditorByAction, buildActionFromInputs, ensureActionFormDefaultsForType, switchActionType, refreshExtForm, snapshotActionForm } from './action-form.js';
import { loadExtCommands, setExtCommandsForPreview } from './ext-commands.js';
import { renderViewList, refreshBatchCommentButton, updateCurrentActionFromEditor, initPaneContainerEvents } from './action-list-render.js';
import { toggleCommentForPath } from './comment-ops.js';
import {
  clearSelection, selectedPaths, setSelection, selectAllInView,
  copySelection, cutSelection, pasteClipboard, deleteSelection,
  clearCutMarks, currentClipboard,
} from './selection.js';
import { resetUndo, pushUndo, pushUndoForView, canUndo, canRedo, undoTab, redoTab, beginUndoGroup, endUndoGroup } from './undo.js';
import { loadTestpointsForTab, persistTestpointsNow, breakpointsToLineIndices, buildSegmentsDisplay, buildSegments } from './testpoint-sync.js';
import { loadMarksForTab, persistMarks, persistMarksNow, flushAllPendingMarks, dismissMarkMenu } from './marks.js';
import { isDialogOpen } from './dialogs.js';
import {
  TREE_VIEW_ID, renameTreeRow, createFolderInSelection,
  copySelectedFiles, cutSelectedFiles, pasteFiles, deleteSelectedFiles, selectAllFiles,
  undoFileOperation,
} from './file-ops.js';
import { renameMacroPath } from './rename-ops.js';

export { renderViewList };
export { renderEditorMacroBrowser, bindEditorActions };
export { renderActionList } from './action-list-render.js';

// 小窗口最多 3 个；标签页数量不限
const MAX_PANES = 3;

// ─────────────────────────────────────────────────────────────
// 模型：tab（文档，不限数量） + view（编辑小窗，最多 3）
//   tab 持有内容 rows（真相源）、保存快照、脏标记
//   view 持有 DOM 与「显示/选择/展开/内联编辑」状态，并绑定一个 tab
// ─────────────────────────────────────────────────────────────
function getFocusedView() {
  return state.editorViews.find((v) => v.id === state.focusedViewId && v.tabId) || null;
}

function findView(id) {
  return state.editorViews.find((v) => v.id === id) || null;
}

// ── 动作编辑快照（用户口中的「动作暂存器」）─────────────────────
// 表单 #actionType/#actionArg1/#actionArg2 全局只有一份，而编辑态属于某个 view
// 的某一行。以前退出编辑时才读表单，跨宏点一下就会把 B 的动作写进 A。
// 现在进入编辑态就拍照，之后只认这份快照；键 = view + tabId + pathKey。
function beginActionEdit(view, path) {
  if (!view || !Array.isArray(path) || !path.length) return;
  const values = snapshotActionForm();
  view.inlineEditBuffer = {
    tabId: view.tabId,
    pathKey: pathKey(path),
    path: [...path],
    kind: 'form',
    initial: values,
    values,
  };
}

function updateActionEditBuffer(view, path, rawText) {
  const buf = view && view.inlineEditBuffer;
  if (!buf || !Array.isArray(path) || buf.pathKey !== pathKey(path) || buf.tabId !== view.tabId) return;
  if (rawText !== undefined) {
    const raw = String(rawText);
    if (buf.kind === 'raw' && buf.values.raw === raw) return;
    if (buf.kind === 'raw') buf.values = { raw };
    else Object.assign(buf, { kind: 'raw', initial: { raw: buf.values.arg1 || '' }, values: { raw } });
  } else {
    const values = snapshotActionForm();
    if (buf.kind === 'form' && JSON.stringify(buf.values) === JSON.stringify(values)) return;
    Object.assign(buf, { kind: 'form', values });
  }
}

/** 收尾某个 view 的编辑态；写回目标锁定在快照那一行，内容锁定在快照那一刻。 */
function finalizeActionEdit(view) {
  const buf = view && view.inlineEditBuffer;
  if (!view || !buf) return false;
  view.inlineEditBuffer = null;
  const stale = view.tabId !== buf.tabId || view.inlineEditingPathKey !== buf.pathKey;
  const changed = JSON.stringify(buf.initial) !== JSON.stringify(buf.values);
  if (!stale && changed) {
    try {
      if (buf.kind === 'raw') {
        updateCurrentActionFromEditor({ silent: true, view, actionPath: buf.path, rawText: buf.values.raw });
      } else {
        updateCurrentActionFromEditor({ silent: true, view, actionPath: buf.path, values: buf.values });
      }
    } catch (err) {
      console.warn('收尾动作编辑失败：', err);
    }
  }
  view.inlineEditingPathKey = null;
  renderViewList(view);
  return !stale && changed;
}

function activeTab() {
  return state.editorTabs.find((t) => t.id === state.activeTabId) || null;
}

function tabOf(view) {
  return view && view.tabId ? state.editorTabs.find((t) => t.id === view.tabId) || null : null;
}

// 「文件操作」类按钮的统一目标宏：**当前聚焦小窗**承载的宏。
// 与「点小窗 = 切标签」的统一点（focusView）配套：焦点在哪个小窗，
// 保存 / 重新加载 / 复制 / 移动 / 删除 / 重命名 就作用在哪个宏上。
// 聚焦小窗为空（没装宏）时退回标签栏当前激活标签，保证旧用法不失效。
function targetTab() {
  const view = getFocusedView();
  if (view && view.tabId) {
    const t = tabOf(view);
    if (t) return t;
  }
  return activeTab();
}

function tabLabel(path) {
  return String(path || '').split('/').pop() || String(path || '');
}

// ── 撤销/重做后的视图刷新 ───────────────────────────────────
// 快照恢复是**原地改数组**（undo.js 里 t.rows.length=0 + push），
// 所以 view.rows 引用仍然有效；这里只需重渲染 + 重置易失效的视图态。
function refreshViewsForTab(tab, { keepSelection = false } = {}) {
  if (!tab) return;
  state.editorViews.forEach((v) => {
    if (v.tabId !== tab.id) return;
    if (!keepSelection) {
      clearSelection(v);
      setSelectedLine(v, null, 'action');
    }
    v.inlineEditingPathKey = null;
    v.inlineEditBuffer = null;
    // loop 展开态按路径存，撤销后路径可能已失效 → 清掉最稳
    v.expandedLoopPathKeys.clear();
    renderViewList(v);
  });
  markTabDirty(tab);
}

/** 撤销/重做入口：dir = -1 撤销，+1 重做。 */
function applyUndoRedo(dir) {
  const view = getFocusedView();
  const tab = view ? tabOf(view) : activeTab();
  if (!tab) { showToast('请先打开一个宏标签'); return; }
  const ok = dir < 0 ? undoTab(tab) : redoTab(tab);
  if (!ok) { showToast(dir < 0 ? '没有可撤销的操作' : '没有可重做的操作'); return; }
  refreshViewsForTab(tab);
  // 撤销/重做会重建 marks 的 WeakMap → 同步落盘，别让磁盘停在这一步之前
  if (view) persistMarks(view);
  syncFormFromView(view);
  showToast(dir < 0 ? '已撤销' : '已重做');
}

function doSelectAll() {
  const view = getFocusedView();
  if (!view) return showToast('请先打开一个小窗');
  const n = selectAllInView(view);
  if (!n) return showToast('当前小窗没有可选择的动作');
  renderViewList(view);
  showToast(`已选中 ${n} 个动作（Ctrl+C/X 或直接拖拽移动）`);
}

function doCopy() {
  const view = getFocusedView();
  if (!view) return showToast('请先打开一个小窗');
  copySelection(view);
}

function doCut() {
  const view = getFocusedView();
  if (!view) return showToast('请先打开一个小窗');
  if (cutSelection(view)) renderViewList(view);
}

function doPaste() {
  const view = getFocusedView();
  if (!view) return showToast('请先打开一个小窗');
  const clip = currentClipboard();
  if (!clip || !clip.items || !clip.items.length) {
    return showToast('剪贴板为空（先用 Ctrl+C 复制或 Ctrl+X 剪切）');
  }
  const n = clip.items.length;
  if (pasteClipboard(view)) {
    renderViewList(view);
    showToast(`已粘贴 ${n} 个动作`);
  }
}

// ── 删除（按钮 / Del / Backspace 共用）─────────────────────
function deleteSelectedActions() {
  const view = getFocusedView();
  if (!view) return showToast('请先打开一个宏标签');
  // 多选（Ctrl+单击 / Ctrl+拖拽框选）→ 走批量删除
  const multi = selectedPaths(view).length;
  if (multi > 1) {
    if (!window.confirm(`确认删除选中的 ${multi} 个动作？`)) return;
    if (deleteSelection(view)) {
      renderViewList(view);
      showToast(`已删除 ${multi} 个动作`);
    }
    return;
  }
  if (!Array.isArray(view.selectedActionPath) || !view.selectedActionPath.length) {
    showToast('请先选择一个动作');
    return;
  }
  const info = getActionAndContainerByPath(view, view.selectedActionPath);
  if (!info) { showToast('选中动作已失效，请重新选择'); return; }

  const removedPath = [...view.selectedActionPath];
  info.container.splice(info.index, 1);
  view.inlineEditBuffer = null;
  // 顶层行被删除 → 测试点行号同步左移（跟着动作走）
  if (removedPath.length === 1) shiftBreakpointsForRemove(view, info.index);
  view.inlineEditingPathKey = null;
  clearExpandedLoopKeysByPrefix(view, removedPath);
  clearSelection(view);
  pushUndoForView(view);

  if (info.container.length > 0) {
    const nextIndex = Math.min(info.index, info.container.length - 1);
    const nextPath = [...removedPath.slice(0, -1), nextIndex];
    setSelectedLine(view, nextPath, 'action');
    const selected = getActionAtPath(view, nextPath);
    if (selected) fillActionEditorByAction(selected);
  } else if (!removedPath.slice(0, -1).length) {
    setSelectedLine(view, null, 'action');
    ensureActionFormDefaultsForType(q('#actionType').value || 'kd', true);
  } else {
    setSelectedLine(view, removedPath.slice(0, -1), 'action');
    const selected = getActionAtPath(view, removedPath.slice(0, -1));
    if (selected) fillActionEditorByAction(selected);
  }
  renderViewList(view);
}

function snapshotTab(tab) {
  try { tab.savedSnapshot = JSON.stringify(tab.rows); } catch (e) { tab.savedSnapshot = ''; }
}

function markTabDirty(tab) {
  if (!tab) return;
  let now = '';
  try { now = JSON.stringify(tab.rows); } catch (e) { now = ''; }
  tab.dirty = now !== (tab.savedSnapshot || '');
  const el = q(`#editorTabBar .editor-tab[data-tab-id="${tab.id}"]`);
  if (el) el.classList.toggle('dirty', !!tab.dirty);
  const view = state.editorViews.find((v) => v.tabId === tab.id);
  if (view) {
    const pane = view.el;
    if (pane) pane.classList.toggle('dirty', !!tab.dirty);
  }
}

// ── 小窗（view）──────────────────────────────────────────────
function ensurePanes() {
  const wrap = q('#editorPanes');
  if (!wrap) return null;
  return wrap;
}

function createView() {
  const wrap = ensurePanes();
  if (!wrap || state.editorViews.length >= MAX_PANES) return null;

  const id = `v${++state.editorViewSeq}`;
  const el = document.createElement('div');
  el.className = 'editor-pane';
  el.dataset.viewId = id;

  const head = document.createElement('div');
  head.className = 'editor-pane-head';
  const title = document.createElement('span');
  title.className = 'editor-pane-title';
  title.textContent = '（空窗格）';
  head.appendChild(title);

  // 关闭小窗（与标题同行），腾出空间
  const close = document.createElement('button');
  close.type = 'button';
  close.className = 'editor-pane-close';
  close.textContent = '×';
  close.title = '关闭此小窗';
  head.appendChild(close);
  el.appendChild(head);

  const listEl = document.createElement('ul');
  listEl.className = 'list action-list';
  el.appendChild(listEl);

  wrap.appendChild(el);

  const view = {
    id,
    el,
    listEl,
    titleEl: title,
    tabId: null,
    rows: [],
    selectedActionPath: null,
    selectedActionPaths: new Set(),   // 多选真相源（pathKey 集合）
    selectedLineKind: 'action',
    expandedLoopPathKeys: new Set(),
    inlineEditingPathKey: null,
  };
  state.editorViews.push(view);

  close.addEventListener('mousedown', (e) => e.stopPropagation());
  close.addEventListener('click', (e) => { e.stopPropagation(); closePane(view); });
  close.draggable = false;

  // 拖动标题栏 → 调整小窗排列位置
  head.draggable = true;
  head.title = '拖动可调整小窗排列位置';
  head.addEventListener('dragstart', (e) => {
    state.draggedPaneId = view.id;
    view.el.classList.add('dragging');
    try {
      e.dataTransfer.setData('text/pane-id', view.id);
      e.dataTransfer.effectAllowed = 'move';
    } catch (err) { /* ignore */ }
  });
  head.addEventListener('dragend', () => {
    state.draggedPaneId = null;
    view.el.classList.remove('dragging');
    document.querySelectorAll('.editor-pane.reorder-target').forEach((p) => p.classList.remove('reorder-target'));
  });

  renderPanesPlaceholder();
  return view;
}

// 计算"插到第几个"：按鼠标横坐标落在哪个小窗的左/右半区
function computePaneInsertIndex(clientX, excludeId) {
  const views = state.editorViews.filter((v) => v.id !== excludeId);
  for (let i = 0; i < views.length; i++) {
    const r = views[i].el.getBoundingClientRect();
    if (r.width > 0 && clientX < r.left + r.width / 2) return i;
  }
  return views.length;
}

// 重排小窗（拖动标题栏）
function reorderPanes(draggedId, clientX) {
  const from = state.editorViews.findIndex((v) => v.id === draggedId);
  if (from < 0) return;
  const dragged = state.editorViews[from];
  const rest = state.editorViews.filter((v) => v.id !== draggedId);
  const idx = computePaneInsertIndex(clientX, draggedId);
  rest.splice(Math.max(0, Math.min(idx, rest.length)), 0, dragged);
  state.editorViews = rest;
  const wrap = ensurePanes();
  if (wrap) state.editorViews.forEach((v) => wrap.appendChild(v.el));
}

function closePane(view) {
  const idx = state.editorViews.findIndex((v) => v.id === view.id);
  if (idx < 0) return;
  if (view.inlineEditBuffer) finalizeActionEdit(view);
  // 该窗显示的标签仍留在标签栏（只是不再显示）
  view.el.remove();
  state.editorViews.splice(idx, 1);

  if (state.focusedViewId === view.id) {
    const next = state.editorViews[idx] || state.editorViews[idx - 1] || null;
    state.focusedViewId = next ? next.id : null;
    if (next) { focusView(next); syncFormFromView(next); }
  }

  // 至少保留 1 个小窗：若全关了就重建一个，并把当前标签放回去
  if (!state.editorViews.length) {
    const v = createView();
    const t = activeTab();
    if (v && t) { setViewTab(v, t); focusView(v); syncFormFromView(v); }
    else if (v) { focusView(v); }
  }
  renderPanesPlaceholder();
}

function renderPanesPlaceholder() {
  const wrap = ensurePanes();
  if (!wrap) return;
  const empty = state.editorViews.length === 0;
  wrap.classList.toggle('empty', empty);
  let ph = wrap.querySelector('.editor-panes-placeholder');
  if (empty && !ph) {
    ph = document.createElement('div');
    ph.className = 'editor-panes-placeholder';
    ph.textContent = '没有小窗 —— 点击标签栏中的宏，或把标签拖到这里新建小窗';
    wrap.appendChild(ph);
  } else if (!empty && ph) {
    ph.remove();
  }
}

function focusView(view, options = {}) {
  if (!view) return;
  // ★ 焦点离开旧小窗前先收尾它的编辑态：此刻全局表单还是那一行的内容。
  //   等切到 B 再收尾，表单早已被 B 覆盖，A 就会被写成 B（用户报的串宏 bug）。
  const prev = getFocusedView();
  if (prev && prev !== view) finalizeActionEdit(prev);
  state.focusedViewId = view.id;
  state.editorViews.forEach((v) => v.el.classList.toggle('active', v.id === view.id));
  state.editorRows = view.rows; // 兼容旧的全局引用
  // ★ 统一「小窗焦点」与「标签栏当前标签」：
  //   点哪个小窗，标签栏就跟着切到它承载的宏。否则会出现
  //   「绿框在小窗 A、而 保存/重新加载 却作用在标签 B」的错位。
  const tabChanged = !!view.tabId && state.activeTabId !== view.tabId;
  if (view.tabId) state.activeTabId = view.tabId;
  // 供宏绑定等其它模块继续使用
  const t = tabOf(view);
  state.selectedMacro = t ? t.path : null;
  const pathInput = q('#selectedMacroPath');
  if (pathInput) pathInput.value = t ? t.path : '';
  if (tabChanged) {
    syncTabBarActive();
    renderEditorMacroBrowser();
  }
  if (!options.silent && view.selectedActionPath && view.selectedActionPath.length) {
    const a = getActionAtPath(view, view.selectedActionPath);
    if (a) fillActionEditorByAction(a);
  }
}

function setViewTab(view, tab) {
  if (!view) return;
  if (view.inlineEditBuffer) finalizeActionEdit(view);
  view.tabId = tab ? tab.id : null;
  // 测试点持久化需要宏相对路径（testpoint-sync 用）
  view.__tabPath = tab ? tab.path : null;
  view.rows = tab ? tab.rows : [];
  view.selectedActionPath = view.rows.length ? [0] : null;
  view.selectedLineKind = 'action';
  clearSelection(view);        // 多选不跨标签残留（路径在新标签里已失效）
  view.expandedLoopPathKeys = new Set();
  view.inlineEditingPathKey = null;
  // 测试点归属"文档"（tab），切换小窗不丢
  view.breakpoints = tab ? (tab.breakpoints || (tab.breakpoints = new Set())) : new Set();
  view.el.classList.toggle('empty', !tab);
  view.titleEl.textContent = tab ? tabLabel(tab.path) : '（空窗格）';
  view.titleEl.title = tab ? tab.path : '';
  view.el.classList.toggle('dirty', !!(tab && tab.dirty));
  renderViewList(view);
}

// 把标签装入某个小窗（默认装入当前聚焦/唯一小窗，不自动新增小窗）
function placeTab(tab) {
  const shown = state.editorViews.find((v) => v.tabId === tab.id);
  if (shown) { focusView(shown); syncFormFromView(shown); return shown; }

  let view = getFocusedView() || state.editorViews[0] || createView();
  if (!view) return null;
  setViewTab(view, tab);
  focusView(view);
  syncFormFromView(view);
  renderPanesPlaceholder();
  return view;
}

// 通过把标签拖到小窗区域来新增小窗（最多 3 个）；insertIdx 决定新窗的排列位置
function createNewPaneWithTab(tab, insertIdx) {
  if (!tab) return;
  const already = state.editorViews.find((v) => v.tabId === tab.id);
  if (already) { focusView(already); syncFormFromView(already); return; }
  if (state.editorViews.length >= MAX_PANES) {
    showToast(`最多同时 ${MAX_PANES} 个小窗`);
    return;
  }
  const view = createView();
  if (!view) return;

  if (Number.isInteger(insertIdx)) {
    const cur = state.editorViews.indexOf(view);
    if (cur >= 0) state.editorViews.splice(cur, 1);
    const i = Math.max(0, Math.min(insertIdx, state.editorViews.length));
    state.editorViews.splice(i, 0, view);
    const wrap = ensurePanes();
    if (wrap) state.editorViews.forEach((v) => wrap.appendChild(v.el));
  }

  setViewTab(view, tab);
  focusView(view);
  syncFormFromView(view);
  state.activeTabId = tab.id;
  renderEditorTabBar();
  showToast('已新建小窗');
}

function syncFormFromView(view) {
  if (!view) return;
  if (view.selectedActionPath && view.selectedActionPath.length) {
    const a = getActionAtPath(view, view.selectedActionPath);
    if (a) fillActionEditorByAction(a);
  } else {
    ensureActionFormDefaultsForType(q('#actionType').value || 'kd', true);
  }
}

// ── 标签（tab）──────────────────────────────────────────────
export async function loadMacroToEditor(path) {
  if (!path) return;

  const existing = state.editorTabs.find((t) => t.path === path);
  if (existing) {
    state.activeTabId = existing.id;
    placeTab(existing, { preferNewView: false });
    renderEditorTabBar();
    // 已存在的标签也要刷新宏文件夹标亮（下面新建分支同理）
    renderEditorMacroBrowser();
    return;
  }

  if (state.editorLoadAbortController) state.editorLoadAbortController.abort();
  const controller = new AbortController();
  state.editorLoadAbortController = controller;

  try {
    const data = await apiCall('read_macro', path);
    if (controller.signal.aborted) return;

    const tab = {
      id: `t${++state.editorTabSeq}`,
      path: data.path || path,
      rows: normalizeMacroRows(data.rows),
      dirty: false,
      savedSnapshot: '',
      breakpoints: new Set(),
    };
    snapshotTab(tab);
    // ★ 先加载测试点/行标记，再压初始撤销快照。
    //   否则快照 0 里 bps/marks 都是空，打开已有标记的宏后按一次 Ctrl+Z 就全丢。
    await loadTestpointsForTab(tab);
    await loadMarksForTab(tab);
    resetUndo(tab);
    state.editorTabs.push(tab);
    state.activeTabId = tab.id;
    placeTab(tab);
    renderEditorTabBar();
    // ★ 关键：这里必须刷新宏文件夹列表的标亮。
    //   上面已先把 state.activeTabId 设成新标签，而 placeTab→focusView 里
    //   "tabChanged = activeTabId !== view.tabId" 因此为 false，不会自动刷新 ——
    //   结果就是标签/小窗都开了，但列表里那行没有绿色标亮，
    //   要等下一次 activateTab / closeTab / refreshMacros 才补上。
    renderEditorMacroBrowser();
  } finally {
    if (state.editorLoadAbortController === controller) state.editorLoadAbortController = null;
  }
}

function activateTab(tabId) {
  const tab = state.editorTabs.find((t) => t.id === tabId);
  if (!tab) return;
  state.activeTabId = tabId;
  placeTab(tab);
  // 只就地更新高亮，**不重建标签栏**（否则会打断双击重命名）
  syncTabBarActive();
  renderEditorMacroBrowser();
}

// 就地同步标签栏高亮（不重建 DOM）
function syncTabBarActive() {
  const bar = q('#editorTabBar');
  if (!bar) return;
  bar.querySelectorAll('.editor-tab').forEach((el) => {
    el.classList.toggle('active', el.dataset.tabId === state.activeTabId);
  });
}

async function closeTab(tabId) {
  const idx = state.editorTabs.findIndex((t) => t.id === tabId);
  if (idx < 0) return;
  const tab = state.editorTabs[idx];
  if (tab.dirty && !window.confirm(`标签「${tabLabel(tab.path)}」有未保存的修改，仍然关闭？`)) return;

  const view = state.editorViews.find((v) => v.tabId === tab.id);
  if (view && view.inlineEditBuffer) finalizeActionEdit(view);

  // ★ 必须先把去抖里的待写内容落盘，再从 state.editorTabs 里摘掉这个 tab。
  //   先 splice 会让 persistMarksNow 找不到 tab → collectMarks 返回空 →
  //   save_marks(path, []) 直接删掉伴生文件（用户看到的"颜色突然全没了"）。
  if (view) {
    persistTestpointsNow(view).catch(() => {});
    await persistMarksNow(view).catch(() => {});
  }

  state.editorTabs.splice(idx, 1);

  if (view) {
    const next = state.editorTabs[idx] || state.editorTabs[idx - 1] || null;
    setViewTab(view, next);
    if (next) { state.activeTabId = next.id; focusView(view); syncFormFromView(view); }
  }
  if (!state.editorTabs.length) {
    state.activeTabId = null;
    state.editorViews.forEach((v) => setViewTab(v, null));
    state.focusedViewId = state.editorViews[0] ? state.editorViews[0].id : null;
  } else if (!state.activeTabId) {
    state.activeTabId = state.editorTabs[0].id;
  }
  renderEditorTabBar();
  renderEditorMacroBrowser();
}

function startTabRename(tabEl, tab) {
  const lbl = tabEl.querySelector('.editor-tab-label');
  if (!lbl) return;
  const input = document.createElement('input');
  input.type = 'text';
  input.className = 'editor-tab-rename';
  input.value = tabLabel(tab.path);
  // 改名期间必须**关掉 HTML5 拖拽**：标签本身 draggable，在输入框里拖选文字会变成
  // "拖动标签"，松手时把整条路径当文本塞回来（用户实测"完整路径被再次输入"）。
  const prevDraggable = tabEl.draggable;
  tabEl.draggable = false;
  input.draggable = false;
  input.addEventListener('dragstart', (e) => { e.preventDefault(); e.stopPropagation(); });
  input.addEventListener('mousedown', (e) => e.stopPropagation());
  input.addEventListener('click', (e) => e.stopPropagation());
  lbl.replaceWith(input);
  input.focus();
  input.select();

  let done = false;
  const finish = async (commit) => {
    if (done) return;
    done = true;
    const name = input.value.trim();
    tabEl.draggable = prevDraggable;
    if (commit && name && name !== tabLabel(tab.path)) {
      // 与树内双击 / 工具条按钮同一条链路：引用扫描 → 提示 → 修正 → 撤销入栈
      const ret = await renameMacroPath({ oldPath: tab.path, newName: name, kind: 'file' });
      if (ret.ok) {
        tab.path = ret.path;
        setFocusZone('files');   // 改名算文件操作 → 紧接着的 Ctrl+Z 撤销它
        const { refreshBindings } = await import('../macro-bind.js');
        await refreshBindings();
      }
    }
    renderEditorTabBar();
    renderEditorMacroBrowser();
  };

  input.addEventListener('keydown', (e) => {
    e.stopPropagation();
    if (e.key === 'Enter') { e.preventDefault(); finish(true); }
    else if (e.key === 'Escape') { e.preventDefault(); finish(false); }
  });
  input.addEventListener('blur', () => { finish(true); });
  input.addEventListener('click', (e) => e.stopPropagation());
}

function renderEditorTabBar() {
  const bar = q('#editorTabBar');
  if (!bar) return;
  bar.innerHTML = '';

  if (!state.editorTabs.length) {
    bar.classList.add('empty');
    const hint = document.createElement('span');
    hint.className = 'editor-tab-hint';
    hint.textContent = '从下方「宏文件夹」点击文件打开标签；标签数量不限，编辑小窗最多 3 个并排。双击标签名可重命名。';
    bar.appendChild(hint);
    return;
  }
  bar.classList.remove('empty');

  state.editorTabs.forEach((tab) => {
    const el = document.createElement('div');
    el.className = 'editor-tab';
    el.dataset.tabId = tab.id;
    el.classList.toggle('active', tab.id === state.activeTabId);
    el.classList.toggle('dirty', !!tab.dirty);
    el.title = `${tab.path}（双击名称重命名；点击装入当前小窗；拖到右侧小窗区域可新建小窗）`;
    el.draggable = true;

    const lbl = document.createElement('span');
    lbl.className = 'editor-tab-label';
    lbl.textContent = tabLabel(tab.path);
    el.appendChild(lbl);

    const close = document.createElement('button');
    close.type = 'button';
    close.className = 'editor-tab-close';
    close.textContent = '×';
    close.title = '关闭标签';
    el.appendChild(close);

    el.addEventListener('dragstart', (e) => {
      try {
        e.dataTransfer.setData('text/tab-id', tab.id);
        e.dataTransfer.effectAllowed = 'copyMove';
      } catch (err) { /* ignore */ }
    });
    el.addEventListener('click', (e) => {
      if (e.target.closest('.editor-tab-close')) return;
      if (e.target.classList.contains('editor-tab-rename')) return;
      activateTab(tab.id);
    });
    close.addEventListener('click', (e) => { e.stopPropagation(); closeTab(tab.id); });

    bar.appendChild(el);
  });
}

export async function reloadActiveTab() {
  const tab = targetTab();
  if (!tab) { showToast('请先打开一个宏标签'); return; }
  state.editorViews.filter((v) => v.tabId === tab.id && v.inlineEditBuffer).forEach(finalizeActionEdit);
  await flushAllPendingMarks();   // 先把当前标记落盘，别被下面的 loadMarks 覆盖
  const data = await apiCall('read_macro', tab.path);
  tab.rows = normalizeMacroRows(data.rows);
  // 行内容整体换了一遍 → 重新按指纹把测试点/行标记挂回去
  await loadTestpointsForTab(tab);
  await loadMarksForTab(tab);
  snapshotTab(tab);
  const view = state.editorViews.find((v) => v.tabId === tab.id);
  if (view) setViewTab(view, tab);
  renderEditorTabBar();
  markTabDirty(tab);
  showToast('已重新加载当前标签');
}

export async function saveActiveTab() {
  const tab = targetTab();
  if (!tab) { showToast('请先打开一个宏标签'); return; }
  state.editorViews.filter((v) => v.tabId === tab.id && v.inlineEditBuffer).forEach(finalizeActionEdit);
  await flushAllPendingMarks();
  await apiCall('save_macro', tab.path, tab.rows);
  snapshotTab(tab);
  markTabDirty(tab);
  renderEditorTabBar();
  showToast('宏文件已保存');
  const { refreshMacros } = await import('../macro-bind.js');
  await refreshMacros();
}

// ─────────────────────────────────────────────────────────────
// 试运行（原「测试点运行」）
//   点击 → 等待 2s（期间可按 Esc 中止；全局中止键同样有效，因为它直接
//   作用于引擎的活动宏列表）→ 真正执行。
//   语义（**两两配对**）：
//     · 有测试点 → 第 1 个是起点、第 2 个是终点，第 3 个是下一个起点……
//       成对区间执行，两对之间的中间部分**被跳过**
//       （测试点 5/19/40 → 执行 5~19 + 40~末尾，跳过 20~39；
//         4 个测试点 5/19/40/60 → 执行 5~19 + 40~60）
//     · 无测试点 → 全量运行当前宏
//   真正执行交给后端 run_macro_slice（后端会读测试点文件并切段）。
// ─────────────────────────────────────────────────────────────
const TRIAL_RUN_DELAY_MS = 2000;
let trialRunTimer = null;
let trialRunKeyHandler = null;
let trialRunCountdownTimer = null;

function cancelTrialRun(reason) {
  if (trialRunTimer) {
    clearTimeout(trialRunTimer);
    trialRunTimer = null;
  }
  if (trialRunCountdownTimer) {
    clearInterval(trialRunCountdownTimer);
    trialRunCountdownTimer = null;
  }
  if (trialRunKeyHandler) {
    document.removeEventListener('keydown', trialRunKeyHandler, true);
    trialRunKeyHandler = null;
  }
  const btn = q('#btnRunFromBreakpoint');
  if (btn) {
    btn.classList.remove('counting');
    btn.disabled = false;
    btn.textContent = '试运行';
  }
  if (reason) showToast(reason);
}

async function runFromBreakpoint() {
  const view = getFocusedView();
  if (!view) return showToast('请先打开一个宏标签');
  const tab = tabOf(view);
  if (!tab) return showToast('请先打开一个宏标签');

  // 已经在倒计时里 → 再点一次视为取消
  if (trialRunTimer) {
    cancelTrialRun('已取消试运行');
    return;
  }

  const btn = q('#btnRunFromBreakpoint');
  const bpLines = breakpointsToLineIndices(view);
  const bpCount = bpLines.length;
  const segDisplay = bpCount ? buildSegmentsDisplay(bpLines) : '';
  const hint = bpCount
    ? `按 ${bpCount} 个测试点试运行：${segDisplay}（仅必要部分），按 Esc 可中止`
    : '未设测试点，将全量运行，按 Esc 可中止';

  // ── 2 秒倒计时（可被 Esc 打断）──
  let remain = Math.ceil(TRIAL_RUN_DELAY_MS / 1000);
  const paint = () => {
    if (btn) {
      btn.classList.add('counting');
      btn.textContent = `试运行 ${remain}s`;
      btn.title = `${hint}（Esc 中止）`;
    }
  };
  paint();
  showToast(`2 秒后开始试运行 —— ${hint}`);

  trialRunCountdownTimer = setInterval(() => {
    remain -= 1;
    if (remain > 0) paint();
  }, 1000);

  trialRunKeyHandler = (e) => {
    if (e.key === 'Escape') {
      e.preventDefault();
      e.stopPropagation();
      cancelTrialRun('已中止试运行（Esc）');
    }
  };
  // 捕获阶段监听，确保在其他 Esc 处理之前拦到
  document.addEventListener('keydown', trialRunKeyHandler, true);

  trialRunTimer = setTimeout(async () => {
    // 清掉倒计时资源，但保留 btn 的 loading 态
    if (trialRunCountdownTimer) { clearInterval(trialRunCountdownTimer); trialRunCountdownTimer = null; }
    if (trialRunKeyHandler) { document.removeEventListener('keydown', trialRunKeyHandler, true); trialRunKeyHandler = null; }
    trialRunTimer = null;
    if (btn) { btn.classList.remove('counting'); btn.classList.add('trial-running'); btn.textContent = '运行中…'; }

    try {
      // ① 先把"用户眼前的编辑状态"落到磁盘。
      //    后端 run_macro_slice 是**读磁盘行**再切片的，若测试点还挂在 350ms 去抖队列里、
      //    或宏本身有未保存改动，切出来的段就会落在**旧行号**上 ——
      //    表现为"改了测试点 / 改了动作，试运行却还是老样子"。
      await persistTestpointsNow(view);
      await persistMarksNow(view);
      if (tab.dirty) {
        await apiCall('save_macro', tab.path, tab.rows);
        snapshotTab(tab);
        markTabDirty(tab);
        renderEditorTabBar();
        showToast('宏有未保存改动，已自动保存后再试运行');
      }

      // ② 用**当前视图**推导分段显式传给后端（比让后端重读测试点文件更即时、更一致）。
      //    buildSegments 返回 0 基闭区间 [[start, end|null]]，与后端 segments 参数同语义。
      const total = Array.isArray(tab.rows) ? tab.rows.length : 0;
      const liveBpLines = breakpointsToLineIndices(view);
      const segs = liveBpLines.length ? buildSegments(liveBpLines, total) : null;

      const ret = await apiCall(
        'run_macro_slice',
        tab.path,
        0,
        null,
        '',
        true,
        segs,
        0
      );
      const display = (ret && ret.display) || '全部';
      if (ret && ret.used_testpoints) {
        showToast(`试运行：按测试点 ${display}（${ret.executed_rows} 条）`);
      } else {
        showToast(`试运行：全量 ${ret.executed_rows} 条`);
      }
    } catch (err) {
      showToast(`试运行失败: ${err.message}`);
    } finally {
      if (btn) { btn.classList.remove('trial-running'); btn.disabled = false; btn.textContent = '试运行'; }
    }
  }, TRIAL_RUN_DELAY_MS);
}

function renderEditorMacroBrowser() {
  const list = q('#editorMacroList');
  // 标亮跟随「当前聚焦小窗」的宏（与保存/重新加载同一目标），
  // 而不是标签栏的历史激活项 —— 否则多小窗下高亮会指错行。
  const target = targetTab();
  renderMacroTreeList({
    container: list,
    tree: state.macroTree,
    viewId: TREE_VIEW_ID,
    selectedPath: null,
    openedPath: target ? target.path : null,
    onSelect: (path) => { loadMacroToEditor(path).catch((err) => showToast(err.message)); },
    onRename: (row, newName) => {
      renameTreeRow(row, newName).catch((err) => showToast(`改名失败: ${err.message}`));
    },
  });
}

// ── 绑定 ────────────────────────────────────────────────────
// 落点是否在某个动作列表 <ul class="list action-list"> 内部。
// 在列表内部 → 由 action-list-render.js 的细粒度插入逻辑处理（可插到任意一行前/后）；
// 在列表外（小窗标题栏、小窗空隙、空白）→ 由这里的兜底逻辑追加到该小窗末尾。
function targetInsideActionList(target) {
  const el = target instanceof Element ? target : (target && target.parentElement);
  return !!(el && el.closest('ul.list.action-list'));
}

// 只支持 JSON 宏（与 action-list-render.js 的 isMacroAttachable 保持一致）
function isJsonMacroPath(path) {
  const p = String(path || '').toLowerCase().trim();
  if (!p) return false;
  if (p.startsWith('.')) return false;
  if (p.includes('.macrotest.')) return false;
  if (p.includes('.__testrun.')) return false;
  if (p.includes('.recording.')) return false;
  return p.endsWith('.json');
}

// 宏文件被拖到「小窗空白处 / 标题栏」时：追加到该小窗动作列表末尾；找不到小窗则用当前聚焦小窗。
function handleMacroFileDropOutsideList(e) {
  let path = '';
  try { path = e.dataTransfer.getData('text/macro-path') || ''; } catch (err) { path = ''; }
  if (!path) { try { path = e.dataTransfer.getData('text/plain') || ''; } catch (err) { path = ''; } }
  path = String(path).replace(/^file:\/\/\/?/, '').replace(/\\/g, '/').trim();

  if (!isJsonMacroPath(path)) {
    showToast('只支持 JSON 宏：其它格式不在可视化编辑器范围内');
    return;
  }

  const el = e.target instanceof Element ? e.target : (e.target && e.target.parentElement);
  const paneEl = el && el.closest('.editor-pane');
  let view = paneEl ? findView(paneEl.dataset.viewId) : null;
  if (!view) view = getFocusedView() || state.editorViews[0];
  if (!view) { showToast('请先打开一个小窗'); return; }

  insertActionAtTarget(view, ['import', path], { type: 'root', index: view.rows.length });
  renderViewList(view);
  if (typeof state.onFocusView === 'function') state.onFocusView(view);
  showToast(`已插入 import: ${path}`);
}

// ── 编辑器快捷键 ───────────────────────────────────────────
//  Ctrl+S        保存「当前聚焦小窗」对应的标签（与「保存」按钮同源）
//  Ctrl+Z / Y    撤销 / 重做（按标签快照）
//  Ctrl+A        全选（动作区 = 全选动作；文件区 = 全选宏文件）
//  Ctrl+C / X    复制 / 剪切（**按焦点分流**：动作区 = 动作；文件区 = 宏文件）
//  Ctrl+V        粘贴（动作区 = 粘到选中行之后；文件区 = 粘到选中宏/文件夹所在位置）
//  Del/Backspace 删除（动作区 = 动作；文件区 = 宏文件）
//  c  短按       切换当前选中动作的注释（注释 ⇄ 恢复）——仅动作区
//  c  长按       进入批量注释模式；按住期间点击任意动作即切换其注释；松开退出
//  Esc           取消剪切蒙版 / 多选 / 文件选择
//
// **生效范围（2026-12-11 规范）**：
//   · 焦点在 input / textarea / select / contenteditable 里 → 一律放行原生行为
//     （打字时的 Ctrl+C/V/A/Z 必须是文字操作，绝不能被页面抢走）；
//   · 有模态对话框开着 → 放行（对话框自己处理 Esc/Enter）；
//   · 只在「宏编辑保存页」处于激活状态时接管按键；
//   · 其余按键按 `state.editorFocusZone` 分流：'actions' | 'files'。
//
// 实现要点：
//  · 系统对按住不放的键会按重复率连发 keydown（e.repeat），只看一次 keydown
//    区分不出"单击"和"长按" → 用 keydown 起定时器、keyup 未到阈值即取消定时器
//    并当作"单击"处理。
//  · 按住期间窗口失焦会丢 keyup → 用 blur 兜底退出，防止批量注释"粘住"。
const COMMENT_HOTKEY = 'c';
const COMMENT_LONG_PRESS_MS = 400;

function setFocusZone(zone) {
  if (state.editorFocusZone === zone) return;
  state.editorFocusZone = zone;
  const el = q('#editorHotkeyZone');
  if (el) {
    el.textContent = zone === 'files' ? '快捷键 → 宏文件' : '快捷键 → 动作';
    el.dataset.zone = zone;
  }
}

function initEditorHotkeys() {
  let holdTimer = null;
  let holdActive = false;

  const editorPageActive = () => {
    const page = q('.tab-page[data-tab-page="editor"]');
    return !!page && page.classList.contains('active');
  };

  const inTextField = (e) => {
    const t = e.target;
    if (!t) return false;
    const tag = String(t.tagName || '').toLowerCase();
    return tag === 'input' || tag === 'textarea' || tag === 'select' || t.isContentEditable === true;
  };

  const zoneOf = () => state.editorFocusZone || 'actions';

  const setBatchComment = (on, toast) => {
    if (state.batchCommentMode === on) return;
    state.batchCommentMode = on;
    refreshBatchCommentButton();
    if (toast) showToast(toast);
  };

  const leaveHold = () => {
    if (!holdActive) return;
    holdActive = false;
    setBatchComment(false, '批量注释：关');
  };

  const handleEscape = () => {
    // 优先关掉右键取色盘（它自己也会监听 Esc，这里兜底防止窗口失焦漏掉）
    dismissMarkMenu();
    // 试运行进行中 → Esc 归试运行用（它的处理器带 stopPropagation）
    if (trialRunTimer || trialRunCountdownTimer) return;
    if (zoneOf() === 'files') {
      const sel = getTreeSelection(TREE_VIEW_ID);
      if (sel.paths.size) {
        setTreeSelection(TREE_VIEW_ID, []);
        renderEditorMacroBrowser();
        showToast('已取消文件选择');
      }
      return;
    }
    const hasCut = !!(state.editorClipboard && state.editorClipboard.cut);
    if (hasCut) {
      clearCutMarks();
      showToast('已取消剪切（原动作恢复）');
      return;
    }
    const view = getFocusedView();
    if (view && view.selectedActionPaths instanceof Set && view.selectedActionPaths.size > 1) {
      clearSelection(view);
      setSelectedLine(view, view.selectedActionPath, view.selectedLineKind);
      renderViewList(view);
      showToast('已取消多选');
    }
  };

  const onKeyDown = (e) => {
    if (!editorPageActive()) return;
    // 模态对话框开着 → 不抢按键（对话框自己监听 Esc / Enter）
    if (isDialogOpen()) return;
    // 文字输入中 → 全部放行原生行为（打字时的 Ctrl+C/V/A/Z 必须是文字操作）
    if (inTextField(e)) return;

    if (e.key === 'Escape') { handleEscape(); return; }

    const ctrl = e.ctrlKey && !e.altKey && !e.metaKey;

    // Ctrl+S：必须 preventDefault，否则 pywebview/Chrome 会弹"保存网页"对话框
    if (ctrl && String(e.key).toLowerCase() === 's') {
      e.preventDefault();
      saveActiveTab().catch((err) => showToast(err.message));
      return;
    }

    if (ctrl) {
      const k = String(e.key).toLowerCase();
      if (k === 'z') {
        e.preventDefault();
        // 焦点在宏文件夹 → 撤销**文件操作**（复制/剪切粘贴）；否则撤销动作
        if (zoneOf() === 'files') {
          undoFileOperation().catch((err) => showToast(`撤销失败: ${err.message}`));
        } else {
          applyUndoRedo(-1);
        }
        return;
      }
      if (k === 'y') {
        e.preventDefault();
        if (zoneOf() === 'files') { showToast('文件操作不支持重做（Ctrl+Z 只能撤销）'); return; }
        applyUndoRedo(+1);
        return;
      }

      if (zoneOf() === 'files') {
        // 焦点在宏文件夹 → 快捷键作用于"宏文件"
        if (k === 'c') { e.preventDefault(); copySelectedFiles(); return; }
        if (k === 'x') { e.preventDefault(); cutSelectedFiles(); return; }
        if (k === 'v') { e.preventDefault(); pasteFiles().catch((err) => showToast(err.message)); return; }
        if (k === 'a') { e.preventDefault(); selectAllFiles(); return; }
        return;
      }

      // 焦点在动作列表 → 快捷键作用于"宏动作"
      if (k === 'a') { e.preventDefault(); doSelectAll(); return; }
      if (k === 'c') { e.preventDefault(); doCopy(); return; }
      if (k === 'x') { e.preventDefault(); doCut(); return; }
      if (k === 'v') { e.preventDefault(); doPaste(); return; }
    }

    // Del / Backspace = 删除当前选中（单选走原逻辑，多选走批量删除）
    if ((e.key === 'Delete' || e.key === 'Backspace') && !e.ctrlKey && !e.altKey && !e.metaKey) {
      e.preventDefault();
      if (zoneOf() === 'files') {
        deleteSelectedFiles().catch((err) => showToast(err.message));
      } else {
        deleteSelectedActions();
      }
      return;
    }

    if (e.ctrlKey || e.altKey || e.metaKey || e.repeat) return;
    if (zoneOf() === 'files') return;              // c 注释只属于动作区
    if (String(e.key).toLowerCase() !== COMMENT_HOTKEY) return;
    e.preventDefault();
    if (holdActive || holdTimer) return; // 已在按住中，忽略连发
    holdTimer = setTimeout(() => {
      holdTimer = null;
      holdActive = true;
      setBatchComment(true, '批量注释：开（按住期间点击动作，松开退出）');
    }, COMMENT_LONG_PRESS_MS);
  };

  const onKeyUp = (e) => {
    if (!editorPageActive()) return;
    if (String(e.key || '').toLowerCase() !== COMMENT_HOTKEY) return;
    if (holdTimer) { clearTimeout(holdTimer); holdTimer = null; }
    if (holdActive) { leaveHold(); return; }
    // 短按 = 单击：切换「当前选中动作」的注释
    if (inTextField(e) || e.ctrlKey || e.altKey || e.metaKey) return;
    if (zoneOf() === 'files') return;
    const view = getFocusedView();
    if (!view) return;
    if (!view.selectedActionPath || !view.selectedActionPath.length) {
      showToast('请先选中一个动作（单击某一行）');
      return;
    }
    if (toggleCommentForPath(view, view.selectedActionPath, { silent: false })) renderViewList(view);
  };

  document.addEventListener('keydown', onKeyDown, true);
  document.addEventListener('keyup', onKeyUp, true);
  window.addEventListener('blur', () => {
    if (holdTimer) { clearTimeout(holdTimer); holdTimer = null; }
    leaveHold();
  });

  // ── 焦点分区：鼠标落在哪个区域，快捷键就作用于哪个对象 ──────
  const macroList = q('#editorMacroList');
  if (macroList && macroList.dataset.zoneReady !== '1') {
    macroList.dataset.zoneReady = '1';
    macroList.addEventListener('mousedown', () => setFocusZone('files'), true);
  }
  const panesEl = q('#editorPanes');
  if (panesEl && panesEl.dataset.zoneReady !== '1') {
    panesEl.dataset.zoneReady = '1';
    panesEl.addEventListener('mousedown', () => setFocusZone('actions'), true);
  }
  setFocusZone('actions');
}

function bindEditorActions() {
  const panes = q('#editorPanes');
  if (panes) initPaneContainerEvents(panes, (paneEl) => findView(paneEl.dataset.viewId));

  // 快捷键：Ctrl+S 保存当前聚焦小窗的宏；c 短按注释当前动作 / 长按进批量注释
  initEditorHotkeys();

  // 默认 1 个小窗（且默认不打开任何标签）
  if (panes && !state.editorViews.length) {
    const v = createView();
    if (v) { state.focusedViewId = v.id; v.el.classList.add('active'); }
  }
  renderPanesPlaceholder();

  // 拖放：标签 → 新建小窗（按落点决定排列位置）；小窗标题栏 → 调整排列位置；
  //       宏文件（text/macro-path）→ 落到小窗/空白处时兜底放行（细粒度插入由动作列表自己处理）
  if (panes && panes.dataset.tabDropReady !== '1') {
    panes.dataset.tabDropReady = '1';

    const typesOf = (e) => Array.from((e.dataTransfer && e.dataTransfer.types) || []);

    panes.addEventListener('dragover', (e) => {
      const types = typesOf(e);

      // 从宏文件夹拖入宏：即使落在小窗之间的空隙/标题栏（不在 .action-list 内），
      // 也要 preventDefault 放行，否则光标显示 🚫。真正的插入由 action-list-render 处理。
      if (types.includes('text/macro-path')) {
        e.preventDefault();
        e.dataTransfer.dropEffect = 'copy';
        return;
      }

      if (types.includes('text/tab-id')) {
        e.preventDefault();
        e.dataTransfer.dropEffect = 'copy';
        panes.classList.add('tab-drop');
        return;
      }
      if (types.includes('text/pane-id')) {
        e.preventDefault();
        e.dataTransfer.dropEffect = 'move';
        const id = state.draggedPaneId;
        const idx = computePaneInsertIndex(e.clientX, id);
        const rest = state.editorViews.filter((v) => v.id !== id);
        state.editorViews.forEach((v) => v.el.classList.remove('reorder-target'));
        if (rest[idx]) rest[idx].el.classList.add('reorder-target');
        else if (rest.length) rest[rest.length - 1].el.classList.add('reorder-target');
      }
    });

    panes.addEventListener('dragleave', (e) => {
      if (!panes.contains(e.relatedTarget)) {
        panes.classList.remove('tab-drop');
        state.editorViews.forEach((v) => v.el.classList.remove('reorder-target'));
      }
    });

    panes.addEventListener('drop', (e) => {
      // 动作列表内的拖放已由 action-list-render.js 处理并打了标记，这里不再重复处理
      if (e.__macroDropHandled) return;
      const types = typesOf(e);

      // 宏文件拖到小窗空白处/标题栏 → 追加到目标小窗（或当前聚焦小窗）末尾
      if (types.includes('text/macro-path') && !targetInsideActionList(e.target)) {
        e.__macroDropHandled = true;
        e.preventDefault();
        e.stopImmediatePropagation();
        panes.classList.remove('tab-drop');
        state.editorViews.forEach((v) => v.el.classList.remove('reorder-target'));
        handleMacroFileDropOutsideList(e);
        return;
      }

      panes.classList.remove('tab-drop');
      state.editorViews.forEach((v) => v.el.classList.remove('reorder-target'));

      if (types.includes('text/pane-id')) {
        e.preventDefault();
        e.stopPropagation();
        const id = e.dataTransfer.getData('text/pane-id');
        if (id) reorderPanes(id, e.clientX);
        return;
      }

      if (!types.includes('text/tab-id')) return;
      e.preventDefault();
      e.stopPropagation();
      const tabId = e.dataTransfer.getData('text/tab-id');
      const tab = state.editorTabs.find((t) => t.id === tabId);
      // 新窗插到鼠标所在位置
      const insertIdx = computePaneInsertIndex(e.clientX, null);
      if (tab) createNewPaneWithTab(tab, insertIdx);
    });
  }

  // 双击标签重命名（事件委托：标签栏重建后依然有效）
  const tabBar = q('#editorTabBar');
  if (tabBar && tabBar.dataset.dblReady !== '1') {
    tabBar.dataset.dblReady = '1';
    tabBar.addEventListener('dblclick', (e) => {
      const tel = e.target instanceof Element ? e.target : (e.target && e.target.parentElement);
      if (!tel || tel.closest('.editor-tab-close')) return;
      const tabEl = tel.closest('.editor-tab');
      if (!tabEl) return;
      const tab = state.editorTabs.find((t) => t.id === tabEl.dataset.tabId);
      if (!tab) return;
      e.preventDefault();
      e.stopPropagation();
      startTabRename(tabEl, tab);
    });
  }

  state.onSelectMacroForEditor = loadMacroToEditor;
  state.renderEditorMacroBrowser = renderEditorMacroBrowser;
  state.renderRecordMacroBrowser = async () => {};
  state.getFocusedView = getFocusedView;
  state.findView = findView;
  state.onFocusView = (view) => focusView(view, { silent: true });
  // 「动作暂存器」按小窗/宏隔离：编辑态组件只认这三个钩子，不再直接读全局表单
  state.beginActionEdit = beginActionEdit;
  state.updateActionEditBuffer = updateActionEditBuffer;
  state.finalizeActionEdit = finalizeActionEdit;
  state.onViewRendered = (view) => markTabDirty(tabOf(view));
  state.renderActionList = (v) => { const t = v || getFocusedView(); if (t) renderViewList(t); };
  // 文件树里改名 / 移动后：标签路径已经跟着改了，这里只负责把界面刷一遍
  state.onMacroPathChanged = () => {
    state.editorViews.forEach((v) => {
      const t = tabOf(v);
      if (!t) return;
      v.titleEl.textContent = tabLabel(t.path);
      v.titleEl.title = t.path;
      v.__tabPath = t.path;
    });
    const t = targetTab();
    const pathInput = q('#selectedMacroPath');
    if (pathInput) pathInput.value = t ? t.path : '';
    renderEditorTabBar();
  };
  state.closeTabByPath = (path) => {
    const t = state.editorTabs.find((x) => x.path === path);
    if (t) closeTab(t.id);
  };

  renderEditorTabBar();

  // 预取 ext 指令描述符（供"动作插入器"生成参数表单；失败不影响其它功能）
  loadExtCommands(true).then(() => refreshExtForm()).catch(() => {});

  q('#btnRefreshEditorMacroBrowser').addEventListener('click', async () => {
    const { refreshMacros } = await import('../macro-bind.js');
    await refreshMacros();
    showToast('编辑区宏文件夹已刷新');
  });

  q('#btnEditorNewFolder')?.addEventListener('click', () => {
    createFolderInSelection().catch((err) => showToast(`新建文件夹失败: ${err.message}`));
  });

  q('#btnBatchComment')?.addEventListener('click', () => {
    state.batchCommentMode = !state.batchCommentMode;
    if (state.batchCommentMode) {
      state.editorViews.forEach((v) => { v.inlineEditingPathKey = null; v.inlineEditBuffer = null; });
      showToast('批量注释模式已开启');
    } else {
      showToast('批量注释模式已关闭');
    }
    refreshBatchCommentButton();
    state.editorViews.forEach((v) => renderViewList(v));
  });

  async function generateUniqueFileName(folder, baseName) {
    let name = baseName;
    let counter = 1;
    const allPaths = new Set((state.macros || []).map((m) => m.path));
    while (allPaths.has(`${folder}/${name}`)) {
      const ext = name.endsWith('.json') ? '.json' : '';
      const stem = ext ? name.slice(0, -5) : name;
      name = `${stem}_${counter}${ext}`;
      counter += 1;
      if (counter > 999) break;
    }
    return name;
  }

  q('#btnEditorCreate').addEventListener('click', async () => {
    const folder = q('#editorFolder').value.trim() || '宏/录制宏';
    const inputName = q('#editorNewName').value.trim();
    const fileName = inputName
      ? await generateUniqueFileName(folder, inputName)
      : await generateUniqueFileName(folder, '新建宏.json');
    const ret = await apiCall('create_macro', folder, fileName);
    const { refreshMacros } = await import('../macro-bind.js');
    await refreshMacros();
    showToast(`已创建: ${ret.path}`);
    await loadMacroToEditor(ret.path);
  });

  q('#btnEditorRename').addEventListener('click', async () => {
    const tab = targetTab();
    if (!tab) return showToast('请先打开一个宏标签');
    const inputName = q('#editorNewName').value.trim();
    if (!inputName) return showToast('请输入新文件名');
    const curBase = tab.path.slice(tab.path.lastIndexOf('/') + 1);
    const want = inputName.toLowerCase().endsWith('.json') ? inputName : `${inputName}.json`;
    if (want === curBase) return showToast('名称没有变化');
    // 同目录内避免撞名（与"新建宏"同一套规则），然后走统一改名链路
    const folder = tab.path.includes('/') ? tab.path.slice(0, tab.path.lastIndexOf('/')) : '宏';
    const newName = await generateUniqueFileName(folder, want);
    const ret = await renameMacroPath({ oldPath: tab.path, newName, kind: 'file' });
    if (!ret.ok) return;
    tab.path = ret.path;
    setFocusZone('files');
    const { refreshBindings } = await import('../macro-bind.js');
    await refreshBindings();
    renderEditorTabBar();
    renderEditorMacroBrowser();
  });

  q('#btnDeleteEditorMacro').addEventListener('click', async () => {
    const tab = targetTab();
    if (!tab) return showToast('请先打开一个宏标签');
    if (!window.confirm(`确认删除 ${tab.path} ?`)) return;
    if (!window.confirm(`再次确认：将永久删除 ${tab.path}，此操作不可恢复！`)) return;
    await apiCall('delete_macro', tab.path);
    closeTab(tab.id);
    showToast('已删除宏文件');
    const { refreshMacros, refreshBindings } = await import('../macro-bind.js');
    await refreshMacros();
    await refreshBindings();
    renderEditorTabBar();
    renderEditorMacroBrowser();
  });

  // 复制宏：目标目录/新文件名都可留空
  //   · 都留空        → 复制到原目录，文件名加「副本」
  //   · 只填目标目录  → 复制进该目录，文件名加「副本」
  //   · 填了文件名    → 用该文件名；若同名已存在 → 提示并自动加「副本」区分
  //   复制完成后自动打开这份副本（新标签）。
  q('#btnCopyMacro').addEventListener('click', async () => {
    const tab = targetTab();
    if (!tab) return showToast('请先打开一个宏标签');
    // ⚠️ 这里**不能**像「移动宏」那样给空目录补默认值：空 = 复制到原目录。
    const targetFolder = q('#editorFolder').value.trim();
    const newName = q('#editorNewName').value.trim();
    try {
      const ret = await apiCall('copy_macro', tab.path, targetFolder, newName);
      const { refreshMacros, refreshBindings } = await import('../macro-bind.js');
      await refreshMacros();
      await refreshBindings();
      if (ret.adjusted) {
        showToast(newName
          ? `「${newName}」已存在，已改名为「${ret.name}」`
          : `原目录已有同名副本，已改名为「${ret.name}」`);
      } else {
        showToast(`已复制为「${ret.name}」`);
      }
      await loadMacroToEditor(ret.path);
    } catch (err) {
      showToast(`复制失败: ${err.message}`);
    }
  });

  q('#btnMoveMacro').addEventListener('click', async () => {
    const tab = targetTab();
    if (!tab) return showToast('请先打开一个宏标签');
    const targetFolder = q('#editorFolder').value.trim() || '宏/录制宏';
    const ret = await apiCall('move_macro', tab.path, targetFolder);
    tab.path = ret.path;
    q('#selectedMacroPath').value = ret.path;
    const view = state.editorViews.find((v) => v.tabId === tab.id);
    if (view) { view.titleEl.textContent = tabLabel(tab.path); view.titleEl.title = tab.path; }
    showToast('移动完成');
    const { refreshMacros, refreshBindings } = await import('../macro-bind.js');
    await refreshMacros();
    await refreshBindings();
    renderEditorTabBar();
    renderEditorMacroBrowser();
  });

  q('#actionType').addEventListener('change', () => {
    switchActionType(q('#actionType').value);
  });

  q('#btnInsertBelow').addEventListener('click', () => {
    const view = getFocusedView();
    if (!view) return showToast('请先打开一个宏标签');
    try {
      const row = buildActionFromInputs();
      const target = resolveInsertTargetAfterSelection(view);
      insertActionAtTarget(view, row, target);
      renderViewList(view);
    } catch (err) {
      showToast(err.message);
    }
  });

  q('#btnAppendAction').addEventListener('click', () => {
    const view = getFocusedView();
    if (!view) return showToast('请先打开一个宏标签');
    try {
      const row = buildActionFromInputs();
      insertActionAtTarget(view, row, { type: 'root', index: view.rows.length });
      renderViewList(view);
    } catch (err) {
      showToast(err.message);
    }
  });

  q('#btnUpdateAction').addEventListener('click', () => {
    const view = getFocusedView();
    if (!view) return showToast('请先打开一个宏标签');
    try {
      updateCurrentActionFromEditor({ view });
      view.inlineEditingPathKey = pathKey(view.selectedActionPath);
    } catch (err) {
      showToast(err.message);
    }
  });

  q('#btnDeleteAction').addEventListener('click', () => { deleteSelectedActions(); });

  q('#btnSaveEditor').addEventListener('click', async () => {
    try { await saveActiveTab(); } catch (err) { showToast(err.message); }
  });

  q('#btnReloadEditor').addEventListener('click', async () => {
    try { await reloadActiveTab(); } catch (err) { showToast(err.message); }
  });

  q('#btnRunFromBreakpoint')?.addEventListener('click', () => {
    runFromBreakpoint().catch((err) => showToast(err.message));
  });

  // 点击窗格外部：收起内联编辑器
  document.addEventListener('click', (e) => {
    const view = getFocusedView();
    if (!view || !view.inlineEditingPathKey) return;
    const target = e.target;
    if (!(target instanceof Element)) return;
    if (target.closest('#editorPanes')) return;
    if (target.closest('#actionType') || target.closest('#actionArg1') || target.closest('#actionArg2')
      || target.closest('#btnUpdateAction') || target.closest('#btnInsertBelow')
      || target.closest('#btnAppendAction') || target.closest('#btnDeleteAction')) {
      return;
    }
    // 用编辑态自己的快照收尾；即使中途焦点/表单被别的宏改过也不会串写
    finalizeActionEdit(view);
    renderViewList(view);
  }, true);

  bindEditorRecord();
}

function bindEditorRecord() {
  const btnRecord = q('#btnEditorRecord');
  if (!btnRecord) return;

  function applyRecordButtonUi() {
    if (state.editorRecording) {
      btnRecord.textContent = '停止';
      btnRecord.classList.add('recording');
    } else {
      btnRecord.textContent = '录制';
      btnRecord.classList.remove('recording');
    }
  }

  btnRecord.addEventListener('click', async () => {
    if (state.editorRecording) {
      try { await apiCall('editor_record_stop'); } catch (err) { showToast(`停止录制失败: ${err.message}`); }
      state.editorRecording = false;
      applyRecordButtonUi();
      return;
    }
    const view = getFocusedView();
    if (!view) { showToast('请先打开一个宏标签再录制'); return; }
    try {
      const ret = await apiCall('editor_record_start');
      if (ret.already_recording) { showToast('录制已在进行中'); return; }
      state.editorRecording = true;
      state.editorRecordInsertIndex = null;
      state.editorRecordInsertedCount = 0;
      if (Array.isArray(view.selectedActionPath) && view.selectedActionPath.length) {
        const target = resolveInsertTargetAfterSelection(view);
        if (target.type === 'root') state.editorRecordInsertIndex = target.index;
        else if (target.type === 'loop') state.editorRecordInsertIndex = { loopPath: target.loopPath, index: target.index };
      } else {
        state.editorRecordInsertIndex = view.rows.length;
      }
      state.editorRecordBuffer = [];
      // 整段录制合成**一步**撤销：beginUndoGroup 之后所有插入都不单独压栈，
      // 停止时 endUndoGroup + pushUndoForView 一次性压入"录制前 → 录制后"。
      beginUndoGroup();
      applyRecordButtonUi();
      showToast('录制已开始，键鼠操作将被记录');
    } catch (err) {
      showToast(`启动录制失败: ${err.message}`);
    }
  });

  function recordView() { return getFocusedView(); }

  function getContainerForRecordTarget() {
    const view = recordView();
    if (!view) return null;
    const idx = state.editorRecordInsertIndex;
    if (idx === null || idx === undefined || typeof idx === 'number') return view.rows;
    if (idx.loopPath) {
      const loopAction = getActionAtPath(view, idx.loopPath);
      if (loopAction && Array.isArray(loopAction[2])) return loopAction[2];
    }
    return view.rows;
  }

  function getInsertIndexForRecord() {
    const view = recordView();
    if (!view) return 0;
    const idx = state.editorRecordInsertIndex;
    const count = state.editorRecordInsertedCount || 0;
    if (idx === null || idx === undefined) return view.rows.length;
    if (typeof idx === 'number') return idx + count;
    if (idx.loopPath) return idx.index + count;
    return view.rows.length;
  }

  function setSelectedLineByRecordIndex() {
    const view = recordView();
    if (!view) return;
    const idx = state.editorRecordInsertIndex;
    const count = state.editorRecordInsertedCount || 0;
    if (count <= 0) return;
    const lastInserted = count - 1;
    if (idx === null || idx === undefined) setSelectedLine(view, [view.rows.length - 1], 'action');
    else if (typeof idx === 'number') setSelectedLine(view, [idx + lastInserted], 'action');
    else if (idx.loopPath) setSelectedLine(view, [...idx.loopPath, idx.index + lastInserted], 'action');
  }

  window._onEditorRecordEvent = function(payload) {
    if (!state.editorRecording) return;
    const view = recordView();
    if (!view) return;
    try {
      const data = typeof payload === 'string' ? JSON.parse(payload) : payload;
      const { cmd, key, prev_delay_ms } = data;

      if (prev_delay_ms > 0 && state.editorRecordInsertedCount > 0) {
        const container = getContainerForRecordTarget();
        if (container) {
          const prevIdx = getInsertIndexForRecord() - 1;
          if (prevIdx >= 0 && prevIdx < container.length) {
            const prevAction = container[prevIdx];
            if (prevAction && prevAction[0] in { kd: 1, ku: 1, md: 1, mu: 1 }) prevAction[2] = prev_delay_ms;
          }
        }
      }
      if (state.editorRecordBuffer.length > 0 && prev_delay_ms > 0) {
        const last = state.editorRecordBuffer[state.editorRecordBuffer.length - 1];
        last[2] = prev_delay_ms;
      }

      const action = [cmd, key, 0];
      state.editorRecordBuffer.push(action);

      const container = getContainerForRecordTarget();
      if (container) {
        const insIdx = getInsertIndexForRecord();
        container.splice(insIdx, 0, cloneAction(action));
        // 录制写入顶层行 → 测试点行号同步右移（跟着动作走）
        if (container === view.rows) shiftBreakpointsForInsert(view, insIdx);
        state.editorRecordInsertedCount++;
        setSelectedLineByRecordIndex();
        renderViewList(view);
      }
    } catch (e) {
      console.error('_onEditorRecordEvent error:', e);
    }
  };

  window._onEditorRecordStop = function(payload) {
    if (!state.editorRecording) return;
    state.editorRecording = false;
    applyRecordButtonUi();
    const view = recordView();
    try {
      const container = getContainerForRecordTarget();
      if (view && container) {
        if (state.editorRecordInsertedCount > 0) {
          const lastIdx = getInsertIndexForRecord() - 1;
          if (lastIdx >= 0 && lastIdx < container.length) {
            const lastAction = container[lastIdx];
            if (lastAction && lastAction[0] === 'mu' && lastAction[1] === 'left') {
              container.splice(lastIdx, 1);
              if (container === view.rows) shiftBreakpointsForRemove(view, lastIdx);
              state.editorRecordInsertedCount--;
              if (state.editorRecordInsertedCount > 0) {
                const prevIdx = getInsertIndexForRecord() - 1;
                if (prevIdx >= 0 && prevIdx < container.length) {
                  const prevAction = container[prevIdx];
                  if (prevAction && prevAction[0] === 'md' && prevAction[1] === 'left') {
                    container.splice(prevIdx, 1);
                    if (container === view.rows) shiftBreakpointsForRemove(view, prevIdx);
                    state.editorRecordInsertedCount--;
                  }
                }
              }
            }
          }
        }
        if (state.editorRecordInsertedCount > 0) setSelectedLineByRecordIndex();

        const data = typeof payload === 'string' ? JSON.parse(payload) : payload;
        const tailDelay = data?.tail_delay_ms || 0;
        if (tailDelay > 0 && state.editorRecordInsertedCount > 0) {
          const cont = getContainerForRecordTarget();
          if (cont) {
            const prevIdx = getInsertIndexForRecord() - 1;
            if (prevIdx >= 0 && prevIdx < cont.length) {
              const prevAction = cont[prevIdx];
              if (prevAction && prevAction[0] in { kd: 1, ku: 1, md: 1, mu: 1 }) prevAction[2] = tailDelay;
            }
          }
        }
      }
    } catch (e) {
      console.error('_onEditorRecordStop error:', e);
    }
    state.editorRecordBuffer = [];
    state.editorRecordInsertIndex = null;
    state.editorRecordInsertedCount = 0;
    // 录制结束 → 合并成一步撤销（与 editor_record_start 里的 beginUndoGroup 配对）
    endUndoGroup();
    if (view) pushUndoForView(view);
    if (view) renderViewList(view);
    showToast('录制已停止');
  };
}

// 仅用于静态预览自检：验证小窗排序 / 拖放插入位置（不参与正常流程）
export function previewOps(op) {
  if (op === 'reorder-last-first') {
    const last = state.editorViews[state.editorViews.length - 1];
    if (last) reorderPanes(last.id, -1e6); // clientX 极小 → 插到最前
    return;
  }
  if (op === 'insert-front') {
    if (state.editorTabs[2]) createNewPaneWithTab(state.editorTabs[2], 0);
    return;
  }
  if (op === 'insert-mid') {
    if (state.editorTabs[2]) createNewPaneWithTab(state.editorTabs[2], 1);
    return;
  }
  if (op === 'bp') {
    const v = state.editorViews[0] || getFocusedView();
    if (v && v.rows && v.rows.length) {
      if (!v.breakpoints) v.breakpoints = new Set();
      v.breakpoints.add('0');
      if (v.rows.length > 4) v.breakpoints.add('4');
      renderViewList(v);
    }
    return;
  }
  if (op === 'bp-multi') {
    // 自检两两配对区间推导：5 / 19 / 40（1 基）→ 5~19 + 40~末尾（跳过 20~39）
    const v = state.editorViews[0] || getFocusedView();
    if (v && v.rows && v.rows.length) {
      v.breakpoints = new Set(['5', '19', '40']);
      renderViewList(v);
      // 自检结果写进 document.title（无头浏览器读标题断言，不刷控制台）
      const lines = breakpointsToLineIndices(v);
      document.title = `BPMULTI lines=${lines.join(',')} segs=${JSON.stringify(buildSegments(lines, v.rows.length))}`
        + ` display=${buildSegmentsDisplay(lines, v.rows.length)}`;
    }
    return;
  }
  if (op === 'bp-pairs') {
    // 自检"两对测试点"（0 基）：6 / 19 / 26 / 36 → 7~20 + 27~37（跳过 21~26）
    // 用与示例宏行数匹配的下标，保证 4 个点都在范围内（越界的会被一致地忽略）
    const v = state.editorViews[0] || getFocusedView();
    if (v && v.rows && v.rows.length) {
      const n = v.rows.length;
      const pk = (i) => String(Math.min(i, Math.max(0, n - 1)));
      v.breakpoints = new Set([pk(6), pk(19), pk(26), pk(36)].filter((x, i, a) => a.indexOf(x) === i));
      renderViewList(v);
      const lines = breakpointsToLineIndices(v);
      document.title = `BPPAIRS lines=${lines.join(',')} segs=${JSON.stringify(buildSegments(lines, v.rows.length))}`
        + ` display=${buildSegmentsDisplay(lines, v.rows.length)}`;
    }
    return;
  }
  if (op === 'bp-inline') {
    // 打开第 3 行的双击内联编辑面板（用于自检"注释动作"按钮回到原位后的呈现）
    previewOps('bp');
    const v = state.editorViews[0] || getFocusedView();
    if (v && v.rows && v.rows.length > 2) {
      if (v.breakpoints) v.breakpoints.add('2');
      v.inlineEditingPathKey = '2';
      renderViewList(v);
    }
    return;
  }
  if (op === 'panes') {
    // 自检：报告当前小窗数量与标签数量，并打印到 title（配合 --dump-dom 读取）
    const wrap = q('#editorPanes');
    const n = state.editorViews.length;
    const domN = wrap ? wrap.querySelectorAll('.editor-pane').length : -1;
    const msg = `PANES states=${n} dom=${domN} tabs=${state.editorTabs.length}`;
    document.title = msg;
    return;
  }
  if (op === 'dragimport') {
    // 自检「从宏文件夹拖入 → 插入 import」。
    // 覆盖 4 条路径（结果全部写进 document.title，供无头浏览器断言）：
    //   a) 落点=动作列表内的某一行  → 插到该行（细粒度插入）
    //   b) 落点=动作列表空白处      → 追加到末尾
    //   c) 落点=小窗标题栏（列表外）→ 兜底追加到该小窗末尾
    //   d) 非 .json 宏              → 拒绝，不插入
    // 关键：dragover/drop 都带 text/macro-path，且 types 里必须有它
    //（浏览器只允许 dragover 里 preventDefault 过的元素接收 drop）。
    const v = state.editorViews[0] || getFocusedView();
    const list = v && v.listEl;
    const q2 = new URLSearchParams(location.search);
    const want = q2.get('p_path') || '宏/示例/连招B.json';
    const bad = q2.get('p_badpath') || '宏/示例/连招B.xml';
    const panes = q('#editorPanes');
    let result = 'DRAGIMPORT fail:no-view';

    const fire = (target, path) => {
      const dt = new DataTransfer();
      dt.setData('text/macro-path', path);
      dt.setData('text/plain', path);
      const overEv = new DragEvent('dragover', { bubbles: true, cancelable: true, dataTransfer: dt });
      target.dispatchEvent(overEv);
      // ★ 这是 🚫 的直接判据：dragover 被 preventDefault 了浏览器才允许 drop，
      //   否则光标一路显示 🚫 且 drop 不派发。把结果一并回报，便于断言。
      dragOk = overEv.defaultPrevented;
      const ev = new DragEvent('drop', { bubbles: true, cancelable: true, dataTransfer: dt });
      target.dispatchEvent(ev);
    };
    let dragOk = false;
    const countImport = () => v.rows.findIndex((r) => Array.isArray(r) && r[0] === 'import' && r[1] === want);

    if (list) {
      const mode = q2.get('p_dropmode') || (q2.get('p_dropfirst') === '1' ? 'row' : 'blank');
      const before = v.rows.length;

      if (mode === 'row') {
        fire(list.querySelector('li') || list, want);
      } else if (mode === 'title') {
        const head = v.el.querySelector('.editor-pane-head');
        fire(head || v.el, want);
      } else {
        fire(list, want);
      }

      const added = v.rows.length - before;
      const hitIdx = countImport();

      // 额外验证：非 json 必须被拒绝
      const beforeBad = v.rows.length;
      fire(list, bad);
      const badAdded = v.rows.length - beforeBad;

      const ok = added === 1 && hitIdx >= 0 && badAdded === 0 && dragOk;
      result = ok
        ? `DRAGIMPORT ok mode=${mode} drag=${dragOk} added=${added} at=${hitIdx} rejected=${badAdded === 0} import=${want}`
        : `DRAGIMPORT fail mode=${mode} drag=${dragOk} added=${added} hitIdx=${hitIdx} badAdded=${badAdded}`;
    } else if (panes) {
      result = 'DRAGIMPORT fail:no-list';
    }
    document.title = result;
    return;  }
  if (op === 'ext') {
    setExtCommandsForPreview([
      {
        name: 'ext.echo', label: '测试回显（内置）', has_handler: true,
        args: [
          { name: 'text', label: '文本', type: 'string', default: 'hello' },
          { name: 'count', label: '次数', type: 'number', default: 1, min: 1, max: 10, step: 1 },
        ],
      },
      {
        name: 'fps.lock', label: '锁定帧率（需插件）', planned: true, has_handler: false,
        args: [
          { name: 'fps', label: '目标帧率', type: 'number', default: 30, min: 1, max: 240, step: 1 },
          { name: 'mode', label: '方式', type: 'enum', default: 'set', options: ['set', 'restore'] },
        ],
      },
    ]);
    const sel = q('#actionType');
    if (sel) sel.value = 'ext';
    refreshExtForm();
  }
}

// 仅用于"无后端静态预览"：填充示例标签与小窗。
//
// **默认一个示例标签都不建** —— 那些"连招A/B/测试C"假宏没有真实路径，
// 用户用不到，反而一进编辑器就占着标签栏、还会被误当成真实宏。
// 真实使用（pywebview + 后端）走 bindEditorActions，本来就是"只开 1 个空窗、等用户点宏"。
//
// 只有显式传 `sampleTabs: true`（自检截图用，见 ?p_op=samples）才会灌示例数据。
export function seedPreviewTabs(paneCount = 1, { sampleTabs = false } = {}) {
  const wrap = ensurePanes();

  if (sampleTabs) {
    // 第一条故意做长，便于自检"小窗内独立滚动"
    const longRows = [['note', '长宏示例（用于验证小窗内滚动）']];
    for (let i = 0; i < 18; i++) {
      const k = ['w', 'a', 's', 'd'][i % 4];
      longRows.push(['kd', k, 50], ['ku', k, 60]);
    }
    longRows.push(['ext', 'fps.lock', 30]);

    const samples = [
      ['宏/示例/连招A.json', longRows],
      ['宏/示例/连招B.json', [['loop', 3, [['kd', 'w', 50], ['ku', 'w', 100]]], ['move_to', 960, 540, 150], ['scroll', 120]]],
      ['宏/示例/测试C.json', [['note', '演示注释'], ['md', 'left', 50], ['mu', 'left', 50], { __raw: '["未知指令示例",1,2]' }]],
    ];
    samples.forEach(([path, rows]) => {
      const tab = { id: `t${++state.editorTabSeq}`, path, rows: normalizeMacroRows(rows), dirty: false, savedSnapshot: '' };
      snapshotTab(tab);
      resetUndo(tab);
      state.editorTabs.push(tab);
    });
    state.activeTabId = state.editorTabs[0] ? state.editorTabs[0].id : null;

    // 只把第一个标签装入默认小窗；其余留在标签栏，可拖拽出更多小窗
    if (state.editorTabs[0]) placeTab(state.editorTabs[0]);
    const extra = Math.max(0, Math.min(MAX_PANES, paneCount) - 1);
    for (let i = 0; i < extra; i++) {
      if (state.editorTabs[i + 1]) createNewPaneWithTab(state.editorTabs[i + 1]);
    }
    if (state.editorTabs[1]) state.editorTabs[1].dirty = true;
    state.editorTabs.forEach((tab) => markTabDirty(tab));
  }

  // 兜底：无论上面怎么走，最终**只允许 1 个小窗**（除非显式请求更多用于截图自检）
  if (paneCount <= 1 && wrap) {
    const views = state.editorViews;
    for (let i = views.length - 1; i >= 1; i--) {
      views[i].el.remove();
    }
    state.editorViews.splice(1);
    renderPanesPlaceholder();
  }

  renderEditorTabBar();
}
