// 测试点（test points）与后端持久化的桥接。
//
// 存储位置：宏文件同目录的 .<stem>.macrotest.json（后端负责，不改动原宏文件）。
// 语义（**两两配对**）：第 1 个测试点是"起点"、第 2 个是"终点"，第 3 个是下一个起点……
//   测试点 5,19,40      → 执行 5~19 + 40~末尾   （跳过 20~39）
//   测试点 5,19,40,60   → 执行 5~19 + 40~60     （跳过 20~39，60 之后不执行）
//   测试点 5            → 执行 5~末尾
//
// 前端 view.breakpoints 里存的是 **pathKey 字符串**（如 "5"、"3.2"），
// 只有顶层行（无 "."）才是合法测试点；这里统一折算成 0 基的
// **顶层行下标** 与后端交互。
//
// **测试点绑定动作（2026-10-11）**：行号会随插入/删除动作而漂移，所以
//   · 编辑器内：action-ops.js 的 shiftBreakpointsFor* 负责在增删/移动时同步平移行号；
//   · 落盘时：这里把"被标记的那几行当前内容"（buildPointRows）一并发给后端，
//     后端据此写入**动作指纹锚点**，重新打开时按指纹把测试点找回原动作。
// 视觉层不变：仍然只是"把行号高亮成绿/黄"。

import { apiCall } from '../core/api.js';
import { showToast } from '../core/dom.js';
import { state } from '../core/state.js';

/**
 * 把 view.breakpoints（pathKey 集合）折算为顶层行下标数组（0 基，升序）。
 * 只取顶层（pathKey 不含 "."），非顶层一律忽略。
 */
export function breakpointsToLineIndices(view) {
  const out = new Set();
  const set = (view && view.breakpoints) || new Set();
  set.forEach((k) => {
    const s = String(k);
    if (s.indexOf('.') >= 0) return; // 非顶层行不是测试点
    const n = parseInt(s, 10);
    if (Number.isInteger(n) && n >= 0) out.add(n);
  });
  return Array.from(out).sort((a, b) => a - b);
}

/** 由顶层行下标数组还原 view.breakpoints 集合（pathKey 形态）。 */
export function lineIndicesToBreakpoints(view, lines) {
  const set = new Set();
  (lines || []).forEach((n) => {
    const v = parseInt(n, 10);
    if (Number.isInteger(v) && v >= 0) set.add(String(v));
  });
  view.breakpoints = set;
  return set;
}

/**
 * 打开宏时从后端拉取已保存的测试点。
 * 失败不抛异常（视为无测试点），避免打断打开流程。
 */
export async function loadTestpointsForTab(tab) {
  if (!tab || !tab.path) return [];
  try {
    const ret = await apiCall('read_testpoints', tab.path);
    const lines = (ret && ret.lines) || [];
    tab.breakpoints = new Set(lines.map((n) => String(n)));
    return lines;
  } catch (e) {
    tab.breakpoints = new Set();
    return [];
  }
}

/**
 * 取"每个测试点那一行"的当前内容，形如 { "5": ["kd","shift",50] }。
 *
 * 后端用它写入**动作指纹锚点**，从而做到"测试点绑定动作而不是行号"。
 * 必须由前端提供：编辑器里有**未保存改动**时，磁盘上的行内容与用户眼前看到的
 * 并不一致；若后端按磁盘内容算指纹，就会把测试点锚到错误的动作上。
 */
function buildPointRows(view, lines) {
  const out = {};
  const rows = (view && view.rows) || [];
  (lines || []).forEach((n) => {
    const row = rows[n];
    if (row !== undefined) out[String(n)] = row;
  });
  return out;
}

/**
 * 把当前测试点写回后端（原子替换：lines 为空则删除伴生文件）。
 * 去抖：连续点击行号时只在停止 350ms 后写一次。
 */
const _saveTimers = new Map();

export function persistTestpoints(view, { silent = true } = {}) {
  const tab = view && view.tabId ? view.tabId : null;
  if (!tab) return;
  const lines = breakpointsToLineIndices(view);
  const key = tab;

  const prev = _saveTimers.get(key);
  if (prev) clearTimeout(prev);

  _saveTimers.set(key, setTimeout(async () => {
    _saveTimers.delete(key);
    try {
      const path = view.__tabPath;
      if (!path) return;
      await apiCall('save_testpoints', path, lines, buildPointRows(view, lines));
      if (!silent) {
        showToast(lines.length ? `已保存 ${lines.length} 个测试点` : '已清除测试点');
      }
    } catch (e) {
      showToast(`保存测试点失败: ${e.message}`);
    }
  }, 350));
}

/** 立即保存（不等去抖），用于关闭标签等场景。 */
export async function persistTestpointsNow(view) {
  const path = view && view.__tabPath;
  if (!path) return;
  const key = view.tabId;
  const prev = _saveTimers.get(key);
  if (prev) {
    clearTimeout(prev);
    _saveTimers.delete(key);
  }
  try {
    const lines = breakpointsToLineIndices(view);
    await apiCall('save_testpoints', path, lines, buildPointRows(view, lines));
  } catch (e) {
    /* 关闭流程里静默失败即可 */
  }
}

/**
 * 把所有小窗里**还没落盘**的测试点立刻写盘。
 *
 * 为什么需要：测试点保存是 350ms 去抖的，而"试运行 / 启动引擎"是**后端读磁盘**。
 * 用户点完行号立刻按试运行（2s 倒计时其实够，但改完马上切页启动引擎不够）时，
 * 伴生文件还是旧的 → 引擎按旧测试点切片 → 表现为"改了测试点没反应"。
 * 这里给"启动执行侧"提供一个统一的 flush 入口。
 */
export async function flushAllPendingTestpoints() {
  const views = (state && state.editorViews) || [];
  const jobs = [];
  views.forEach((v) => {
    if (v && v.tabId && v.__tabPath) jobs.push(persistTestpointsNow(v));
  });
  if (jobs.length) await Promise.all(jobs);
  return jobs.length;
}

/**
 * 纯前端区间推导（与后端 macro_io.testpoints.build_segments 语义一致）。
 * **两两配对**：偶数下标开头的相邻两个测试点组成一段 [b0,b1) + [b2,b3) …；
 * 个数为奇数时最后落单的测试点从它执行到末尾。
 * 返回 [[start, endOrNull], ...]（0 基，左闭右开）；无测试点返回 []。
 * 仅用于展示提示，不参与执行（执行以后端为准）。
 * total 给定时会把测试点夹取到 [0, total)，与后端保持一致。
 */
export function buildSegments(lines, total) {
  let bps = (lines || [])
    .map((n) => parseInt(n, 10))
    .filter((n) => Number.isInteger(n) && n >= 0)
    .sort((a, b) => a - b);
  if (typeof total === 'number' && total >= 0) {
    bps = bps.filter((n) => n < total);
  }
  const segs = [];
  for (let i = 0; i < bps.length; i += 2) {
    const start = bps[i];
    const end = i + 1 < bps.length ? bps[i + 1] : null;
    segs.push([start, end]);
  }
  return segs;
}

/**
 * 生成展示文本：``5~19 + 40~末尾``，并在发生跳段时追加「跳过 …」提示。
 * 例：lines=[4,18,39] → "5~19 + 40~末尾（跳过 20~39）"
 *     lines=[4,18,39,59] → "5~19 + 40~60"
 */
export function buildSegmentsDisplay(lines, total) {
  const segs = buildSegments(lines, total);
  if (!segs.length) return '全部';
  const parts = [];
  const skipped = [];
  for (let i = 0; i < segs.length; i++) {
    const s = segs[i][0] + 1;
    const e = segs[i][1];
    parts.push(e === null ? `${s}~末尾` : `${s}~${e}`);
    // 本段结束（左闭右开 → 展示终点 = e）到下一段起点之间即为跳过部分
    if (e !== null && i + 1 < segs.length) {
      const gapStart = e + 1;
      const gapEnd = segs[i + 1][0]; // 下一段起点（0 基）== 展示行号
      if (gapEnd >= gapStart) skipped.push(`${gapStart}~${gapEnd}`);
    }
  }
  let text = parts.join(' + ');
  if (skipped.length) text += `（跳过 ${skipped.join('、')}）`;
  return text;
}
