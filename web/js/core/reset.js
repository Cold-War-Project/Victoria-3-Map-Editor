// Single source of truth for resetting all per-project state when switching mods or reloading.
// Prevents cross-mod cache, draft, tool, bitmap, and fix-list leaks (Mod A -> Mod B isolation).
import { S } from "./store.js";
import { $ } from "./dom.js";
import { waterSel } from "../features/water.js";
import { clearAllDrafts } from "./drafts.js";
import { emit } from "./bus.js";

export function closeProjectBitmaps() {
  try { if (S.TERR && S.TERR.bitmap && S.TERR.bitmap.close) S.TERR.bitmap.close(); } catch (e) {}
  try { if (S.HILLSHADE && S.HILLSHADE.close) S.HILLSHADE.close(); } catch (e) {}
  try { if (S.SHORELINE && S.SHORELINE.close) S.SHORELINE.close(); } catch (e) {}
  try { if (S.rawBitmap && S.rawBitmap.close) S.rawBitmap.close(); } catch (e) {}
  try { if (S.REF_OVERLAY && S.REF_OVERLAY.bitmap && S.REF_OVERLAY.bitmap.close) S.REF_OVERLAY.bitmap.close(); } catch (e) {}
}

export function resetProjectState() {
  closeProjectBitmaps();

  // Core map & data caches
  S.diff = null;
  S.selState = -1;
  S.selProv = -1;
  S.selMask = null;
  S.LENS = null;
  S.lensId = null;
  S.lensOpt = null;
  S.TERR = null;
  S.HILLSHADE = null;
  S.SHORELINE = null;
  S.REF_OVERLAY = null;
  S._needsFitView = false;
  S.TOWNS = null;
  S.peoDrafts = {};
  S.ADJ = null;
  S.PROBLEMS = null;
  S.FIXES = [];
  S.PICS = null;
  S.PIC_MIS = null;
  S.CITY_OV = null;
  S.CITY_LAYOUT = null;
  S.labelAnchors = null;
  S.pCount = null;

  // Feature-specific caches
  S.RD = null;
  S.rdLoading = null;
  S.RR = null;
  S.rrDrag = null;
  S.CR = null;
  S.crDrag = null;
  S.CROUTES = null;
  S.crModeBefore = null;
  S.CB = null;
  S.cbSel = "";
  S.HUB = null;
  S.hubLoading = null;
  S.hubFor = "default";
  S.PEO = null;
  S.peoLoading = null;
  S.peoTag = "";
  S.peoDraft = null;
  S.peoPick = null;
  S.peoOwn = null;
  S.SV = null;
  S.svLoading = null;
  S.svDraft = null;
  S.TRD = null;
  S.trLoading = false;
  S.trState = null;
  S.trEdit = null;
  S.TPAINT = null;
  S.terrFor = "";
  S.terrLoading = null;
  S.SLIV = null;
  S.HYGIENE = null;
  S.PORT = null;
  S.LAND = null;
  S.NAV = null;
  S.NG = null;
  S.ROUTE = null;
  S.routePick = [];
  S.LG = null;
  S.LROUTE = null;
  S.landPick = [];
  S.SPLINES = [];
  S.DMG = null;
  S.LANES = null;
  S.STR = null;
  S.NM = null;

  // Selection, tools & drafts
  S.editOn = false;
  S.ES = null;
  S.editMsg = "";
  S.editPick = null;
  S.pickField = null;
  S.pickerListsFor = null;
  S.pickerListsD = null;
  S.editView = "edit";
  S.infoFor = null;
  S.flow = null;
  if (S.editSel) S.editSel.clear();
  if (waterSel) waterSel.clear();
  S.selTool = null;
  S.selStroke = null;
  S.provTool = null;
  S.paintStroke = null;
  S.brushMode = null;
  S.brushState = "";
  S.brushCountry = "";
  S.brushWarning = "";
  S.brushStroke = null;
  S.brushPreview = null;
  S.pendingBrushQueue = [];
  S.pendingBrushStroke = null;
  S.eyedropperPrevMode = null;
  S.clDraft = null;
  S.clTypeDraft = null;
  S.clCityKey = "";
  S.clLoading = false;
  S.strFrom = null;
  S.strTo = null;
  S.paintProv = null;
  S.mergeInto = null;
  S.mergeQueue = [];
  S.mergeTarget = "";
  S.portAt = null;
  S.terrPick = "";
  S.against = "";
  S.flowCtx = null;
  S.flowNotice = "";
  S.fqError = "";
  S.lineA = null;
  S.lineB = null;
  S.lineHover = null;
  S.lineProvs = [];
  S.lineHalves = null;
  S.subdividePreviewOn = false;
  S.subdivideSeeds = null;
  S.picDrag = false;
  S.picMove = null;
  S.routeOn = false;
  S.showStraits = false;
  S.hoverAdj = null;
  S.keptAskedFor = null;
  S.reviewPreview = null;
  S.reviewDiffFile = null;
  S.dataStateKey = null;
  S.dataEntity = "states";
  clearAllDrafts();

  const wrap = $("mapwrap");
  if (wrap) wrap.classList.remove("painting", "dragging", "panning");
  const ovBadge = $("layerOverlapBadge");
  if (ovBadge) { ovBadge.style.display = "none"; ovBadge.textContent = ""; }
  const leg = $("legend");
  if (leg) leg.style.display = "none";
  const sl = $("straitLegend");
  if (sl) sl.style.display = "none";

  emit("project:reset");
}
