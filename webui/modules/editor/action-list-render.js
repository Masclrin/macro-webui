import { state } from '../core/state.js';
import { q, showToast } from '../core/dom.js';
import { pathKey, keyToPath, isLoopAction, isPackAction, isContainerAction, containerCmd, isRawRow, formatActionLabel, cloneAction } from './action-model.js';
import { getActionAtPath, getParentInsertTarget, setSelectedLine, getActionAndContainerByPath, getContainerForTarget, clearExpandedLoopKeysByPrefix, insertActionAtTarget, moveActionToTarget, shiftBreakpointsForInsert, shiftBreakpointsForRemove, shiftBreakpointsForReplace } from './action-ops.js';
import { pushUndoForView } from './undo.js';
import { clearSelection, toggleSelection, setSelection, addToSelection, moveActions, selectedPaths, cutKeysForView } from './selection.js';
import { fillActionEditorByAction, buildActionFromInputs, ensureActionFormDefaultsForType } from './action-form.js';
import { toggleCommentForPath } from './comment-ops.js';
import { startInlineEdit, appendInlineEditorRow } from './inline-editor.js';
import { updateBpVisual, buildBpParity } from './bp-visual.js';
import { persistTestpoints } from './testpoint-sync.js';
import { marksMapOf, initMarkMenu, inheritMark, persistMarks } from './marks.js';
import { setViewRenderer } from './render-bus.js';

// 每个列表 DOM 对应的「行数据」映射（行数据含路径与动作引用）
const lineDataByList = new WeakMap();

// 纯函数版渲染行（不依赖视图，容器一律折叠）——保留供外部复用
export function buildActionRenderLines(actions, parentPath = [], depth = 0, lines = []) {
  (Array.isArray(actions) ? actions : []).forEach((action, index) => {
    const path = [...parentPath, index];
    lines.push({
      kind: 'action',
      path,
      depth,
      action,
      isLoopHead: isContainerAction(action),
      containerCmd: containerCmd(action),
      expanded: false,
    });
  });
  return lines;
}

/**
 * 把 import 动作替换成一个「动作包」（pack），并默认展开。
 *
 * 与老版「直接摊平成 N 行」的区别：
 *   · 子宏内容**内联复制**进 pack，改它不会影响原路径的子宏文件；
 *   · pack 可折叠，长宏里一眼能看出"这一坨是起手/收招"；
 *   · pack 支持继续往里拖动作、也支持嵌套（pack 里再放 pack / loop / import）。
 * 仍然可撤销（撤销栈是整份 rows 快照）。
 */
export function convertImportToPack(view, path, packName, innerRows) {
  const found = getActionAndContainerByPath(view, path);
  if (!found) return false;
  const { container, index, action: original } = found;
  const isRoot = Array.isArray(path) && path.length === 1;

  const block = (Array.isArray(innerRows) ? innerRows : []).map((row) => cloneAction(row));
  const packAction = ['pack', String(packName || '动作包'), block];
  container.splice(index, 1, packAction);

  // 原 import 对象被替换 → 颜色过继给新的 pack 行
  if (inheritMark(view, original, packAction)) persistMarks(view);

  // 顶层"1 行换 1 行"→ 测试点行号不动；此处保留调用以便未来 pack 头占多行时扩展
  if (isRoot) shiftBreakpointsForReplace(view, index, 1);

  // 默认展开：用户刚做完"展开动作"，就是要看到里面的内容
  view.expandedLoopPathKeys.add(pathKey(path));
  setSelectedLine(view, [index], 'action');
  pushUndoForView(view);
  return true;
}

// 兼容旧调用名（外部若还在用 expandImportAction，语义已变为"转成动作包"）
export const expandImportAction = convertImportToPack;

/**
 * 解包：把动作包里的子动作摊平回父容器（包本身消失）。
 * 与"打包展开"互为逆操作，同样可撤销。
 */
export function unpackAction(view, path) {
  const found = getActionAndContainerByPath(view, path);
  if (!found) return false;
  const { container, index, action } = found;
  if (!isPackAction(action)) return false;

  const isRoot = Array.isArray(path) && path.length === 1;
  const block = Array.isArray(action[2]) ? action[2] : [];
  const clones = block.map((row) => cloneAction(row));

  container.splice(index, 1, ...clones);

  // 包展开态挂在包自己的 path 上 → 解包后这些 path 已失效
  clearExpandedLoopKeysByPrefix(view, path);

  if (isRoot) {
    if (clones.length === 0) shiftBreakpointsForRemove(view, index);
    else shiftBreakpointsForReplace(view, index, clones.length);
  }

  const parentPath = path.slice(0, -1);
  setSelectedLine(view, clones.length ? [...parentPath, index] : parentPath, 'action');
  pushUndoForView(view);
  showToast(`已解包 ${clones.length} 个动作`);
  return true;
}

// 按 view 的展开状态生成渲染行
function buildLines(view) {
  const lines = [];
  const walk = (actions, parentPath, depth, inPack) => {
    actions.forEach((action, index) => {
      const path = [...parentPath, index];
      if (isContainerAction(action)) {
        const cmd = containerCmd(action);
        const expanded = view.expandedLoopPathKeys.has(pathKey(path));
        const nextInPack = inPack || cmd === 'pack';
        lines.push({
          kind: 'action',
          path,
          depth,
          action,
          isLoopHead: true,
          containerCmd: cmd,
          expanded,
          inPack,
        });
        if (expanded) {
          const block = Array.isArray(action[2]) ? action[2] : [];
          if (!block.length) {
            lines.push({ kind: 'loop_empty', path, depth: depth + 1, action, containerCmd: cmd, inPack: nextInPack });
          } else {
            walk(block, path, depth + 1, nextInPack);
          }
          lines.push({ kind: 'loop_end', path, depth, action, containerCmd: cmd, inPack });
        }
        return;
      }
      lines.push({ kind: 'action', path, depth, action, isLoopHead: false, expanded: false, inPack });
    });
  };
  walk(Array.isArray(view.rows) ? view.rows : [], [], 0, false);
  return lines;
}

function getDropTargetFromLine(view, line) {
  if (line.kind === 'loop_end') {
    const containerAction = getActionAtPath(view, line.path);
    const block = isContainerAction(containerAction) ? containerAction[2] : [];
    return { type: 'loop', loopPath: [...line.path], index: block.length };
  }
  if (line.kind === 'loop_empty') {
    return { type: 'loop', loopPath: [...line.path], index: 0 };
  }
  if (line.kind === 'action' && line.isLoopHead && line.expanded) {
    return { type: 'loop', loopPath: [...line.path], index: 0 };
  }
  return getParentInsertTarget(view, line.path, 1);
}

export function updateCurrentActionFromEditor(options = {}) {
  const view = options.view || (typeof state.getFocusedView === 'function' ? state.getFocusedView() : null);
  const silent = Boolean(options.silent);
  if (!view) return;
  // 编辑态写回必须锁定「进入编辑时那一行」：退出编辑时焦点/选中行可能已经变了。
  const targetPath = Array.isArray(options.actionPath) ? options.actionPath : view.selectedActionPath;
  if (!Array.isArray(targetPath) || !targetPath.length) {
    if (!silent) showToast('请先在动作列表中选择一个动作');
    return;
  }

  const info = getActionAndContainerByPath(view, targetPath);
  if (!info) {
    if (!silent) showToast('选中动作已失效，请重新选择');
    return;
  }

  const existing = info.action;
  const fromContainer = isContainerAction(existing);
  const fromCmd = containerCmd(existing);
  // 有编辑快照时用快照的类型判断容器保护，别读已被别的动作覆盖的全局表单
  const toType = options.rawText !== undefined ? '__raw__'
    : (options.values ? options.values.type : q('#actionType').value);

  if (fromContainer && toType !== fromCmd) {
    if (silent) return;
    const ok = window.confirm(`当前是 ${fromCmd} 动作，改成其他类型会丢失其内部动作。是否继续？`);
    if (!ok) return;
  }

  let next;
  if (options.rawText !== undefined) {
    next = { __raw: String(options.rawText) };
  } else {
    next = buildActionFromInputs({ existingAction: existing, values: options.values });
  }
  info.container[info.index] = next;
  // 表单保存也是"换对象" → 高亮必须跟着走（用户要求：改内容后标记保持）
  if (inheritMark(view, existing, next)) persistMarks(view);

  if (fromContainer && !isContainerAction(next)) {
    clearExpandedLoopKeysByPrefix(view, targetPath);
  }

  pushUndoForView(view);
  renderViewList(view);
  if (!silent) showToast('当前动作已修改');
}

export function renderViewList(view) {
  const list = view && view.listEl;
  if (!list) return;

  const scrollTop = list.scrollTop;
  list.innerHTML = '';
  const map = new Map();
  lineDataByList.set(list, map);

  const lines = buildLines(view);
  const frag = document.createDocumentFragment();
  // 两两配对配色：预先算好「行下标 → 奇偶」，整表重建时直接上色
  const bpParity = buildBpParity(view);
  // 行标记：颜色挂在**动作对象**上（WeakMap），整表重建时现场取
  const markMap = marksMapOf(view);

  lines.forEach((line, lineIndex) => {
    const li = document.createElement('li');
    const lineKey = pathKey(line.path);
    const active = Array.isArray(view.selectedActionPath)
      && pathKey(view.selectedActionPath) === lineKey
      && view.selectedLineKind === line.kind;

    li.classList.toggle('active', active);
    // 多选高亮 + 待剪切蒙版（整表重建时同步，配合 updateSelectionHighlight 的就地刷新）
    const multiOn = !active && view.selectedActionPaths instanceof Set
      && view.selectedActionPaths.has(lineKey);
    const cutOn = cutKeysForView(view).has(lineKey);
    li.classList.toggle('selected', multiOn);
    li.classList.toggle('cut', cutOn);
    li.classList.toggle('editing', !state.batchCommentMode && line.kind === 'action' && view.inlineEditingPathKey === lineKey);
    if (line.kind === 'action' && line.isLoopHead) {
      li.classList.add('loop-head');
      if (line.containerCmd === 'pack') li.classList.add('pack-head');
    }
    if (line.kind === 'loop_end') {
      li.classList.add('loop-end');
      if (line.containerCmd === 'pack') li.classList.add('pack-end');
    }
    if (line.kind === 'loop_empty') {
      li.classList.add('loop-empty');
      if (line.containerCmd === 'pack') li.classList.add('pack-empty');
    }
    // 包内行（任意深度的子动作）打上淡底，让"这一坨是一个包"一眼可辨
    if (line.inPack && line.kind === 'action' && !line.isLoopHead) li.classList.add('in-pack');
    if (line.inPack && line.kind === 'action' && line.isLoopHead && line.containerCmd !== 'pack') {
      li.classList.add('in-pack');
    }
    if (line.kind === 'action' && isRawRow(line.action)) li.classList.add('raw-line');
    // 行标记（右键取色盘设置）：仅动作行；色值由 styles.css 的 [data-mark] 决定
    if (line.kind === 'action') {
      const markColor = markMap.get(line.action);
      if (markColor) li.dataset.mark = markColor;
    }
    li.dataset.lineKey = lineKey;
    li.dataset.lineKind = line.kind;
    li.draggable = line.kind === 'action' || line.kind === 'loop_end';

    map.set(`${lineKey}:${line.kind}`, line);

    // 行号即"测试点开关"（仅顶层动作行可设）：
    //   已是测试点 → 数字背景高亮；非测试点 → 保持普通行号外观。
    // 不再单独占用一列按钮，默认也不显示 ○/● 噪声。
    const idxEl = document.createElement('span');
    idxEl.className = 'action-index';
    idxEl.textContent = String(lineIndex + 1);
    if (line.kind === 'action' && line.depth === 0) {
      const kind = bpParity.get(lineIndex); // 'odd'（起点）/ 'even'（终点）/ undefined
      idxEl.classList.add('bp-toggle');
      idxEl.classList.toggle('on', !!kind);
      idxEl.classList.toggle('bp-odd', kind === 'odd');
      idxEl.classList.toggle('bp-even', kind === 'even');
      if (!kind) {
        idxEl.title = `把第 ${lineIndex + 1} 行设为测试点（可从测试点运行到此）`;
      } else if (kind === 'odd') {
        idxEl.title = `第 ${lineIndex + 1} 行是测试点【起点·浅绿】 —— 与下一个测试点配对；点击取消`;
      } else {
        idxEl.title = `第 ${lineIndex + 1} 行是测试点【终点·橙黄】 —— 与上一个测试点配对；点击取消`;
      }
      idxEl.dataset.bpPath = lineKey;
    }

    const textWrap = document.createElement('span');
    textWrap.className = 'action-text';

    const indent = document.createElement('span');
    indent.className = 'action-indent';
    indent.style.width = `${line.depth * 14}px`;
    textWrap.appendChild(indent);

    if (line.kind === 'action' && line.isLoopHead) {
      const toggle = document.createElement('button');
      toggle.type = 'button';
      toggle.className = line.containerCmd === 'pack' ? 'loop-toggle pack-toggle' : 'loop-toggle';
      toggle.textContent = line.expanded ? '▼' : '▶';
      toggle.title = line.expanded ? '收起' : '展开';
      textWrap.appendChild(toggle);
      textWrap.appendChild(document.createTextNode(formatActionLabel(line.action, line.expanded)));
    } else if (line.kind === 'loop_end') {
      textWrap.appendChild(document.createTextNode(line.containerCmd === 'pack' ? '↳ 动作包结尾' : '↳ loop_end'));
    } else if (line.kind === 'loop_empty') {
      textWrap.appendChild(document.createTextNode(line.containerCmd === 'pack'
        ? '(动作包内暂无动作，可拖拽动作到这里)'
        : '(loop 内暂无动作，可拖拽动作到这里)'));
    } else {
      textWrap.appendChild(document.createTextNode(formatActionLabel(line.action, false)));
    }

    li.appendChild(idxEl);
    li.appendChild(textWrap);
    frag.appendChild(li);

    if (!state.batchCommentMode && line.kind === 'action' && view.inlineEditingPathKey === lineKey) {
      appendInlineEditorRow(view, frag, line, lineKey, {
        toggleCommentForPath,
        renderViewList,
        updateCurrentActionFromEditor,
        convertImportToPack,
        unpackAction,
      });
    }
  });

  list.appendChild(frag);
  list.scrollTop = scrollTop;

  // 整表重建后补一次选中描边（就地更新走 updateSelectionHighlight）
  applySelectionOutline(view);

  if (typeof state.onViewRendered === 'function') state.onViewRendered(view);
}

function lineDataFromLi(list, li) {
  if (!list || !li || !li.dataset.lineKey) return null;
  const map = lineDataByList.get(list);
  if (!map) return null;
  return map.get(`${li.dataset.lineKey}:${li.dataset.lineKind}`) || null;
}

// drag 事件的 e.target 可能是**文本节点**（Chrome 会把拖拽起点报成文字节点），
// 直接调 .closest 会抛 "closest is not a function"。统一先取最近的 Element。
function elFrom(target) {
  if (target instanceof Element) return target;
  if (target && target.parentElement) return target.parentElement;
  return null;
}

// 宏文件夹拖进来的条目是否可作为 import 附加。
// 可视化编辑器只处理 **JSON** 宏（import 节点最终由引擎侧 json 解析消费）；
// .xml/.lua/.ahk/.xmbcs/.txt 不在本项目可视化编辑范围内，直接拒绝。
const ATTACHABLE_MACRO_EXTS = ['.json'];
function isMacroAttachable(path) {
  const p = String(path || '').toLowerCase().trim();
  if (!p) return false;
  if (p.startsWith('.')) return false;              // 隐藏文件（测试点伴生 / 临时宏）
  if (p.includes('.macrotest.')) return false;      // 测试点伴生文件
  if (p.includes('.__testrun.')) return false;      // 试运行临时宏
  if (p.includes('.recording.')) return false;      // 录制中间产物
  return ATTACHABLE_MACRO_EXTS.some((ext) => p.endsWith(ext));
}

// 从宏文件夹拖入时，dataTransfer 里带的类型（macro-tree.js 会同时写 text/macro-path 与 text/plain）。
// **dragover 阶段不能依赖 getData()**：此时 DataTransfer 处于 protected mode，
// 多数浏览器对非 text/plain 的类型返回空串 → 判定失败 → 不 preventDefault → 光标显示 🚫、drop 不触发。
// 所以只用 types（任何阶段都可读）判断"这是不是一次宏文件拖拽"。
function hasMacroDropType(e) {
  const types = Array.from((e.dataTransfer && e.dataTransfer.types) || []);
  return types.includes('text/macro-path');
}

// 拖拽中实际取路径（drop 阶段 getData 可用）
function readMacroDropPath(e) {
  if (!e.dataTransfer) return '';
  let p = '';
  try { p = e.dataTransfer.getData('text/macro-path') || ''; } catch (err) { p = ''; }
  if (!p) { try { p = e.dataTransfer.getData('text/plain') || ''; } catch (err) { p = ''; } }
  // text/plain 可能带文件系统路径前缀（file:// 或绝对路径），统一成仓库相对路径
  p = String(p).replace(/^file:\/\/\/?/, '').replace(/\\/g, '/').trim();
  return p;
}

// 仅就地更新选中高亮（**不重建列表**，避免打断双击/拖拽）
// 多选（2026-10-12）：锚点行加 .active，其余选中行加 .selected，
// 待剪切（Ctrl+X 后）的行加 .cut（浅灰蒙版）。
export function updateSelectionHighlight(view) {
  const list = view && view.listEl;
  if (!list) return;
  const anchorKey = Array.isArray(view.selectedActionPath) ? pathKey(view.selectedActionPath) : '';
  const sel = view.selectedActionPaths instanceof Set ? view.selectedActionPaths : new Set();
  const cut = cutKeysForView(view);
  list.querySelectorAll('li').forEach((li) => {
    if (li.classList.contains('action-inline-editor')) return;
    const key = li.dataset.lineKey || '';
    const on = !!anchorKey && key === anchorKey && li.dataset.lineKind === view.selectedLineKind;
    li.classList.toggle('active', on);
    li.classList.toggle('selected', !on && sel.has(key));
    li.classList.toggle('cut', cut.has(key));
  });
  applySelectionOutline(view);
}

/**
 * 给「选中行」打描边标记（2026-10-19）。
 *
 * 语义：
 *   · 单选 / 锚点行 → 自己一组，四边全画（单行方框）；
 *   · 多选           → **连续的一段算一组**，首行封顶、末行封底，中间只画左右边，
 *                      相邻行紧贴 → 左右边线自然连成一条，看起来就是"这一组的整体外框"；
 *   · 中间夹了没选中的行（或 loop_end / 内联编辑行）→ 断开成两组。
 *
 * 实现：只加减 `sel-span / sel-first / sel-last` 三个 class，边框由 CSS 的
 * `::after` 画（真 border 会撑高行、让列表滚动位置抖动）。
 * 必须在「整表重建」和「就地更新高亮」两条路径上都调用，否则描边会残留。
 */
export function applySelectionOutline(view) {
  const list = view && view.listEl;
  if (!list) return;
  const anchorKey = Array.isArray(view.selectedActionPath) ? pathKey(view.selectedActionPath) : '';
  const sel = view.selectedActionPaths instanceof Set ? view.selectedActionPaths : new Set();

  const lis = Array.from(list.querySelectorAll(':scope > li'));
  const flags = lis.map((li) => {
    if (li.classList.contains('action-inline-editor')) return false;
    const key = li.dataset.lineKey || '';
    const kind = li.dataset.lineKind || '';
    // 锚点行：无论它是动作行还是 loop_end/loop_empty，都单独成框
    const isAnchor = !!anchorKey && key === anchorKey && kind === view.selectedLineKind;
    // 多选只认同动作行：loop_end 与 loop 头同 pathKey，若不排除会把整段 loop 圈进来
    const isMulti = kind === 'action' && sel.has(key);
    return isAnchor || isMulti;
  });

  lis.forEach((li, i) => {
    li.classList.remove('sel-span', 'sel-first', 'sel-last');
    if (!flags[i]) return;
    li.classList.add('sel-span');
    if (!flags[i - 1]) li.classList.add('sel-first');
    if (!flags[i + 1]) li.classList.add('sel-last');
  });
}

// 就地更新"测试点"标记（不重建列表）—— 实现在 bp-visual.js，此处再导出以兼容旧调用
export { updateBpVisual };

// 就地收起内联编辑器（不重建列表）
function removeInlineEditorInPlace(view) {
  const list = view && view.listEl;
  if (!list) return;
  const el = list.querySelector('li.action-inline-editor[data-inline-editor-for]');
  if (el) el.remove();
  const cur = list.querySelector('li.editing');
  if (cur) cur.classList.remove('editing');
  view.inlineEditingPathKey = null;
  view.inlineEditBuffer = null;
}

// 在窗格容器上做一次事件委托（支持动态增删窗格）
export function initPaneContainerEvents(container, resolveView) {
  if (!container || container.dataset.paneEventsReady === '1') return;
  container.dataset.paneEventsReady = '1';

  const viewOf = (target) => {
    const paneEl = target instanceof Element ? target.closest('.editor-pane') : null;
    return paneEl ? resolveView(paneEl) : null;
  };

  // 右键 → 行标记取色盘（红色重点 / 橙色待改 / …… ；纯阅读辅助，不写宏文件）
  // 颜色变化要压进撤销栈：否则"先标色 → 再改内容 → Ctrl+Z"会退回到
  // 标色之前的快照，把刚标的高亮全丢掉（用户反馈的核心问题之一）。
  initMarkMenu(container, resolveView, (v) => {
    pushUndoForView(v);
    persistMarks(v);
  });

  container.addEventListener('click', (e) => {
    const view = viewOf(e.target);
    if (!view) return;
    if (typeof state.onFocusView === 'function') state.onFocusView(view);
    const list = view.listEl;
    const tel = elFrom(e.target);

    // 行号 = 测试点开关（点击切换，不再单独占一列按钮）
    const bpEl = tel && tel.closest('.action-index.bp-toggle');
    if (bpEl && bpEl.dataset.bpPath) {
      if (!view.breakpoints) view.breakpoints = new Set();
      const k = bpEl.dataset.bpPath;
      if (view.breakpoints.has(k)) view.breakpoints.delete(k);
      else view.breakpoints.add(k);
      updateBpVisual(view);
      // 立即持久化到 .<宏名>.macrotest.json（去抖），关掉程序也还在
      persistTestpoints(view);
      return;
    }

    const toggle = tel && tel.closest('.loop-toggle');
    if (toggle) {
      const lineData = lineDataFromLi(list, toggle.closest('li'));
      if (!lineData) return;
      const key = pathKey(lineData.path);
      if (view.expandedLoopPathKeys.has(key)) view.expandedLoopPathKeys.delete(key);
      else view.expandedLoopPathKeys.add(key);
      renderViewList(view);
      return;
    }

    const li = tel && tel.closest('li');
    if (!li || li.classList.contains('action-inline-editor')) return;
    const lineData = lineDataFromLi(list, li);
    if (!lineData) return;

    if (state.batchCommentMode && lineData.kind === 'action') {
      view.inlineEditingPathKey = null;
      view.inlineEditBuffer = null;
      const ok = toggleCommentForPath(view, lineData.path, { silent: false });
      if (ok) renderViewList(view);
      return;
    }

    // Ctrl+左键 = 多选切换（不影响行号测试点开关 / loop 折叠，那两个在上面已 return）
    if (e.ctrlKey && lineData.kind === 'action') {
      toggleSelection(view, lineData.path);
      const selected = getActionAtPath(view, lineData.path);
      if (selected) fillActionEditorByAction(selected);
      updateSelectionHighlight(view);
      return;
    }

    // 切到别的行时**就地**收起内联编辑器（不重建 DOM，避免打断双击 → 内联编辑/重命名失效）
    if (view.inlineEditingPathKey && view.inlineEditingPathKey !== pathKey(lineData.path)) {
      // 用「本次编辑自己的快照」写回，绝不能读此时可能已被别的宏覆盖的全局表单
      if (typeof state.finalizeActionEdit === 'function') state.finalizeActionEdit(view);
      else updateCurrentActionFromEditor({ silent: true, view });
      removeInlineEditorInPlace(view);
    }

    setSelectedLine(view, lineData.path, lineData.kind);
    clearSelection(view);   // 普通左键 = 单选，同时清掉多选
    const selected = getActionAtPath(view, lineData.path);
    if (selected) fillActionEditorByAction(selected);
    updateSelectionHighlight(view);
  });

  container.addEventListener('dblclick', (e) => {
    if (state.batchCommentMode) return;
    const tel = elFrom(e.target);
    if (!tel || tel.closest('.loop-toggle')) return;
    const view = viewOf(e.target);
    if (!view) return;
    const li = tel.closest('li');
    if (!li || li.classList.contains('action-inline-editor')) return;
    const lineData = lineDataFromLi(view.listEl, li);
    if (!lineData || lineData.kind !== 'action') return;
    if (typeof state.onFocusView === 'function') state.onFocusView(view);
    startInlineEdit(view, lineData.path, renderViewList);
  });

  container.addEventListener('dragstart', (e) => {
    const view = viewOf(e.target);
    if (!view) return;
    const tel = elFrom(e.target);
    const li = tel && tel.closest('li');
    const lineData = lineDataFromLi(view.listEl, li);
    if (!lineData) return;
    // Ctrl 起手 = 框选多选，**不走原生拖拽**（否则和框选矩形打架）
    if (e.ctrlKey) { e.preventDefault(); return; }
    state.draggedActionPath = [...lineData.path];
    state.draggedViewId = view.id;
    // 多选整组拖拽：起点行已在多选集里且选中数 > 1 → 记下整组，drop 时整组移动
    const sel = view.selectedActionPaths instanceof Set ? view.selectedActionPaths : new Set();
    if (sel.size > 1 && sel.has(pathKey(lineData.path))) {
      state.draggedActionPaths = selectedPaths(view).map((p) => [...p]);
    } else {
      state.draggedActionPaths = null;
    }
    e.dataTransfer.effectAllowed = 'move';
    e.dataTransfer.setData('text/action-path', JSON.stringify(lineData.path));
  });

  container.addEventListener('dragend', (e) => {
    const tel = elFrom(e.target);
    const li = tel && tel.closest('li');
    if (li) li.classList.remove('drag-over');
    container.querySelectorAll('li.drag-over').forEach((n) => n.classList.remove('drag-over'));
    document.querySelectorAll('.editor-pane.drop-target').forEach((p) => p.classList.remove('drop-target', 'import-drop'));
    state.draggedActionPaths = null;
  });

  container.addEventListener('dragover', (e) => {
    const view = viewOf(e.target);
    if (!view) return;

    // 两类拖拽都允许落在动作列表上：
    //   1) 动作行内部拖拽（state.draggedActionPath 是数组）
    //   2) 多选整组拖拽（state.draggedActionPaths 是数组）
    //   3) 从宏文件夹拖入（dataTransfer.types 里有 text/macro-path）
    // **必须先 preventDefault()**：只有 dragover 里 preventDefault 了，浏览器才允许 drop，
    // 否则 drop 事件根本不派发，光标一路显示 🚫。
    // 判定宏拖拽只看 types，**不能看 getData()**（dragover 阶段 protected mode，自定义类型常返回空串）。
    const isActionDrag = Array.isArray(state.draggedActionPath) || Array.isArray(state.draggedActionPaths);
    const isMacroDrag = hasMacroDropType(e);
    if (!isActionDrag && !isMacroDrag) return;
    e.preventDefault();                                  // ← 关键：先放行，再谈落点
    e.dataTransfer.dropEffect = isMacroDrag ? 'copy' : 'move';

    const tel = elFrom(e.target);
    if (tel && tel.closest('.loop-toggle')) return;

    // 跨窗格时高亮整个窗格，同时仍高亮鼠标所在动作行给出落点反馈
    if (isActionDrag && state.draggedViewId && state.draggedViewId !== view.id) {
      const paneEl = tel && tel.closest('.editor-pane');
      if (paneEl) paneEl.classList.add('drop-target');
    }
    if (isMacroDrag) {
      const paneEl = tel && tel.closest('.editor-pane');
      if (paneEl) paneEl.classList.add('drop-target', 'import-drop');
    }
    const li = tel && tel.closest('li');
    if (li && !li.classList.contains('action-inline-editor')) {
      container.querySelectorAll('li.drag-over').forEach((n) => { if (n !== li) n.classList.remove('drag-over'); });
      li.classList.add('drag-over');
    }
  });

  container.addEventListener('dragleave', (e) => {
    const tel = elFrom(e.target);
    const li = tel && tel.closest('li');
    if (li) li.classList.remove('drag-over');
    const paneEl = tel && tel.closest('.editor-pane');
    if (paneEl && !paneEl.contains(e.relatedTarget)) paneEl.classList.remove('drop-target', 'import-drop');
  });

  container.addEventListener('drop', (e) => {
    const view = viewOf(e.target);
    if (!view) return;
    // 只有我们认可的两类拖拽才接管事件（避免吞掉标签拖入新建小窗）
    const isActionDrag = Array.isArray(state.draggedActionPath);
    const isMacroDrag = hasMacroDropType(e);
    if (!isActionDrag && !isMacroDrag) return;
    // 注意：#editorPanes 上还挂着 pane/tab 拖放处理器，二者是**同一节点上的兄弟监听器**，
    // stopPropagation() 挡不住对方，必须用 **stopImmediatePropagation()** + 打标记，
    // 否则同一次 drop 会被处理两遍（表现为一次拖入插入两条 import）。
    if (e.__macroDropHandled) return;
    e.__macroDropHandled = true;
    e.preventDefault();
    e.stopImmediatePropagation();
    container.querySelectorAll('li.drag-over').forEach((n) => n.classList.remove('drag-over'));
    document.querySelectorAll('.editor-pane.drop-target').forEach((p) => p.classList.remove('drop-target', 'import-drop'));

    const tel = elFrom(e.target);
    const li = tel && tel.closest('li');
    const lineData = li ? lineDataFromLi(view.listEl, li) : null;
    const dropTarget = lineData ? getDropTargetFromLine(view, lineData) : { type: 'root', index: view.rows.length };

    // 从宏文件夹拖入 → 插入 import（仅 .json）
    if (isMacroDrag && !isActionDrag) {
      const macroPath = readMacroDropPath(e);
      if (!macroPath || !isMacroAttachable(macroPath)) {
        showToast('只支持 JSON 宏：其它格式不在可视化编辑器范围内');
        return;
      }
      insertActionAtTarget(view, ['import', macroPath], dropTarget);
      renderViewList(view);
      showToast(`已插入 import: ${macroPath}`);
      return;
    }

    if (!isActionDrag) return;

    // ── 多选整组拖拽（同窗 or 跨窗）──────────────────────────
    // 用户确认的语义：选中 1~N 个动作后，松开 Ctrl 直接拖到目标位置 = 整组移动（即剪切）。
    if (Array.isArray(state.draggedActionPaths) && state.draggedActionPaths.length) {
      const srcView = (typeof state.findView === 'function' && state.draggedViewId)
        ? state.findView(state.draggedViewId) : view;
      const paths = state.draggedActionPaths.map((p) => [...p]);
      state.draggedActionPath = null;
      state.draggedActionPaths = null;
      state.draggedViewId = null;
      if (srcView && moveActions(srcView, paths, view, dropTarget)) {
        renderViewList(srcView);
        renderViewList(view);
        showToast(srcView === view
          ? `已移动 ${paths.length} 个动作`
          : `已移动 ${paths.length} 个动作到另一个窗格`);
      }
      return;
    }

    // 跨窗格：按鼠标所在位置的落点插入（与同窗一致），而不是一律追加到末尾
    if (state.draggedViewId && state.draggedViewId !== view.id) {
      const srcView = typeof state.findView === 'function' ? state.findView(state.draggedViewId) : null;
      if (srcView) {
        const info = getActionAndContainerByPath(srcView, state.draggedActionPath);
        if (info) {
          const moved = cloneAction(info.action);
          const movedColor = marksMapOf(srcView).get(info.action) || null;
          const srcIsRoot = info.container === srcView.rows;
          info.container.splice(info.index, 1);

          const container2 = getContainerForTarget(view, dropTarget);
          if (Array.isArray(container2)) {
            const idx = Math.max(0, Math.min(dropTarget.index, container2.length));
            container2.splice(idx, 0, moved);
            if (dropTarget.type === 'loop') view.expandedLoopPathKeys.add(pathKey(dropTarget.loopPath));
            if (dropTarget.type === 'root') shiftBreakpointsForInsert(view, idx);
            if (movedColor) { marksMapOf(view).set(moved, movedColor); persistMarks(view); persistMarks(srcView); }
          } else {
            view.rows.push(moved);
            shiftBreakpointsForInsert(view, view.rows.length - 1);
          }
          // 源窗格的测试点跟着被搬走的动作一起"消失/左移"
          if (srcIsRoot) shiftBreakpointsForRemove(srcView, info.index);

          srcView.inlineEditingPathKey = null;
          srcView.inlineEditBuffer = null;
          state.draggedActionPath = null;
          state.draggedViewId = null;
          renderViewList(srcView);
          renderViewList(view);
          showToast('已移动到另一个窗格');
          return;
        }
      }
    }

    const moved = moveActionToTarget(view, state.draggedActionPath, dropTarget, showToast);
    if (moved) renderViewList(view);
    state.draggedActionPath = null;
    state.draggedViewId = null;
  });

  // ── Ctrl + 左键拖拽 = 框选矩形（多选）─────────────────────
  // 约束（用户确认）：
  //   · 只在**动作列表区域**内起手 → 空白区/标题栏不响应，天然"不允许空白区框选"；
  //   · 无修饰键的左键拖拽落在动作行上 = 单动作移动（上面 dragstart 的原有逻辑，未改）；
  //   · Ctrl 起手时 dragstart 已 preventDefault，原生拖拽不会启动，不会与框选打架。
  let marquee = null;
  let suppressNextClick = false;
  const MARQUEE_THRESHOLD = 4;

  const drawMarqueeBox = (m) => {
    if (!m.box) return;
    const paneRect = m.view.el.getBoundingClientRect();
    const left = Math.min(m.startX, m.curX) - paneRect.left;
    const top = Math.min(m.startY, m.curY) - paneRect.top;
    m.box.style.left = `${Math.max(0, left)}px`;
    m.box.style.top = `${Math.max(0, top)}px`;
    m.box.style.width = `${Math.abs(m.curX - m.startX)}px`;
    m.box.style.height = `${Math.abs(m.curY - m.startY)}px`;
  };

  const marqueeRect = (m) => ({
    left: Math.min(m.startX, m.curX),
    right: Math.max(m.startX, m.curX),
    top: Math.min(m.startY, m.curY),
    bottom: Math.max(m.startY, m.curY),
  });

  const rectsIntersect = (a, b) =>
    !(a.right < b.left || a.left > b.right || a.bottom < b.top || a.top > b.bottom);

  const collectMarqueeKeys = (m) => {
    const box = marqueeRect(m);
    const keys = [];
    m.view.listEl.querySelectorAll('li[data-line-kind="action"]').forEach((li) => {
      const r = li.getBoundingClientRect();
      if (r.width === 0 || r.height === 0) return;
      if (rectsIntersect(r, box)) keys.push(keyToPath(li.dataset.lineKey));
    });
    return keys;
  };

  // ⚠️ pointerdown 里**绝不能** setPointerCapture / preventDefault：
  //   一旦捕获，浏览器会把随后的 click 派发到**容器**而不是被点的行，
  //   结果就是"Ctrl+单击选不中动作"（这正是上一版的 bug）。
  //   这里只记录起点；真正开始框选（超过阈值）时才捕获 + 抑制文本选择，
  //   那时 click 本来就该被吞掉（suppressNextClick 已置位）。
  container.addEventListener('pointerdown', (e) => {
    if (!e.ctrlKey || e.button !== 0) return;
    const view = viewOf(e.target);
    if (!view) return;
    // 只允许在**动作列表**内起手（点行号/loop 折叠/标题栏都不算；空白区也不起手）
    const list = e.target instanceof Element ? e.target.closest('ul.action-list') : null;
    if (!list || list !== view.listEl) return;
    if (e.target instanceof Element && e.target.closest('.loop-toggle')) return;
    marquee = { view, pointerId: e.pointerId, startX: e.clientX, startY: e.clientY,
      curX: e.clientX, curY: e.clientY, active: false, box: null };
  });

  // move/up 挂在 window 上：框选中鼠标可能拖出小窗甚至窗口，不能依赖容器收到事件
  const onMarqueeMove = (e) => {
    if (!marquee) return;
    marquee.curX = e.clientX;
    marquee.curY = e.clientY;
    if (!marquee.active) {
      if (Math.abs(marquee.curX - marquee.startX) < MARQUEE_THRESHOLD
          && Math.abs(marquee.curY - marquee.startY) < MARQUEE_THRESHOLD) return;
      marquee.active = true;
      marquee.box = document.createElement('div');
      marquee.box.className = 'action-marquee';
      marquee.view.el.appendChild(marquee.box);
      marquee.view.el.classList.add('marqueeing');   // user-select:none，抑制拖选时的文本选择
      try { container.setPointerCapture(marquee.pointerId); } catch (err) { /* ignore */ }
      suppressNextClick = true;   // 框选之后补发的 click 必须吞掉
    }
    drawMarqueeBox(marquee);
  };

  const finishMarquee = (commit) => {
    if (!marquee) return;
    const m = marquee;
    marquee = null;
    if (m.box) m.box.remove();
    if (m.view && m.view.el) m.view.el.classList.remove('marqueeing');
    if (!commit || !m.active) return;
    const keys = collectMarqueeKeys(m);
    if (!keys.length) { showToast('框选范围内没有动作'); return; }
    // 框选是**追加**到现有选择（含普通单击选中的那一行），不是覆盖
    addToSelection(m.view, keys);
    const last = keys[keys.length - 1];
    const info = getActionAndContainerByPath(m.view, last);
    if (info) fillActionEditorByAction(info.action);
    updateSelectionHighlight(m.view);
    // ★ 焦点切到被框选的小窗：用户"当前选中的是哪个小窗"就该操作哪个小窗
    //   （否则框选完按 Ctrl+V 会粘到别的小窗里）
    if (typeof state.onFocusView === 'function') state.onFocusView(m.view);
    showToast(`已选中 ${m.view.selectedActionPaths.size} 个动作（Ctrl+C/X 或直接拖拽移动）`);
  };

  window.addEventListener('pointermove', onMarqueeMove);
  window.addEventListener('pointerup', () => { if (marquee) finishMarquee(true); });
  window.addEventListener('pointercancel', () => { if (marquee) finishMarquee(false); });
  window.addEventListener('blur', () => { if (marquee) finishMarquee(false); });

  // 框选结束后补发的 click 要忽略（否则会把刚框出来的多选又打成单选）
  container.addEventListener('click', (e) => {
    if (!suppressNextClick) return;
    suppressNextClick = false;
    e.stopPropagation();
    e.preventDefault();
  }, true);
}

export function refreshBatchCommentButton() {
  const btn = q('#btnBatchComment');
  if (Array.isArray(state.editorViews)) {
    state.editorViews.forEach((v) => {
      if (v.listEl) v.listEl.classList.toggle('batch-comment-mode', state.batchCommentMode);
    });
  }
  if (!btn) return;
  btn.textContent = `批量注释: ${state.batchCommentMode ? '开' : '关'}`;
  btn.classList.toggle('active', state.batchCommentMode);
}

// 兼容旧调用名
export const renderActionList = renderViewList;

// 把渲染器注册到总线：底层模块（selection.js 等）靠它请求"重渲染指定小窗"，
// 避免反向 import 造成循环依赖（见 render-bus.js 注释）。
setViewRenderer(renderViewList);
