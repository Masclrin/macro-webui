// 宏文件操作的撤销栈（Ctrl+Z，焦点在宏文件夹时）。
//
// 撤销的是**已经落盘的文件操作**，不是剪贴板里的待粘贴项：
//   · copy   （复制粘贴）→ 撤销 = 删掉刚粘出来的副本；
//   · move   （剪切粘贴）→ 撤销 = 搬回原位置；
//   · rename （改名）    → 撤销 = 改回原名（树内双击 / 标签双击 / 工具条按钮共用）。
//
// ⚠️ 三种撤销都可能动 import 引用：执行后引用指向新路径，撤销回去就指向不存在的
//    路径 → 必须重新扫描并让用户选「修正 / 不修正 / 取消」（取消不消耗这一步）。

import { state } from '../core/state.js';
import { apiCall } from '../core/api.js';
import { showToast } from '../core/dom.js';
import { showChoiceDialog } from './dialogs.js';
import { refreshMacroTree, retargetOpenTabs, selectTreePaths } from './path-sync.js';

const FILE_UNDO_LIMIT = 30;
const fileUndoStack = [];

export function pushFileUndo(entry) {
  fileUndoStack.push(entry);
  if (fileUndoStack.length > FILE_UNDO_LIMIT) fileUndoStack.shift();
}

export function canUndoFileOperation() {
  return fileUndoStack.length > 0;
}

/** 栈顶那条（调试 / 测试用）。 */
export function peekFileUndo() {
  return fileUndoStack[fileUndoStack.length - 1] || null;
}

/** 清空文件撤销栈（例如树被外部刷新到无法对应的状态时）。 */
export function clearFileUndoStack() {
  fileUndoStack.length = 0;
}

function baseName(p) {
  const parts = String(p || '').replace(/\\/g, '/').split('/').filter(Boolean);
  return parts.length ? parts[parts.length - 1] : '';
}

function dirName(p) {
  const parts = String(p || '').replace(/\\/g, '/').split('/').filter(Boolean);
  parts.pop();
  return parts.join('/');
}

/** 扫描一组路径的 import 引用（失败按"无引用"处理，不阻断主流程）。 */
async function scanRefsOf(paths, kind) {
  const acc = [];
  for (const p of paths) {
    try {
      const ret = await apiCall('scan_import_references', p, kind);
      (ret.references || []).forEach((r) => acc.push(r));
    } catch (err) {
      console.warn('扫描 import 引用失败，按无引用处理：', err);
    }
  }
  return acc;
}

/** 统一的"撤销会动引用"确认框。返回 'fix' | 'only' | 'cancel'。 */
async function askRefsForUndo({ title, message, refs, fixLabel, onlyLabel, onlyCls }) {
  const total = refs.reduce((n, r) => n + (r.count || 0), 0);
  const choice = await showChoiceDialog({
    title: `${title}（${refs.length} 个宏 / 共 ${total} 处）`,
    kind: 'warn',
    message,
    items: refs.map((r) => ({ label: r.macro, detail: `${r.count} 处引用` })),
    buttons: [
      { id: 'fix', label: fixLabel, cls: 'primary' },
      { id: 'only', label: onlyLabel, cls: onlyCls || 'danger' },
      { id: 'cancel', label: '取消' },
    ],
    defaultId: 'fix',
  });
  return (choice === 'fix' || choice === 'only') ? choice : 'cancel';
}

/**
 * 撤销最近一次文件操作（复制粘贴 / 剪切粘贴 / 改名）。
 *
 * @returns {Promise<boolean>} 是否真的撤销了
 */
export async function undoFileOperation() {
  const entry = fileUndoStack.pop();
  if (!entry) {
    showToast('没有可撤销的文件操作（复制 / 剪切粘贴 / 改名之后才能撤销）');
    return false;
  }

  // ── 撤销「剪切粘贴」：搬回原位置 + 引用可能失效 ─────────────
  if (entry.kind === 'move') {
    const alive = entry.moves.filter((m) => (state.macros || []).some((x) => x.path === m.to));
    if (!alive.length) {
      showToast('撤销失败：被移动的宏已经不在原位置（可能又被改过）');
      return false;
    }

    const refs = await scanRefsOf(alive.map((m) => m.to), 'file');
    let fixRefs = false;
    if (refs.length) {
      const choice = await askRefsForUndo({
        title: '撤销剪切会影响',
        message:
          '把宏搬回原位置后，下列宏里的 import 仍指向刚才粘贴到的新位置，'
          + '若不同步改回，执行时会找不到子宏。',
        refs,
        fixLabel: '撤销并修正全部引用',
        onlyLabel: '仅撤销（引用会失效）',
      });
      if (choice === 'cancel') {
        fileUndoStack.push(entry);   // 取消 = 不消耗这一步
        showToast('已取消撤销');
        return false;
      }
      fixRefs = choice === 'fix';
    }

    let n = 0;
    const failed = [];
    for (const m of alive) {
      try {
        const ret = await apiCall('move_macro', m.to, dirName(m.from), fixRefs);
        retargetOpenTabs(m.to, ret.path, false);
        n += 1;
      } catch (err) {
        failed.push(`${m.to}: ${err.message}`);
      }
    }
    await refreshMacroTree();
    selectTreePaths(alive.map((m) => m.from));
    showToast(`已撤销剪切：${n} 个宏搬回原位置`
      + (fixRefs ? '，并已修正引用' : (refs.length ? '（引用未修正）' : ''))
      + (failed.length ? `，${failed.length} 个失败` : ''));
    if (failed.length) console.warn('撤销失败项：', failed);
    return n > 0;
  }

  // ── 撤销「复制粘贴」：删掉刚粘出来的副本 ───────────────────
  if (entry.kind === 'copy') {
    const alive = entry.created.filter((p) => (state.macros || []).some((x) => x.path === p));
    if (!alive.length) {
      showToast('撤销失败：粘出来的宏已经不在了（可能又被改过）');
      return false;
    }

    const refs = await scanRefsOf(alive, 'file');
    if (refs.length) {
      const total = refs.reduce((n, r) => n + (r.count || 0), 0);
      const choice = await showChoiceDialog({
        title: `撤销粘贴会删除 ${alive.length} 个宏，且它们正被 ${refs.length} 个宏引用（共 ${total} 处）`,
        kind: 'danger',
        message:
          '撤销 = 把刚粘贴出来的副本删掉。下列宏正在引用它们，删除后这些引用会失效。\n'
          + '（引用无法自动"改回"——原宏仍在原处，请手动把 import 改回原路径，或取消撤销。）',
        items: refs.map((r) => ({ label: r.macro, detail: `${r.count} 处引用` })),
        buttons: [
          { id: 'cancel', label: '取消撤销' },
          { id: 'ok', label: '仍要撤销（引用会失效）', cls: 'danger' },
        ],
        defaultId: 'cancel',
      });
      if (choice !== 'ok') {
        fileUndoStack.push(entry);
        showToast('已取消撤销');
        return false;
      }
    }

    let n = 0;
    const failed = [];
    for (const p of alive) {
      try {
        await apiCall('delete_macro', p);
        if (typeof state.closeTabByPath === 'function') state.closeTabByPath(p);
        n += 1;
      } catch (err) {
        failed.push(`${p}: ${err.message}`);
      }
    }
    await refreshMacroTree();
    selectTreePaths([]);
    showToast(`已撤销粘贴：删除 ${n} 个副本`
      + (refs.length ? '（相关引用未修正）' : '')
      + (failed.length ? `，${failed.length} 个失败` : ''));
    if (failed.length) console.warn('撤销失败项：', failed);
    return n > 0;
  }

  // ── 撤销「改名」：改回原文件名 / 原文件夹名 ────────────────
  if (entry.kind === 'rename') {
    const { from, to, isFolder } = entry;
    const inTree = isFolder
      ? !(state.macros || []).some((x) => x.path === to)
      : (state.macros || []).some((x) => x.path === to);
    if (!inTree) {
      showToast('撤销失败：该名称已经又被改过（找不到刚改出来的名字）');
      return false;
    }

    const refs = await scanRefsOf([to], isFolder ? 'folder' : 'file');
    let fixRefs = false;
    if (refs.length) {
      const choice = await askRefsForUndo({
        title: '撤销改名会影响',
        message:
          '把它改回原名后，下列宏里的 import 仍指向刚改出来的新名字，'
          + '若不同步改回，执行时会找不到子宏。',
        refs,
        fixLabel: '撤销并修正全部引用',
        onlyLabel: '仅撤销（引用会失效）',
      });
      if (choice === 'cancel') {
        fileUndoStack.push(entry);
        showToast('已取消撤销');
        return false;
      }
      fixRefs = choice === 'fix';
    }

    const oldName = baseName(from);
    try {
      const ret = isFolder
        ? await apiCall('rename_folder', to, oldName, fixRefs)
        : await apiCall('rename_macro', to, oldName, fixRefs);
      retargetOpenTabs(to, ret.path, isFolder);
      await refreshMacroTree();
      selectTreePaths([ret.path]);
      const fixed = Array.isArray(ret.fixed) ? ret.fixed : [];
      showToast(`已撤销改名：${baseName(ret.path)}`
        + (fixRefs ? (fixed.length ? `，并修正 ${fixed.length} 个宏的引用` : '（未发现需要修正的引用）')
          : (refs.length ? '（引用未修正）' : '')));
      return true;
    } catch (err) {
      showToast(`撤销改名失败: ${err.message}`);
      return false;
    }
  }

  return false;
}
