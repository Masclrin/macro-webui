// 测试点标记的「就地刷新」（不重建列表）。
// 单独成文件，避免 action-list-render ↔ inline-editor 之间形成循环导入。
//
// 两两配对语义下的配色：
//   把当前所有测试点（顶层动作行）按行号升序排序，第 1、3、5… 个（奇数序）是「起点」，
//   第 2、4、6… 个（偶数序）是「终点」。起点 = 浅绿（bp-odd），终点 = 橙黄（bp-even）。
//   序号的奇偶**随测试点增删实时变化**，因此每次刷新都要重算——不能只 toggle('on')。

/**
 * 取当前 view 的顶层测试点行下标（升序）。
 * 与 testpoint-sync.buildSegments / 后端 build_segments 保持一致：
 * 给定时会**丢掉越界**（>= total）的测试点，避免"颜色编号"与"实际区间"不一致。
 */
function sortedTopLevelLines(view) {
  const total = (view && Array.isArray(view.rows)) ? view.rows.length : null;
  const out = [];
  const set = (view && view.breakpoints) || new Set();
  set.forEach((k) => {
    const s = String(k);
    if (s.indexOf('.') >= 0) return; // 非顶层不是测试点
    const n = parseInt(s, 10);
    if (!Number.isInteger(n) || n < 0) return;
    if (total != null && n >= total) return; // 越界 → 与区间推导一致地忽略
    out.push(n);
  });
  out.sort((a, b) => a - b);
  return out;
}

/**
 * 计算「行下标 → 奇偶」映射。
 * 返回 Map<number, 'odd'|'even'>：odd = 起点（浅绿），even = 终点（橙黄）。
 * 奇偶序按**升序**排列后取，与后端两两配对的顺序一致。
 */
export function buildBpParity(view) {
  const parity = new Map();
  sortedTopLevelLines(view).forEach((n, i) => {
    parity.set(n, i % 2 === 0 ? 'odd' : 'even');
  });
  return parity;
}

/** 把单个行号元素按奇偶（或未标记）刷新 class 与 title。 */
function paintIdx(el, kind, lineNo) {
  el.classList.toggle('on', !!kind);
  el.classList.toggle('bp-odd', kind === 'odd');
  el.classList.toggle('bp-even', kind === 'even');
  const n = lineNo != null ? lineNo : el.textContent;
  if (!kind) {
    el.title = `把第 ${n} 行设为测试点（可从测试点运行到此）`;
  } else if (kind === 'odd') {
    el.title = `第 ${n} 行是测试点【起点·浅绿】 —— 与下一个测试点配对；点击取消`;
  } else {
    el.title = `第 ${n} 行是测试点【终点·橙黄】 —— 与上一个测试点配对；点击取消`;
  }
}

/**
 * 就地刷新所有测试点标记（不重建列表）。
 * 会重算每个测试点的奇偶序，因此新增/删除测试点后颜色立即联动。
 */
export function updateBpVisual(view) {
  const list = view && view.listEl;
  if (!list) return;
  const parity = buildBpParity(view);
  list.querySelectorAll('.action-index.bp-toggle[data-bp-path]').forEach((el) => {
    const key = String(el.dataset.bpPath);
    const n = parseInt(key, 10);
    const kind = Number.isInteger(n) ? parity.get(n) : undefined;
    paintIdx(el, kind, n);
  });
}

/** 供整表重建（renderViewList）时给单个行号元素上色。 */
export function paintBpIndex(el, view, lineKey, lineNo) {
  const n = parseInt(String(lineKey), 10);
  const kind = Number.isInteger(n) ? buildBpParity(view).get(n) : undefined;
  paintIdx(el, kind, Number.isInteger(n) ? n : lineNo);
  return kind;
}
