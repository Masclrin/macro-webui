// 文件路径变更后的"界面跟随"（改名 / 移动 / 撤销 都要用）。
//
// 独立成模块的原因：改名（rename-ops）与粘贴/撤销（file-ops / file-undo）都需要
// "把已打开的标签、选中宏、小窗标题、路径输入框都换成新路径"，否则保存会写回旧路径。
// 放在任一方里都会让另一方循环 import。

import { state } from '../core/state.js';
import { setTreeSelection } from '../macro-tree.js';

export const EDITOR_TREE_VIEW_ID = 'editor';

/** 让某组路径成为宏文件夹树的选中项并重画（选中与高亮必须同一处，见 §高亮不同步）。 */
export function selectTreePaths(paths) {
  const list = Array.isArray(paths) ? paths.filter(Boolean) : [];
  setTreeSelection(EDITOR_TREE_VIEW_ID, list, list.length ? list[list.length - 1] : null);
  if (typeof state.renderEditorMacroBrowser === 'function') state.renderEditorMacroBrowser();
}

/** 重新拉取宏树（走 macro-bind 的 refreshMacros）。 */
export async function refreshMacroTree() {
  const { refreshMacros } = await import('../macro-bind.js');
  await refreshMacros();
}

/**
 * 路径变更后同步已打开的标签 / 选中宏 / 小窗标题。
 *
 * @param {string} oldPath 旧路径
 * @param {string} newPath 新路径
 * @param {boolean} isFolder true = 文件夹（其下所有标签路径要整段替换）
 * @returns {number} 受影响的标签数
 */
export function retargetOpenTabs(oldPath, newPath, isFolder) {
  let changed = 0;
  (state.editorTabs || []).forEach((tab) => {
    if (!tab || !tab.path) return;
    if (isFolder) {
      if (tab.path === oldPath || tab.path.startsWith(`${oldPath}/`)) {
        tab.path = newPath + tab.path.slice(oldPath.length);
        changed += 1;
      }
    } else if (tab.path === oldPath) {
      tab.path = newPath;
      changed += 1;
    }
  });
  if (state.selectedMacro) {
    if (isFolder) {
      if (state.selectedMacro === oldPath || state.selectedMacro.startsWith(`${oldPath}/`)) {
        state.selectedMacro = newPath + state.selectedMacro.slice(oldPath.length);
      }
    } else if (state.selectedMacro === oldPath) {
      state.selectedMacro = newPath;
    }
  }
  if (changed && typeof state.onMacroPathChanged === 'function') state.onMacroPathChanged();
  return changed;
}
