// 改名（宏文件 / 宏文件夹）的唯一实现。
//
// 为什么单独成模块：改名有三个入口 —— ① 宏文件夹树里双击名称、② 上方标签双击、
// ③ 工具条「重命名」按钮。历史上只有 ① 走了引用扫描，②③ 直接调 rename_macro，
// 于是"引用变了却不提示"、"改名无法撤销"、"标签/树高亮不同步"三个问题各自出现。
// 现在三处都调本模块，行为不可能再漂移。

import { apiCall } from '../core/api.js';
import { showToast } from '../core/dom.js';
import { showChoiceDialog } from './dialogs.js';
import { refreshMacroTree, retargetOpenTabs, selectTreePaths } from './path-sync.js';
import { pushFileUndo } from './file-undo.js';

function baseName(p) {
  const parts = String(p || '').replace(/\\/g, '/').split('/').filter(Boolean);
  return parts.length ? parts[parts.length - 1] : '';
}

/** 用户输入 → 合法单段名（去掉路径分隔符；文件补 .json）。 */
export function normalizeNewName(rawName, kind) {
  let name = String(rawName || '').trim().replace(/\\/g, '/').replace(/\//g, '');
  if (!name) return '';
  if (kind === 'file' && !name.toLowerCase().endsWith('.json')) name += '.json';
  return name;
}

/**
 * 改名一个宏文件或宏文件夹（含引用扫描 + 一键修正 + 撤销入栈 + 界面跟随）。
 *
 * @param {object} p
 * @param {string} p.oldPath 旧路径（如 `宏/示例/子宏C.json` 或 `宏/示例`）
 * @param {string} p.newName 用户输入的新名称（文件可不带 .json）
 * @param {'file'|'folder'} [p.kind]
 * @returns {Promise<{ok:boolean, path?:string, cancelled?:boolean}>}
 */
export async function renameMacroPath({ oldPath, newName, kind = 'file' }) {
  const oldKey = String(oldPath || '').trim();
  const isFolder = kind === 'folder';
  if (!oldKey) return { ok: false };

  const finalName = normalizeNewName(newName, isFolder ? 'folder' : 'file');
  if (!finalName) { showToast('名称不能为空'); return { ok: false }; }
  // 名称没变 → 视为取消，不弹引用框、不压撤销栈
  if (finalName === baseName(oldKey)) return { ok: false, cancelled: true };

  // ① 先扫引用：有引用就必须让用户知情并选择
  let refs = [];
  try {
    const ret = await apiCall('scan_import_references', oldKey, isFolder ? 'folder' : 'file');
    refs = Array.isArray(ret.references) ? ret.references : [];
  } catch (err) {
    console.warn('扫描 import 引用失败，按无引用处理：', err);
  }

  let fixRefs = false;
  if (refs.length) {
    const total = refs.reduce((n, r) => n + (r.count || 0), 0);
    const choice = await showChoiceDialog({
      title: `改名会影响 ${refs.length} 个宏的 import 引用（共 ${total} 处）`,
      kind: 'warn',
      message:
        `「${oldKey}」正被下列宏引用。\n`
        + '若只改名不改引用，这些宏执行时会找不到子宏（引擎只在真正运行时才报错，很容易漏掉）。',
      items: refs.map((r) => ({ label: r.macro, detail: `${r.count} 处引用` })),
      buttons: [
        { id: 'fix', label: '改名并修正全部引用', cls: 'primary' },
        { id: 'only', label: '仅改名（引用会失效）', cls: 'danger' },
        { id: 'cancel', label: '取消' },
      ],
      defaultId: 'fix',
    });
    if (choice !== 'fix' && choice !== 'only') {
      showToast('已取消改名');
      return { ok: false, cancelled: true };
    }
    fixRefs = choice === 'fix';
  }

  // ② 执行改名
  let ret;
  try {
    ret = isFolder
      ? await apiCall('rename_folder', oldKey, finalName, fixRefs)
      : await apiCall('rename_macro', oldKey, finalName, fixRefs);
  } catch (err) {
    showToast(`改名失败: ${err.message}`);
    return { ok: false };
  }

  const newPath = ret.path;

  // ③ 界面跟随：已打开标签 / 选中宏 / 小窗标题 / 宏树选中，全部指向新路径
  retargetOpenTabs(oldKey, newPath, isFolder);
  await refreshMacroTree();
  selectTreePaths([newPath]);

  // ④ 进撤销栈：Ctrl+Z 改回原名（撤销时同样会问引用）
  pushFileUndo({ kind: 'rename', from: oldKey, to: newPath, isFolder });

  const fixed = Array.isArray(ret.fixed) ? ret.fixed : [];
  if (fixRefs && fixed.length) {
    showToast(`已改名，并修正 ${fixed.length} 个宏的引用（Ctrl+Z 可撤销）`);
  } else if (fixRefs) {
    showToast('已改名（未发现需要修正的引用，Ctrl+Z 可撤销）');
  } else if (refs.length) {
    showToast(`已改名 —— 注意：${refs.length} 个宏的引用仍是旧路径（Ctrl+Z 可撤销）`);
  } else {
    showToast(`已改名: ${newPath}（Ctrl+Z 可撤销）`);
  }
  return { ok: true, path: newPath };
}
