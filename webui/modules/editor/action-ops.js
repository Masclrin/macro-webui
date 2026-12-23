import { parseNumber, pathKey, isLoopAction, isContainerAction, cloneAction } from './action-model.js';
import { pushUndoForView } from './undo.js';

export { parseNumber, pathKey, keyToPath, isLoopAction, isContainerAction, cloneAction } from './action-model.js';

// 所有操作都以「编辑器视图 view」为作用域。
// view 形状（由 editor/index.js 创建）：
//   { id, el, listEl, tabId, rows[], selectedActionPath, selectedLineKind,
//     expandedLoopPathKeys:Set, inlineEditingPathKey, scrollTop }
// 这样同一份代码可同时服务最多 3 个并排小窗口，互不干扰。
//
// ⚠️ 命名遗留：expandedLoopPathKeys / target.type==='loop' 现在表示
//   **任意容器动作**（loop 与 pack 同形），不是只管 loop。

function rowsOf(view) {
  return view && Array.isArray(view.rows) ? view.rows : [];
}

export function getActionAndContainerByPath(view, path) {
  if (!Array.isArray(path) || !path.length) return null;
  let container = rowsOf(view);

  for (let depth = 0; depth < path.length; depth += 1) {
    const index = path[depth];
    if (!Array.isArray(container) || index < 0 || index >= container.length) return null;
    if (depth === path.length - 1) {
      return { container, index, action: container[index] };
    }

    const action = container[index];
    if (!isContainerAction(action)) return null;
    container = action[2];
  }

  return null;
}

export function getActionAtPath(view, path) {
  const found = getActionAndContainerByPath(view, path);
  return found ? found.action : null;
}

export function getParentInsertTarget(view, path, offset = 0) {
  if (!Array.isArray(path) || !path.length) {
    return { type: 'root', index: rowsOf(view).length };
  }

  const parentPath = path.slice(0, -1);
  const index = path[path.length - 1] + offset;
  if (!parentPath.length) {
    return { type: 'root', index };
  }

  return { type: 'loop', loopPath: parentPath, index };
}

export function getContainerForTarget(view, target) {
  if (!target) return null;
  if (target.type === 'root') return rowsOf(view);
  if (target.type === 'loop') {
    // 'loop' 目标 = 任意容器动作（loop / pack），路径存在 target.loopPath
    const containerAction = getActionAtPath(view, target.loopPath);
    if (!isContainerAction(containerAction)) return null;
    return containerAction[2];
  }
  return null;
}

export function isPathPrefix(prefix, full) {
  if (!Array.isArray(prefix) || !Array.isArray(full) || prefix.length > full.length) return false;
  return prefix.every((part, idx) => part === full[idx]);
}

export function clearExpandedLoopKeysByPrefix(view, path) {
  const prefix = pathKey(path);
  if (!prefix || !view || !view.expandedLoopPathKeys) return;
  Array.from(view.expandedLoopPathKeys).forEach((key) => {
    if (key === prefix || key.startsWith(`${prefix}.`)) {
      view.expandedLoopPathKeys.delete(key);
    }
  });
}

export function setSelectedLine(view, path, kind = 'action') {
  if (!view) return;
  view.selectedActionPath = Array.isArray(path) ? [...path] : null;
  view.selectedLineKind = kind;
}

export function insertActionAtTarget(view, action, target) {
  const container = getContainerForTarget(view, target);
  if (!Array.isArray(container)) {
    throw new Error('插入目标无效');
  }

  const insertIndex = Math.max(0, Math.min(parseNumber(target.index, container.length), container.length));
  container.splice(insertIndex, 0, cloneAction(action));

  if (target.type === 'root') {
    shiftBreakpointsForInsert(view, insertIndex); // 测试点跟着动作走
    setSelectedLine(view, [insertIndex], 'action');
  } else {
    setSelectedLine(view, [...target.loopPath, insertIndex], 'action');
    view.expandedLoopPathKeys.add(pathKey(target.loopPath));
  }
  // 撤销栈：多步调用方（如批量粘贴）可用 beginUndoGroup 合成一步
  pushUndoForView(view);
}

export function moveActionToTarget(view, sourcePath, target, showToast) {
  const source = getActionAndContainerByPath(view, sourcePath);
  if (!source) return false;

  if (target.type === 'loop' && isPathPrefix(sourcePath, target.loopPath)) {
    showToast('不能把动作拖进它自己的内部');
    return false;
  }

  const targetContainer = getContainerForTarget(view, target);
  if (!Array.isArray(targetContainer)) return false;

  let targetIndex = Math.max(0, Math.min(parseNumber(target.index, targetContainer.length), targetContainer.length));
  const movingAction = source.action;

  if (source.container === targetContainer && source.index < targetIndex) {
    targetIndex -= 1;
  }
  if (source.container === targetContainer && source.index === targetIndex) {
    return false;
  }

  const sourceIsRoot = source.container === rowsOf(view);
  const targetIsRoot = target.type === 'root';

  source.container.splice(source.index, 1);
  targetContainer.splice(targetIndex, 0, movingAction);

  // 测试点跟着动作走（只在顶层行之间移动时）
  if (sourceIsRoot && targetIsRoot) {
    shiftBreakpointsForMove(view, source.index, targetIndex);
  } else if (sourceIsRoot) {
    shiftBreakpointsForRemove(view, source.index);
  } else if (targetIsRoot) {
    shiftBreakpointsForInsert(view, targetIndex);
  }

  if (target.type === 'root') {
    setSelectedLine(view, [targetIndex], 'action');
  } else {
    setSelectedLine(view, [...target.loopPath, targetIndex], 'action');
    view.expandedLoopPathKeys.add(pathKey(target.loopPath));
  }
  pushUndoForView(view);
  return true;
}

export function resolveInsertTargetAfterSelection(view) {
  if (!Array.isArray(view?.selectedActionPath) || !view.selectedActionPath.length) {
    return { type: 'root', index: rowsOf(view).length };
  }
  return getParentInsertTarget(view, view.selectedActionPath, 1);
}

// ── 测试点（顶层行）平移 ───────────────────────────────────────
//
// 测试点在编辑器里存的是**顶层行下标**（pathKey 字符串，如 "5"）。
// 插入 / 删除 / 移动动作时行号会整体挪位；若不同步平移，测试点就会
// 漂到别的动作上 —— 这正是"可视化编辑时行数实时变化 → 测试点跟着跑"的根因。
//
// 下面几个 helper 就是各种 mutation 下的行号平移规则（**只动顶层键**；
// loop 内部的 pathKey 不动，因为测试点只存在于顶层）。
// 视觉层不需要任何改动：行号本身会随行移动，仍是"高亮行数"。

function topBpNumbers(view) {
  const out = [];
  ((view && view.breakpoints) || new Set()).forEach((k) => {
    const s = String(k);
    if (s.indexOf('.') >= 0) return;
    const n = parseInt(s, 10);
    if (Number.isInteger(n) && n >= 0) out.push(n);
  });
  return out.sort((a, b) => a - b);
}

function setTopBpNumbers(view, nums) {
  if (!view) return;
  const keep = new Set();
  (view.breakpoints || new Set()).forEach((k) => {
    const s = String(k);
    if (s.indexOf('.') >= 0) keep.add(s); // 防御：非顶层键原样保留
  });
  nums.forEach((n) => { if (n >= 0) keep.add(String(n)); });
  view.breakpoints = keep;
}

/** 在顶层下标 index 处插入 1 行 → 该位置及之后的测试点整体 +1。 */
export function shiftBreakpointsForInsert(view, index) {
  setTopBpNumbers(view, topBpNumbers(view).map((n) => (n >= index ? n + 1 : n)));
}

/** 删除顶层下标 index 那一行 → 其后的测试点整体 -1；若测试点就在该行则一并移除。 */
export function shiftBreakpointsForRemove(view, index) {
  setTopBpNumbers(view, topBpNumbers(view)
    .filter((n) => n !== index)
    .map((n) => (n > index ? n - 1 : n)));
}

/** 用 newCount 行替换顶层下标 index 那 1 行（如"展开 import"）→ 其后的测试点平移。 */
export function shiftBreakpointsForReplace(view, index, newCount) {
  const delta = Math.max(0, newCount) - 1;
  if (delta === 0) return;
  setTopBpNumbers(view, topBpNumbers(view).map((n) => (n > index ? n + delta : n)));
}

/** 顶层行由 from 移到 to → 测试点按同一置换跟随。 */
export function shiftBreakpointsForMove(view, from, to) {
  if (from === to) return;
  setTopBpNumbers(view, topBpNumbers(view).map((n) => {
    if (n === from) return to;
    if (from < to) return (n > from && n <= to) ? n - 1 : n;
    return (n >= to && n < from) ? n + 1 : n;
  }));
}
