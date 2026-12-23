export const state = {
  macros: [],
  macroTree: { name: '宏', path: '宏', folders: [], files: [] },
  selectedMacro: null,
  editorRows: [],
  // ── 宏编辑：标签(tab，不限数量) + 编辑小窗(view，最多 3 个) ──
  // tab：{ id, path, rows, dirty, savedSnapshot }（rows 为内容真相源）
  // view：{ id, el, listEl, titleEl, tabId, rows, selectedActionPath, selectedLineKind,
  //         expandedLoopPathKeys:Set, inlineEditingPathKey, inlineEditBuffer }
  // inlineEditBuffer = {tabId, pathKey, path, kind, initial, values}：
  //   每次进入编辑态拍下的动作快照，按小窗+宏+行隔离，避免跨宏串写
  editorTabs: [],
  editorViews: [],
  activeTabId: null,
  focusedViewId: null,
  // 动作剪贴板：**全局一份**（2026-10-12 第五轮撤回"每小窗一份"）。
  //   { items, cutPaths, fromViewId, fromTabId, cut }
  // A 窗复制/剪切 → 焦点切到 B 窗 → Ctrl+V 即粘到 B 窗当前选中行下方。
  editorClipboard: null,
  editorTabSeq: 0,
  editorViewSeq: 0,
  draggedViewId: null,
  draggedTabId: null,
  draggedPaneId: null,
  onViewRendered: null,
  onFocusView: null,
  getFocusedView: null,
  findView: null,
  selectedActionPath: null,
  selectedLineKind: 'action',
  draggedActionPath: null,
  expandedLoopPathKeys: new Set(),
  inlineEditingPathKey: null,
  consoleLastId: 0,
  consoleLineCount: 0,
  currentTab: 'macro',
  showDebugParams: false,
  activeRecordPathInput: 'simplifyInput',
  runtimeProfile: {
    speed_factor: 1,
    random_enabled: false,
    random_min_ms: 0,
    random_max_ms: 0,
    low_cpu_enabled: false,
    low_cpu_time_period: true,
  },
  recordServiceRunning: false,
  recordHotkeys: {
    arm: 'f7',
    stop: 'f8',
    save: 'f9',
    clear: 'f10',
  },
  batchCommentMode: false,
  // 快捷键作用分区：'actions'（动作列表）| 'files'（宏文件夹）。
  // 由鼠标落点决定；焦点在输入框里时一律走原生文字操作，不看这里。
  editorFocusZone: 'actions',
  // 宏文件剪贴板（与动作剪贴板 editorClipboard 分开）：{ paths, cut }
  fileClipboard: null,
  toastTimer: null,
  bootstrapDone: false,
  pollConsoleBusy: false,
  pollTimerId: null,
  snapshotTimerId: null,
  bindingTimerId: null,
  listenerTimerId: null,
  statusToastTs: {},
  editorLoadAbortController: null,
  _lastActionTypeGroupKey: null,
  editorRecording: false,
  editorRecordInsertIndex: null,
  editorRecordBuffer: [],
  editorRecordInsertedCount: 0,
};
