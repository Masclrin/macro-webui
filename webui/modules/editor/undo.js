// 编辑器撤销/重做 —— 按「标签」为单位的快照栈。
//
// 设计（照搬同仓库图编辑器 `webui/modules/auto/ui/ui-utils.js::undoManager` 的思路）：
//   · 快照内容 = JSON.stringify({ rows, breakpoints })
//     （rows 是内容真相源；breakpoints 是测试点，增删行会整体挪位，必须一起快照，
//       否则撤销后测试点会漂到别的动作上）
//   · 栈上限 50，超出丢最旧的
//   · **压栈时机 = 改动之后**（与 auto 编辑器一致），配合"与栈顶相同则跳过"的去重，
//     保证 `undoStack[undoIdx]` 永远等于当前状态
//
// 为什么不做"细粒度反向操作"：编辑器里的改动有十几种入口（插入/删除/修改/注释/
// 粘贴/剪切/移动/录制落盘/展开 import…），每种都写逆向操作既容易漏又难维护；
// 快照式一份代码全覆盖，代价只是内存（一个宏的 JSON 通常几 KB ~ 几百 KB）。
//
// 多步操作（如一次粘贴 N 行、整段录制）用 pauseUndo/resumeUndo 合成**一步**撤销。

import { state } from '../core/state.js';
import { collectMarksOfTab, restoreMarksForTab } from './marks.js';

const MAX_UNDO = 50;

let paused = 0;

/** 找到某个小窗对应的标签（undo 的作用域是标签，不是小窗）。 */
function tabOfView(view) {
  if (!view || view.tabId == null) return null;
  return state.editorTabs.find((t) => t.id === view.tabId) || null;
}

/**
 * 快照内容 = { rows, bps, marks }。
 *
 * ⚠️ marks 必须进快照（2026-10-19）：行标记是挂在**动作对象**上的 WeakMap，
 * 而撤销是"把 rows 从 JSON 反序列化回来"—— 对象全换新，WeakMap 的键全失效，
 * 结果就是"按一次 Ctrl+Z，全表高亮消失"。所以快照里额外存一份
 * `[[pathKey, color], ...]`，恢复时按路径重新挂到新对象上（快照与 rows 同源，
 * 路径必然对得上，比指纹匹配还准）。
 */
function serialize(tab) {
  let rows = '';
  let bps = '[]';
  let marks = '[]';
  try { rows = JSON.stringify(Array.isArray(tab.rows) ? tab.rows : []); } catch (e) { rows = '[]'; }
  try { bps = JSON.stringify(Array.from(tab.breakpoints || [])); } catch (e) { bps = '[]'; }
  try { marks = JSON.stringify(collectMarksOfTab(tab)); } catch (e) { marks = '[]'; }
  return JSON.stringify({ rows, bps, marks });
}

function ensure(tab) {
  if (!tab) return null;
  if (!Array.isArray(tab.undoStack)) {
    tab.undoStack = [];
    tab.undoIdx = -1;
  }
  return tab;
}

/** 打开/新建标签后调用：清空旧栈并压入初始状态。 */
export function resetUndo(tab) {
  const t = ensure(tab);
  if (!t) return;
  t.undoStack = [];
  t.undoIdx = -1;
  pushUndo(t);
}

/** 把「当前状态」压栈（去重：与栈顶一致则跳过）。 */
export function pushUndo(tab) {
  const t = ensure(tab);
  if (!t || paused > 0) return;
  const snap = serialize(t);
  if (t.undoIdx >= 0 && t.undoStack[t.undoIdx] === snap) return;
  t.undoStack = t.undoStack.slice(0, t.undoIdx + 1);
  t.undoStack.push(snap);
  if (t.undoStack.length > MAX_UNDO) t.undoStack.shift();
  t.undoIdx = t.undoStack.length - 1;
}

/** 便捷版：传入小窗，自动找标签。 */
export function pushUndoForView(view) {
  pushUndo(tabOfView(view));
}

/** 多步操作合并成一步撤销：begin → 若干改动 → end + pushUndo。 */
export function beginUndoGroup() { paused += 1; }
export function endUndoGroup() { if (paused > 0) paused -= 1; }
export function isUndoPaused() { return paused > 0; }

export function canUndo(tab) { return !!tab && tab.undoIdx > 0; }
export function canRedo(tab) {
  return !!tab && Array.isArray(tab.undoStack) && tab.undoIdx >= 0
    && tab.undoIdx < tab.undoStack.length - 1;
}

function jump(tab, dir) {
  const t = ensure(tab);
  if (!t) return false;
  const next = t.undoIdx + dir;
  if (next < 0 || next >= t.undoStack.length) return false;
  let snap = null;
  try { snap = JSON.parse(t.undoStack[next]); } catch (e) { return false; }
  let rows = [];
  let bps = [];
  let marks = [];
  try { rows = JSON.parse(snap.rows || '[]'); } catch (e) { return false; }
  try { bps = JSON.parse(snap.bps || '[]'); } catch (e) { bps = []; }
  try { marks = JSON.parse(snap.marks || '[]'); } catch (e) { marks = []; }
  t.undoIdx = next;
  // ⚠️ 原地改数组而不是整体替换：view.rows / state.editorRows 都持有同一个引用，
  // 替换数组会让小窗继续指向旧数据（表现为"撤销了但界面没变"）。
  t.rows.length = 0;
  rows.forEach((r) => t.rows.push(r));
  t.breakpoints = new Set(bps);
  // rows 已是新对象 → 按快照里的路径把行标记重新挂上
  restoreMarksForTab(t, marks);
  return true;
}

export function undoTab(tab) { return jump(tab, -1); }
export function redoTab(tab) { return jump(tab, +1); }
