(function () {
  "use strict";

  const SCRIPT_EL = document.currentScript || document.querySelector('script[src*="/static/app.js"]');
  const BASE = SCRIPT_EL ? new URL(SCRIPT_EL.src).pathname.split("/static/")[0] : "";
  const ASSET_V = "14";
  const STL_VIEWER_V = "9";
  const STORAGE_LANG = "musz_lang";
  const STORAGE_TICKETS = "musz_my_tickets";
  const ALLOWED_EXTS = [".stl"];
  const MAX_MULTI_FILES = 10;
  const MAX_TOTAL_COPIES = 20;
  const MAX_FILE_BYTES = 30 * 1024 * 1024;
  const UPLOAD_CHUNK_BYTES = 512 * 1024;
  const PRINTER_PHOTOS = new Map([
    ["bambu lab x2d", "bambu_x2d"],
    ["formlabs form studio", "formlabs_ruby"],
    ["formlabs form studio 1", "formlabs_ruby"],
  ]);

  const I18N = {
    en: {
      navAdmin: "Admin",
      stationKicker: "MACHINES / 3D PRINT + FORMLABS SLA",
      stationTitle: "3D Print Station",
      submitPrintJob: "+ Submit Print Job →",
      submitPrintSub: "Upload .stl · Pick color · Auto-queued",
      submitPrintClosed: "Submissions Closed",
      submitPrintClosedSub: "No new print requests accepted",
      refresh: "Refresh",
      intakePausedTitle: "PRINT SUBMISSIONS CLOSED · OFFICIAL NOTICE",
      intakePausedLead: "New 3D print submissions are no longer accepted.",
      intakePausedBody: "Submissions that do not constitute hardware builds or prototyping components, including figurines, decorative objects, or similar items, will not be printed.",
      intakePausedDisclaimerLabel: "Disclaimer:",
      intakePausedDisclaimer1: "As mushenzhen concludes, partner equipment from Bambu Lab and Formlabs is scheduled for return. Accordingly, mushenzhen cannot guarantee the completion of pending print requests. Participants with essential or time-sensitive printing needs are advised to arrange alternative fabrication solutions.",
      intakePausedDisclaimer2: "The 3D Print Station is provided strictly as a complimentary, best-effort amenity to support the mushenzhen experience. It is not a mandatory or guaranteed service included with any mushenzhen pass.",
      intakePausedThanks: "We thank you for your understanding and cooperation. We wish you a pleasant remainder of your time at mushenzhen.",
      intakePausedSignoff: "mushenzhen, a city for makers",
      intakePausedToast: "Print submissions are closed. New 3D print submissions are no longer accepted.",
      announcementLabel: "STATION NOTICE",
      selectedMachineLabel: "SELECTED MACHINE",
      submitForMachine: "Submit Here",
      myTicketTitle: "MY TICKET",
      pickupTag: "READY",
      pickupTitle: "Ready for Pickup",
      liveTag: "LIVE",
      machineBoardTitle: "Machine Board",
      fdmTrackTitle: "FDM Printers",
      fdmTrackNote: "PLA / PETG / TPU",
      slaTrackTitle: "Formlabs SLA Resin",
      slaTrackNote: "OPERATOR BATCHED",
      slaQueueTitle: "Formlabs Resin Queue",
      fdmQueueTitle: "FDM Queue",
      nonHardwareTag: "SET ASIDE",
      nonHardwareTitle: "Non-Hardware Items · Not Scheduled",
      nonHardwareNote: "Figurines, decorative objects, and similar non-hardware submissions have been set aside and will not be printed.",
      ticketSetAside: "Set aside · Not scheduled (non-hardware)",
      rulesSummary: "Station Rules & Safety",
      ruleDaytimeHead: "Daytime Cap",
      ruleDaytime1: "Keep daytime FDM prints under {hours} hours.",
      ruleDaytime2: "Clear finished beds promptly when ready.",
      ruleOvernightHead: "Overnight Queue",
      ruleOvernight1: "Mark 3-6h or longer builds as Overnight.",
      ruleOvernight2: "Verify first layer adhesion before leaving.",
      ruleSlaHead: "Formlabs SLA & IPA",
      ruleSla1: "Operator loads build plates, wash, and UV cure.",
      ruleSla2: "Wear nitrile gloves near uncured resin and IPA.",
      submitModalTitle: "Submit Print Job",
      explainerFdmTitle: "01-03 Bambu X2D (FDM)",
      explainerFdmBody: "Upload your sliced .3mf file. Automatic pre-flight checks time & material; operator confirms clear bed and launches (≤ 3h daytime).",
      explainerSlaTitle: "04-05 Formlabs (SLA Pilot)",
      explainerSlaBody: "Upload .stl or .3mf. Operator batches same-resin parts into one plate and handles IPA Wash (W) & UV Cure (C).",
      btnGotIt: "Got it",
      notLinked: "Not linked",
      telemetryLiveNow: "Live · just now",
      telemetryLiveMin: "Live · {m}m ago",
      telemetryPausedMin: "Telemetry paused · {m}m ago · check printer",
      telemetryPausedHr: "Telemetry paused · {h}h+ ago · check printer",
      slaCheckPrinter: "CHECK PRINTER",
      slaStatusUnavailable: "Live status unavailable",
      slaLastReported: "Last report {time} · {status}",
      slaLastFinished: "Last print finished {time}",
      slaPlateEmpty: "Plate empty · confirmed {time}",
      slaPlateEmptyShort: "Plate empty · ready",
      slaBatchStatus: "Batch status · {status}",
      anyLoadedMaterial: "Any",
      colorTimingTitle: "Choose “Any” for a much shorter wait.",
      colorTimingHint: "A specific color can add up to 1 day.",
      anyColorFaster: "Shorter wait",
      labelTrack: "Track",
      trackFdm: "FDM",
      trackSla: "Formlabs Resin",
      trackGuideFdm: "Choose FDM (Bambu X2D) for fast, strong, functional parts, enclosures, brackets, and colorful prints (daytime ≤ 3h).",
      trackGuideSla: "Choose Resin (Formlabs SLA) for small, smooth, high-detail parts, miniatures, optics, and clear pieces. Staff batch, wash, and UV cure.",
      labelName: "Name",
      labelContact: "WeChat ID",
      labelPartName: "Part Name",
      labelMaterial: "Filament Color",
      labelMaterial1: "Color 1 (Base)",
      labelMaterial2: "Color 2 (Accent)",
      labelResin: "Resin Type",
      labelColorMode: "Color Mode",
      colorModeSingle: "Single Color",
      colorModeDouble: "Double Color (2 AMS)",
      labelDualMethod: "Dual-Color Method",
      dualMethodLayerSwap: "Layer Height Swap (1+ .stl)",
      dualMethodTwoPart: "Two Aligned Parts (2 .stl)",
      dualMethodLayerSwapShort: "Layer Height Swap",
      dualMethodTwoPartShort: "Two Aligned Parts",
      dualCardSubLayerSwap: "Horizontal split at one Z height · Signs & logos",
      dualCardSubTwoPart: "2 STLs from same CAD origin · Any 3D shape",
      dualHintLayerSwap: "Great for signs, logos, embossed text, or two-tone cases. Set the exact split height on the next 3D preview step.",
      dualHintTwoPart: "Export both .stl parts from the same CAD origin so they align automatically.",
      routeHintFree: "Auto-routes to {printers} ({free} free now)",
      routeHintBusy: "Auto-routes to {printers} (queued for next free)",
      routeHintDualFree: "Auto-routes to {printers} (has {colors} · {free} free now)",
      routeHintDualBusy: "Auto-routes to {printers} (has {colors} · queued for next free)",
      routeHintDualNone: "No Bambu X2D currently has both {colors} loaded together.",
      color2SameTooltip: "Already selected as Color 1",
      color2NoPrinterTooltip: "No X2D printer has both {c1} and {c2} loaded",
      labelPreferredPrinter: "Preferred Printer (Optional)",
      anyPrinter: "Any Available Printer",
      labelTimeBucket: "Estimated Time",
      labelDelivery: "File Delivery",
      labelFileUpload: "3D Model Files (.stl only, up to 10)",
      labelFileUploadPart1: "Color 1 .stl: Base Part",
      labelFileUpload2: "Color 2 .stl: Accent Part",
      deliveryUpload: "Upload File",
      deliveryUsb: "Bring USB / SD",
      fileHint: "Upload 1 to 10 .stl files for one build plate (30 MB combined). Dimensions and print time appear right away.",
      fileHintTwoPart: "Upload Color 1 base .stl (max 30 MB). Export both parts from the same CAD origin.",
      fileHint2: "Export both .stl parts from the same CAD origin so they align automatically (max 30 MB).",
      stlLoadedDims: "{w} × {d} × {h} mm · ready",
      stlLoadedDimsEst: "{w} × {d} × {h} mm · ~{time} est.",
      stlLoadedDimsEstOvernight: "{w} × {d} × {h} mm · ~{time} est. · Overnight",
      stlLoadedDualDimsEst: "Combined {w} × {d} × {h} mm · ~{time} est.",
      stlLoadedPart2Dims: "Part 2 ready · {w} × {d} × {h} mm",
      stlLoadedPart2Ok: "Part 2 .stl ready",
      stlNeedPart2: "Part 1 ready ({w} × {d} × {h} mm) · attach Color 2 .stl for combined estimate",
      stlLoadedOk: "STL ready · exact time computed after joining queue",
      stlMultiSummaryFits: "{n} parts · Fits {bed} bed · ~{time} est.",
      stlMultiSummaryFitsOvernight: "{n} parts · Fits {bed} bed · ~{time} est. · Overnight",
      stlMultiSummaryExceeds: "{n} parts · Exceeds {bed} bed · ~{time} est.",
      stlMultiSummaryPending: "{n} .stl files selected · computing plate fit...",
      stlParsingPart: "Reading geometry...",
      stlPartMetaEst: "{w} × {d} × {h} mm · ~{time}",
      stlPartUnparsed: "Ready for staff review",
      stlAddMoreBtn: "+ Add another .stl",
      stlSelectedPartsHead: "Selected parts on 1 plate ({n}/{max})",
      stlQuotaInfo: "{used} / 30 MB",
      stlRemovePartLabel: "Remove {name}",
      stlMoreSuffix: "(+{n} more)",
      labelStationCode: "4-Digit Station Code",
      labelResinAgreement: "Resin Safety Agreement (Required)",
      resinRulesCheck: "I understand and accept: Staff handle Formlabs batching, IPA wash, and UV cure. I will not touch uncured resin or IPA without nitrile gloves.",
      labelNotes: "Notes (Optional)",
      submitNow: "Submit Job",
      submitting: "Submitting...",
      issueModalTitle: "Report Failed Print / Issue",
      labelPrinter: "Printer",
      labelYourName: "Your Name",
      labelQuickReason: "Quick Reason",
      labelIssueDetails: "Details",
      sendIssue: "Flag Issue",
      sending: "Sending...",
      statusFree: "FREE",
      statusPrinting: "PRINTING",
      statusAssigned: "ASSIGNED",
      awaitingPrinter: "Waiting for the printer to start",
      openPartPreview: "Enlarge preview of {name}",
      openCameraPreview: "Enlarge live camera feed for {name}",
      closePartPreview: "Close preview",
      previewSliceColors: "Some areas show the original slice colors.",
      previewMode3d: "3D Model",
      previewModePng: "Plate PNG",
      previewLoading3d: "Loading 3D model...",
      preview3dHint: "Drag: rotate · Scroll/pinch: zoom · Right-drag/2-finger: pan",
      preview3dUnavailable: "3D preview unavailable",
      statusDone: "DONE - CLEAR BED",
      statusWashing: "IPA WASH",
      statusCuring: "UV CURE",
      statusMaintenance: "MAINTENANCE",
      statusQueued: "QUEUED",
      statusReady: "READY FOR PICKUP",
      statusFailed: "FAILED",
      statusPickedUp: "PICKED UP",
      statusCancelled: "CANCELLED",
      fieldMaterial: "Loaded",
      fieldActive: "Active",
      fieldBatch: "Batch",
      batchPartCountOne: "1 part",
      batchPartsCount: "{n} parts",
      fieldIdle: "Idle",
      fieldRemaining: "Time Left",
      fieldOverdue: "Finishes soon",
      btnReportIssue: "Report Issue",
      btnQueueHere: "+ Queue",
      btnCancelJob: "Cancel Job",
      btnDismiss: "Dismiss",
      emptyFdmPrinters: "No FDM printers configured.",
      emptySlaPrinters: "No Formlabs printers configured.",
      emptySlaQueue: "No Formlabs resin jobs waiting.",
      emptyFdmQueue: "No FDM jobs waiting.",
      poolCount: "{n} in resin pool",
      queuePos: "Pos #{pos}",
      ticketQueuePos: "Queue #{pos}",
      estShort: "est.",
      exactCue: "X2D",
      slicingExactTime: "Slicing exact time...",
      queueDualSwap: "Swap @ {z}mm",
      queueDualTwoPart: "2 STLs",
      queueTwoFilamentTesting: "We are still testing the two-filament setup. This job is taking longer.",
      queueMultiParts: "{n} STLs",
      queueMoreFiles: "{first} +{n} more",
      tagDaytime: "Daytime",
      tagOvernight: "Overnight",
      tagUsb: "USB / SD",
      tagFile: "File",
      summaryLine: "{free}/{total} Free · {queued} Queued · {ready} Ready",
      updatedAt: "Synced {time}",
      deepLinkCopy: "{name} ({material}) pre-selected for submission.",
      errRequired: "Fill in Name, WeChat ID, and Part Name.",
      errMaterial: "Select a material or resin.",
      errMaterial2: "Select two different filament colors for Double Color print.",
      errFileRequired: "Attach an .stl file before submitting.",
      errFileExt: "Please upload an .stl file only.",
      errFileSize: "File exceeds the 30 MB limit.",
      errMaxFiles: "Up to 10 .stl files per build plate. Split extra parts into a second submission.",
      errTotalFileSize: "Combined .stl file size exceeds the 30 MB limit.",
      errMultiDuplicate: "Skipped duplicate file already in list.",
      errFile2Required: "Attach Color 2 .stl (Accent Part) before continuing.",
      errFile2Ext: "Color 2 file must be an .stl file.",
      errFile2Size: "Color 2 file exceeds the 30 MB limit.",
      errStationCode: "Enter the 4-digit station code posted at the printer wall.",
      errResinRules: "Please check the box to accept the Formlabs resin safety agreement.",
      errIssueFields: "Select a printer, enter your name, and describe the issue.",
      errNetwork: "Network error. Check connection and try again.",
      uploadProgress: "Uploading {percent}%",
      uploadFinishing: "Checking your ticket…",
      errUploadRetry: "The connection stopped. Select Confirm to resume the upload.",
      errUploadLogin: "Sign in to Mu Pass. Then select Confirm to resume the upload.",
      toastSubmitted: "Ticket {code} added to queue.",
      toastSubmittedSlicing: "Queued {code} (~{time} est.) · computing exact X2D time...",
      toastSubmittedWithTime: "Queued {code} (~{time} est.).",
      toastCancelled: "Ticket {code} cancelled.",
      toastIssueSent: "Issue flagged for operator review.",
      confirmCancel: "Cancel queued job {code}?",
      ticketArchived: "Completed or archived",
      ticketEta: "ETA {eta}",
      bucketShort: "<1h",
      bucketMed: "1-3h",
      bucketLong: "3-6h",
      bucketOvernight: "Overnight",
      issuePreset1: "Spaghetti / detached from bed",
      issuePreset2: "Clogged nozzle / no extrusion",
      issuePreset3: "Finished part stuck on bed",
      issuePreset4: "Low filament or resin tank",
      openIssuesFlag: "{n} open issue",
      backToAll: "← All Printers",
      openDetails: "Details →",
      queueOnMachine: "+ Submit Print Job",
      detailQueueTitle: "Eligible Queue for {name}",
      detailReadyTitle: "Ready for Pickup",
      detailEmptyQueue: "No jobs waiting for {name}. Submit a file to be next in line.",
      detailRulesTitle: "Printer Rules & Safety",
      detailSpoolsHint: "AMS 2 Pro spools (left to right)",
      detailResinHint: "Installed resin tank",
      detailSharedNote: "{n} color-matched {track} job(s) can run on this printer.",
      fdmRule1: "Upload an .stl file (max 30 MB). Staff slice it and estimate print time.",
      fdmRule2: "Daytime limit: {hours} hours per print. Larger prints run overnight.",
      fdmRule3: "Staff verify a clear build plate and launch the print.",
      slaRule1: "Upload an .stl file (max 30 MB). Staff batch same-resin parts onto one plate.",
      slaRule2: "Operator handles plate removal, IPA Wash (W), and UV Cure (C).",
      slaRule3: "Wear nitrile gloves near uncured resin and IPA.",
      previewAndConfirm: "Preview & Confirm →",
      preparingPreview: "Loading 3D preview...",
      confirmModalTitle: "Confirm Print Preview",
      stepFillDetails: "1. Details",
      stepPreviewConfirm: "2. 3D Preview",
      confirmDragHint: "Drag to inspect how your part sits on the build plate",
      loading3d: "Loading 3D preview...",
      overhangLegend: "Overhangs (>45°)",
      resetView: "Reset View",
      btnZoomPart: "Zoom Part",
      btnZoomParts: "Zoom Parts",
      btnFullBed: "Full Bed",
      btnBackEdit: "← Back / Edit",
      btnConfirmJoin: "Confirm & Join Queue",
      confirmTrackFdm: "FDM · Bambu X2D",
      confirmTrackSla: "Formlabs SLA",
      confirmBedFits: "Fits {bed} mm bed",
      confirmBedExceeds: "Exceeds build volume ({bed} mm)",
      confirmMultiBedExceeds: "Parts exceed one build plate - remove a part or split into 2 submissions",
      confirmPartsOnPlateBadge: "{n} PARTS ON 1 PLATE",
      confirmLabelParts: "Parts ({n})",
      confirmTooSmall: "Very small (< 5 mm) · check units",
      confirmSupportsNeeded: "Supports likely needed ({pct}% overhang)",
      confirmOvernightNote: "Overnight queue (> {hours}h daytime cap)",
      confirmEstimateFdm: "~{weight}g · ~{time} est., staff confirms exact time",
      confirmEstimateSla: "~{vol} mL · ~{time} est., staff confirms exact time",
      confirmEstimateFallback: "Staff inspect file and confirm exact print time",
      confirmPreviewUnavailable: "3D preview could not parse this .stl · check export or confirm for manual staff review.",
      confirmLabelDimensions: "Dimensions",
      confirmLabelMaterial: "Color & Routing",
      confirmLabelResin: "Resin & Routing",
      confirmLabelEstimate: "Print Time Estimate",
      confirmExpectFdm: "Ballpark estimate now · exact Bambu X2D slice updates automatically (~5-15s) after joining queue",
      confirmExpectSla: "Estimated print time · operator confirms batched Formlabs plate time",
      confirmDualBadgeSwap: "2-COLOR · SWAP @ {z}mm",
      confirmDualBadgeTwoPart: "2-COLOR · 2 STLs",
      swapHeightLabel: "Color Swap Height",
      swapLayerLabel: "Layer {n}",
      swapBottomTop: "Bottom ({c1}): 0 -> {z} mm · Top ({c2}): {z} -> {h} mm",
      dualLegendBase: "Base",
      dualLegendAccent: "Accent",
      confirmLabelMaker: "Maker",
      confirmBedLabel: "{bed} mm bed",
      stlCopiesLabel: "Qty",
      stlDecCopiesLabel: "Decrease copies for {name}",
      stlIncCopiesLabel: "Increase copies for {name}",
      stlSelectedCopiesHead: "{files} file(s) · {total} copies (max {max})",
      stlTwoPartCopiesHead: "Assembly copies: ×{n} (max {max})",
      stlSingleCopiesFits: "×{n} copies · Fits {bed} mm bed · ~{time} est.",
      stlSingleCopiesFitsOvernight: "×{n} copies · Fits {bed} mm bed · ~{time} est. · Overnight",
      stlSingleCopiesExceeds: "×{n} copies exceed {bed} mm bed · reduce copies or split · ~{time} est.",
      queueCopiesBadge: "×{n}",
      queueMultiCopiesBadge: "{files} STLs · ×{total}",
      confirmCopiesBadge: "×{n} COPIES ON 1 PLATE",
      errMaxCopies: "At most {max} total copies fit on one build plate submission.",
      errStlViewerLoad: "Could not load 3D preview script. Check connection and try again."
    },
    zh: {
      navAdmin: "管理端",
      stationKicker: "MACHINES / 3D 打印 + FORMLABS 光固化",
      stationTitle: "3D 打印站",
      submitPrintJob: "+ 提交打印任务 →",
      submitPrintSub: "上传 .stl · 选颜色 · 自动排队",
      submitPrintClosed: "已停止提交",
      submitPrintClosedSub: "不再接收新的打印任务",
      refresh: "刷新",
      intakePausedTitle: "停止接收打印任务 · 正式公告",
      intakePausedLead: "本打印站现已正式停止接收新的 3D 打印任务。",
      intakePausedBody: "非硬件开发或原型制作相关的提交件（包括手办、装饰摆件及类似物品）将不予打印。",
      intakePausedDisclaimerLabel: "免责声明：",
      intakePausedDisclaimer1: "鉴于 mushenzhen 活动临近结束，合作伙伴 Bambu Lab 与 Formlabs 提供的打印设备即将按计划撤场归还，mushenzhen 无法保证已提交或排队中的打印任务均可完成。如有重要或紧迫的打印需求，请自行安排其他制作或打印渠道。",
      intakePausedDisclaimer2: "3D 打印站仅为丰富 mushenzhen 社区体验而提供的免费增值配套设施，并非任何 mushenzhen 通行证所包含的强制性或保证性服务。",
      intakePausedThanks: "感谢您的理解与配合，祝您在 mushenzhen 度过愉快的剩余时光。",
      intakePausedSignoff: "mushenzhen, a city for makers",
      intakePausedToast: "打印任务提交已关闭，本打印站不再接收新的 3D 打印任务。",
      announcementLabel: "打印站公告",
      selectedMachineLabel: "已选设备",
      submitForMachine: "提交到此设备",
      myTicketTitle: "我的任务单",
      pickupTag: "待取件",
      pickupTitle: "已完成待取件",
      liveTag: "实时",
      machineBoardTitle: "设备实时看板",
      fdmTrackTitle: "FDM 熔融打印机",
      fdmTrackNote: "PLA / PETG / TPU",
      slaTrackTitle: "Formlabs 光固化树脂",
      slaTrackNote: "管理员拼盘打印",
      slaQueueTitle: "Formlabs 树脂队列",
      fdmQueueTitle: "FDM 打印队列",
      nonHardwareTag: "暂不安排",
      nonHardwareTitle: "非硬件类模型 · 暂不打印",
      nonHardwareNote: "手办、装饰摆件及类似非硬件类提交件已单独归类，将不予打印。",
      ticketSetAside: "已暂缓 · 非硬件类不予打印",
      rulesSummary: "打印站规则与安全",
      ruleDaytimeHead: "日间时长上限",
      ruleDaytime1: "日间 FDM 单次任务不超过 {hours} 小时。",
      ruleDaytime2: "打印完成后请及时清理底板。",
      ruleOvernightHead: "过夜队列",
      ruleOvernight1: "3-6 小时及以上任务请选过夜时段。",
      ruleOvernight2: "离开前请确认首层附着正常。",
      ruleSlaHead: "Formlabs 与 IPA 安全",
      ruleSla1: "光固化拼盘、酒精清洗与二次固化均由管理员操作。",
      ruleSla2: "接触未固化树脂或 IPA 时必须佩戴丁腈手套。",
      submitModalTitle: "提交打印任务",
      explainerFdmTitle: "01-03 Bambu X2D（熔融打印）",
      explainerFdmBody: "上传切片好的 .3mf 文件，系统自动校验耗时与耗材，管理员确认底板已清后启动（日间 ≤ 3 小时）。",
      explainerSlaTitle: "04-05 Formlabs（光固化试运行）",
      explainerSlaBody: "上传 .stl 或 .3mf，管理员按同型号树脂拼盘打印并完成 IPA 清洗(W)与 UV 固化(C)。",
      btnGotIt: "知道了",
      notLinked: "未连接",
      telemetryLiveNow: "实时 · 刚刚",
      telemetryLiveMin: "实时 · {m} 分钟前",
      telemetryPausedMin: "遥测暂停 · {m} 分钟前 · 请现场确认",
      telemetryPausedHr: "遥测暂停 · {h} 小时前 · 请现场确认",
      slaCheckPrinter: "请现场确认",
      slaStatusUnavailable: "实时状态不可用",
      slaLastReported: "上次报告 {time} · {status}",
      slaLastFinished: "上次打印完成于 {time}",
      slaPlateEmpty: "底板已清空 · {time} 确认",
      slaPlateEmptyShort: "底板已清空 · 可打印",
      slaBatchStatus: "拼盘状态 · {status}",
      anyLoadedMaterial: "任意已装颜色",
      colorTimingTitle: "选择“任意已装颜色”，大幅缩短等待时间。",
      colorTimingHint: "指定颜色可能延迟最多 1 天。",
      anyColorFaster: "等待更短",
      labelTrack: "打印类型",
      trackFdm: "FDM 耗材",
      trackSla: "Formlabs 树脂",
      trackGuideFdm: "选 FDM（Bambu X2D）：适合快速打印结构件、外壳、支架与多色模型（日间 ≤ 3 小时）。",
      trackGuideSla: "选光固化树脂（Formlabs SLA）：适合精细小物、光滑表面、微缩件与透明模型；由管理员拼盘、清洗与固化。",
      labelName: "姓名",
      labelContact: "微信号",
      labelPartName: "模型名称",
      labelMaterial: "耗材颜色",
      labelMaterial1: "颜色 1（主体 / 底层）",
      labelMaterial2: "颜色 2（配色 / 顶层）",
      labelResin: "树脂型号",
      labelColorMode: "颜色模式",
      colorModeSingle: "单色打印",
      colorModeDouble: "双色打印 (2色AMS)",
      labelDualMethod: "双色打印方式",
      dualMethodLayerSwap: "按高度换色 (1+个.stl)",
      dualMethodTwoPart: "双模型拼装 (2个.stl)",
      dualMethodLayerSwapShort: "按高度换色",
      dualMethodTwoPartShort: "双模型拼装",
      dualCardSubLayerSwap: "按单一 Z 高度水平换色 · 适合标牌/凸字",
      dualCardSubTwoPart: "两个同原点 STL 拼装 · 支持任意 3D 配色",
      dualHintLayerSwap: "适合标牌、Logo、凸起文字或双色外壳。下一步 3D 预览中可自由拖动设置换色高度。",
      dualHintTwoPart: "请从同一 CAD 原点分别导出两个 .stl 零件，系统将自动按原坐标精准对齐。",
      routeHintFree: "自动匹配 {printers}（当前 {free} 台空闲）",
      routeHintBusy: "自动匹配 {printers}（当前忙碌，空闲后按序打印）",
      routeHintDualFree: "自动匹配 {printers}（已装 {colors} · 当前 {free} 台空闲）",
      routeHintDualBusy: "自动匹配 {printers}（已装 {colors} · 空闲后按序打印）",
      routeHintDualNone: "当前没有拓竹 X2D 同时装载 {colors}。",
      color2SameTooltip: "与颜色 1 相同",
      color2NoPrinterTooltip: "没有 X2D 同时装载 {c1} 与 {c2}",
      labelPreferredPrinter: "指定设备（可选）",
      anyPrinter: "任意空闲设备",
      labelTimeBucket: "预计耗时",
      labelDelivery: "文件方式",
      labelFileUpload: "3D 模型文件（仅支持 .stl，最多 10 个）",
      labelFileUploadPart1: "颜色 1 模型 (.stl): 主体零件",
      labelFileUpload2: "颜色 2 模型 (.stl): 配色零件",
      deliveryUpload: "上传模型文件",
      deliveryUsb: "自带 U 盘 / SD 卡",
      fileHint: "可上传 1 至 10 个 .stl 模型拼在一块底板打印（总计不超过 30 MB），立即显示尺寸与预计耗时。",
      fileHintTwoPart: "上传颜色 1 主体 .stl 文件（最大 30 MB），请与颜色 2 使用同一 CAD 原点导出。",
      fileHint2: "请从同一 CAD 原点分别导出两个 .stl 零件以自动对齐（最大 30 MB）。",
      stlLoadedDims: "{w} × {d} × {h} mm · 已就绪",
      stlLoadedDimsEst: "{w} × {d} × {h} mm · 预计 ~{time}",
      stlLoadedDimsEstOvernight: "{w} × {d} × {h} mm · 预计 ~{time} · 过夜",
      stlLoadedDualDimsEst: "合并尺寸 {w} × {d} × {h} mm · 预计 ~{time}",
      stlLoadedPart2Dims: "零件 2 已就绪 · {w} × {d} × {h} mm",
      stlLoadedPart2Ok: "零件 2 .stl 已就绪",
      stlNeedPart2: "零件 1 已就绪（{w} × {d} × {h} mm）· 请上传颜色 2 模型以估算总耗时",
      stlLoadedOk: "STL 已就绪 · 加入队列后自动计算精确时长",
      stlMultiSummaryFits: "{n} 个模型 · 适配 {bed} 底板 · 预计 ~{time}",
      stlMultiSummaryFitsOvernight: "{n} 个模型 · 适配 {bed} 底板 · 预计 ~{time} · 过夜",
      stlMultiSummaryExceeds: "{n} 个模型 · 超出 {bed} 底板 · 预计 ~{time}",
      stlMultiSummaryPending: "已选 {n} 个 .stl 文件 · 正在估算拼盘...",
      stlParsingPart: "解析几何中...",
      stlPartMetaEst: "{w} × {d} × {h} mm · ~{time}",
      stlPartUnparsed: "待管理员检查",
      stlAddMoreBtn: "+ 继续添加 .stl",
      stlSelectedPartsHead: "同盘已选模型（{n}/{max}）",
      stlQuotaInfo: "{used} / 30 MB",
      stlRemovePartLabel: "移除 {name}",
      stlMoreSuffix: "（另含 {n} 个）",
      labelStationCode: "4 位打印站验证码",
      labelResinAgreement: "树脂安全须知确认（必选）",
      resinRulesCheck: "我已阅读并同意：Formlabs 拼盘、酒精清洗与二次固化均由管理员操作，未佩戴丁腈手套不接触树脂或酒精。",
      labelNotes: "备注（可选）",
      submitNow: "提交任务",
      submitting: "提交中...",
      issueModalTitle: "报障 / 打印失败",
      labelPrinter: "设备",
      labelYourName: "你的姓名",
      labelQuickReason: "常见故障",
      labelIssueDetails: "故障说明",
      sendIssue: "提交报障",
      sending: "发送中...",
      statusFree: "空闲",
      statusPrinting: "打印中",
      statusAssigned: "已分配",
      awaitingPrinter: "等待打印机开始打印",
      openPartPreview: "放大预览 {name}",
      openCameraPreview: "放大查看 {name} 实时摄像头画面",
      closePartPreview: "关闭预览",
      previewSliceColors: "部分区域显示原始切片颜色。",
      previewMode3d: "3D 模型",
      previewModePng: "底板预览图",
      previewLoading3d: "正在加载 3D 模型...",
      preview3dHint: "拖动旋转 · 滚轮/双指缩放 · 右键/双指平移",
      preview3dUnavailable: "3D 预览不可用",
      statusDone: "已完成-请清底板",
      statusWashing: "IPA 清洗中",
      statusCuring: "UV 固化中",
      statusMaintenance: "维护中",
      statusQueued: "排队中",
      statusReady: "待取件",
      statusFailed: "失败",
      statusPickedUp: "已取件",
      statusCancelled: "已取消",
      fieldMaterial: "当前耗材",
      fieldActive: "当前任务",
      fieldBatch: "批次",
      batchPartCountOne: "1 个零件",
      batchPartsCount: "{n} 个零件",
      fieldIdle: "空闲待命",
      fieldRemaining: "预计剩余",
      fieldOverdue: "即将完成",
      btnReportIssue: "报障",
      btnQueueHere: "+ 排队",
      btnCancelJob: "取消任务",
      btnDismiss: "关闭",
      emptyFdmPrinters: "暂无 FDM 设备。",
      emptySlaPrinters: "暂无 Formlabs 设备。",
      emptySlaQueue: "当前无 Formlabs 树脂排队任务。",
      emptyFdmQueue: "当前无 FDM 排队任务。",
      poolCount: "同树脂池 {n} 件",
      queuePos: "第 {pos} 位",
      ticketQueuePos: "队列 #{pos}",
      estShort: "预估",
      exactCue: "X2D",
      slicingExactTime: "正在精确切片...",
      queueDualSwap: "{z}mm 换色",
      queueDualTwoPart: "双模型",
      queueTwoFilamentTesting: "我们仍在测试双耗材打印方案。此任务需要更多时间。",
      queueMultiParts: "{n} 个模型",
      queueMoreFiles: "{first} 等 {total} 个",
      tagDaytime: "日间",
      tagOvernight: "过夜",
      tagUsb: "U盘/SD",
      tagFile: "已上传",
      summaryLine: "{free}/{total} 空闲 · {queued} 排队 · {ready} 待取件",
      updatedAt: "同步于 {time}",
      deepLinkCopy: "已定位 {name}（{material}），提交时将自动预选。",
      errRequired: "请填写姓名、微信号/TG 和模型名称。",
      errMaterial: "请选择耗材或树脂型号。",
      errMaterial2: "双色打印请选择两种不同的耗材颜色。",
      errFileRequired: "请先上传 .stl 模型文件。",
      errFileExt: "请仅上传 .stl 格式文件。",
      errFileSize: "文件超过 30 MB 上限。",
      errMaxFiles: "单次拼盘最多上传 10 个 .stl 文件，超出请分两次提交。",
      errTotalFileSize: "所选 .stl 文件总大小超过 30 MB 上限。",
      errMultiDuplicate: "已跳过重复添加的文件。",
      errFile2Required: "请先上传颜色 2 的 .stl 模型文件。",
      errFile2Ext: "颜色 2 模型仅支持 .stl 格式。",
      errFile2Size: "颜色 2 文件超过 30 MB 上限。",
      errStationCode: "请输入墙上海报标注的 4 位验证码。",
      errResinRules: "请先勾选同意 Formlabs 树脂安全须知。",
      errIssueFields: "请选择设备、填写姓名并描述故障。",
      errNetwork: "网络错误，请检查连接后重试。",
      uploadProgress: "正在上传 {percent}%",
      uploadFinishing: "正在确认排队凭证…",
      errUploadRetry: "连接中断。请选择确认以继续上传。",
      errUploadLogin: "请登录 Mu Pass，然后选择确认以继续上传。",
      toastSubmitted: "任务单 {code} 已加入队列。",
      toastSubmittedSlicing: "已加入队列 {code}（预计 ~{time}）· 正在计算 X2D 精确时长...",
      toastSubmittedWithTime: "已加入队列 {code}（预计 ~{time}）。",
      toastCancelled: "任务单 {code} 已取消。",
      toastIssueSent: "故障已上报管理员。",
      confirmCancel: "确定取消排队任务 {code}？",
      ticketArchived: "已完成或已归档",
      ticketEta: "预计剩余 {eta}",
      bucketShort: "<1小时",
      bucketMed: "1-3小时",
      bucketLong: "3-6小时",
      bucketOvernight: "过夜",
      issuePreset1: "炒面 / 模型翘边脱落",
      issuePreset2: "喷嘴堵塞 / 不出丝",
      issuePreset3: "成品粘在底板未取走",
      issuePreset4: "耗材或树脂不足",
      openIssuesFlag: "{n} 条未处理报障",
      backToAll: "← 全部设备",
      openDetails: "详情 →",
      queueOnMachine: "+ 提交打印任务",
      detailQueueTitle: "{name} 可打印队列",
      detailReadyTitle: "已完成待取件",
      detailEmptyQueue: "{name} 暂无排队任务，立即提交文件排在第一位。",
      detailRulesTitle: "设备规则与安全",
      detailSpoolsHint: "AMS 2 Pro 耗材槽（从左到右）",
      detailResinHint: "当前安装的树脂槽",
      detailSharedNote: "包含 {n} 个颜色匹配的 {track} 队列任务可在此设备打印。",
      fdmRule1: "上传 .stl 模型文件（最大 30 MB），管理员切片并评估打印时长。",
      fdmRule2: "日间单次上限 {hours} 小时，更长任务安排在过夜时段。",
      fdmRule3: "管理员确认底板已清理后启动打印。",
      slaRule1: "上传 .stl 模型文件（最大 30 MB），管理员按同型号树脂拼盘打印。",
      slaRule2: "管理员负责取板、IPA 清洗 (W) 与 UV 固化 (C)。",
      slaRule3: "接触未固化树脂或 IPA 时必须佩戴丁腈手套。",
      previewAndConfirm: "预览并确认 →",
      preparingPreview: "正在加载 3D 预览...",
      confirmModalTitle: "确认 3D 打印预览",
      stepFillDetails: "1. 填写信息",
      stepPreviewConfirm: "2. 3D 预览",
      confirmDragHint: "拖动旋转，查看模型在打印底板上的摆放",
      loading3d: "正在加载 3D 预览...",
      overhangLegend: "悬垂面 (>45°)",
      resetView: "重置视角",
      btnZoomPart: "放大模型",
      btnZoomParts: "放大模型组",
      btnFullBed: "完整底板",
      btnBackEdit: "← 返回修改",
      btnConfirmJoin: "确认并加入队列",
      confirmTrackFdm: "FDM · 拓竹 X2D",
      confirmTrackSla: "Formlabs 光固化",
      confirmBedFits: "适配 {bed} mm 底板",
      confirmBedExceeds: "超出打印尺寸（{bed} mm）",
      confirmMultiBedExceeds: "模型总尺寸超出单块底板，请移除部分模型或分两次提交",
      confirmPartsOnPlateBadge: "同盘 {n} 个模型",
      confirmLabelParts: "模型列表（{n}）",
      confirmTooSmall: "尺寸过小（< 5 mm）· 请检查导出单位",
      confirmSupportsNeeded: "可能需要支撑（悬垂 {pct}%）",
      confirmOvernightNote: "自动进入过夜队列（超过日间 {hours} 小时上限）",
      confirmEstimateFdm: "约 {weight}g · 预计 {time}，管理员确认精确时长",
      confirmEstimateSla: "约 {vol} mL · 预计 {time}，管理员确认精确时长",
      confirmEstimateFallback: "管理员将检查文件并确认精确打印时长",
      confirmPreviewUnavailable: "无法解析此 .stl 的 3D 预览 · 请检查导出或提交由管理员人工检查。",
      confirmLabelDimensions: "模型尺寸",
      confirmLabelMaterial: "耗材与匹配设备",
      confirmLabelResin: "树脂与匹配设备",
      confirmLabelEstimate: "预计打印时长",
      confirmExpectFdm: "当前为几何预估 · 加入队列后 5-15 秒内将自动更新拓竹 X2D 精确切片时长",
      confirmExpectSla: "当前为预计耗时 · 管理员拼盘后确认最终 Formlabs 打印时长",
      confirmDualBadgeSwap: "双色 · {z}mm 换色",
      confirmDualBadgeTwoPart: "双色 · 双模型",
      swapHeightLabel: "换色高度",
      swapLayerLabel: "第 {n} 层",
      swapBottomTop: "底层（{c1}）：0 -> {z} mm · 顶层（{c2}）：{z} -> {h} mm",
      dualLegendBase: "主体",
      dualLegendAccent: "配色",
      confirmLabelMaker: "提交人",
      confirmBedLabel: "{bed} mm 底板",
      stlCopiesLabel: "份数",
      stlDecCopiesLabel: "减少 {name} 的打印份数",
      stlIncCopiesLabel: "增加 {name} 的打印份数",
      stlSelectedCopiesHead: "{files} 个文件 · 共 {total} 份（上限 {max}）",
      stlTwoPartCopiesHead: "双色拼装份数：×{n}（上限 {max}）",
      stlSingleCopiesFits: "×{n} 份 · 适配 {bed} mm 底板 · 预计约 {time}",
      stlSingleCopiesFitsOvernight: "×{n} 份 · 适配 {bed} mm 底板 · 预计约 {time} · 过夜队列",
      stlSingleCopiesExceeds: "×{n} 份超出 {bed} mm 底板 · 请减少份数或分批提交 · 预计约 {time}",
      queueCopiesBadge: "×{n}份",
      queueMultiCopiesBadge: "{files}模型 · ×{total}份",
      confirmCopiesBadge: "同盘 ×{n} 份",
      errMaxCopies: "单次提交同盘最多支持 {max} 份模型。",
      errStlViewerLoad: "无法加载 3D 预览组件，请检查网络后重试。"
    }
  };

  let lang = localStorage.getItem(STORAGE_LANG) === "zh" ? "zh" : "en";
  let state = null;
  let serverOffsetMs = 0;
  let deepLinkMachineId = new URLSearchParams(window.location.search).get("machine") || "";

  let formTrack = "fdm";
  let formColorMode = "single"; // "single" | "layer_swap" | "two_part"
  let formDualMethod = "layer_swap"; // "layer_swap" | "two_part"
  let formMaterial = "";
  let formSecondaryMaterial = "";
  let formSwapZ = null;
  let formTimeBucket = "1-3h";
  let formDelivery = "upload";

  let submitStep = "form"; // "form" | "confirm"
  let activePublicModal = null;
  const publicModalInstances = new Map();
  let stlViewerLoadPromise = null;
  let selectedStlFiles = []; // [{ key, file, buffer, mesh, parsed }]
  let lastAutoPartName = "";
  let cachedStlFile = null;
  let cachedStlBuffer = null;
  let cachedStlMesh = null;
  let cachedStlFile2 = null;
  let cachedStlBuffer2 = null;
  let cachedStlMesh2 = null;
  let confirmViewerHandle = null;
  let confirmZoomToPart = false;
  let confirmSubmitting = false;
  let pendingJobUpload = null;
  let unsavedTickets = null;
  let fastPollTimer = null;
  let fastPollRemaining = 0;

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
    if (diffMs <= 0) return t("fieldOverdue");
    const totalMin = Math.ceil(diffMs / 60000);
    const h = Math.floor(totalMin / 60);
    const m = totalMin % 60;
    if (h > 0) return h + "h " + String(m).padStart(2, "0") + "m";
    return m + "m";
  }

  function formatClock(iso) {
    const d = iso ? new Date(iso) : new Date();
    if (Number.isNaN(d.getTime())) return "";
    return String(d.getHours()).padStart(2, "0") + ":" + String(d.getMinutes()).padStart(2, "0");
  }

  function loadTickets() {
    if (unsavedTickets) return unsavedTickets;
    try {
      const raw = JSON.parse(localStorage.getItem(STORAGE_TICKETS) || "[]");
      return Array.isArray(raw) ? raw : [];
    } catch (_) {
      return [];
    }
  }

  function saveTickets(list) {
    const tickets = list.slice(0, 6);
    try {
      localStorage.setItem(STORAGE_TICKETS, JSON.stringify(tickets));
      unsavedTickets = null;
    } catch (_) {
      unsavedTickets = tickets;
    }
  }

  function showToast(msg, isError) {
    const stack = $("toastStack");
    const el = document.createElement("div");
    el.className = "toast" + (isError ? " toast--error" : "");
    el.textContent = msg;
    stack.appendChild(el);
    window.setTimeout(() => {
      el.remove();
    }, 3600);
  }

  function statusInfo(status, endsAt) {
    switch (status) {
      case "check_printer":
        return { cls: "pill--queued", text: t("slaCheckPrinter") };
      case "free":
        return { cls: "pill--free", text: t("statusFree") };
      case "printing": {
        const rem = formatRemaining(endsAt);
        return { cls: "pill--printing", text: rem ? t("statusPrinting") + " · " + rem : t("statusPrinting") };
      }
      case "assigned":
        return { cls: "pill--queued", text: t("statusAssigned") };
      case "done_clear_bed":
        return { cls: "pill--done", text: t("statusDone") };
      case "washing":
        return { cls: "pill--washing", text: t("statusWashing") };
      case "curing":
        return { cls: "pill--curing", text: t("statusCuring") };
      case "maintenance":
        return { cls: "pill--maintenance", text: t("statusMaintenance") };
      case "ready":
        return { cls: "pill--ready", text: t("statusReady") };
      case "queued":
        return { cls: "pill--queued", text: t("statusQueued") };
      case "failed":
        return { cls: "pill--failed", text: t("statusFailed") };
      case "picked_up":
        return { cls: "pill--tag", text: t("statusPickedUp") };
      case "cancelled":
        return { cls: "pill--tag", text: t("statusCancelled") };
      default:
        return { cls: "pill--tag", text: String(status || "").toUpperCase() };
    }
  }

  function applyStaticTranslations() {
    document.documentElement.lang = lang === "zh" ? "zh-CN" : "en";
    document.querySelectorAll("[data-i18n]").forEach((el) => {
      const key = el.getAttribute("data-i18n");
      if (key === "ruleDaytime1") {
        const hours = (state && state.settings && state.settings.daytime_cap_hours) || 3;
        el.textContent = t(key, { hours });
      } else {
        el.textContent = t(key);
      }
    });
    document.querySelectorAll(".lang-btn").forEach((btn) => {
      btn.classList.toggle("is-active", btn.getAttribute("data-lang") === lang);
    });
    const matLabel = $("materialLabel");
    if (matLabel) {
      if (formTrack === "sla") {
        matLabel.textContent = t("labelResin");
      } else {
        matLabel.textContent = getEffectiveColorMode() === "single" ? t("labelMaterial") : t("labelMaterial1");
      }
    }
    const fileLabel1 = $("fileLabel1");
    if (fileLabel1) {
      fileLabel1.textContent = getEffectiveColorMode() === "two_part" ? t("labelFileUploadPart1") : t("labelFileUpload");
    }
    const modalTitle = $("submitModalTitle");
    if (modalTitle) {
      modalTitle.textContent = submitStep === "confirm" ? t("confirmModalTitle") : t("submitModalTitle");
    }
    const zoomBtn = $("confirmZoomBtn");
    if (zoomBtn) {
      const multiParts = selectedStlFiles.length > 1 && getEffectiveColorMode() !== "two_part";
      zoomBtn.textContent = confirmZoomToPart ? t("btnFullBed") : t(multiParts ? "btnZoomParts" : "btnZoomPart");
    }
    const confirmBtn = $("confirmSubmitBtn");
    if (confirmBtn && confirmSubmitting) {
      confirmBtn.textContent = t("submitting");
    }
  }

  function getPresets() {
    const p = (state && state.presets) || {};
    return {
      resins: Array.isArray(p.resins) && p.resins.length ? p.resins : ["Grey V5", "Tough 2000", "Clear", "Draft", "Any"],
      filaments: Array.isArray(p.filaments) && p.filaments.length ? p.filaments : ["PLA Any", "PLA Black", "PLA White", "PETG", "TPU"]
    };
  }

  function renderAll() {
    if (!state) return;
    const opener = document.activeElement?.closest("[data-report-printer], [data-submit-printer]");
    applyStaticTranslations();

    const settings = state.settings || {};
    const printers = Array.isArray(state.printers) ? state.printers : [];
    const jobs = state.jobs || {};
    const activeJobs = Array.isArray(jobs.active) ? jobs.active : [];
    const queuedFdm = Array.isArray(jobs.queued_fdm) ? jobs.queued_fdm : [];
    const queuedSla = Array.isArray(jobs.queued_sla) ? jobs.queued_sla : [];
    const hwQueuedFdm = queuedFdm.filter((j) => !j.non_hardware);
    const hwQueuedSla = queuedSla.filter((j) => !j.non_hardware);
    const asideJobs = queuedFdm.filter((j) => j.non_hardware).concat(queuedSla.filter((j) => j.non_hardware));
    const readyJobs = Array.isArray(jobs.ready) ? jobs.ready : [];
    const batches = Array.isArray(state.batches) ? state.batches : [];
    const openIssues = Array.isArray(state.open_issues) ? state.open_issues : [];

    // Summary & banners
    const freeCount = printers.filter((printer) => displayedPrinterStatus(printer) === "free").length;
    $("stationSummary").textContent = t("summaryLine", {
      free: freeCount,
      total: printers.length,
      queued: hwQueuedFdm.length + hwQueuedSla.length,
      ready: readyJobs.length
    });
    $("lastUpdated").textContent = t("updatedAt", { time: formatClock(state.server_time) });

    const intakeOpen = settings.intake_open !== false;
    $("pausedBanner").hidden = intakeOpen;
    const openBtn = $("openSubmitBtn");
    openBtn.disabled = !intakeOpen;
    openBtn.classList.toggle("is-closed", !intakeOpen);
    openBtn.setAttribute("aria-disabled", intakeOpen ? "false" : "true");
    if ($("openSubmitMain")) {
      $("openSubmitMain").textContent = t(intakeOpen ? "submitPrintJob" : "submitPrintClosed");
    }
    if ($("openSubmitSub")) {
      $("openSubmitSub").textContent = t(intakeOpen ? "submitPrintSub" : "submitPrintClosedSub");
    }
    $("deepLinkSubmitBtn").disabled = !intakeOpen;
    if (!intakeOpen && $("submitModal") && !$("submitModal").hidden) {
      closeSubmitModal();
    }

    const ann = (settings.announcement || "").trim();
    $("announcementBanner").hidden = !ann;
    $("announcementText").textContent = ann;

    // Deep link -> dedicated printer page view
    const focusedPrinter = deepLinkMachineId ? printers.find((p) => p.id === deepLinkMachineId) : null;
    $("deepLinkBanner").hidden = true;

    // My Tickets banner
    renderMyTickets(activeJobs, queuedFdm, queuedSla, readyJobs, printers);

    const activeJobMap = new Map(activeJobs.map((j) => [j.id, j]));
    const readyJobMap = new Map(readyJobs.map((j) => [j.id, j]));
    const batchMap = new Map(batches.map((b) => [b.id, b]));
    const issueCountByPrinter = new Map();
    openIssues.forEach((iss) => {
      if (!iss.resolved) {
        issueCountByPrinter.set(iss.printer_id, (issueCountByPrinter.get(iss.printer_id) || 0) + 1);
      }
    });

    const overviewEl = $("overviewView");
    const detailEl = $("printerDetailView");
    const stationBar = document.querySelector(".station-bar");
    if (focusedPrinter && detailEl && overviewEl) {
      overviewEl.hidden = true;
      if (stationBar) stationBar.hidden = true;
      detailEl.hidden = false;
      detailEl.innerHTML = renderPrinterDetail(
        focusedPrinter,
        printers,
        activeJobMap,
        batchMap,
        issueCountByPrinter,
        hwQueuedFdm,
        hwQueuedSla,
        readyJobs,
        intakeOpen,
        settings
      );
      document.title = focusedPrinter.name + " · mushenzhen 3D Print Station";
    } else {
      if (overviewEl) overviewEl.hidden = false;
      if (stationBar) stationBar.hidden = false;
      if (detailEl) {
        detailEl.hidden = true;
        detailEl.innerHTML = "";
      }
      document.title = "mushenzhen 3D Print Station";
    }

    // Ready for Pickup
    $("pickupCount").textContent = String(readyJobs.length);
    $("pickupSection").hidden = readyJobs.length === 0;
    $("pickupGrid").innerHTML = readyJobs.map(renderPickupCard).join("");

    // Live Machine Board split FDM vs Formlabs SLA
    const fdmPrinters = printers.filter((p) => p.track !== "sla");
    const slaPrinters = printers.filter((p) => p.track === "sla");
    $("fleetCount").textContent = String(printers.length);

    $("fdmGrid").innerHTML = fdmPrinters.length
      ? fdmPrinters.map((p) => renderMachineCard(p, activeJobMap, batchMap, issueCountByPrinter, intakeOpen, readyJobMap)).join("")
      : '<div class="empty-box">' + escapeHtml(t("emptyFdmPrinters")) + "</div>";

    $("slaGrid").innerHTML = slaPrinters.length
      ? slaPrinters.map((p) => renderMachineCard(p, activeJobMap, batchMap, issueCountByPrinter, intakeOpen, readyJobMap)).join("")
      : '<div class="empty-box">' + escapeHtml(t("emptySlaPrinters")) + "</div>";

    const qSec = $("queuesSection");
    if (qSec) {
      qSec.hidden = hwQueuedFdm.length === 0 && hwQueuedSla.length === 0;
    }

    // Formlabs SLA Queue grouped by resin (hardware builds)
    $("slaQueueCount").textContent = String(hwQueuedSla.length);
    if (!hwQueuedSla.length) {
      $("slaQueueContainer").innerHTML = '<div class="empty-box">' + escapeHtml(t("emptySlaQueue")) + "</div>";
    } else {
      const groups = new Map();
      hwQueuedSla.forEach((j) => {
        const key = j.material || "Any";
        if (!groups.has(key)) groups.set(key, []);
        groups.get(key).push(j);
      });
      let html = "";
      groups.forEach((list, resin) => {
        html += '<div class="resin-group">';
        html += '<div class="resin-group-head">';
        html += '<span class="resin-group-title">' + escapeHtml(resin) + "</span>";
        html += '<span class="resin-pool-badge">' + escapeHtml(t("poolCount", { n: list.length })) + "</span>";
        html += "</div>";
        html += '<ul class="queue-list">';
        list.forEach((j, idx) => {
          html += renderQueueRow(j, idx + 1);
        });
        html += "</ul></div>";
      });
      $("slaQueueContainer").innerHTML = html;
    }

    // FDM Queue ordered list (hardware builds)
    $("fdmQueueCount").textContent = String(hwQueuedFdm.length);
    if (!hwQueuedFdm.length) {
      $("fdmQueueContainer").innerHTML = '<div class="empty-box">' + escapeHtml(t("emptyFdmQueue")) + "</div>";
    } else {
      $("fdmQueueContainer").innerHTML =
        '<ul class="queue-list">' +
        hwQueuedFdm.map((j, idx) => renderQueueRow(j, idx + 1)).join("") +
        "</ul>";
    }

    // Set-Aside Non-Hardware Section
    const asideSec = $("nonHardwareSection");
    if (asideSec) {
      asideSec.hidden = asideJobs.length === 0;
      if ($("nonHardwareCount")) $("nonHardwareCount").textContent = String(asideJobs.length);
      if ($("nonHardwareContainer")) {
        $("nonHardwareContainer").innerHTML = asideJobs.length
          ? '<ul class="queue-list">' +
            asideJobs.map((j) => renderQueueRow(j, j.track === "sla" ? "SLA" : "FDM", true)).join("") +
            "</ul>"
          : "";
      }
    }
    document.querySelectorAll("[data-preview-recolor]").forEach((button) => {
      const image = button.querySelector("img");
      getPartPreview(button).then((preview) => { image.src = preview.src; });
    });
    if (opener && !opener.isConnected) focusPublicModalOpener(opener);
  }

  const MATERIAL_SWATCHES = new Map([
    ["green", "#00864b"],
    ["blue", "#2453cc"],
    ["black", "#222326"],
    ["white", "#ffffff"],
    ["purple", "#7354bd"],
    ["yellow", "#f5ce19"],
    ["red", "#d62828"],
    ["orange", "#f58a00"],
    ["pink", "#e05a9a"],
    ["brown", "#795e4b"],
    ["silver", "#b5bac2"],
    ["gold", "#d4a22a"],
    ["cyan", "#0097a7"],
    ["teal", "#0097a7"],
    ["grey v5", "#81858b"],
    ["gray v5", "#81858b"],
    ["grey", "#81858b"],
    ["gray", "#81858b"],
    ["tough 2000", "#5d6269"],
    ["draft", "#9da3aa"],
    ["clear", "repeating-linear-gradient(135deg, #fff 0 3px, #dce4e9 3px 6px)"],
  ]);

  function lookupMaterialSwatch(label) {
    const key = String(label || "").trim().toLowerCase();
    if (!key) return null;
    if (MATERIAL_SWATCHES.has(key)) return MATERIAL_SWATCHES.get(key);
    for (const token of key.split(/[\s/+_-]+/)) {
      if (MATERIAL_SWATCHES.has(token)) return MATERIAL_SWATCHES.get(token);
    }
    return null;
  }

  function formatTrayLabel(tr) {
    if (!tr) return "";
    const colorName = String(tr.color_name || "").trim();
    const type = String(tr.type || "").trim();
    if (colorName) {
      if (!type || type.toUpperCase() === "PLA") return colorName;
      return type + " " + colorName;
    }
    return type || String(tr.sub_brand || "").trim();
  }

  function renderLoadedMaterials(printer) {
    const trays = printer && printer.telemetry && Array.isArray(printer.telemetry.ams_trays)
      ? printer.telemetry.ams_trays.filter((tr) => tr && (tr.color_name || tr.type || tr.sub_brand) && /^#[0-9a-fA-F]{6}$/.test(tr.color || ""))
      : [];
    if (trays.length) {
      const chips = trays.map((tr) => {
        const label = formatTrayLabel(tr);
        const bg = String(tr.color_name || "").trim().toLowerCase() === "clear"
          ? (lookupMaterialSwatch("clear") || tr.color)
          : tr.color;
        return (
          '<span class="material-chip">' +
          '<span class="material-swatch" aria-hidden="true" style="background:' + escapeHtml(bg) + '"></span>' +
          escapeHtml(label) +
          "</span>"
        );
      });
      return '<span class="material-chips">' + chips.join("") + "</span>";
    }
    const raw = String((printer && printer.material) || "").trim();
    if (!raw) return "";
    const items = raw.split(",").map((s) => s.trim()).filter(Boolean);
    const resolved = items.map((label) => ({ label, bg: lookupMaterialSwatch(label) }));
    if (!resolved.length || resolved.some((item) => !item.bg)) {
      return escapeHtml(raw);
    }
    const chips = resolved.map((item) =>
      '<span class="material-chip">' +
      '<span class="material-swatch" aria-hidden="true" style="background:' + item.bg + '"></span>' +
      escapeHtml(item.label) +
      "</span>"
    );
    return '<span class="material-chips">' + chips.join("") + "</span>";
  }

  const TELEMETRY_STALE_MS = 5 * 60 * 1000;

  function getTelemetryFreshness(printer) {
    if (!printer || !printer.telemetry || !printer.telemetry_updated_at) return null;
    const updatedMs = Date.parse(printer.telemetry_updated_at);
    if (!Number.isFinite(updatedMs)) return null;
    const ageMs = Math.max(0, nowMs() - updatedMs);
    const ageMin = Math.floor(ageMs / 60000);
    return { fresh: ageMs <= TELEMETRY_STALE_MS, ageMin };
  }

  function renderTelemetryBadge(freshness) {
    if (!freshness) return "";
    if (freshness.fresh) {
      const label = freshness.ageMin < 1
        ? t("telemetryLiveNow")
        : t("telemetryLiveMin", { m: freshness.ageMin });
      return '<div class="telemetry-badge telemetry-badge--live"><span class="telemetry-dot" aria-hidden="true"></span>' + escapeHtml(label) + "</div>";
    }
    const label = freshness.ageMin >= 60
      ? t("telemetryPausedHr", { h: Math.floor(freshness.ageMin / 60) })
      : t("telemetryPausedMin", { m: freshness.ageMin });
    return '<div class="telemetry-badge telemetry-badge--stale" role="status">' + escapeHtml(label) + "</div>";
  }

  function reportedSlaStatus(printer) {
    const telemetry = printer.telemetry;
    if (telemetry?.source !== "formlabs_cloud") return null;
    return ["free", "printing", "done_clear_bed", "maintenance"].includes(telemetry.printer_status)
      ? telemetry.printer_status : null;
  }

  function isSlaPlateCleared(printer) {
    if (!printer || printer.track !== "sla" || !printer.plate_cleared_at) return false;
    const clearedMs = Date.parse(printer.plate_cleared_at);
    if (!Number.isFinite(clearedMs)) return false;
    const phys = printer.physical_status || printer.status;
    if (printer.active_batch_id || phys === "printing" || phys === "maintenance") return false;
    const tel = printer.telemetry || null;
    if (tel && tel.source === "formlabs_cloud") {
      const freshness = getTelemetryFreshness(printer);
      if (freshness?.fresh && tel.printer_status === "printing") return false;
      const finishedMs = tel.last_print_finished_at ? Date.parse(tel.last_print_finished_at) : NaN;
      if (Number.isFinite(finishedMs) && clearedMs < finishedMs) return false;
    }
    return true;
  }

  function displayedPrinterStatus(printer, freshness = getTelemetryFreshness(printer)) {
    if (printer.track !== "sla") return printer.status;
    const reported = freshness?.fresh ? reportedSlaStatus(printer) : null;
    if (reported === "printing") return "printing";
    if (isSlaPlateCleared(printer)) return "free";
    return reported || "check_printer";
  }

  function formatSlaReportTime(value) {
    if (!value || !Number.isFinite(Date.parse(value))) return "";
    return new Intl.DateTimeFormat(lang === "zh" ? "zh-CN" : "en-GB", {
      month: "short", day: "numeric", hour: "2-digit", minute: "2-digit",
      hourCycle: "h23", timeZone: "Asia/Shanghai",
    }).format(new Date(value));
  }

  function renderPrinterTelemetry(printer, status, freshness, activeBatch) {
    if (printer.track !== "sla") return renderTelemetryBadge(freshness);
    const reported = reportedSlaStatus(printer);
    const lastReport = formatSlaReportTime(printer.telemetry_updated_at);
    const plateCleared = status === "free" && isSlaPlateCleared(printer);
    const clearedStamp = plateCleared ? formatSlaReportTime(printer.plate_cleared_at) : "";
    const badge = plateCleared
      ? '<div class="telemetry-badge telemetry-badge--live"><span class="telemetry-dot" aria-hidden="true"></span>' +
        escapeHtml(clearedStamp ? t("slaPlateEmpty", { time: clearedStamp }) : t("slaPlateEmptyShort")) + "</div>"
      : (status === "check_printer"
          ? '<div class="telemetry-badge telemetry-badge--stale" role="status">' +
            escapeHtml(reported && lastReport
              ? t("slaLastReported", { status: statusInfo(reported).text, time: lastReport })
              : t("slaStatusUnavailable")) + "</div>"
          : renderTelemetryBadge(freshness));
    const finishedAt = formatSlaReportTime(printer.telemetry?.last_print_finished_at);
    const lines = [];
    const finishAlreadyShown = status === "check_printer" && reported === "done_clear_bed" && lastReport === finishedAt;
    if (finishedAt && !finishAlreadyShown) lines.push(t("slaLastFinished", { time: finishedAt }));
    if (activeBatch && activeBatch.status !== status) {
      lines.push(t("slaBatchStatus", { status: statusInfo(activeBatch.status).text }));
    }
    return badge + lines.map((line) => '<div class="machine-model">' + escapeHtml(line) + "</div>").join("");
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
      trays.forEach((tr) => push(formatTrayLabel(tr)));
    }
    if (!out.length && printer && printer.material) {
      String(printer.material).split(",").forEach(push);
    }
    return out;
  }

  function getEffectiveColorMode() {
    return formTrack === "fdm" ? formColorMode : "single";
  }

  function parseIsoMs(iso) {
    if (!iso) return NaN;
    const raw = String(iso).trim();
    if (!raw) return NaN;
    if (/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}/.test(raw)) {
      return Date.parse(raw.replace(" ", "T") + "Z");
    }
    return Date.parse(raw);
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

  function renderInlineMaterialSwatches(jobOrMaterial, secondaryMaterial) {
    let mats;
    if (jobOrMaterial && typeof jobOrMaterial === "object") {
      mats = getJobMaterials(jobOrMaterial);
    } else {
      mats = parseMaterialList(jobOrMaterial);
      const sec = String(secondaryMaterial || "").trim();
      if (sec && !mats.some((m) => m.toLowerCase() === sec.toLowerCase())) {
        mats.push(sec);
      }
    }
    if (!mats.length) return "";
    const parts = mats.map((label) => {
      const bg = lookupMaterialSwatch(label);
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

  function getMatchingPrinters(track, material) {
    const printers = ((state && state.printers) || []).filter((p) => p.track === track);
    return printers.filter((p) => printerMatchesMaterial(p, material));
  }

  function getDualColorInfo() {
    const fdmPrinters = ((state && state.printers) || []).filter((p) => p.track !== "sla");
    const colors = [];
    const seen = new Set();
    const partnerMap = new Map(); // lower -> Set<lower>
    let hasLivePairs = false;

    const addColor = (mat) => {
      const clean = String(mat || "").trim();
      const key = clean.toLowerCase();
      if (!clean || key === "any" || key === "pla any") return;
      if (!seen.has(key)) {
        seen.add(key);
        colors.push(clean);
      }
      if (!partnerMap.has(key)) partnerMap.set(key, new Set());
    };

    fdmPrinters.forEach((p) => {
      const mats = extractPrinterMaterials(p).filter((m) => {
        const k = m.toLowerCase();
        return k && k !== "any" && k !== "pla any";
      });
      mats.forEach(addColor);
      if (mats.length >= 2) {
        hasLivePairs = true;
        for (let i = 0; i < mats.length; i++) {
          const k1 = mats[i].toLowerCase();
          for (let j = 0; j < mats.length; j++) {
            const k2 = mats[j].toLowerCase();
            if (k1 !== k2) partnerMap.get(k1).add(k2);
          }
        }
      }
    });

    if (!colors.length) {
      getSubmitMaterials("fdm").forEach(addColor);
    }

    if (!hasLivePairs && colors.length >= 2) {
      // Fallback when no live printer has >=2 colors loaded
      colors.forEach((c1) => {
        const k1 = c1.toLowerCase();
        colors.forEach((c2) => {
          const k2 = c2.toLowerCase();
          if (k1 !== k2) partnerMap.get(k1).add(k2);
        });
      });
    }

    return { colors, partnerMap, hasLivePairs };
  }

  function getJobTimeInfo(job) {
    const pf = (job && job.preflight) || null;
    const sliced = Boolean(pf && pf.sliced && pf.est_minutes);
    const estMinutes = Number((pf && pf.est_minutes) || (job && job.est_minutes) || 0);
    const weightG = pf && pf.weight_g != null ? pf.weight_g : null;
    const volumeMl = pf && pf.volume_ml != null ? pf.volume_ml : null;
    const createdMs = job && job.created_at ? parseIsoMs(job.created_at) : NaN;
    const ageSec = Number.isFinite(createdMs) ? Math.max(0, (nowMs() - createdMs) / 1000) : Infinity;
    const isSlicing = Boolean(
      job &&
      job.track === "fdm" &&
      job.delivery_mode === "upload" &&
      !sliced &&
      ageSec < 120
    );
    const capHours = (state && state.settings && state.settings.daytime_cap_hours) || 3;
    const capMin = capHours * 60;
    const isOvernight = Boolean(
      job && (
        job.time_bucket === "overnight" ||
        (pf && pf.auto_overnight) ||
        (estMinutes > capMin)
      )
    );
    return { sliced, estMinutes, weightG, volumeMl, isSlicing, isOvernight };
  }

  function getSubmitMaterials(track) {
    const printers = ((state && state.printers) || []).filter((p) => p.track === track);
    const list = [];
    const seen = new Set();
    printers.forEach((p) => {
      extractPrinterMaterials(p).forEach((mat) => {
        const key = mat.toLowerCase();
        if (!seen.has(key)) {
          seen.add(key);
          list.push(mat);
        }
      });
    });
    if (list.length) {
      if (list.length > 1 && !seen.has("any")) {
        list.push("Any");
      }
      return list;
    }
    const presets = getPresets();
    return track === "sla" ? presets.resins : presets.filaments;
  }

  function navigateToMachine(machineId) {
    const cleanId = String(machineId || "").trim();
    deepLinkMachineId = cleanId;
    const baseUrl = (BASE || "") + "/";
    const nextUrl = cleanId ? baseUrl + "?machine=" + encodeURIComponent(cleanId) : baseUrl;
    if (window.location.pathname + window.location.search !== nextUrl) {
      window.history.pushState({ machine: cleanId }, "", nextUrl);
    }
    renderAll();
    window.scrollTo({ top: 0, behavior: "instant" });
  }

  function renderPrinterPhoto(printer, cls, width, height, lazy, altText) {
    const modelPhoto = PRINTER_PHOTOS.get((printer.model || "").trim().toLowerCase());
    const stem = modelPhoto === "formlabs_ruby" && printer.id === "05-quartz"
      ? "formlabs_quartz"
      : modelPhoto;
    if (!stem) return "";
    const webpUrl = BASE + "/static/hardware/" + stem + ".webp?v=" + ASSET_V;
    const pngUrl = BASE + "/static/hardware/" + stem + ".png?v=" + ASSET_V;
    return (
      '<picture class="machine-photo-wrap">' +
      '<source srcset="' + webpUrl + '" type="image/webp">' +
      '<img class="' + cls + '" src="' + pngUrl +
      '" alt="' + escapeHtml(altText) + '" width="' + width + '" height="' + height + '"' +
      (lazy ? ' loading="lazy"' : "") + ' decoding="async">' +
      "</picture>"
    );
  }

  function getCameraBadgeInfo(ts, kind, hiddenFromPublic) {
    const updatedMs = ts ? Date.parse(ts) : NaN;
    const ageMs = Number.isFinite(updatedMs) ? Math.max(0, nowMs() - updatedMs) : NaN;
    const ageMin = Number.isFinite(ageMs) ? Math.floor(ageMs / 60000) : NaN;
    const isPostPrint = kind === "post_print";
    const isFresh = !isPostPrint && Number.isFinite(ageMin) && ageMin <= 2;
    const clock = formatClock(ts);
    let label = "CAM";
    if (isPostPrint) {
      const stamp = formatSlaReportTime(ts) || clock;
      if (lang === "zh") {
        label = stamp ? "上次打印 · " + stamp : "上次打印照片";
      } else {
        label = stamp ? "LAST PRINT · " + stamp : "LAST PRINT";
      }
    } else if (Number.isFinite(ageMin)) {
      if (ageMin < 1) label = clock ? "CAM · " + clock + " · LIVE" : "CAM · LIVE";
      else if (ageMin < 60) label = "CAM · " + ageMin + "M AGO";
      else label = "CAM · " + Math.floor(ageMin / 60) + "H AGO";
    } else if (clock) {
      label = "CAM · " + clock;
    }
    if (hiddenFromPublic) {
      label += lang === "zh" ? " · 仅管理员" : " · ADMIN";
    }
    return { ageMin, isFresh, isPostPrint, label };
  }

  const LIVE_CAM_MAX_AGE_MIN = 5;
  const POST_PRINT_PHOTO_MAX_AGE_MIN = 120;

  function renderCameraFrame(printer, isHero, displayStatus) {
    if (!printer || !printer.has_snapshot) return "";
    const ts = printer.snapshot_updated_at || "";
    const kind = printer.snapshot_kind || "live";
    const info = getCameraBadgeInfo(ts, kind, Boolean(printer.hidden_from_public));
    const snapMs = ts ? Date.parse(ts) : NaN;
    const isPrintingNow = displayStatus === "printing" || printer.status === "printing";
    const clearedMs = printer.plate_cleared_at ? Date.parse(printer.plate_cleared_at) : NaN;
    if (Number.isFinite(snapMs) && Number.isFinite(clearedMs) && snapMs < clearedMs) return "";
    if (info.isPostPrint) {
      // Hide outdated post-print stills once printing resumes, a newer print finished, or >2h elapsed
      // so SLA cards fall back to the latest PreForm plate render instead of stale photos.
      if (isPrintingNow) return "";
      if (Number.isFinite(info.ageMin) && info.ageMin > POST_PRINT_PHOTO_MAX_AGE_MIN) return "";
      const lastFinIso = printer.telemetry && printer.telemetry.last_print_finished_at;
      const lastFinMs = lastFinIso ? Date.parse(lastFinIso) : NaN;
      if (Number.isFinite(snapMs) && Number.isFinite(lastFinMs) && lastFinMs > snapMs + 120000) return "";
    } else {
      if (Number.isFinite(info.ageMin) && info.ageMin > LIVE_CAM_MAX_AGE_MIN) return "";
      const startedMs = printer.started_at ? Date.parse(printer.started_at) : NaN;
      if (isPrintingNow && Number.isFinite(snapMs) && Number.isFinite(startedMs) && snapMs < startedMs) return "";
    }
    const cls = isHero ? "cam-frame printer-hero-cam" : "cam-frame";
    const pillCls = info.isPostPrint
      ? "cam-pill cam-pill--postprint"
      : (info.isFresh ? "cam-pill" : "cam-pill cam-pill--stale");
    const dot = info.isFresh ? '<span class="cam-pill-dot" aria-hidden="true"></span>' : "";
    const lazyAttr = isHero ? "" : ' loading="lazy"';
    const src = BASE + "/api/printers/" + encodeURIComponent(printer.id) + "/snapshot?t=" + encodeURIComponent(ts);
    return (
      '<button type="button" class="' + cls + '" data-cam-preview="' + escapeHtml(printer.id) +
      '" aria-label="' + escapeHtml(t("openCameraPreview", { name: printer.name })) + '" aria-haspopup="dialog">' +
      '<img src="' + escapeHtml(src) + '"' + lazyAttr + ' alt="' + escapeHtml(printer.name) + ' camera">' +
      '<span class="cam-expand-badge" aria-hidden="true">⤢</span>' +
      '<span class="' + pillCls + '">' + dot + escapeHtml(info.label) + "</span>" +
      "</button>"
    );
  }

  function getPrintProgress(telemetry, job) {
    if (!telemetry) return "";
    if (job) {
      if (job.status === "assigned") return "";
      const telCode = String(telemetry.job_code || "").trim().toUpperCase();
      const jobCode = String(job.code || "").trim().toUpperCase();
      if (telemetry.source === "formlabs_cloud") {
        if (telCode && jobCode && telCode !== jobCode) return "";
      } else if (telCode !== jobCode) {
        return "";
      }
    }
    if (!["PREPARE", "RUNNING", "PAUSE", "FINISH"].includes(telemetry.gcode_state)) return "";
    const percent = telemetry.percent == null ? "" : telemetry.percent + "%";
    if (telemetry.layer_num != null && telemetry.total_layer_num) {
      return "Layer " + telemetry.layer_num + "/" + telemetry.total_layer_num + (percent ? " · " + percent : "");
    }
    return percent;
  }

  const coloredPreviews = new Map();
  const PREVIEW_HEX = /^#[0-9A-Fa-f]{6}$/;
  let activePartPreview = null;

  function parsePreviewColors(button) {
    return JSON.parse(button.dataset.previewColors || "[]");
  }

  function previewRgb(hex) {
    const color = Number.parseInt(hex.slice(1), 16);
    return [color >> 16, (color >> 8) & 255, color & 255];
  }

  async function recolorPartPreview(src, colors) {
    const image = new Image();
    image.src = src;
    await image.decode();
    const scale = Math.min(1, 768 / Math.max(image.width, image.height));
    const canvas = document.createElement("canvas");
    canvas.width = Math.max(1, Math.round(image.width * scale));
    canvas.height = Math.max(1, Math.round(image.height * scale));
    const ctx = canvas.getContext("2d", { willReadFrequently: true });
    ctx.drawImage(image, 0, 0, canvas.width, canvas.height);
    const frame = ctx.getImageData(0, 0, canvas.width, canvas.height);
    const pixels = frame.data;
    const transparent = pixels.some((value, index) => index % 4 === 3 && value === 0);
    const palette = colors.map((color) => {
      const from = previewRgb(color.source);
      const to = previewRgb(color.selected);
      const peak = Math.max(...from);
      const lift = Math.max(...to) < 28 ? 18 : 0;
      return {
        peak, neutral: peak - Math.min(...from) < 10, to: to.map((value) => value + lift),
        ratio: peak ? from.map((value) => value / peak) : [1, 1, 1],
        change: color.source !== color.selected,
        target: color.selected,
      };
    });
    const blackSource = palette.some((color) => color.peak <= 32);
    let changed = false;
    let partial = false;

    for (let i = 0; i < pixels.length; i += 4) {
      if (!pixels[i + 3]) continue;
      const r = pixels[i];
      const g = pixels[i + 1];
      const b = pixels[i + 2];
      const peak = Math.max(r, g, b);
      const pr = peak ? r / peak : 1;
      const pg = peak ? g / peak : 1;
      const pb = peak ? b / peak : 1;
      let best = null;
      let bestDistance = 0.025;
      let ambiguous = false;
      for (const color of palette) {
        // Black and light neutral filaments have the same hue.
        if ((color.peak <= 32 && peak > 36) || (blackSource && color.peak > 32 && peak <= 32 && color.neutral)) continue;
        const distance = (pr - color.ratio[0]) ** 2 + (pg - color.ratio[1]) ** 2 + (pb - color.ratio[2]) ** 2;
        if (best && Math.abs(bestDistance - distance) < 0.001 && color.target !== best.target) {
          ambiguous = true;
        } else if (distance < bestDistance) {
          best = color;
          bestDistance = distance;
          ambiguous = false;
        }
      }
      if (!best) continue;
      if (ambiguous || (!transparent && best.neutral && best.change)) {
        partial = true;
        continue;
      }
      if (!best.change) continue;
      // Keep the light and shadow on each face when replacing the filament color.
      const shade = best.peak <= 32 ? 0.7 + peak / 120 : peak / best.peak;
      for (let channel = 0; channel < 3; channel++) {
        pixels[i + channel] = best.to[channel] * shade;
      }
      changed = true;
    }

    if (!changed) return { src, partial: true };
    ctx.putImageData(frame, 0, 0);
    return { src: canvas.toDataURL("image/png"), partial };
  }

  function getPartPreview(button) {
    const src = button.dataset.partPreview;
    const colors = parsePreviewColors(button);
    if (!colors.some((color) => color.source !== color.selected)) {
      return Promise.resolve({ src, partial: false });
    }
    const key = JSON.stringify([src, colors]);
    if (!coloredPreviews.has(key)) {
      if (coloredPreviews.size >= 12) coloredPreviews.delete(coloredPreviews.keys().next().value);
      coloredPreviews.set(key, recolorPartPreview(src, colors).catch(() => ({ src, partial: true })));
    }
    return coloredPreviews.get(key);
  }

  let activePreviewSession = 0;
  let activePreviewJob = null;
  let activePreviewHasPng = false;
  let activePreview3dMounted = false;

  function isStlFilename(name) {
    return typeof name === "string" && name.trim().toLowerCase().endsWith(".stl");
  }

  function jobHasStl(job) {
    if (!job || !job.id) return false;
    if (Array.isArray(job.files) && job.files.length > 0) {
      return job.files.some((f) => f && isStlFilename(f.file_name));
    }
    return Boolean(job.has_file && isStlFilename(job.file_name));
  }

  function allPublicJobs() {
    if (!state || !state.jobs) return [];
    return []
      .concat(state.jobs.active || [])
      .concat(state.jobs.queued_fdm || [])
      .concat(state.jobs.queued_sla || [])
      .concat(state.jobs.ready || []);
  }

  function findPublicJobById(jobId) {
    const idNum = Number(jobId);
    if (!Number.isFinite(idNum) || idNum <= 0) return null;
    return allPublicJobs().find((j) => Number(j.id) === idNum) || null;
  }

  function findPublicJobByTelemetry(telemetry) {
    if (!telemetry) return null;
    const rawCode = String(telemetry.job_code || "").trim().toUpperCase();
    let code = rawCode;
    if (!code && telemetry.subtask_name) {
      const m = String(telemetry.subtask_name).toUpperCase().match(/(?:^|[^A-Z0-9])(SZ-\d{2,4})(?=$|[^A-Z0-9])/);
      if (m) code = m[1];
    }
    if (!code) return null;
    return allPublicJobs().find((j) => String(j.code || "").toUpperCase() === code) || null;
  }

  function unmountPartPreview3d() {
    const stage3d = $("partPreview3dStage");
    if (stage3d && window.MuszStlViewer && typeof window.MuszStlViewer.unmount === "function") {
      window.MuszStlViewer.unmount(stage3d);
    }
    const poster = $("partPreview3dPoster");
    if (poster) {
      poster.hidden = true;
      poster.removeAttribute("src");
    }
    activePreview3dMounted = false;
  }

  function mountPartPreview3d(job, sessionId, posterSrc) {
    const stage3d = $("partPreview3dStage");
    if (!stage3d || !job) return;
    const statusEl = stage3d.querySelector("[data-stl-status]");
    const poster = $("partPreview3dPoster");
    if (poster) {
      if (posterSrc) {
        poster.src = posterSrc;
        poster.hidden = false;
      } else {
        poster.hidden = true;
        poster.removeAttribute("src");
      }
    }
    if (statusEl) {
      statusEl.textContent = t("previewLoading3d");
      statusEl.hidden = false;
    }
    const ver = encodeURIComponent(job.updated_at || "");
    const c1 = resolveMaterialRenderColor(job.track, job.material);
    const has2 = job.color_mode && job.color_mode !== "single" && job.secondary_material;
    const c2 = has2 ? resolveMaterialRenderColor(job.track, job.secondary_material) : { hex: null, translucent: false };
    const bedSize = job.track === "sla" ? [200, 125, 210] : [256, 256, 256];
    const swapZ = job.color_mode === "layer_swap" && Number(job.color_swap_z_mm) > 0 ? Number(job.color_swap_z_mm) : null;
    const onReady = () => {
      if (sessionId !== activePreviewSession) return;
      if (poster) poster.hidden = true;
    };
    const onError = () => {
      if (sessionId !== activePreviewSession) return;
      if (poster) poster.hidden = true;
      if (activePreviewHasPng) {
        setPartPreviewMode("png");
        const modeBar = $("partPreviewModeBar");
        if (modeBar) modeBar.hidden = true;
      } else if (statusEl) {
        statusEl.textContent = t("preview3dUnavailable");
        statusEl.hidden = false;
      }
    };
    const commonOpts = {
      partColor: c1.hex,
      partColor2: c2.hex,
      colorSwapZ: swapZ,
      translucent: Boolean(c1.translucent),
      bedSize: bedSize,
      zoomToPart: true,
      stateKey: "pub_job_" + job.id,
      onReady: onReady,
      onError: onError,
    };

    ensureStlViewerLoaded()
      .then((viewer) => {
        const dialog = $("partPreviewDialog");
        if (sessionId !== activePreviewSession || !dialog || !dialog.open || stage3d.hidden) return;
        const filesList = Array.isArray(job.files) ? job.files.filter((f) => f && isStlFilename(f.file_name)) : [];
        if (job.color_mode === "two_part" && job.has_secondary_file && isStlFilename(job.secondary_file_name)) {
          const mt = 7000;
          viewer.mount(
            stage3d,
            BASE + "/api/jobs/" + job.id + "/file?max_tris=" + mt + "&v=" + ver,
            Object.assign(commonOpts, {
              url2: BASE + "/api/jobs/" + job.id + "/file2?max_tris=" + mt + "&v=" + ver,
              copies: Math.max(1, Math.min(20, Number(job.copies) || 1)),
            })
          );
        } else if (filesList.length > 1) {
          const mt = Math.max(2500, Math.floor(14000 / filesList.length));
          const urls = [];
          filesList.forEach((f) => {
            const idx = Number.isFinite(Number(f.index)) ? Number(f.index) : 0;
            const n = Math.max(1, Math.min(20, Number(f.copies) || 1));
            const u = BASE + "/api/jobs/" + job.id + "/files/" + idx + "?max_tris=" + mt + "&v=" + ver;
            for (let i = 0; i < n && urls.length < 20; i++) urls.push(u);
          });
          viewer.mountMulti(stage3d, urls, commonOpts);
        } else {
          const primaryIdx = filesList.length === 1 && Number.isFinite(Number(filesList[0].index)) ? Number(filesList[0].index) : 0;
          const u = primaryIdx > 0
            ? BASE + "/api/jobs/" + job.id + "/files/" + primaryIdx + "?max_tris=12000&v=" + ver
            : BASE + "/api/jobs/" + job.id + "/file?max_tris=12000&v=" + ver;
          const copies = filesList.length === 1
            ? Math.max(1, Math.min(20, Number(filesList[0].copies) || Number(job.copies) || 1))
            : Math.max(1, Math.min(20, Number(job.copies) || 1));
          viewer.mount(stage3d, u, Object.assign(commonOpts, { copies: copies }));
        }
        activePreview3dMounted = true;
      })
      .catch(onError);
  }

  let activePreviewPosterSrc = "";

  function setPartPreviewMode(mode) {
    const stage3d = $("partPreview3dStage");
    const stageImg = $("partPreviewImageStage");
    const btn3d = $("partPreviewBtn3d");
    const btnPng = $("partPreviewBtnPng");
    const note = $("partPreviewNote");
    const show3d = mode === "3d" && Boolean(activePreviewJob);
    if (stage3d) stage3d.hidden = !show3d;
    if (stageImg) stageImg.hidden = show3d;
    if (btn3d) {
      btn3d.classList.toggle("is-active", show3d);
      btn3d.setAttribute("aria-pressed", show3d ? "true" : "false");
    }
    if (btnPng) {
      btnPng.classList.toggle("is-active", !show3d);
      btnPng.setAttribute("aria-pressed", !show3d ? "true" : "false");
    }
    if (note && show3d) note.hidden = true;
    if (show3d && !activePreview3dMounted) {
      mountPartPreview3d(activePreviewJob, activePreviewSession, activePreviewPosterSrc);
    } else if (show3d && activePreview3dMounted) {
      window.dispatchEvent(new Event("resize"));
    }
  }

  let activeCameraPreviewId = "";
  let activeCameraPreviewTs = "";
  let activeCameraPreviewTimer = 0;

  function stopCameraPreviewTimer() {
    if (activeCameraPreviewTimer) {
      window.clearInterval(activeCameraPreviewTimer);
      activeCameraPreviewTimer = 0;
    }
    activeCameraPreviewId = "";
    activeCameraPreviewTs = "";
  }

  function syncOpenCameraPreview() {
    if (!activeCameraPreviewId || !state || !Array.isArray(state.printers)) return;
    const dialog = $("partPreviewDialog");
    if (!dialog || !dialog.open) return;
    const printer = state.printers.find((p) => p.id === activeCameraPreviewId);
    if (!printer || !printer.has_snapshot) return;
    const ts = printer.snapshot_updated_at || "";
    const info = getCameraBadgeInfo(ts, printer.snapshot_kind || "live", Boolean(printer.hidden_from_public));
    $("partPreviewTitle").textContent = printer.name + " · " + info.label;
    if (ts !== activeCameraPreviewTs) {
      activeCameraPreviewTs = ts;
      const image = $("partPreviewImage");
      image.src = BASE + "/api/printers/" + encodeURIComponent(printer.id) + "/snapshot?t=" + encodeURIComponent(ts);
    }
  }

  function openCameraPreview(printerId, button) {
    if (!state || !Array.isArray(state.printers)) return;
    const printer = state.printers.find((p) => p.id === printerId);
    if (!printer || !printer.has_snapshot) return;
    const dialog = $("partPreviewDialog");
    const image = $("partPreviewImage");
    const modeBar = $("partPreviewModeBar");
    activePreviewSession++;
    unmountPartPreview3d();
    stopCameraPreviewTimer();
    activePartPreview = null;
    activePreviewJob = null;
    activePreviewHasPng = true;
    activeCameraPreviewId = printer.id;
    activeCameraPreviewTs = "";

    dialog.classList.add("part-preview-dialog--wide");
    $("partPreviewColors").hidden = true;
    $("partPreviewColors").innerHTML = "";
    if (modeBar) modeBar.hidden = true;
    $("partPreviewNote").hidden = true;
    image.alt = printer.name + " camera";
    setPartPreviewMode("png");
    if (button) button.focus({ preventScroll: true });
    dialog.showModal();
    syncOpenCameraPreview();

    activeCameraPreviewTimer = window.setInterval(() => {
      if (document.hidden || !dialog.open || !activeCameraPreviewId) return;
      fetchState(true).then(syncOpenCameraPreview).catch(() => {});
    }, 15000);
  }

  function openPartPreview(button) {
    const dialog = $("partPreviewDialog");
    const image = $("partPreviewImage");
    const modeBar = $("partPreviewModeBar");
    const name = button.dataset.previewTitle || "";
    const src = (button.dataset.partPreview || "").trim();
    const jobId = button.dataset.previewJobId || "";
    const job = jobId ? findPublicJobById(jobId) : null;
    const has3d = jobHasStl(job);
    const hasPng = Boolean(src);

    activePreviewSession++;
    const sessionId = activePreviewSession;
    unmountPartPreview3d();
    stopCameraPreviewTimer();
    dialog.classList.remove("part-preview-dialog--wide");
    activePreviewJob = has3d ? job : null;
    activePreviewHasPng = hasPng;
    activePreviewPosterSrc = hasPng ? src : "";

    const colors = new Map(parsePreviewColors(button).map((color) => [color.selected, color.name || color.selected]));
    $("partPreviewTitle").textContent = name;
    $("partPreviewColors").hidden = !colors.size;
    $("partPreviewColors").innerHTML = Array.from(colors, ([color, label]) =>
      '<span class="material-chip"><span class="material-swatch" aria-hidden="true" style="background:' +
      color + '"></span>' + escapeHtml(label) + "</span>"
    ).join("");
    if (modeBar) modeBar.hidden = !(has3d && hasPng);
    $("partPreviewNote").hidden = true;
    image.alt = name;
    image.removeAttribute("src");
    activePartPreview = null;

    button.focus({ preventScroll: true });
    dialog.showModal();
    setPartPreviewMode(has3d ? "3d" : "png");

    if (hasPng) {
      const preview = getPartPreview(button);
      activePartPreview = preview;
      preview.then((result) => {
        if (!dialog.open || activePartPreview !== preview || sessionId !== activePreviewSession) return;
        image.src = result.src;
        if ($("partPreview3dStage") && $("partPreview3dStage").hidden) {
          $("partPreviewNote").hidden = !result.partial;
        }
      });
    }
  }

  function renderPartPreviewButton(src, name, colors, classes, body, jobId) {
    const cleanSrc = src ? String(src) : "";
    const mappings = Array.isArray(colors) ? colors.filter((color) =>
      color && PREVIEW_HEX.test(color.source) && PREVIEW_HEX.test(color.selected)
    ) : [];
    const recolor = Boolean(cleanSrc) && mappings.some((color) => color.source !== color.selected);
    const attrs =
      ' data-part-preview="' + escapeHtml(cleanSrc) + '" data-preview-title="' + escapeHtml(name) +
      '" data-preview-colors="' + escapeHtml(JSON.stringify(mappings)) +
      (jobId ? '" data-preview-job-id="' + escapeHtml(String(jobId)) : "") +
      '" aria-label="' + escapeHtml(t("openPartPreview", { name })) + '" aria-haspopup="dialog"' +
      (recolor ? " data-preview-recolor" : "");
    return '<button type="button" class="part-preview-open ' + classes + '"' + attrs + '>' +
      body(recolor || !cleanSrc ? "" : ' src="' + escapeHtml(cleanSrc) + '"') +
      '<span class="part-preview-expand" aria-hidden="true">' + (jobId ? "3D" : "⤢") + "</span></button>";
  }

  function jobPreviewUrl(job) {
    return BASE + "/api/jobs/" + job.id + "/preview?bg=w&v=" + encodeURIComponent(job.updated_at || "");
  }

  function renderPrintPreviewRow(src, name, weightHtml, progress, colors, jobId) {
    const meta = '<span class="preview-thumb-meta"><strong>' + escapeHtml(name) +
      "</strong><br>" + weightHtml + escapeHtml(progress) + "</span>";
    if (!src && !jobId) return '<div class="preview-thumb-row">' + meta + "</div>";
    return renderPartPreviewButton(src || "", name, colors, "preview-thumb-row", (source) =>
      (src
        ? '<img class="preview-thumb-img"' + source + ' alt="">'
        : '<span class="preview-thumb-img preview-thumb-img--3d" aria-hidden="true">3D</span>') + meta,
      jobId
    );
  }

  function renderJobPreviewPillHtml(job) {
    if (!job || !job.preflight) return "";
    if (job.preflight.weight_g != null && job.preflight.weight_g > 0) {
      return '<span class="preflight-pill">' + escapeHtml(job.preflight.weight_g + "g") + "</span>";
    }
    if (job.preflight.volume_ml != null && job.preflight.volume_ml > 0) {
      const vol = Math.round(Number(job.preflight.volume_ml) * 10) / 10;
      return '<span class="preflight-pill">~' + escapeHtml(vol + " mL") + "</span>";
    }
    return "";
  }

  function resolveBatchJobs(batch, activeJobMap, readyJobMap) {
    if (!batch || !Array.isArray(batch.job_ids)) return [];
    const seen = new Set();
    const out = [];
    batch.job_ids.forEach((jid) => {
      if (seen.has(jid)) return;
      seen.add(jid);
      const job = (activeJobMap && activeJobMap.get(jid)) || (readyJobMap && readyJobMap.get(jid)) || null;
      if (job) out.push(job);
    });
    return out;
  }

  function renderActiveBatchPreview(printer, activeBatch, batchJobs, telemetry, displayStatus, isDetail) {
    if (!activeBatch || !Array.isArray(batchJobs) || !batchJobs.length) return "";
    const isDoneBed =
      displayStatus === "done_clear_bed" ||
      printer.physical_status === "done_clear_bed" ||
      printer.status === "done_clear_bed";
    const batchStage = isDoneBed && activeBatch.status === "printing" ? "done_clear_bed" : activeBatch.status;
    const stageInfo = statusInfo(batchStage, activeBatch.ends_at);
    const countLabel = batchJobs.length === 1
      ? t("batchPartCountOne")
      : t("batchPartsCount", { n: batchJobs.length });
    const progress = batchStage === "printing" ? getPrintProgress(telemetry, null) : "";
    const progressBarShown = batchStage === "printing" && displayStatus === "printing" &&
      telemetry && telemetry.percent != null && Number.isFinite(Number(telemetry.percent));
    let rightHtml = "";
    if (progress) {
      rightHtml = progressBarShown ? "" : '<span class="batch-preview-progress">' + escapeHtml(progress) + "</span>";
    } else if (["washing", "curing"].includes(batchStage) && activeBatch.ends_at) {
      rightHtml =
        '<span class="batch-preview-progress" data-countdown="' + escapeHtml(activeBatch.ends_at) + '">' +
        escapeHtml(formatRemaining(activeBatch.ends_at)) +
        "</span>";
    } else if (batchStage === "assigned") {
      rightHtml = '<span class="batch-preview-progress">' + escapeHtml(t("awaitingPrinter")) + "</span>";
    }

    const rowsHtml = batchJobs.map((j) => {
      const copies = getJobTotalCopies(j);
      const title = (j.part_name || j.code || "") + (copies > 1 ? " ×" + copies : "");
      const sub = [j.code, j.maker_name].filter(Boolean).join(" · ");
      return renderPrintPreviewRow(
        j.has_preview ? jobPreviewUrl(j) : "",
        title,
        renderJobPreviewPillHtml(j),
        sub,
        [],
        jobHasStl(j) ? j.id : null
      );
    }).join("");

    const listCls = !isDetail && batchJobs.length > 3
      ? "batch-preview-list batch-preview-list--compact"
      : "batch-preview-list";
    return (
      '<div class="batch-preview-box">' +
      '<div class="batch-preview-head">' +
      '<span class="batch-preview-title">' +
      '<span>' + escapeHtml(activeBatch.code + " · " + countLabel) + "</span>" +
      '<span class="batch-preview-stage ' + stageInfo.cls + '">' + escapeHtml(stageInfo.text) + "</span>" +
      "</span>" +
      rightHtml +
      "</div>" +
      '<div class="' + listCls + '">' + rowsHtml + "</div>" +
      "</div>"
    );
  }

  function resolveLivePlateVisual(printer, job, telemetry, displayStatus) {
    if (!printer) return null;
    const isSla = printer.track === "sla";
    const assigned = job && job.status === "assigned";
    const effectiveStatus = displayStatus || printer.status;
    const isPrinting = effectiveStatus === "printing" || printer.status === "printing";
    if (isSla && !isPrinting && isSlaPlateCleared(printer)) return null;
    const isDoneBed = effectiveStatus === "done_clear_bed" || printer.status === "done_clear_bed" ||
      Boolean(isSla && telemetry && telemetry.printer_status === "done_clear_bed");
    const hasSlaLastRender = Boolean(isSla && printer.print_preview && printer.print_preview.task_id);
    if (!isPrinting && !isDoneBed && !hasSlaLastRender) return null;
    const progress = isPrinting ? getPrintProgress(telemetry, null) : "";
    const hasLivePrint = !assigned && telemetry && telemetry.subtask_name;
    const cover = (hasLivePrint || hasSlaLastRender) && printer.print_preview;
    const slicedLayers = job?.preflight?.layer_count;
    const printedLayers = telemetry?.total_layer_num;
    const telCode = String(telemetry?.job_code || "").trim().toUpperCase();
    const jobCode = String(job?.code || "").trim().toUpperCase();
    const differentPlate = Boolean(hasLivePrint && job && (
      isSla
        ? Boolean(telCode && jobCode && telCode !== jobCode)
        : (telCode !== jobCode || (slicedLayers > 0 && printedLayers > 0 && slicedLayers !== printedLayers))
    ));
    const matchedJob = (!differentPlate && jobHasStl(job)) ? job : (() => {
      const m = findPublicJobByTelemetry(telemetry);
      return jobHasStl(m) ? m : null;
    })();
    let previewUrl = "";
    let name = "";
    let weightHtml = "";
    let colors = [];
    let jobId = null;
    if (cover || differentPlate || hasLivePrint) {
      previewUrl = (cover && BASE + "/api/printers/" + encodeURIComponent(printer.id) +
        "/print-preview/" + encodeURIComponent(cover.task_id)) ||
        (matchedJob && matchedJob.has_preview ? jobPreviewUrl(matchedJob) : "");
      name = (telemetry && telemetry.subtask_name) || (job && job.part_name) || "";
      weightHtml = cover && cover.weight_g != null
        ? '<span class="preflight-pill">' + escapeHtml(Math.round(cover.weight_g * 10) / 10 + "g") + "</span>"
        : (matchedJob ? renderJobPreviewPillHtml(matchedJob) : "");
      colors = cover?.filament_colors || [];
      jobId = matchedJob ? matchedJob.id : null;
    } else if (job && job.has_preview) {
      previewUrl = jobPreviewUrl(job);
      name = job.part_name || job.code || "";
      weightHtml = renderJobPreviewPillHtml(job);
      jobId = jobHasStl(job) ? job.id : null;
    }
    const rawPct = isPrinting && telemetry && telemetry.percent != null ? Number(telemetry.percent) : NaN;
    const percent = Number.isFinite(rawPct) ? Math.max(0, Math.min(100, Math.round(rawPct))) : null;
    const lastFinishedAt = (telemetry && telemetry.last_print_finished_at) || "";
    const hiddenFromPublic = Boolean(printer.hidden_from_public);
    return { previewUrl, name, weightHtml, progress, percent, colors, jobId, isPrinting, isDoneBed, isSla, lastFinishedAt, hiddenFromPublic };
  }

  function renderPlateStage(visual, isHero) {
    if (!visual || !visual.previewUrl) return "";
    const cls = (isHero ? "cam-frame printer-hero-cam" : "cam-frame") + " plate-stage";
    const pct = visual.isPrinting ? visual.percent : (visual.isDoneBed && !visual.isSla ? 100 : null);
    let statusLabel = "";
    if (visual.isPrinting) {
      statusLabel = lang === "zh"
        ? (pct != null ? "打印中 · " + pct + "%" : "打印中")
        : (pct != null ? "PRINTING · " + pct + "%" : "PRINTING");
    } else if (visual.isSla && visual.lastFinishedAt) {
      const stamp = formatSlaReportTime(visual.lastFinishedAt) || formatClock(visual.lastFinishedAt);
      statusLabel = lang === "zh"
        ? (stamp ? "上次打印 · " + stamp : "上次打印")
        : (stamp ? "LAST PRINT · " + stamp : "LAST PRINT");
    } else {
      statusLabel = lang === "zh" ? "已完工 · 待取件" : "DONE · CLEAR BED";
    }
    let tagLabel = lang === "zh" ? "切片预览" : "PLATE RENDER";
    if (visual.hiddenFromPublic) {
      tagLabel += lang === "zh" ? " · 仅管理员" : " · ADMIN";
    }
    const dot = visual.isPrinting ? '<span class="cam-pill-dot" aria-hidden="true"></span>' : "";
    const statusCls = visual.isPrinting ? "plate-stage-status" : "plate-stage-status plate-stage-status--done";
    return renderPartPreviewButton(
      visual.previewUrl,
      visual.name || tagLabel,
      visual.colors,
      cls,
      (source) =>
        '<img class="plate-stage-img"' + source + ' alt="' + escapeHtml(visual.name || tagLabel) + '">' +
        '<span class="' + statusCls + '">' + dot + escapeHtml(statusLabel) + "</span>" +
        '<span class="cam-pill cam-pill--plate">' + escapeHtml(tagLabel) + "</span>",
      visual.jobId
    );
  }

  function renderPlateMetaRow(visual) {
    if (!visual || (!visual.name && !visual.weightHtml)) return "";
    return '<div class="preview-thumb-row preview-meta-only"><span class="preview-thumb-meta"><strong>' +
      escapeHtml(visual.name) + "</strong>" +
      (visual.weightHtml ? "<br>" + visual.weightHtml : "") +
      "</span></div>";
  }

  function renderLiveProgressBar(telemetry, displayStatus) {
    if (displayStatus !== "printing" || !telemetry) return "";
    const rawPct = telemetry.percent != null ? Number(telemetry.percent) : NaN;
    if (!Number.isFinite(rawPct)) return "";
    const pct = Math.max(0, Math.min(100, Math.round(rawPct)));
    const barWidth = pct > 0 && pct < 3 ? 3 : pct;
    const layerText = telemetry.layer_num != null && telemetry.total_layer_num
      ? (lang === "zh" ? "第 " + telemetry.layer_num + "/" + telemetry.total_layer_num + " 层" : "Layer " + telemetry.layer_num + "/" + telemetry.total_layer_num)
      : (lang === "zh" ? "进度" : "Progress");
    return (
      '<div class="machine-progress-wrap" role="progressbar" aria-valuenow="' + pct + '" aria-valuemin="0" aria-valuemax="100">' +
      '<div class="machine-progress-head"><span>' + escapeHtml(layerText) + '</span><span>' + pct + "%</span></div>" +
      '<div class="machine-progress-track"><div class="machine-progress-fill" style="width:' + barWidth + '%"></div></div>' +
      "</div>"
    );
  }

  function renderActivePrintPreview(printer, job, telemetry, activeBatch, batchJobs, displayStatus, isDetail) {
    if (activeBatch && Array.isArray(batchJobs) && batchJobs.length > 0) {
      return renderActiveBatchPreview(printer, activeBatch, batchJobs, telemetry, displayStatus, Boolean(isDetail));
    }
    const isSla = printer && printer.track === "sla";
    const assigned = job && job.status === "assigned";
    const progress = getPrintProgress(telemetry, null);
    const progressBarShown = displayStatus === "printing" && telemetry &&
      telemetry.percent != null && Number.isFinite(Number(telemetry.percent));
    const inlineProgress = progressBarShown ? "" : progress;
    const effectiveStatus = displayStatus || (printer && printer.status);
    const isLiveRunStatus =
      (printer && (printer.status === "printing" || printer.status === "done_clear_bed")) ||
      effectiveStatus === "printing" ||
      effectiveStatus === "done_clear_bed";
    const hasLivePrint = !assigned && telemetry && telemetry.subtask_name && isLiveRunStatus;
    const cover = hasLivePrint && printer.print_preview;
    const slicedLayers = job?.preflight?.layer_count;
    const printedLayers = telemetry?.total_layer_num;
    const telCode = String(telemetry?.job_code || "").trim().toUpperCase();
    const jobCode = String(job?.code || "").trim().toUpperCase();
    const differentPlate = hasLivePrint && job && (
      isSla
        ? Boolean(telCode && jobCode && telCode !== jobCode)
        : (telCode !== jobCode || (slicedLayers > 0 && printedLayers > 0 && slicedLayers !== printedLayers))
    );
    const matchedJob = (!differentPlate && jobHasStl(job)) ? job : (() => {
      const m = findPublicJobByTelemetry(telemetry);
      return jobHasStl(m) ? m : null;
    })();
    const jobHasPreview = Boolean(
      job && (job.has_preview || jobHasStl(job) || job.preflight?.weight_g || job.preflight?.volume_ml || isSla)
    );
    if (cover || differentPlate || (hasLivePrint && !jobHasPreview)) {
      const previewUrl = (cover && BASE + "/api/printers/" + encodeURIComponent(printer.id) +
        "/print-preview/" + encodeURIComponent(cover.task_id)) ||
        (matchedJob && matchedJob.has_preview ? jobPreviewUrl(matchedJob) : "");
      const name = telemetry.subtask_name;
      const weight = cover && cover.weight_g != null
        ? '<span class="preflight-pill">' + escapeHtml(Math.round(cover.weight_g * 10) / 10 + "g") + "</span>"
        : (matchedJob ? renderJobPreviewPillHtml(matchedJob) : "");
      return renderPrintPreviewRow(previewUrl, name, weight, inlineProgress, cover?.filament_colors, matchedJob ? matchedJob.id : null);
    }
    if (!jobHasPreview) return "";

    const weight = renderJobPreviewPillHtml(job);
    const isDoneBed =
      effectiveStatus === "done_clear_bed" ||
      printer.physical_status === "done_clear_bed" ||
      printer.status === "done_clear_bed";
    const slaStageLabel = isSla
      ? (["washing", "curing"].includes(job.status)
        ? statusInfo(job.status).text
        : (isDoneBed ? statusInfo("done_clear_bed").text : ""))
      : "";
    const status = progressBarShown ? "" : (getPrintProgress(telemetry, job) || (
      assigned
        ? t("awaitingPrinter")
        : (slaStageLabel ? [job.maker_name, slaStageLabel].filter(Boolean).join(" · ") : job.maker_name)
    ));
    return renderPrintPreviewRow(
      job.has_preview && jobPreviewUrl(job),
      job.part_name,
      weight,
      status,
      [],
      jobHasStl(job) ? job.id : null
    );
  }

  function renderPickupCard(job) {
    const hasStl = jobHasStl(job);
    const preview = (job.has_preview || hasStl)
      ? renderPartPreviewButton(
        job.has_preview ? jobPreviewUrl(job) : "",
        job.part_name,
        [],
        "pickup-preview-button",
        (source) => job.has_preview
          ? '<img class="pickup-preview"' + source + ' alt="' + escapeHtml(job.part_name) +
            '" width="92" height="69" loading="lazy" decoding="async">'
          : '<div class="pickup-preview pickup-preview--3d" aria-hidden="true">3D</div>',
        hasStl ? job.id : null
      )
      : "";
    return (
      '<article class="pickup-card' + (preview ? " pickup-card--preview" : "") + '">' +
      preview +
      '<div class="pickup-body">' +
      '<div class="pickup-top">' +
      '<span class="pickup-code">' + escapeHtml(job.code) + "</span>" +
      '<span class="pill pill--ready">' + escapeHtml(job.track === "sla" ? "SLA" : "FDM") + "</span>" +
      "</div>" +
      '<div class="pickup-part">' + escapeHtml(job.part_name) + "</div>" +
      '<div class="pickup-meta">' +
      "<span>" + escapeHtml(job.maker_name) + "</span>" +
      renderInlineMaterialSwatches(job) +
      "</div>" +
      "</div>" +
      "</article>"
    );
  }

  function renderPrinterDetail(
    printer,
    allPrinters,
    activeJobMap,
    batchMap,
    issueCountByPrinter,
    queuedFdm,
    queuedSla,
    readyJobs,
    intakeOpen,
    settings
  ) {
    const activeJob = printer.active_job_id ? activeJobMap.get(printer.active_job_id) : null;
    const activeBatch = printer.active_batch_id ? batchMap.get(printer.active_batch_id) : null;
    const readyJobMap = new Map((readyJobs || []).map((j) => [j.id, j]));
    const batchJobs = resolveBatchJobs(activeBatch, activeJobMap, readyJobMap);
    const issueCount = issueCountByPrinter.get(printer.id) || 0;
    const photoHtml = renderPrinterPhoto(printer, "printer-hero-photo", 120, 136, false, printer.name || "");

    const tel = printer.telemetry || null;
    const telFreshness = getTelemetryFreshness(printer);
    const displayStatus = displayedPrinterStatus(printer, telFreshness);
    const endsAt = printer.track === "sla" ? tel?.estimated_end_at : printer.ends_at;
    const showTimer = ["printing", "washing", "curing"].includes(displayStatus) && endsAt;
    const st = statusInfo(displayStatus, endsAt);
    const telLive = Boolean(tel && (!telFreshness || telFreshness.fresh) && displayStatus !== "check_printer");
    const telBadgeHtml = renderPrinterTelemetry(printer, displayStatus, telFreshness, activeBatch);

    let activeText = "";
    if (activeBatch) {
      const codes = Array.isArray(activeBatch.job_codes) ? activeBatch.job_codes.join(", ") : "";
      activeText = activeBatch.code + (codes ? " (" + codes + ")" : "");
    } else if (activeJob) {
      activeText = activeJob.code + " · " + activeJob.maker_name + " / " + activeJob.part_name;
    } else if (printer.active_maker) {
      activeText = printer.active_maker;
    }

    const camHtml = renderCameraFrame(printer, true, displayStatus);
    const plateTel = telLive ? tel : (printer.track === "sla" ? tel : null);
    const livePlate = !camHtml && !(activeBatch && Array.isArray(batchJobs) && batchJobs.length > 0)
      ? resolveLivePlateVisual(printer, activeJob, plateTel, displayStatus)
      : null;
    const plateStageHtml = livePlate ? renderPlateStage(livePlate, true) : "";
    const activePreviewHtml = plateStageHtml
      ? renderPlateMetaRow(livePlate)
      : renderActivePrintPreview(
          printer,
          activeJob,
          telLive ? tel : null,
          activeBatch,
          batchJobs,
          displayStatus,
          true
        );
    const liveProgressHtml = renderLiveProgressBar(telLive ? tel : null, displayStatus);

    const loadedHtml = renderLoadedMaterials(printer);
    const matHint = printer.track === "sla" ? t("detailResinHint") : t("detailSpoolsHint");

    // Filter waiting queue relevant to this printer by color/resin compatibility
    const trackQueue = printer.track === "sla" ? queuedSla : queuedFdm;
    const directJobs = [];
    const sharedJobs = [];
    trackQueue.forEach((j) => {
      if (j.preferred_printer_id === printer.id) {
        directJobs.push(j);
      } else if (!j.preferred_printer_id && printerMatchesMaterials(printer, getJobMaterials(j))) {
        sharedJobs.push(j);
      }
    });
    const combinedQueue = directJobs.concat(sharedJobs);
    const printerReady = readyJobs.filter((j) => j.printer_id === printer.id);

    const switcherHtml = allPrinters
      .map((p) => {
        const activeCls = p.id === printer.id ? " is-active" : "";
        return (
          '<button type="button" class="printer-switch-btn' + activeCls +
          '" data-switch-printer="' + escapeHtml(p.id) + '" data-printer-id="' + escapeHtml(p.id) + '">' +
          escapeHtml(p.name) +
          "</button>"
        );
      })
      .join("");

    const capHours = settings.daytime_cap_hours || 3;
    const rulesList = printer.track === "sla"
      ? [t("slaRule1"), t("slaRule2"), t("slaRule3")]
      : [t("fdmRule1"), t("fdmRule2", { hours: capHours }), t("fdmRule3")];

    const readySectionHtml = printerReady.length
      ? '<div class="section-block">' +
        '<div class="section-head"><h2 class="section-title"><span class="section-tag section-tag--ink">' + escapeHtml(t("pickupTag")) + "</span><span>" + escapeHtml(t("detailReadyTitle")) + '</span></h2><span class="section-count">' + printerReady.length + "</span></div>" +
        '<div class="pickup-grid">' +
        printerReady.map(renderPickupCard).join("") +
        "</div></div>"
      : "";

    const queueBodyHtml = combinedQueue.length
      ? (sharedJobs.length
          ? '<p class="printer-queue-note">' + escapeHtml(t("detailSharedNote", { n: sharedJobs.length, track: printer.track.toUpperCase() })) + "</p>"
          : "") +
        '<ul class="queue-list">' + combinedQueue.map((j, idx) => renderQueueRow(j, idx + 1)).join("") + "</ul>"
      : '<div class="empty-box">' + escapeHtml(t("detailEmptyQueue", { name: printer.name })) + "</div>";

    return (
      '<div class="printer-detail-nav">' +
      '<button type="button" class="btn btn--ghost btn--sm" data-back-overview>' + escapeHtml(t("backToAll")) + "</button>" +
      '<div class="printer-switcher" role="navigation" aria-label="Printers">' + switcherHtml + "</div>" +
      "</div>" +
      '<article class="printer-hero" data-printer-id="' + escapeHtml(printer.id) + '" data-status="' + escapeHtml(displayStatus || "free") + '">' +
      '<div class="printer-hero-main">' +
      '<div class="printer-hero-media">' + (camHtml || plateStageHtml || photoHtml) + "</div>" +
      '<div class="printer-hero-info">' +
      '<div class="printer-hero-head">' +
      "<div>" +
      '<div class="printer-hero-kicker">' + escapeHtml(printer.track === "sla" ? "FORMLABS SLA · OPERATOR BATCHED" : "FDM · BAMBU LAB X2D") + "</div>" +
      '<h1 class="printer-hero-title">' + escapeHtml(printer.name) + "</h1>" +
      '<div class="printer-hero-model">' + escapeHtml(printer.model || "") + "</div>" +
      "</div>" +
      '<span class="pill ' + st.cls + '">' +
      (["printing", "washing", "curing"].includes(displayStatus) ? '<span class="live-dot" aria-hidden="true"></span>' : "") +
      escapeHtml(st.text) + "</span>" +
      "</div>" +
      telBadgeHtml +
      (loadedHtml
        ? '<div class="printer-hero-materials"><div class="printer-hero-label">' + escapeHtml(t("fieldMaterial")) + ' <span class="printer-hero-hint">· ' + escapeHtml(matHint) + "</span></div>" + loadedHtml + "</div>"
        : "") +
      (activeText
        ? '<div class="printer-hero-active"><span class="printer-hero-label">' + escapeHtml(activeBatch ? t("fieldBatch") : t("fieldActive")) + ":</span> " + escapeHtml(activeText) + "</div>"
        : "") +
      activePreviewHtml +
      liveProgressHtml +
      (showTimer
        ? '<div class="machine-timer-bar"><span>' + escapeHtml(t("fieldRemaining")) + '</span><span data-countdown="' + escapeHtml(endsAt) + '">' + escapeHtml(formatRemaining(endsAt)) + "</span></div>"
        : "") +
      (printer.notes ? '<div class="printer-hero-note"><strong>Note:</strong> ' + escapeHtml(printer.notes) + "</div>" : "") +
      (issueCount > 0 ? '<span class="pill pill--failed">' + escapeHtml(t("openIssuesFlag", { n: issueCount })) + "</span>" : "") +
      '<div class="printer-hero-actions">' +
      '<button type="button" class="btn ' + (intakeOpen ? "btn--primary" : "btn--dark") + '" data-submit-printer="' + escapeHtml(printer.id) + '"' + (intakeOpen ? "" : " disabled") + ">" + escapeHtml(intakeOpen ? t("queueOnMachine", { name: printer.name }) : t("submitPrintClosed")) + "</button>" +
      '<button type="button" class="btn btn--ghost" data-report-printer="' + escapeHtml(printer.id) + '">' + escapeHtml(t("btnReportIssue")) + "</button>" +
      "</div>" +
      "</div>" +
      "</div>" +
      "</article>" +
      readySectionHtml +
      '<div class="printer-detail-grid">' +
      '<section class="section-block">' +
      '<div class="section-head"><h2 class="section-title"><span class="section-tag' + (printer.track === "sla" ? " section-tag--ink" : "") + '">' + escapeHtml(printer.track.toUpperCase()) + "</span><span>" + escapeHtml(t("detailQueueTitle", { name: printer.name })) + '</span></h2><span class="section-count">' + combinedQueue.length + "</span></div>" +
      queueBodyHtml +
      "</section>" +
      '<aside class="printer-rules-card">' +
      '<h2 class="printer-rules-title">' + escapeHtml(t("detailRulesTitle")) + "</h2>" +
      '<ul class="rule-list">' + rulesList.map((r) => "<li>" + escapeHtml(r) + "</li>").join("") + "</ul>" +
      "</aside>" +
      "</div>"
    );
  }

  function renderMachineCard(printer, activeJobMap, batchMap, issueCountByPrinter, intakeOpen, readyJobMap) {
    const activeJob = printer.active_job_id ? activeJobMap.get(printer.active_job_id) : null;
    const activeBatch = printer.active_batch_id ? batchMap.get(printer.active_batch_id) : null;
    const batchJobs = resolveBatchJobs(activeBatch, activeJobMap, readyJobMap);
    const isHighlighted = deepLinkMachineId && deepLinkMachineId === printer.id;
    const issueCount = issueCountByPrinter.get(printer.id) || 0;
    const photoHtml = renderPrinterPhoto(printer, "machine-photo", 72, 82, true, "");

    let activeText = t("fieldIdle");
    if (activeBatch) {
      const codes = Array.isArray(activeBatch.job_codes) ? activeBatch.job_codes.join(", ") : "";
      activeText = activeBatch.code + (codes ? " (" + codes + ")" : "");
    } else if (activeJob) {
      activeText = activeJob.code + " · " + activeJob.maker_name + " / " + activeJob.part_name;
    } else if (printer.active_maker) {
      activeText = printer.active_maker;
    }

    const tel = printer.telemetry || null;
    const telFreshness = getTelemetryFreshness(printer);
    const displayStatus = displayedPrinterStatus(printer, telFreshness);
    const endsAt = printer.track === "sla" ? tel?.estimated_end_at : printer.ends_at;
    const showTimer = ["printing", "washing", "curing"].includes(displayStatus) && endsAt;
    const st = statusInfo(displayStatus, endsAt);
    const telLive = Boolean(tel && (!telFreshness || telFreshness.fresh) && displayStatus !== "check_printer");
    const telBadgeHtml = renderPrinterTelemetry(printer, displayStatus, telFreshness, activeBatch);
    const matHtml = printer.material
      ? escapeHtml(printer.material)
      : '<span class="unlinked-muted">' + escapeHtml(t("notLinked")) + "</span>";
    const camHtml = renderCameraFrame(printer, false, displayStatus);
    const plateTel = telLive ? tel : (printer.track === "sla" ? tel : null);
    const livePlate = !camHtml && !(activeBatch && Array.isArray(batchJobs) && batchJobs.length > 0)
      ? resolveLivePlateVisual(printer, activeJob, plateTel, displayStatus)
      : null;
    const plateStageHtml = livePlate ? renderPlateStage(livePlate, false) : "";
    const activePreviewHtml = plateStageHtml
      ? renderPlateMetaRow(livePlate)
      : renderActivePrintPreview(
          printer,
          activeJob,
          telLive ? tel : null,
          activeBatch,
          batchJobs,
          displayStatus,
          false
        );
    const liveProgressHtml = renderLiveProgressBar(telLive ? tel : null, displayStatus);

    const loadedMaterialsHtml = renderLoadedMaterials(printer);
    const kvRows =
      (loadedMaterialsHtml ? "<dt>" + escapeHtml(t("fieldMaterial")) + "</dt><dd>" + loadedMaterialsHtml + "</dd>" : "") +
      (activeBatch || activeJob || printer.active_maker
        ? "<dt>" + escapeHtml(activeBatch ? t("fieldBatch") : t("fieldActive")) + "</dt><dd>" + escapeHtml(activeText) + "</dd>"
        : "") +
      (printer.notes ? "<dt>Note</dt><dd>" + escapeHtml(printer.notes) + "</dd>" : "");

    const hasBodyContent = Boolean(kvRows || telBadgeHtml || activePreviewHtml || camHtml || plateStageHtml || liveProgressHtml || showTimer || issueCount > 0);

    return (
      '<article class="machine-card machine-card--clickable' + (isHighlighted ? " is-highlighted" : "") + '" data-printer-id="' + escapeHtml(printer.id) + '" data-open-printer="' + escapeHtml(printer.id) + '" data-status="' + escapeHtml(displayStatus || "free") + '">' +
      '<div class="machine-card-top">' +
      '<div class="machine-identity">' +
      photoHtml +
      "<div>" +
      '<h4 class="machine-name">' + escapeHtml(printer.name) + "</h4>" +
      '<div class="machine-model">' + escapeHtml(printer.model || "") + "</div>" +
      "</div>" +
      "</div>" +
      '<span class="pill ' + st.cls + '">' +
      (["printing", "washing", "curing"].includes(displayStatus) ? '<span class="live-dot" aria-hidden="true"></span>' : "") +
      escapeHtml(st.text) + "</span>" +
      "</div>" +
      (hasBodyContent
        ? '<div class="machine-body">' +
          (camHtml || plateStageHtml) +
          telBadgeHtml +
          (kvRows ? '<dl class="machine-kv">' + kvRows + "</dl>" : "") +
          activePreviewHtml +
          liveProgressHtml +
          (showTimer
            ? '<div class="machine-timer-bar"><span>' + escapeHtml(t("fieldRemaining")) + '</span><span data-countdown="' + escapeHtml(endsAt) + '">' + escapeHtml(formatRemaining(endsAt)) + "</span></div>"
            : "") +
          (issueCount > 0
            ? '<span class="pill pill--failed">' + escapeHtml(t("openIssuesFlag", { n: issueCount })) + "</span>"
            : "") +
          "</div>"
        : "") +
      '<div class="machine-card-foot">' +
      '<button type="button" class="btn-link-subtle" data-open-printer="' + escapeHtml(printer.id) + '">' + escapeHtml(t("openDetails")) + "</button>" +
      '<div class="machine-foot-actions">' +
      '<button type="button" class="btn-link-subtle" data-report-printer="' + escapeHtml(printer.id) + '">' + escapeHtml(t("btnReportIssue")) + "</button>" +
      "</div>" +
      "</div>" +
      "</article>"
    );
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
    if (Array.isArray(job.files) && job.files.length) {
      return job.files.reduce((acc, f) => acc + Math.max(1, Math.round(Number(f && f.copies) || 1)), 0);
    }
    const c = Number(job.copies);
    return Number.isFinite(c) && c >= 1 ? Math.round(c) : 1;
  }

  function renderQueueRow(job, pos, isAside = false) {
    const ti = getJobTimeInfo(job);
    const cm = String(job.color_mode || "single");
    const fileCount = Number(job.file_count) || (Array.isArray(job.files) ? job.files.length : 0);
    const totalCopies = getJobTotalCopies(job);
    const isMultiStl = fileCount > 1 && cm !== "two_part";
    const badges = [];
    if (isMultiStl && totalCopies > fileCount) {
      badges.push(
        '<span class="part-count-pill tabular">' +
        escapeHtml(t("queueMultiCopiesBadge", { files: fileCount, total: totalCopies })) +
        "</span>"
      );
    } else if (isMultiStl) {
      badges.push(
        '<span class="part-count-pill tabular">' +
        escapeHtml(t("queueMultiParts", { n: fileCount })) +
        "</span>"
      );
    } else if (totalCopies > 1) {
      badges.push(
        '<span class="part-count-pill tabular">' +
        escapeHtml(t("queueCopiesBadge", { n: totalCopies })) +
        "</span>"
      );
    }
    if (ti.sliced) {
      badges.push(
        '<span class="dur-pill dur-pill--exact tabular">' +
        escapeHtml(formatEstDuration(ti.estMinutes)) +
        ' <span class="dur-pill-tag">' + escapeHtml(t("exactCue")) + "</span></span>"
      );
    } else if (ti.estMinutes > 0) {
      badges.push(
        '<span class="dur-pill dur-pill--est tabular">~' +
        escapeHtml(formatEstDuration(ti.estMinutes) + " " + t("estShort")) +
        "</span>"
      );
    } else {
      badges.push(
        '<span class="meta-badge">' +
        escapeHtml(job.time_bucket === "overnight" ? t("tagOvernight") : job.time_bucket) +
        "</span>"
      );
    }
    if (ti.isSlicing) {
      badges.push(
        '<span class="slicing-badge"><span class="slicing-dot" aria-hidden="true"></span>' +
        escapeHtml(t("slicingExactTime")) +
        "</span>"
      );
    }
    if (ti.isOvernight) {
      badges.push('<span class="meta-badge meta-badge--overnight">' + escapeHtml(t("tagOvernight")) + "</span>");
    }

    const metaHtml = [];
    if (job.maker_name) {
      metaHtml.push("<span>" + escapeHtml(job.maker_name) + "</span>");
    }
    const matHtml = renderInlineMaterialSwatches(job);
    if (matHtml) {
      metaHtml.push(matHtml);
    }
    if (cm === "layer_swap") {
      const swapZ = job.color_swap_z_mm != null ? job.color_swap_z_mm : (job.preflight && job.preflight.color_swap_z_mm);
      const swapTxt = swapZ != null ? t("queueDualSwap", { z: formatDimVal(swapZ) }) : t("queueDualSwap", { z: "?" });
      metaHtml.push('<span class="queue-dual-tag tabular">' + escapeHtml(swapTxt) + "</span>");
    } else if (cm === "two_part") {
      metaHtml.push('<span class="queue-dual-tag">' + escapeHtml(t("queueDualTwoPart")) + "</span>");
    }
    if (ti.weightG != null) {
      const wStr = (ti.sliced ? "" : "~") + formatDimVal(ti.weightG) + "g";
      metaHtml.push('<span class="tabular">' + escapeHtml(wStr) + "</span>");
    } else if (ti.volumeMl != null) {
      metaHtml.push('<span class="tabular">~' + escapeHtml(formatDimVal(ti.volumeMl) + " mL") + "</span>");
    }
    if (job.delivery_mode === "usb") {
      metaHtml.push("<span>USB</span>");
    } else if (isMultiStl) {
      const firstName = job.file_name || (Array.isArray(job.files) && job.files[0] && job.files[0].file_name) || t("tagFile");
      metaHtml.push("<span>" + escapeHtml(t("queueMoreFiles", { first: firstName, n: fileCount - 1, total: fileCount })) + "</span>");
    } else if (job.file_name) {
      const fileLabel = job.has_secondary_file && job.secondary_file_name
        ? job.file_name + " + " + job.secondary_file_name
        : job.file_name;
      metaHtml.push("<span>" + escapeHtml(fileLabel) + "</span>");
    } else {
      metaHtml.push("<span>" + escapeHtml(t("tagFile")) + "</span>");
    }
    if (job.preferred_printer_id) {
      metaHtml.push("<span>" + escapeHtml(job.preferred_printer_id) + "</span>");
    }

    const hasStl = jobHasStl(job);
    const preview = (job.has_preview || hasStl)
      ? renderPartPreviewButton(
        job.has_preview ? jobPreviewUrl(job) : "",
        job.part_name,
        [],
        "queue-preview-button",
        (source) => job.has_preview
          ? '<img class="queue-preview"' + source + ' alt="' + escapeHtml(job.part_name) +
            '" width="100" height="75" loading="lazy" decoding="async">'
          : '<div class="queue-preview-3d-fallback" aria-hidden="true">3D</div>',
        hasStl ? job.id : null
      )
      : "";
    const posText = typeof pos === "string" ? pos : "#" + pos;
    return (
      '<li class="queue-row' + (preview ? " queue-row--preview" : "") + (isAside ? " queue-row--aside" : "") + '">' +
      preview + '<div class="queue-row-content">' +
      '<div class="queue-row-top">' +
      '<div><span class="queue-pos">' + escapeHtml(posText) + '</span> <span class="queue-code">' + escapeHtml(job.code) + '</span> <span class="queue-part">' + escapeHtml(job.part_name) + "</span></div>" +
      '<div class="queue-row-badges">' + badges.join("") + "</div>" +
      "</div>" +
      '<div class="queue-sub">' +
      metaHtml.join('<span class="meta-sep" aria-hidden="true">·</span>') +
      "</div>" +
      (job.queue_notice === "two_filament_testing"
        ? '<div class="telemetry-badge telemetry-badge--stale">' + escapeHtml(t("queueTwoFilamentTesting")) + "</div>"
        : "") +
      "</div></li>"
    );
  }

  function renderMyTickets(activeJobs, queuedFdm, queuedSla, readyJobs, printers) {
    const saved = loadTickets();
    const banner = $("myTicketBanner");
    if (!saved.length) {
      banner.hidden = true;
      return;
    }

    const printerMap = new Map(printers.map((p) => [p.id, p]));
    const html = saved
      .map((tk) => {
        let liveJob =
          activeJobs.find((j) => j.id === tk.id) ||
          readyJobs.find((j) => j.id === tk.id) ||
          queuedFdm.find((j) => j.id === tk.id) ||
          queuedSla.find((j) => j.id === tk.id);

        const detailParts = [];
        if (liveJob && liveJob.status === "queued") {
          if (liveJob.non_hardware) {
            detailParts.push('<span class="pill pill--aside">' + escapeHtml(t("ticketSetAside")) + "</span>");
          } else {
            const list = (liveJob.track === "sla" ? queuedSla : queuedFdm).filter((j) => !j.non_hardware);
            const idx = list.findIndex((j) => j.id === liveJob.id);
            if (idx >= 0) detailParts.push(escapeHtml(t("ticketQueuePos", { pos: idx + 1 })));
          }

          const ti = getJobTimeInfo(liveJob);
          if (ti.sliced) {
            detailParts.push('<strong class="ticket-time-exact tabular">' + escapeHtml(formatEstDuration(ti.estMinutes)) + "</strong>");
            if (ti.weightG != null) {
              detailParts.push('<span class="tabular">' + escapeHtml(formatDimVal(ti.weightG) + "g") + "</span>");
            }
          } else if (ti.estMinutes > 0) {
            detailParts.push('<span class="tabular">~' + escapeHtml(formatEstDuration(ti.estMinutes) + " " + t("estShort")) + "</span>");
            if (ti.isSlicing) {
              detailParts.push(
                '<span class="ticket-slicing"><span class="slicing-dot" aria-hidden="true"></span>' +
                escapeHtml(t("slicingExactTime")) +
                "</span>"
              );
            }
          }
        } else if (liveJob) {
          const pObj = liveJob.printer_id ? printerMap.get(liveJob.printer_id) : null;
          const eta = liveJob.ends_at ? formatRemaining(liveJob.ends_at) : "";
          if (pObj) detailParts.push(escapeHtml(pObj.name));
          if (eta) detailParts.push(escapeHtml(t("ticketEta", { eta })));
        }

        const st = liveJob ? statusInfo(liveJob.status, liveJob.ends_at) : { cls: "pill--tag", text: t("ticketArchived") };
        const detailsHtml = detailParts.join(' <span aria-hidden="true">·</span> ');

        const liveFileCount = liveJob
          ? (Number(liveJob.file_count) || (Array.isArray(liveJob.files) ? liveJob.files.length : 0))
          : 0;
        const liveTotalCopies = liveJob ? getJobTotalCopies(liveJob) : 1;
        let multiBadgeHtml = "";
        if (liveJob && liveFileCount > 1 && liveJob.color_mode !== "two_part") {
          const badgeTxt = liveTotalCopies > liveFileCount
            ? t("queueMultiCopiesBadge", { files: liveFileCount, total: liveTotalCopies })
            : t("queueMultiParts", { n: liveFileCount });
          multiBadgeHtml = '<span class="part-count-pill part-count-pill--dark tabular">' + escapeHtml(badgeTxt) + "</span>";
        } else if (liveJob && liveTotalCopies > 1) {
          multiBadgeHtml = '<span class="part-count-pill part-count-pill--dark tabular">' + escapeHtml(t("queueCopiesBadge", { n: liveTotalCopies })) + "</span>";
        }

        const canCancel = Boolean(liveJob && liveJob.status === "queued" && tk.cancel_token);
        const canDismiss = !liveJob || liveJob.status === "ready";

        return (
          '<div class="ticket-item">' +
          '<div class="ticket-main">' +
          '<span class="ticket-code">' + escapeHtml(tk.code || "#" + tk.id) + "</span>" +
          '<span class="ticket-part">' + escapeHtml((liveJob && liveJob.part_name) || tk.part_name || "") + "</span>" +
          multiBadgeHtml +
          '<span class="pill ' + st.cls + '">' + escapeHtml(st.text) + "</span>" +
          (detailsHtml ? '<span class="ticket-status-line">' + detailsHtml + "</span>" : "") +
          "</div>" +
          '<div class="ticket-actions">' +
          (canCancel
            ? '<button type="button" class="btn btn--danger btn--xs" data-cancel-ticket="' + escapeHtml(tk.id) + '">' + escapeHtml(t("btnCancelJob")) + "</button>"
            : "") +
          (canDismiss
            ? '<button type="button" class="btn btn--ghost-dark btn--xs" data-dismiss-ticket="' + escapeHtml(tk.id) + '">' + escapeHtml(t("btnDismiss")) + "</button>"
            : "") +
          "</div>" +
          "</div>"
        );
      })
      .join("");

    banner.hidden = false;
    $("myTicketList").innerHTML = html;
  }

  function stopFastSlicingPoll() {
    if (fastPollTimer !== null) {
      window.clearInterval(fastPollTimer);
      fastPollTimer = null;
    }
    fastPollRemaining = 0;
  }

  function hasUnslicedTrackedFdmTicket() {
    if (!state || !state.jobs) return false;
    const saved = loadTickets();
    if (!saved.length) return false;
    const queuedFdm = Array.isArray(state.jobs.queued_fdm) ? state.jobs.queued_fdm : [];
    const activeJobs = Array.isArray(state.jobs.active) ? state.jobs.active : [];
    const pool = queuedFdm.concat(activeJobs);
    for (let i = 0; i < saved.length; i++) {
      const job = pool.find((j) => j.id === saved[i].id);
      if (job && job.track === "fdm" && job.delivery_mode === "upload") {
        const ti = getJobTimeInfo(job);
        if (!ti.sliced && ti.isSlicing) return true;
      }
    }
    return false;
  }

  function startFastSlicingPoll() {
    stopFastSlicingPoll();
    fastPollRemaining = 12;
    fastPollTimer = window.setInterval(async () => {
      if (fastPollRemaining <= 0) {
        stopFastSlicingPoll();
        return;
      }
      fastPollRemaining--;
      if (!document.hidden && $("submitModal").hidden && $("issueModal").hidden) {
        await fetchState(true);
      }
      if (!hasUnslicedTrackedFdmTicket() || fastPollRemaining <= 0) {
        stopFastSlicingPoll();
      }
    }, 3000);
  }

  function refreshCountdownsOnly() {
    if (!state || document.hidden) return;
    document.querySelectorAll("[data-countdown]").forEach((el) => {
      const iso = el.getAttribute("data-countdown");
      if (iso) el.textContent = formatRemaining(iso);
    });
    // Also refresh printing pills containing ETA
    renderAll();
  }

  function applyStatePayload(data) {
    if (data && data.server_time) {
      const srv = Date.parse(data.server_time);
      if (Number.isFinite(srv)) serverOffsetMs = srv - Date.now();
    }
    state = data;
    renderAll();
    if (fastPollTimer !== null && !hasUnslicedTrackedFdmTicket()) {
      stopFastSlicingPoll();
    }
  }

  function hydrateInitialState() {
    const el = $("initialState");
    if (!el) return false;
    const raw = (el.textContent || "").trim();
    if (!raw || raw === "__INITIAL_STATE__") return false;
    try {
      const data = JSON.parse(raw);
      if (data && typeof data === "object" && Array.isArray(data.printers)) {
        applyStatePayload(data);
        return true;
      }
    } catch (_err) {
      // Fall back to live /api/state request
    }
    return false;
  }

  async function fetchState(silent) {
    try {
      const res = await fetch(BASE + "/api/state", { cache: "no-store" });
      if (!res.ok) throw new Error("HTTP " + res.status);
      const data = await res.json();
      applyStatePayload(data);
    } catch (err) {
      if (!silent) showToast(t("errNetwork"), true);
    }
  }

  /* ---------- Submit Modal Logic ---------- */

  function populateSubmitControls() {
    const isSla = formTrack === "sla";
    const effectiveMode = getEffectiveColorMode();
    const isDual = !isSla && effectiveMode !== "single";
    const isTwoPart = !isSla && effectiveMode === "two_part";

    if ($("colorTimingHint")) $("colorTimingHint").hidden = isSla;

    // Color mode segmented control (FDM only)
    if ($("colorModeWrap")) $("colorModeWrap").hidden = isSla;
    if ($("colorModeSeg")) {
      $("colorModeSeg").querySelectorAll("[data-color-tier]").forEach((btn) => {
        const tier = btn.getAttribute("data-color-tier");
        btn.classList.toggle("is-active", (tier === "dual") === isDual);
      });
    }

    if (isDual) {
      const dualInfo = getDualColorInfo();
      const colors = dualInfo.colors;
      const partnerMap = dualInfo.partnerMap;

      // Ensure Color 1 is valid and has at least one partner if possible
      const c1Valid = (c) => {
        if (!c || !colors.includes(c)) return false;
        const partners = partnerMap.get(c.toLowerCase());
        return Boolean(partners && partners.size > 0);
      };
      if (!c1Valid(formMaterial)) {
        const firstWithPartner = colors.find((c) => c1Valid(c));
        formMaterial = firstWithPartner || colors[0] || "";
      }

      const validPartners = partnerMap.get(String(formMaterial || "").toLowerCase()) || new Set();
      const c2Key = String(formSecondaryMaterial || "").toLowerCase();
      if (!formSecondaryMaterial || !colors.includes(formSecondaryMaterial) || !validPartners.has(c2Key)) {
        const firstPartner = colors.find((c) => validPartners.has(c.toLowerCase()));
        formSecondaryMaterial = firstPartner || colors.find((c) => c.toLowerCase() !== String(formMaterial || "").toLowerCase()) || "";
      }

      $("materialLabel").textContent = t("labelMaterial1");
      $("materialChips").innerHTML = colors
        .map((mat) => {
          const active = mat === formMaterial ? " is-active" : "";
          const swatch = lookupMaterialSwatch(mat);
          const swatchHtml = swatch
            ? '<span class="chip-swatch" aria-hidden="true" style="background:' + swatch + '"></span>'
            : "";
          return '<button type="button" class="chip chip--swatch' + active + '" data-material="' + escapeHtml(mat) + '">' + swatchHtml + escapeHtml(mat) + "</button>";
        })
        .join("");

      if ($("secondaryMaterialWrap")) $("secondaryMaterialWrap").hidden = false;
      if ($("materialLabel2")) $("materialLabel2").textContent = t("labelMaterial2");
      if ($("materialChips2")) {
        $("materialChips2").innerHTML = colors
          .map((mat) => {
            const isSame = mat.toLowerCase() === String(formMaterial || "").toLowerCase();
            const allowed = !isSame && validPartners.has(mat.toLowerCase());
            const active = allowed && mat === formSecondaryMaterial ? " is-active" : "";
            const disabledCls = !allowed ? " is-disabled" : "";
            const swatch = lookupMaterialSwatch(mat);
            const swatchHtml = swatch
              ? '<span class="chip-swatch" aria-hidden="true" style="background:' + swatch + '"></span>'
              : "";
            const tip = isSame
              ? t("color2SameTooltip")
              : (!allowed ? t("color2NoPrinterTooltip", { c1: formMaterial, c2: mat }) : "");
            return (
              '<button type="button" class="chip chip--swatch' + active + disabledCls + '"' +
              ' data-material2="' + escapeHtml(mat) + '"' +
              (!allowed ? " disabled" : "") +
              (tip ? ' title="' + escapeHtml(tip) + '"' : "") +
              ">" + swatchHtml + escapeHtml(mat) + "</button>"
            );
          })
          .join("");
      }

      // Live dual-color routing readout
      const routeEl = $("materialRouteHint");
      if (routeEl) {
        const pairStr = formMaterial + " + " + formSecondaryMaterial;
        const matched = formMaterial && formSecondaryMaterial
          ? getMatchingPrinters("fdm", pairStr)
          : [];
        if (matched.length) {
          const freeCount = matched.filter((p) => p.status === "free").length;
          const names = matched.map((p) => p.name).join(", ");
          const msg = freeCount > 0
            ? t("routeHintDualFree", { printers: names, colors: pairStr, free: freeCount })
            : t("routeHintDualBusy", { printers: names, colors: pairStr });
          routeEl.classList.toggle("route-hint--busy", freeCount === 0);
          routeEl.classList.remove("route-hint--warn");
          routeEl.innerHTML = '<span class="route-hint-dot" aria-hidden="true"></span><span>' + escapeHtml(msg) + "</span>";
          routeEl.hidden = false;
        } else if (formMaterial && formSecondaryMaterial) {
          routeEl.classList.add("route-hint--busy", "route-hint--warn");
          routeEl.innerHTML = '<span class="route-hint-dot" aria-hidden="true"></span><span>' + escapeHtml(t("routeHintDualNone", { colors: pairStr })) + "</span>";
          routeEl.hidden = false;
        } else {
          routeEl.hidden = true;
        }
      }

      // Dual method visual cards + live selected filament colors in isometric SVGs
      if ($("dualMethodWrap")) $("dualMethodWrap").hidden = false;
      const dualSeg = $("dualMethodSeg");
      if (dualSeg) {
        const computeIsoShades = (hexStr, fallbackHex) => {
          const raw = String(hexStr || fallbackHex || "#00AE42").trim().replace(/^#/, "");
          const valid = /^[0-9a-fA-F]{6}$/.test(raw) ? raw : String(fallbackHex || "00AE42").replace(/^#/, "");
          const r = parseInt(valid.slice(0, 2), 16);
          const g = parseInt(valid.slice(2, 4), 16);
          const b = parseInt(valid.slice(4, 6), 16);
          const lum = (0.299 * r + 0.587 * g + 0.114 * b) / 255;
          const clampHex = (cr, cg, cb) =>
            "#" +
            [cr, cg, cb]
              .map((v) => Math.max(0, Math.min(255, Math.round(v))).toString(16).padStart(2, "0"))
              .join("");
          if (lum > 0.92) {
            return { top: "#FFFFFF", left: "#ECECE4", right: "#D2D2C6" };
          }
          if (lum < 0.12) {
            return { top: "#484B52", left: "#282A2F", right: "#141518" };
          }
          const mix = (tr, tg, tb, t) => clampHex(r + (tr - r) * t, g + (tg - g) * t, b + (tb - b) * t);
          return {
            top: mix(255, 255, 255, 0.2),
            left: "#" + valid.toUpperCase(),
            right: mix(0, 0, 0, 0.24),
          };
        };
        const s1 = computeIsoShades(lookupMaterialSwatch(formMaterial), "#00AE42");
        const s2 = computeIsoShades(lookupMaterialSwatch(formSecondaryMaterial), "#FFFFFF");
        dualSeg.style.setProperty("--dual-c1-top", s1.top);
        dualSeg.style.setProperty("--dual-c1-left", s1.left);
        dualSeg.style.setProperty("--dual-c1-right", s1.right);
        dualSeg.style.setProperty("--dual-c2-top", s2.top);
        dualSeg.style.setProperty("--dual-c2-left", s2.left);
        dualSeg.style.setProperty("--dual-c2-right", s2.right);
        dualSeg.querySelectorAll("[data-dual-method]").forEach((btn) => {
          const active = btn.getAttribute("data-dual-method") === effectiveMode;
          btn.classList.toggle("is-active", active);
          btn.setAttribute("aria-pressed", active ? "true" : "false");
        });
      }
      if ($("dualMethodHint")) {
        $("dualMethodHint").textContent = isTwoPart ? t("dualHintTwoPart") : t("dualHintLayerSwap");
      }
    } else {
      const list = getSubmitMaterials(formTrack);
      if (!list.includes(formMaterial)) formMaterial = list[0] || "";

      $("materialLabel").textContent = isSla ? t("labelResin") : t("labelMaterial");
      $("materialChips").innerHTML = list
        .map((mat) => {
          const active = mat === formMaterial ? " is-active" : "";
          const swatch = lookupMaterialSwatch(mat);
          const swatchHtml = swatch
            ? '<span class="chip-swatch" aria-hidden="true" style="background:' + swatch + '"></span>'
            : "";
          const displayLabel = mat === "Any" ? t("anyLoadedMaterial") : mat;
          const isAnyColor = !isSla && mat === "Any";
          const badge = isAnyColor ? '<span class="chip-any-badge">' + escapeHtml(t("anyColorFaster")) + '</span>' : '';
          return '<button type="button" class="chip chip--swatch' + (isAnyColor ? ' chip--any' : '') + active + '" data-material="' + escapeHtml(mat) + '">' + swatchHtml + escapeHtml(displayLabel) + badge + "</button>";
        })
        .join("");

      if ($("secondaryMaterialWrap")) $("secondaryMaterialWrap").hidden = true;
      if ($("dualMethodWrap")) $("dualMethodWrap").hidden = true;

      // Live color-to-printer auto-routing readout
      const routeEl = $("materialRouteHint");
      if (routeEl) {
        const matched = getMatchingPrinters(formTrack, formMaterial);
        routeEl.classList.remove("route-hint--warn");
        if (matched.length) {
          const freeCount = matched.filter((p) => p.status === "free").length;
          const names = matched.map((p) => p.name).join(", ");
          const msg = freeCount > 0
            ? t("routeHintFree", { printers: names, free: freeCount })
            : t("routeHintBusy", { printers: names });
          routeEl.classList.toggle("route-hint--busy", freeCount === 0);
          routeEl.innerHTML = '<span class="route-hint-dot" aria-hidden="true"></span><span>' + escapeHtml(msg) + "</span>";
          routeEl.hidden = false;
        } else {
          routeEl.hidden = true;
        }
      }
    }

    // File upload labels, multiple attribute & secondary file drop visibility
    const fileLabel1 = $("fileLabel1");
    if (fileLabel1) {
      if (isTwoPart) {
        const sw1 = lookupMaterialSwatch(formMaterial);
        const swHtml1 = sw1
          ? '<span class="chip-swatch" aria-hidden="true" style="background:' + sw1 + '"></span>'
          : "";
        fileLabel1.innerHTML = '<span class="field-label-inline">' + swHtml1 + escapeHtml(t("labelFileUploadPart1") + (formMaterial ? " (" + formMaterial + ")" : "")) + "</span>";
      } else {
        fileLabel1.textContent = t("labelFileUpload");
      }
    }
    if ($("inputFile")) {
      $("inputFile").multiple = !isTwoPart;
      $("inputFile").required = false;
    }
    if ($("fileHint1")) {
      $("fileHint1").textContent = isTwoPart ? t("fileHintTwoPart") : t("fileHint");
    }
    if ($("fileDropWrap2")) {
      $("fileDropWrap2").hidden = !isTwoPart;
    }
    const fileLabel2 = $("fileLabel2");
    if (fileLabel2 && isTwoPart) {
      const sw2 = lookupMaterialSwatch(formSecondaryMaterial);
      const swHtml2 = sw2
        ? '<span class="chip-swatch" aria-hidden="true" style="background:' + sw2 + '"></span>'
        : "";
      fileLabel2.innerHTML = '<span class="field-label-inline">' + swHtml2 + escapeHtml(t("labelFileUpload2") + (formSecondaryMaterial ? " (" + formSecondaryMaterial + ")" : "")) + "</span>";
    }
    if ($("inputFile2")) {
      $("inputFile2").required = isTwoPart;
    }

    // Track guide explainer
    const guideEl = $("trackGuide");
    if (guideEl) {
      guideEl.textContent = isSla ? t("trackGuideSla") : t("trackGuideFdm");
    }

    // Track buttons
    $("trackSeg").querySelectorAll("[data-track]").forEach((btn) => {
      btn.classList.toggle("is-active", btn.getAttribute("data-track") === formTrack);
    });

    // SLA safety agreement checkbox
    $("resinRulesWrap").hidden = !isSla;

    // Station code visibility
    const reqCode = !state || !state.settings || state.settings.require_station_code !== false;
    $("stationCodeField").hidden = !reqCode;

    // Re-render file list & recompute immediate STL print time estimate whenever track or color mode changes
    renderStlFileList();
    updateStlMetaEstimate();
  }

  function ensureStlViewerLoaded() {
    if (window.MuszStlViewer && typeof window.MuszStlViewer.mountBuffer === "function") {
      return Promise.resolve(window.MuszStlViewer);
    }
    if (stlViewerLoadPromise) return stlViewerLoadPromise;
    stlViewerLoadPromise = new Promise((resolve, reject) => {
      const s = document.createElement("script");
      s.src = BASE + "/static/stl_viewer.js?v=" + STL_VIEWER_V;
      s.async = true;
      s.onload = () => {
        if (window.MuszStlViewer && typeof window.MuszStlViewer.mountBuffer === "function") {
          resolve(window.MuszStlViewer);
        } else {
          stlViewerLoadPromise = null;
          reject(new Error("STL viewer failed to initialize"));
        }
      };
      s.onerror = () => {
        stlViewerLoadPromise = null;
        reject(new Error("Failed to load STL viewer"));
      };
      document.head.appendChild(s);
    });
    return stlViewerLoadPromise;
  }

  function resolveMaterialRenderColor(track, materialLabel) {
    const clean = String(materialLabel || "").trim();
    const low = clean.toLowerCase();
    if (!low || low === "any" || low === "pla any") {
      return { hex: null, translucent: false };
    }
    if (low.includes("clear")) {
      return { hex: "#d6eaee", translucent: true };
    }
    // Prefer exact AMS tray hex when available on matching printers
    const printers = ((state && state.printers) || []).filter((p) => p.track === track);
    for (let i = 0; i < printers.length; i++) {
      const trays = printers[i].telemetry && Array.isArray(printers[i].telemetry.ams_trays)
        ? printers[i].telemetry.ams_trays
        : [];
      for (let j = 0; j < trays.length; j++) {
        const tr = trays[j];
        if (tr && /^#[0-9a-fA-F]{6}$/.test(tr.color || "") && formatTrayLabel(tr).toLowerCase() === low) {
          return { hex: tr.color, translucent: false };
        }
      }
    }
    const sw = lookupMaterialSwatch(clean);
    if (sw && /^#[0-9a-fA-F]{6}$/.test(sw)) {
      return { hex: sw, translucent: false };
    }
    return { hex: null, translucent: false };
  }

  function formatDimVal(val) {
    const r = Math.round((Number(val) || 0) * 10) / 10;
    return Number.isInteger(r) ? String(r) : r.toFixed(1);
  }

  function formatEstDuration(minutes) {
    const mins = Math.max(1, Math.round(Number(minutes) || 0));
    const h = Math.floor(mins / 60);
    const m = mins % 60;
    if (h > 0 && m > 0) return h + "h " + m + "m";
    if (h > 0) return h + "h";
    return m + "m";
  }

  function fileKey(file) {
    if (!file) return "";
    return String(file.name || "") + "::" + String(file.size || 0) + "::" + String(file.lastModified || 0);
  }

  function formatBytes(bytes) {
    const b = Math.max(0, Number(bytes) || 0);
    if (b >= 1024 * 1024) return (b / (1024 * 1024)).toFixed(1) + " MB";
    if (b >= 1024) return Math.round(b / 1024) + " KB";
    return b + " B";
  }

  function stripStlExt(name) {
    return String(name || "").replace(/\.stl$/i, "").trim();
  }

  function syncPrimaryStlCache() {
    const first = selectedStlFiles[0] || null;
    cachedStlFile = first ? first.file : null;
    cachedStlBuffer = first ? first.buffer : null;
    cachedStlMesh = first ? first.mesh : null;
  }

  function clearStlCache() {
    selectedStlFiles = [];
    cachedStlFile = null;
    cachedStlBuffer = null;
    cachedStlMesh = null;
    formSwapZ = null;
  }

  function clearStlCache2() {
    cachedStlFile2 = null;
    cachedStlBuffer2 = null;
    cachedStlMesh2 = null;
  }

  function resetSelectedStlFiles() {
    clearStlCache();
    if ($("inputFile")) $("inputFile").value = "";
    renderStlFileList();
    updateStlMetaEstimate();
  }

  function maybeAutoFillPartName() {
    const partEl = $("inputPart");
    if (!partEl) return;
    const cur = partEl.value.trim();
    if (cur && (!lastAutoPartName || cur !== lastAutoPartName)) {
      return;
    }
    if (!selectedStlFiles.length) {
      if (lastAutoPartName && cur === lastAutoPartName) {
        partEl.value = "";
        lastAutoPartName = "";
      }
      return;
    }
    const stem = stripStlExt(selectedStlFiles[0].file.name);
    let suggested = stem.slice(0, 80);
    if (selectedStlFiles.length > 1) {
      const suffix = t("stlMoreSuffix", { n: selectedStlFiles.length - 1 });
      const maxStem = Math.max(12, 80 - suffix.length - 1);
      suggested = (stem.slice(0, maxStem).trim() + " " + suffix).trim();
    }
    partEl.value = suggested;
    lastAutoPartName = suggested;
  }

  function getActiveSwapMeshHeight() {
    const mode = getEffectiveColorMode();
    if (mode !== "two_part" && selectedStlFiles.length > 1) {
      let maxH = 0;
      for (let i = 0; i < selectedStlFiles.length; i++) {
        const m = selectedStlFiles[i].mesh;
        if (m && m.h > maxH) maxH = m.h;
      }
      return maxH;
    }
    return cachedStlMesh ? cachedStlMesh.h : 0;
  }

  function destroyConfirmViewer() {
    if (confirmViewerHandle && typeof confirmViewerHandle.destroy === "function") {
      confirmViewerHandle.destroy();
    }
    confirmViewerHandle = null;
  }

  function setSubmitStep(step) {
    const previousStep = submitStep;
    submitStep = step === "confirm" ? "confirm" : "form";
    const isConfirm = submitStep === "confirm";
    const formEl = $("submitForm");
    const confirmEl = $("submitConfirmStep");
    if (formEl) formEl.hidden = isConfirm;
    if (confirmEl) {
      confirmEl.hidden = !isConfirm;
      if (isConfirm) confirmEl.scrollTop = 0;
    }
    const b1 = $("submitStepBadge1");
    const b2 = $("submitStepBadge2");
    if (b1) {
      b1.classList.toggle("is-active", !isConfirm);
      b1.classList.toggle("is-done", isConfirm);
    }
    if (b2) {
      b2.classList.toggle("is-active", isConfirm);
    }
    const titleEl = $("submitModalTitle");
    if (titleEl) {
      titleEl.textContent = isConfirm ? t("confirmModalTitle") : t("submitModalTitle");
    }
    if (submitStep !== previousStep && activePublicModal?.id === "submitModal") {
      $("submitModal").querySelector(".modal-close").focus();
    }
  }

  function publicModalOpenerSelector(opener) {
    if (opener.id) return "#" + CSS.escape(opener.id);
    const attr = opener.hasAttribute("data-report-printer") ? "data-report-printer" : "data-submit-printer";
    return "[" + attr + '="' + CSS.escape(opener.getAttribute(attr) || "") + '"]';
  }

  function setPublicBackgroundInert(inert) {
    document.querySelectorAll(".site-header, .page-main, .site-footer").forEach((element) => {
      element.inert = inert;
    });
  }

  function showPublicModal(id, opener) {
    const modal = $(id);
    activePublicModal = { id, opener };
    publicModalInstances.set(id, activePublicModal);
    modal.hidden = false;
    setPublicBackgroundInert(true);
    modal.querySelector(".modal-close").focus();
  }

  function focusPublicModalOpener(opener) {
    const candidates = document.querySelectorAll(publicModalOpenerSelector(opener) + ", #openSubmitBtn, .brand-lockup");
    const visible = (element) => !element.disabled && element.getClientRects().length;
    const target = visible(opener) ? opener :
      Array.from(candidates).find((element) => element.matches(publicModalOpenerSelector(opener)) && visible(element)) ||
      Array.from(candidates).find(visible);
    target?.focus({ preventScroll: true });
  }

  function hidePublicModal(id) {
    if (activePublicModal?.id !== id) return;
    const { opener } = activePublicModal;
    activePublicModal = null;
    $(id).hidden = true;
    setPublicBackgroundInert(false);
    focusPublicModalOpener(opener);
  }

  function closeSubmitModal() {
    hidePublicModal("submitModal");
    destroyConfirmViewer();
    setSubmitStep("form");
  }

  function getTotalSelectedCopies() {
    if (!selectedStlFiles.length) return 0;
    if (getEffectiveColorMode() === "two_part") {
      return Math.max(1, Math.min(MAX_TOTAL_COPIES, Number(selectedStlFiles[0].copies) || 1));
    }
    return selectedStlFiles.reduce(
      (acc, it) => acc + Math.max(1, Math.min(MAX_TOTAL_COPIES, Number(it.copies) || 1)),
      0
    );
  }

  function getExpandedSelectedMeshes() {
    const out = [];
    for (let i = 0; i < selectedStlFiles.length; i++) {
      const it = selectedStlFiles[i];
      if (!it || !it.mesh) continue;
      const cp = Math.max(1, Math.min(MAX_TOTAL_COPIES, Number(it.copies) || 1));
      for (let k = 0; k < cp && out.length < MAX_TOTAL_COPIES; k++) {
        out.push(it.mesh);
      }
    }
    return out;
  }

  function adjustStlCopies(index, delta) {
    if (index < 0 || index >= selectedStlFiles.length) return;
    const item = selectedStlFiles[index];
    const cur = Math.max(1, Math.min(MAX_TOTAL_COPIES, Number(item.copies) || 1));
    const isTwoPart = getEffectiveColorMode() === "two_part";
    const totalNow = getTotalSelectedCopies();
    let next = cur + delta;
    if (next < 1) next = 1;
    if (isTwoPart) {
      if (next > MAX_TOTAL_COPIES) next = MAX_TOTAL_COPIES;
    } else {
      const otherCopies = totalNow - cur;
      const maxForThis = Math.max(1, MAX_TOTAL_COPIES - otherCopies);
      if (next > maxForThis) {
        next = maxForThis;
        showToast(t("errMaxCopies", { max: MAX_TOTAL_COPIES }), true);
      }
    }
    if (next === cur) return;
    item.copies = next;
    renderStlFileList();
    updateStlMetaEstimate();
  }

  function computeCurrentEstimate() {
    const viewer = window.MuszStlViewer;
    if (!viewer) return null;
    const capHours = (state && state.settings && state.settings.daytime_cap_hours) || 3;
    const capMin = capHours * 60;
    const mode = getEffectiveColorMode();
    if (mode === "two_part" && cachedStlMesh && cachedStlMesh2 && typeof viewer.estimateDualPrint === "function") {
      const cp = selectedStlFiles[0] ? Math.max(1, Number(selectedStlFiles[0].copies) || 1) : 1;
      return viewer.estimateDualPrint(cachedStlMesh, cachedStlMesh2, formTrack, capMin, { copies: cp });
    }
    const expandedMeshes = getExpandedSelectedMeshes();
    if (mode !== "two_part" && expandedMeshes.length > 1 && typeof viewer.estimateMultiPrint === "function") {
      return viewer.estimateMultiPrint(expandedMeshes, formTrack, capMin, { colorMode: mode });
    }
    if (cachedStlMesh && typeof viewer.estimatePrint === "function") {
      return viewer.estimatePrint(cachedStlMesh, formTrack, capMin, { colorMode: mode });
    }
    return null;
  }

  function renderStlFileList() {
    const listEl = $("stlFileList");
    if (!listEl) return;
    const focused = document.activeElement;
    const focusedStepper = listEl.contains(focused) && focused.matches(".stl-qty-btn") ? focused : null;
    if (!selectedStlFiles.length) {
      listEl.hidden = true;
      listEl.innerHTML = "";
      return;
    }

    const mode = getEffectiveColorMode();
    const isTwoPart = mode === "two_part";
    const viewer = window.MuszStlViewer;
    const capHours = (state && state.settings && state.settings.daytime_cap_hours) || 3;
    const capMin = capHours * 60;
    const totalBytes = selectedStlFiles.reduce((acc, it) => acc + (it.file ? it.file.size : 0), 0);
    const totalCopies = getTotalSelectedCopies();

    const rowsHtml = selectedStlFiles
      .map((item, idx) => {
        const fname = item.file ? item.file.name : "";
        const copies = Math.max(1, Math.min(MAX_TOTAL_COPIES, Number(item.copies) || 1));
        const sizeStr = formatBytes(item.file ? item.file.size : 0);
        let subText = sizeStr;
        if (item.mesh && viewer && typeof viewer.estimatePrint === "function") {
          const pEst = viewer.estimatePrint(item.mesh, formTrack, capMin, { colorMode: "single" });
          if (pEst) {
            subText += " · " + t("stlPartMetaEst", {
              w: formatDimVal(pEst.dims[0]),
              d: formatDimVal(pEst.dims[1]),
              h: formatDimVal(pEst.dims[2]),
              time: formatEstDuration(pEst.estMinutes)
            });
          }
        } else if (!item.parsed) {
          subText += " · " + t("stlParsingPart");
        } else {
          subText += " · " + t("stlPartUnparsed");
        }
        const canInc = isTwoPart ? copies < MAX_TOTAL_COPIES : totalCopies < MAX_TOTAL_COPIES;
        const qtyStepperHtml =
          '<div class="stl-qty-stepper" role="group" aria-label="' + escapeHtml(t("stlCopiesLabel")) + '">' +
          '<button type="button" class="stl-qty-btn" data-qty-dec="' + idx + '"' +
          (copies <= 1 ? " disabled" : "") +
          ' aria-label="' + escapeHtml(t("stlDecCopiesLabel", { name: fname })) + '">−</button>' +
          '<span class="stl-qty-val tabular">×' + copies + "</span>" +
          '<button type="button" class="stl-qty-btn" data-qty-inc="' + idx + '"' +
          (!canInc ? " disabled" : "") +
          ' aria-label="' + escapeHtml(t("stlIncCopiesLabel", { name: fname })) + '">+</button>' +
          "</div>";
        return (
          '<div class="stl-file-row">' +
          '<div class="stl-file-info">' +
          '<div class="stl-file-name">' + escapeHtml(fname) + "</div>" +
          '<div class="stl-file-sub tabular">' + escapeHtml(subText) + "</div>" +
          "</div>" +
          '<div class="stl-file-actions">' +
          qtyStepperHtml +
          '<button type="button" class="stl-file-remove" data-remove-stl="' + idx + '" aria-label="' +
          escapeHtml(t("stlRemovePartLabel", { name: fname })) + '">×</button>' +
          "</div>" +
          "</div>"
        );
      })
      .join("");

    const canAddMore = !isTwoPart && selectedStlFiles.length < MAX_MULTI_FILES && totalCopies < MAX_TOTAL_COPIES;
    let headHtml = "";
    if (isTwoPart) {
      headHtml =
        '<div class="stl-file-list-head">' +
        '<span>' + escapeHtml(t("stlTwoPartCopiesHead", { n: totalCopies, max: MAX_TOTAL_COPIES })) + "</span>" +
        '<span class="stl-file-quota tabular">' + escapeHtml(t("stlQuotaInfo", { used: formatBytes(totalBytes) })) + "</span>" +
        "</div>";
    } else {
      const headLabel = totalCopies > selectedStlFiles.length
        ? t("stlSelectedCopiesHead", { files: selectedStlFiles.length, total: totalCopies, max: MAX_TOTAL_COPIES })
        : t("stlSelectedPartsHead", { n: selectedStlFiles.length, max: MAX_MULTI_FILES });
      headHtml =
        '<div class="stl-file-list-head">' +
        '<span>' + escapeHtml(headLabel) + "</span>" +
        '<span class="stl-file-quota tabular">' + escapeHtml(t("stlQuotaInfo", { used: formatBytes(totalBytes) })) + "</span>" +
        "</div>";
    }
    const footHtml = canAddMore
      ? '<div class="stl-file-list-foot">' +
        '<button type="button" id="addMoreStlBtn" class="stl-add-more-btn" data-add-more-stl>' +
        escapeHtml(t("stlAddMoreBtn")) +
        "</button>" +
        "</div>"
      : "";

    listEl.innerHTML = headHtml + rowsHtml + footHtml;
    listEl.hidden = false;
    if (focusedStepper) {
      const { qtyInc, qtyDec } = focusedStepper.dataset;
      const index = qtyInc ?? qtyDec;
      const preferred = qtyInc === undefined ? "dec" : "inc";
      const fallback = qtyInc === undefined ? "inc" : "dec";
      const button = listEl.querySelector(`[data-qty-${preferred}="${index}"]:enabled`) ||
        listEl.querySelector(`[data-qty-${fallback}="${index}"]:enabled`);
      button?.focus({ preventScroll: true });
    }
  }

  function updateStlMetaEstimate() {
    const metaEl = $("stlMeta");
    const metaEl2 = $("stlMeta2");
    const mode = getEffectiveColorMode();
    const totalCopies = getTotalSelectedCopies();

    if (metaEl2) {
      if (mode === "two_part" && cachedStlMesh2) {
        metaEl2.textContent = t("stlLoadedPart2Dims", {
          w: formatDimVal(cachedStlMesh2.w),
          d: formatDimVal(cachedStlMesh2.d),
          h: formatDimVal(cachedStlMesh2.h)
        });
        metaEl2.hidden = false;
      } else if (mode === "two_part" && cachedStlFile2) {
        metaEl2.textContent = t("stlLoadedPart2Ok");
        metaEl2.hidden = false;
      } else {
        metaEl2.hidden = true;
        metaEl2.textContent = "";
      }
    }

    if (!metaEl) return;
    metaEl.classList.remove("stl-meta--warn");
    if (!selectedStlFiles.length) {
      metaEl.hidden = true;
      metaEl.textContent = "";
      return;
    }

    const est = computeCurrentEstimate();
    if (mode === "two_part") {
      if (est && cachedStlMesh && cachedStlMesh2) {
        formTimeBucket = est.timeBucket;
        const dur = formatEstDuration(est.estMinutes);
        const cpPrefix = totalCopies > 1 ? "×" + totalCopies + " · " : "";
        metaEl.textContent = cpPrefix + t("stlLoadedDualDimsEst", {
          w: formatDimVal(est.dims[0]),
          d: formatDimVal(est.dims[1]),
          h: formatDimVal(est.dims[2]),
          time: dur
        }) + (est.autoOvernight ? " · " + t("tagOvernight") : "");
        metaEl.classList.toggle("stl-meta--warn", !est.fitsBuildVolume);
        metaEl.hidden = false;
        return;
      }
      if (cachedStlMesh) {
        if (est) formTimeBucket = est.timeBucket;
        metaEl.textContent = t("stlNeedPart2", {
          w: formatDimVal(cachedStlMesh.w),
          d: formatDimVal(cachedStlMesh.d),
          h: formatDimVal(cachedStlMesh.h)
        });
        metaEl.hidden = false;
        return;
      }
    }

    if (mode !== "two_part" && (selectedStlFiles.length > 1 || totalCopies > 1)) {
      const bedShort = formTrack === "sla" ? "200×125" : "256×256";
      if (est) {
        formTimeBucket = est.timeBucket;
        const dur = formatEstDuration(est.estMinutes);
        if (selectedStlFiles.length === 1 && totalCopies > 1) {
          if (!est.fitsBuildVolume) {
            metaEl.textContent = t("stlSingleCopiesExceeds", { n: totalCopies, bed: bedShort, time: dur });
            metaEl.classList.add("stl-meta--warn");
          } else {
            metaEl.textContent = t(est.autoOvernight ? "stlSingleCopiesFitsOvernight" : "stlSingleCopiesFits", {
              n: totalCopies,
              bed: bedShort,
              time: dur
            });
          }
        } else if (!est.fitsBuildVolume) {
          metaEl.textContent = t("stlMultiSummaryExceeds", { n: totalCopies, bed: bedShort, time: dur });
          metaEl.classList.add("stl-meta--warn");
        } else {
          metaEl.textContent = t(est.autoOvernight ? "stlMultiSummaryFitsOvernight" : "stlMultiSummaryFits", {
            n: totalCopies,
            bed: bedShort,
            time: dur
          });
        }
        metaEl.hidden = false;
      } else {
        metaEl.textContent = t("stlMultiSummaryPending", { n: totalCopies });
        metaEl.hidden = false;
      }
      return;
    }

    if (est && cachedStlMesh) {
      formTimeBucket = est.timeBucket;
      const dur = formatEstDuration(est.estMinutes);
      metaEl.textContent = t(est.autoOvernight ? "stlLoadedDimsEstOvernight" : "stlLoadedDimsEst", {
        w: formatDimVal(est.dims[0]),
        d: formatDimVal(est.dims[1]),
        h: formatDimVal(est.dims[2]),
        time: dur
      });
      metaEl.classList.toggle("stl-meta--warn", !est.fitsBuildVolume);
      metaEl.hidden = false;
    }
  }

  function fallbackEstimateFromDims(w, d, h) {
    const capHours = (state && state.settings && state.settings.daytime_cap_hours) || 3;
    const capMin = capHours * 60;
    const estMin = formTrack === "sla"
      ? Math.max(12, Math.round(((h / 0.10) * 4.5) / 60.0 + 12.0))
      : Math.max(8, Math.round(((w * d * h * 0.25) / 12.0 + (h / 0.20) * 1.6) / 60.0 + 6.0));
    const autoOvernight = estMin > capMin;
    const timeBucket = autoOvernight
      ? "overnight"
      : (estMin < 60 ? "<1h" : (estMin <= 180 ? "1-3h" : "3-6h"));
    return { estMinutes: estMin, autoOvernight, timeBucket };
  }

  async function parseSelectedEntry(entry) {
    if (!entry || !entry.file) return;
    const viewerPromise = ensureStlViewerLoaded().catch(() => null);
    try {
      const buf = entry.buffer || await entry.file.arrayBuffer();
      entry.buffer = buf;
      const viewer = await viewerPromise;
      if (!selectedStlFiles.includes(entry)) return;

      if (viewer && typeof viewer.parseBuffer === "function") {
        entry.mesh = viewer.parseBuffer(buf) || null;
      }
      entry.parsed = true;
      syncPrimaryStlCache();
      renderStlFileList();

      if (selectedStlFiles.length === 1 && !entry.mesh) {
        // Fallback quick dimension scan for single STL when viewer script failed to load
        const metaEl = $("stlMeta");
        if (metaEl) {
          const view = new DataView(buf);
          let minX = Infinity, minY = Infinity, minZ = Infinity;
          let maxX = -Infinity, maxY = -Infinity, maxZ = -Infinity;
          let valid = false;
          if (buf.byteLength >= 84) {
            const triCount = view.getUint32(80, true);
            if (triCount > 0 && 84 + triCount * 50 === buf.byteLength) {
              const step = Math.max(1, Math.floor(triCount / 20000));
              for (let i = 0; i < triCount; i += step) {
                const base = 84 + i * 50 + 12;
                for (let v = 0; v < 3; v++) {
                  const off = base + v * 12;
                  const x = view.getFloat32(off, true);
                  const y = view.getFloat32(off + 4, true);
                  const z = view.getFloat32(off + 8, true);
                  if (Number.isFinite(x) && Number.isFinite(y) && Number.isFinite(z)) {
                    if (x < minX) minX = x; if (x > maxX) maxX = x;
                    if (y < minY) minY = y; if (y > maxY) maxY = y;
                    if (z < minZ) minZ = z; if (z > maxZ) maxZ = z;
                    valid = true;
                  }
                }
              }
            }
          }
          if (valid && maxX >= minX && maxY >= minY && maxZ >= minZ) {
            const w = Math.max(1, Math.round((maxX - minX) * 10) / 10);
            const d = Math.max(1, Math.round((maxY - minY) * 10) / 10);
            const h = Math.max(1, Math.round((maxZ - minZ) * 10) / 10);
            const fb = fallbackEstimateFromDims(w, d, h);
            formTimeBucket = fb.timeBucket;
            metaEl.textContent = t(fb.autoOvernight ? "stlLoadedDimsEstOvernight" : "stlLoadedDimsEst", {
              w: formatDimVal(w),
              d: formatDimVal(d),
              h: formatDimVal(h),
              time: formatEstDuration(fb.estMinutes)
            });
          } else {
            metaEl.textContent = t("stlLoadedOk");
          }
          metaEl.hidden = false;
        }
        return;
      }

      updateStlMetaEstimate();
    } catch (_err) {
      entry.parsed = true;
      if (selectedStlFiles.includes(entry)) {
        syncPrimaryStlCache();
        renderStlFileList();
        updateStlMetaEstimate();
      }
    }
  }

  function addSelectedStlFiles(fileList) {
    const incoming = Array.from(fileList || []).filter(Boolean);
    const errBox = $("submitError");
    if (errBox) errBox.hidden = true;

    const mode = getEffectiveColorMode();
    const isTwoPart = mode === "two_part";

    if (!incoming.length) return;

    if (isTwoPart) {
      const f = incoming[0];
      const lower = String(f.name || "").toLowerCase();
      if (!ALLOWED_EXTS.some((ext) => lower.endsWith(ext))) {
        if (errBox) {
          errBox.textContent = t("errFileExt");
          errBox.hidden = false;
        }
        return;
      }
      if (f.size > MAX_FILE_BYTES) {
        if (errBox) {
          errBox.textContent = t("errFileSize");
          errBox.hidden = false;
        }
        return;
      }
      const entry = { key: fileKey(f), file: f, buffer: null, mesh: null, parsed: false, copies: 1 };
      selectedStlFiles = [entry];
      formSwapZ = null;
      syncPrimaryStlCache();
      if ($("inputFile")) $("inputFile").value = "";
      maybeAutoFillPartName();
      renderStlFileList();
      updateStlMetaEstimate();
      parseSelectedEntry(entry);
      return;
    }

    const existingKeys = new Set(selectedStlFiles.map((it) => it.key));
    let totalBytes = selectedStlFiles.reduce((acc, it) => acc + (it.file ? it.file.size : 0), 0);
    const addedEntries = [];
    let skippedDuplicate = false;
    let firstErr = "";

    for (let i = 0; i < incoming.length; i++) {
      const f = incoming[i];
      const lower = String(f.name || "").toLowerCase();
      if (!ALLOWED_EXTS.some((ext) => lower.endsWith(ext))) {
        if (!firstErr) firstErr = t("errFileExt");
        continue;
      }
      const key = fileKey(f);
      if (existingKeys.has(key)) {
        skippedDuplicate = true;
        continue;
      }
      if (selectedStlFiles.length + addedEntries.length >= MAX_MULTI_FILES) {
        if (!firstErr) firstErr = t("errMaxFiles");
        break;
      }
      if (getTotalSelectedCopies() + addedEntries.length >= MAX_TOTAL_COPIES) {
        if (!firstErr) firstErr = t("errMaxCopies", { max: MAX_TOTAL_COPIES });
        break;
      }
      if (totalBytes + f.size > MAX_FILE_BYTES) {
        if (!firstErr) firstErr = t("errTotalFileSize");
        continue;
      }
      existingKeys.add(key);
      totalBytes += f.size;
      addedEntries.push({ key, file: f, buffer: null, mesh: null, parsed: false, copies: 1 });
    }

    if ($("inputFile")) $("inputFile").value = "";

    if (firstErr && errBox) {
      errBox.textContent = firstErr;
      errBox.hidden = false;
    } else if (skippedDuplicate && !addedEntries.length) {
      showToast(t("errMultiDuplicate"));
    }

    if (!addedEntries.length) return;

    selectedStlFiles = selectedStlFiles.concat(addedEntries);
    formSwapZ = null;
    syncPrimaryStlCache();
    maybeAutoFillPartName();
    renderStlFileList();
    updateStlMetaEstimate();

    addedEntries.forEach((entry) => {
      parseSelectedEntry(entry);
    });
  }

  function removeSelectedStlFile(index) {
    if (index < 0 || index >= selectedStlFiles.length) return;
    selectedStlFiles.splice(index, 1);
    formSwapZ = null;
    syncPrimaryStlCache();
    maybeAutoFillPartName();
    renderStlFileList();
    updateStlMetaEstimate();
  }

  async function inspectStlFile2(file) {
    const metaEl2 = $("stlMeta2");
    if (!file || file !== cachedStlFile2) {
      clearStlCache2();
    }
    if (!file || !String(file.name || "").toLowerCase().endsWith(".stl")) {
      if (metaEl2) {
        metaEl2.hidden = true;
        metaEl2.textContent = "";
      }
      updateStlMetaEstimate();
      return;
    }
    const viewerPromise = ensureStlViewerLoaded().catch(() => null);
    try {
      const buf = await file.arrayBuffer();
      cachedStlFile2 = file;
      cachedStlBuffer2 = buf;
      cachedStlMesh2 = null;

      const viewer = await viewerPromise;
      if (cachedStlFile2 !== file) return;

      if (viewer && typeof viewer.parseBuffer === "function") {
        const parsed = viewer.parseBuffer(buf);
        if (parsed) {
          cachedStlMesh2 = parsed;
        }
      }
      updateStlMetaEstimate();
    } catch (_err) {
      if (metaEl2) {
        metaEl2.textContent = t("stlLoadedPart2Ok");
        metaEl2.hidden = false;
      }
    }
  }

  function openSubmitModal(machineId, opener) {
    if (!state || !state.settings || state.settings.intake_open === false) {
      showToast(t("intakePausedToast"), true);
      return;
    }
    const targetId = machineId || deepLinkMachineId || "";
    const printers = (state && state.printers) || [];
    const target = targetId ? printers.find((p) => p.id === targetId) : null;
    if (target) {
      formTrack = target.track === "sla" ? "sla" : "fdm";
      const targetMats = extractPrinterMaterials(target);
      if (targetMats.length) formMaterial = targetMats[0];
    }
    destroyConfirmViewer();
    setSubmitStep("form");
    $("submitError").hidden = true;
    if ($("confirmError")) $("confirmError").hidden = true;
    formDelivery = "upload";
    formTimeBucket = "1-3h";
    if (formTrack === "sla") {
      formColorMode = "single";
    }
    const fileInput = $("inputFile");
    if (fileInput && fileInput.files && fileInput.files.length && !selectedStlFiles.length) {
      addSelectedStlFiles(fileInput.files);
    } else if (!selectedStlFiles.length) {
      clearStlCache();
      if ($("stlMeta")) {
        $("stlMeta").hidden = true;
        $("stlMeta").textContent = "";
      }
      renderStlFileList();
    }
    const fileInput2 = $("inputFile2");
    const existingFile2 = fileInput2 && fileInput2.files && fileInput2.files[0] ? fileInput2.files[0] : null;
    if (existingFile2) {
      inspectStlFile2(existingFile2);
    } else {
      clearStlCache2();
      if ($("stlMeta2")) {
        $("stlMeta2").hidden = true;
        $("stlMeta2").textContent = "";
      }
    }
    populateSubmitControls();
    showPublicModal("submitModal", opener);
  }

  function validateSubmitFields() {
    const makerName = $("inputName").value.trim();
    const contact = $("inputContact").value.trim();
    const partName = $("inputPart").value.trim();
    const notes = $("inputNotes").value.trim();
    const stationCode = $("inputStationCode").value.trim();
    const reqCode = !state || !state.settings || state.settings.require_station_code !== false;
    const resinOk = $("inputResinRules").checked;
    const files = selectedStlFiles.map((it) => it.file).filter(Boolean);
    const file = files[0] || null;
    const fileInput2 = $("inputFile2");
    const file2 = fileInput2 && fileInput2.files && fileInput2.files[0] ? fileInput2.files[0] : null;
    const colorMode = getEffectiveColorMode();
    const isDual = colorMode !== "single";
    const isTwoPart = colorMode === "two_part";

    if (!makerName || !contact || !partName) {
      return { ok: false, error: t("errRequired") };
    }
    if (!formMaterial) {
      return { ok: false, error: t("errMaterial") };
    }
    if (isDual) {
      if (!formSecondaryMaterial || formSecondaryMaterial.toLowerCase() === formMaterial.toLowerCase()) {
        return { ok: false, error: t("errMaterial2") };
      }
    }
    if (formDelivery === "upload") {
      if (!files.length) {
        return { ok: false, error: t("errFileRequired") };
      }
      if (!isTwoPart && files.length > MAX_MULTI_FILES) {
        return { ok: false, error: t("errMaxFiles") };
      }
      let combinedBytes = 0;
      for (let i = 0; i < files.length; i++) {
        const lower = files[i].name.toLowerCase();
        if (!ALLOWED_EXTS.some((ext) => lower.endsWith(ext))) {
          return { ok: false, error: t("errFileExt") };
        }
        if (!files[i].size) return { ok: false, error: t("errFileRequired") };
        combinedBytes += files[i].size;
      }
      if (combinedBytes > MAX_FILE_BYTES) {
        return { ok: false, error: files.length > 1 ? t("errTotalFileSize") : t("errFileSize") };
      }
      if (isTwoPart) {
        if (!file2) {
          return { ok: false, error: t("errFile2Required") };
        }
        const lower2 = file2.name.toLowerCase();
        if (!ALLOWED_EXTS.some((ext) => lower2.endsWith(ext))) {
          return { ok: false, error: t("errFile2Ext") };
        }
        if (!file2.size) return { ok: false, error: t("errFile2Required") };
        if (combinedBytes + file2.size > MAX_FILE_BYTES) {
          return { ok: false, error: t("errTotalFileSize") };
        }
      }
    }
    if (reqCode && !stationCode) {
      return { ok: false, error: t("errStationCode") };
    }
    if (formTrack === "sla" && !resinOk) {
      return { ok: false, error: t("errResinRules") };
    }
      const totalCopies = getTotalSelectedCopies();
      if (totalCopies > MAX_TOTAL_COPIES) {
        return { ok: false, error: t("errMaxCopies", { max: MAX_TOTAL_COPIES }) };
      }
      return {
      ok: true,
      fields: {
        makerName,
        contact,
        partName,
        notes,
        stationCode,
        resinOk,
        file,
        files,
        fileCopies: selectedStlFiles.map((it) => Math.max(1, Math.min(MAX_TOTAL_COPIES, Number(it.copies) || 1))),
        totalCopies,
        file2: isTwoPart ? file2 : null,
        colorMode
      }
    };
  }

  function computeSwapBounds(h) {
    const safeH = Math.max(0.4, Number(h) || 0);
    const snap = (v) => Math.round(v * 5) / 5;
    let minZ = safeH >= 1.2 ? 0.6 : Math.max(0.2, snap(safeH * 0.25));
    let maxZ = safeH >= 1.2 ? Math.max(0.8, snap(safeH - 0.4)) : Math.max(minZ, snap(safeH - 0.2));
    if (maxZ < minZ) maxZ = minZ;
    let defaultZ = snap(safeH * 0.65);
    defaultZ = Math.max(minZ, Math.min(maxZ, defaultZ));
    return {
      minZ: Math.round(minZ * 10) / 10,
      maxZ: Math.round(maxZ * 10) / 10,
      defaultZ: Math.round(defaultZ * 10) / 10
    };
  }

  function updateSwapReadout(zMm, meshHeight) {
    const zFixed = (Math.round(zMm * 10) / 10).toFixed(1);
    const hFixed = formatDimVal(meshHeight);
    const layerNum = Math.max(1, Math.round(zMm / 0.2));

    if ($("confirmSwapValue")) {
      $("confirmSwapValue").textContent = zFixed + " mm";
    }
    if ($("confirmSwapLayer")) {
      $("confirmSwapLayer").textContent = t("swapLayerLabel", { n: layerNum });
    }
    if ($("confirmSwapBreakdown")) {
      const sw1 = lookupMaterialSwatch(formMaterial);
      const sw2 = lookupMaterialSwatch(formSecondaryMaterial);
      const dot1 = sw1 ? '<span class="material-swatch material-swatch--sm" aria-hidden="true" style="background:' + sw1 + '"></span>' : "";
      const dot2 = sw2 ? '<span class="material-swatch material-swatch--sm" aria-hidden="true" style="background:' + sw2 + '"></span>' : "";
      const txt = t("swapBottomTop", {
        c1: formMaterial,
        c2: formSecondaryMaterial,
        z: zFixed,
        h: hFixed
      });
      $("confirmSwapBreakdown").innerHTML =
        '<span class="swap-swatches" aria-hidden="true">' + dot1 + '<span class="swap-arrow">→</span>' + dot2 + "</span>" +
        "<span>" + escapeHtml(txt) + "</span>";
    }
    if ($("confirmDualBadge")) {
      $("confirmDualBadge").textContent = t("confirmDualBadgeSwap", { z: zFixed });
    }
  }

  function renderConfirmDualControls(fields) {
    const mode = fields.colorMode || getEffectiveColorMode();
    const swapWrap = $("confirmSwapControl");
    const legendWrap = $("confirmDualLegend");
    const swapMaxH = getActiveSwapMeshHeight();

    if (swapWrap) {
      if (mode === "layer_swap" && swapMaxH > 0.2) {
        const bounds = computeSwapBounds(swapMaxH);
        if (!Number.isFinite(formSwapZ) || formSwapZ < bounds.minZ || formSwapZ > bounds.maxZ) {
          formSwapZ = bounds.defaultZ;
        }
        const slider = $("confirmSwapSlider");
        if (slider) {
          slider.min = String(bounds.minZ);
          slider.max = String(bounds.maxZ);
          slider.step = "0.2";
          slider.value = String(formSwapZ);
        }
        updateSwapReadout(formSwapZ, swapMaxH);
        swapWrap.hidden = false;
      } else {
        swapWrap.hidden = true;
      }
    }

    if (legendWrap) {
      if (mode === "two_part") {
        const sw1 = lookupMaterialSwatch(formMaterial);
        const sw2 = lookupMaterialSwatch(formSecondaryMaterial);
        const dot1 = sw1 ? '<span class="material-swatch" aria-hidden="true" style="background:' + sw1 + '"></span>' : "";
        const dot2 = sw2 ? '<span class="material-swatch" aria-hidden="true" style="background:' + sw2 + '"></span>' : "";
        const name1 = fields.file ? fields.file.name : "Part 1";
        const name2 = fields.file2 ? fields.file2.name : "Part 2";
        legendWrap.innerHTML =
          '<span class="dual-legend-item">' + dot1 + "<strong>" + escapeHtml(formMaterial) + "</strong> " + escapeHtml(t("dualLegendBase") + ": " + name1) + "</span>" +
          '<span class="dual-legend-item">' + dot2 + "<strong>" + escapeHtml(formSecondaryMaterial) + "</strong> " + escapeHtml(t("dualLegendAccent") + ": " + name2) + "</span>";
        legendWrap.hidden = false;
      } else {
        legendWrap.hidden = true;
        legendWrap.innerHTML = "";
      }
    }
  }

  function renderConfirmSummary(fields, hasParsedMesh, estimate) {
    const card = $("confirmSummaryCard");
    if (!card) return;
    const isSla = formTrack === "sla";
    const mode = fields.colorMode || getEffectiveColorMode();
    const isDual = !isSla && mode !== "single";
    const isMulti = mode !== "two_part" && Array.isArray(fields.files) && fields.files.length > 1;
    const trackLabel = isSla ? t("confirmTrackSla") : t("confirmTrackFdm");
    const bedShort = isSla ? "200×125" : "256×256";
    const bedFull = isSla ? "200×125×210" : "256×256×256";
    const capHours = (state && state.settings && state.settings.daytime_cap_hours) || 3;

    let materialChipsHtml = "";
    let routeTargetMaterial = formMaterial;
    if (isDual) {
      const sw1 = lookupMaterialSwatch(formMaterial);
      const sw2 = lookupMaterialSwatch(formSecondaryMaterial);
      const s1Html = sw1 ? '<span class="material-swatch" aria-hidden="true" style="background:' + sw1 + '"></span>' : "";
      const s2Html = sw2 ? '<span class="material-swatch" aria-hidden="true" style="background:' + sw2 + '"></span>' : "";
      const dualBadgeText = mode === "layer_swap"
        ? t("confirmDualBadgeSwap", { z: (Math.round((formSwapZ || 0) * 10) / 10).toFixed(1) })
        : t("confirmDualBadgeTwoPart");
      materialChipsHtml =
        '<div class="confirm-mat-dual-row">' +
        '<span class="material-chip confirm-mat-chip">' + s1Html + escapeHtml(formMaterial) + "</span>" +
        '<span class="confirm-mat-plus" aria-hidden="true">+</span>' +
        '<span class="material-chip confirm-mat-chip">' + s2Html + escapeHtml(formSecondaryMaterial) + "</span>" +
        '<span id="confirmDualBadge" class="confirm-dual-badge tabular">' + escapeHtml(dualBadgeText) + "</span>" +
        "</div>";
      routeTargetMaterial = formMaterial + " + " + formSecondaryMaterial;
    } else {
      const swatchBg = lookupMaterialSwatch(formMaterial);
      const displayMaterial = formMaterial === "Any" ? t("anyLoadedMaterial") : formMaterial;
      const swatchHtml = swatchBg
        ? '<span class="material-swatch" aria-hidden="true" style="background:' + swatchBg + '"></span>'
        : "";
      materialChipsHtml = '<span class="material-chip confirm-mat-chip">' + swatchHtml + escapeHtml(displayMaterial) + "</span>";
    }

    const matched = getMatchingPrinters(formTrack, routeTargetMaterial);
    let routeHtml = "";
    if (matched.length) {
      const freeCount = matched.filter((p) => p.status === "free").length;
      const names = matched.map((p) => p.name).join(", ");
      const routeMsg = isDual
        ? (freeCount > 0
            ? t("routeHintDualFree", { printers: names, colors: routeTargetMaterial, free: freeCount })
            : t("routeHintDualBusy", { printers: names, colors: routeTargetMaterial }))
        : (freeCount > 0
            ? t("routeHintFree", { printers: names, free: freeCount })
            : t("routeHintBusy", { printers: names }));
      routeHtml = '<span class="confirm-route-text">' + escapeHtml(routeMsg) + "</span>";
    }

    let metricsHtml = "";
    let estimateHtml = "";

    if (hasParsedMesh && estimate) {
      const dimStr =
        formatDimVal(estimate.dims[0]) + " × " +
        formatDimVal(estimate.dims[1]) + " × " +
        formatDimVal(estimate.dims[2]) + " mm";

      const pills = [];
      if (!estimate.fitsBuildVolume) {
        const exceedTxt = isMulti ? t("confirmMultiBedExceeds") : t("confirmBedExceeds", { bed: bedFull });
        pills.push('<span class="confirm-pill confirm-pill--danger">' + escapeHtml(exceedTxt) + "</span>");
      } else if (estimate.tooSmall) {
        pills.push('<span class="confirm-pill confirm-pill--warn">' + escapeHtml(t("confirmTooSmall")) + "</span>");
      } else {
        pills.push('<span class="confirm-pill confirm-pill--ok">' + escapeHtml(t("confirmBedFits", { bed: bedShort })) + "</span>");
      }

      if (estimate.needsSupports) {
        pills.push('<span class="confirm-pill confirm-pill--warn">' + escapeHtml(t("confirmSupportsNeeded", { pct: estimate.overhangPct })) + "</span>");
      }
      if (estimate.autoOvernight) {
        pills.push('<span class="confirm-pill confirm-pill--overnight">' + escapeHtml(t("confirmOvernightNote", { hours: capHours })) + "</span>");
      }

      metricsHtml =
        '<div class="confirm-row">' +
        '<span class="confirm-k">' + escapeHtml(t("confirmLabelDimensions")) + "</span>" +
        '<div class="confirm-v">' +
        '<strong class="tabular">' + escapeHtml(dimStr) + "</strong>" +
        '<div class="confirm-pills">' + pills.join("") + "</div>" +
        "</div>" +
        "</div>";

      const durText = "~" + formatEstDuration(estimate.estMinutes);
      const massText = isSla
        ? "~" + formatDimVal(estimate.volumeMl) + " mL"
        : "~" + formatDimVal(estimate.weightG) + "g";
      const expectText = isSla ? t("confirmExpectSla") : t("confirmExpectFdm");
      estimateHtml =
        '<div class="confirm-row confirm-row--estimate">' +
        '<span class="confirm-k">' + escapeHtml(t("confirmLabelEstimate")) + "</span>" +
        '<div class="confirm-v">' +
        '<div class="confirm-est-headline tabular">' +
        '<span class="confirm-est-duration">' + escapeHtml(durText) + "</span>" +
        '<span class="confirm-est-mass">' + escapeHtml(massText) + "</span>" +
        "</div>" +
        '<div class="confirm-est-expect">' + escapeHtml(expectText) + "</div>" +
        "</div>" +
        "</div>";
    } else {
      metricsHtml =
        '<div class="confirm-parse-warn">' + escapeHtml(t("confirmPreviewUnavailable")) + "</div>";
      estimateHtml =
        '<div class="confirm-row confirm-row--estimate">' +
        '<span class="confirm-k">' + escapeHtml(t("confirmLabelEstimate")) + "</span>" +
        '<div class="confirm-v confirm-est-text">' + escapeHtml(t("confirmEstimateFallback")) + "</div>" +
        "</div>";
    }

    let partsRowHtml = "";
    const totalCopies = Number(fields.totalCopies) || getTotalSelectedCopies() || 1;
    const showPartsRow = isMulti || (mode !== "two_part" && totalCopies > 1);
    if (showPartsRow) {
      const capMin = capHours * 60;
      const viewer = window.MuszStlViewer;
      const chips = selectedStlFiles
        .map((item) => {
          const cp = Math.max(1, Number(item.copies) || 1);
          let extra = formatBytes(item.file ? item.file.size : 0);
          if (item.mesh && viewer && typeof viewer.estimatePrint === "function") {
            const pe = viewer.estimatePrint(item.mesh, formTrack, capMin, { colorMode: "single" });
            if (pe) {
              extra = formatDimVal(pe.dims[0]) + "×" + formatDimVal(pe.dims[1]) + "×" + formatDimVal(pe.dims[2]) + " · ~" + formatEstDuration(pe.estMinutes);
            }
          }
          const qtyTag = cp > 1 ? '<span class="stl-file-chip-qty tabular">×' + cp + "</span>" : "";
          return (
            '<span class="stl-file-chip">' +
            qtyTag +
            '<strong class="stl-file-chip-name">' + escapeHtml(item.file ? item.file.name : "") + "</strong>" +
            '<span class="stl-file-chip-meta tabular">' + escapeHtml(extra) + "</span>" +
            "</span>"
          );
        })
        .join("");
      partsRowHtml =
        '<div class="confirm-row">' +
        '<span class="confirm-k">' + escapeHtml(t("confirmLabelParts", { n: totalCopies })) + "</span>" +
        '<div class="confirm-v"><div class="stl-file-chips">' + chips + "</div></div>" +
        "</div>";
    }

    const fileDisplay = fields.file2
      ? (fields.file ? fields.file.name + " + " + fields.file2.name : fields.file2.name)
      : (showPartsRow ? "" : (fields.file ? fields.file.name : ""));
    const makerBits = [fields.makerName, fields.contact, fields.notes].filter(Boolean).join(" · ");
    let plateBadgeHtml = "";
    if (isMulti) {
      plateBadgeHtml = '<span class="part-count-pill tabular">' + escapeHtml(t("confirmPartsOnPlateBadge", { n: totalCopies })) + "</span>";
    } else if (totalCopies > 1) {
      plateBadgeHtml = '<span class="part-count-pill tabular">' + escapeHtml(t("confirmCopiesBadge", { n: totalCopies })) + "</span>";
    }

    card.innerHTML =
      '<div class="confirm-head">' +
      '<div class="confirm-title-wrap">' +
      '<div class="confirm-part-name">' + escapeHtml(fields.partName) + "</div>" +
      (fileDisplay ? '<div class="confirm-file-name">' + escapeHtml(fileDisplay) + "</div>" : "") +
      "</div>" +
      '<div class="confirm-head-badges">' +
      plateBadgeHtml +
      '<span class="confirm-track-badge' + (isSla ? " confirm-track-badge--sla" : "") + '">' + escapeHtml(trackLabel) + "</span>" +
      "</div>" +
      "</div>" +
      '<div class="confirm-rows">' +
      estimateHtml +
      '<div class="confirm-row">' +
      '<span class="confirm-k">' + escapeHtml(isSla ? t("confirmLabelResin") : t("confirmLabelMaterial")) + "</span>" +
      '<div class="confirm-v">' +
      materialChipsHtml +
      routeHtml +
      "</div>" +
      "</div>" +
      metricsHtml +
      partsRowHtml +
      '<div class="confirm-row confirm-row--maker">' +
      '<span class="confirm-k">' + escapeHtml(t("confirmLabelMaker")) + "</span>" +
      '<div class="confirm-v confirm-maker-text">' + escapeHtml(makerBits) + "</div>" +
      "</div>" +
      "</div>";
  }

  function updateConfirmStepLanguage() {
    if (submitStep !== "confirm") return;
    const validation = validateSubmitFields();
    if (!validation.ok) return;
    const estimate = computeCurrentEstimate();
    const hasMesh = selectedStlFiles.some((it) => Boolean(it.mesh));
    renderConfirmDualControls(validation.fields);
    renderConfirmSummary(validation.fields, hasMesh, estimate);
    const bedTag = $("confirmBedTag");
    if (bedTag) {
      bedTag.textContent = t("confirmBedLabel", { bed: formTrack === "sla" ? "200×125" : "256×256" });
    }
    const zoomBtn = $("confirmZoomBtn");
    if (zoomBtn) {
      const multiParts = selectedStlFiles.length > 1 && getEffectiveColorMode() !== "two_part";
      zoomBtn.textContent = confirmZoomToPart ? t("btnFullBed") : t(multiParts ? "btnZoomParts" : "btnZoomPart");
    }
  }

  async function handlePreviewStep(ev) {
    ev.preventDefault();
    if (!state || !state.settings || state.settings.intake_open === false) {
      closeSubmitModal();
      showToast(t("intakePausedToast"), true);
      return;
    }
    const modal = activePublicModal;
    const errBox = $("submitError");
    errBox.hidden = true;
    if ($("confirmError")) $("confirmError").hidden = true;

    const validation = validateSubmitFields();
    if (!validation.ok) {
      errBox.textContent = validation.error;
      errBox.hidden = false;
      return;
    }

    const { fields } = validation;
    const mode = fields.colorMode || "single";
    const btn = $("submitFormBtn");
    btn.disabled = true;
    btn.textContent = t("preparingPreview");

    try {
      const viewer = await ensureStlViewerLoaded();
      for (let i = 0; i < selectedStlFiles.length; i++) {
        const entry = selectedStlFiles[i];
        if (!entry.buffer && entry.file) {
          entry.buffer = await entry.file.arrayBuffer();
        }
        if (!entry.mesh && entry.buffer && typeof viewer.parseBuffer === "function") {
          entry.mesh = viewer.parseBuffer(entry.buffer) || null;
        }
        entry.parsed = true;
      }
      syncPrimaryStlCache();

      if (mode === "two_part" && fields.file2) {
        if (cachedStlFile2 !== fields.file2 || !cachedStlBuffer2) {
          cachedStlBuffer2 = await fields.file2.arrayBuffer();
          cachedStlFile2 = fields.file2;
          cachedStlMesh2 = null;
        }
        if (!cachedStlMesh2 && cachedStlBuffer2) {
          cachedStlMesh2 = viewer.parseBuffer(cachedStlBuffer2);
        }
      }

      const expandedMeshes = getExpandedSelectedMeshes();
      const totalCopies = Number(fields.totalCopies) || getTotalSelectedCopies() || 1;
      const isMulti = mode !== "two_part" && expandedMeshes.length > 1;
      const estimate = computeCurrentEstimate();
      if (estimate) {
        formTimeBucket = estimate.timeBucket;
      }

      // Initialize default swap Z before rendering controls & summary
      const swapMaxH = getActiveSwapMeshHeight();
      if (mode === "layer_swap" && swapMaxH > 0.2) {
        const bounds = computeSwapBounds(swapMaxH);
        if (!Number.isFinite(formSwapZ) || formSwapZ < bounds.minZ || formSwapZ > bounds.maxZ) {
          formSwapZ = bounds.defaultZ;
        }
      }

      // Reveal Step 2 BEFORE mounting canvas so getBoundingClientRect() has live dimensions
      if (activePublicModal !== modal) return;
      setSubmitStep("confirm");
      confirmZoomToPart = false;

      const bedShort = formTrack === "sla" ? "200×125" : "256×256";
      const bedTag = $("confirmBedTag");
      if (bedTag) bedTag.textContent = t("confirmBedLabel", { bed: bedShort });
      const zoomBtn = $("confirmZoomBtn");
      if (zoomBtn) zoomBtn.textContent = t((isMulti || totalCopies > 1) ? "btnZoomParts" : "btnZoomPart");

      renderConfirmDualControls(fields);
      renderConfirmSummary(fields, expandedMeshes.length > 0, estimate);

      const renderColor = resolveMaterialRenderColor(formTrack, formMaterial);
      const renderColor2 = mode !== "single" ? resolveMaterialRenderColor(formTrack, formSecondaryMaterial) : { hex: null, translucent: false };
      const bedSize = formTrack === "sla" ? [200, 125, 210] : [256, 256, 256];
      const commonOpts = {
        partColor: renderColor.hex,
        partColor2: renderColor2.hex,
        colorSwapZ: mode === "layer_swap" && Number.isFinite(formSwapZ) ? formSwapZ : null,
        translucent: renderColor.translucent,
        translucent2: renderColor2.translucent,
        bedSize: bedSize,
        copies: totalCopies,
        fitsBed: estimate ? estimate.fitsBuildVolume : true,
        zoomToPart: false,
        unavailableText: t("confirmPreviewUnavailable"),
        onZoomChange(isZoomed) {
          confirmZoomToPart = Boolean(isZoomed);
          if ($("confirmZoomBtn")) {
            $("confirmZoomBtn").textContent = confirmZoomToPart
              ? t("btnFullBed")
              : t((isMulti || totalCopies > 1) ? "btnZoomParts" : "btnZoomPart");
          }
        }
      };

      destroyConfirmViewer();
      if (mode === "two_part" && cachedStlMesh && cachedStlMesh2 && typeof viewer.mountDualBuffer === "function") {
        confirmViewerHandle = viewer.mountDualBuffer($("confirmStlViewer"), cachedStlMesh, cachedStlMesh2, commonOpts);
      } else if (isMulti && typeof viewer.mountMultiBuffer === "function") {
        confirmViewerHandle = viewer.mountMultiBuffer($("confirmStlViewer"), expandedMeshes, commonOpts);
      } else {
        confirmViewerHandle = viewer.mountBuffer($("confirmStlViewer"), cachedStlMesh, commonOpts);
      }
    } catch (_err) {
      setSubmitStep("form");
      errBox.textContent = t("errStlViewerLoad");
      errBox.hidden = false;
    } finally {
      btn.disabled = false;
      btn.textContent = t("previewAndConfirm");
    }
  }

  function handleBackToForm() {
    if (confirmSubmitting) return;
    destroyConfirmViewer();
    if ($("confirmError")) $("confirmError").hidden = true;
    setSubmitStep("form");
  }

  class UploadError extends Error {
    constructor(message, status = 0) {
      super(message);
      this.status = status;
    }
  }

  function uploadDelay(duration) {
    return new Promise((resolve) => window.setTimeout(resolve, duration));
  }

  async function postUpload(path, options, attempts = 3) {
    let lastError;
    for (let attempt = 0; attempt < attempts; attempt++) {
      const controller = new AbortController();
      const timeout = window.setTimeout(() => controller.abort(), 25000);
      try {
        const res = await fetch(BASE + path, {
          ...options, method: "POST", signal: controller.signal
        });
        if (res.redirected || res.status === 401) {
          throw new UploadError(t("errUploadLogin"), 401);
        }
        const data = await res.json().catch(() => null);
        if (res.ok && data && typeof data === "object") return data;
        if (res.status !== 408 && res.status >= 400 && res.status < 500 &&
            !(path.endsWith("/upload-part") && res.status === 400)) {
          throw new UploadError(data?.error || t("errUploadRetry"), res.status);
        }
        lastError = new UploadError(t("errUploadRetry"), res.status);
      } catch (error) {
        if (error instanceof UploadError && error.status >= 400 && error.status < 500) throw error;
        lastError = new UploadError(t("errUploadRetry"));
      } finally {
        window.clearTimeout(timeout);
      }
      if (attempt + 1 < attempts) await uploadDelay(400 * (attempt + 1));
    }
    throw lastError;
  }

  async function sendPrintUpload(form, updateProgress) {
    const signature = JSON.stringify(Array.from(form.entries(), ([key, value]) => (
      [key, typeof value === "string" ? value : [value.name, value.size, value.lastModified]]
    )));
    if (pendingJobUpload?.signature !== signature) {
      const body = new Response(form);
      const token = Array.from(crypto.getRandomValues(new Uint8Array(16)),
        (byte) => byte.toString(16).padStart(2, "0")).join("");
      pendingJobUpload = {
        signature, token, contentType: body.headers.get("Content-Type"), blob: await body.blob(), received: 0
      };
    }
    const upload = pendingJobUpload;
    try {
      updateProgress(t("uploadProgress", { percent: Math.floor(100 * upload.received / upload.blob.size) }));
      while (upload.received < upload.blob.size) {
        const part = new FormData();
        part.append("token", upload.token);
        part.append("offset", String(upload.received));
        part.append("total", String(upload.blob.size));
        const end = Math.min(upload.blob.size, upload.received + UPLOAD_CHUNK_BYTES);
        part.append("part", upload.blob.slice(upload.received, end), "part");
        const result = await postUpload("/api/jobs/upload-part", { body: part });
        if (!Number.isInteger(result.received) || result.received < end || result.received > upload.blob.size) {
          throw new UploadError(t("errUploadRetry"));
        }
        upload.received = result.received;
        updateProgress(t("uploadProgress", { percent: Math.floor(100 * upload.received / upload.blob.size) }));
      }
      updateProgress(t("uploadFinishing"));
      const options = {
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ token: upload.token, content_type: upload.contentType })
      };
      for (let check = 0; check < 20; check++) {
        const result = await postUpload("/api/jobs/finish-upload", options);
        if (!result.pending) return result;
        await uploadDelay(1200);
      }
      throw new UploadError(t("errUploadRetry"));
    } catch (error) {
      if (error.status === 409 || error.status === 410) pendingJobUpload = null;
      throw error;
    }
  }

  async function handleConfirmSubmit() {
    if (confirmSubmitting) return;
    if (!state || !state.settings || state.settings.intake_open === false) {
      closeSubmitModal();
      showToast(t("intakePausedToast"), true);
      return;
    }
    const submittedModal = activePublicModal;
    const errBox = $("confirmError");
    const progress = $("confirmUploadStatus");
    if (errBox) errBox.hidden = true;
    if (progress) progress.hidden = true;

    const validation = validateSubmitFields();
    if (!validation.ok) {
      if (errBox) {
        errBox.textContent = validation.error;
        errBox.hidden = false;
      }
      return;
    }

    const { makerName, contact, partName, notes, stationCode, resinOk, file, files, fileCopies, file2, colorMode } = validation.fields;
    const isDual = formTrack === "fdm" && colorMode !== "single";
    const preferredPrinterId = "";
    const primaryCopies = Array.isArray(fileCopies) && fileCopies.length ? fileCopies[0] : 1;
    const confirmBtn = $("confirmSubmitBtn");
    const backBtn = $("confirmBackBtn");
    confirmSubmitting = true;
    if (confirmBtn) {
      confirmBtn.disabled = true;
      confirmBtn.textContent = t("submitting");
    }
    if (backBtn) backBtn.disabled = true;

    try {
      let data;
      if (formDelivery === "upload" && file) {
        const fd = new FormData();
        fd.append("track", formTrack);
        fd.append("maker_name", makerName);
        fd.append("contact", contact);
        fd.append("part_name", partName);
        fd.append("color_mode", formTrack === "sla" ? "single" : colorMode);
        fd.append("material", formMaterial);
        if (isDual && formSecondaryMaterial) {
          fd.append("secondary_material", formSecondaryMaterial);
        }
        if (colorMode === "layer_swap" && Number.isFinite(formSwapZ)) {
          fd.append("color_swap_z_mm", String(Math.round(formSwapZ * 10) / 10));
        }
        fd.append("time_bucket", formTimeBucket);
        fd.append("delivery_mode", "upload");
        if (preferredPrinterId) fd.append("preferred_printer_id", preferredPrinterId);
        if (notes) fd.append("notes", notes);
        if (stationCode) fd.append("station_code", stationCode);
        fd.append("resin_rules_ok", formTrack === "sla" ? "true" : "false");
        fd.append("copies", String(primaryCopies));
        if (colorMode !== "two_part" && Array.isArray(fileCopies) && fileCopies.length) {
          fd.append("file_copies", JSON.stringify(fileCopies));
        }
        fd.append("file", file, file.name);
        if (colorMode === "two_part" && file2) {
          fd.append("file2", file2, file2.name);
        } else if (Array.isArray(files) && files.length > 1) {
          for (let i = 1; i < files.length && i < MAX_MULTI_FILES; i++) {
            fd.append("extra_file_" + i, files[i], files[i].name);
          }
        }
        data = await sendPrintUpload(fd, (message) => {
          if (progress && activePublicModal === submittedModal) {
            progress.hidden = false;
            progress.textContent = message;
          }
        });
      } else {
        const payload = {
          track: formTrack,
          maker_name: makerName,
          contact: contact,
          part_name: partName,
          color_mode: "single",
          material: formMaterial,
          time_bucket: formTimeBucket,
          delivery_mode: "usb",
          preferred_printer_id: preferredPrinterId || null,
          notes: notes,
          station_code: stationCode,
          resin_rules_ok: formTrack === "sla" ? resinOk : false
        };
        data = await postUpload("/api/jobs", {
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload)
        }, 1);
      }
      if (!Number.isInteger(data?.job?.id) || !data.job.code) {
        throw new UploadError(t("errUploadRetry"));
      }
      pendingJobUpload = null;

      let shouldFastPoll = false;
      if (data.job) {
        const list = loadTickets().filter((x) => x.id !== data.job.id);
        list.unshift({
          id: data.job.id,
          code: data.job.code,
          part_name: data.job.part_name,
          track: data.job.track,
          cancel_token: data.cancel_token || ""
        });
        saveTickets(list);

        const pf = data.job.preflight || null;
        const jobEstMin = Number((pf && pf.est_minutes) || data.job.est_minutes || 0);
        const alreadySliced = Boolean(pf && pf.sliced);
        if (data.job.track === "fdm" && data.job.delivery_mode === "upload" && !alreadySliced) {
          shouldFastPoll = true;
          if (jobEstMin > 0) {
            showToast(t("toastSubmittedSlicing", { code: data.job.code, time: formatEstDuration(jobEstMin) }));
          } else {
            showToast(t("toastSubmitted", { code: data.job.code }));
          }
        } else if (jobEstMin > 0) {
          showToast(t("toastSubmittedWithTime", { code: data.job.code, time: formatEstDuration(jobEstMin) }));
        } else {
          showToast(t("toastSubmitted", { code: data.job.code }));
        }
      }

      if (publicModalInstances.get("submitModal") === submittedModal) {
        $("submitForm").reset();
        formColorMode = "single";
        formDualMethod = "layer_swap";
        lastAutoPartName = "";
        resetSelectedStlFiles();
        clearStlCache2();
        if ($("stlMeta")) {
          $("stlMeta").hidden = true;
          $("stlMeta").textContent = "";
        }
        if ($("stlMeta2")) {
          $("stlMeta2").hidden = true;
          $("stlMeta2").textContent = "";
        }
        closeSubmitModal();
      }
      await fetchState(true);
      if (shouldFastPoll || hasUnslicedTrackedFdmTicket()) {
        startFastSlicingPoll();
      }
    } catch (error) {
      if (errBox && activePublicModal === submittedModal) {
        errBox.textContent = error instanceof UploadError ? error.message : t("errUploadRetry");
        errBox.hidden = false;
      }
    } finally {
      if (progress) progress.hidden = true;
      confirmSubmitting = false;
      if (confirmBtn) {
        confirmBtn.disabled = false;
        confirmBtn.textContent = t("btnConfirmJoin");
      }
      if (backBtn) backBtn.disabled = false;
    }
  }

  async function handleCancelTicket(jobId) {
    const list = loadTickets();
    const tk = list.find((x) => String(x.id) === String(jobId));
    if (!tk || !tk.cancel_token) return;
    if (!window.confirm(t("confirmCancel", { code: tk.code || "#" + tk.id }))) return;

    try {
      const res = await fetch(BASE + "/api/jobs/" + encodeURIComponent(tk.id) + "/cancel", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ cancel_token: tk.cancel_token })
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        showToast(data.error || ("HTTP " + res.status), true);
        return;
      }
      saveTickets(list.filter((x) => String(x.id) !== String(jobId)));
      showToast(t("toastCancelled", { code: tk.code || "#" + tk.id }));
      await fetchState(true);
    } catch (_) {
      showToast(t("errNetwork"), true);
    }
  }

  /* ---------- Issue Modal Logic ---------- */

  function openIssueModal(printerId, opener) {
    const printers = (state && state.printers) || [];
    const sel = $("issuePrinter");
    sel.innerHTML = printers
      .map((p) => '<option value="' + escapeHtml(p.id) + '">' + escapeHtml(p.name + " (" + (p.model || "") + ")") + "</option>")
      .join("");
    if (printerId && printers.some((p) => p.id === printerId)) {
      sel.value = printerId;
    }

    const presets = [t("issuePreset1"), t("issuePreset2"), t("issuePreset3"), t("issuePreset4")];
    $("issueChips").innerHTML = presets
      .map((label) => '<button type="button" class="chip" data-issue-preset="' + escapeHtml(label) + '">' + escapeHtml(label) + "</button>")
      .join("");

    const reqCode = !state || !state.settings || state.settings.require_station_code !== false;
    $("issueCodeField").hidden = !reqCode;
    $("issueError").hidden = true;
    $("issueReason").value = "";
    showPublicModal("issueModal", opener);
  }

  async function handleSubmitIssue(ev) {
    ev.preventDefault();
    const submittedModal = activePublicModal;
    const errBox = $("issueError");
    errBox.hidden = true;

    const printerId = $("issuePrinter").value;
    const reporter = $("issueReporter").value.trim();
    const reason = $("issueReason").value.trim();
    const stationCode = $("issueStationCode").value.trim();
    const reqCode = !state || !state.settings || state.settings.require_station_code !== false;

    if (!printerId || !reporter || !reason) {
      errBox.textContent = t("errIssueFields");
      errBox.hidden = false;
      return;
    }
    if (reqCode && !stationCode) {
      errBox.textContent = t("errStationCode");
      errBox.hidden = false;
      return;
    }

    const activeJobs = (state && state.jobs && state.jobs.active) || [];
    const printer = ((state && state.printers) || []).find((p) => p.id === printerId);
    const activeJob = printer && printer.active_job_id ? activeJobs.find((j) => j.id === printer.active_job_id) : null;

    const btn = $("issueSubmitBtn");
    btn.disabled = true;
    btn.textContent = t("sending");
    try {
      const res = await fetch(BASE + "/api/issues", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          printer_id: printerId,
          job_code: activeJob ? activeJob.code : "",
          reporter: reporter,
          reason: reason,
          station_code: stationCode
        })
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        if (activePublicModal === submittedModal) {
          errBox.textContent = data.error || ("HTTP " + res.status);
          errBox.hidden = false;
        }
        return;
      }
      if (publicModalInstances.get("issueModal") === submittedModal) {
        $("issueForm").reset();
        hidePublicModal("issueModal");
      }
      showToast(t("toastIssueSent"));
      await fetchState(true);
    } catch (_) {
      if (activePublicModal === submittedModal) {
        errBox.textContent = t("errNetwork");
        errBox.hidden = false;
      }
    } finally {
      btn.disabled = false;
      btn.textContent = t("sendIssue");
    }
  }

  /* ---------- Event Wiring ---------- */

  function bindEvents() {
    document.querySelectorAll(".lang-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        lang = btn.getAttribute("data-lang") === "zh" ? "zh" : "en";
        localStorage.setItem(STORAGE_LANG, lang);
        renderAll();
        if (!$("submitModal").hidden) {
          populateSubmitControls();
          updateConfirmStepLanguage();
        }
      });
    });

    $("openSubmitBtn").addEventListener("click", (ev) => openSubmitModal("", ev.currentTarget));
    $("deepLinkSubmitBtn").addEventListener("click", (ev) => openSubmitModal(deepLinkMachineId, ev.currentTarget));
    if ($("refreshBtn")) {
      $("refreshBtn").addEventListener("click", () => fetchState(false));
    }

    $("trackSeg").addEventListener("click", (ev) => {
      const btn = ev.target.closest("[data-track]");
      if (!btn) return;
      formTrack = btn.getAttribute("data-track") === "sla" ? "sla" : "fdm";
      populateSubmitControls();
    });

    if ($("colorModeSeg")) {
      $("colorModeSeg").addEventListener("click", (ev) => {
        const btn = ev.target.closest("[data-color-tier]");
        if (!btn) return;
        const prevMode = getEffectiveColorMode();
        const tier = btn.getAttribute("data-color-tier");
        formColorMode = tier === "dual" ? formDualMethod : "single";
        const nextMode = getEffectiveColorMode();
        if (nextMode === "two_part" && prevMode !== "two_part") {
          lastAutoPartName = "";
          resetSelectedStlFiles();
          clearStlCache2();
          if ($("inputFile2")) $("inputFile2").value = "";
        }
        populateSubmitControls();
      });
    }

    if ($("dualMethodSeg")) {
      $("dualMethodSeg").addEventListener("click", (ev) => {
        const btn = ev.target.closest("[data-dual-method]");
        if (!btn) return;
        const prevMode = getEffectiveColorMode();
        const method = btn.getAttribute("data-dual-method") === "two_part" ? "two_part" : "layer_swap";
        formDualMethod = method;
        formColorMode = method;
        if (method === "two_part" && prevMode !== "two_part") {
          lastAutoPartName = "";
          resetSelectedStlFiles();
          clearStlCache2();
          if ($("inputFile2")) $("inputFile2").value = "";
        }
        populateSubmitControls();
      });
    }

    $("materialChips").addEventListener("click", (ev) => {
      const btn = ev.target.closest("[data-material]");
      if (!btn) return;
      formMaterial = btn.getAttribute("data-material") || "";
      populateSubmitControls();
    });

    if ($("materialChips2")) {
      $("materialChips2").addEventListener("click", (ev) => {
        const btn = ev.target.closest("[data-material2]");
        if (!btn || btn.disabled) return;
        formSecondaryMaterial = btn.getAttribute("data-material2") || "";
        populateSubmitControls();
      });
    }

    if ($("inputFile")) {
      $("inputFile").addEventListener("change", (ev) => {
        addSelectedStlFiles(ev.target.files);
      });
    }

    if ($("stlFileList")) {
      $("stlFileList").addEventListener("click", (ev) => {
        const decBtn = ev.target.closest("[data-qty-dec]");
        if (decBtn) {
          const idx = Number(decBtn.getAttribute("data-qty-dec"));
          if (Number.isInteger(idx)) adjustStlCopies(idx, -1);
          return;
        }
        const incBtn = ev.target.closest("[data-qty-inc]");
        if (incBtn) {
          const idx = Number(incBtn.getAttribute("data-qty-inc"));
          if (Number.isInteger(idx)) adjustStlCopies(idx, 1);
          return;
        }
        const rmBtn = ev.target.closest("[data-remove-stl]");
        if (rmBtn) {
          const idx = Number(rmBtn.getAttribute("data-remove-stl"));
          if (Number.isInteger(idx)) removeSelectedStlFile(idx);
          return;
        }
        const addBtn = ev.target.closest("[data-add-more-stl]");
        if (addBtn && $("inputFile")) {
          $("inputFile").click();
        }
      });
    }

    if ($("inputFile2")) {
      $("inputFile2").addEventListener("change", (ev) => {
        const f = ev.target.files && ev.target.files[0] ? ev.target.files[0] : null;
        inspectStlFile2(f);
      });
    }

    if ($("confirmSwapSlider")) {
      $("confirmSwapSlider").addEventListener("input", (ev) => {
        const zVal = Math.round(parseFloat(ev.target.value) * 10) / 10;
        if (!Number.isFinite(zVal)) return;
        formSwapZ = zVal;
        if (confirmViewerHandle && typeof confirmViewerHandle.setSwapZ === "function") {
          confirmViewerHandle.setSwapZ(formSwapZ);
        }
        const swapMaxH = getActiveSwapMeshHeight();
        if (swapMaxH > 0) {
          updateSwapReadout(formSwapZ, swapMaxH);
        }
      });
    }

    $("issueChips").addEventListener("click", (ev) => {
      const btn = ev.target.closest("[data-issue-preset]");
      if (!btn) return;
      $("issueReason").value = btn.getAttribute("data-issue-preset") || "";
    });

    $("submitForm").addEventListener("submit", handlePreviewStep);
    if ($("confirmBackBtn")) {
      $("confirmBackBtn").addEventListener("click", handleBackToForm);
    }
    if ($("confirmSubmitBtn")) {
      $("confirmSubmitBtn").addEventListener("click", handleConfirmSubmit);
    }
    $("issueForm").addEventListener("submit", handleSubmitIssue);

    const previewDialog = $("partPreviewDialog");
    if (previewDialog) {
      previewDialog.addEventListener("close", () => {
        activePreviewSession++;
        activePartPreview = null;
        activePreviewJob = null;
        stopCameraPreviewTimer();
        previewDialog.classList.remove("part-preview-dialog--wide");
        unmountPartPreview3d();
      });
    }

    document.addEventListener("click", (ev) => {
      const modeBtn = ev.target.closest("[data-part-preview-mode]");
      if (modeBtn) {
        setPartPreviewMode(modeBtn.getAttribute("data-part-preview-mode") || "png");
        return;
      }
      const camBtn = ev.target.closest("[data-cam-preview]");
      if (camBtn) {
        openCameraPreview(camBtn.getAttribute("data-cam-preview") || "", camBtn);
        return;
      }
      const preview = ev.target.closest("[data-part-preview]");
      if (preview) {
        openPartPreview(preview);
        return;
      }
      if (ev.target === $("partPreviewDialog")) {
        ev.target.close();
        return;
      }
      const closeBtn = ev.target.closest("[data-close-modal]");
      if (closeBtn) {
        const modalId = closeBtn.getAttribute("data-close-modal");
        if (modalId === "submitModal") {
          closeSubmitModal();
        } else {
          hidePublicModal(modalId);
        }
        return;
      }

      if (ev.target.classList && ev.target.classList.contains("modal-backdrop")) {
        if (ev.target.id === "submitModal") {
          closeSubmitModal();
        } else {
          hidePublicModal(ev.target.id);
        }
        return;
      }

      const repBtn = ev.target.closest("[data-report-printer]");
      if (repBtn) {
        openIssueModal(repBtn.getAttribute("data-report-printer"), repBtn);
        return;
      }

      const subBtn = ev.target.closest("[data-submit-printer]");
      if (subBtn) {
        openSubmitModal(subBtn.getAttribute("data-submit-printer"), subBtn);
        return;
      }

      const backBtn = ev.target.closest("[data-back-overview]");
      if (backBtn) {
        navigateToMachine("");
        return;
      }

      const brandLink = ev.target.closest("a.brand-lockup");
      if (brandLink) {
        ev.preventDefault();
        navigateToMachine("");
        return;
      }

      const switchBtn = ev.target.closest("[data-switch-printer]");
      if (switchBtn) {
        navigateToMachine(switchBtn.getAttribute("data-switch-printer"));
        return;
      }

      const openPrinterEl = ev.target.closest("[data-open-printer]");
      if (openPrinterEl) {
        navigateToMachine(openPrinterEl.getAttribute("data-open-printer"));
        return;
      }

      const cancelBtn = ev.target.closest("[data-cancel-ticket]");
      if (cancelBtn) {
        handleCancelTicket(cancelBtn.getAttribute("data-cancel-ticket"));
        return;
      }

      const dismissBtn = ev.target.closest("[data-dismiss-ticket]");
      if (dismissBtn) {
        const id = dismissBtn.getAttribute("data-dismiss-ticket");
        saveTickets(loadTickets().filter((x) => String(x.id) !== String(id)));
        renderAll();
      }
    });

    document.addEventListener("keydown", (ev) => {
      if (!activePublicModal || $("partPreviewDialog").open || ev.defaultPrevented) return;
      const { id } = activePublicModal;
      if (ev.key === "Escape") {
        ev.preventDefault();
        if (id === "submitModal") closeSubmitModal();
        else hidePublicModal(id);
      } else if (ev.key === "Tab") {
        const modal = $(id);
        const focusable = Array.from(modal.querySelectorAll("a[href], button, input, select, textarea, [tabindex]"))
          .filter((element) => element.tabIndex >= 0 && !element.matches(":disabled") && element.getClientRects().length);
        const target = ev.shiftKey ? focusable[focusable.length - 1] : focusable[0];
        const edge = ev.shiftKey ? focusable[0] : focusable[focusable.length - 1];
        if (target && (document.activeElement === edge || !modal.contains(document.activeElement))) {
          ev.preventDefault();
          target.focus();
        }
      }
    });

    window.addEventListener("popstate", () => {
      deepLinkMachineId = new URLSearchParams(window.location.search).get("machine") || "";
      renderAll();
    });

    window.addEventListener("pageshow", (ev) => {
      if (ev.persisted) fetchState(true);
    });

    document.addEventListener("visibilitychange", () => {
      if (!document.hidden && $("submitModal").hidden && $("issueModal").hidden) {
        fetchState(true).then(syncOpenCameraPreview).catch(() => {});
      }
    });

    // Warm stl_viewer.js in the background once the user hovers a 3D button or after idle
    document.addEventListener("pointerenter", (ev) => {
      if (ev.target && ev.target.closest && ev.target.closest("[data-preview-job-id]")) {
        ensureStlViewerLoaded().catch(() => {});
      }
    }, true);
    if (typeof window.requestIdleCallback === "function") {
      window.requestIdleCallback(() => { ensureStlViewerLoaded().catch(() => {}); }, { timeout: 3000 });
    } else {
      window.setTimeout(() => { ensureStlViewerLoaded().catch(() => {}); }, 2000);
    }

    // Live client-side countdown tick every 15s (zero network polling spam)
    window.setInterval(refreshCountdownsOnly, 15000);
    // Visibility-aware state sync every 20s (tracks 15s live camera snapshots)
    window.setInterval(() => {
      if (!document.hidden && $("submitModal").hidden && $("issueModal").hidden && !$("partPreviewDialog").open) {
        fetchState(true);
      }
    }, 20000);
  }

  function initExplainer() {
    const el = $("firstVisitExplainer");
    const btn = $("dismissExplainerBtn");
    if (!el) return;
    let dismissed = false;
    try {
      dismissed = window.localStorage.getItem("musz_explainer_v1") === "1";
    } catch (_e) {}
    el.hidden = dismissed;
    if (btn) {
      btn.addEventListener("click", () => {
        el.hidden = true;
        try {
          window.localStorage.setItem("musz_explainer_v1", "1");
        } catch (_e) {}
      });
    }
  }

  applyStaticTranslations();
  initExplainer();
  bindEvents();
  if (!hydrateInitialState()) {
    fetchState(false);
  } else if (hasUnslicedTrackedFdmTicket()) {
    startFastSlicingPoll();
  }
})();
