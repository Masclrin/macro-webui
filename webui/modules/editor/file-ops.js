// 宏文件夹（文件树）的操作：改名 / 新建文件夹 / 复制 / 剪切 / 粘贴 / 删除。
//
// 设计要点
// ─────────
// · 改名**只有一份实现**（`rename-ops.js`）：树内双击 / 标签双击 / 工具条按钮都走它，
//   引用扫描、一键修正、撤销入栈、标签与树的高亮跟随才不会各写一套而漂移。
// · 粘贴语义按用户直觉：粘到"当前选中的宏所在文件夹"或"选中的文件夹"里；
//   目标已有同名宏时自动变成「副本」，不覆盖。
// · 剪切粘贴走 move_macro 并同样修正引用，避免"挪了位置引用就断"。
// · 改名/移动后，已打开的标签要跟着换路径（否则保存会写回旧路径）——见 `path-sync.js`。
// · 撤销栈在 `file-undo.js`（copy / move / rename 三种），此处只负责"压栈"。

import { state } from '../core/state.js';
import { apiCall } from '../core/api.js';
import { showToast } from '../core/dom.js';
import { beginTreeRename, expandTreeFolder, getTreeSelection, setTreeSelection } from '../macro-tree.js';
import { renameMacroPath } from './rename-ops.js';
import {
  EDITOR_TREE_VIEW_ID as TREE_VIEW_ID,
  refreshMacroTree,
  retargetOpenTabs,
  selectTreePaths,
} from './path-sync.js';
import { pushFileUndo } from './file-undo.js';
import { showChoiceDialog } from './dialogs.js';

// 兼容旧的导入路径（index.js / 测试按 file-ops 取撤销接口）
export { undoFileOperation, canUndoFileOperation, clearFileUndoStack, peekFileUndo } from './file-undo.js';
export { TREE_VIEW_ID };

function baseName(p) {
  const parts = String(p || '').replace(/\\/g, '/').split('/').filter(Boolean);
  return parts.length ? parts[parts.length - 1] : '';
}

function dirName(p) {
  const parts = String(p || '').replace(/\\/g, '/').split('/').filter(Boolean);
  parts.pop();
  return parts.join('/');
}

/** 选中集里的路径（按树里的顺序无关，够用即可）。 */
export function selectedTreePaths() {
  const sel = getTreeSelection(TREE_VIEW_ID);
  return Array.from(sel.paths);
}

function anchorPath() {
  const sel = getTreeSelection(TREE_VIEW_ID);
  if (sel.anchor && sel.paths.has(sel.anchor)) return sel.anchor;
  const arr = Array.from(sel.paths);
  return arr.length ? arr[0] : null;
}

/** 选中项里"是宏文件"的那些（文件夹选中项不参与复制/剪切）。 */
function selectedFilePaths() {
  const files = new Set((state.macros || []).map((m) => m.path));
  return selectedTreePaths().filter((p) => files.has(p));
}

function isFolderPath(p) {
  const files = new Set((state.macros || []).map((m) => m.path));
  return !files.has(p);
}

/** 粘贴目标文件夹：选中文件夹 → 它自己；选中宏 → 它所在文件夹；都没选 → null。 */
export function pasteTargetFolder() {
  const anchor = anchorPath();
  if (!anchor) return null;
  return isFolderPath(anchor) ? anchor : dirName(anchor);
}

// ── 改名（树内双击）──────────────────────────────────────────
/**
 * @param {{kind:'file'|'folder', path:string, name:string}} row
 * @param {string} newName 用户输入的新名称（文件会自动补 .json）
 */
export async function renameTreeRow(row, newName) {
  const ret = await renameMacroPath({ oldPath: row.path, newName, kind: row.kind });
  return ret.ok === true;
}

// ── 新建文件夹 ──────────────────────────────────────────────
export async function createFolderInSelection() {
  const target = pasteTargetFolder() || '宏';
  let name = '新建文件夹';
  let ret;
  try {
    ret = await apiCall('create_folder', target, name);
  } catch (err) {
    // 同名已存在 → 退一步用带序号的名称
    try {
      name = `新建文件夹_${Date.now() % 100000}`;
      ret = await apiCall('create_folder', target, name);
    } catch (err2) {
      showToast(`新建文件夹失败: ${err2.message}`);
      return false;
    }
  }
  expandTreeFolder(TREE_VIEW_ID, ret.path);
  await refreshMacroTree();
  selectTreePaths([ret.path]);
  // 建完立刻进入改名态（文件管理器的常规做法）
  setTimeout(() => { beginTreeRename(TREE_VIEW_ID, ret.path); }, 60);
  showToast(`已在 ${target} 下新建文件夹`);
  return true;
}

// ── 复制 / 剪切 / 粘贴（作用于宏文件）───────────────────────
export function copySelectedFiles() {
  const paths = selectedFilePaths();
  if (!paths.length) { showToast('请先在宏文件夹里选中一个宏（Ctrl+单击可多选）'); return false; }
  state.fileClipboard = { paths, cut: false };
  showToast(`已复制 ${paths.length} 个宏文件`);
  return true;
}

export function cutSelectedFiles() {
  const paths = selectedFilePaths();
  if (!paths.length) { showToast('请先在宏文件夹里选中一个宏（Ctrl+单击可多选）'); return false; }
  state.fileClipboard = { paths, cut: true };
  showToast(`已剪切 ${paths.length} 个宏文件（粘贴后原文件会被移走）`);
  return true;
}

export async function pasteFiles() {
  const clip = state.fileClipboard;
  if (!clip || !Array.isArray(clip.paths) || !clip.paths.length) {
    showToast('文件剪贴板为空（先用 Ctrl+C 复制或 Ctrl+X 剪切）');
    return false;
  }
  const folder = pasteTargetFolder();
  if (!folder) { showToast('请先选中一个宏或文件夹作为粘贴位置'); return false; }

  const done = [];
  const failed = [];
  const moves = [];      // 剪切粘贴：{ from, to }，撤销时原路搬回
  const created = [];    // 复制粘贴：新建出来的路径，撤销时删掉
  for (const src of clip.paths) {
    try {
      if (clip.cut) {
        if (dirName(src) === folder) { done.push({ path: src, skipped: true }); continue; }
        const ret = await apiCall('move_macro', src, folder, true);
        retargetOpenTabs(src, ret.path, false);
        done.push({ path: ret.path });
        moves.push({ from: src, to: ret.path });
      } else {
        // 显式传原文件名 → 目标无同名则保持原名；同名则后端自动加「副本」
        const ret = await apiCall('copy_macro', src, folder, baseName(src));
        done.push({ path: ret.path, adjusted: ret.adjusted });
        created.push(ret.path);
      }
    } catch (err) {
      failed.push(`${src}: ${err.message}`);
    }
  }

  await refreshMacroTree();
  const newPaths = done.filter((d) => !d.skipped).map((d) => d.path);
  if (newPaths.length) selectTreePaths(newPaths);

  // 压入文件撤销栈（只有真的动了磁盘才压）
  if (moves.length) pushFileUndo({ kind: 'move', moves });
  if (created.length) pushFileUndo({ kind: 'copy', created });

  if (clip.cut) {
    state.fileClipboard = null;   // 剪切只生效一次
    showToast(`已移动 ${newPaths.length} 个宏到 ${folder}${failed.length ? `，${failed.length} 个失败` : ''}`);
  } else {
    const adjusted = done.filter((d) => d.adjusted).length;
    showToast(`已粘贴 ${newPaths.length} 个宏到 ${folder}`
      + (adjusted ? `（${adjusted} 个因同名变为「副本」）` : '')
      + (failed.length ? `，${failed.length} 个失败` : ''));
  }
  if (failed.length) console.warn('粘贴失败项：', failed);
  return newPaths.length > 0;
}

/** 全选树里所有宏文件（Ctrl+A，焦点在文件树时）。 */
export function selectAllFiles() {
  const paths = (state.macros || []).map((m) => m.path);
  if (!paths.length) { showToast('宏文件夹里没有可选的宏'); return false; }
  setTreeSelection(TREE_VIEW_ID, paths, paths[0]);
  if (typeof state.renderEditorMacroBrowser === 'function') state.renderEditorMacroBrowser();
  showToast(`已选中 ${paths.length} 个宏文件`);
  return true;
}

/** 删除选中的宏文件（带二次确认）。 */
export async function deleteSelectedFiles() {
  const paths = selectedFilePaths();
  if (!paths.length) { showToast('请先在宏文件夹里选中一个宏'); return false; }
  const choice = await showChoiceDialog({
    title: `确认删除 ${paths.length} 个宏文件？`,
    kind: 'danger',
    message: '删除后无法恢复（伴生的测试点 / 行标记文件会一并删除）。',
    items: paths.map((p) => ({ label: p })),
    buttons: [
      { id: 'cancel', label: '取消' },
      { id: 'ok', label: '确认删除', cls: 'danger' },
    ],
    defaultId: 'cancel',
  });
  if (choice !== 'ok') return false;

  let n = 0;
  for (const p of paths) {
    try {
      await apiCall('delete_macro', p);
      if (typeof state.closeTabByPath === 'function') state.closeTabByPath(p);
      n += 1;
    } catch (err) {
      showToast(`删除 ${p} 失败: ${err.message}`);
    }
  }
  await refreshMacroTree();
  selectTreePaths([]);
  showToast(`已删除 ${n} 个宏文件`);
  return n > 0;
}
