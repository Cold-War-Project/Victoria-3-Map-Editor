// Unified Zero-Collision Keymap & Contextual Tool Strip controller.
// Strictly guarded by isEditableTarget(ev.target) and dialogOpen() BEFORE any tool/banner action.
import { S } from "../core/store.js";
import { emit } from "../core/bus.js";
import { $ } from "../core/dom.js";
import { isEditableTarget, onKeyDown } from "../core/tools.js";
import { closeWin, dialogOpen, openWin } from "./dialog.js";
import { openCommandPalette } from "../view/search.js";
import { setMapDomain, setMapMode, setWorkspace, updateStatusTool } from "./shell.js";
import { clearSelection } from "../edit/edit.js";
import { editPanel } from "../edit/panel.js";
import { editSend } from "../edit/send.js";
import { startPick, stopBanner, triggerBannerAction, updateBanner } from "../edit/picks.js";
import { waterSel } from "../features/water.js";
import { brushSizeLabel } from "../features/shapes.js";
import { rebuildSelection } from "../map/selection.js";
import { draw } from "../map/view.js";

const TOOL_HINTS = {
  select: "Select (V) · Click single · Shift+Click add · Double-Click state · Space+Drag / Middle-Drag pan",
  box: "Box Select (M) · Drag replace · Shift+Drag add · Alt+Drag subtract · Space+Drag pan",
  lasso: "Lasso Select (L) · Draw loop · Shift+Drag add · Alt+Drag subtract · Space+Drag pan",
  state_brush: "State Brush (B) · Drag to move provinces · Alt+Click Eyedropper · [/] radius · Space+Drag pan",
  owner_brush: "Owner Brush · Drag to paint ownership · Alt+Click Eyedropper · [/] radius · Space+Drag pan",
  eyedropper: "Eyedropper (I) · Click any province to sample its State or Owner for the Brush",
  knife: "Straight Knife (C) · Click two points to slice provinces · Click shaded half to pick new side",
  pixel_brush: "Pixel / Border Brush · Drag to paint province pixels · [/] size (1×1 px to 20 px) · Space+Drag pan",
  terrain_brush: "Terrain Brush · Drag to paint province terrain · [/] radius (1–60px) · Space+Drag pan",
  hub_drag: "Hub & Locator Drag · Drag C/P/F/M/W pins inside their state · Red dashed tethers show misplaced hubs",
};

export function syncToolStrip() {
  const active = currentToolId();
  document.querySelectorAll(".tool-strip [data-tool]").forEach((b) => {
    const on = b.dataset.tool === active;
    b.classList.toggle("active", on);
    b.setAttribute("aria-pressed", String(on));
  });
  updateStatusTool(TOOL_HINTS[active] || TOOL_HINTS.select);
}

export function currentToolId() {
  if (S.editPick === "eyedropper") return "eyedropper";
  if (S.brushMode === "state") return "state_brush";
  if (S.brushMode === "owner") return "owner_brush";
  if (S.editPick === "lineA" || S.editPick === "lineB" || (S.lineA && S.lineB)) return "knife";
  if (S.provTool === "paint") return "pixel_brush";
  if (S.selTool === "tbrush") return "terrain_brush";
  if (S.selTool === "box") return "box";
  if (S.selTool === "lasso") return "lasso";
  if (S.picDrag) return "hub_drag";
  return "select";
}

export function clearActiveTools() {
  S.selTool = null;
  S.selStroke = null;
  S.provTool = null;
  S.paintStroke = null;
  S.brushMode = null;
  S.brushStroke = null;
  S.brushPreview = null;
  S.picDrag = false;
  S.picMove = null;
  S.editPick = null;
  const wrap = $("mapwrap");
  if (wrap) wrap.classList.remove("painting");
}

export function activateTool(tool) {
  if (!S.editOn && tool !== "select") return;
  if (tool === "select") {
    clearActiveTools();
    S.lineA = S.lineB = S.lineHover = null;
    S.lineProvs = [];
    syncToolStrip();
    updateBanner();
    editPanel();
    draw();
    return;
  }
  const wrap = $("mapwrap");
  if (tool === "eyedropper") {
    S.eyedropperPrevMode = S.brushMode || S.eyedropperPrevMode || "state";
    clearActiveTools();
    emit("tool:eyedropper");
    syncToolStrip();
    updateBanner();
    editPanel();
    draw();
    return;
  }
  clearActiveTools();
  if (tool === "box" || tool === "lasso") {
    S.selTool = tool;
    if (wrap) wrap.classList.add("painting");
  } else if (tool === "state_brush") {
    setMapDomain("borders");
    S.brushMode = "state";
    if (wrap) wrap.classList.add("painting");
  } else if (tool === "owner_brush") {
    setMapDomain("borders");
    S.brushMode = "owner";
    if (wrap) wrap.classList.add("painting");
  } else if (tool === "knife") {
    setMapDomain("provinces");
    emit("tool:knife");
  } else if (tool === "pixel_brush") {
    setMapDomain("provinces");
    if (!S.paintProv) {
      const landSel = [...(S.editSel || [])].filter((i) => S.D && S.D.ptype[i] === 0);
      if (landSel.length === 1) S.paintProv = S.D.provinces[landSel[0]];
    }
    if (S.paintProv) {
      S.provTool = "paint";
      if (wrap) wrap.classList.add("painting");
    } else {
      S.paintAutoArm = true;
      startPick("paintprov", "Click the province to paint " + (S.paintMode === "new" ? "inside" : "with") + ".", "edPaintPick");
    }
  } else if (tool === "terrain_brush") {
    setMapDomain("provinces");
    S.selTool = "tbrush";
    if (wrap) wrap.classList.add("painting");
  } else if (tool === "hub_drag") {
    setMapDomain("towns");
    S.picDrag = true;
    S.picMove = null;
  }
  syncToolStrip();
  updateBanner();
  editPanel();
  draw();
}

function adjustBrushRadius(delta) {
  if (S.provTool === "paint") {
    S.brush = Math.max(0, Math.min(20, (S.brush ?? 2) + delta));
    const el = $("edBrush"), v = $("edBrushV");
    if (el) el.value = String(S.brush);
    if (v) v.textContent = brushSizeLabel(S.brush);
    updateBanner();
    draw();
    return true;
  }
  if (S.selTool === "tbrush") {
    S.tBrush = Math.max(1, Math.min(60, (S.tBrush || 6) + delta * 2));
    const el = $("edTBrushSize");
    if (el) el.value = String(S.tBrush);
    draw();
    return true;
  }
  if (S.brushMode) {
    S.mapBrushRadius = Math.max(1, Math.min(60, (S.mapBrushRadius || 12) + delta * 2));
    const el = $("edMapBrushRad"), v = $("edMapBrushRadV");
    if (el) el.value = String(S.mapBrushRadius);
    if (v) v.textContent = `${S.mapBrushRadius} px`;
    draw();
    return true;
  }
  return false;
}

export function setup() {
  if ($("keysClose")) $("keysClose").onclick = () => closeWin("keysmodal");

  document.querySelectorAll(".tool-strip [data-tool]").forEach((b) => {
    b.onclick = () => {
      const want = b.dataset.tool;
      if (want !== "select" && currentToolId() === want) activateTool("select");
      else activateTool(want);
    };
  });

  onKeyDown((ev) => {
    const ctrl = ev.ctrlKey || ev.metaKey;
    const k = (ev.key || "").toLowerCase();

    // Ctrl+K works even when focused inside inputs (unless a non-command modal is open)
    if (ctrl && k === "k") {
      ev.preventDefault();
      openCommandPalette();
      return true;
    }

    // Ctrl+S opens Review & Save (even from planner dropdown/checkbox/slider controls) unless a modal dialog is open
    if (ctrl && k === "s" && !dialogOpen()) {
      ev.preventDefault();
      setWorkspace("review");
      return true;
    }

    // Strict guard: never fire map hotkeys or banner cancel while a dialog is open or user is typing
    if (dialogOpen() || isEditableTarget(ev.target)) return false;

    if (ctrl && k === "z" && !ev.shiftKey) {
      ev.preventDefault();
      if (S.RR) { if (S.splineUndo) S.splineUndo("road"); return true; }
      if (S.CR) { if (S.splineUndo) S.splineUndo("canal"); return true; }
      if (S.editOn && S.ES && S.ES.can_undo) editSend("undo");
      return true;
    }
    if ((ctrl && k === "y") || (ctrl && ev.shiftKey && k === "z")) {
      ev.preventDefault();
      if (S.RR) { if (S.splineRedo) S.splineRedo("road"); return true; }
      if (S.CR) { if (S.splineRedo) S.splineRedo("canal"); return true; }
      if (S.editOn && S.ES && S.ES.can_redo) editSend("redo");
      return true;
    }

    if (ev.key === "Enter" && S.workspace === "map") {
      // Never hijack Enter when focus is on a button, link, summary, or tab (WCAG 2.1.1)
      if (ev.target && ev.target.closest && ev.target.closest("button, a, summary, [role='button'], [role='tab']")) {
        return false;
      }
      if (triggerBannerAction()) {
        ev.preventDefault();
        return true;
      }
    }

    if (ev.key === "Escape") {
      // Unwind strictly one layer: active pick/tool/banner -> selection
      if (stopBanner()) {
        ev.preventDefault();
        syncToolStrip();
        editPanel();
        draw();
        return true;
      }
      if (currentToolId() !== "select") {
        ev.preventDefault();
        activateTool("select");
        return true;
      }
      if (S.flow && S.flow.page !== "done") return false;
      if ((S.editSel && S.editSel.size) || waterSel.size) {
        ev.preventDefault();
        clearSelection();
        return true;
      }
      if (S.selMask) {
        ev.preventDefault();
        S.selState = -1;
        S.selMask = null;
        rebuildSelection();
        draw();
        if (S.editOn) editPanel();
        return true;
      }
      return false;
    }

    if (ctrl || ev.altKey) return false;

    if (ev.key === "/") {
      ev.preventDefault();
      openCommandPalette();
      return true;
    }
    if (ev.key === "?") {
      ev.preventDefault();
      openWin("keysmodal");
      return true;
    }
    if (S.workspace !== "map") return false;

    if (k === "1") { setMapMode("owners"); return true; }
    if (k === "2") { setMapMode("states"); return true; }
    if (k === "v") { activateTool("select"); return true; }
    if (k === "m") { activateTool("box"); return true; }
    if (k === "l") { activateTool("lasso"); return true; }
    if (k === "b") { activateTool(ev.shiftKey ? "owner_brush" : "state_brush"); return true; }
    if (k === "c") { activateTool("knife"); return true; }
    if (k === "i") { activateTool("eyedropper"); return true; }
    if (ev.key === "[") { adjustBrushRadius(-1); return true; }
    if (ev.key === "]") { adjustBrushRadius(1); return true; }
    return false;
  });

  syncToolStrip();
}
