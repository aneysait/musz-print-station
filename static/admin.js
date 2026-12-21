(function () {
  "use strict";

  const BASE = new URL(document.currentScript.src).pathname.split("/static/")[0];
  const STORAGE_LANG = "musz_lang";
  const STORAGE_HIDDEN_COLLAPSED = "musz_admin_hidden_collapsed";
  const STORAGE_ASIDE_COLLAPSED = "musz_admin_aside_collapsed";

  const I18N = {
    en: {
      navPublic: "Public",
      navLogout: "Logout",
      refresh: "Refresh",
      operatorKicker: "OPERATOR ACCESS",
      loginHeading: "Station Admin PIN",
      pinLabel: "Enter Operator PIN",
      unlockBtn: "Unlock Console",
      unlocking: "Checking...",
      tabSla: "Batch / SLA",
      tabFdm: "FDM Queue",
      tabFleet: "Fleet",
      tabIssues: "Issues",
      tabArchive: "Archive",
      slaPrintersHead: "SLA Printers",
      noSlaPrinters: "No SLA printers configured.",
      slaQueuedHead: "Queued Resin Pools",
      slaActiveHead: "Active SLA Batches",
      slaReadyHead: "Ready SLA Pickups",
      slaAsideHead: "Set Aside · Non-Hardware SLA",
      slaHiddenHead: "Hidden SLA Jobs",
      fdmActivePrintersHead: "FDM Printers",
      fdmQueuedJobsHead: "Queued FDM Jobs",
      fdmReadyHead: "Ready for Pickup",
      fdmAsideHead: "Set Aside · Non-Hardware FDM",
      fdmHiddenHead: "Hidden FDM Jobs",
      settingsHead: "Station Controls",
      printersHead: "Printers",
      addPrinterBtn: "+ Add Printer",
      openIssuesHead: "Open Issues",
      historyHead: "Recent History",
      archiveHead: "Archived Prints",
      openFullArchive: "View all →",
      archiveFilterPickedUp: "Picked Up",
      archiveFilterAll: "All",
      archiveFilterCancelled: "Cancelled",
      archiveFilterFailed: "Failed",
      archiveTrackAll: "All",
      archiveSortArchivedDesc: "Newest archived",
      archiveSortArchivedAsc: "Oldest archived",
      archiveSortCompletedDesc: "Newest printed",
      archiveSortCompletedAsc: "Oldest printed",
      archiveSortCodeDesc: "Ticket # (High → Low)",
      archiveSortCodeAsc: "Ticket # (SZ-001 → Latest)",
      archiveSearchPlaceholder: "Search code, maker, WeChat, part, color...",
      archiveLoading: "Loading archived prints...",
      archiveEmpty: "No archived prints match this filter.",
      archiveLoadError: "Could not load archived prints.",
      archiveRetry: "Retry",
      printedAt: "Printed {time}",
      archivedAt: "Archived {time}",
      filesPurgedTag: "Files purged (>7d)",
      copyWeChatId: "Copy WeChat",
      btnMarkFailed: "Mark Failed",
      btnBackToReady: "Back to Ready",
      confirmRequeueArchive: "Return {code} ({part}) back to the active queue?",
      confirmFailArchive: "Mark {code} ({part}) as failed? You can still re-queue it afterward.",
      confirmReadyArchive: "Move {code} ({part}) back to Ready for Pickup?",
      toastRequeued: "{code} returned to the queue.",
      toastMarkedFailed: "{code} marked as failed.",
      toastMovedReady: "{code} moved back to Ready for Pickup.",
      addPrinterModalTitle: "Add Printer",
      printerNameLabel: "Printer Name",
      printerModelLabel: "Model",
      printerTrackLabel: "Track",
      printerMaterialLabel: "Loaded Material / Resin",
      createPrinterBtn: "Create Printer",
      statusFree: "FREE",
      statusPrinting: "PRINTING",
      statusAssigned: "ASSIGNED",
      sendInBambuStudio: "Open the file in Bambu Studio. Select this printer and the requested filament. Keep {code} at the start of the job name, then click Send.",
      toastAssigned: "Printer assigned. Send the job in Bambu Studio.",
      statusDone: "DONE - CLEAR BED",
      statusWashing: "IPA WASH",
      statusCuring: "UV CURE",
      statusMaintenance: "MAINTENANCE",
      statusReady: "READY",
      statusFailed: "FAILED",
      statusPickedUp: "PICKED UP",
      statusCancelled: "CANCELLED",
      statusCompleted: "COMPLETED",
      selectAll: "Select All",
      downloadZip: "Download Batch ZIP",
      assignPlate: "Assign Plate",
      startInPreForm: "Start this plate in PreForm. Confirm here once the printer starts.",
      confirmSlaStart: "Confirm Printer Started",
      requeuePlate: "Requeue Plate",
      durationMin: "Duration (min)",
      noSlaQueued: "No Formlabs resin jobs queued.",
      noActiveBatches: "No active SLA batches.",
      noReadyJobs: "No parts waiting for pickup.",
      noFdmPrinters: "No FDM printers configured.",
      noFdmQueued: "No FDM jobs waiting.",
      noIssues: "No open issues.",
      noHistory: "No completed or failed jobs yet.",
      stagePrinting: "Printing",
      stageWashing: "IPA Wash",
      stageCuring: "UV Cure",
      stageReady: "Ready Pickup",
      stageFailed: "Failed",
      copyWeChat: "Copy WeChat Ping",
      markPickedUp: "Picked Up",
      downloadFile: "Download STL",
      downloadFile1: "Download STL #1",
      downloadFile2: "Download STL #2",
      downloadAllStlsZip: "Download All STLs (.zip)",
      downloadSliced: "Download Sliced .3mf",
      multiStlBadge: "{n} STLs",
      copiesBadge: "×{n} ON 1 PLATE",
      multiCopiesBadge: "{files} STLs · {total} PARTS",
      partsOnPlateBadge: "{n} PARTS ON 1 PLATE",
      partsOnPlateLabel: "Files ({n}):",
      dualBadgeSwap: "2-Color · Swap @ {z}mm",
      dualBadgeTwoPart: "2-Color · 2 STLs",
      swapLayerPill: "Swap L{n}",
      noMissingPrefix: "no ",
      supportsLikely: "Supports likely",
      view3d: "3D View",
      viewPlate: "Plate Preview",
      resetView: "Reset",
      loading3d: "Loading 3D...",
      dragToRotate: "Drag to rotate",
      overhangLegend: "Overhangs",
      layersLabel: "{n} layers",
      estTag: "EST",
      slicedTag: "SLICED",
      btnExtend30: "+30m",
      btnMarkDone: "Mark Done (Pickup)",
      btnMarkPrinted: "Mark Printed",
      confirmManualDone: "Confirm that you finished printing {code}. Mark it ready for pickup?",
      confirmManualResinDone: "Confirm that you or another operator washed and cured the parts for {code}. Mark them ready for pickup?",
      toastManualDone: "{code} is ready for pickup.",
      btnClearBed: "Clear Bed",
      confirmPlateClear: "Confirm plate clear",
      plateClearConfirmed: "Plate clear confirmed",
      markPlateEmpty: "Mark plate empty",
      unmarkPlateEmpty: "Clear empty mark",
      plateEmptyConfirmed: "Plate empty · {time}",
      plateEmptyConfirmedShort: "Plate empty",
      plateEmptyToast: "Plate marked empty.",
      plateEmptyClearedToast: "Empty plate mark cleared.",
      lastPrintFinishedMeta: "Last print finished {time}",
      btnRequeue: "Re-queue",
      btnFail: "Failed",
      btnStart: "Assign",
      btnCancel: "Cancel",
      badgeHiddenPublic: "HIDDEN",
      btnHidePublic: "Hide from Public",
      btnShowPublic: "Show on Public",
      badgeNonHardware: "NON-HARDWARE",
      btnSetAside: "Set Aside",
      btnMoveToHardware: "Move to Hardware",
      btnCollapse: "Collapse",
      btnExpand: "Expand",
      toastHiddenPublic: "{code} hidden from public view.",
      toastShownPublic: "{code} shown on public view.",
      toastSetAside: "{code} moved to Non-Hardware section.",
      toastMovedHardware: "{code} moved back to Hardware queue.",
      btnResolve: "Resolve",
      btnSave: "Save",
      btnDelete: "Delete",
      intakeLabel: "Intake Status",
      intakeOpen: "OPEN",
      intakePaused: "PAUSED",
      togglePause: "Pause Intake",
      toggleOpen: "Open Intake",
      requireCodeLabel: "Require 4-Digit Station Code",
      codeLabel: "Station Code",
      capLabel: "Daytime Cap (hours)",
      announcementLabel: "Station Announcement",
      saveSettings: "Save Settings",
      materialLabel: "Material",
      amsSlotsLabel: "AMS Spools (Left to Right)",
      resinLoadedLabel: "Loaded Resin",
      slotLabel: "Slot {n}",
      slotEmpty: "Empty",
      customOption: "Custom...",
      customMaterialPlaceholder: "Enter custom material",
      statusLabel: "Status",
      stationStatusLabel: "Station status",
      statusCheckPrinter: "CHECK PRINTER",
      notesLabel: "Notes",
      errPinRequired: "Enter the operator PIN.",
      errSelectJobs: "Select at least one job in this resin pool.",
      errSelectPrinter: "Select an SLA printer first.",
      selectPrinter: "Select a printer",
      printerUnavailable: "This printer is unavailable. Select a printer again.",
      waitForPrinter: "This print is active.",
      errNetwork: "Network error. Retry in a moment.",
      requestTimedOut: "The request timed out. Refresh to check the result.",
      toastCopied: "Copied: {text}",
      toastSaved: "Saved.",
      toastStarted: "Print started.",
      toastBatchAssigned: "Plate assigned. Start the print in PreForm.",
      toastStageUpdated: "Batch stage updated.",
      toastResolved: "Issue resolved.",
      toastDeleted: "Printer deleted.",
      toastPrinterAdded: "Printer added.",
      confirmDeletePrinter: "Delete printer {name}?",
      confirmFailBatch: "Mark batch {code} as failed?",
      confirmRequeuePlate: "Return the jobs in {code} to the queue? Use this only before the print starts.",
      confirmCancelJob: "Cancel job {code}?",
      pingReady: "Hi {maker}, your 3D print {code} ({part}) is ready for pickup at the mushenzhen print station!",
      pingStage: "Hi {maker}, update on {code} ({part}) at mushenzhen: now in {stage}.",
      submittedAt: "Submitted {time}",
      updatedAt: "Updated {time}"
    },
    zh: {
      navPublic: "公共页",
      navLogout: "退出",
      refresh: "刷新",
      operatorKicker: "管理员登录",
      loginHeading: "打印站管理 PIN",
      pinLabel: "输入管理员 PIN",
      unlockBtn: "解锁控制台",
      unlocking: "验证中...",
      tabSla: "光固化拼盘",
      tabFdm: "FDM 队列",
      tabFleet: "设备与设置",
      tabIssues: "报障与记录",
      tabArchive: "历史归档",
      slaPrintersHead: "SLA 光固化设备",
      noSlaPrinters: "暂无 SLA 设备。",
      slaQueuedHead: "待拼盘树脂池",
      slaActiveHead: "进行中 SLA 批次",
      slaReadyHead: "SLA 待取件",
      slaAsideHead: "暂不安排 · 非硬件类 SLA",
      slaHiddenHead: "隐藏的 SLA 任务",
      fdmActivePrintersHead: "FDM 设备控制",
      fdmQueuedJobsHead: "FDM 排队任务",
      fdmReadyHead: "待取件列表",
      fdmAsideHead: "暂不安排 · 非硬件类 FDM",
      fdmHiddenHead: "隐藏的 FDM 任务",
      settingsHead: "打印站总控",
      printersHead: "设备列表",
      addPrinterBtn: "+ 新增设备",
      openIssuesHead: "未处理报障",
      historyHead: "近期历史记录",
      archiveHead: "已归档打印记录",
      openFullArchive: "查看全部 →",
      archiveFilterPickedUp: "已取件",
      archiveFilterAll: "全部",
      archiveFilterCancelled: "已取消",
      archiveFilterFailed: "失败",
      archiveTrackAll: "全部",
      archiveSortArchivedDesc: "最新归档",
      archiveSortArchivedAsc: "最早归档",
      archiveSortCompletedDesc: "最新完成打印",
      archiveSortCompletedAsc: "最早完成打印",
      archiveSortCodeDesc: "编号由新到旧",
      archiveSortCodeAsc: "编号由旧到新 (SZ-001 →)",
      archiveSearchPlaceholder: "搜索编号、姓名、微信、模型或颜色...",
      archiveLoading: "正在加载归档记录...",
      archiveEmpty: "当前筛选下暂无归档记录。",
      archiveLoadError: "加载归档记录失败。",
      archiveRetry: "重试",
      printedAt: "完工于 {time}",
      archivedAt: "归档于 {time}",
      filesPurgedTag: "文件已清理 (>7天)",
      copyWeChatId: "复制微信号",
      btnMarkFailed: "标记失败",
      btnBackToReady: "恢复待取件",
      confirmRequeueArchive: "确认将 {code}（{part}）重新放回排队队列？",
      confirmFailArchive: "确认将 {code}（{part}）标记为失败？标记后仍可重新排队。",
      confirmReadyArchive: "确认将 {code}（{part}）移回待取件列表？",
      toastRequeued: "{code} 已重新放回排队队列。",
      toastMarkedFailed: "{code} 已标记为失败。",
      toastMovedReady: "{code} 已移回待取件列表。",
      addPrinterModalTitle: "新增打印机",
      printerNameLabel: "设备名称",
      printerModelLabel: "设备型号",
      printerTrackLabel: "类型",
      printerMaterialLabel: "当前耗材 / 树脂",
      createPrinterBtn: "确认新增",
      statusFree: "空闲",
      statusPrinting: "打印中",
      statusAssigned: "已分配",
      sendInBambuStudio: "在 Bambu Studio 中打开文件，选择此打印机和所需耗材。保留任务名称开头的 {code}，然后点击发送。",
      toastAssigned: "已分配打印机。请在 Bambu Studio 中发送任务。",
      statusDone: "已完成-待清板",
      statusWashing: "IPA 清洗",
      statusCuring: "UV 固化",
      statusMaintenance: "维护中",
      statusReady: "待取件",
      statusFailed: "失败",
      statusPickedUp: "已取件",
      statusCancelled: "已取消",
      statusCompleted: "已完成",
      selectAll: "全选",
      downloadZip: "打包下载 ZIP",
      assignPlate: "分配打印盘",
      startInPreForm: "请在 PreForm 中启动这盘打印。打印机开始运行后，请在此确认。",
      confirmSlaStart: "确认打印机已启动",
      requeuePlate: "退回队列",
      durationMin: "时长(分钟)",
      noSlaQueued: "当前无 Formlabs 树脂排队任务。",
      noActiveBatches: "暂无进行中的 SLA 批次。",
      noReadyJobs: "暂无待取件模型。",
      noFdmPrinters: "暂无 FDM 设备。",
      noFdmQueued: "暂无 FDM 排队任务。",
      noIssues: "暂无未处理报障。",
      noHistory: "暂无历史记录。",
      stagePrinting: "打印中",
      stageWashing: "IPA 清洗",
      stageCuring: "UV 固化",
      stageReady: "可取件",
      stageFailed: "失败",
      copyWeChat: "复制微信通知",
      markPickedUp: "已取件",
      downloadFile: "下载模型",
      downloadFile1: "下载模型 #1",
      downloadFile2: "下载模型 #2",
      downloadAllStlsZip: "下载全部 STL (.zip)",
      downloadSliced: "下载切片 .3mf",
      multiStlBadge: "{n} 个模型",
      copiesBadge: "同盘 ×{n}",
      multiCopiesBadge: "{files} 模型 · 共 {total} 件",
      partsOnPlateBadge: "同盘 {n} 件",
      partsOnPlateLabel: "包含文件（{n}）：",
      dualBadgeSwap: "双色 · {z}mm 换色",
      dualBadgeTwoPart: "双色 · 双模型",
      swapLayerPill: "第 {n} 层换色",
      noMissingPrefix: "缺 ",
      supportsLikely: "可能需要支撑",
      view3d: "3D 视图",
      viewPlate: "切片预览",
      resetView: "重置",
      loading3d: "加载 3D...",
      dragToRotate: "拖拽旋转",
      overhangLegend: "悬垂面",
      layersLabel: "{n} 层",
      estTag: "预估",
      slicedTag: "已切片",
      btnExtend30: "+30分钟",
      btnMarkDone: "完工(待取)",
      btnMarkPrinted: "标记已打印",
      confirmManualDone: "请确认 {code} 已打印完成。标记为待领取？",
      confirmManualResinDone: "请确认 {code} 的零件已清洗并固化。标记为待领取？",
      toastManualDone: "{code} 已可领取。",
      btnClearBed: "清空底板",
      confirmPlateClear: "确认底板已清空",
      plateClearConfirmed: "底板已确认清空",
      markPlateEmpty: "标记底板已清空",
      unmarkPlateEmpty: "取消已清空标记",
      plateEmptyConfirmed: "底板已清空 · {time}",
      plateEmptyConfirmedShort: "底板已清空",
      plateEmptyToast: "已标记底板为空。",
      plateEmptyClearedToast: "已取消底板清空标记。",
      lastPrintFinishedMeta: "上次打印完成于 {time}",
      btnRequeue: "退回排队",
      btnFail: "标记失败",
      btnStart: "分配打印机",
      btnCancel: "取消",
      badgeHiddenPublic: "仅后台可见",
      btnHidePublic: "公开页隐藏",
      btnShowPublic: "公开页显示",
      badgeNonHardware: "非硬件类",
      btnSetAside: "移至非硬件",
      btnMoveToHardware: "恢复至硬件队列",
      btnCollapse: "收起",
      btnExpand: "展开",
      toastHiddenPublic: "{code} 已从公开页隐藏。",
      toastShownPublic: "{code} 已恢复公开显示。",
      toastSetAside: "{code} 已移至非硬件暂不安排分区。",
      toastMovedHardware: "{code} 已恢复至硬件打印队列。",
      btnResolve: "已解决",
      btnSave: "保存",
      btnDelete: "删除",
      intakeLabel: "接单状态",
      intakeOpen: "开放接单",
      intakePaused: "暂停接单",
      togglePause: "暂停接单",
      toggleOpen: "恢复接单",
      requireCodeLabel: "提交需输入 4 位验证码",
      codeLabel: "打印站验证码",
      capLabel: "日间时长上限(小时)",
      announcementLabel: "打印站公告",
      saveSettings: "保存设置",
      materialLabel: "耗材/树脂",
      amsSlotsLabel: "AMS 料盘（从左到右）",
      resinLoadedLabel: "当前树脂",
      slotLabel: "槽位 {n}",
      slotEmpty: "空位",
      customOption: "自定义...",
      customMaterialPlaceholder: "输入自定义材料",
      statusLabel: "状态",
      stationStatusLabel: "工作站状态",
      statusCheckPrinter: "请现场确认",
      notesLabel: "备注",
      errPinRequired: "请输入管理员 PIN。",
      errSelectJobs: "请至少勾选一个同树脂任务。",
      errSelectPrinter: "请先选择一台 SLA 设备。",
      selectPrinter: "选择设备",
      printerUnavailable: "此设备不可用。请重新选择。",
      waitForPrinter: "设备仍在打印此任务。",
      errNetwork: "网络请求失败，请重试。",
      requestTimedOut: "请求超时。请刷新并检查结果。",
      toastCopied: "已复制：{text}",
      toastSaved: "已保存。",
      toastStarted: "已开始打印。",
      toastBatchAssigned: "已分配打印盘。请在 PreForm 中启动打印。",
      toastStageUpdated: "批次阶段已更新。",
      toastResolved: "报障已标记解决。",
      toastDeleted: "设备已删除。",
      toastPrinterAdded: "设备已新增。",
      confirmDeletePrinter: "确认删除设备 {name}？",
      confirmFailBatch: "确认将批次 {code} 标记为失败？",
      confirmRequeuePlate: "将 {code} 的任务退回队列？仅在打印开始前使用。",
      confirmCancelJob: "确认取消任务 {code}？",
      pingReady: "你好 {maker}，你在 mushenzhen 打印站的任务 {code}（{part}）已完成，请来取件！",
      pingStage: "你好 {maker}，mushenzhen 打印站任务 {code}（{part}）当前进度：{stage}。",
      submittedAt: "提交于 {time}",
      updatedAt: "更新于 {time}"
    }
  };

  let lang = localStorage.getItem(STORAGE_LANG) === "zh" ? "zh" : "en";
  let state = null;
  let serverOffsetMs = 0;
  let adminStateRequest = null;
  let pendingAdminRequests = 0;
  let activeTab = "fdm";
  let archiveJobs = null;
  let archiveCounts = null;
  let archiveLoading = false;
  let archiveError = null;
  let archiveRequest = null;
  let archiveStale = false;
  let archiveStatus = "picked_up";
  let archiveTrack = "all";
  let archiveSort = "archived_desc";
  let archiveQuery = "";
  const selectedSlaByResin = new Map(); // resin -> Set<jobId>
  const slaSelectedPrinter = new Map();
  const slaSelectedMinutes = new Map();
  const fdmSelectedPrinter = new Map();
  const fdmSelectedEta = new Map(); // jobId -> minutes
  const hiddenCollapsed = (() => {
    try {
      const parsed = JSON.parse(localStorage.getItem(STORAGE_HIDDEN_COLLAPSED) || "{}");
      return { fdm: parsed.fdm === true, sla: parsed.sla === true };
    } catch (_) {
      return { fdm: false, sla: false };
    }
  })();
  const asideCollapsed = (() => {
    try {
      const parsed = JSON.parse(localStorage.getItem(STORAGE_ASIDE_COLLAPSED) || "{}");
      return { fdm: parsed.fdm === true, sla: parsed.sla === true };
    } catch (_) {
      return { fdm: false, sla: false };
    }
  })();

  function syncAsideSectionToggle(track, totalCount) {
    const cap = track === "sla" ? "Sla" : "Fdm";
    const section = $(track + "AsideSection");
    const countEl = $(track + "AsideCount");
    const bodyEl = $(track + "AsideBody");
    const btn = $("toggle" + cap + "AsideBtn");
    if (!section) return;
    section.hidden = totalCount === 0;
    if (countEl) countEl.textContent = String(totalCount);
    const collapsed = Boolean(asideCollapsed[track]);
    if (bodyEl) bodyEl.hidden = collapsed;
    if (btn) {
      btn.setAttribute("aria-expanded", collapsed ? "false" : "true");
      btn.textContent = t(collapsed ? "btnExpand" : "btnCollapse");
    }
  }

  function syncHiddenSectionToggle(track, totalCount) {
    const cap = track === "sla" ? "Sla" : "Fdm";
    const section = $(track + "HiddenSection");
    const countEl = $(track + "HiddenCount");
    const bodyEl = $(track + "HiddenBody");
    const btn = $("toggle" + cap + "HiddenBtn");
    if (!section) return;
    section.hidden = totalCount === 0;
    if (countEl) countEl.textContent = String(totalCount);
    const collapsed = Boolean(hiddenCollapsed[track]);
    if (bodyEl) bodyEl.hidden = collapsed;
    if (btn) {
      btn.setAttribute("aria-expanded", collapsed ? "false" : "true");
      btn.textContent = t(collapsed ? "btnExpand" : "btnCollapse");
    }
  }
  const previewModeByJob = new Map(); // jobId -> "3d" | "png"
  const sectionMarkup = new Map();
  const retainedFields = new WeakMap();
  const fleetDrafts = new Set();

  const $ = (id) => document.getElementById(id);

  function t(key, vars) {
    const dict = I18N[lang] || I18N.en;
    let str = dict[key] || I18N.en[key] || key;
    if (vars) {
      Object.keys(vars).forEach((k) => {
        str = str.replace(new RegExp("\\{" + k + "\\}", "g"), String(vars[k]));
      });
    }
    return str;
  }

  function escapeHtml(str) {
    return String(str == null ? "" : str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function nowMs() {
    return Date.now() + serverOffsetMs;
  }

  function formatRemaining(iso) {
    if (!iso) return "";
    const diffMs = Date.parse(iso) - nowMs();
    if (!Number.isFinite(diffMs)) return "";
    if (diffMs <= 0) return "0m";
    const mins = Math.ceil(diffMs / 60000);
    const h = Math.floor(mins / 60);
    const m = mins % 60;
    return h > 0 ? h + "h " + String(m).padStart(2, "0") + "m" : m + "m";
  }

  const MONTHS_EN = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

  function parseUtcIso(iso) {
    if (!iso) return null;
    let raw = String(iso).trim();
    if (!raw) return null;
    if (/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}/.test(raw)) {
      raw = raw.replace(" ", "T");
    }
    if (/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d+)?)?$/.test(raw)) {
      raw += "Z";
    }
    const d = new Date(raw);
    return Number.isFinite(d.getTime()) ? d : null;
  }

  function formatAdminDateTime(iso) {
    const d = parseUtcIso(iso);
    if (!d) return "";
    const hh = String(d.getHours()).padStart(2, "0");
    const mm = String(d.getMinutes()).padStart(2, "0");
    if (lang === "zh") {
      return (d.getMonth() + 1) + "月" + d.getDate() + "日 " + hh + ":" + mm;
    }
    return d.getDate() + " " + MONTHS_EN[d.getMonth()] + ", " + hh + ":" + mm;
  }

  function formatAdminFullDateTime(iso) {
    const d = parseUtcIso(iso);
    if (!d) return "";
    return (
      d.getFullYear() + "-" +
      String(d.getMonth() + 1).padStart(2, "0") + "-" +
      String(d.getDate()).padStart(2, "0") + " " +
      String(d.getHours()).padStart(2, "0") + ":" +
      String(d.getMinutes()).padStart(2, "0") + ":" +
      String(d.getSeconds()).padStart(2, "0")
    );
  }

  function renderSubmittedMeta(iso, withSep = true) {
    const formatted = formatAdminDateTime(iso);
    if (!formatted) return "";
    const full = formatAdminFullDateTime(iso);
    return (withSep ? '<span class="meta-sep">·</span>' : "") +
      '<span class="tabular" title="' + escapeHtml(full) + '">' + escapeHtml(t("submittedAt", { time: formatted })) + "</span>";
  }

  function renderUpdatedMeta(createdIso, updatedIso, withSep = true) {
    const updatedFmt = formatAdminDateTime(updatedIso);
    if (!updatedFmt) return "";
    const submittedFmt = formatAdminDateTime(createdIso);
    if (submittedFmt && updatedFmt === submittedFmt) return "";
    const full = formatAdminFullDateTime(updatedIso);
    return (withSep ? '<span class="meta-sep">·</span>' : "") +
      '<span class="tabular" title="' + escapeHtml(full) + '">' + escapeHtml(t("updatedAt", { time: updatedFmt })) + "</span>";
  }

  function showToast(msg, isError) {
    const stack = $("toastStack");
    const el = document.createElement("div");
    el.className = "toast" + (isError ? " toast--error" : "");
    el.textContent = msg;
    stack.appendChild(el);
    window.setTimeout(() => el.remove(), 4000);
  }

  async function copyText(text) {
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(text);
        showToast(t("toastCopied", { text }));
        return;
      }
    } catch (_) {
      // Fall back to textarea copy for iOS Safari / HTTP contexts
    }
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.setAttribute("readonly", "");
    ta.style.position = "fixed";
    ta.style.left = "-9999px";
    document.body.appendChild(ta);
    ta.select();
    ta.setSelectionRange(0, text.length);
    let ok = false;
    try {
      ok = document.execCommand("copy");
    } catch (_) {
      ok = false;
    }
    ta.remove();
    if (ok) {
      showToast(t("toastCopied", { text }));
    } else {
      window.prompt("Copy message:", text);
    }
  }

  function isSlaPlateCleared(printer) {
    if (!printer || printer.track !== "sla" || !printer.plate_cleared_at) return false;
    const clearedMs = Date.parse(printer.plate_cleared_at);
    if (!Number.isFinite(clearedMs)) return false;
    const phys = printer.physical_status || printer.status;
    if (printer.active_batch_id || phys === "printing" || phys === "maintenance") return false;
    const tel = printer.telemetry || null;
    if (tel && tel.source === "formlabs_cloud") {
      const age = nowMs() - Date.parse(printer.telemetry_updated_at || "");
      if (Number.isFinite(age) && age >= 0 && age <= 5 * 60 * 1000 && tel.printer_status === "printing") {
        return false;
      }
      const finishedMs = tel.last_print_finished_at ? Date.parse(tel.last_print_finished_at) : NaN;
      if (Number.isFinite(finishedMs) && clearedMs < finishedMs) {
        return false;
      }
    }
    return true;
  }

  function resinPrinterStatus(printer) {
    const telemetry = printer.telemetry;
    const age = nowMs() - Date.parse(printer.telemetry_updated_at);
    const freshReported = telemetry?.source === "formlabs_cloud" && age >= 0 && age <= 5 * 60 * 1000 &&
      ["free", "printing", "done_clear_bed", "maintenance"].includes(telemetry.printer_status)
        ? telemetry.printer_status : null;
    if (freshReported === "printing") return "printing";
    if (isSlaPlateCleared(printer)) return "free";
    return freshReported || "check_printer";
  }

  function statusPill(status, endsAt) {
    const map = {
      check_printer: ["pill--queued", t("statusCheckPrinter")],
      free: ["pill--free", t("statusFree")],
      assigned: ["pill--queued", t("statusAssigned")],
      printing: ["pill--printing", t("statusPrinting") + (endsAt ? " · " + formatRemaining(endsAt) : "")],
      done_clear_bed: ["pill--done", t("statusDone")],
      washing: ["pill--washing", t("statusWashing")],
      curing: ["pill--curing", t("statusCuring")],
      maintenance: ["pill--maintenance", t("statusMaintenance")],
      ready: ["pill--ready", t("statusReady")],
      failed: ["pill--failed", t("statusFailed")],
      picked_up: ["pill--tag", t("statusPickedUp")],
      cancelled: ["pill--tag", t("statusCancelled")],
      completed: ["pill--tag", t("statusCompleted")]
    };
    const entry = map[status] || ["pill--tag", String(status || "").toUpperCase()];
    return '<span class="pill ' + entry[0] + '">' + escapeHtml(entry[1]) + "</span>";
  }

  function applyStaticTranslations() {
    document.documentElement.lang = lang === "zh" ? "zh-CN" : "en";
    document.querySelectorAll("[data-i18n]").forEach((el) => {
      el.textContent = t(el.getAttribute("data-i18n"));
    });
    document.querySelectorAll("[data-i18n-placeholder]").forEach((el) => {
      el.setAttribute("placeholder", t(el.getAttribute("data-i18n-placeholder")));
    });
    document.querySelectorAll(".lang-btn").forEach((btn) => {
      btn.classList.toggle("is-active", btn.getAttribute("data-lang") === lang);
    });
  }

  async function apiCall(path, opts) {
    pendingAdminRequests++;
    adminStateRequest?.controller.abort();
    const controller = new AbortController();
    const timeout = window.setTimeout(() => controller.abort(), 30000);
    try {
      const res = await fetch(BASE + path, { credentials: "same-origin", ...opts, signal: controller.signal });
      const data = await res.json().catch(() => ({}));
      if (res.status === 401) {
        showLogin();
        throw new Error(data.error || "Unauthorized");
      }
      if (!res.ok) {
        throw new Error(data.error || data.message || ("HTTP " + res.status));
      }
      return data;
    } catch (err) {
      if (controller.signal.aborted) throw new Error(t("requestTimedOut"));
      throw err;
    } finally {
      window.clearTimeout(timeout);
      pendingAdminRequests--;
    }
  }

  function showLogin() {
    state = null;
    adminStateRequest?.controller.abort();
    archiveRequest?.controller.abort();
    archiveRequest = null;
    archiveJobs = null;
    archiveCounts = null;
    archiveLoading = false;
    archiveError = null;
    archiveStale = false;
    selectedSlaByResin.clear();
    slaSelectedPrinter.clear();
    slaSelectedMinutes.clear();
    fdmSelectedPrinter.clear();
    fdmSelectedEta.clear();
    fleetDrafts.clear();
    sectionMarkup.clear();
    [
      "slaPrintersList",
      "slaPoolList",
      "slaActiveBatches",
      "slaReadyList",
      "slaAsidePoolList",
      "slaHiddenPoolList",
      "slaHiddenReadyList",
      "fdmPrintersList",
      "fdmQueuedList",
      "fdmReadyList",
      "fdmAsideList",
      "fdmHiddenList",
      "fdmHiddenReadyList",
      "settingsPanel",
      "fleetEditList",
      "issuesList",
      "historyList",
      "archiveList"
    ].forEach((id) => {
      const el = $(id);
      if (el) el.innerHTML = "";
    });
    ["slaAsideSection", "slaHiddenSection", "fdmAsideSection", "fdmHiddenSection"].forEach((id) => {
      const el = $(id);
      if (el) el.hidden = true;
    });
    const codePill = $("adminCodePill");
    if (codePill) codePill.textContent = "CODE: ----";
    const archiveSearch = $("archiveSearch");
    if (archiveSearch) archiveSearch.value = "";
    $("addPrinterModal").hidden = true;
    $("loginView").hidden = false;
    $("consoleView").hidden = true;
    $("logoutBtn").hidden = true;
    $("adminRefreshBtn").hidden = true;
    $("adminCodePill").hidden = true;
  }

  function showConsole() {
    $("loginView").hidden = true;
    $("consoleView").hidden = false;
    $("logoutBtn").hidden = false;
    $("adminRefreshBtn").hidden = false;
    $("adminCodePill").hidden = false;
  }

  function setTab(tab) {
    activeTab = tab;
    document.querySelectorAll(".admin-tab").forEach((b) => {
      b.classList.toggle("is-active", b.getAttribute("data-tab") === tab);
    });
    $("panelSla").hidden = tab !== "sla";
    $("panelFdm").hidden = tab !== "fdm";
    $("panelFleet").hidden = tab !== "fleet";
    $("panelIssues").hidden = tab !== "issues";
    $("panelArchive").hidden = tab !== "archive";
    if (tab === "archive") {
      renderArchiveTab();
      if ((archiveJobs === null || archiveStale) && !archiveLoading) {
        fetchAdminHistory(archiveJobs !== null);
      }
    }
  }

  function countsDiffer(a, b) {
    if (!a || !b) return Boolean(a || b);
    return (
      Number(a.total || 0) !== Number(b.total || 0) ||
      Number(a.picked_up || 0) !== Number(b.picked_up || 0) ||
      Number(a.cancelled || 0) !== Number(b.cancelled || 0) ||
      Number(a.failed || 0) !== Number(b.failed || 0) ||
      Number(a.hidden || 0) !== Number(b.hidden || 0)
    );
  }

  async function fetchAdminHistory(silent) {
    archiveRequest?.controller.abort();
    const controller = new AbortController();
    const request = { controller };
    archiveRequest = request;
    archiveLoading = true;
    archiveError = null;
    if (activeTab === "archive") renderArchiveTab();
    let timedOut = false;
    const timeout = window.setTimeout(() => {
      timedOut = true;
      controller.abort();
    }, 15000);
    try {
      const res = await fetch(BASE + "/api/admin/history?status=all&track=all&sort=archived_desc", {
        cache: "no-store", credentials: "same-origin", signal: controller.signal
      });
      if (controller.signal.aborted || archiveRequest !== request) return;
      if (res.status === 401) {
        showLogin();
        return;
      }
      if (!res.ok) throw new Error("HTTP " + res.status);
      const data = await res.json();
      if (controller.signal.aborted || archiveRequest !== request) return;
      archiveJobs = Array.isArray(data.jobs) ? data.jobs : [];
      if (data.counts && typeof data.counts === "object") {
        archiveCounts = data.counts;
      }
      archiveStale = false;
      archiveError = null;
    } catch (err) {
      if (archiveRequest === request && (!controller.signal.aborted || timedOut)) {
        archiveError = timedOut ? t("errNetwork") : (err.message || t("archiveLoadError"));
        if (!silent) showToast(archiveError, true);
      }
    } finally {
      window.clearTimeout(timeout);
      if (archiveRequest === request) {
        archiveRequest = null;
        archiveLoading = false;
        renderArchiveTab();
      }
    }
  }

  function canPollAdminState() {
    return state && !document.hidden && !pendingAdminRequests && $("addPrinterModal").hidden &&
      !window.MuszStlViewer?.isDragging?.();
  }

  function pollAdminState() {
    if (canPollAdminState() && !adminStateRequest) fetchAdminState(true, true);
  }

  async function fetchAdminState(silent, polling = false) {
    if (pendingAdminRequests) return;
    adminStateRequest?.controller.abort();
    const controller = new AbortController();
    const request = { controller, polling };
    adminStateRequest = request;
    let timedOut = false;
    const timeout = window.setTimeout(() => {
      timedOut = true;
      controller.abort();
    }, 12000);
    try {
      const res = await fetch(BASE + "/api/admin/state", {
        cache: "no-store", credentials: "same-origin", signal: controller.signal
      });
      if (controller.signal.aborted || adminStateRequest !== request) return;
      if (res.status === 401) {
        showLogin();
        return;
      }
      if (!res.ok) throw new Error("HTTP " + res.status);
      const data = await res.json();
      if (controller.signal.aborted || adminStateRequest !== request || (polling && !canPollAdminState())) return;
      if (data.server_time) {
        const srv = Date.parse(data.server_time);
        if (Number.isFinite(srv)) serverOffsetMs = srv - Date.now();
      }
      state = data;
      showConsole();
      renderConsole();
    } catch (err) {
      if (!silent && adminStateRequest === request && (!controller.signal.aborted || timedOut)) {
        showToast(timedOut ? t("errNetwork") : err.message || t("errNetwork"), true);
      }
    } finally {
      window.clearTimeout(timeout);
      if (adminStateRequest === request) adminStateRequest = null;
    }
  }

  function controlSelector(control) {
    if (control.id) return "#" + CSS.escape(control.id);
    const printerForm = control.parentElement?.closest("[data-printer-form]");
    const scope = printerForm ? controlSelector(printerForm) + " " : "";
    const keys = control.getAttributeNames().filter((name) =>
      name.startsWith("data-") || name === "href" || name === "name" ||
      (name === "value" && control.hasAttribute("data-sla-check"))
    );
    if (!keys.length) return null;
    return scope + control.localName + keys
      .map((name) => "[" + name + '="' + CSS.escape(control.getAttribute(name)) + '"]').join("");
  }

  function updateAroundField(section, fragment, field, replacement) {
    // Keep the focused native field attached while updating content on either side of it.
    const path = [];
    let current = field;
    let next = replacement;
    while (current !== section && next !== fragment) {
      if (current.localName !== next.localName) return false;
      path.push([current, next]);
      current = current.parentNode;
      next = next.parentNode;
    }
    if (current !== section || next !== fragment) return false;

    for (const [element, updated] of path) {
      while (element.previousSibling) element.previousSibling.remove();
      while (element.nextSibling) element.nextSibling.remove();
      const siblings = Array.from(updated.parentNode.childNodes);
      const index = siblings.indexOf(updated);
      element.before(...siblings.slice(0, index));
      element.after(...siblings.slice(index + 1));
    }
    return true;
  }

  function renderSection(id, markup) {
    if (sectionMarkup.get(id) === markup) return;
    const section = $(id);
    if (Array.from(fleetDrafts).some((form) => section.contains(form))) return;
    sectionMarkup.set(id, markup);

    const focused = document.activeElement;
    const selector = section.contains(focused) && controlSelector(focused);
    if (!selector) {
      section.innerHTML = markup;
      return;
    }
    const template = document.createElement("template");
    template.innerHTML = markup;
    const replacement = template.content.querySelector(selector);
    const isEditing = focused.matches("select, input:not([type=checkbox]), textarea");
    if (replacement && isEditing && updateAroundField(section, template.content, focused, replacement)) {
      if (focused.matches("select") && focused.innerHTML !== replacement.innerHTML) {
        focused.innerHTML = replacement.innerHTML;
        focused.value = replacement.value;
      }
      if (focused.outerHTML !== replacement.outerHTML) retainedFields.set(focused, id);
      return;
    }
    section.replaceChildren(template.content);
    (replacement || document.querySelector(".admin-tab.is-active"))?.focus({ preventScroll: true });
  }

  function renderConsole() {
    if (!state) return;
    const scrollX = window.scrollX;
    const scrollY = window.scrollY;
    applyStaticTranslations();

    const settings = state.settings || {};
    const printers = Array.isArray(state.printers) ? state.printers : [];
    const jobs = state.jobs || {};
    const activeJobs = Array.isArray(jobs.active) ? jobs.active : [];
    const queuedFdm = Array.isArray(jobs.queued_fdm) ? jobs.queued_fdm : [];
    const queuedSla = Array.isArray(jobs.queued_sla) ? jobs.queued_sla : [];
    const readyJobs = Array.isArray(jobs.ready) ? jobs.ready : [];
    const batches = Array.isArray(state.batches) ? state.batches : [];
    const issues = Array.isArray(state.issues) ? state.issues : (Array.isArray(state.open_issues) ? state.open_issues : []);
    const openIssues = issues.filter((i) => !i.resolved);
    const history = Array.isArray(state.history) ? state.history : (Array.isArray(jobs.history) ? jobs.history : []);

    const showCode = settings.require_station_code === true;
    $("adminCodePill").hidden = !showCode;
    $("adminCodePill").textContent = "CODE: " + (settings.station_code || "----");

    const activeBatches = batches.filter((b) => ["assigned", "printing", "washing", "curing"].includes(b.status));
    const hwSlaCount = queuedSla.filter((j) => !j.public_hidden && !j.non_hardware).length;
    const extraSlaCount = queuedSla.length - hwSlaCount;
    const hwFdmCount = queuedFdm.filter((j) => !j.public_hidden && !j.non_hardware).length;
    const extraFdmCount = queuedFdm.length - hwFdmCount;
    $("tabCountSla").textContent = String(hwSlaCount + activeBatches.length) + (extraSlaCount ? " (+" + extraSlaCount + ")" : "");
    $("tabCountFdm").textContent = String(hwFdmCount) + (extraFdmCount ? " (+" + extraFdmCount + ")" : "");
    $("tabCountFleet").textContent = String(printers.length);
    $("tabCountIssues").textContent = String(openIssues.length);
    const liveArchiveCounts = state.history_counts || null;
    if (liveArchiveCounts) {
      if (archiveJobs !== null && countsDiffer(liveArchiveCounts, archiveCounts)) {
        archiveStale = true;
      }
      if (!archiveCounts) archiveCounts = liveArchiveCounts;
    }
    const archiveTotal = (liveArchiveCounts && liveArchiveCounts.total) ?? (archiveCounts && archiveCounts.total) ?? history.length;
    const tabCountArchiveEl = $("tabCountArchive");
    if (tabCountArchiveEl) tabCountArchiveEl.textContent = String(archiveTotal);

    renderSlaTab(printers, queuedSla, activeBatches, activeJobs, readyJobs);
    renderFdmTab(printers, activeJobs, queuedFdm, readyJobs);
    renderFleetTab(settings, printers);
    renderIssuesTab(openIssues, history, printers);
    renderArchiveTab();
    if (activeTab === "archive" && archiveStale && !archiveLoading) {
      fetchAdminHistory(true);
    }
    if (scrollX !== window.scrollX || scrollY !== window.scrollY) {
      window.scrollTo({ left: scrollX, top: scrollY, behavior: "instant" });
    }

    if (window.MuszStlViewer) {
      if (typeof window.MuszStlViewer.mountAll === "function") {
        window.MuszStlViewer.mountAll($("consoleView"));
      }
      if (typeof window.MuszStlViewer.mountMulti === "function") {
        $("consoleView").querySelectorAll("[data-stl-multi-viewer]").forEach((el) => {
          if (el.getAttribute("data-stl-mounted") === "1") return;
          const rawUrls = el.getAttribute("data-stl-urls");
          if (!rawUrls) return;
          try {
            const urls = JSON.parse(rawUrls);
            if (!Array.isArray(urls) || !urls.length) return;
            const swapAttr = el.getAttribute("data-stl-swap-z");
            const parsedSwap = swapAttr !== null && swapAttr !== "" ? Number(swapAttr) : null;
            const bedAttr = el.getAttribute("data-stl-bed");
            const bedNums = bedAttr
              ? bedAttr.split(",").map((v) => Number(v.trim())).filter((n) => Number.isFinite(n) && n > 0)
              : null;
            window.MuszStlViewer.mountMulti(el, urls, {
              partColor: el.getAttribute("data-stl-color") || null,
              partColor2: el.getAttribute("data-stl-color2") || null,
              colorSwapZ: Number.isFinite(parsedSwap) && parsedSwap > 0 ? parsedSwap : null,
              translucent: el.getAttribute("data-stl-translucent") === "1",
              bedSize: bedNums && bedNums.length >= 2 ? [bedNums[0], bedNums[1], bedNums[2] || 256] : [256, 256, 256],
              stateKey: el.getAttribute("data-stl-key") || null
            });
          } catch (_) {}
        });
      }
    }
  }

  const ADMIN_SWATCH_COLORS = new Map([
    ["green", "#00864b"], ["blue", "#2453cc"], ["black", "#222326"], ["white", "#ffffff"],
    ["purple", "#7354bd"], ["yellow", "#f5ce19"], ["red", "#d62828"], ["orange", "#f58a00"],
    ["grey", "#81858b"], ["gray", "#81858b"], ["silver", "#b5bac2"], ["pink", "#e05a9a"],
    ["brown", "#795e4b"], ["cyan", "#0097a7"], ["teal", "#0097a7"], ["gold", "#d4a22a"],
    ["grey v5", "#81858b"], ["gray v5", "#81858b"], ["tough 2000", "#5d6269"], ["draft", "#9da3aa"],
    ["clear", "repeating-linear-gradient(135deg, #fff 0 3px, #dce4e9 3px 6px)"]
  ]);

  function lookupAdminSwatch(label) {
    const key = String(label || "").trim().toLowerCase();
    if (!key) return null;
    if (ADMIN_SWATCH_COLORS.has(key)) return ADMIN_SWATCH_COLORS.get(key);
    for (const token of key.split(/[\s/+_-]+/)) {
      if (ADMIN_SWATCH_COLORS.has(token)) return ADMIN_SWATCH_COLORS.get(token);
    }
    return null;
  }

  function parseMaterialList(material) {
    return String(material || "")
      .split("+")
      .map((s) => s.trim())
      .filter(Boolean);
  }

  function getJobMaterials(job) {
    if (!job) return [];
    const list = parseMaterialList(job.material);
    const sec = String(job.secondary_material || "").trim();
    if (sec && !list.some((m) => m.toLowerCase() === sec.toLowerCase())) {
      list.push(sec);
    }
    return list;
  }

  function renderJobMaterialSwatches(job) {
    const mats = getJobMaterials(job);
    if (!mats.length) return "";
    const parts = mats.map((label) => {
      const bg = lookupAdminSwatch(label);
      const sw = bg
        ? '<span class="material-swatch material-swatch--sm" aria-hidden="true" style="background:' + bg + '"></span>'
        : "";
      return '<span class="inline-mat">' + sw + escapeHtml(label) + "</span>";
    });
    if (parts.length > 1) {
      return '<span class="inline-mat-pair">' + parts.join('<span class="mat-plus" aria-hidden="true">+</span>') + "</span>";
    }
    return parts[0];
  }

  function resolveAdminRenderHex(track, materialLabel) {
    const clean = String(materialLabel || "").trim();
    const low = clean.toLowerCase();
    if (!low || low === "any" || low === "pla any") return { hex: null, translucent: false };
    if (low.includes("clear")) return { hex: "#d6eaee", translucent: true };
    const printers = ((state && state.printers) || []).filter((p) => p.track === track);
    for (let i = 0; i < printers.length; i++) {
      const trays = printers[i].telemetry && Array.isArray(printers[i].telemetry.ams_trays)
        ? printers[i].telemetry.ams_trays
        : [];
      for (let j = 0; j < trays.length; j++) {
        const tr = trays[j];
        if (!tr || !/^#[0-9a-fA-F]{6}$/.test(tr.color || "")) continue;
        const cn = String(tr.color_name || "").trim();
        const tp = String(tr.type || "").trim();
        const lbl = cn ? (!tp || tp.toUpperCase() === "PLA" ? cn : tp + " " + cn) : (tp || tr.sub_brand || "");
        if (lbl.toLowerCase() === low) {
          return { hex: tr.color, translucent: false };
        }
      }
    }
    const sw = lookupAdminSwatch(clean);
    if (sw && /^#[0-9a-fA-F]{6}$/.test(sw)) return { hex: sw, translucent: false };
    return { hex: null, translucent: false };
  }

  function formatSwapZVal(z) {
    const r = Math.round((Number(z) || 0) * 10) / 10;
    return r.toFixed(1);
  }

  function renderDualBadgeHtml(job) {
    const cm = String((job && job.color_mode) || "single");
    const pf = (job && job.preflight) || null;
    if (cm === "layer_swap") {
      const zVal = job.color_swap_z_mm != null ? job.color_swap_z_mm : (pf && pf.color_swap_z_mm);
      const zStr = zVal != null ? formatSwapZVal(zVal) : "?";
      return '<span class="preflight-pill preflight-pill--dual tabular">' + escapeHtml(t("dualBadgeSwap", { z: zStr })) + "</span>";
    }
    if (cm === "two_part") {
      return '<span class="preflight-pill preflight-pill--dual">' + escapeHtml(t("dualBadgeTwoPart")) + "</span>";
    }
    return "";
  }

  function formatMinutesShort(mins) {
    const total = Math.max(1, Math.round(Number(mins) || 0));
    const h = Math.floor(total / 60);
    const m = total % 60;
    if (h > 0 && m > 0) return h + "h " + m + "m";
    if (h > 0) return h + "h";
    return m + "m";
  }

  function getJobMultiFiles(job) {
    return Array.isArray(job && job.files) ? job.files : [];
  }

  function getJobFileCount(job) {
    const files = getJobMultiFiles(job);
    const declared = Number(job && job.file_count) || 0;
    return Math.max(declared, files.length);
  }

  function getJobTotalCopies(job) {
    if (!job) return 1;
    const declared = Number(job.total_copies);
    if (Number.isFinite(declared) && declared >= 1) return Math.round(declared);
    const cm = String(job.color_mode || "single");
    if (cm === "two_part") {
      const c0 = Number(job.copies);
      return Number.isFinite(c0) && c0 >= 1 ? Math.round(c0) : 1;
    }
    const files = getJobMultiFiles(job);
    if (files.length) {
      return files.reduce((acc, f) => acc + Math.max(1, Math.round(Number(f && f.copies) || 1)), 0);
    }
    const c = Number(job.copies);
    return Number.isFinite(c) && c >= 1 ? Math.round(c) : 1;
  }

  function isMultiStlJob(job) {
    if (!job) return false;
    return String(job.color_mode || "single") !== "two_part" && getJobFileCount(job) > 1;
  }

  function getMultiStlUrls(job) {
    const files = getJobMultiFiles(job);
    const ver = encodeURIComponent(job.updated_at || "");
    const urls = [];
    if (files.length) {
      const mt = Math.max(2500, Math.floor(14000 / files.length));
      files.forEach((f, i) => {
        const idx = f && Number.isInteger(f.index) ? f.index : i;
        const cp = Math.max(1, Math.min(20, Math.round(Number(f && f.copies) || 1)));
        const u = BASE + "/api/jobs/" + job.id + "/files/" + idx + "?max_tris=" + mt + "&v=" + ver;
        for (let k = 0; k < cp && urls.length < 20; k++) {
          urls.push(u);
        }
      });
      return urls;
    }
    const count = Math.max(1, getJobFileCount(job));
    const total = getJobTotalCopies(job);
    if (count === 1 && total > 1) {
      const u = BASE + "/api/jobs/" + job.id + "/file?max_tris=12000&v=" + ver;
      for (let k = 0; k < Math.min(20, total); k++) urls.push(u);
      return urls;
    }
    const mt = Math.max(2500, Math.floor(14000 / count));
    for (let i = 0; i < count; i++) {
      urls.push(BASE + "/api/jobs/" + job.id + "/files/" + i + "?max_tris=" + mt + "&v=" + ver);
    }
    return urls;
  }

  function renderJobCountBadgeHtml(job) {
    const multiStl = isMultiStlJob(job);
    const fileCount = getJobFileCount(job);
    const totalCopies = getJobTotalCopies(job);
    if (multiStl && totalCopies > fileCount) {
      return '<span class="part-count-pill tabular">' + escapeHtml(t("multiCopiesBadge", { files: fileCount, total: totalCopies })) + "</span>";
    }
    if (multiStl) {
      return '<span class="part-count-pill tabular">' + escapeHtml(t("multiStlBadge", { n: fileCount })) + "</span>";
    }
    if (totalCopies > 1) {
      return '<span class="part-count-pill tabular">' + escapeHtml(t("copiesBadge", { n: totalCopies })) + "</span>";
    }
    return "";
  }

  function renderPreflightBox(job) {
    const pf = job.preflight || null;
    const multiStl = isMultiStlJob(job);
    const totalCopies = getJobTotalCopies(job);
    const isStl = Boolean((job.has_file && /\.stl$/i.test(job.file_name || "")) || multiStl);
    if (!isStl && !job.has_preview && !pf) return "";

    let previewMode = null;
    if (job.has_preview && isStl) {
      previewMode = previewModeByJob.get(job.id) === "3d" ? "3d" : "png";
    } else if (isStl) {
      previewMode = "3d";
    } else if (job.has_preview) {
      previewMode = "png";
    }

    const cm = String(job.color_mode || "single");
    const mats = getJobMaterials(job);
    const c1 = resolveAdminRenderHex(job.track || "fdm", mats[0] || "");
    const c2 = cm !== "single" && mats[1] ? resolveAdminRenderHex(job.track || "fdm", mats[1]) : { hex: null, translucent: false };
    const swapZ = cm === "layer_swap"
      ? (job.color_swap_z_mm != null ? job.color_swap_z_mm : (pf && pf.color_swap_z_mm))
      : null;

    let mediaHtml = "";
    if (previewMode === "3d") {
      const commonAttrs =
        (c1.hex ? ' data-stl-color="' + escapeHtml(c1.hex) + '"' : "") +
        (c2.hex ? ' data-stl-color2="' + escapeHtml(c2.hex) + '"' : "") +
        (swapZ != null && Number(swapZ) > 0 ? ' data-stl-swap-z="' + escapeHtml(String(swapZ)) + '"' : "") +
        (c1.translucent ? ' data-stl-translucent="1"' : "");
      const bedAttr = job.track === "sla" ? "200,125,210" : "256,256,256";
      let wrapAttrs;
      if (multiStl || (cm !== "two_part" && totalCopies > 1)) {
        const urlsJson = JSON.stringify(getMultiStlUrls(job));
        wrapAttrs =
          'data-stl-multi-viewer data-stl-urls="' + escapeHtml(urlsJson) +
          '" data-stl-bed="' + bedAttr +
          '" data-stl-key="job-multi-' + job.id + '"' + commonAttrs;
      } else {
        const ver = encodeURIComponent(job.updated_at || "");
        const mt = job.has_secondary_file ? 7000 : 12000;
        wrapAttrs =
          'data-stl-viewer data-stl-url="' + escapeHtml(BASE + "/api/jobs/" + job.id + "/file?max_tris=" + mt + "&v=" + ver) +
          '" data-stl-bed="' + bedAttr +
          '" data-stl-key="job-' + job.id + '"' +
          (totalCopies > 1 ? ' data-stl-copies="' + totalCopies + '"' : "") +
          (job.has_secondary_file
            ? ' data-stl-url2="' + escapeHtml(BASE + "/api/jobs/" + job.id + "/file2?max_tris=" + mt + "&v=" + ver) + '"'
            : "") +
          commonAttrs;
      }
      mediaHtml =
        '<div class="stl-viewer-wrap" ' + wrapAttrs + ">" +
        '<canvas class="stl-viewer-canvas" width="220" height="160" aria-label="3D preview of ' + escapeHtml(job.part_name) + '"></canvas>' +
        '<div class="stl-viewer-status" data-stl-status>' + escapeHtml(t("loading3d")) + "</div>" +
        '<div class="stl-viewer-bar">' +
        '<span class="stl-viewer-hint">' + escapeHtml(t("dragToRotate")) + "</span>" +
        '<span class="stl-overhang-legend" data-stl-overhang-legend hidden><span class="stl-overhang-dot"></span>' + escapeHtml(t("overhangLegend")) + "</span>" +
        '<div class="stl-viewer-btns">' +
        (job.has_preview
          ? '<button type="button" class="stl-viewer-btn" data-toggle-preview-mode="' + job.id + '" data-mode="png">' + escapeHtml(t("viewPlate")) + "</button>"
          : "") +
        '<button type="button" class="stl-viewer-btn" data-stl-reset>' + escapeHtml(t("resetView")) + "</button>" +
        '<button type="button" class="stl-viewer-btn" data-stl-expand>Expand</button>' +
        "</div>" +
        "</div>" +
        "</div>";
    } else if (previewMode === "png") {
      const ver = encodeURIComponent(job.updated_at || "");
      mediaHtml =
        '<div class="preflight-plate-wrap">' +
        '<img class="preview-thumb-img preview-thumb-img--plate" src="' + BASE + "/api/jobs/" + job.id + '/preview?bg=w&v=' + ver + '" alt="' + escapeHtml(job.part_name) + '">' +
        (isStl
          ? '<button type="button" class="stl-viewer-btn preflight-mode-toggle" data-toggle-preview-mode="' + job.id + '" data-mode="3d">' + escapeHtml(t("view3d")) + "</button>"
          : "") +
        "</div>";
    }

    const fileCount = getJobFileCount(job);
    const hasDuplicateCopies = multiStl ? totalCopies > fileCount : totalCopies > 1;
    const pills = [];
    if (hasDuplicateCopies) {
      pills.push('<span class="preflight-pill preflight-pill--sliced tabular">' + escapeHtml(t(multiStl ? "partsOnPlateBadge" : "copiesBadge", { n: totalCopies })) + "</span>");
    }
    if (pf && pf.swap_layer && cm === "layer_swap") {
      pills.push('<span class="preflight-pill preflight-pill--muted tabular">' + escapeHtml(t("swapLayerPill", { n: pf.swap_layer })) + "</span>");
    }
    if (pf && Array.isArray(pf.dimensions_mm) && pf.dimensions_mm.length === 3) {
      const dimTxt = pf.dimensions_mm.map((v) => Number(v).toFixed(1)).join(" × ") + " mm";
      pills.push('<span class="preflight-pill preflight-pill--dim tabular">' + escapeHtml(dimTxt) + "</span>");
    }
    if (pf && pf.est_minutes) {
      const isSliced = Boolean(pf.sliced);
      const timeTxt = (isSliced ? "" : "~") + formatMinutesShort(pf.est_minutes) + " " + t(isSliced ? "slicedTag" : "estTag");
      pills.push(
        '<span class="preflight-pill ' +
        (isSliced ? "preflight-pill--sliced" : "preflight-pill--est") +
        ' tabular">' + escapeHtml(timeTxt) + "</span>"
      );
    }
    if (pf && pf.weight_g != null) {
      const wTxt = (pf.sliced ? "" : "~") + pf.weight_g + "g";
      pills.push('<span class="preflight-pill tabular">' + escapeHtml(wTxt) + "</span>");
    } else if (pf && pf.volume_ml != null) {
      pills.push('<span class="preflight-pill tabular">~' + escapeHtml(pf.volume_ml + " mL") + "</span>");
    }
    if (pf && pf.sliced && pf.layer_count) {
      pills.push('<span class="preflight-pill preflight-pill--muted tabular">' + escapeHtml(t("layersLabel", { n: pf.layer_count })) + "</span>");
    }
    if (pf && pf.filament_type) {
      pills.push('<span class="preflight-pill preflight-pill--muted">' + escapeHtml(pf.filament_type) + "</span>");
    }
    if (pf && pf.printer_model) {
      pills.push('<span class="preflight-pill preflight-pill--muted">' + escapeHtml(pf.printer_model) + "</span>");
    }
    if (pf && pf.needs_supports) {
      const ohSuffix = pf.overhang_pct != null ? " (" + pf.overhang_pct + "%)" : "";
      pills.push(
        '<span class="preflight-pill preflight-pill--warn">' +
        escapeHtml(t("supportsLikely") + ohSuffix) +
        "</span>"
      );
    }

    let filesStripHtml = "";
    if (multiStl) {
      const fileEntries = getJobMultiFiles(job);
      const pfParts = pf && Array.isArray(pf.parts) ? pf.parts : [];
      const chips = fileEntries.map((f, i) => {
        const idx = f && Number.isInteger(f.index) ? f.index : i;
        const pInfo = pfParts[i] || null;
        const fname = (f && f.file_name) || (pInfo && pInfo.name) || ("part_" + (i + 1) + ".stl");
        const cp = Math.max(1, Math.round(Number(f && f.copies) || (pInfo && Number(pInfo.copies)) || 1));
        let meta = "";
        if (pInfo && Array.isArray(pInfo.dims_mm) && pInfo.dims_mm.length === 3) {
          meta = pInfo.dims_mm.map((v) => Math.round(Number(v))).join("×") + "mm";
        }
        if (pInfo && pInfo.est_minutes) {
          meta = (meta ? meta + " · " : "") + "~" + formatMinutesShort(pInfo.est_minutes);
        }
        const qtyTag = cp > 1 ? '<span class="stl-file-chip-qty tabular">×' + cp + "</span>" : "";
        return (
          '<a class="stl-file-chip stl-file-chip-link" href="' + BASE + "/api/admin/jobs/" + job.id + "/files/" + idx + '" download>' +
          qtyTag +
          '<strong class="stl-file-chip-name">' + escapeHtml(fname) + "</strong>" +
          (meta ? '<span class="stl-file-chip-meta tabular">' + escapeHtml(meta) + "</span>" : "") +
          "</a>"
        );
      });
      if (chips.length) {
        filesStripHtml =
          '<div class="stl-file-chips">' +
          '<span class="stl-file-chips-label">' + escapeHtml(t("partsOnPlateLabel", { n: chips.length })) + "</span>" +
          chips.join("") +
          "</div>";
      }
    }

    const warns = pf && Array.isArray(pf.warnings) ? pf.warnings.filter(Boolean) : [];
    return (
      '<div class="preview-thumb-row preview-thumb-row--rich">' +
      mediaHtml +
      '<div class="preview-thumb-meta">' +
      (pills.length ? '<div class="preflight-pill-list">' + pills.join("") + "</div>" : "") +
      filesStripHtml +
      (warns.length
        ? '<div class="preflight-warnings">' + warns.map((w) => escapeHtml(w)).join(" · ") + "</div>"
        : "") +
      "</div></div>"
    );
  }

  function renderManualDoneButton(item, isBatch = false) {
    return '<button type="button" class="btn btn--xs" data-manual-done="' + item.id +
      '" data-job-code="' + escapeHtml(item.code) + '" data-done-kind="' + (isBatch ? "batch" : item.track) + '">' +
      escapeHtml(t("btnMarkPrinted")) + "</button>";
  }

  function renderVisibilityBadge(job) {
    if (!job || !job.public_hidden) return "";
    return '<span class="pill pill--done">' + escapeHtml(t("badgeHiddenPublic")) + "</span>";
  }

  function renderVisibilityToggleButton(job, dark = false) {
    const hidden = Boolean(job && job.public_hidden);
    const cls = dark ? "btn btn--ghost-dark btn--sm" : "btn btn--xs";
    return '<button type="button" class="' + cls + '" data-toggle-public-hidden="' + job.id +
      '" data-job-code="' + escapeHtml(job.code) + '" data-next-hidden="' + (hidden ? "false" : "true") + '">' +
      escapeHtml(t(hidden ? "btnShowPublic" : "btnHidePublic")) + "</button>";
  }

  function renderNonHardwareBadge(job) {
    if (!job || !job.non_hardware) return "";
    return '<span class="pill pill--aside">' + escapeHtml(t("badgeNonHardware")) + "</span>";
  }

  function renderNonHardwareToggleButton(job) {
    const aside = Boolean(job && job.non_hardware);
    return '<button type="button" class="btn btn--xs" data-toggle-non-hardware="' + job.id +
      '" data-job-code="' + escapeHtml(job.code) + '" data-next-non-hardware="' + (aside ? "false" : "true") + '">' +
      escapeHtml(t(aside ? "btnMoveToHardware" : "btnSetAside")) + "</button>";
  }

  /* ---------- TAB 1: Batch / SLA ---------- */

  function renderSlaPoolGroups(poolJobs, slaPrinters, keyPrefix) {
    const groups = new Map();
    poolJobs.forEach((j) => {
      const resin = j.material || "Any";
      if (!groups.has(resin)) groups.set(resin, []);
      groups.get(resin).push(j);
    });

    let html = "";
    groups.forEach((list, resin) => {
      const poolId = keyPrefix + resin;
      const validIds = new Set(list.map((j) => j.id));
      if (!selectedSlaByResin.has(poolId)) {
        selectedSlaByResin.set(poolId, new Set(list.map((j) => j.id)));
      } else {
        const prev = selectedSlaByResin.get(poolId);
        const next = new Set();
        prev.forEach((id) => {
          if (validIds.has(id)) next.add(id);
        });
        selectedSlaByResin.set(poolId, next);
      }
      const checkedSet = selectedSlaByResin.get(poolId);
      const resinKey = encodeURIComponent(poolId);
      const groupStyle = keyPrefix ? ' style="border-left:5px solid var(--machines-brown);"' : "";

      html += '<div class="resin-group" data-resin-group="' + escapeHtml(resinKey) + '"' + groupStyle + ">";
      html += '<div class="resin-group-head">';
      html += '<span class="resin-group-title">' + escapeHtml(resin) + " (" + list.length + ")</span>";
      html += '<button type="button" class="btn btn--xs btn--primary" data-toggle-resin="' + escapeHtml(resinKey) + '">' + escapeHtml(t("selectAll")) + "</button>";
      html += "</div>";

      list.forEach((job) => {
        const isChecked = checkedSet.has(job.id);
        const multiStl = isMultiStlJob(job);
        const slaBadges = [];
        if (job.non_hardware) slaBadges.push(renderNonHardwareBadge(job));
        if (job.public_hidden) slaBadges.push(renderVisibilityBadge(job));
        const slaCountBadge = renderJobCountBadgeHtml(job);
        if (slaCountBadge) {
          slaBadges.push(slaCountBadge);
        }
        slaBadges.push('<span class="pill pill--tag">' + escapeHtml(job.time_bucket) + "</span>");
        const dlHtml = multiStl
          ? '<a class="btn btn--xs btn--dark" href="' + BASE + "/api/admin/jobs/" + job.id + '/files.zip" download>' + escapeHtml(t("downloadAllStlsZip")) + "</a>"
          : (job.has_file
              ? '<a class="btn btn--xs" href="' + BASE + "/api/admin/jobs/" + job.id + '/file" download>' + escapeHtml(t("downloadFile")) + "</a>"
              : '<span class="pill pill--tag">USB</span>');
        html +=
          '<div class="sla-select-row">' +
          '<input type="checkbox" data-sla-check="' + escapeHtml(resinKey) + '" value="' + job.id + '"' + (isChecked ? " checked" : "") + ">" +
          '<div style="flex:1;min-width:0;">' +
          '<div class="queue-row-top">' +
          '<div><span class="queue-code">' + escapeHtml(job.code) + '</span> <span class="queue-part">' + escapeHtml(job.part_name) + "</span></div>" +
          '<div class="queue-row-badges">' + slaBadges.join("") + "</div>" +
          "</div>" +
          '<div class="queue-sub">' +
          "<span>WeChat: <strong>" + escapeHtml(job.contact || "-") + "</strong> (" + escapeHtml(job.maker_name) + ")</span>" +
          renderSubmittedMeta(job.created_at) +
          dlHtml +
          renderManualDoneButton(job) +
          (job.has_sliced_file
            ? '<a class="btn btn--primary btn--xs btn--sliced-dl" href="' + BASE + "/api/admin/jobs/" + job.id + '/sliced" download>' + escapeHtml(t("downloadSliced")) + "</a>"
            : "") +
          renderVisibilityToggleButton(job) +
          renderNonHardwareToggleButton(job) +
          '<button type="button" class="btn btn--xs" data-cancel-job="' + job.id + '" data-job-code="' + escapeHtml(job.code) + '">' + escapeHtml(t("btnCancel")) + "</button>" +
          "</div>" +
          renderPreflightBox(job) +
          "</div>" +
          "</div>";
      });

      const { defaultId, optionsHtml } = rankPrintersForMaterial(
        slaPrinters, resin, slaSelectedPrinter.get(poolId)
      );
      slaSelectedPrinter.set(poolId, defaultId);
      const maxPoolEst = list.reduce((mx, j) => {
        const m = (j.preflight && j.preflight.est_minutes) || j.est_minutes || 0;
        return m > mx ? m : mx;
      }, 0);
      const defaultBatchMins = maxPoolEst > 0 ? Math.min(2880, Math.max(30, maxPoolEst)) : 240;
      const batchMins = slaSelectedMinutes.get(poolId) ?? defaultBatchMins;

      html += '<div class="sla-batch-toolbar">';
      html += '<div class="op-inline-controls">';
      html += '<select class="select" data-batch-printer="' + escapeHtml(resinKey) + '" aria-label="' + escapeHtml(t("selectPrinter")) + '">' + optionsHtml + "</select>";
      html += '<input type="number" class="input tabular" data-batch-mins="' + escapeHtml(resinKey) + '" value="' + escapeHtml(batchMins) + '" min="15" max="2880" step="15" aria-label="' + escapeHtml(t("durationMin")) + '">';
      html += "</div>";
      html += '<div class="op-action-row">';
      html += '<button type="button" class="btn btn--dark btn--sm" data-download-zip="' + escapeHtml(resinKey) + '">' + escapeHtml(t("downloadZip")) + "</button>";
      html += '<button type="button" class="btn btn--primary btn--sm" data-assign-batch="' + escapeHtml(resinKey) + '" data-resin-name="' + escapeHtml(resin) + '">' + escapeHtml(t("assignPlate")) + "</button>";
      html += "</div>";
      html += "</div>";
      html += "</div>";
    });
    return html;
  }

  function renderSlaTab(printers, queuedSla, activeBatches, activeJobs, readyJobs) {
    const slaPrinters = printers.filter((p) => p.track === "sla");
    const publicQueuedSla = queuedSla.filter((job) => !job.public_hidden && !job.non_hardware);
    const asideQueuedSla = queuedSla.filter((job) => !job.public_hidden && job.non_hardware);
    const hiddenQueuedSla = queuedSla.filter((job) => job.public_hidden);
    const activePoolIds = new Set([
      ...publicQueuedSla.map((job) => job.material || "Any"),
      ...asideQueuedSla.map((job) => "aside::" + (job.material || "Any")),
      ...hiddenQueuedSla.map((job) => "hidden::" + (job.material || "Any"))
    ]);
    for (const poolId of selectedSlaByResin.keys()) {
      if (!activePoolIds.has(poolId)) {
        selectedSlaByResin.delete(poolId);
        slaSelectedPrinter.delete(poolId);
        slaSelectedMinutes.delete(poolId);
      }
    }

    // 0. SLA Printers (plate empty control + status)
    if (!slaPrinters.length) {
      renderSection("slaPrintersList", '<div class="empty-box">' + escapeHtml(t("noSlaPrinters")) + "</div>");
    } else {
      const batchById = new Map(activeBatches.map((b) => [b.id, b]));
      renderSection("slaPrintersList", slaPrinters
        .map((p) => {
          const dispStatus = resinPrinterStatus(p);
          const phys = p.physical_status || p.status;
          const plateEmpty = isSlaPlateCleared(p);
          const activeBatch = p.active_batch_id ? batchById.get(p.active_batch_id) : null;
          const isBusy = dispStatus === "printing" || phys === "printing" || Boolean(p.active_batch_id);
          const clearedFmt = formatAdminDateTime(p.plate_cleared_at);
          const finishedFmt = formatAdminDateTime(p.telemetry && p.telemetry.last_print_finished_at);
          let metaLine = "";
          if (activeBatch) {
            metaLine = '<strong class="tabular">' + escapeHtml(activeBatch.code) + "</strong> · " + escapeHtml(activeBatch.resin);
          } else if (plateEmpty) {
            metaLine = '<strong class="tabular">' + escapeHtml(clearedFmt ? t("plateEmptyConfirmed", { time: clearedFmt }) : t("plateEmptyConfirmedShort")) + "</strong>";
          } else if (finishedFmt) {
            metaLine = '<span class="tabular">' + escapeHtml(t("lastPrintFinishedMeta", { time: finishedFmt })) + "</span>";
          } else if (phys === "maintenance") {
            metaLine = escapeHtml(t("statusMaintenance"));
          }
          let actions = "";
          if (!isBusy) {
            if (plateEmpty) {
              actions = '<button type="button" class="btn btn--xs" data-unconfirm-plate="' + escapeHtml(p.id) + '">' + escapeHtml(t("unmarkPlateEmpty")) + "</button>";
            } else {
              actions = '<button type="button" class="btn btn--primary btn--xs" data-confirm-plate="' + escapeHtml(p.id) + '" data-plate-track="sla">' + escapeHtml(t("markPlateEmpty")) + "</button>";
            }
          }
          return (
            '<article class="op-card">' +
            '<div class="op-card-head">' +
            "<div>" +
            '<strong class="machine-name">' + escapeHtml(p.name) + "</strong>" +
            '<div class="machine-model">' + escapeHtml(p.material || "-") + "</div>" +
            "</div>" +
            statusPill(dispStatus, p.telemetry?.estimated_end_at) +
            "</div>" +
            (metaLine ? '<div class="queue-sub">' + metaLine + "</div>" : "") +
            (actions ? '<div class="op-action-row">' + actions + "</div>" : "") +
            "</article>"
          );
        })
        .join(""));
    }

    // 1. Queued Resin Pools (public only)
    if (!publicQueuedSla.length) {
      renderSection("slaPoolList", '<div class="empty-box">' + escapeHtml(t("noSlaQueued")) + "</div>");
    } else {
      renderSection("slaPoolList", renderSlaPoolGroups(publicQueuedSla, slaPrinters, ""));
    }

    // 2. Active SLA Batches
    const allJobsMap = new Map(activeJobs.concat(readyJobs).map((j) => [j.id, j]));
    if (!activeBatches.length) {
      renderSection("slaActiveBatches", '<div class="empty-box">' + escapeHtml(t("noActiveBatches")) + "</div>");
    } else {
      renderSection("slaActiveBatches", activeBatches
        .map((batch) => {
          const printer = printers.find((p) => p.id === batch.printer_id);
          const batchJobs = (batch.job_ids || []).map((id) => allJobsMap.get(id)).filter(Boolean);
          const assigned = batch.status === "assigned";
          const stages = assigned ? [
            { id: "printing", label: t("confirmSlaStart"), cls: "btn--primary" }
          ] : [
            { id: "printing", label: t("stagePrinting"), cls: batch.status === "printing" ? "btn--dark" : "" },
            { id: "washing", label: t("stageWashing"), cls: batch.status === "washing" ? "btn--blue" : "" },
            { id: "curing", label: t("stageCuring"), cls: batch.status === "curing" ? "btn--blue" : "" },
            { id: "ready", label: t("stageReady"), cls: "btn--primary" }
          ];

          const makersHtml = batchJobs
            .map((j) => {
              const ping = t("pingStage", { maker: j.maker_name, code: j.code, part: j.part_name, stage: batch.status.toUpperCase() });
              const subTime = renderSubmittedMeta(j.created_at, false);
              return (
                '<div class="op-action-row" style="justify-content:space-between;border-top:1px solid rgba(33,33,33,0.15);padding-top:6px;">' +
                '<span><strong class="tabular">' + escapeHtml(j.code) + "</strong> " + escapeHtml(j.maker_name) + " · " + escapeHtml(j.part_name) + (subTime ? " · " + subTime : "") + (j.public_hidden ? " " + renderVisibilityBadge(j) : "") + "</span>" +
                '<button type="button" class="btn btn--xs" data-copy-text="' + escapeHtml(ping) + '">' + escapeHtml(t("copyWeChat")) + "</button>" +
                "</div>"
              );
            })
            .join("");

          return (
            '<article class="op-card">' +
            '<div class="op-card-head">' +
            "<div>" +
            '<strong class="tabular" style="font-size:17px;">' + escapeHtml(batch.code) + "</strong> · " +
            "<span>" + escapeHtml(batch.resin) + "</span>" +
            '<div class="machine-model">' + escapeHtml(printer ? printer.name : batch.printer_id) + (batch.ends_at ? " · " + formatRemaining(batch.ends_at) : "") + "</div>" +
            "</div>" +
            statusPill(batch.status, batch.ends_at) +
            "</div>" +
            (assigned ? '<p class="machine-model">' + escapeHtml(t("startInPreForm")) + "</p>" : "") +
            '<div class="stage-stepper">' +
            stages
              .map(
                (st) =>
                  '<button type="button" class="btn btn--sm ' + st.cls + '" data-batch-stage="' + batch.id + '" data-stage="' + st.id + '">' + escapeHtml(st.label) + "</button>"
              )
              .join("") +
            "</div>" +
            '<div class="op-action-row">' +
            '<a class="btn btn--xs" href="' + BASE + "/api/admin/batches/" + batch.id + '/zip" download>' + escapeHtml(t("downloadZip")) + "</a>" +
            (assigned ? renderManualDoneButton(batch, true) : "") +
            '<button type="button" class="btn btn--xs' + (assigned ? "" : " btn--danger") + '" data-batch-stage="' + batch.id + '" data-stage="' + (assigned ? "queued" : "failed") + '" data-batch-code="' + escapeHtml(batch.code) + '">' + escapeHtml(t(assigned ? "requeuePlate" : "stageFailed")) + "</button>" +
            "</div>" +
            makersHtml +
            "</article>"
          );
        })
        .join(""));
    }

    // 3. Ready SLA Pickups (public only)
    const slaReady = readyJobs.filter((j) => j.track === "sla" && !j.public_hidden);
    const hiddenSlaReady = readyJobs.filter((j) => j.track === "sla" && j.public_hidden);
    renderSection("slaReadyList", slaReady.length
      ? slaReady.map(renderReadyAdminCard).join("")
      : '<div class="empty-box">' + escapeHtml(t("noReadyJobs")) + "</div>");

    // 3b. Set-Aside Non-Hardware SLA Jobs
    syncAsideSectionToggle("sla", asideQueuedSla.length);
    renderSection("slaAsidePoolList", asideQueuedSla.length
      ? renderSlaPoolGroups(asideQueuedSla, slaPrinters, "aside::")
      : "");

    // 4. Hidden SLA Jobs (separate section)
    const hiddenSlaTotal = hiddenQueuedSla.length + hiddenSlaReady.length;
    syncHiddenSectionToggle("sla", hiddenSlaTotal);
    renderSection("slaHiddenPoolList", hiddenQueuedSla.length
      ? renderSlaPoolGroups(hiddenQueuedSla, slaPrinters, "hidden::")
      : "");
    const slaHiddenReadyEl = $("slaHiddenReadyList");
    if (slaHiddenReadyEl) slaHiddenReadyEl.hidden = !hiddenSlaReady.length;
    renderSection("slaHiddenReadyList", hiddenSlaReady.length
      ? hiddenSlaReady.map(renderReadyAdminCard).join("")
      : "");
  }

  function extractPrinterMaterials(printer) {
    const out = [];
    const seen = new Set();
    const push = (val) => {
      const clean = String(val || "").trim();
      const key = clean.toLowerCase();
      if (clean && !seen.has(key)) {
        seen.add(key);
        out.push(clean);
      }
    };
    const trays = printer && printer.telemetry && Array.isArray(printer.telemetry.ams_trays)
      ? printer.telemetry.ams_trays
      : [];
    if (trays.length) {
      trays.forEach((tr) => {
        if (!tr) return;
        const cn = String(tr.color_name || "").trim();
        const tp = String(tr.type || "").trim();
        if (cn) {
          push(!tp || tp.toUpperCase() === "PLA" ? cn : tp + " " + cn);
        } else {
          push(tp || tr.sub_brand);
        }
      });
    }
    if (!out.length && printer && printer.material) {
      String(printer.material).split(",").forEach(push);
    }
    return out;
  }

  function printerMatchesMaterials(printer, materialsList) {
    const reqs = (Array.isArray(materialsList) ? materialsList : parseMaterialList(materialsList))
      .map((m) => String(m || "").trim().toLowerCase())
      .filter((m) => m && m !== "any" && m !== "pla any");
    if (!reqs.length) return true;
    const mats = extractPrinterMaterials(printer).map((m) => m.toLowerCase());
    if (!mats.length) return false;
    return reqs.every((req) => mats.includes(req));
  }

  function printerMatchesMaterial(printer, material) {
    return printerMatchesMaterials(printer, parseMaterialList(material));
  }

  function rankPrintersForMaterial(printers, material, selectedId, preferredId) {
    const reqParts = (Array.isArray(material) ? material : parseMaterialList(material)).filter((m) => {
      const low = String(m || "").trim().toLowerCase();
      return low && low !== "any" && low !== "pla any";
    });
    const list = printers.map((p) => {
      const pMatsLower = extractPrinterMaterials(p).map((m) => m.toLowerCase());
      const missing = reqParts.filter((r) => !pMatsLower.includes(r.toLowerCase()));
      const match = missing.length === 0;
      const isFree = p.status === "free" && (!p.requires_plate_confirmation || p.plate_cleared_at);
      return { printer: p, match, missing, isFree };
    });
    list.sort((a, b) => {
      const score = (x) => (x.match && x.isFree ? 3 : x.match ? 2 : x.isFree ? 1 : 0);
      return score(b) - score(a);
    });
    const chosenId = selectedId ?? preferredId;
    const chosen = list.find((entry) => entry.printer.id === chosenId);
    const defaultId = chosen?.printer.id || (selectedId === undefined ? list[0]?.printer.id : "") || "";
    const placeholder = '<option value="" disabled selected>' + escapeHtml(t("selectPrinter")) + "</option>";
    const optionsHtml = (defaultId ? "" : placeholder) + list
          .map(({ printer: p, match, missing }) => {
            const sel = p.id === defaultId ? " selected" : "";
            const prefix = match ? "✓ " : "";
            const suffix = !match && missing.length ? " · " + t("noMissingPrefix") + missing.join(", ") : "";
            const status = p.track === "sla" ? resinPrinterStatus(p) : p.status;
            let label = status.toUpperCase();
            if (status === "check_printer") label = t("statusCheckPrinter");
            if (status === "free" && p.requires_plate_confirmation && !p.plate_cleared_at) {
              label = t("confirmPlateClear");
            }
            return (
              '<option value="' + escapeHtml(p.id) + '"' + sel + ">" +
              escapeHtml(prefix + p.name + " [" + label + suffix + "]") +
              "</option>"
            );
          })
          .join("");
    return { defaultId, optionsHtml };
  }

  /* ---------- TAB 2: FDM Queue ---------- */

  function renderFdmDownloads(job) {
    const multiStl = isMultiStlJob(job);
    const fdmDownloadHtml = multiStl
      ? '<a class="btn btn--xs btn--dark" href="' + BASE + "/api/admin/jobs/" + job.id + '/files.zip" download>' + escapeHtml(t("downloadAllStlsZip")) + "</a>"
      : ((job.has_file
          ? '<a class="btn btn--xs" href="' + BASE + "/api/admin/jobs/" + job.id + '/file" download>' + escapeHtml(job.has_secondary_file ? t("downloadFile1") : t("downloadFile")) + "</a>"
          : '<span class="pill pill--tag">USB / SD</span>') +
        (job.has_secondary_file
          ? '<a class="btn btn--xs" href="' + BASE + "/api/admin/jobs/" + job.id + '/file2" download>' + escapeHtml(t("downloadFile2")) + "</a>"
          : ""));
    return fdmDownloadHtml +
      (job.has_sliced_file
        ? '<a class="btn btn--primary btn--xs btn--sliced-dl" href="' + BASE + "/api/admin/jobs/" + job.id + '/sliced" download>' + escapeHtml(t("downloadSliced")) + "</a>"
        : "");
  }

  function renderFdmTab(printers, activeJobs, queuedFdm, readyJobs) {
    const fdmPrinters = printers.filter((p) => p.track !== "sla");
    const activeJobMap = new Map(activeJobs.map((j) => [j.id, j]));
    const queuedIds = new Set(queuedFdm.map((job) => job.id));
    for (const id of fdmSelectedPrinter.keys()) {
      if (!queuedIds.has(id)) {
        fdmSelectedPrinter.delete(id);
        fdmSelectedEta.delete(id);
      }
    }

    if (!fdmPrinters.length) {
      renderSection("fdmPrintersList", '<div class="empty-box">' + escapeHtml(t("noFdmPrinters")) + "</div>");
    } else {
      renderSection("fdmPrintersList", fdmPrinters
        .map((p) => {
          const job = p.active_job_id ? activeJobMap.get(p.active_job_id) : null;
          const assigned = job?.status === "assigned";
          const physicalStatus = p.physical_status || p.status;
          const deviceJob = physicalStatus === "printing" && p.telemetry?.subtask_name;
          const canConfirmPlate = p.requires_plate_confirmation && !p.plate_cleared_at && !p.active_job_id &&
            ["free", "done_clear_bed"].includes(physicalStatus);
          let jobActions = "";
          if (job) {
            const telemetryAge = nowMs() - Date.parse(p.telemetry_updated_at || "");
            const hardwareRunning = p.requires_plate_confirmation && telemetryAge <= 5 * 60 * 1000 &&
              ["bambu_cloud", "bambu_lan"].includes(p.telemetry?.source) && p.telemetry.job_code === job.code &&
              ["PREPARE", "RUNNING", "PAUSE"].includes(p.telemetry.gcode_state);
            const requeue = '<button type="button" class="btn btn--xs" data-job-status="' + job.id + '" data-status="queued">' + escapeHtml(t("btnRequeue")) + "</button>";
            if (hardwareRunning) {
              jobActions = '<span class="machine-model">' + escapeHtml(t("waitForPrinter")) + "</span>";
            } else if (assigned) {
              jobActions = renderFdmDownloads(job) + requeue +
                '<button type="button" class="btn btn--xs" data-cancel-job="' + job.id + '" data-job-code="' + escapeHtml(job.code) + '">' + escapeHtml(t("btnCancel")) + "</button>";
            } else {
              jobActions = '<button type="button" class="btn btn--xs btn--primary" data-job-status="' + job.id + '" data-status="ready">' + escapeHtml(t("btnMarkDone")) + "</button>" +
                requeue + '<button type="button" class="btn btn--xs btn--danger" data-job-status="' + job.id + '" data-status="failed">' + escapeHtml(t("btnFail")) + "</button>";
            }
            if (assigned && !hardwareRunning && !["sending", "submitted", "verify"].includes(job.cloud_start_status)) {
              jobActions += renderManualDoneButton(job);
            }
            jobActions += renderVisibilityToggleButton(job);
          }
          return (
            '<article class="op-card">' +
            '<div class="op-card-head">' +
            "<div>" +
            '<strong class="machine-name">' + escapeHtml(p.name) + "</strong>" +
            '<div class="machine-model">' + escapeHtml(p.material || "-") + "</div>" +
            "</div>" +
            statusPill(p.status, p.ends_at) +
            "</div>" +
            '<div class="queue-sub">' +
            (job
              ? '<span><strong class="tabular">' + escapeHtml(job.code) + "</strong> " + escapeHtml(job.maker_name + " · " + job.part_name) + (job.public_hidden ? " " + renderVisibilityBadge(job) : "") + "</span>" + renderSubmittedMeta(job.created_at)
              : escapeHtml(p.active_maker || deviceJob || "")) +
            "</div>" +
            (assigned ? '<div class="queue-sub">' + escapeHtml(t("sendInBambuStudio", { code: job.code })) + "</div>" : "") +
            (p.plate_cleared_at ? '<div class="queue-sub">' + escapeHtml(t("plateClearConfirmed")) + "</div>" : "") +
            '<div class="op-action-row">' +
            (p.status === "printing"
              ? '<button type="button" class="btn btn--xs btn--dark" data-extend-printer="' + escapeHtml(p.id) + '">' + escapeHtml(t("btnExtend30")) + "</button>"
              : "") +
            jobActions +
            (canConfirmPlate
              ? '<button type="button" class="btn btn--primary btn--xs" data-confirm-plate="' + escapeHtml(p.id) + '">' + escapeHtml(t("confirmPlateClear")) + "</button>"
              : "") +
            (!p.requires_plate_confirmation && physicalStatus === "done_clear_bed"
              ? '<button type="button" class="btn btn--xs btn--brown" data-clear-printer="' + escapeHtml(p.id) + '">' + escapeHtml(t("btnClearBed")) + "</button>"
              : "") +
            "</div>" +
            "</article>"
          );
        })
        .join(""));
    }

    const baseEtaPresets = [
      { min: 30, label: "30m" },
      { min: 60, label: "1h" },
      { min: 120, label: "2h" },
      { min: 180, label: "3h" },
      { min: 360, label: "6h" }
    ];
    const renderFdmJobCard = (job, posLabel) => {
      const pf = job.preflight || null;
      const jobEst = (pf && pf.est_minutes) || job.est_minutes || 90;
      const defaultEta = fdmSelectedEta.get(job.id) || jobEst;
      const hasExactPreset = baseEtaPresets.some((pr) => pr.min === Number(jobEst));
      const etaPresets = hasExactPreset
        ? baseEtaPresets
        : [{ min: Number(jobEst), label: (pf && pf.sliced ? "" : "~") + formatMinutesShort(jobEst) }].concat(baseEtaPresets);
      if (!etaPresets.some((preset) => preset.min === Number(defaultEta))) {
        etaPresets.unshift({ min: Number(defaultEta), label: formatMinutesShort(defaultEta) });
      }
      const { defaultId, optionsHtml } = rankPrintersForMaterial(
        fdmPrinters, getJobMaterials(job), fdmSelectedPrinter.get(job.id), job.preferred_printer_id
      );
      fdmSelectedPrinter.set(job.id, defaultId);
      const headBadges = [];
      if (job.non_hardware) headBadges.push(renderNonHardwareBadge(job));
      if (job.public_hidden) headBadges.push(renderVisibilityBadge(job));
      const fdmCountBadge = renderJobCountBadgeHtml(job);
      if (fdmCountBadge) {
        headBadges.push(fdmCountBadge);
      }
      const dualBadgeHead = renderDualBadgeHtml(job);
      if (dualBadgeHead) headBadges.push(dualBadgeHead);
      headBadges.push('<span class="pill pill--tag">' + escapeHtml(job.time_bucket) + "</span>");
      const cardStyle = job.public_hidden
        ? ' style="border-left:5px solid var(--machines-brown);"'
        : (job.non_hardware ? ' style="border-left:5px solid var(--alert-red);"' : "");

      return (
        '<article class="op-card" data-fdm-job-card="' + job.id + '"' + cardStyle + ">" +
        '<div class="op-card-head">' +
        '<div><span class="queue-pos">' + escapeHtml(posLabel) + '</span> <strong class="queue-code">' + escapeHtml(job.code) + '</strong> <span class="queue-part">' + escapeHtml(job.part_name) + "</span></div>" +
        '<div class="queue-row-badges">' + headBadges.join("") + "</div>" +
        "</div>" +
        '<div class="queue-sub">' +
        "<span>WeChat: <strong>" + escapeHtml(job.contact || "-") + "</strong> (" + escapeHtml(job.maker_name) + ")</span>" +
        renderSubmittedMeta(job.created_at) +
        renderJobMaterialSwatches(job) +
        (job.notes ? "<span>" + escapeHtml(job.notes) + "</span>" : "") +
        "</div>" +
        renderPreflightBox(job) +
        '<div class="chip-row">' +
        etaPresets
          .map((pr) => {
            const active = Number(defaultEta) === pr.min ? " is-active" : "";
            return '<button type="button" class="chip tabular' + active + '" data-fdm-eta="' + job.id + '" data-mins="' + pr.min + '">' + escapeHtml(pr.label) + "</button>";
          })
          .join("") +
        "</div>" +
        '<div class="op-inline-controls">' +
        '<select class="select" data-fdm-printer="' + job.id + '" aria-label="' + escapeHtml(t("selectPrinter")) + '">' + optionsHtml + "</select>" +
        '<button type="button" class="btn btn--primary btn--sm" data-start-fdm="' + job.id + '">' + escapeHtml(t("btnStart")) + "</button>" +
        "</div>" +
        '<div class="op-action-row">' +
        renderFdmDownloads(job) +
        renderManualDoneButton(job) +
        renderVisibilityToggleButton(job) +
        renderNonHardwareToggleButton(job) +
        '<button type="button" class="btn btn--xs" data-cancel-job="' + job.id + '" data-job-code="' + escapeHtml(job.code) + '">' + escapeHtml(t("btnCancel")) + "</button>" +
        "</div>" +
        "</article>"
      );
    };

    const publicQueuedFdm = queuedFdm.filter((j) => !j.public_hidden && !j.non_hardware);
    const asideQueuedFdm = queuedFdm.filter((j) => !j.public_hidden && j.non_hardware);
    const hiddenQueuedFdm = queuedFdm.filter((j) => j.public_hidden);
    const fdmQueuedCountEl = $("fdmQueuedCount");
    if (fdmQueuedCountEl) fdmQueuedCountEl.textContent = String(publicQueuedFdm.length);

    if (!publicQueuedFdm.length) {
      renderSection("fdmQueuedList", '<div class="empty-box">' + escapeHtml(t("noFdmQueued")) + "</div>");
    } else {
      renderSection("fdmQueuedList", publicQueuedFdm.map((job, idx) => renderFdmJobCard(job, "#" + (idx + 1))).join(""));
    }

    const fdmReady = readyJobs.filter((j) => j.track !== "sla" && !j.public_hidden);
    const hiddenFdmReady = readyJobs.filter((j) => j.track !== "sla" && j.public_hidden);
    const fdmReadyCountEl = $("fdmReadyCount");
    if (fdmReadyCountEl) fdmReadyCountEl.textContent = String(fdmReady.length);
    renderSection("fdmReadyList", fdmReady.length
      ? fdmReady.map(renderReadyAdminCard).join("")
      : '<div class="empty-box">' + escapeHtml(t("noReadyJobs")) + "</div>");

    syncAsideSectionToggle("fdm", asideQueuedFdm.length);
    renderSection("fdmAsideList", asideQueuedFdm.length
      ? asideQueuedFdm.map((job, idx) => renderFdmJobCard(job, "A" + (idx + 1))).join("")
      : "");

    const hiddenFdmTotal = hiddenQueuedFdm.length + hiddenFdmReady.length;
    syncHiddenSectionToggle("fdm", hiddenFdmTotal);
    renderSection("fdmHiddenList", hiddenQueuedFdm.length
      ? hiddenQueuedFdm.map((job, idx) => renderFdmJobCard(job, "H" + (idx + 1))).join("")
      : "");
    const fdmHiddenReadyEl = $("fdmHiddenReadyList");
    if (fdmHiddenReadyEl) fdmHiddenReadyEl.hidden = !hiddenFdmReady.length;
    renderSection("fdmHiddenReadyList", hiddenFdmReady.length
      ? hiddenFdmReady.map(renderReadyAdminCard).join("")
      : "");
  }

  function renderReadyAdminCard(job) {
    const ping = t("pingReady", { maker: job.maker_name, code: job.code, part: job.part_name });
    return (
      '<article class="op-card op-card--dark">' +
      '<div class="op-card-head">' +
      '<div><span class="pickup-code">' + escapeHtml(job.code) + '</span> <strong>' + escapeHtml(job.part_name) + "</strong></div>" +
      '<div class="queue-row-badges">' + renderVisibilityBadge(job) + '<span class="pill pill--ready">' + escapeHtml(job.track === "sla" ? "SLA" : "FDM") + "</span></div>" +
      "</div>" +
      '<div class="pickup-meta">' +
      "<span>" + escapeHtml(job.maker_name) + " (" + escapeHtml(job.contact) + ")</span>" +
      renderSubmittedMeta(job.created_at) +
      renderJobMaterialSwatches(job) +
      "</div>" +
      renderPreflightBox(job) +
      '<div class="op-action-row">' +
      '<button type="button" class="btn btn--primary btn--sm" data-copy-text="' + escapeHtml(ping) + '">' + escapeHtml(t("copyWeChat")) + "</button>" +
      renderVisibilityToggleButton(job, true) +
      '<button type="button" class="btn btn--ghost-dark btn--sm" data-job-status="' + job.id + '" data-status="picked_up">' + escapeHtml(t("markPickedUp")) + "</button>" +
      "</div>" +
      "</article>"
    );
  }

  /* ---------- TAB 3: Fleet & Settings ---------- */

  function renderFleetTab(settings, printers) {
    const isOpen = settings.intake_open !== false;
    const reqCode = settings.require_station_code !== false;

    renderSection("settingsPanel",
      '<div class="switch-row">' +
      '<div><strong>' + escapeHtml(t("intakeLabel")) + "</strong> " +
      '<span class="pill ' + (isOpen ? "pill--free" : "pill--failed") + '">' + escapeHtml(isOpen ? t("intakeOpen") : t("intakePaused")) + "</span></div>" +
      '<button type="button" class="btn btn--sm ' + (isOpen ? "btn--danger" : "btn--primary") + '" id="toggleIntakeBtn">' +
      escapeHtml(isOpen ? t("togglePause") : t("toggleOpen")) +
      "</button>" +
      "</div>" +
      '<form id="settingsForm" class="settings-grid" novalidate>' +
      '<label class="field">' +
      '<span class="field-label">' + escapeHtml(t("codeLabel")) + "</span>" +
      '<input type="text" id="setStationCode" class="input tabular" value="' + escapeHtml(settings.station_code || "") + '" maxlength="8">' +
      "</label>" +
      '<label class="field">' +
      '<span class="field-label">' + escapeHtml(t("capLabel")) + "</span>" +
      '<input type="number" id="setDaytimeCap" class="input tabular" value="' + escapeHtml(settings.daytime_cap_hours || 3) + '" min="1" max="24">' +
      "</label>" +
      '<label class="field" style="grid-column: 1 / -1;">' +
      '<span class="field-label">' + escapeHtml(t("announcementLabel")) + "</span>" +
      '<input type="text" id="setAnnouncement" class="input" value="' + escapeHtml(settings.announcement || "") + '" maxlength="200">' +
      "</label>" +
      '<label class="check-box" style="grid-column: 1 / -1;">' +
      '<input type="checkbox" id="setRequireCode"' + (reqCode ? " checked" : "") + ">" +
      "<span>" + escapeHtml(t("requireCodeLabel")) + "</span>" +
      "</label>" +
      '<div style="grid-column: 1 / -1;">' +
      '<button type="submit" class="btn btn--primary btn--sm">' + escapeHtml(t("saveSettings")) + "</button>" +
      "</div>" +
      "</form>");

    const FDM_COLORS = [
      ["Green", "#00864b"],
      ["Blue", "#2453cc"],
      ["Black", "#222326"],
      ["White", "#ffffff"],
      ["Purple", "#7354bd"],
      ["Yellow", "#f5ce19"],
      ["Red", "#d62828"],
      ["Orange", "#f58a00"],
      ["Grey", "#81858b"],
      ["Silver", "#b5bac2"],
      ["Pink", "#e05a9a"],
      ["Brown", "#795e4b"],
      ["Cyan", "#0097a7"],
      ["Gold", "#d4a22a"]
    ];
    const SLA_RESINS = [
      ["Alpha Clear V1", "repeating-linear-gradient(135deg, #fff 0 3px, #dce4e9 3px 6px)"],
      ["Alpha Grey V1", "#81858b"],
      ["Alpha White V1", "#ffffff"],
      ["Grey V5", "#81858b"],
      ["Clear", "repeating-linear-gradient(135deg, #fff 0 3px, #dce4e9 3px 6px)"],
      ["Tough 2000", "#5d6269"],
      ["Draft", "#9da3aa"]
    ];
    const swatchMap = new Map(
      FDM_COLORS.concat(SLA_RESINS).map(([name, bg]) => [name.toLowerCase(), bg])
    );
    const swatchFor = (val) => {
      const key = String(val || "").trim().toLowerCase();
      if (!key) return "transparent";
      if (swatchMap.has(key)) return swatchMap.get(key);
      for (const tok of key.split(/[\s/+_-]+/)) {
        if (swatchMap.has(tok)) return swatchMap.get(tok);
      }
      return "#e5e1d6";
    };

    const renderMaterialEditor = (p) => {
      if (p.track === "sla") {
        const cur = String(p.material || "").trim();
        const isKnown = SLA_RESINS.some(([name]) => name.toLowerCase() === cur.toLowerCase());
        const matchedName = isKnown
          ? SLA_RESINS.find(([name]) => name.toLowerCase() === cur.toLowerCase())[0]
          : "";
        const selectVal = !cur ? "" : (isKnown ? matchedName : "__custom__");
        const resinOpts =
          '<option value="">' + escapeHtml(t("slotEmpty")) + "</option>" +
          SLA_RESINS.map(([name]) =>
            '<option value="' + escapeHtml(name) + '"' + (selectVal === name ? " selected" : "") + ">" + escapeHtml(name) + "</option>"
          ).join("") +
          '<option value="__custom__"' + (selectVal === "__custom__" ? " selected" : "") + ">" + escapeHtml(t("customOption")) + "</option>";
        return (
          '<div class="field"><span class="field-label">' + escapeHtml(t("resinLoadedLabel")) + "</span>" +
          '<div class="sla-resin-row">' +
          '<span class="ams-slot-swatch" data-swatch-preview style="background:' + swatchFor(cur) + '"></span>' +
          '<select class="select" name="sla_resin" data-sla-resin>' + resinOpts + "</select>" +
          "</div>" +
          '<input type="text" name="sla_resin_custom" data-sla-resin-custom class="input" value="' + escapeHtml(selectVal === "__custom__" ? cur : "") +
          '" placeholder="' + escapeHtml(t("customMaterialPlaceholder")) + '"' + (selectVal === "__custom__" ? "" : " hidden") + ">" +
          "</div>"
        );
      }

      const currentSlots = String(p.material || "")
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean);
      const slotHtml = [0, 1, 2, 3].map((idx) => {
        const raw = currentSlots[idx] || "";
        const matched = FDM_COLORS.find(([name]) => name.toLowerCase() === raw.toLowerCase());
        const curVal = matched ? matched[0] : raw;
        const extraOpt = curVal && !matched
          ? '<option value="' + escapeHtml(curVal) + '" selected>' + escapeHtml(curVal) + "</option>"
          : "";
        const colorOpts =
          '<option value="">' + escapeHtml(t("slotEmpty")) + "</option>" +
          FDM_COLORS.map(([name]) =>
            '<option value="' + escapeHtml(name) + '"' + (curVal === name ? " selected" : "") + ">" + escapeHtml(name) + "</option>"
          ).join("") +
          extraOpt;
        return (
          '<label class="ams-slot-item">' +
          '<span class="ams-slot-label">' + escapeHtml(t("slotLabel", { n: idx + 1 })) + "</span>" +
          '<span class="ams-slot-control">' +
          '<span class="ams-slot-swatch" data-swatch-preview style="background:' + swatchFor(curVal) + '"></span>' +
          '<select class="select select--compact" name="ams_slot_' + idx + '" data-ams-slot="' + idx + '">' + colorOpts + "</select>" +
          "</span></label>"
        );
      }).join("");
      return (
        '<div class="field"><span class="field-label">' + escapeHtml(t("amsSlotsLabel")) + "</span>" +
        '<div class="ams-slot-grid">' + slotHtml + "</div>" +
        "</div>"
      );
    };

    const renderFleetSnapshot = (p) => {
      if (!p || !p.has_snapshot) return "";
      const ts = p.snapshot_updated_at || "";
      const kind = p.snapshot_kind || "live";
      const updatedMs = ts ? Date.parse(ts) : NaN;
      const ageMin = Number.isFinite(updatedMs) ? Math.floor(Math.max(0, Date.now() - updatedMs) / 60000) : NaN;
      const isPostPrint = kind === "post_print";
      const isFresh = !isPostPrint && Number.isFinite(ageMin) && ageMin <= 2;
      let label = "CAM";
      if (isPostPrint) {
        const d = Number.isFinite(updatedMs) ? new Date(updatedMs) : null;
        const stamp = d
          ? d.getDate() + " " + ["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"][d.getMonth()] +
            ", " + String(d.getHours()).padStart(2, "0") + ":" + String(d.getMinutes()).padStart(2, "0")
          : "";
        label = stamp ? "LAST PRINT · " + stamp : "LAST PRINT";
      } else if (Number.isFinite(ageMin)) {
        if (ageMin < 1) label = "CAM · LIVE";
        else if (ageMin < 60) label = "CAM · " + ageMin + "M AGO";
        else label = "CAM · " + Math.floor(ageMin / 60) + "H AGO";
      }
      const pillCls = isPostPrint
        ? "cam-pill cam-pill--postprint"
        : (isFresh ? "cam-pill" : "cam-pill cam-pill--stale");
      const dot = isFresh ? '<span class="cam-pill-dot" aria-hidden="true"></span>' : "";
      const src = BASE + "/api/printers/" + encodeURIComponent(p.id) + "/snapshot?t=" + encodeURIComponent(ts);
      return (
        '<a class="cam-frame admin-cam-frame" href="' + escapeHtml(src) + '" target="_blank" rel="noopener">' +
        '<img src="' + escapeHtml(src) + '" decoding="async" alt="' + escapeHtml(p.name) + ' camera">' +
        '<span class="cam-expand-badge" aria-hidden="true">⤢</span>' +
        '<span class="' + pillCls + '">' + dot + escapeHtml(label) + "</span>" +
        "</a>"
      );
    };

    const statuses = ["free", "printing", "done_clear_bed", "washing", "curing", "maintenance"];
    renderSection("fleetEditList", printers
      .map((p) => {
        const opts = statuses
          .map((s) => '<option value="' + s + '"' + ((p.physical_status || p.status) === s ? " selected" : "") + ">" + escapeHtml(s.toUpperCase()) + "</option>")
          .join("");
        return (
          '<form class="op-card" data-printer-form="' + escapeHtml(p.id) + '" data-printer-track="' + escapeHtml(p.track) + '">' +
          '<div class="op-card-head">' +
          '<div><strong class="machine-name">' + escapeHtml(p.name) + '</strong><div class="machine-model">' + escapeHtml(p.model + " · " + p.track.toUpperCase()) + "</div></div>" +
          (p.track === "sla" ? statusPill(resinPrinterStatus(p), p.telemetry?.estimated_end_at) : statusPill(p.status, p.ends_at)) +
          "</div>" +
          renderFleetSnapshot(p) +
          renderMaterialEditor(p) +
          '<label class="field"><span class="field-label">' + escapeHtml(t(p.track === "sla" ? "stationStatusLabel" : "statusLabel")) + '</span><select name="status" class="select">' + opts + "</select></label>" +
          '<label class="field"><span class="field-label">' + escapeHtml(t("notesLabel")) + '</span><input type="text" name="notes" class="input" value="' + escapeHtml(p.notes || "") + '"></label>' +
          (p.track === "sla" && isSlaPlateCleared(p)
            ? '<div class="queue-sub"><strong class="tabular">' + escapeHtml(formatAdminDateTime(p.plate_cleared_at) ? t("plateEmptyConfirmed", { time: formatAdminDateTime(p.plate_cleared_at) }) : t("plateEmptyConfirmedShort")) + "</strong></div>"
            : "") +
          '<div class="op-action-row">' +
          '<button type="submit" class="btn btn--primary btn--sm">' + escapeHtml(t("btnSave")) + "</button>" +
          (p.track === "sla" && resinPrinterStatus(p) !== "printing" && !p.active_batch_id
            ? (isSlaPlateCleared(p)
                ? '<button type="button" class="btn btn--sm" data-unconfirm-plate="' + escapeHtml(p.id) + '">' + escapeHtml(t("unmarkPlateEmpty")) + "</button>"
                : '<button type="button" class="btn btn--sm" data-confirm-plate="' + escapeHtml(p.id) + '" data-plate-track="sla">' + escapeHtml(t("markPlateEmpty")) + "</button>")
            : "") +
          '<button type="button" class="btn btn--danger btn--sm" data-delete-printer="' + escapeHtml(p.id) + '" data-printer-name="' + escapeHtml(p.name) + '">' + escapeHtml(t("btnDelete")) + "</button>" +
          "</div>" +
          "</form>"
        );
      })
      .join(""));
  }

  /* ---------- TAB 4: Issues & Log ---------- */

  function renderIssuesTab(openIssues, history, printers) {
    const pMap = new Map(printers.map((p) => [p.id, p]));
    if (!openIssues.length) {
      renderSection("issuesList", '<div class="empty-box">' + escapeHtml(t("noIssues")) + "</div>");
    } else {
      renderSection("issuesList", openIssues
        .map((iss) => {
          const p = pMap.get(iss.printer_id);
          return (
            '<article class="op-card">' +
            '<div class="op-card-head">' +
            '<div><strong>' + escapeHtml(p ? p.name : iss.printer_id) + "</strong>" + (iss.job_code ? " · " + escapeHtml(iss.job_code) : "") + "</div>" +
            '<span class="pill pill--failed">OPEN</span>' +
            "</div>" +
            "<div>" + escapeHtml(iss.reason) + "</div>" +
            '<div class="queue-sub"><span>' + escapeHtml(iss.reporter) + "</span>" + (formatAdminDateTime(iss.created_at) ? '<span class="meta-sep">·</span><span class="tabular" title="' + escapeHtml(formatAdminFullDateTime(iss.created_at)) + '">' + escapeHtml(formatAdminDateTime(iss.created_at)) + "</span>" : "") + "</div>" +
            '<div><button type="button" class="btn btn--primary btn--sm" data-resolve-issue="' + iss.id + '">' + escapeHtml(t("btnResolve")) + "</button></div>" +
            "</article>"
          );
        })
        .join(""));
    }

    if (!history.length) {
      renderSection("historyList", '<div class="empty-box">' + escapeHtml(t("noHistory")) + "</div>");
    } else {
      renderSection("historyList",
        '<ul class="queue-list">' +
        history
          .slice(0, 30)
          .map((j) => {
            return (
              '<li class="queue-row">' +
              '<div class="queue-row-top">' +
              '<div><span class="queue-code">' + escapeHtml(j.code) + '</span> <span class="queue-part">' + escapeHtml(j.part_name) + "</span></div>" +
              '<div class="queue-row-badges">' + renderVisibilityBadge(j) + statusPill(j.status) + "</div>" +
              "</div>" +
              '<div class="queue-sub">' +
              "<span>" + escapeHtml(j.maker_name) + "</span>" +
              renderJobMaterialSwatches(j) +
              renderSubmittedMeta(j.created_at) +
              renderUpdatedMeta(j.created_at, j.updated_at) +
              (["failed", "cancelled"].includes(j.status) ? renderManualDoneButton(j) : "") +
              "</div>" +
              "</li>"
            );
          })
          .join("") +
        "</ul>");
    }
  }

  /* ---------- TAB 5: Archived Prints ---------- */

  function isoSortMs(iso) {
    const d = parseUtcIso(iso);
    return d ? d.getTime() : 0;
  }

  function renderArchiveDownloads(job) {
    const multiStl = isMultiStlJob(job);
    const parts = [];
    if (multiStl) {
      parts.push('<a class="btn btn--xs btn--dark" href="' + BASE + "/api/admin/jobs/" + job.id + '/files.zip" download>' + escapeHtml(t("downloadAllStlsZip")) + "</a>");
    } else if (job.has_file) {
      parts.push('<a class="btn btn--xs" href="' + BASE + "/api/admin/jobs/" + job.id + '/file" download>' + escapeHtml(job.has_secondary_file ? t("downloadFile1") : t("downloadFile")) + "</a>");
      if (job.has_secondary_file) {
        parts.push('<a class="btn btn--xs" href="' + BASE + "/api/admin/jobs/" + job.id + '/file2" download>' + escapeHtml(t("downloadFile2")) + "</a>");
      }
    }
    if (job.has_sliced_file) {
      parts.push('<a class="btn btn--primary btn--xs btn--sliced-dl" href="' + BASE + "/api/admin/jobs/" + job.id + '/sliced" download>' + escapeHtml(t("downloadSliced")) + "</a>");
    }
    if (!parts.length && job.file_name) {
      parts.push('<span class="archive-file-purged">' + escapeHtml(t("filesPurgedTag")) + "</span>");
    }
    return parts.join("");
  }

  function renderArchivePreflightBrief(job) {
    const pf = job.preflight || null;
    if (!pf) return "";
    const bits = [];
    if (Array.isArray(pf.dimensions_mm) && pf.dimensions_mm.length === 3) {
      bits.push(pf.dimensions_mm.map((v) => Number(v).toFixed(0)).join("×") + "mm");
    }
    if (pf.est_minutes) {
      bits.push((pf.sliced ? "" : "~") + formatMinutesShort(pf.est_minutes));
    }
    if (pf.weight_g != null) {
      bits.push((pf.sliced ? "" : "~") + pf.weight_g + "g");
    } else if (pf.volume_ml != null) {
      bits.push("~" + pf.volume_ml + " mL");
    }
    if (!bits.length) return "";
    return '<span class="meta-sep">·</span><span class="tabular">' + escapeHtml(bits.join(" · ")) + "</span>";
  }

  function renderArchiveTimeline(job) {
    const segs = [];
    const subFmt = formatAdminDateTime(job.created_at);
    if (subFmt) {
      segs.push('<span class="tabular" title="' + escapeHtml(formatAdminFullDateTime(job.created_at)) + '">' + escapeHtml(t("submittedAt", { time: subFmt })) + "</span>");
    }
    const compFmt = formatAdminDateTime(job.completed_at);
    if (compFmt) {
      segs.push('<span class="tabular" title="' + escapeHtml(formatAdminFullDateTime(job.completed_at)) + '">' + escapeHtml(t("printedAt", { time: compFmt })) + "</span>");
    }
    const updFmt = formatAdminDateTime(job.updated_at);
    if (updFmt && (updFmt !== compFmt || !compFmt)) {
      segs.push('<span class="tabular" title="' + escapeHtml(formatAdminFullDateTime(job.updated_at)) + '">' + escapeHtml(t("archivedAt", { time: updFmt })) + "</span>");
    }
    if (!segs.length) return "";
    return '<div class="queue-sub archive-timeline">' + segs.join('<span class="meta-sep">·</span>') + "</div>";
  }

  function getFilteredSortedArchive() {
    const list = Array.isArray(archiveJobs) ? archiveJobs : [];
    const q = archiveQuery.trim().toLowerCase();
    const filtered = list.filter((j) => {
      if (archiveStatus !== "all" && j.status !== archiveStatus) return false;
      if (archiveTrack !== "all" && j.track !== archiveTrack) return false;
      if (q) {
        const hay = [
          j.code,
          j.maker_name,
          j.contact,
          j.part_name,
          j.material,
          j.secondary_material,
          j.notes,
          j.file_name
        ].join(" ").toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    filtered.sort((a, b) => {
      if (archiveSort === "archived_asc") {
        return (isoSortMs(a.updated_at) - isoSortMs(b.updated_at)) || (a.id - b.id);
      }
      if (archiveSort === "completed_desc") {
        const ta = isoSortMs(a.completed_at || a.updated_at || a.created_at);
        const tb = isoSortMs(b.completed_at || b.updated_at || b.created_at);
        return (tb - ta) || (b.id - a.id);
      }
      if (archiveSort === "completed_asc") {
        const ta = isoSortMs(a.completed_at || a.updated_at || a.created_at);
        const tb = isoSortMs(b.completed_at || b.updated_at || b.created_at);
        return (ta - tb) || (a.id - b.id);
      }
      if (archiveSort === "code_desc") {
        return b.id - a.id;
      }
      if (archiveSort === "code_asc") {
        return a.id - b.id;
      }
      // Default: archived_desc
      return (isoSortMs(b.updated_at) - isoSortMs(a.updated_at)) || (b.id - a.id);
    });
    return filtered;
  }

  function renderArchiveRow(job, orderNum) {
    const badges = [];
    if (job.public_hidden) badges.push(renderVisibilityBadge(job));
    badges.push('<span class="pill pill--tag">' + escapeHtml(job.track === "sla" ? "SLA" : "FDM") + "</span>");
    const countBadge = renderJobCountBadgeHtml(job);
    if (countBadge) badges.push(countBadge);
    const dualBadge = renderDualBadgeHtml(job);
    if (dualBadge) badges.push(dualBadge);
    badges.push(statusPill(job.status));

    const thumbHtml = job.has_preview
      ? '<a class="archive-thumb-link" href="' + BASE + "/api/jobs/" + job.id + "/preview?bg=w&v=" + encodeURIComponent(job.updated_at || "") + '" target="_blank" rel="noopener">' +
        '<img class="queue-preview archive-thumb" loading="lazy" decoding="async" src="' + BASE + "/api/jobs/" + job.id + "/preview?bg=w&v=" + encodeURIComponent(job.updated_at || "") + '" alt="' + escapeHtml(job.part_name) + '">' +
        "</a>"
      : "";

    const makerMeta = job.contact
      ? "<span><strong>" + escapeHtml(job.maker_name) + "</strong> (" + escapeHtml(job.contact) + ")</span>"
      : "<span><strong>" + escapeHtml(job.maker_name) + "</strong></span>";

    const actions = [];
    const dlHtml = renderArchiveDownloads(job);
    if (dlHtml) actions.push(dlHtml);
    if (job.contact) {
      actions.push('<button type="button" class="btn btn--xs" data-copy-text="' + escapeHtml(job.contact) + '">' + escapeHtml(t("copyWeChatId")) + "</button>");
    }
    if (job.has_file || job.delivery_mode !== "upload") {
      actions.push(
        '<button type="button" class="btn btn--xs btn--primary" data-requeue-archive="' + job.id +
        '" data-job-code="' + escapeHtml(job.code) +
        '" data-part-name="' + escapeHtml(job.part_name) + '">' +
        escapeHtml(t("btnRequeue")) + "</button>"
      );
    }
    if (job.status === "picked_up") {
      actions.push(
        '<button type="button" class="btn btn--xs btn--danger" data-archive-fail="' + job.id +
        '" data-job-code="' + escapeHtml(job.code) +
        '" data-part-name="' + escapeHtml(job.part_name) + '">' +
        escapeHtml(t("btnMarkFailed")) + "</button>"
      );
      actions.push(
        '<button type="button" class="btn btn--xs" data-archive-ready="' + job.id +
        '" data-job-code="' + escapeHtml(job.code) +
        '" data-part-name="' + escapeHtml(job.part_name) + '">' +
        escapeHtml(t("btnBackToReady")) + "</button>"
      );
    } else if (["failed", "cancelled"].includes(job.status)) {
      actions.push(renderManualDoneButton(job));
    }
    actions.push(renderVisibilityToggleButton(job));

    const hiddenBorder = job.public_hidden ? ' style="border-left:4px solid var(--machines-brown);"' : "";
    return (
      '<li class="queue-row archive-row' + (thumbHtml ? " queue-row--preview" : "") + '"' + hiddenBorder + ">" +
      thumbHtml +
      '<div class="queue-row-content">' +
      '<div class="queue-row-top">' +
      '<div><span class="queue-pos tabular">#' + orderNum + '</span> <span class="queue-code">' + escapeHtml(job.code) + '</span> <span class="queue-part">' + escapeHtml(job.part_name) + "</span></div>" +
      '<div class="queue-row-badges">' + badges.join("") + "</div>" +
      "</div>" +
      '<div class="queue-sub">' +
      makerMeta +
      renderJobMaterialSwatches(job) +
      renderArchivePreflightBrief(job) +
      "</div>" +
      renderArchiveTimeline(job) +
      (job.notes ? '<div class="queue-sub archive-notes">' + escapeHtml(job.notes) + "</div>" : "") +
      '<div class="op-action-row archive-actions">' + actions.join("") + "</div>" +
      "</div>" +
      "</li>"
    );
  }

  function syncArchiveControls() {
    const counts = archiveCounts || (state && state.history_counts) || { total: 0, picked_up: 0, cancelled: 0, failed: 0 };
    document.querySelectorAll("[data-archive-count]").forEach((el) => {
      const key = el.getAttribute("data-archive-count");
      el.textContent = String(Number(counts[key] || 0));
    });
    document.querySelectorAll("[data-archive-status]").forEach((btn) => {
      btn.classList.toggle("is-active", btn.getAttribute("data-archive-status") === archiveStatus);
    });
    document.querySelectorAll("[data-archive-track]").forEach((btn) => {
      btn.classList.toggle("is-active", btn.getAttribute("data-archive-track") === archiveTrack);
    });
    const sortEl = $("archiveSort");
    if (sortEl && sortEl.value !== archiveSort) sortEl.value = archiveSort;
  }

  function renderArchiveTab() {
    syncArchiveControls();
    const showingEl = $("archiveShowingCount");
    const totalAll = Array.isArray(archiveJobs)
      ? archiveJobs.length
      : Number((archiveCounts && archiveCounts.total) || (state && state.history_counts && state.history_counts.total) || 0);

    if (archiveLoading && archiveJobs === null) {
      if (showingEl) showingEl.textContent = String(totalAll);
      renderSection("archiveList", '<div class="empty-box">' + escapeHtml(t("archiveLoading")) + "</div>");
      return;
    }
    if (archiveError && archiveJobs === null) {
      if (showingEl) showingEl.textContent = String(totalAll);
      renderSection(
        "archiveList",
        '<div class="empty-box archive-error-box">' +
        "<span>" + escapeHtml(archiveError) + "</span> " +
        '<button type="button" class="btn btn--xs btn--primary" data-archive-retry>' + escapeHtml(t("archiveRetry")) + "</button>" +
        "</div>"
      );
      return;
    }
    if (archiveJobs === null) {
      if (showingEl) showingEl.textContent = String(totalAll);
      return;
    }

    const filtered = getFilteredSortedArchive();
    if (showingEl) {
      showingEl.textContent = filtered.length + " / " + totalAll;
    }
    if (!filtered.length) {
      renderSection("archiveList", '<div class="empty-box">' + escapeHtml(t("archiveEmpty")) + "</div>");
      return;
    }
    renderSection(
      "archiveList",
      '<ul class="queue-list archive-list">' +
      filtered.map((job, idx) => renderArchiveRow(job, idx + 1)).join("") +
      "</ul>"
    );
  }

  /* ---------- Actions & Event Wiring ---------- */

  function bindEvents() {
    document.querySelectorAll(".lang-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        lang = btn.getAttribute("data-lang") === "zh" ? "zh" : "en";
        localStorage.setItem(STORAGE_LANG, lang);
        applyStaticTranslations();
        if (state) renderConsole();
      });
    });

    $("loginForm").addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const errBox = $("loginError");
      errBox.hidden = true;
      const pin = $("pinInput").value.trim();
      if (!pin) {
        errBox.textContent = t("errPinRequired");
        errBox.hidden = false;
        return;
      }
      const btn = $("loginSubmitBtn");
      btn.disabled = true;
      btn.textContent = t("unlocking");
      try {
        const res = await fetch(BASE + "/api/admin/login", {
          method: "POST",
          credentials: "same-origin",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ pin })
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
          errBox.textContent = data.error || ("HTTP " + res.status);
          errBox.hidden = false;
          return;
        }
        $("pinInput").value = "";
        await fetchAdminState(false);
      } catch (_) {
        errBox.textContent = t("errNetwork");
        errBox.hidden = false;
      } finally {
        btn.disabled = false;
        btn.textContent = t("unlockBtn");
      }
    });

    $("logoutBtn").addEventListener("click", async () => {
      try {
        await apiCall("/api/admin/logout", { method: "POST" });
      } catch (err) {
        if ($("loginView").hidden) {
          showToast(
            (err && err.message ? err.message : t("errNetwork")) + "; session may still be active.",
            true
          );
        }
        return;
      }
      showLogin();
    });

    $("adminRefreshBtn").addEventListener("click", () => {
      fetchAdminState(false);
      if (activeTab === "archive") fetchAdminHistory(false);
    });

    document.querySelectorAll(".admin-tab").forEach((btn) => {
      btn.addEventListener("click", () => setTab(btn.getAttribute("data-tab")));
    });

    const archiveSortEl = $("archiveSort");
    if (archiveSortEl) {
      archiveSortEl.addEventListener("change", () => {
        archiveSort = archiveSortEl.value || "archived_desc";
        renderArchiveTab();
      });
    }

    const archiveSearchEl = $("archiveSearch");
    if (archiveSearchEl) {
      archiveSearchEl.addEventListener("input", () => {
        archiveQuery = archiveSearchEl.value || "";
        renderArchiveTab();
      });
    }

    $("openAddPrinterBtn").addEventListener("click", () => {
      if (adminStateRequest?.polling) adminStateRequest.controller.abort();
      $("addPrinterError").hidden = true;
      $("addPrinterForm").reset();
      $("addPrinterModal").hidden = false;
    });

    $("addPrinterForm").addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const errBox = $("addPrinterError");
      errBox.hidden = true;
      const name = $("newPrinterName").value.trim();
      const model = $("newPrinterModel").value.trim();
      const track = $("newPrinterTrack").value;
      const material = $("newPrinterMaterial").value.trim();
      if (!name || !model || !material) {
        errBox.textContent = "Fill in all printer fields.";
        errBox.hidden = false;
        return;
      }
      try {
        await apiCall("/api/admin/printers", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ name, model, track, material })
        });
        $("addPrinterModal").hidden = true;
        showToast(t("toastPrinterAdded"));
        await fetchAdminState(true);
      } catch (err) {
        errBox.textContent = err.message;
        errBox.hidden = false;
      }
    });

    const LIVE_SWATCH_COLORS = new Map([
      ["green", "#00864b"], ["blue", "#2453cc"], ["black", "#222326"], ["white", "#ffffff"],
      ["purple", "#7354bd"], ["yellow", "#f5ce19"], ["red", "#d62828"], ["orange", "#f58a00"],
      ["grey", "#81858b"], ["gray", "#81858b"], ["silver", "#b5bac2"], ["pink", "#e05a9a"],
      ["brown", "#795e4b"], ["cyan", "#0097a7"], ["gold", "#d4a22a"],
      ["grey v5", "#81858b"], ["tough 2000", "#5d6269"], ["draft", "#9da3aa"],
      ["clear", "repeating-linear-gradient(135deg, #fff 0 3px, #dce4e9 3px 6px)"]
    ]);

    document.addEventListener("input", (ev) => {
      const mins = ev.target.closest("[data-batch-mins]");
      if (mins) slaSelectedMinutes.set(decodeURIComponent(mins.dataset.batchMins), mins.value);
      const fleetForm = ev.target.closest("#settingsForm, [data-printer-form]");
      if (fleetForm) fleetDrafts.add(fleetForm);
    });

    document.addEventListener("focusout", (ev) => {
      const retainedSection = retainedFields.get(ev.target);
      if (retainedSection) {
        sectionMarkup.delete(retainedSection);
        retainedFields.delete(ev.target);
      }
    });

    document.addEventListener("change", (ev) => {
      const fdmPrinter = ev.target.closest("[data-fdm-printer]");
      if (fdmPrinter) {
        fdmSelectedPrinter.set(Number(fdmPrinter.dataset.fdmPrinter), fdmPrinter.value);
        return;
      }
      const slaPrinter = ev.target.closest("[data-batch-printer]");
      if (slaPrinter) {
        slaSelectedPrinter.set(decodeURIComponent(slaPrinter.dataset.batchPrinter), slaPrinter.value);
        return;
      }
      const fleetForm = ev.target.closest("#settingsForm, [data-printer-form]");
      if (fleetForm) fleetDrafts.add(fleetForm);

      const cb = ev.target.closest("[data-sla-check]");
      if (cb) {
        const resin = decodeURIComponent(cb.getAttribute("data-sla-check"));
        if (!selectedSlaByResin.has(resin)) selectedSlaByResin.set(resin, new Set());
        const set = selectedSlaByResin.get(resin);
        const id = Number(cb.value);
        if (cb.checked) set.add(id);
        else set.delete(id);
        return;
      }

      const amsSel = ev.target.closest("[data-ams-slot]");
      if (amsSel) {
        const wrap = amsSel.closest(".ams-slot-control");
        const preview = wrap ? wrap.querySelector("[data-swatch-preview]") : null;
        if (preview) {
          const val = amsSel.value.trim().toLowerCase();
          preview.style.background = !val ? "transparent" : (LIVE_SWATCH_COLORS.get(val) || "#e5e1d6");
        }
        return;
      }

      const resinSel = ev.target.closest("[data-sla-resin]");
      if (resinSel) {
        const field = resinSel.closest(".field");
        const customInput = field ? field.querySelector("[data-sla-resin-custom]") : null;
        const preview = field ? field.querySelector("[data-swatch-preview]") : null;
        const isCustom = resinSel.value === "__custom__";
        if (customInput) {
          customInput.hidden = !isCustom;
          if (isCustom) customInput.focus();
        }
        if (preview) {
          const val = resinSel.value.trim().toLowerCase();
          preview.style.background = (!val || isCustom) ? "transparent" : (LIVE_SWATCH_COLORS.get(val) || "#e5e1d6");
        }
      }
    });

    document.addEventListener("submit", async (ev) => {
      const settingsForm = ev.target.closest("#settingsForm");
      if (settingsForm) {
        ev.preventDefault();
        try {
          await apiCall("/api/admin/settings", {
            method: "PATCH",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              station_code: $("setStationCode").value.trim(),
              daytime_cap_hours: Number($("setDaytimeCap").value) || 3,
              announcement: $("setAnnouncement").value.trim(),
              require_station_code: $("setRequireCode").checked
            })
          });
          fleetDrafts.delete(settingsForm);
          showToast(t("toastSaved"));
          await fetchAdminState(true);
        } catch (err) {
          showToast(err.message, true);
        }
        return;
      }

      const printerForm = ev.target.closest("[data-printer-form]");
      if (printerForm) {
        ev.preventDefault();
        const pid = printerForm.getAttribute("data-printer-form");
        const track = printerForm.getAttribute("data-printer-track") || "fdm";
        const fd = new FormData(printerForm);
        let materialValue = "";
        if (track === "sla") {
          const sel = String(fd.get("sla_resin") || "").trim();
          materialValue = sel === "__custom__" ? String(fd.get("sla_resin_custom") || "").trim() : sel;
        } else {
          const slots = [0, 1, 2, 3]
            .map((idx) => String(fd.get("ams_slot_" + idx) || "").trim())
            .filter(Boolean);
          materialValue = slots.join(", ");
        }
        const updates = { material: materialValue, notes: String(fd.get("notes") || "").trim() };
        const statusSelect = printerForm.elements.namedItem("status");
        const options = Array.from(statusSelect.options);
        const initialStatus = (options.find((option) => option.defaultSelected) || options[0]).value;
        if (statusSelect.value !== initialStatus) updates.status = statusSelect.value;
        try {
          await apiCall("/api/admin/printers/" + encodeURIComponent(pid), {
            method: "PATCH",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(updates)
          });
          fleetDrafts.delete(printerForm);
          showToast(t("toastSaved"));
          await fetchAdminState(true);
        } catch (err) {
          showToast(err.message, true);
        }
      }
    });

    document.addEventListener("click", async (ev) => {
      const closeBtn = ev.target.closest("[data-close-modal]");
      if (closeBtn) {
        const m = $(closeBtn.getAttribute("data-close-modal"));
        if (m) m.hidden = true;
        pollAdminState();
        return;
      }
      if (ev.target.classList && ev.target.classList.contains("modal-backdrop")) {
        ev.target.hidden = true;
        pollAdminState();
        return;
      }

      const copyBtn = ev.target.closest("[data-copy-text]");
      if (copyBtn) {
        copyText(copyBtn.getAttribute("data-copy-text") || "");
        return;
      }

      const toggleResinBtn = ev.target.closest("[data-toggle-resin]");
      if (toggleResinBtn) {
        const resinKey = toggleResinBtn.getAttribute("data-toggle-resin");
        const resin = decodeURIComponent(resinKey);
        const boxes = Array.from(document.querySelectorAll('[data-sla-check="' + resinKey + '"]'));
        const allChecked = boxes.every((b) => b.checked);
        const set = new Set();
        boxes.forEach((b) => {
          b.checked = !allChecked;
          if (!allChecked) set.add(Number(b.value));
        });
        selectedSlaByResin.set(resin, set);
        return;
      }

      const dlZipBtn = ev.target.closest("[data-download-zip]");
      if (dlZipBtn) {
        const resin = decodeURIComponent(dlZipBtn.getAttribute("data-download-zip"));
        const ids = Array.from(selectedSlaByResin.get(resin) || []);
        if (!ids.length) {
          showToast(t("errSelectJobs"), true);
          return;
        }
        window.location.href = BASE + "/api/admin/batches/zip?job_ids=" + encodeURIComponent(ids.join(","));
        return;
      }

      const assignBatchBtn = ev.target.closest("[data-assign-batch]");
      if (assignBatchBtn) {
        const resinKey = assignBatchBtn.getAttribute("data-assign-batch");
        const poolId = decodeURIComponent(resinKey);
        const resin = assignBatchBtn.getAttribute("data-resin-name") || poolId.replace(/^hidden::/, "");
        const ids = Array.from(selectedSlaByResin.get(poolId) || []);
        if (!ids.length) {
          showToast(t("errSelectJobs"), true);
          return;
        }
        const printerSel = document.querySelector('[data-batch-printer="' + resinKey + '"]');
        const minsInput = document.querySelector('[data-batch-mins="' + resinKey + '"]');
        const printerId = printerSel ? printerSel.value : "";
        const estMinutes = Math.max(15, Number(minsInput ? minsInput.value : 240) || 240);
        if (!printerId) {
          showToast(t("errSelectPrinter"), true);
          return;
        }
        if (!state.printers.some((printer) => printer.id === printerId && printer.track === "sla")) {
          showToast(t("printerUnavailable"), true);
          return;
        }
        try {
          await apiCall("/api/admin/batches", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ printer_id: printerId, resin, job_ids: ids, est_minutes: estMinutes })
          });
          selectedSlaByResin.delete(poolId);
          slaSelectedPrinter.delete(poolId);
          slaSelectedMinutes.delete(poolId);
          showToast(t("toastBatchAssigned"));
          await fetchAdminState(true);
        } catch (err) {
          showToast(err.message, true);
        }
        return;
      }

      const stageBtn = ev.target.closest("[data-batch-stage]");
      if (stageBtn) {
        const batchId = stageBtn.getAttribute("data-batch-stage");
        const stage = stageBtn.getAttribute("data-stage");
        if (stage === "queued" || stage === "failed") {
          const code = stageBtn.getAttribute("data-batch-code") || "";
          if (!window.confirm(t(stage === "queued" ? "confirmRequeuePlate" : "confirmFailBatch", { code }))) return;
        }
        const payload = { status: stage };
        if (stage === "washing") payload.est_minutes = 20;
        if (stage === "curing") payload.est_minutes = 30;
        try {
          await apiCall("/api/admin/batches/" + encodeURIComponent(batchId) + "/stage", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload)
          });
          showToast(t("toastStageUpdated"));
          await fetchAdminState(true);
        } catch (err) {
          showToast(err.message, true);
        }
        return;
      }

      const togglePreviewBtn = ev.target.closest("[data-toggle-preview-mode]");
      if (togglePreviewBtn) {
        const jid = Number(togglePreviewBtn.getAttribute("data-toggle-preview-mode"));
        const nextMode = togglePreviewBtn.getAttribute("data-mode") === "3d" ? "3d" : "png";
        previewModeByJob.set(jid, nextMode);
        if (state) renderConsole();
        return;
      }

      const etaBtn = ev.target.closest("[data-fdm-eta]");
      if (etaBtn) {
        const jid = Number(etaBtn.getAttribute("data-fdm-eta"));
        const mins = Number(etaBtn.getAttribute("data-mins"));
        fdmSelectedEta.set(jid, mins);
        const card = etaBtn.closest("[data-fdm-job-card]");
        if (card) {
          card.querySelectorAll("[data-fdm-eta]").forEach((b) => {
            b.classList.toggle("is-active", Number(b.getAttribute("data-mins")) === mins);
          });
        }
        return;
      }

      const startFdmBtn = ev.target.closest("[data-start-fdm]");
      if (startFdmBtn) {
        const jid = Number(startFdmBtn.getAttribute("data-start-fdm"));
        const sel = document.querySelector('[data-fdm-printer="' + jid + '"]');
        const printerId = sel ? sel.value : "";
        const queuedList = (state && state.jobs && Array.isArray(state.jobs.queued_fdm)) ? state.jobs.queued_fdm : [];
        const matchedJob = queuedList.find((j) => j.id === jid);
        const fallbackEst = (matchedJob && matchedJob.preflight && matchedJob.preflight.est_minutes) || (matchedJob && matchedJob.est_minutes) || 90;
        const estMinutes = fdmSelectedEta.get(jid) || fallbackEst;
        if (!printerId || !state.printers.some((printer) => printer.id === printerId && printer.track !== "sla")) {
          showToast(t(printerId ? "printerUnavailable" : "selectPrinter"), true);
          return;
        }
        try {
          const result = await apiCall("/api/admin/jobs/" + jid + "/start", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ printer_id: printerId, est_minutes: estMinutes })
          });
          showToast(t(result.job.status === "assigned" ? "toastAssigned" : "toastStarted"));
          await fetchAdminState(true);
        } catch (err) {
          showToast(err.message, true);
        }
        return;
      }

      const extendBtn = ev.target.closest("[data-extend-printer]");
      if (extendBtn) {
        const pid = extendBtn.getAttribute("data-extend-printer");
        try {
          await apiCall("/api/admin/printers/" + encodeURIComponent(pid), {
            method: "PATCH",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ extend_minutes: 30 })
          });
          showToast(t("toastSaved"));
          await fetchAdminState(true);
        } catch (err) {
          showToast(err.message, true);
        }
        return;
      }

      const clearBtn = ev.target.closest("[data-clear-printer], [data-confirm-plate], [data-unconfirm-plate]");
      if (clearBtn) {
        const confirmPlate = clearBtn.hasAttribute("data-confirm-plate");
        const unconfirmPlate = clearBtn.hasAttribute("data-unconfirm-plate");
        const pid = confirmPlate
          ? clearBtn.dataset.confirmPlate
          : (unconfirmPlate ? clearBtn.dataset.unconfirmPlate : clearBtn.dataset.clearPrinter);
        const isSlaPlate = clearBtn.dataset.plateTrack === "sla";
        const bodyPayload = confirmPlate
          ? { confirm_plate_clear: true }
          : (unconfirmPlate ? { confirm_plate_clear: false } : { status: "free" });
        const toastKey = confirmPlate
          ? (isSlaPlate ? "plateEmptyToast" : "plateClearConfirmed")
          : (unconfirmPlate ? "plateEmptyClearedToast" : "toastSaved");
        try {
          await apiCall("/api/admin/printers/" + encodeURIComponent(pid), {
            method: "PATCH",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(bodyPayload)
          });
          showToast(t(toastKey));
          await fetchAdminState(true);
        } catch (err) {
          showToast(err.message, true);
        }
        return;
      }

      const openArchiveBtn = ev.target.closest("[data-open-archive]");
      if (openArchiveBtn) {
        setTab("archive");
        window.scrollTo({ top: 0, behavior: "smooth" });
        return;
      }

      const archiveStatusBtn = ev.target.closest("[data-archive-status]");
      if (archiveStatusBtn) {
        archiveStatus = archiveStatusBtn.getAttribute("data-archive-status") || "picked_up";
        renderArchiveTab();
        return;
      }

      const archiveTrackBtn = ev.target.closest("[data-archive-track]");
      if (archiveTrackBtn) {
        archiveTrack = archiveTrackBtn.getAttribute("data-archive-track") || "all";
        renderArchiveTab();
        return;
      }

      if (ev.target.closest("[data-archive-retry]")) {
        fetchAdminHistory(false);
        return;
      }

      const requeueArchiveBtn = ev.target.closest("[data-requeue-archive]");
      if (requeueArchiveBtn) {
        const jid = requeueArchiveBtn.getAttribute("data-requeue-archive");
        const code = requeueArchiveBtn.getAttribute("data-job-code") || "";
        const part = requeueArchiveBtn.getAttribute("data-part-name") || "";
        if (!window.confirm(t("confirmRequeueArchive", { code, part }))) return;
        requeueArchiveBtn.disabled = true;
        try {
          await apiCall("/api/admin/jobs/" + encodeURIComponent(jid) + "/status", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ status: "queued", clear_printer: true })
          });
          archiveStale = true;
          showToast(t("toastRequeued", { code }));
          await fetchAdminState(true);
        } catch (err) {
          showToast(err.message, true);
        } finally {
          requeueArchiveBtn.disabled = false;
        }
        return;
      }

      const archiveFailBtn = ev.target.closest("[data-archive-fail]");
      if (archiveFailBtn) {
        const jid = archiveFailBtn.getAttribute("data-archive-fail");
        const code = archiveFailBtn.getAttribute("data-job-code") || "";
        const part = archiveFailBtn.getAttribute("data-part-name") || "";
        if (!window.confirm(t("confirmFailArchive", { code, part }))) return;
        archiveFailBtn.disabled = true;
        try {
          await apiCall("/api/admin/jobs/" + encodeURIComponent(jid) + "/status", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ status: "failed", clear_printer: true })
          });
          archiveStale = true;
          showToast(t("toastMarkedFailed", { code }));
          await fetchAdminState(true);
        } catch (err) {
          showToast(err.message, true);
        } finally {
          archiveFailBtn.disabled = false;
        }
        return;
      }

      const archiveReadyBtn = ev.target.closest("[data-archive-ready]");
      if (archiveReadyBtn) {
        const jid = archiveReadyBtn.getAttribute("data-archive-ready");
        const code = archiveReadyBtn.getAttribute("data-job-code") || "";
        const part = archiveReadyBtn.getAttribute("data-part-name") || "";
        if (!window.confirm(t("confirmReadyArchive", { code, part }))) return;
        archiveReadyBtn.disabled = true;
        try {
          await apiCall("/api/admin/jobs/" + encodeURIComponent(jid) + "/status", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ status: "ready", clear_printer: true })
          });
          archiveStale = true;
          showToast(t("toastMovedReady", { code }));
          await fetchAdminState(true);
        } catch (err) {
          showToast(err.message, true);
        } finally {
          archiveReadyBtn.disabled = false;
        }
        return;
      }

      const manualDoneBtn = ev.target.closest("[data-manual-done]");
      if (manualDoneBtn) {
        const id = manualDoneBtn.dataset.manualDone;
        const code = manualDoneBtn.dataset.jobCode;
        const kind = manualDoneBtn.dataset.doneKind;
        if (!window.confirm(t(kind === "fdm" ? "confirmManualDone" : "confirmManualResinDone", { code }))) return;
        const endpoint = kind === "batch"
          ? "/api/admin/batches/" + encodeURIComponent(id) + "/stage"
          : "/api/admin/jobs/" + encodeURIComponent(id) + "/status";
        manualDoneBtn.disabled = true;
        try {
          await apiCall(endpoint, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ status: "ready", manual_completion: true })
          });
          archiveStale = true;
          showToast(t("toastManualDone", { code }));
          await fetchAdminState(true);
        } catch (err) {
          showToast(err.message, true);
        } finally {
          manualDoneBtn.disabled = false;
        }
        return;
      }

      const toggleSectionBtn = ev.target.closest("[data-toggle-hidden-section]");
      if (toggleSectionBtn) {
        const track = toggleSectionBtn.getAttribute("data-toggle-hidden-section") === "sla" ? "sla" : "fdm";
        hiddenCollapsed[track] = !hiddenCollapsed[track];
        try {
          localStorage.setItem(STORAGE_HIDDEN_COLLAPSED, JSON.stringify(hiddenCollapsed));
        } catch (_) {}
        const countEl = $(track + "HiddenCount");
        syncHiddenSectionToggle(track, Number(countEl ? countEl.textContent : 0) || 0);
        return;
      }

      const toggleHiddenBtn = ev.target.closest("[data-toggle-public-hidden]");
      if (toggleHiddenBtn) {
        const jid = toggleHiddenBtn.getAttribute("data-toggle-public-hidden");
        const code = toggleHiddenBtn.getAttribute("data-job-code") || "";
        const nextHidden = toggleHiddenBtn.getAttribute("data-next-hidden") === "true";
        toggleHiddenBtn.disabled = true;
        try {
          await apiCall("/api/admin/jobs/" + encodeURIComponent(jid), {
            method: "PATCH",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ public_hidden: nextHidden })
          });
          archiveStale = true;
          showToast(t(nextHidden ? "toastHiddenPublic" : "toastShownPublic", { code }));
          await fetchAdminState(true);
        } catch (err) {
          showToast(err.message, true);
        } finally {
          toggleHiddenBtn.disabled = false;
        }
        return;
      }

      const toggleAsideSectionBtn = ev.target.closest("[data-toggle-aside-section]");
      if (toggleAsideSectionBtn) {
        const track = toggleAsideSectionBtn.getAttribute("data-toggle-aside-section") === "sla" ? "sla" : "fdm";
        asideCollapsed[track] = !asideCollapsed[track];
        try {
          localStorage.setItem(STORAGE_ASIDE_COLLAPSED, JSON.stringify(asideCollapsed));
        } catch (_) {}
        const countEl = $(track + "AsideCount");
        syncAsideSectionToggle(track, Number(countEl ? countEl.textContent : 0) || 0);
        return;
      }

      const toggleNonHwBtn = ev.target.closest("[data-toggle-non-hardware]");
      if (toggleNonHwBtn) {
        const jid = toggleNonHwBtn.getAttribute("data-toggle-non-hardware");
        const code = toggleNonHwBtn.getAttribute("data-job-code") || "";
        const nextAside = toggleNonHwBtn.getAttribute("data-next-non-hardware") === "true";
        toggleNonHwBtn.disabled = true;
        try {
          await apiCall("/api/admin/jobs/" + encodeURIComponent(jid), {
            method: "PATCH",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ non_hardware: nextAside })
          });
          archiveStale = true;
          showToast(t(nextAside ? "toastSetAside" : "toastMovedHardware", { code }));
          await fetchAdminState(true);
        } catch (err) {
          showToast(err.message, true);
        } finally {
          toggleNonHwBtn.disabled = false;
        }
        return;
      }

      const jobStatusBtn = ev.target.closest("[data-job-status]");
      if (jobStatusBtn) {
        const jid = jobStatusBtn.getAttribute("data-job-status");
        const status = jobStatusBtn.getAttribute("data-status");
        try {
          await apiCall("/api/admin/jobs/" + encodeURIComponent(jid) + "/status", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ status, clear_printer: true })
          });
          archiveStale = true;
          showToast(t("toastSaved"));
          await fetchAdminState(true);
        } catch (err) {
          showToast(err.message, true);
        }
        return;
      }

      const cancelJobBtn = ev.target.closest("[data-cancel-job]");
      if (cancelJobBtn) {
        const jid = cancelJobBtn.getAttribute("data-cancel-job");
        const code = cancelJobBtn.getAttribute("data-job-code") || "";
        if (!window.confirm(t("confirmCancelJob", { code }))) return;
        try {
          await apiCall("/api/admin/jobs/" + encodeURIComponent(jid) + "/status", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ status: "cancelled", clear_printer: true })
          });
          archiveStale = true;
          showToast(t("toastSaved"));
          await fetchAdminState(true);
        } catch (err) {
          showToast(err.message, true);
        }
        return;
      }

      if (ev.target.closest("#toggleIntakeBtn")) {
        const nextOpen = !(state && state.settings && state.settings.intake_open !== false);
        try {
          await apiCall("/api/admin/settings", {
            method: "PATCH",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ intake_open: nextOpen })
          });
          showToast(t("toastSaved"));
          await fetchAdminState(true);
        } catch (err) {
          showToast(err.message, true);
        }
        return;
      }

      const delPrinterBtn = ev.target.closest("[data-delete-printer]");
      if (delPrinterBtn) {
        const pid = delPrinterBtn.getAttribute("data-delete-printer");
        const name = delPrinterBtn.getAttribute("data-printer-name") || pid;
        if (!window.confirm(t("confirmDeletePrinter", { name }))) return;
        try {
          await apiCall("/api/admin/printers/" + encodeURIComponent(pid), { method: "DELETE" });
          fleetDrafts.delete(delPrinterBtn.closest("[data-printer-form]"));
          showToast(t("toastDeleted"));
          await fetchAdminState(true);
        } catch (err) {
          showToast(err.message, true);
        }
        return;
      }

      const resolveBtn = ev.target.closest("[data-resolve-issue]");
      if (resolveBtn) {
        const id = resolveBtn.getAttribute("data-resolve-issue");
        try {
          await apiCall("/api/admin/issues/" + encodeURIComponent(id) + "/resolve", { method: "POST" });
          showToast(t("toastResolved"));
          await fetchAdminState(true);
        } catch (err) {
          showToast(err.message, true);
        }
      }
    });

    document.addEventListener("visibilitychange", () => {
      if (document.hidden) {
        if (adminStateRequest?.polling) adminStateRequest.controller.abort();
      } else {
        pollAdminState();
      }
    });
    window.setInterval(pollAdminState, 15000);
  }

  applyStaticTranslations();
  bindEvents();
  fetchAdminState(true);
})();
