// 宏文件夹树（多视图共用：宏绑定页 / 宏编辑页 / 录制页）。
//
// 交互（2026-12-11 重做）：
//   · 单击文件      → 选中 + 触发 onSelect（编辑页 = 打开为标签）
//   · Ctrl+单击     → 追加/取消多选（**不**打开）
//   · 单击文件夹    → 选中 + 展开/收起
//   · 双击名称      → 名称位置就地变成输入框，回车提交 / Esc 取消
//   · 文件行可拖拽  → 拖到动作小窗插入 import（原有能力，保留）
//
// 选择集由本模块按 viewId 保管（getTreeSelection / setTreeSelection），
// 页面级快捷键（Ctrl+C/X/V 作用于文件）直接读它即可，不必再各自维护一份。

const expandedByView = new Map();
const selectionByView = new Map();
const lastOptsByView = new Map();
const lastSigByView = new Map();

function ensureExpandedSet(viewId) {
  if (!expandedByView.has(viewId)) expandedByView.set(viewId, new Set());
  return expandedByView.get(viewId);
}

function ensureSelection(viewId) {
  if (!selectionByView.has(viewId)) selectionByView.set(viewId, { paths: new Set(), anchor: null });
  return selectionByView.get(viewId);
}

/** 当前视图选中的路径集合（文件与文件夹都可被选中）。 */
export function getTreeSelection(viewId) {
  return ensureSelection(viewId);
}

/** 覆盖式设置选择集。 */
export function setTreeSelection(viewId, paths, anchor = null) {
  const sel = ensureSelection(viewId);
  sel.paths = new Set(Array.isArray(paths) ? paths : []);
  sel.anchor = anchor !== null ? anchor : (sel.paths.size ? Array.from(sel.paths)[sel.paths.size - 1] : null);
  return sel;
}

export function clearTreeSelection(viewId) {
  return setTreeSelection(viewId, []);
}

function normalizeTree(tree) {
  if (!tree || typeof tree !== 'object') {
    return { name: '宏', path: '宏', folders: [], files: [] };
  }
  return {
    name: String(tree.name || '宏'),
    path: String(tree.path || '宏'),
    folders: Array.isArray(tree.folders) ? tree.folders : [],
    files: Array.isArray(tree.files) ? tree.files : [],
  };
}

function buildRows(tree, depth, expandedSet, rows) {
  const folders = [...tree.folders].sort((a, b) => String(a.name).localeCompare(String(b.name), 'zh-Hans-CN'));
  const files = [...tree.files].sort((a, b) => String(a.path).localeCompare(String(b.path), 'zh-Hans-CN'));

  folders.forEach((folder) => {
    const folderPath = String(folder.path || '');
    const expanded = expandedSet.has(folderPath);
    rows.push({ kind: 'folder', name: String(folder.name || ''), path: folderPath, depth, expanded });
    if (expanded) {
      const before = rows.length;
      buildRows(normalizeTree(folder), depth + 1, expandedSet, rows);
      // 空文件夹展开后必须**多占一行**，否则展开与收起在视觉上完全一样，
      // 用户会以为新建的文件夹没建出来（也找不到它去粘贴/移动宏）。
      if (rows.length === before) {
        rows.push({ kind: 'empty', name: '（空）', path: `${folderPath}#empty`, depth: depth + 1, expanded: false });
      }
    }
  });

  files.forEach((file) => {
    rows.push({
      kind: 'file',
      name: String(file.name || String(file.path || '').split('/').pop() || ''),
      path: String(file.path || ''),
      depth,
    });
  });
}

function createRowIndent(depth) {
  const indent = document.createElement('span');
  indent.className = 'macro-tree-indent';
  indent.style.width = `${Math.max(0, depth) * 14}px`;
  return indent;
}

/**
 * 在名称位置就地开一个输入框。
 *
 * ⚠️ 不用原生 dblclick：单击会触发重渲染（选中/展开/打开宏），DOM 节点被换掉后
 * 浏览器就不再派发 dblclick。改为**按路径手工判定双击**（见 isDoubleClick），
 * 重渲染与否都能稳定命中。
 */
function startInlineRename(nameEl, row, onCommit) {
  if (!nameEl || !nameEl.parentElement) return;
  const input = document.createElement('input');
  input.type = 'text';
  input.className = 'macro-tree-rename';
  input.value = row.name;
  input.dataset.treeRenameFor = row.path;
  // 改名期间必须**关掉 HTML5 拖拽**：行本身 draggable，在输入框里拖选文字会被当成
  // "拖动这一行"，松手时把整条路径（text/macro-path）又塞回输入框 —— 用户实测的
  // "少量文字框选却变成重新输入完整路径"。恢复交给 finish。
  const hostLi = nameEl.closest('li');
  const prevDraggable = hostLi ? hostLi.draggable : null;
  if (hostLi) hostLi.draggable = false;
  input.draggable = false;
  input.addEventListener('dragstart', (e) => { e.preventDefault(); e.stopPropagation(); });
  // 文件名默认只选主干，光标不会跑到 .json 后面去
  const dot = row.kind === 'file' ? row.name.lastIndexOf('.') : -1;
  nameEl.replaceWith(input);
  input.focus();
  if (dot > 0) input.setSelectionRange(0, dot);
  else input.select();

  let done = false;
  const finish = (commit) => {
    if (done) return;
    done = true;
    const next = input.value.trim();
    if (hostLi) hostLi.draggable = prevDraggable;
    if (commit && next) onCommit(next);
    // 无论提交与否都把名称节点放回去（重渲染由调用方负责）
    if (input.parentElement) input.replaceWith(nameEl);
  };

  input.addEventListener('keydown', (e) => {
    e.stopPropagation();
    if (e.key === 'Enter') { e.preventDefault(); finish(true); }
    else if (e.key === 'Escape') { e.preventDefault(); finish(false); }
  });
  // 输入框里的 Ctrl+C/V 必须是**原生文字操作**，不能被页面热键抢走
  input.addEventListener('mousedown', (e) => e.stopPropagation());
  input.addEventListener('click', (e) => e.stopPropagation());
  input.addEventListener('dblclick', (e) => e.stopPropagation());
  input.addEventListener('blur', () => finish(true));
}

// 手工双击判定：同一路径 380ms 内连续两次单击算双击
const DBL_CLICK_MS = 380;
let _lastClick = { path: null, t: 0 };

function isDoubleClick(path) {
  const now = Date.now();
  if (_lastClick.path === path && now - _lastClick.t < DBL_CLICK_MS) {
    _lastClick = { path: null, t: 0 };
    return true;
  }
  _lastClick = { path, t: now };
  return false;
}

// 「单击打开宏」必须能被双击改名取消。
//
// 原实现是单击立刻 onSelect（打开宏 → 标签激活 → 整树重渲染）：双击改名的第一下
// 就已经把宏打开了，第二下生成的改名框随即被重渲染冲掉；即使侥幸命中，界面也变成
// "高亮在 A 行、焦点/标签却在 B 宏"。改成文件管理器惯例：
// 单击 = 先选中，260ms 后才打开；双击 = 取消这次打开，直接进改名。
const OPEN_DELAY_MS = 260;
const pendingOpens = new Map();   // viewId -> timer

function cancelPendingOpen(viewId) {
  const t = pendingOpens.get(viewId);
  if (t) { clearTimeout(t); pendingOpens.delete(viewId); }
}

function scheduleOpen(viewId, fn) {
  cancelPendingOpen(viewId);
  const t = setTimeout(() => {
    pendingOpens.delete(viewId);
    fn();
  }, OPEN_DELAY_MS);
  pendingOpens.set(viewId, t);
}

function rowsSignature(rows) {
  return JSON.stringify(rows.map((r) => [r.kind, r.path, r.name, r.depth, !!r.expanded]));
}


/** 文件行的悬停说明：把「正在编辑 / 已选中」两种角色写出来（见渲染处注释）。 */
function fileRowTitle(path, kind, isOpened, isSelected) {
  const roles = [];
  if (isOpened) roles.push('正在编辑');
  if (isSelected) roles.push('已选中');
  const roleLine = roles.length ? `\n【${roles.join(' · ')}】` : '';
  const hint = kind === 'file'
    ? '单击打开 · Ctrl+单击多选 · 双击改名'
    : '单击展开/收起 · Ctrl+单击多选 · 双击改名';
  return `${path}${roleLine}\n${hint}`;
}

export function renderMacroTreeList({
  container,
  tree,
  viewId,
  selectedPath,
  openedPath,
  onSelect,
  onFill,
  onRename,
  onSelectionChange,
}) {
  if (!container) return;

  const safeTree = normalizeTree(tree);
  const expandedSet = ensureExpandedSet(viewId);
  const selection = ensureSelection(viewId);

  // 默认展开"宏"父文件夹的直接子文件夹（depth=0），再下一级保持折叠
  safeTree.folders.forEach((f) => {
    const folderPath = String(f.path || '');
    if (!expandedSet.has(folderPath)) expandedSet.add(folderPath);
  });

  const rows = [];
  buildRows(safeTree, 0, expandedSet, rows);

  lastOptsByView.set(viewId, { container, onRename });

  // 结构没变（只是选中/已打开状态变了）→ **就地改 class**，不重建 DOM。
  // 重建会打断双击改名、丢滚动位置、也会把正在输入的改名框冲掉。
  const sig = rowsSignature(rows);
  if (lastSigByView.get(viewId) === sig && container.querySelector('li[data-path]')) {
    container.querySelectorAll('li[data-path]').forEach((li) => {
      const p = li.dataset.path;
      li.classList.toggle('selected', selection.paths.has(p));
      if (li.dataset.kind === 'file') {
        li.classList.toggle('active', p === selectedPath);
        li.classList.toggle('opened', p === openedPath);
        const nameEl = li.querySelector('.macro-tree-name');
        if (nameEl) {
          nameEl.title = fileRowTitle(p, 'file', p === openedPath, selection.paths.has(p));
        }
      }
    });
    return;
  }
  lastSigByView.set(viewId, sig);

  const prevScroll = container.scrollTop;
  container.innerHTML = '';

  const rerender = () => renderMacroTreeList({
    container, tree: safeTree, viewId, selectedPath, openedPath,
    onSelect, onFill, onRename, onSelectionChange,
  });

  const notifySelection = () => {
    if (typeof onSelectionChange === 'function') onSelectionChange(Array.from(selection.paths), selection.anchor);
  };

  rows.forEach((row) => {
    const li = document.createElement('li');
    li.classList.add('macro-tree-row');
    li.classList.add(`macro-tree-${row.kind}`);
    li.dataset.path = row.path;
    li.dataset.kind = row.kind;
    li.classList.toggle('selected', selection.paths.has(row.path));

    const content = document.createElement('div');
    content.className = 'macro-tree-content';
    content.appendChild(createRowIndent(row.depth));

    const name = document.createElement('span');
    name.className = 'macro-tree-name';
    name.textContent = row.name;
    // 两种高亮语义要写清楚，否则"蓝底（选中）"与"绿条（正在编辑）"落在不同行时
    // 会被当成"高亮与选择的对象不一致"（用户实测的误解）。
    name.title = fileRowTitle(row.path, row.kind, row.path === openedPath, selection.paths.has(row.path));

    const beginRename = () => {
      if (typeof onRename !== 'function') return;
      startInlineRename(name, row, (nextName) => onRename(row, nextName));
    };

    // 空文件夹占位行：只做视觉提示，不可选中 / 拖拽 / 改名
    if (row.kind === 'empty') {
      const hint = document.createElement('span');
      hint.className = 'macro-tree-empty-hint';
      hint.textContent = row.name;
      content.appendChild(hint);
      li.appendChild(content);
      container.appendChild(li);
      return;
    }

    if (row.kind === 'folder') {
      const toggle = document.createElement('button');
      toggle.type = 'button';
      toggle.className = 'macro-tree-toggle';
      toggle.textContent = row.expanded ? '▼' : '▶';
      toggle.addEventListener('click', (e) => {
        e.stopPropagation();
        if (expandedSet.has(row.path)) expandedSet.delete(row.path);
        else expandedSet.add(row.path);
        rerender();
      });

      content.appendChild(toggle);
      content.appendChild(name);
      li.appendChild(content);

      li.addEventListener('click', (e) => {
        const tel = e.target instanceof Element ? e.target : (e.target && e.target.parentElement);
        const onName = !!(tel && tel.classList.contains('macro-tree-name'));
        // 双击名称 = 改名（第二次单击不再触发展开/收起）
        if (onName && !e.ctrlKey && isDoubleClick(row.path)) {
          e.preventDefault();
          beginRename();
          return;
        }
        if (e.ctrlKey) {
          if (selection.paths.has(row.path)) selection.paths.delete(row.path);
          else selection.paths.add(row.path);
          selection.anchor = row.path;
        } else {
          selection.paths = new Set([row.path]);
          selection.anchor = row.path;
          if (expandedSet.has(row.path)) expandedSet.delete(row.path);
          else expandedSet.add(row.path);
        }
        notifySelection();
        rerender();
      });

      container.appendChild(li);
      return;
    }

    const dot = document.createElement('span');
    dot.className = 'macro-tree-file-dot';
    dot.textContent = '•';
    content.appendChild(dot);
    content.appendChild(name);

    li.classList.toggle('active', row.path === selectedPath);
    li.classList.toggle('opened', row.path === openedPath);
    li.draggable = true;

    li.addEventListener('dragstart', (e) => {
      e.dataTransfer.setData('text/macro-path', row.path);
      e.dataTransfer.setData('text/plain', row.path);
      e.dataTransfer.effectAllowed = 'copy';
    });

    li.addEventListener('click', (e) => {
      const tel = e.target instanceof Element ? e.target : (e.target && e.target.parentElement);
      const onName = !!(tel && tel.classList.contains('macro-tree-name'));
      if (onName && !e.ctrlKey && isDoubleClick(row.path)) {
        e.preventDefault();
        cancelPendingOpen(viewId);   // 双击 = 改名：取消第一下单击排队的"打开"
        beginRename();
        return;
      }
      if (e.ctrlKey) {
        cancelPendingOpen(viewId);
        if (selection.paths.has(row.path)) selection.paths.delete(row.path);
        else selection.paths.add(row.path);
        selection.anchor = row.path;
        notifySelection();
        rerender();
        return;
      }
      selection.paths = new Set([row.path]);
      selection.anchor = row.path;
      notifySelection();
      rerender();
      // 选中立刻生效（高亮与选择同一处），"打开宏"延迟到 260ms：
      // 双击改名时会被 cancelPendingOpen 撤掉，不再出现"改名顺带把宏打开"。
      const openNow = () => {
        if (typeof onSelect === 'function') onSelect(row.path);
        if (typeof onFill === 'function') onFill(row.path);
      };
      if (onName) scheduleOpen(viewId, openNow);
      else openNow();
    });

    li.appendChild(content);
    container.appendChild(li);
  });

  container.scrollTop = prevScroll;
}

/**
 * 由外部触发"就地改名"（新建文件夹后立刻改名用）。
 * 复用上一次渲染记下的 onRename，行为与双击改名完全一致。
 */
export function beginTreeRename(viewId, path) {
  const opts = lastOptsByView.get(viewId);
  if (!opts || typeof opts.onRename !== 'function') return false;
  cancelPendingOpen(viewId);
  const li = Array.from(opts.container.querySelectorAll('li[data-path]'))
    .find((n) => n.dataset.path === path);
  if (!li) return false;
  const nameEl = li.querySelector('.macro-tree-name');
  if (!nameEl) return false;
  const row = { kind: li.dataset.kind, path, name: nameEl.textContent };
  startInlineRename(nameEl, row, (nextName) => opts.onRename(row, nextName));
  return true;
}

/** 让某个文件夹在树里展开（新建文件夹后要立刻看得见）。 */
export function expandTreeFolder(viewId, folderPath) {
  const set = ensureExpandedSet(viewId);
  // 逐级展开父级，否则新建的文件夹藏在折叠的父节点里看不见
  const parts = String(folderPath || '').split('/').filter(Boolean);
  for (let i = 1; i <= parts.length; i += 1) {
    set.add(parts.slice(0, i).join('/'));
  }
}
