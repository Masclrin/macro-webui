// 通用模态对话框（替代 window.confirm / prompt —— 那两个既不能列清单，
// 也不能给第三个按钮，而"改名时提示哪些宏在引用 + 提供一键修正"恰好需要）。

let _open = null;

/**
 * 选项式对话框。
 *
 * @param {Object} opts
 * @param {string} opts.title            标题
 * @param {string} [opts.message]        正文说明（可多行，用 \n 分段）
 * @param {string} [opts.kind]           'warn' | 'danger' | 'info'（决定标题色）
 * @param {Array<{label:string, detail?:string}>} [opts.items]  明细清单（可滚动）
 * @param {Array<{id:string, label:string, cls?:string}>} opts.buttons
 * @param {string} [opts.defaultId]      回车默认按钮
 * @param {string} [opts.cancelId]       Esc / 点遮罩时返回的 id（默认 null）
 * @returns {Promise<string|null>}       选中的按钮 id
 */
export function showChoiceDialog(opts) {
  closeDialog();
  return new Promise((resolve) => {
    const overlay = document.createElement('div');
    overlay.className = 'mf-dialog-overlay';

    const card = document.createElement('div');
    card.className = 'mf-dialog';
    if (opts.kind) card.dataset.kind = opts.kind;

    const title = document.createElement('div');
    title.className = 'mf-dialog-title';
    title.textContent = opts.title || '';
    card.appendChild(title);

    if (opts.message) {
      const msg = document.createElement('div');
      msg.className = 'mf-dialog-message';
      String(opts.message).split('\n').forEach((line, i) => {
        if (i > 0) msg.appendChild(document.createElement('br'));
        msg.appendChild(document.createTextNode(line));
      });
      card.appendChild(msg);
    }

    if (Array.isArray(opts.items) && opts.items.length) {
      const list = document.createElement('ul');
      list.className = 'mf-dialog-list';
      opts.items.forEach((it) => {
        const li = document.createElement('li');
        const label = document.createElement('span');
        label.className = 'mf-dialog-item-label';
        label.textContent = it.label;
        li.appendChild(label);
        if (it.detail) {
          const detail = document.createElement('span');
          detail.className = 'mf-dialog-item-detail';
          detail.textContent = it.detail;
          li.appendChild(detail);
        }
        list.appendChild(li);
      });
      card.appendChild(list);
    }

    const btnRow = document.createElement('div');
    btnRow.className = 'mf-dialog-buttons';
    (opts.buttons || []).forEach((b) => {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = b.cls || '';
      btn.textContent = b.label;
      btn.dataset.dialogId = b.id;
      btnRow.appendChild(btn);
    });
    card.appendChild(btnRow);

    overlay.appendChild(card);
    document.body.appendChild(overlay);

    let done = false;
    const finish = (id) => {
      if (done) return;
      done = true;
      document.removeEventListener('keydown', onKey, true);
      overlay.remove();
      _open = null;
      resolve(id);
    };

    const onKey = (e) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        e.stopPropagation();
        finish(opts.cancelId === undefined ? null : opts.cancelId);
        return;
      }
      if (e.key === 'Enter') {
        const def = (opts.buttons || []).find((b) => b.id === opts.defaultId);
        if (def) {
          e.preventDefault();
          e.stopPropagation();
          finish(def.id);
        }
      }
    };

    btnRow.addEventListener('click', (e) => {
      const btn = e.target instanceof Element ? e.target.closest('button[data-dialog-id]') : null;
      if (btn) finish(btn.dataset.dialogId);
    });
    overlay.addEventListener('mousedown', (e) => {
      if (e.target === overlay) finish(opts.cancelId === undefined ? null : opts.cancelId);
    });
    document.addEventListener('keydown', onKey, true);

    _open = { finish };
    const defBtn = btnRow.querySelector(`button[data-dialog-id="${opts.defaultId || ''}"]`)
      || btnRow.querySelector('button');
    if (defBtn) defBtn.focus();
  });
}

/** 关闭当前对话框（若有）。 */
export function closeDialog() {
  if (_open) _open.finish(null);
}

/** 是否有对话框开着（全局热键用它让路）。 */
export function isDialogOpen() {
  return !!_open;
}
