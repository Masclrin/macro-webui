import { showToast } from '../core/dom.js';
import { RECOVERABLE_NOTE_PREFIX } from '../core/constants.js';
import { getRecoverableActionFromNoteText, makeRecoverableNoteFromAction, isContainerAction } from './action-model.js';
import { getActionAndContainerByPath, setSelectedLine, clearExpandedLoopKeysByPrefix } from './action-ops.js';
import { pushUndoForView } from './undo.js';
import { inheritMark, persistMarks } from './marks.js';
import { fillActionEditorByAction } from './action-form.js';

export { getRecoverableActionFromNoteText, makeRecoverableNoteFromAction } from './action-model.js';

/**
 * 切换某个动作的注释状态（note ⇄ 原动作）。
 *
 * ⚠️ 这里**不再设置 `view.inlineEditingPathKey`**（2026-10-19 修）：
 * `c` 键的产品语义是"快速行内开关"——按一下就走，不应把行展开成编辑面板。
 * 之前这里把 inlineEditingPathKey 设成当前行，`renderViewList` 看到就
 * 顺手把内联编辑行插了进去，表现成"按 c 注释后自动进入双击编辑态、弹出编辑面板"，
 * 与"快捷"的设计意图相反。现在只切换内容 + 选中 + 可撤销，
 * 内联编辑一律收起（若用户本来在编辑这一行，注释后也自然退出编辑）。
 */
export function toggleCommentForPath(view, path, options = {}) {
  const silent = Boolean(options.silent);
  const info = getActionAndContainerByPath(view, path);
  if (!info) {
    if (!silent) showToast('动作已失效，请重新选择');
    return false;
  }

  const current = info.action;
  const cmd = String((Array.isArray(current) && current[0]) ?? '').trim().toLowerCase();

  if (cmd === 'note') {
    const restored = getRecoverableActionFromNoteText(current[1], RECOVERABLE_NOTE_PREFIX);
    if (!restored) {
      if (!silent) showToast('该注释不包含可恢复动作');
      return false;
    }
    info.container[info.index] = restored;
    // 整行对象被换掉 → 高亮标记要过继给新对象（否则"恢复注释"就丢色）
    if (inheritMark(view, current, restored)) persistMarks(view);
    setSelectedLine(view, path, 'action');
    fillActionEditorByAction(restored);
    view.inlineEditingPathKey = null;
    view.inlineEditBuffer = null;
    pushUndoForView(view);   // 恢复动作同样可撤销
    if (!silent) showToast('已恢复动作');
    return true;
  }

  const fromContainer = isContainerAction(current);
  const note = makeRecoverableNoteFromAction(current, RECOVERABLE_NOTE_PREFIX);
  info.container[info.index] = note;
  // 注释同样是"换成新对象"（note 行）→ 颜色跟过去，来回切换都不掉
  if (inheritMark(view, current, note)) persistMarks(view);
  if (fromContainer) {
    clearExpandedLoopKeysByPrefix(view, path);
  }
  setSelectedLine(view, path, 'action');
  fillActionEditorByAction(info.container[info.index]);
  view.inlineEditingPathKey = null;
  view.inlineEditBuffer = null;
  pushUndoForView(view);   // 注释/恢复也是一步可撤销操作
  if (!silent) showToast('已注释当前动作');
  return true;
}
