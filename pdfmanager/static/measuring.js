/* Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE. */
// The reader's drawing scale and measuring: for to-scale drawings such as
// house plans, each sheet's scale (read from the sheet, or set by hand), zoom
// to true paper size or to a drawing scale on a calibrated screen, a tool to
// measure lengths, paths, areas, counts and angles, their list, and keeping
// them with the file. A part of Reader (see Measuring below); the arithmetic
// is measure.js's.

import { el, isTyping, onOneLine, MAX_ZOOM, MIN_ZOOM, pdfjs, store, svg, viewer } from "./readerkit.js";
import * as measure from "./measure.js";
import * as bends from "./bends.js";
let snap = null;  // snapping to a drawing's lines (snap.js); the reader works without it
const snapReady = import("./snap.js").then((m) => { snap = m; }, () => {});
let written = null;  // reading the written dimensions (dimensions.js), to check scales with
const writtenReady = import("./dimensions.js").then((m) => { written = m; }, () => {});
let measureSeq = 0;  // numbers the measurements
// Measurement groups' colours, in the order the groups are made.
const GROUP_COLORS = ["#2b6cb0", "#c0392b", "#1f8a3b", "#c77700", "#7b3fb5", "#0f8a8a", "#b83280", "#5a6b2c"];
const MEASURE_KINDS = { distance: "Length", path: "Path", area: "Area", circle: "Circle", count: "Count", angle: "Angle" };
const SNAP_PX = 12;  // how close (on screen) a measuring click snaps to a line of the drawing
const DOUBT_PX = 6;  // another point no more than this further from the pointer may have been meant
const FREE_PX = 1.5; // how exactly a hand puts a point on nothing, on screen
const samePoint = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1]) < 1e-6;
const GEOMETRY_PAGES = 8;  // how many pages' lines to keep per document
const FEW_LINES = 400;     // a page with a big picture and no more lines than this is a scan
const isTall = (t) => t === undefined || (Number.isFinite(t) && t > 0.5 && t < 2);
const isScale = (s) => isTall(s?.tall) && !!s && typeof s === "object" && Number.isFinite(s.ratio) && s.ratio > 0 && (s.units === "ft" || s.units === "m") && typeof s.label === "string";

/** Reader's measuring, as a class it extends (``class Reader extends
 *  Measuring(Object)``): the same object, its methods in a file of their own.
 *  What the rest of the reader calls here, and what this calls there, has a
 *  name starting with _ (a private #name can't be shared between files). */
export const Measuring = (Base) => class extends Base {
  // ---- drawing scale and measuring ---------------------------------------------
  // For to-scale drawings such as house plans: each sheet's scale (read from
  // the sheet, or set by hand), zoom to true paper size or to a drawing
  // scale on a calibrated screen, and a tool to measure lengths and areas.

  _buildScaleBar() {
    const option = (value, label) => el("option", { value }, label);
    const group = (label, scales) => el("optgroup", { label }, ...scales.map((sc) => option("s:" + measure.ALL_SCALES.indexOf(sc), sc.label)));
    this.sheetScaleSelect = el("select", { class: "rd-zoom rd-scale-select", "aria-label": "Drawing scale of this sheet" });
    this.sheetDetected = option("detected", "");
    this.sheetCustom = option("custom", "");
    this.sheetScaleSelect.append(option("", "Not set"), this.sheetDetected, this.sheetCustom,
      group("Architectural", measure.ARCHITECTURAL), group("Engineering", measure.ENGINEERING),
      group("Metric", measure.METRIC), option("full", measure.FULL_SIZE.label));
    this.fromDimensionBtn = el("button", { class: "rd-btn rd-tool", type: "button", "aria-pressed": "false",
      title: "Click both ends of a line whose real length you know, such as a dimension", html: svg("ruler") + "<span>From a dimension</span>" });
    this.viewAtSelect = el("select", { class: "rd-zoom", "aria-label": "Zoom to scale",
      title: "Zoom so the drawing is its true paper size on your screen, or looks as if printed at another scale" });
    this.distanceBtn = el("button", { class: "rd-btn rd-tool", type: "button", "aria-pressed": "false",
      title: "Measure a length: click both ends (M). Clicks snap to the drawing's lines (Alt: no snapping); hold Shift to keep it straight.", html: svg("ruler") + "<span>Distance</span>" });
    this.pathBtn = el("button", { class: "rd-btn rd-tool", type: "button", "aria-pressed": "false",
      title: "Measure a run of lines (walls, a baseboard): click along it, then Enter or double-click for the total", html: svg("path") + "<span>Path</span>" });
    this.areaBtn = el("button", { class: "rd-btn rd-tool", type: "button", "aria-pressed": "false",
      title: "Measure an area: click its corners, then click the first one again (or press Enter)", html: svg("area") + "<span>Area</span>" });
    const tool = (mode, icon, label, title) => el("button", { class: "rd-btn rd-tool", type: "button", "aria-pressed": "false", "data-measure": mode, title, html: svg(icon) + `<span>${label}</span>` });
    this.rectBtn = tool("rect", "rect", "Rectangle", "Measure a rectangular area: click two opposite corners");
    this.circleBtn = tool("circle", "circle", "Circle", "Measure a circle's radius, diameter, and area: click its centre, then a point on its edge");
    this.cutoutBtn = tool("cutout", "cutout", "Cut-out", "Take an opening (a stair, a shaft, a column) out of an area: click its corners inside the area, then the first one again (or Enter)");
    this.countBtn = tool("count", "count", "Count", "Count things (outlets, doors, fixtures): click each one. Enter starts a new count.");
    this.angleBtn = tool("angle", "angle", "Angle", "Measure an angle: click a point on one line, the corner, then a point on the other line");
    this.clearMeasuresBtn = el("button", { class: "rd-btn", type: "button", title: "Remove every measurement", "aria-label": "Remove every measurement", html: svg("trash") + `<span class="rd-inmore">Remove every measurement</span>` });
    this.straightOnly = !!store.get("pdfm-measure-straight", false);
    this.straightBtn = el("button", { class: "rd-btn rd-tool", type: "button", "aria-pressed": String(this.straightOnly),
      title: "Straight only: lines go across or up and down, never at a slant (Shift: steps of 45°)", html: svg("straight") + "<span>Straight</span>" });
    this.curvesOn = store.get("pdfm-measure-curves", true) !== false;
    this.curvesBtn = el("button", { class: "rd-btn rd-tool", type: "button", "aria-pressed": String(this.curvesOn),
      title: "Along curves: a path or an area goes round the drawing's own circles and arcs from one point on them to the next (C)", html: svg("curve") + "<span>Curves</span>" });
    this.snapEnabled = store.get("pdfm-snap-enabled", true) !== false;
    this.snapFilters = { end: true, cross: true, center: true, mid: true, perp: true, on: true, ...(store.get("pdfm-snap-filters", null) || {}) };
    this.alwaysLoupe = !!store.get("pdfm-measure-loupe", false);
    this.snapBtn = el("button", { class: "rd-btn rd-tool", type: "button", "aria-pressed": String(this.snapEnabled), "aria-expanded": "false", "aria-haspopup": "true",
      title: "Vector snap settings & magnifier loupe (Alt temporarily disables snapping)", html: svg("magnet") + "<span>Snap</span>" });
    this.snapMenu = this.#buildSnapMenu();
    this.units = store.get("pdfm-measure-units", "auto");
    this.rounds = { ...(store.get("pdfm-measure-round", null) || {}) };  // how finely to round, by kind of units (measure.roundKind)
    this.listBtn = el("button", { class: "rd-btn rd-tool", type: "button", "aria-pressed": "false",
      title: "The list of measurements: values, totals, units, copy", html: svg("list") + "<span>List</span>" });
    this.listCount = el("b", { class: "rd-count", hidden: true });
    this.listBtn.append(this.listCount);
    this.measPanel = el("aside", { class: "rd-measpanel", hidden: true, "aria-label": "Measurements" });
    this.calibrateBtn = el("button", { class: "rd-btn", type: "button", title: "Calibrate the screen: match the app to it, so true paper size really is",
      "aria-label": "Calibrate the screen", html: svg("screen") + `<span class="rd-inmore">Calibrate the screen</span>` });
    this.compareBtn = el("button", { class: "rd-btn", type: "button", title: "Compare with another revision of the drawing: changes show in red and blue",
      "aria-label": "Compare with another revision", html: svg("layers") + `<span class="rd-inmore">Compare with another revision</span>` });
    this.compareBtn.addEventListener("click", () => (this.overlay ? this.closeCompare() : this.compareRevision()));
    const close = el("button", { class: "rd-btn", type: "button", title: "Close the scale bar", "aria-label": "Close the scale bar", html: svg("x") });
    this.scaleCheck = el("span", { class: "rd-scalecheck", role: "status", hidden: true });
    this.scaleCheckUse = el("button", { class: "rd-btn", type: "button", hidden: true });
    this.scaleCheckUse.addEventListener("click", () => this.#useCheckedScale());
    const zoomTo = el("label", {}, "Zoom to scale", this.viewAtSelect);
    this.scalebar = el("div", { class: "rd-findbar rd-scalebar", hidden: true, role: "toolbar", "aria-label": "Scale and measuring" },
      el("label", {}, "Sheet scale", this.sheetScaleSelect), this.scaleCheck, this.scaleCheckUse, this.fromDimensionBtn, el("span", { class: "rd-sep" }),
      zoomTo, el("span", { class: "rd-sep" }),
      this.distanceBtn, this.pathBtn, this.areaBtn, this.rectBtn, this.circleBtn, this.cutoutBtn, this.countBtn, this.angleBtn,
      this.straightBtn, this.curvesBtn, this.snapBtn,
      el("span", { class: "rd-sep" }), this.listBtn, this.clearMeasuresBtn,
      el("span", { style: "flex:1" }), this.compareBtn, this.calibrateBtn, close);
    // What a narrower window has no room for, the least used first. List and Close always stay.
    this.scaleRoom = onOneLine(this.scalebar, this.root, {
      rare: [this.calibrateBtn, this.compareBtn, this.clearMeasuresBtn, this.snapBtn, this.curvesBtn, this.straightBtn,
        this.cutoutBtn, this.angleBtn, this.circleBtn, this.countBtn, this.rectBtn, zoomTo, this.pathBtn],
      tools: [this.cutoutBtn, this.angleBtn, this.circleBtn, this.countBtn, this.rectBtn, this.pathBtn],
      stays: [this.curvesBtn, this.straightBtn], name: "More measuring tools" });
    this.listBtn.before(this.scaleRoom.button);
    this.sheetScaleSelect.addEventListener("change", () => this.#pickSheetScale(this.sheetScaleSelect.value));
    this.fromDimensionBtn.addEventListener("click", () => this.measureTool(this.measureMode === "calibrate" ? null : "calibrate"));
    this.viewAtSelect.addEventListener("change", () => { if (this.viewAtSelect.value) this._viewAt(this.viewAtSelect.value); });
    this.distanceBtn.addEventListener("click", () => this.measureTool(this.measureMode === "distance" ? null : "distance"));
    this.areaBtn.addEventListener("click", () => this.measureTool(this.measureMode === "area" ? null : "area"));
    for (const btn of [this.rectBtn, this.circleBtn, this.cutoutBtn, this.countBtn, this.angleBtn]) {
      btn.addEventListener("click", () => {
        if (btn.dataset.measure === "count" && this.measureMode === "count" && this.countTarget) {  // again: a new count
          this.countTarget = null;
          this.toast("Next clicks start a new count", 1500);
          return;
        }
        this.measureTool(this.measureMode === btn.dataset.measure ? null : btn.dataset.measure);
      });
    }
    this.pathBtn.addEventListener("click", () => {
      if (this.measureMode === "path" && this.draft?.pts.length > 1) { this.#finishMeasure(); return; }  // the button again: done
      this.measureTool(this.measureMode === "path" ? null : "path");
    });
    this.clearMeasuresBtn.addEventListener("click", () => this.clearMeasures());
    this.straightBtn.addEventListener("click", () => {
      this.straightOnly = !this.straightOnly;
      store.set("pdfm-measure-straight", this.straightOnly);
      this.straightBtn.setAttribute("aria-pressed", String(this.straightOnly));
    });
    this.curvesBtn.addEventListener("click", () => {
      this.curvesOn = !this.curvesOn;
      store.set("pdfm-measure-curves", this.curvesOn);
      this.curvesBtn.setAttribute("aria-pressed", String(this.curvesOn));
      if (this.draft) this._drawMeasures(this.draft.page);
    });
    this.snapBtn.addEventListener("click", (e) => { e.stopPropagation(); this.#toggleSnapMenu(); });
    document.addEventListener("pointerdown", (e) => {
      if (this.snapMenu && !this.snapMenu.hidden && !this.snapMenu.contains(e.target) && !this.snapBtn.contains(e.target)) this.#toggleSnapMenu(false);
    });
    this.listBtn.addEventListener("click", () => this._toggleMeasPanel());
    this.calibrateBtn.addEventListener("click", () => this.calibrateScreen());
    close.addEventListener("click", () => this.toggleScaleBar(false));
  }

  #buildSnapMenu() {
    const menu = el("div", { class: "rd-snapmenu", hidden: true, role: "menu", "aria-label": "Snap options" });
    const row = (label, checked, onChange, cls = "") => {
      const cb = el("input", { type: "checkbox", checked: checked || null });
      cb.addEventListener("change", () => onChange(cb.checked));
      return el("label", { class: "rd-snapopt" + (cls ? " " + cls : "") }, cb, el("span", {}, label));
    };
    const master = row("Snap to drawing lines", this.snapEnabled, (v) => {
      this.snapEnabled = v;
      store.set("pdfm-snap-enabled", v);
      this.snapBtn.setAttribute("aria-pressed", String(v));
      for (const cb of menu.querySelectorAll(".rd-snaptype input")) cb.disabled = !v;
    }, "rd-snapmaster");
    const types = [
      ["end", "Endpoints"],
      ["cross", "Intersections"],
      ["center", "Centers & quadrants"],
      ["mid", "Midpoints"],
      ["perp", "Perpendicular"],
      ["on", "On line"],
    ];
    const typeRows = types.map(([k, lbl]) => {
      const r = row(lbl, this.snapFilters[k] !== false, (v) => {
        this.snapFilters[k] = v;
        store.set("pdfm-snap-filters", this.snapFilters);
      }, "rd-snaptype");
      r.querySelector("input").disabled = !this.snapEnabled;
      return r;
    });
    const loupe = row("Always show magnifier loupe", this.alwaysLoupe, (v) => {
      this.alwaysLoupe = v;
      store.set("pdfm-measure-loupe", v);
    });
    menu.append(master, el("hr"), ...typeRows, el("hr"), loupe);
    return menu;
  }

  #toggleSnapMenu(open = this.snapMenu.hidden) {
    if (!this.snapMenu) return;
    if (open && !this.snapMenu.isConnected) (this.root || document.body).append(this.snapMenu);
    this.snapMenu.hidden = !open;
    this.snapBtn.setAttribute("aria-expanded", String(open));
    if (open) {
      // (From the panel behind "More" it takes that panel's place.)
      const from = this.scaleRoom.panel.contains(this.snapBtn) ? this.scaleRoom.button : this.snapBtn;
      const r = from.getBoundingClientRect();
      this.scaleRoom.close();
      this.snapMenu.style.top = `${Math.round(Math.max(8, Math.min(r.bottom + 4, window.innerHeight - this.snapMenu.offsetHeight - 8)))}px`;
      this.snapMenu.style.left = `${Math.max(8, Math.min(window.innerWidth - this.snapMenu.offsetWidth - 8, Math.round(r.left)))}px`;
      this.snapMenu.querySelector("input").focus();
      this.snapMenu.onkeydown = (e) => {
        if (e.key !== "Escape") return;
        e.preventDefault();
        e.stopPropagation();
        this.#toggleSnapMenu(false);
        from.focus();
      };
    }
  }

  toggleScaleBar(open = this.scalebar.hidden) {
    if (open && !this.doc) return;
    if (open) this._ebGiveWay();
    this.scalebar.hidden = !open;
    this.scaleBtn.setAttribute("aria-expanded", String(open));
    if (open) { this.scaleRoom.fit(); this._refreshScale(true); }
    else { this.scaleRoom.close(); this.#toggleSnapMenu(false); this.measureTool(null); }
  }

  /** The scale of page ``n``: set by hand for that page, else the sheet's own
   *  (corrected by its written dimensions), else the one last set by hand in
   *  this document. null if none. */
  #pageScale(n) {
    const tab = this.activeTab;
    if (!tab) return null;
    const own = tab.scales?.[n];
    if (own === false) return null;
    return own || this.#sheetScale(n) || tab.scales?.["*"] || null;
  }

  /** The scale page ``n`` itself gives: written on it or stored in the PDF,
   *  put right by its written dimensions where they say otherwise. */
  #sheetScale(n) {
    const tab = this.activeTab;
    return tab?.checked?.get(n)?.scale || tab?.detected?.get(n) || null;
  }

  /** The scale at PDF point ``pt`` on page ``n``: honors a manual per-page
   *  override, else checks multi-viewport ``/VP`` boxes (smallest enclosing
   *  detail viewport wins), else falls back to #pageScale(n). */
  #scaleAt(n, pt = null) {
    const tab = this.activeTab;
    if (!tab) return null;
    const own = tab.scales?.[n];
    if (own === false) return null;
    if (own) return own;
    const views = pt && tab.checked?.get(n)?.views;
    if (views?.length) {
      const view = measure.scaleAtPoint(views, pt);
      return view ? view.scale : this.#pageScale(n);
    }
    if (pt && tab.viewports?.get(n)?.length > 1) {
      const vp = measure.scaleAtPoint(tab.viewports.get(n), pt);
      if (vp) {
        return { ...this.#storedScale(vp), view: true };
      }
    }
    return this.#pageScale(n);
  }

  /** A viewport scale stored in the PDF, with a name. */
  #storedScale({ ratio, units, label, tall }) {
    const near = measure.nearestScale(ratio, units);
    return { ratio, units, label: label || (near.off < 0.005 ? near.scale.label : `1:${+ratio.toFixed(ratio < 10 ? 2 : 0)}`), stored: true, ...(tall ? { tall } : {}) };
  }

  /** The scales set by hand are kept with the document, and with which file
   *  it was ("#": its content and its place): see #storedScales. */
  #keepScales(tab = this.activeTab) { store.set("pdfm-scale:" + this._key(), { ...tab.scales, "#": [tab.ownName || null, tab.path || null] }); }

  #keptScales() {
    const saved = store.get("pdfm-scale:" + this._key(), {}), scales = {};
    if (saved && typeof saved === "object") for (const [k, v] of Object.entries(saved)) if (v === false || isScale(v)) scales[k] = v;
    return { scales, of: Array.isArray(saved?.["#"]) ? saved["#"] : [] };
  }

  /** The current page's scale: what is known is shown at once. Reading it
   *  from the sheet (once per page) waits until the page is drawn and has
   *  been stayed on for a moment: the text is read by the same pdf.js worker
   *  that draws the pages, and a page that is only passed isn't read at all.
   *  ``now``: asked for (the scale bar was opened), so no waiting to see
   *  whether the page is stayed on. */
  _refreshScale(now = false) {
    const tab = this.activeTab, doc = this.doc;
    if (!tab || !doc) return;
    if (!tab.scales) {
      tab.scales = this.#keptScales().scales;
    }
    tab.detected ||= new Map();
    this.#showScale();
    clearTimeout(this.scaleTimer);
    const n = this.pdfViewer.currentPageNumber || 1;
    if (tab.detected.has(n)) return;
    // While measuring, a scale stored in the PDF is looked up at once (it's
    // already here: one answer from the server for every page); reading the
    // sheet's text still waits for the page to be drawn.
    this.scaleTimer = setTimeout(() => this.#readScale(tab, doc, n, now), now || this.measureMode ? 0 : 400);
  }

  async #readScale(tab, doc, n, now = false) {
    const here = () => doc === this.doc && tab === this.activeTab && (this.pdfViewer.currentPageNumber || 1) === n;
    if (!here() || tab.detected.has(n) || tab.readingScale === n) return;
    tab.readingScale = n;
    try {
      // A scale the drawing program stored in the PDF is exact; the one
      // written on the sheet is read from its text.
      tab.stored ||= this.#storedScales(tab);
      const vpList = (await tab.stored)[n] || [];
      tab.viewports ||= new Map();
      if (vpList.length) tab.viewports.set(n, vpList);
      const stored = vpList[0];
      if (!here()) return;
      if (!stored && !now) {
        await this.#drawn(n);
        if (!here()) return;  // left meanwhile: read when it's come back to
      }
      if (stored) {
        tab.detected.set(n, this.#storedScale(stored));
      }
      else try {
        const page = await doc.getPage(n);
        const content = await page.getTextContent();
        const text = content.items.map((i) => (i.str || "") + (i.hasEOL ? "\n" : " ")).join("");
        tab.detected.set(n, measure.findScale(text));
      } catch (e) { tab.detected.set(n, null); /* no text: no scale */ }
    } finally {
      if (tab.readingScale === n) tab.readingScale = 0;
    }
    if (doc === this.doc && tab === this.activeTab) { this.#showScale(); this.#checkScale(n); }
  }

  /** Checks page ``n``'s scale against the dimensions written on it, once
   *  both its scale and its lines have been read (which is when measuring
   *  starts): tab.checked has {scale (the sheet's, put right; null: as it
   *  was), views (parts with a scale of their own), dims, options}. */
  async #checkScale(n) {
    const tab = this.activeTab, doc = this.doc, geometry = tab?.geometry?.get(n);
    if (geometry === undefined || geometry === false || !tab.detected?.has(n) || tab.checked?.has(n)) return;
    (tab.checked ||= new Map()).set(n, null);  // being checked
    if (!geometry?.count) tab.checked.set(n, { scale: null, views: [], dims: [], options: {} });  // no lines to check it with
    else try {
      await writtenReady;
      if (!written) return;
      const page = await doc.getPage(n);
      const [content, notes] = await Promise.all([page.getTextContent(), page.getAnnotations().catch(() => [])]);
      if (doc !== this.doc || !tab.checked) return;
      const found = written.checkSheet(written.textsOf(content, notes), geometry, page.view, tab.detected.get(n) || null,
        { step: geometry.step, unit: page.userUnit || 1, stored: tab.viewports?.get(n)?.length > 1 ? tab.viewports.get(n) : null, name: (vp) => this.#storedScale(vp) });
      found.views = found.views.map((v) => ({ bbox: v.bbox, n: v.n, against: v.against || 0, scale: { ratio: v.ratio, units: v.units, label: v.label, view: true, ...(v.share !== 1 ? { share: v.share } : {}), ...(found.tall ? { tall: found.tall } : {}) } }));
      tab.checked.set(n, found);
    } catch (e) { /* not checked: the scale stays as it was read */ }
    if (doc !== this.doc || tab !== this.activeTab) return;
    this.#showScale();
    if (this.measureMode && (this.pdfViewer.currentPageNumber || 1) === n) this.#sayChecked(n);
  }

  /** How page ``n``'s scale stands up to its written dimensions: {says
   *  ("agrees", "differs" or null: not enough dimensions to tell), n, scale
   *  (what they say instead)}; null while that's not known yet. */
  #scaleCheck(n) {
    const tab = this.activeTab, found = tab?.checked?.get(n), scale = this.#pageScale(n);
    if (!found || !written || !scale) return null;
    if (scale.from && scale === found.scale) return { says: "corrected", n: scale.from, scale };
    if (found.checkedFor !== scale) {
      found.checkedFor = scale;
      const said = written.judge(found.dims, scale, found.options);
      const says = said ? (said.says === "agrees" ? "agrees" : "differs") : null;
      found.check = { says, n: Math.max(said?.n || 0, says && !tab.scales?.[n] ? found.views.reduce((k, v) => k + v.n, 0) : 0), scale: said && said.says !== "agrees" ? { ...written.named(said, scale), from: said.n, ...(scale.tall ? { tall: scale.tall } : {}) } : null };
    }
    return found.check;
  }

  /** What the check of page ``n`` found, said once when measuring there. */
  #sayChecked(n) {
    const tab = this.activeTab, check = this.#scaleCheck(n), scale = this.#pageScale(n);
    if (!tab || (tab.toldScale ||= new Set()).has(n)) return;
    if (!scale) {
      this.toast("This sheet's scale isn't set, so lengths show as on paper. Pick it under Sheet scale, or use From a dimension.", 6000);
      return;
    }
    const views = tab.checked?.get(n)?.views || [], kinds = new Set(views.map((v) => v.scale.label));
    let say = null;
    if (check?.says === "corrected") {
      say = scale.tall && scale.sheet && Math.abs(scale.share - 1) < 0.001 ? `This scan is stretched: the ${check.n} dimensions written on it come out right at ${scale.label}. Each length goes by its own direction.` : scale.sheet ? `The sheet says ${scale.sheet}, but ${check.n} dimensions written on it come out right at ${scale.share !== 1 ? `${(scale.share * 100).toFixed(1).replace(/\.0$/, "")}% of that size` : scale.label}. Lengths are worked out from the dimensions.`
        : `No scale is written on this sheet, but ${check.n} of its dimensions agree on ${scale.label}, so that's used.`;
    } else if (check?.says === "differs") {
      say = `The scale set for this sheet is ${scale.label}, but ${check.n} dimensions written on it say ${check.scale.label}. “Use 1:${+check.scale.ratio.toFixed(1)}” in the scale bar changes it.`;
    } else if (!check?.says && scale && !tab.scales?.[n]) {
      say = `The scale ${scale.label} ${scale.stored ? "is stored in the PDF" : scale === tab.scales?.["*"] ? "was set on another sheet" : "was read from the sheet"}, and there aren't enough written dimensions here to check it with. Measure one written dimension before relying on it.`;
    }
    if (!tab.scales?.[n] && kinds.size > 1) say = `${say ? say + " " : ""}Parts of this sheet have a scale of their own (${[...kinds].slice(0, 4).join(", ")}); each measurement uses the one it's in.`;
    if (!say) return;
    tab.toldScale.add(n);
    this.toast(say, 8000);
  }

  /** Resolves when page ``n`` is drawn (at once if it is), or left for another page. */
  #drawn(n) {
    const view = this.pdfViewer.getPageView(n - 1);
    if (!view || view.renderingState === 3) return Promise.resolve();
    return new Promise((resolve) => {
      const bus = this.eventBus;
      const done = () => { bus.off("pagerendered", rendered); bus.off("pagechanging", done); clearTimeout(timer); resolve(); };
      const rendered = (e) => { if (e.pageNumber === n) done(); };
      const timer = setTimeout(done, 15000);  // (a page that can't be drawn)
      bus.on("pagerendered", rendered);
      bus.on("pagechanging", done);
    });
  }

  /** {page: [viewport scale, biggest first]} stored in the PDF (see viewports.py). */
  async #storedScales(tab) {
    const kept = this.#keptScales(), as = JSON.stringify(tab.scales), said = await this.#askAbout(tab, "/api/scales");
    // Two documents can have the same identifier (sheets split from one set in
    // the same second): the scale kept may be the other one's.
    if (said?.own && !tab.ownName) {
      tab.ownName = said.own;
      const [own, path] = kept.of;
      const here = tab === this.activeTab;
      if (JSON.stringify(tab.scales) !== as) { if (here) this.#keepScales(tab); }  // (set just now)
      else if (own && own !== said.own && !(path && path === tab.path)) { tab.scales = {}; if (here) this.#showScale(); }
    }
    return said?.pages || {};
  }

  /** ``geometry`` with the lines the computer finds in page ``n``'s picture
   *  (see scanlines.py); as it was when it finds none. */
  async #withScan(tab, n, geometry) {
    const wait = setTimeout(() => { if (this.measureMode && tab === this.activeTab) this.toast("Reading the lines of this scan…", 4000); }, 700);
    try {
      const found = await this.#askAbout(tab, "/api/scanlines", { page: n });
      return found?.lines?.length ? await snap.withScan(geometry, found) : geometry;
    } finally { clearTimeout(wait); }
  }

  /** What the computer says to ``path`` about the document of ``tab``; null if it can't. */
  async #askAbout(tab, path, fields = {}) {
    try {
      const body = new FormData();
      for (const [k, v] of Object.entries(fields)) body.append(k, String(v));
      if (tab.fileId && !tab.edited) body.append("id", tab.fileId);
      else {
        const bytes = tab === this.activeTab ? await this._fullBytes() : tab.bytes;  // (annotations don't matter here)
        if (!bytes) return null;
        body.append("file", new Blob([bytes], { type: "application/pdf" }), "file.pdf");
      }
      if (tab.password) body.append("password", tab.password);
      const res = await fetch(path, { method: "POST", body, headers: { "X-Pdfm-Token": this.token } });
      return res.ok ? await res.json() : null;
    } catch (e) {
      return null;
    }
  }

  #showScale() {
    if (!this.doc) return;
    const n = this.pdfViewer.currentPageNumber || 1;
    const scale = this.#pageScale(n);
    const own = this.activeTab?.scales?.[n];
    const detected = this.#sheetScale(n);
    this.scaleLabel.textContent = scale ? (scale.custom ? "≈ " + scale.label.replace(/^.*\((.*)\)$/, "$1") : scale.label) : "Scale";
    this.scaleBtn.classList.toggle("set", !!scale);
    this.sheetDetected.hidden = !detected;
    this.sheetDetected.textContent = detected ? `${detected.label} (${detected.from ? "from its dimensions" : detected.stored ? "stored in the PDF" : "from the sheet"})` : "";
    const custom = scale?.custom ? scale : null;
    this.sheetCustom.hidden = !custom;
    this.sheetCustom.textContent = custom ? custom.label : "";
    let value = "";
    if (scale && scale === detected && !own) value = "detected";
    else if (custom) value = "custom";
    else if (scale && scale.ratio === 1) value = "full";
    else if (scale) {
      const i = measure.ALL_SCALES.findIndex((sc) => sc.label === scale.label && sc.ratio === scale.ratio);
      value = i >= 0 ? "s:" + i : "";
    }
    this.sheetScaleSelect.value = value;
    this.#showCheck(n);
    // "Show at": true paper size, or a drawing scale of the same kind as this sheet's.
    const options = [el("option", { value: "" }, "Not to scale"), el("option", { value: "true" }, "True paper size")];
    if (scale) {
      const kind = (sc) => (sc.units === "m" ? "m" : sc.label.includes("= 1'-0") ? "arch" : "eng");
      const same = measure.ALL_SCALES.filter((sc) => (scale.custom ? sc.units === scale.units : kind(sc) === kind(scale)));
      options.push(el("optgroup", { label: "As if printed at" }, ...same.map((sc) => el("option", { value: "s:" + measure.ALL_SCALES.indexOf(sc) }, sc.label))));
    }
    this.viewAtSelect.replaceChildren(...options);
    this._syncViewAt();
    this._drawAllMeasures();
  }

  /** Beside the scale: whether the sheet's written dimensions agree with it. */
  #showCheck(n) {
    const check = this.#scaleCheck(n), scale = this.#pageScale(n), says = check?.says;
    const many = (k) => `${k} dimension${k === 1 ? "" : "s"}`;
    this.scaleCheck.hidden = !check;
    this.scaleCheck.className = "rd-scalecheck" + (says ? " " + says : "");
    this.scaleCheckUse.hidden = says !== "differs";
    if (!check) return;
    this.scaleCheck.replaceChildren(el("i", { "aria-hidden": "true", html: svg(says === "agrees" || says === "corrected" ? "check" : "alert") }), el("span", {},
      says === "agrees" ? `Checked: ${many(check.n)}` : says === "corrected" ? `From ${many(check.n)}` : says === "differs" ? `${many(check.n)} say otherwise` : "Not checked"));
    this.scaleCheck.title = says === "agrees" ? `${many(check.n)} written on this sheet come out right at ${scale.label}.`
      : says === "corrected" ? (scale.sheet ? `The sheet says ${scale.sheet}; the dimensions written on it say 1:${+scale.ratio.toFixed(2)}, and that's used.` : `No scale is written on this sheet; its dimensions agree on ${scale.label}.`)
        : says === "differs" ? `${many(check.n)} written on this sheet say ${check.scale.label}.` : "There aren't enough written dimensions on this sheet to check its scale with. Measure one you know.";
    if (says !== "differs") return;
    this.scaleCheckUse.textContent = `Use 1:${+check.scale.ratio.toFixed(1)}`;
    this.scaleCheckUse.title = `Use ${check.scale.label} for this sheet`;
  }

  /** Takes the scale the sheet's dimensions give. */
  #useCheckedScale() {
    const n = this.pdfViewer?.currentPageNumber || 1, check = this.#scaleCheck(n), tab = this.activeTab;
    if (!check?.scale || !tab) return;
    const { ratio, units, label, tall } = check.scale, sheet = this.#sheetScale(n);
    if (sheet && Math.abs(sheet.ratio / ratio - 1) < 0.0005) { delete tab.scales[n]; this.#keepScales(tab); this.#showScale(); }
    else this.#setPageScale(n, { ratio, units, label, ...(tall ? { tall } : {}) });
    this.toast(`Scale set to ${this.#pageScale(n).label}, from the sheet's own dimensions.`, 5000);
  }

  #pickSheetScale(value) {
    const tab = this.activeTab;
    if (!tab || value === "custom") return;
    const n = this.pdfViewer.currentPageNumber || 1;
    tab.scales ||= {};
    if (value === "detected") delete tab.scales[n];
    else if (value === "") tab.scales[n] = false;
    else {
      const scale = value === "full" ? measure.FULL_SIZE : measure.ALL_SCALES[+value.slice(2)];
      tab.scales[n] = scale;
      tab.scales["*"] = scale;  // and for pages that show no scale of their own
    }
    this.#keepScales(tab);
    this.#showScale();
  }

  #setPageScale(n, scale) {
    const tab = this.activeTab;
    tab.scales ||= {};
    tab.scales[n] = scale;
    if (!scale.tall) tab.scales["*"] = scale;  // (each scan is stretched in its own way)
    this.#keepScales(tab);
    this.#showScale();
  }

  /** The zoom at which a page shows at its true printed size on this screen. */
  _trueZoom() {
    const devicePpi = this.#screenPpi();
    const cssPpi = devicePpi ? devicePpi / (window.devicePixelRatio || 1) : 96;
    return cssPpi / 96;  // at 100%, pdf.js draws 96 CSS pixels to the inch
  }

  /** The screen's pixels per inch, as calibrated (kept here as well as in
   *  storage, which may be unavailable); null if not yet, or nonsense. */
  #screenPpi() {
    const ppi = this.screenPpi ?? store.get("pdfm-screen-ppi", null);
    return Number.isFinite(ppi) && ppi >= 30 && ppi <= 1000 ? ppi : null;
  }

  /** Zoom to true paper size ("true") or so the drawing looks as if drawn at
   *  another scale ("s:<index>"). */
  async _viewAt(value) {
    if (!this.doc) return;
    if (!this.#screenPpi() && !(await this.calibrateScreen(true))) { this.#syncZoomSelect(); this._syncViewAt(); return; }
    let zoom = this._trueZoom(), what = "true paper size";
    if (value !== "true") {
      const target = measure.ALL_SCALES[+value.slice(2)];
      const scale = this.#pageScale(this.pdfViewer.currentPageNumber || 1);
      if (!target || !scale) { this.toast("Set this sheet's scale first."); return; }
      zoom *= scale.ratio / target.ratio;
      what = target.label;
    }
    const wanted = zoom;
    zoom = Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, zoom));
    if (!Number.isFinite(zoom)) { this.toast("That zoom can't be worked out; calibrate the screen again."); return; }
    this.pdfViewer.currentScale = zoom;
    if (zoom !== wanted) this.toast(`That would be ${Math.round(wanted * 100)}%; the viewer stops at ${Math.round(zoom * 100)}%.`, 4000);
    this._syncViewAt();
    this.toast(`Showing the drawing at ${what} on your screen`, 2500);
  }

  /** Zoom to scale shows what the zoom is now: true paper size, as if
   *  printed at a scale, or not to scale (and the zoom). */
  _syncViewAt() {
    const sel = this.viewAtSelect;
    if (!sel?.options.length || !this.pdfViewer || !this.doc) return;
    const zoom = this.pdfViewer.currentScale;
    let value = "";
    if (this.#screenPpi() && Number.isFinite(zoom)) {
      const t = this._trueZoom(), same = (z) => Math.abs(zoom / z - 1) < 0.002;
      const scale = this.#pageScale(this.pdfViewer.currentPageNumber || 1);
      if (same(t)) value = "true";
      else if (scale) {
        for (const o of sel.options) {
          const target = o.value.startsWith("s:") ? measure.ALL_SCALES[+o.value.slice(2)] : null;
          if (target && same(t * scale.ratio / target.ratio)) { value = o.value; break; }
        }
      }
    }
    sel.options[0].textContent = value || !Number.isFinite(zoom) ? "Not to scale" : `Not to scale (${Math.round(zoom * 100)}%)`;
    sel.value = value;
  }

  #syncZoomSelect() {
    if (this.pdfViewer) this.eventBus.dispatch("scalechanging", { source: this, scale: this.pdfViewer.currentScale, presetValue: this.pdfViewer.currentScaleValue });
  }

  /** Ask how big the screen's pixels really are: match a bank card, or give
   *  the screen's diagonal. Resolves true once calibrated. */
  async calibrateScreen(first = false) {
    const dpr = window.devicePixelRatio || 1;
    let cssPpi = (this.#screenPpi() || 96 * dpr) / dpr;
    const CARD_W = 3.370, CARD_H = 2.125;  // a bank card, in inches (85.6 × 54 mm)
    const card = el("div", { class: "rd-card" }, el("span", {}, "Bank card"));
    const ruler = el("div", { class: "rd-ruler", "aria-hidden": "true" });
    let rulerUnit = store.get("pdfm-ruler-unit", "in") === "cm" ? "cm" : "in";
    const marks = () => {
      const count = rulerUnit === "cm" ? 15 : 6;
      ruler.replaceChildren(...Array.from({ length: count + 1 }, (_, i) => el("i", { style: `left:${(i / count) * 100}%` }, el("b", {}, String(i)))),
        el("span", { style: `left:${50 / count}%` }, rulerUnit === "cm" ? "15 cm" : "6 inches"));
    };
    const unitBtn = (unit, label) => {
      const b = el("button", { type: "button", class: "rd-segbtn", "aria-pressed": String(rulerUnit === unit) }, label);
      b.addEventListener("click", () => {
        rulerUnit = unit;
        store.set("pdfm-ruler-unit", unit);
        for (const other of b.parentElement.children) other.setAttribute("aria-pressed", String(other === b));
        marks();
        show();
      });
      return b;
    };
    const units = el("div", { class: "rd-seg", role: "group", "aria-label": "Ruler" }, unitBtn("in", "Inches"), unitBtn("cm", "Centimetres"));
    marks();
    const slider = el("input", { type: "range", min: "40", max: "320", step: "0.25", "aria-label": "Card size" });
    const diagonal = el("input", { type: "number", min: "5", max: "100", step: "0.1", placeholder: "e.g. 24", "aria-label": "Screen diagonal in inches" });
    const show = () => {
      card.style.width = `${CARD_W * cssPpi}px`;
      card.style.height = `${CARD_H * cssPpi}px`;
      ruler.style.width = `${(rulerUnit === "cm" ? 15 / 2.54 : 6) * cssPpi}px`;
      slider.value = String(cssPpi);
    };
    slider.addEventListener("input", () => { cssPpi = +slider.value; diagonal.value = ""; show(); });
    diagonal.addEventListener("input", () => {
      const d = +diagonal.value, w = screen?.width, h = screen?.height;
      if (d >= 5 && w > 0 && h > 0) { cssPpi = Math.min(320, Math.max(40, Math.hypot(w, h) / d)); show(); }
    });
    show();
    const body = [
      el("p", {}, first ? "To show drawings at their real size, ZPDF needs to know how big your screen's pixels are. This is done once."
        : "Make true paper size match the real world on this screen."),
      el("p", {}, "Hold a ruler or a bank card against the screen and drag the slider until the ruler's marks, or the card's outline, match exactly (a ruler is the more exact):"),
      units, el("div", { class: "rd-cardbox" }, ruler, card), slider,
      el("p", { class: "rd-or" }, "Or type your screen's size (its diagonal, as sold):"),
      el("label", { class: "rd-diag" }, diagonal, "inches"),
    ];
    const answer = await this._dialog("Calibrate your screen", body, [["cancel", "Cancel"], ["ok", "Save", true]]);
    if (answer !== "ok" || !Number.isFinite(cssPpi)) return false;
    this.screenPpi = cssPpi * dpr;
    store.set("pdfm-screen-ppi", this.screenPpi);
    this.toast("Screen calibrated: true paper size now matches the real world.", 3000);
    if (this.zoomPreset === "true-size" && this.pdfViewer) this.pdfViewer.currentScale = this._trueZoom();
    return true;
  }

  /** Start measuring ("distance" or "area"), set the scale from a line of
   *  known length ("calibrate"), or stop (null). */
  measureTool(mode) {
    if (mode && !this.doc) return;
    if (!mode && !this.measureMode) return;
    if (mode) {
      if (this.textEditMode || (this.editMode && this.editMode !== "NONE")) this._setEditMode("NONE");
      this.closeAnnotate();
      if (this.scalebar.hidden) this.toggleScaleBar(true);
      if (this.container.classList.contains("hand")) this.toggleHand();
    }
    const page = this.draft?.page, aimPage = this.aim?.page;
    this.measureMode = mode;
    this.draft = null;
    this.aim = null;
    this.pick = null;
    this.pendingDrag = null;
    if (this.dragging) { this.dragging = null; this.container.classList.remove("rd-dragging"); }
    this.container.style.cursor = "";
    if (page) this._drawMeasures(page);
    if (aimPage && aimPage !== page) this._drawMeasures(aimPage);
    if (mode) { this._geometry(this.pdfViewer.currentPageNumber || 1); this._refreshScale(true); }  // start reading the lines and the scale now
    this.root.classList.toggle("rd-measuring", !!mode);
    this.distanceBtn.setAttribute("aria-pressed", String(mode === "distance"));
    this.areaBtn.setAttribute("aria-pressed", String(mode === "area"));
    this.pathBtn.setAttribute("aria-pressed", String(mode === "path"));
    for (const btn of [this.rectBtn, this.circleBtn, this.cutoutBtn, this.countBtn, this.angleBtn]) btn.setAttribute("aria-pressed", String(mode === btn.dataset.measure));
    this.countTarget = null;
    if (!mode) this.selected = null;
    this.fromDimensionBtn.setAttribute("aria-pressed", String(mode === "calibrate"));
    this.scaleRoom.fit();
    if (mode === "path") this.toast("Click along the run of lines; Enter, a double-click or Path again for the total. Backspace takes back a point.", 5000);
    else if (mode === "circle") this.toast("Click the centre of the circle, then a point on its edge.", 5000);
    else if (mode === "count") this.toast("Click each thing to count it; each gets a number. Enter (or Count again) starts a new count, e.g. for another kind of fixture.", 6000);
    else if (mode === "cutout") this.toast("Click the corners of the opening inside an area, then the first corner again (or Enter): it's taken off that area.", 6000);
    else if (mode === "angle") this.toast("Click a point on one line, then the corner, then a point on the other line.", 5000);
    else if (mode === "calibrate") this.toast("Click both ends of a line whose real length you know, such as a dimension's extension lines. Clicks snap to the drawing's lines.", 6000);
    else if (mode && this.activeTab.checked?.get(this.pdfViewer.currentPageNumber || 1)) this.#sayChecked(this.pdfViewer.currentPageNumber || 1);  // (else once it is)
  }

  clearMeasures() {
    if (this.activeTab?.measures?.length) this.#rememberMeasures();
    if (this.activeTab) this.activeTab.measures = [];
    this.selected = null;
    this.draft = null;
    this._drawAllMeasures();
  }

  /** Snap ``pdf`` onto nearby vector geometry on page ``n``, returning full
   *  snap details ``{ pdf, snapped, segs, cands }`` for markup & edit tools. */
  _snapPoint(n, pdf, viewScale, { from = null, ortho = null, altKey = false } = {}) {
    if (!this.snapEnabled || altKey) return { pdf, snapped: null, segs: null, cands: [] };
    try {
      const cands = this._geometry(n)?.candidates(pdf, SNAP_PX / viewScale, { from, ortho, enabled: this.snapFilters }) || [];
      const c = cands[0];
      if (c && Number.isFinite(c.x) && Number.isFinite(c.y)) return { pdf: [c.x, c.y], snapped: c.kind, segs: c.segs, cands, doubt: snap.doubt(cands, 0, DOUBT_PX / viewScale) };
    } catch (err) { /* ignore snap errors */ }
    return { pdf, snapped: null, segs: null, cands: [] };
  }

  /** For vector markup tools (annotate.js / markedit.js): ``pdf`` moved onto
   *  the drawing's lines near it; unchanged if snapping is off or nothing near. */
  _snapNear(n, pdf, viewScale, opts = {}) {
    return this._snapPoint(n, pdf, viewScale, opts).pdf;
  }

  /** Show or clear the vector snap indicator while placing/dragging a shape. */
  _setShapeAim(aim) {
    const prev = this.shapeAim?.page;
    this.shapeAim = aim || null;
    const next = this.shapeAim?.page;
    if (prev && prev !== next) this._drawMeasures(prev);
    if (next) this._drawMeasures(next);
  }

  /** How finely to round with ``scale``, as chosen ("": automatic, by the scale). */
  #round(scale) { return this.rounds[measure.roundKind(this.units, scale?.units)] || ""; }

  /** The same for "±" and the like: no finer than the file holds. */
  #roundOff(scale, n) {
    const steps = measure.roundings(this.units, scale?.units), id = measure.finest(scale, this.#fileGrid(n));
    return this.#round(scale) || (steps.some(([v]) => v === id) ? id : "");
  }

  /** What is measured on page ``n``, in points: with automatic rounding, the
   *  roundest that the file's own points allow (see measure.fit). */
  #sizes(n, scale) {
    const uu = this.pdfViewer.getPageView(n - 1)?.pdfPage?.userUnit || 1, grid = this.#round(scale) ? 0 : this.#fileGrid(n);
    // (On a stretched sheet an arc isn't one any more: it's measured along short lines.)
    if (scale?.tall) {
      const even = (pts, bent, closed) => measure.evened(bent?.some(Boolean) ? bends.flatten(pts, bent, closed, Math.PI / 180) : pts, scale), plain = this.#sizes(n, { ...scale, tall: undefined });
      return {
        length: plain.length,
        path: (pts, bent = null) => plain.path(even(pts, bent, false)),
        around: (pts, bent = null) => plain.around(even(pts, bent, true)),
        area: (pts, holes = [], bent = null, holesBent = []) => plain.area(even(pts, bent, true), holes.map((h, i) => even(h, holesBent[i], true))),
        circle: (pts) => plain.circle(even(pts)),
      };
    }
    return {
      length: (points) => measure.fit(points * uu, scale, grid),
      path: (pts, bent = null) => measure.fitPath(pts, scale, grid, uu, false, bent),
      around: (pts, bent = null) => measure.fitPath(pts, scale, grid, uu, true, bent),
      area: (pts, holes = [], bent = null, holesBent = []) => measure.fitArea(pts, holes, scale, grid, uu, bent, holesBent),
      circle: (pts) => { const d = measure.fit(measure.distance(pts[0], pts[1]) * 2 * uu, scale, grid); return { radius: d / 2, diameter: d, area: Math.PI * d * d / 4 }; },
    };
  }

  /** How far apart the file's own points are on page ``n``, in points (0: too
   *  fine to matter). Kept with the measurements, for when the page's lines
   *  haven't been read (yet). */
  #fileGrid(n) {
    const tab = this.activeTab, uu = this.pdfViewer?.getPageView(n - 1)?.pdfPage?.userUnit || 1;
    return (tab?.geometry?.get(n)?.step ?? tab?.measures?.find((m) => m.page === n && m.grid > 0)?.grid ?? 0) * uu;
  }

  /** The real length between two points of page ``n`` as the Scale bar
   *  says it, and the sheet's scale (null: none set, the length is in
   *  inches on paper). */
  _dimensionOf(n, a, b, own = undefined) {
    const scale = own === undefined ? this.#scaleAt(n, a) : own;   // (``own``: the scale a dimension was drawn with)
    const length = this.#sizes(n, scale).path([a, b]);
    return { value: scale ? measure.formatLength(length, scale, this.units, this.#round(scale)) : `${(length / 72).toFixed(2)} in`, scale };
  }

  /** The lines of page ``n`` (see snap.js), read from the file the first
   *  time they're needed; null while they're being read. */
  _geometry(n) {
    const tab = this.activeTab, doc = this.doc;
    if (!tab || !doc) return null;
    tab.geometry ||= new Map();
    const have = tab.geometry.get(n);
    if (have !== undefined) {
      if (have) { tab.geometry.delete(n); tab.geometry.set(n, have); }  // most recently used, kept longest
      return have || null;
    }
    tab.geometry.set(n, false);  // being read
    const done = (geometry, why) => {
      if (doc !== this.doc) return;
      geometry?.setVisibility?.(this._layerVisibility());  // only the layers shown (layers.js)
      tab.geometry.set(n, geometry);

      // Lines of pages long left are let go of; the ones being read stay.
      for (const [page, g] of tab.geometry) {
        if (tab.geometry.size <= GEOMETRY_PAGES) break;
        if (g && page !== n) tab.geometry.delete(page);
      }
      if (this.measureMode && this.pdfViewer.currentPageNumber === n && !tab.noLinesHinted) {
        let hint = null;
        if (why) hint = "This sheet's lines couldn't be read, so points go exactly where you click: zoom in close.";
        else if (geometry.scan) hint = "This sheet is a scan. Its lines were read from the picture, so points snap to them.";
        else if (!geometry.count) hint = "This sheet has no line work to snap to: points go exactly where you click, so zoom in close.";
        else if (geometry.truncated) hint = "This sheet has more lines than can be read; snapping covers the first part of it.";
        if (hint) { tab.noLinesHinted = true; this.toast(hint, 6000); }
      }
      if (this.draft?.page === n || this.aim?.page === n) this._drawMeasures(n);
      this.#checkScale(n);
      if (geometry?.step && !this.measPanel.hidden) this.#renderMeasPanel();  // (which says how exact the file is)
    };
    snapReady
      .then(() => { if (!snap) throw new Error("snapping unavailable"); return doc.getPage(n); })
      .then((page) => page.getOperatorList({ annotationMode: pdfjs.AnnotationMode.DISABLE })
        .then((ops) => snap.buildFromOperatorList(ops, pdfjs.OPS, page.view))
        .then((geometry) => (geometry.picture >= 0.5 && geometry.count <= FEW_LINES ? this.#withScan(tab, n, geometry) : geometry))
        .finally(() => { try { page.cleanup?.(); } catch (_) {} }))
      .then((geometry) => done(geometry, null), (e) => done(null, e));
    return null;
  }

  /** Where a pointer event is on a page: its number, its view and the point
   *  on the page, in PDF units and on screen (relative to the page). While
   *  measuring, the point snaps to the drawing's lines (Alt: no snapping):
   *  ``choices`` says how many points there were to snap to there, and Tab
   *  picks the next one. With a point to go on from (``from``, else the last
   *  one placed), Shift keeps the line at a multiple of 45° and Straight
   *  only at a multiple of 90°. ``snapped`` says what it landed on, ``segs``
   *  the lines of the drawing it's on, ``doubt`` that another point was as
   *  likely (snap.js; not once it's picked with Tab), and ``acc`` how exact
   *  the point is: [how far off it may be, how many points there were: 0 for
   *  one placed freely]. */
  #pageAt(e, only = null, from = undefined) {
    const pageEl = e.target.closest?.(".page");
    const n = Number(pageEl?.dataset.pageNumber);
    if (!n || (only && n !== only)) return null;
    const view = this.pdfViewer.getPageView(n - 1);
    if (!view?.div || !view.viewport) return null;
    const box = view.div.getBoundingClientRect();
    const x = e.clientX - box.left - view.div.clientLeft, y = e.clientY - box.top - view.div.clientTop;
    const raw = view.viewport.convertToPdfPoint(x, y);
    if (!Number.isFinite(raw[0]) || !Number.isFinite(raw[1])) return null;
    let pdf = raw;
    if (from === undefined) {
      const pts = this.draft?.page === n ? this.draft.pts : null;
      from = pts?.length ? pts.at(-1) : null;
    }
    let ortho = null;
    const step = e.shiftKey ? Math.PI / 4 : this.straightOnly ? Math.PI / 2 : 0;
    if (step && from) {  // keep it straight
      ortho = Math.round(Math.atan2(pdf[1] - from[1], pdf[0] - from[0]) / step) * step;
      const len = Math.hypot(pdf[0] - from[0], pdf[1] - from[1]);
      pdf = [from[0] + len * Math.cos(ortho), from[1] + len * Math.sin(ortho)];
    }
    let snapped = null, segs = null, cands = [], index = 0, doubt = null, acc = [FREE_PX / view.viewport.scale, 0];
    if (this.measureMode && this.snapEnabled && !e.altKey) {
      try {
        const geometry = this._geometry(n);
        cands = geometry?.candidates(pdf, SNAP_PX / view.viewport.scale, { from, ortho, enabled: this.snapFilters }) || [];
        // Measuring from a point to itself says nothing: the other points there are meant.
        if (from && !["area", "path", "cutout"].includes(this.draft?.kind || this.dragging?.m.kind) && cands.some((c) => samePoint([c.x, c.y], from))) {
          const others = cands.filter((c) => !samePoint([c.x, c.y], from)
            && !(c.kind === "on" && geometry.within(c.segs[0], from)));
          if (others.length) cands = others;
        }
        if (cands.length) {
          const kept = this.pick && this.pick.page === n && Math.hypot(e.clientX - this.pick.x, e.clientY - this.pick.y) < 6;
          index = kept ? ((this.pick.index % cands.length) + cands.length) % cands.length : 0;
          const c = cands[index];
          if (Number.isFinite(c.x) && Number.isFinite(c.y)) {
            pdf = [c.x, c.y]; snapped = c.kind; segs = c.segs;
            doubt = kept ? null : snap.doubt(cands, index, DOUBT_PX / view.viewport.scale);
            acc = [Math.max(c.err || 0, doubt?.gap || 0), doubt?.n || 1];
          }
        }
      } catch (err) {
        // Snapping failing must never stop a measurement: the point stays where it was clicked.
        this.activeTab.geometry?.set(n, null);
        cands = [];
      }
    }
    return { page: n, view, x, y, raw, pdf, snapped, segs, cands, index, doubt, acc };
  }

  /** Where an area's label goes: well inside it. */
  #labelAt(pts, holes = [], bent = null) {
    const flat = (ring, line) => (line ? bends.flatten(ring, line, true, Math.PI / 12).map(([x, y]) => [x, y]) : ring);
    return measure.labelPoint(flat(pts, bent?.line), holes.map((h, i) => flat(h, bent?.holes[i])));
  }

  /** Keep with a measurement (or one being made) how exact a point of it is
   *  (``acc``, see #pageAt). By the point's own place, so points can come, go
   *  and move without keeping count of which is which. */
  #noteAcc(m, p, acc) {
    if (acc) (m.acc ||= []).push([p[0], p[1], ...acc]);
    if (m.acc?.length > 8) {  // let go of points that moved on
      const all = [m.pts, ...(m.holes || [])].flat();
      m.acc = m.acc.filter(([x, y], i) => i === m.acc.length - 1 || all.some((q) => q[0] === x && q[1] === y));
    }
  }

  /** How the lines of measurement ``m`` bend: { line, holes }, for its points
   *  and for each of its cut-outs (see bends.js; null: all straight). */
  #bendsOf(m) {
    if (!m.arcs?.length || (m.kind !== "path" && m.kind !== "area")) return { line: null, holes: [] };
    return { line: bends.bendsOf(m.arcs, m.pts, m.kind === "area"), holes: (m.holes || []).map((h) => bends.bendsOf(m.arcs, h, true)) };
  }

  /** Work out how some lines of measurement ``m`` go, after a point of it came,
   *  went or moved: along the drawing's circles and arcs, or straight.
   *  ``lines``: the numbers of the points of ``ring`` they start from. */
  #followCurves(m, ring, lines, closed = m.kind !== "path") {
    if (!["area", "path", "cutout"].includes(m.kind)) return;
    if (ring.length < 3) closed = false;
    const n = ring.length, count = closed ? n : n - 1;
    const which = [...new Set(lines.map((k) => (closed ? (k + n) % n : k)))].filter((k) => k >= 0 && k < count);
    const next = (k) => [ring[k], ring[(k + 1) % n]];
    // What is kept: the lines there still are, but for these.
    const all = [m.pts, ...(m.holes || [])].flatMap((r) => r.map((p, k) => [p, r[(k + 1) % r.length], r === ring && which.includes(k)]));
    m.arcs = (m.arcs || []).filter((arc) => {
      const there = all.filter(([a, b]) => bends.bendOf([arc], a, b) !== undefined);
      return there.length && !there.some(([, , anew]) => anew);
    });
    let geometry = null;
    try { geometry = this.curvesOn ? this._geometry(m.page) : null; } catch (err) { /* straight, then */ }
    if (!geometry) return;
    for (const k of which) {
      const beside = [k - 1, k + 1].map((j) => (closed ? (j + n) % n : j)).filter((j) => j >= 0 && j < count && j !== k).flatMap((j) => {
        const bend = bends.bendOf(m.arcs, ...next(j));
        return bend ? [{ ...bends.circleOf(...next(j), bend), way: Math.sign(bend) }] : [];
      });
      const [a, b] = next(k), bend = bends.follow(geometry, a, b, beside);
      if (bend) m.arcs.push([a[0], a[1], b[0], b[1], bend]);
    }
  }

  #accOf(m, p) { return p && m.acc?.findLast(([x, y]) => x === p[0] && y === p[1])?.slice(2) || null; }

  /** How far off measurement ``m`` may be: { text, doubt, free }: "±12 mm"
   *  ("" when it's less than what is shown), the point that may have been
   *  another ({ p, n, gap }) and whether a point was placed freely. Null for a
   *  measurement from before this was kept. */
  #accuracy(m, scale = this.#scaleAt(m.page, m.pts?.[0])) {
    const offs = (list) => list.map((p) => this.#accOf(m, p)?.[0] ?? null);
    const uu = this.pdfViewer.getPageView(m.page - 1)?.pdfPage?.userUnit || 1, round = this.#roundOff(scale, m.page);
    const bent = this.#bendsOf(m), worst = m.acc && measure.spread(m.kind, m.pts, offs(m.pts), m.holes || [], (m.holes || []).map(offs), bent.line, bent.holes);
    if (!Number.isFinite(worst)) return null;
    const text = m.kind === "area" ? measure.formatOffArea(worst * uu * uu, scale, this.units, round)
      : m.kind === "angle" ? (worst >= 0.06 ? `±${worst.toFixed(1)}°` : "") : measure.formatOff(worst * uu, scale, this.units, round);
    const points = [m.pts, ...(m.holes || [])].flat().map((p) => ({ p, acc: this.#accOf(m, p) }));
    const other = text ? points.filter(({ acc }) => acc[1] > 1).sort((a, b) => b.acc[0] - a.acc[0])[0] : null;
    return { text, doubt: other ? { p: other.p, n: other.acc[1], gap: other.acc[0] } : null, free: points.some(({ acc }) => acc[1] === 0) };
  }

  /** The measurement under the pointer: a point of it to move (``index``),
   *  or the whole of it (``index`` null: its line, edges or label). */
  #hitMeasure(e) {
    const pageEl = e.target.closest?.(".page");
    const n = Number(pageEl?.dataset.pageNumber);
    const items = (this.activeTab?.measures || []).filter((m) => m.page === n);
    if (!n || !items.length) return null;
    const view = this.pdfViewer.getPageView(n - 1);
    if (!view?.div || !view.viewport) return null;
    const box = view.div.getBoundingClientRect();
    const x = e.clientX - box.left - view.div.clientLeft, y = e.clientY - box.top - view.div.clientTop;
    const toScreen = (pts) => pts.map((p) => view.viewport.convertToViewportPoint(...p));
    for (let k = items.length - 1; k >= 0; k--) {
      const m = items[k], pts = toScreen(m.pts);
      const i = pts.findIndex(([px, py]) => Math.hypot(px - x, py - y) <= 8);
      if (i >= 0) return { m, index: i, hole: null, page: n };
      if (m.holes?.length) {
        for (let hi = m.holes.length - 1; hi >= 0; hi--) {
          const hpts = toScreen(m.holes[hi]);
          const vi = hpts.findIndex(([px, py]) => Math.hypot(px - x, py - y) <= 8);
          if (vi >= 0) return { m, index: vi, hole: hi, page: n };
        }
      }
    }
    const toSegment = ([ax, ay], [bx, by]) => {
      const dx = bx - ax, dy = by - ay, len2 = dx * dx + dy * dy;
      const t = len2 ? Math.max(0, Math.min(1, ((x - ax) * dx + (y - ay) * dy) / len2)) : 0;
      return Math.hypot(ax + t * dx - x, ay + t * dy - y);
    };
    const edgesOf = (ring, bent, closed) => {  // [from, to, the number of the line], a bent one in pieces
      const flat = bends.flatten(ring, bent, closed), on = toScreen(flat.map(([px, py]) => [px, py]));
      return on.slice(closed ? 0 : 1).map((p, i) => (closed ? [p, on[(i + 1) % on.length], flat[i][2]] : [on[i], p, flat[i][2]]));
    };
    for (let k = items.length - 1; k >= 0; k--) {
      const m = items[k], pts = toScreen(m.pts);
      if (m.kind === "circle" && pts.length >= 2) {
        const r = Math.hypot(pts[1][0] - pts[0][0], pts[1][1] - pts[0][1]);
        const d = Math.hypot(x - pts[0][0], y - pts[0][1]);
        if (Math.abs(d - r) <= 6 || toSegment(pts[0], pts[1]) <= 5) return { m, index: null, hole: null, page: n };
      } else {
        const bent = this.#bendsOf(m), edges = m.kind === "count" ? [] : edgesOf(m.pts, bent.line, m.kind === "area");
        const edgeHit = edges.find(([a, b]) => toSegment(a, b) <= 5);
        if (edgeHit) return { m, index: null, hole: null, edgeIndex: edgeHit[2], page: n };
        if (m.holes?.length) {
          for (let hi = 0; hi < m.holes.length; hi++) {
            const hh = edgesOf(m.holes[hi], bent.holes[hi], true).find(([a, b]) => toSegment(a, b) <= 5);
            if (hh) return { m, index: null, hole: hi, edgeIndex: hh[2], page: n };
          }
        }
      }
      const label = this.labelBoxes?.get(m.id);
      if (label && x >= label.x && x <= label.x + label.width && y >= label.y && y <= label.y + label.height) return { m, index: null, hole: null, page: n };
    }
    return null;
  }

  _measureDown(e) {
    if (!this.measureMode || e.button !== 0) return;
    // On a measurement already made: drag it (or a point of it) to move it;
    // Shift+click or double-click an area/path edge inserts a vertex.
    if (!this.draft && this.measureMode !== "calibrate") {
      const hit = this.#hitMeasure(e);
      if (hit) {
        if (hit.index === null && hit.edgeIndex !== undefined && (e.shiftKey || e.detail === 2)
          && (hit.m.kind === "area" || hit.m.kind === "path")) {
          const at = this.#pageAt(e, hit.page, null);
          if (at) {
            e.preventDefault();
            e.stopPropagation();
            this.#rememberMeasures();
            const ring = hit.hole !== null && hit.hole !== undefined ? hit.m.holes[hit.hole] : hit.m.pts;
            ring.splice(hit.edgeIndex + 1, 0, at.pdf);
            if (hit.m.acc) this.#noteAcc(hit.m, at.pdf, at.acc);
            this.#followCurves(hit.m, ring, [hit.edgeIndex, hit.edgeIndex + 1]);
            this.selected = { id: hit.m.id, index: hit.edgeIndex + 1, hole: hit.hole ?? null };
            this._drawMeasures(hit.page);
            this.#renderMeasPanel();
            return;
          }
        }
        this.selected = { id: hit.m.id, index: hit.index, hole: hit.hole ?? null };
        e.preventDefault();
        e.stopPropagation();
        const at = this.#pageAt(e, hit.page, null);
        this.pendingDrag = { hit, x: e.clientX, y: e.clientY, start: at?.raw,
          event: { target: e.target, clientX: e.clientX, clientY: e.clientY, shiftKey: e.shiftKey, altKey: e.altKey, button: 0,
            preventDefault() {}, stopPropagation() {} } };
        return;
      }
    }
    this.#measureClick(e);
  }

  #measureClick(e) {
    const at = this.#pageAt(e, this.draft?.page);
    if (!at) return;
    e.preventDefault();
    e.stopPropagation();
    const last = this.lastDown, now = performance.now();  // (an accidental double-click isn't a second point)
    this.lastDown = { x: e.clientX, y: e.clientY, at: now };
    const twice = last && now - last.at < 350 && Math.hypot(e.clientX - last.x, e.clientY - last.y) < 4;
    if (this.measureMode === "count") { this.#countAt(at); return; }
    if (!this.draft) {
      this.draft = { page: at.page, kind: this.measureMode, pts: [at.pdf], hover: null };
      this.#noteAcc(this.draft, at.pdf, at.acc);
      this._drawMeasures(at.page);
      return;
    }
    const d = this.draft;
    if (!["area", "path", "cutout"].includes(d.kind)) {
      if (twice) return;
      if (samePoint(at.pdf, d.pts.at(-1))) { this.toast("That's the point you started from. If the other one is right beside it, zoom in to tell them apart.", 5000); return; }
    }
    if (d.kind === "angle" && d.pts.length < 2) { d.pts.push(at.pdf); this.#noteAcc(d, at.pdf, at.acc); this._drawMeasures(at.page); return; }
    if (d.kind === "area" || d.kind === "path" || d.kind === "cutout") {
      const screen = (p) => at.view.viewport.convertToViewportPoint(...p);
      const [fx, fy] = screen(d.pts[0]), [lx, ly] = screen(d.pts.at(-1));
      const closed = d.kind !== "path";
      // (Another corner of the drawing right beside the first one isn't the first one.)
      const other = at.snapped && at.snapped !== "on" && this.#accOf(d, d.pts[0])?.[1] && !samePoint(at.pdf, d.pts[0]);
      const nearFirst = closed && d.pts.length >= 3 && Math.hypot(at.x - fx, at.y - fy) < 9 && !other;
      const onLast = Math.hypot(at.x - lx, at.y - ly) < 4;  // the second click of a double-click
      if (nearFirst || (onLast && d.pts.length >= (closed ? 3 : 2))) { this.#finishMeasure(); return; }
      if (!onLast) {
        d.pts.push(at.pdf);
        this.#noteAcc(d, at.pdf, at.acc);
        this.#followCurves(d, d.pts, [d.pts.length - 2, d.pts.length - 1]);
      }
      this._drawMeasures(at.page);
      return;
    }
    d.pts.push(at.pdf);
    this.#noteAcc(d, at.pdf, at.acc);
    this.#finishMeasure();
  }

  _measureMove(e) {
    if (!this.measureMode) return;
    this.lastMove = e;
    if (this.pick && Math.hypot(e.clientX - this.pick.x, e.clientY - this.pick.y) >= 6) this.pick = null;
    if (this.pendingDrag && Math.hypot(e.clientX - this.pendingDrag.x, e.clientY - this.pendingDrag.y) > 3) {
      const { hit, start } = this.pendingDrag;
      this.pendingDrag = null;
      this.#rememberMeasures();
      this.dragging = { ...hit, start, orig: hit.m.pts.map((p) => [...p]), origHoles: hit.m.holes?.map((h) => h.map((p) => [...p])), origAcc: hit.m.acc?.map((a) => [...a]), origArcs: hit.m.arcs?.map((a) => [...a]) };
      this.container.classList.add("rd-dragging");
    }
    if (this.pendingDrag) return;
    if (this.dragging) { this.#dragMeasure(e); return; }
    const at = this.#pageAt(e, this.draft?.page);
    const before = this.aim?.page;
    this.aim = at ? { page: at.page, x: at.x, y: at.y, raw: at.raw, pdf: at.pdf, snapped: at.snapped, segs: at.segs, cands: at.cands, index: at.index, doubt: at.doubt } : null;
    if (this.draft && at) this.draft.hover = at.pdf;
    if (!this.draft) {
      const hit = at && this.measureMode !== "calibrate" ? this.#hitMeasure(e) : null;
      this.container.style.cursor = hit ? (hit.index === null ? "grab" : "move") : "";
    }
    if (this.moveFrame) return;
    this.moveFrame = requestAnimationFrame(() => {
      this.moveFrame = null;
      const n = this.aim?.page || this.draft?.page;
      if (n) this._drawMeasures(n);
      if (before && before !== n) this._drawMeasures(before);
    });
  }

  /** Move a measurement, or one of its points (including cut-out hole vertices), with the pointer. */
  #dragMeasure(e) {
    const g = this.dragging, m = g.m;
    if (g.index === null) {  // the whole of it: by how far the pointer went
      const at = this.#pageAt(e, g.page, null);
      if (!at || !g.start) return;
      const dx = at.raw[0] - g.start[0], dy = at.raw[1] - g.start[1];
      m.pts = g.orig.map(([x, y]) => [x + dx, y + dy]);
      if (g.origHoles) m.holes = g.origHoles.map((h) => h.map(([x, y]) => [x + dx, y + dy]));
      if (g.origAcc) m.acc = g.origAcc.map(([x, y, ...acc]) => [x + dx, y + dy, ...acc]);
      if (g.origArcs) m.arcs = g.origArcs.map(([x1, y1, x2, y2, bend]) => [x1 + dx, y1 + dy, x2 + dx, y2 + dy, bend]);
      this.aim = null;
    } else if (g.hole !== null && g.hole !== undefined && m.holes?.[g.hole]) {
      const ring = m.holes[g.hole];
      const other = ring[(g.index + ring.length - 1) % ring.length];
      const at = this.#pageAt(e, g.page, other);
      if (!at) return;
      ring[g.index] = at.pdf;
      if (m.acc) this.#noteAcc(m, at.pdf, at.acc);
      this.#followCurves(m, ring, [g.index - 1, g.index]);
      this.aim = { page: at.page, x: at.x, y: at.y, raw: at.raw, pdf: at.pdf, snapped: at.snapped, segs: at.segs, cands: at.cands, index: at.index, doubt: at.doubt };
    } else {  // one point: it snaps, kept straight from its neighbour with Shift or Straight only
      const other = m.kind === "area" ? m.pts[(g.index + m.pts.length - 1) % m.pts.length]
        : m.kind === "path" ? m.pts[g.index ? g.index - 1 : 1]
        : m.kind === "angle" ? m.pts[g.index === 1 ? 0 : 1]
        : m.kind === "count" ? null : m.pts[1 - g.index];
      const at = this.#pageAt(e, g.page, other);
      if (!at) return;
      m.pts[g.index] = at.pdf;
      if (m.acc) this.#noteAcc(m, at.pdf, at.acc);
      this.#followCurves(m, m.pts, [g.index - 1, g.index]);
      this.aim = { page: at.page, x: at.x, y: at.y, raw: at.raw, pdf: at.pdf, snapped: at.snapped, segs: at.segs, cands: at.cands, index: at.index, doubt: at.doubt };
    }
    if (this.moveFrame) return;
    this.moveFrame = requestAnimationFrame(() => { this.moveFrame = null; this._drawMeasures(g.page); this.#renderMeasPanel(); });
  }

  _measureUp() {
    if (this.pendingDrag) {  // pressed on a measurement without moving: an ordinary click
      const { event } = this.pendingDrag;
      this.pendingDrag = null;
      this.#measureClick(event);
      return;
    }
    if (!this.dragging) return;
    const page = this.dragging.page;
    this.dragging = null;
    this.aim = null;
    this.container.classList.remove("rd-dragging");
    this._drawMeasures(page);
    this.#renderMeasPanel();
  }

  async #finishMeasure() {
    const d = this.draft;
    this.draft = null;
    if (!d) return;
    if (d.kind === "calibrate") { this._drawMeasures(d.page); await this.#scaleFromLine(d); return; }
    const least = { area: 3, cutout: 3, angle: 3 }[d.kind] || 2;
    if (d.pts.length < least) { this._drawMeasures(d.page); return; }
    const tab = this.activeTab;
    tab.measures ||= [];
    if (d.kind === "cutout") { this.#addCutout(d); return; }
    const rect = d.kind === "rect";
    if (rect) {  // two corners on one line are no rectangle
      const view = this.pdfViewer.getPageView(d.page - 1)?.viewport;
      const [ax, ay] = view.convertToViewportPoint(...d.pts[0]), [bx, by] = view.convertToViewportPoint(...d.pts[1]);
      if (Math.abs(bx - ax) < 3 || Math.abs(by - ay) < 3) { this._drawMeasures(d.page); this.toast("Click two opposite corners of the rectangle.", 3000); return; }
    }
    this.#rememberMeasures();
    const m = { id: ++measureSeq, page: d.page, kind: rect ? "area" : d.kind, pts: rect ? measure.rectangle(d.pts[0], d.pts[1]) : d.pts, acc: d.acc };
    if (rect && d.acc) {  // each corner goes by both clicks
      const [a, b] = d.pts.map((p) => this.#accOf(d, p));
      m.acc = m.pts.map((p) => [...p, Math.max(a[0], b[0]), Math.min(a[1], b[1]) && Math.max(a[1], b[1])]);
    }
    if (d.arcs?.length && !rect) m.arcs = d.arcs;
    const grid = tab.geometry?.get(d.page)?.step;
    if (grid) m.grid = grid;
    if (tab.measureGroup) m.group = tab.measureGroup;
    tab.measures.push(m);
    this.selected = { id: m.id, index: m.pts.length - 1 };  // the arrow keys nudge the last point
    this._drawMeasures(d.page);
    // The list opens with the first measurement, unless it was closed before.
    if (this.measPanel.hidden && !store.get("pdfm-measure-list-closed", false)) this._toggleMeasPanel(true, false);
    else this.#renderMeasPanel();
  }

  /** Count mode: a click adds a numbered mark to the count being made on
   *  this page (a new count after Enter, or on another page). */
  #countAt(at) {
    const tab = this.activeTab;
    tab.measures ||= [];
    this.#rememberMeasures();
    let m = tab.measures.find((x) => x.id === this.countTarget && x.page === at.page);
    if (!m) {
      m = { id: ++measureSeq, page: at.page, kind: "count", pts: [] };
      if (tab.measureGroup) m.group = tab.measureGroup;
      tab.measures.push(m);
      this.countTarget = m.id;
    }
    m.pts.push(at.pdf);
    this.selected = { id: m.id, index: m.pts.length - 1 };
    this._drawMeasures(at.page);
    if (this.measPanel.hidden && !store.get("pdfm-measure-list-closed", false)) this._toggleMeasPanel(true, false);
    else this.#renderMeasPanel();
  }

  /** A cut-out (``d``, just drawn) comes off the area it's drawn in. */
  #addCutout(d) {
    const tab = this.activeTab, middle = measure.centre(bends.flatten(d.pts, bends.bendsOf(d.arcs, d.pts, true), true));
    const area = [...tab.measures].reverse().find((m) => m.page === d.page && m.kind === "area" && measure.inside(middle, bends.flatten(m.pts, this.#bendsOf(m).line, true)));
    if (!area) {
      this._drawMeasures(d.page);
      this.toast("Draw the cut-out inside an area you've measured: it's taken off that area.", 5000);
      return;
    }
    this.#rememberMeasures();
    (area.holes ||= []).push(d.pts);
    if (area.acc) area.acc.push(...(d.acc || []));
    if (d.arcs?.length) (area.arcs ||= []).push(...d.arcs);
    this.selected = { id: area.id, index: null };
    this._drawMeasures(d.page);
    this.#renderMeasPanel();
  }

  /** Set the scale from a line of known length (``d``, just drawn): ask how
   *  long it really is, show what scale that makes and the standard scale
   *  it matches, and set it for this sheet or every sheet. */
  async #scaleFromLine(d) {
    const uu = this.pdfViewer.getPageView(d.page - 1).pdfPage?.userUnit || 1, length = measure.distance(d.pts[0], d.pts[1]) * uu;
    if (length < 1) return;
    const current = this.#pageScale(d.page), run = [(d.pts[1][0] - d.pts[0][0]) * uu, (d.pts[1][1] - d.pts[0][1]) * uu];
    const before = this.activeTab.scales?.[d.page]?.by || [];  // the lines it was set from, for a sheet that is stretched
    const units = current?.units || "ft";
    const name = (scale) => (scale.custom ? scale.label.replace(/^Set from (?:a|two) dimensions? \((.*)\)$/, "≈ $1") : scale.label);
    const now = el("p", { class: "rd-now" }, current
      ? `At the current scale (${name(current)}), that line measures ${measure.formatLength(measure.distance(...measure.evened([[0, 0], run], current)), current, this.units, this.#round(current))}.`
      : `On the paper, that line is ${(length / 72).toFixed(3)} in long.`);
    const accs = d.pts.map((p) => this.#accOf(d, p)), loose = accs.reduce((sum, a) => sum + (a && a[1] !== 1 ? a[0] : 0), 0) * uu / length;
    const warn = loose > 0.0005 ? el("p", { class: "rd-warn" }, `${accs.some((a) => a?.[1] > 1) ? "More than one point was close to where you clicked" : "An end was placed by hand"}, so the scale may be ${(loose * 100).toFixed(loose < 0.01 ? 2 : 1)}% off, and every length with it. To be exact, cancel, zoom in and click again; a longer line helps too.`) : null;
    const input = el("input", { type: "text", placeholder: units === "m" ? "e.g. 3.6 m or 3600 mm" : "e.g. 12'-6\" or 3.6 m", "aria-label": "Real length", autocomplete: "off" });
    const error = el("div", { class: "err", role: "alert", hidden: true }, "Type a length such as 12'-6\", 150\", 3.6 m or 3600 mm.");
    const result = el("div", { class: "rd-scaleresult", hidden: true });
    const radio = (group, value, label, checked) => el("label", { class: "rd-radio" },
      el("input", { type: "radio", name: group, value, checked: checked || null }), el("span", {}, label));
    const scope = el("fieldset", { class: "rd-scope" }, el("legend", {}, "Use it for"),
      radio("rd-scope", "page", `This sheet (page ${this.labels?.[d.page - 1] || d.page})`, true),
      radio("rd-scope", "all", `Every sheet in this document (${this.doc.numPages})`));
    let pick = null;  // what the typed length makes: { exact, near }
    const update = () => {
      error.hidden = true;
      const real = measure.parseLength(input.value, units);
      const ratio = real ? real.inches / (length / 72) : NaN;
      if (!real || !(ratio >= 0.05 && ratio <= 20000)) { pick = null; result.hidden = true; return; }
      const exact = measure.scaleFrom(length, real), near = measure.nearestScale(ratio, real.units);
      pick = { exact, near: near && near.off < 0.03 ? near : null, by: [...run, real.inches], both: null };
      const two = before.map((by) => measure.scaleOfTwo(by, pick.by)).find(Boolean), more = two && Math.abs(two.tall - 1);
      if (more > Math.max(0.001, loose) && more < 0.15) pick.both = this.#stretched(d.page, two, real.units);
      if (pick.both) {
        result.replaceChildren(el("p", {}, `Together with the one you set before, this shows that the sheet is ${(more * 100).toFixed(more < 0.01 ? 2 : 1)}% longer one way than the other, as copies and scans often are:`),
          radio("rd-which", "both", `keep both: each length goes by its own direction, ${name(pick.both)}`, true),
          radio("rd-which", "exact", `only this one, for every direction: ${name(pick.near?.off < 0.001 ? pick.near.scale : exact)}`, false));
      } else if (pick.near && pick.near.off < 0.001) {  // the same thing: no choice to make
        result.replaceChildren(el("p", {}, `That makes the scale ${pick.near.scale.label}, a standard scale.`));
        result.append(el("input", { type: "radio", name: "rd-which", value: "near", checked: true, hidden: true }));
      } else if (pick.near) {
        const pct = (pick.near.off * 100).toFixed(pick.near.off < 0.001 ? 2 : 1);
        result.replaceChildren(el("p", {}, "That makes the scale:"),
          radio("rd-which", "near", `${pick.near.scale.label}, the standard scale it matches (${pct}% off)`, pick.near.off < 0.01),
          radio("rd-which", "exact", `exactly as measured, ${name(exact)}`, pick.near.off >= 0.01));
      } else {
        result.replaceChildren(el("p", {}, `That makes the scale ${name(exact)} (no standard scale is close).`));
      }
      result.hidden = false;
    };
    input.addEventListener("input", update);
    for (;;) {
      const pending = this._dialog("How long is that line?", [now, ...(warn ? [warn] : []), el("p", {}, "Type its real length, as the drawing gives it:"), input, error, result, scope],
        [["cancel", "Cancel"], ["ok", "Set the scale", true]]);
      input.focus();
      const answer = await pending;
      if (answer !== "ok") { this.measureTool(null); return; }
      update();
      if (pick) break;
      const real = measure.parseLength(input.value, units);
      const ratio = real ? real.inches / (length / 72) : NaN;
      error.textContent = real ? `That would make the scale 1:${ratio < 1 ? ratio.toFixed(3) : Math.round(ratio)}, which doesn't look like a drawing scale. Check the length and the points you clicked.`
        : "Type a length such as 12'-6\", 150\", 3.6 m or 3600 mm.";
      error.hidden = false;
    }
    const chosen = (value) => !!result.querySelector(`input[value=${value}]`)?.checked, both = !!pick.both && chosen("both");
    const plain = pick.near && (pick.both ? pick.near.off < 0.001 : chosen("near")) ? pick.near.scale : pick.exact;
    const scale = both ? { ...pick.both, by: [pick.by, ...before.filter((by) => measure.scaleOfTwo(by, pick.by))].slice(0, 2) } : { ...plain, by: [pick.by] };
    const all = scope.querySelector("input[value=all]")?.checked;
    if (all) {
      const tab = this.activeTab;
      tab.scales ||= {};
      for (let p = 1; p <= this.doc.numPages; p++) tab.scales[p] = p === d.page ? scale : { ...scale, by: undefined };  // (the line is on this page)
      tab.scales["*"] = scale;
      this.#keepScales(tab);
      this.#showScale();
    } else {
      this.#setPageScale(d.page, scale);
    }
    this.measureTool("distance");
    const other = this.activeTab.geometry?.get(d.page)?.scan && !both;
    this.toast(`Scale set to ${name(scale)}${all ? " for every sheet" : ""}. `
      + (other ? "This sheet is a scan, which may be stretched: set it from a dimension the other way too, and both ways come out right." : "Click two points to measure."), other ? 7000 : 5000);
  }

  /** A scale with one ratio across the page and another up it, named as the page is seen. */
  #stretched(n, { ratio, tall }, units) {
    const turned = (this.pdfViewer.getPageView(n - 1)?.viewport?.rotation || 0) % 180 !== 0, up = ratio * tall, says = (r) => `1:${+r.toFixed(r < 100 ? 2 : 1)}`;
    return { ratio, tall, units, custom: true, label: `Set from two dimensions (${says(turned ? up : ratio)} across, ${says(turned ? ratio : up)} up)` };
  }

  /** Esc, Enter, Backspace and Tab while measuring. True if the key was used. */
  _measureKey(e) {
    if (isTyping(e) || e.ctrlKey || e.metaKey || e.altKey) return false;
    if (e.key === "Tab" && this.aim?.cands?.length > 1 && this.lastMove) {
      // Lines close together: the next point there is to snap to.
      const step = e.shiftKey ? -1 : 1;
      this.pick = { page: this.aim.page, x: this.lastMove.clientX, y: this.lastMove.clientY, index: (this.aim.index || 0) + step };
      this._measureMove(this.lastMove);
      return true;
    }
    if (e.key === "Escape") {
      if (this.draft) { const n = this.draft.page; this.draft = null; this._drawMeasures(n); }
      else if (this.selected) { const m = this.#selectedMeasure(); this.selected = null; if (m) this._drawMeasures(m.page); }
      else this.measureTool(null);
      return true;
    }
    if (e.key === "Enter" && ["area", "path", "cutout"].includes(this.draft?.kind)) { this.#finishMeasure(); return true; }
    if (e.key.toLowerCase() === "c" && ["area", "path", "cutout"].includes(this.measureMode)) {
      this.curvesBtn.click();
      this.toast(this.curvesOn ? "Along the drawing's curves" : "Straight from point to point", 1500);
      return true;
    }
    if (e.key === "Enter" && this.measureMode === "count") {
      if (this.countTarget) this.toast("Next clicks start a new count", 1500);
      this.countTarget = null;
      return true;
    }
    if (e.key.startsWith("Arrow") && !this.draft && this.#selectedMeasure()) {
      const step = e.shiftKey ? 10 : 1;
      const [dx, dy] = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] }[e.key];
      this.#nudge(dx, dy);
      return true;
    }
    if (e.key === "Backspace" || e.key === "Delete") {
      if (this.draft && this.draft.pts.length > 1) {
        this.draft.pts.pop();
        this.#followCurves(this.draft, this.draft.pts, [this.draft.pts.length - 1]);
        this._drawMeasures(this.draft.page);
      }
      else if (this.draft) { const n = this.draft.page; this.draft = null; this._drawMeasures(n); }
      else if (this.#selectedMeasure()) {
        const m = this.#selectedMeasure();
        const idx = this.selected.index, hi = this.selected.hole;
        if (Number.isInteger(hi) && Number.isInteger(idx) && m.holes?.[hi]) {
          this.#rememberMeasures();
          if (m.holes[hi].length > 3) {
            m.holes[hi].splice(idx, 1);
            this.#followCurves(m, m.holes[hi], [idx - 1]);
            this.selected = { id: m.id, index: Math.min(idx, m.holes[hi].length - 1), hole: hi };
          } else {
            m.holes.splice(hi, 1);
            this.selected = { id: m.id, index: null, hole: null };
          }
          this._drawMeasures(m.page);
          this.#renderMeasPanel();
        } else if (m.kind === "count" && m.pts.length > 1) {
          this.#rememberMeasures();
          m.pts.splice(Number.isInteger(idx) ? idx : m.pts.length - 1, 1);
          this.selected = { id: m.id, index: m.pts.length - 1 };
          this._drawMeasures(m.page);
          this.#renderMeasPanel();
        } else if (Number.isInteger(idx) && ((m.kind === "area" && m.pts.length > 3) || (m.kind === "path" && m.pts.length > 2))) {
          this.#rememberMeasures();
          m.pts.splice(idx, 1);
          this.#followCurves(m, m.pts, [idx - 1]);
          this.selected = { id: m.id, index: Math.min(idx, m.pts.length - 1) };
          this._drawMeasures(m.page);
          this.#renderMeasPanel();
        } else {
          this.#deleteMeasure(this.selected.id);
        }
      }
      else if (this.activeTab?.measures?.length) this.#deleteMeasure(this.activeTab.measures.at(-1).id);
      return true;
    }
    return false;
  }

  #selectedMeasure() {
    return this.selected ? (this.activeTab?.measures || []).find((m) => m.id === this.selected.id) || null : null;
  }

  /** Move the selected point (or measurement) by (dx, dy) pixels on screen. */
  #nudge(dx, dy) {
    const m = this.#selectedMeasure();
    const view = m && this.pdfViewer.getPageView(m.page - 1);
    if (!view?.viewport) return;
    const vp = view.viewport;
    const [x0, y0] = vp.convertToPdfPoint(0, 0), [x1, y1] = vp.convertToPdfPoint(dx, dy);
    const ddx = x1 - x0, ddy = y1 - y0;
    // Arrow presses close together are one step to undo.
    const now = performance.now();
    if (!this.nudging || this.nudging.id !== m.id || this.nudging.index !== this.selected.index || this.nudging.hole !== this.selected.hole || now - this.nudging.at > 1200) this.#rememberMeasures();
    this.nudging = { id: m.id, index: this.selected.index, hole: this.selected.hole, at: now };
    const move = (p) => [p[0] + ddx, p[1] + ddy, ...p.slice(2)];
    const one = (p) => { const to = move(p); if (m.acc) this.#noteAcc(m, to, [FREE_PX / vp.scale, 0]); return to; };  // put there by eye
    if (this.selected.index === null || this.selected.index === undefined) {
      m.pts = m.pts.map(move);
      if (m.holes) m.holes = m.holes.map((h) => h.map(move));
      if (m.acc) m.acc = m.acc.map(move);
      if (m.arcs) m.arcs = m.arcs.map(([x1, y1, x2, y2, bend]) => [...move([x1, y1]), ...move([x2, y2]), bend]);
    } else if (Number.isInteger(this.selected.hole) && m.holes?.[this.selected.hole]) {
      const ring = m.holes[this.selected.hole];
      ring[this.selected.index] = one(ring[this.selected.index]);
      this.#followCurves(m, ring, [this.selected.index - 1, this.selected.index]);
    } else {
      m.pts[this.selected.index] = one(m.pts[this.selected.index]);
      this.#followCurves(m, m.pts, [this.selected.index - 1, this.selected.index]);
    }
    this._drawMeasures(m.page);
    this.#renderMeasPanel();
  }

  // ---- undo and redo for measuring ----------------------------------------------------
  /** Keep how the measurements are now, before changing them. */
  #rememberMeasures() {
    const tab = this.activeTab;
    if (!tab) return;
    tab.measureHistory ||= { undo: [], redo: [] };
    tab.measureHistory.undo.push(JSON.stringify(tab.measures || []));
    if (tab.measureHistory.undo.length > 200) tab.measureHistory.undo.shift();
    tab.measureHistory.redo = [];
    this.nudging = null;
  }

  /** Ctrl+Z (or Ctrl+Y / Ctrl+Shift+Z with ``redo``) for measurements.
   *  True if there was something to take back (or bring back). */
  _measureUndo(redo) {
    const tab = this.activeTab, h = tab?.measureHistory;
    const from = redo ? h?.redo : h?.undo, to = redo ? h?.undo : h?.redo;
    if (!from?.length) return false;
    to.push(JSON.stringify(tab.measures || []));
    const pages = new Set((tab.measures || []).map((m) => m.page));
    tab.measures = JSON.parse(from.pop());
    for (const m of tab.measures) { pages.add(m.page); measureSeq = Math.max(measureSeq, m.id || 0); }
    this.selected = null;
    this.nudging = null;
    this.draft = null;
    for (const n of pages) this._drawMeasures(n);
    this.#renderMeasPanel();
    this.toast(redo ? "Measurement change redone" : "Measurement change undone", 1500);
    return true;
  }

  _drawAllMeasures() {
    if (!this.pdfViewer || !this.doc) return;
    const pages = new Set([...(this.activeTab?.measures || []).map((m) => m.page), ...(this.draft ? [this.draft.page] : [])]);
    for (const layer of this.viewerEl.querySelectorAll("svg.rd-measures")) pages.add(Number(layer.closest(".page")?.dataset.pageNumber));
    for (const n of pages) if (n) this._drawMeasures(n);
    this.#renderMeasPanel();
  }

  /** Draw page ``n``'s measurements (and the one being made) over it. */
  _drawMeasures(n) {
    try { this.#drawMeasuresOn(n); } catch (e) { /* a bad point or scale: the page itself is unaffected */ }
  }

  /** A measurement's value: { text, sub, real (inches or square inches,
   *  when the sheet has a scale), units (the sheet's) }. */
  #measureValue(m) {
    const scale = this.#scaleAt(m.page, m.pts?.[0]), exact = this.#accuracy(m, scale);
    // (Said with the value when a point was in doubt or placed freely; the file's own steps are said once, in the list.)
    return { ...this.#valueOf(m, scale), exact, ratio: scale?.ratio, off: exact && (exact.doubt || exact.free) ? exact.text : "" };
  }

  #valueOf(m, scale) {
    const round = this.#round(scale), size = this.#sizes(m.page, scale), bent = this.#bendsOf(m);
    if (m.kind === "count") {
      const n = m.pts.length;
      return { text: `${n} ${n === 1 ? "item" : "items"}`, sub: "", real: null, count: n, units: scale?.units };
    }
    if (m.kind === "angle") {
      const deg = measure.angle(...measure.evened(m.pts.slice(0, 3), scale));
      return { text: `${deg.toFixed(1)}°`, sub: "", real: null, angle: deg, units: scale?.units };
    }
    if (m.kind === "circle") {
      const { radius: rPts, diameter: dPts, area: aPts2 } = size.circle(m.pts);
      return {
        text: "R " + measure.formatLength(rPts, scale, this.units, round),
        sub: "Ø " + measure.formatLength(dPts, scale, this.units, round) + " · " + measure.formatArea(aPts2, scale, this.units, round),
        real: scale ? measure.realInches(rPts, scale) : null,
        areaReal: scale ? aPts2 / 5184 * scale.ratio * scale.ratio : null,
        units: scale?.units,
      };
    }
    if (m.kind === "area") {
      const a = size.area(m.pts, m.holes, bent.line, bent.holes), around = size.around(m.pts, bent.line), holes = m.holes?.length || 0;
      return { text: measure.formatArea(a, scale, this.units, round),
        sub: "perimeter " + measure.formatLength(around, scale, this.units, round)
          + (holes ? ` · less ${holes} cut-out${holes === 1 ? "" : "s"}` : ""),
        real: scale ? a / 5184 * scale.ratio * scale.ratio : null, units: scale?.units,
        perimeter: scale ? measure.realInches(around, scale) : null };
    }
    const len = size.path(m.pts, bent.line), along = bent.line?.filter(Boolean).length || 0;
    return { text: measure.formatLength(len, scale, this.units, round), sub: m.kind === "path" ? `${m.pts.length - 1} segments` + (along ? `, ${along} along ${along === 1 ? "a curve" : "curves"}` : "") : "",
      real: scale ? measure.realInches(len, scale) : null, units: scale?.units };
  }

  /** The colour of measurement group ``name`` (custom colour if set, else by
   *  the order groups were made); null for no group. */
  #groupColor(name) {
    if (!name) return null;
    const custom = this.activeTab?.groupMeta?.[name]?.color;
    if (custom) return custom;
    const groups = this.activeTab?.measureGroups || [];
    const i = groups.indexOf(name);
    return GROUP_COLORS[(i < 0 ? groups.length : i) % GROUP_COLORS.length];
  }

  #drawMeasuresOn(n) {
    if (!this.pdfViewer || !this.doc) return;
    const view = this.pdfViewer.getPageView(n - 1);
    if (!view?.div) return;
    const items = (this.activeTab?.measures || []).filter((m) => m.page === n);
    const d = this.draft?.page === n ? this.draft : null;
    const aim = this.measureMode && this.aim?.page === n ? this.aim
      : (!this.measureMode && this.shapeAim?.page === n ? this.shapeAim : null);
    let layer = view.div.querySelector(":scope > svg.rd-measures");
    if (!items.length && !d && !aim) { layer?.remove(); return; }
    const NS = "http://www.w3.org/2000/svg";
    const make = (tag, attrs = {}) => { const node = document.createElementNS(NS, tag); for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v); return node; };
    if (!layer) { layer = make("svg", { class: "rd-measures", "aria-hidden": "true" }); view.div.append(layer); }
    layer.replaceChildren();
    const vp = view.viewport;
    let scale = this.#pageScale(n);
    const uu = view.pdfPage?.userUnit || 1;  // a page can declare its unit bigger than a point
    const length = (points) => measure.formatLength(points, scale, this.units, this.#round(scale));
    const area = (points2) => measure.formatArea(points2, scale, this.units, this.#round(scale));
    const size = () => this.#sizes(n, scale);  // (each measurement has its own scale)
    const xy = (p) => vp.convertToViewportPoint(...p);
    let into = layer;  // where the measurement being drawn goes (its own group, in its colour)
    this.labelBoxes ||= new Map();
    // A label on a white backing, so lines of the drawing don't run through it.
    let named = null, off = "";  // the name of the measurement being drawn, and how far off it may be, on its main label
    const label = (x, y, lines, cls = "", id = null) => {
      if (id !== null && off) lines = [`${lines[0]} ${off}`, ...lines.slice(1)];
      if (id !== null && named) lines = [named, ...lines];
      const g = make("g");
      const text = make("text", { x, y, class: "rd-measure-label" + cls, "text-anchor": "middle" });
      lines.forEach((line, i) => {
        const span = make("tspan", { x, dy: i ? "1.25em" : `${0.35 - (lines.length - 1) * 0.62}em` });
        span.textContent = line;
        text.append(span);
      });
      g.append(text);
      into.append(g);
      try {
        const b = text.getBBox();
        const pill = { x: b.x - 6, y: b.y - 3, width: b.width + 12, height: b.height + 6 };
        g.insertBefore(make("rect", { ...pill, rx: 6, class: "rd-measure-pill" + cls }), text);
        if (id !== null) this.labelBoxes.set(id, pill);
      } catch (err) { /* not laid out: the text alone */ }
    };
    const dot = (x, y, picked = false) => into.append(make("circle", { cx: x, cy: y, r: picked ? 5.5 : 3.5, class: "rd-measure-dot" + (picked ? " picked" : "") }));
    const sel = this.measureMode ? this.selected : null;
    const isPicked = (id, i, hole = null) => sel && sel.id === id && (sel.hole ?? null) === hole && (sel.index === null || sel.index === undefined || sel.index === i);
    const slopeLine = (a, b) => {
      const s = measure.slopeInfo(...measure.evened([a, b], scale));
      if (s.dist < 1) return null;
      let extra = `${s.angleDeg.toFixed(1)}°`;
      if (scale?.units === "m" && s.gradePct !== null && s.gradePct > 0.2 && s.gradePct < 200) extra += ` (${s.gradePct.toFixed(1)}%)`;
      else if (scale?.units !== "m" && s.pitch12 !== null && s.pitch12 > 0.2 && s.pitch12 < 36) extra += ` (${s.pitch12.toFixed(1)}:12)`;
      return `ΔX ${length(size().length(s.dx))} · ΔY ${length(size().length(s.dy))} · ${extra}`;
    };
    const drawLine = (a, b, { draft = false, calibrate = false, hot = "", id = null } = {}) => {
      const [ax, ay] = xy(a), [bx, by] = xy(b);
      into.append(make("line", { x1: ax, y1: ay, x2: bx, y2: by, class: "rd-measure-line" + (draft ? " draft" : "") + (calibrate ? " calibrate" : "") + hot }));
      dot(ax, ay, isPicked(id, 0)); dot(bx, by, isPicked(id, 1));
      if (calibrate || Math.hypot(bx - ax, by - ay) < 2) return;
      // the label beside the line's middle, on its upper side
      let nx = -(by - ay), ny = bx - ax;
      const len = Math.hypot(nx, ny);
      nx /= len; ny /= len;
      if (ny > 0) { nx = -nx; ny = -ny; }
      const lines = [length(size().path([a, b]))];
      if (draft) { const sl = slopeLine(a, b); if (sl) lines.push(sl); }
      label((ax + bx) / 2 + nx * (draft ? 22 : 15), (ay + by) / 2 + ny * (draft ? 22 : 15), lines, (draft ? " area" : "") + hot, id);
    };
    const drawCircle = (pts, { draft = false, hot = "", id = null } = {}) => {
      const [cx, cy] = xy(pts[0]);
      if (pts.length < 2) { dot(cx, cy, isPicked(id, 0)); return; }
      const [ex, ey] = xy(pts[1]);
      const r = Math.hypot(ex - cx, ey - cy);
      into.append(make("circle", { cx, cy, r, class: "rd-measure-area" + (draft ? " draft" : "") + hot }));
      into.append(make("line", { x1: cx, y1: cy, x2: ex, y2: ey, class: "rd-measure-line" + (draft ? " draft" : "") + hot }));
      dot(cx, cy, isPicked(id, 0)); dot(ex, ey, isPicked(id, 1));
      if (r < 3) return;
      const cm = size().circle(pts);
      label(cx, cy - Math.min(r + 16, r * 0.45 + 16), ["R " + length(cm.radius), "Ø " + length(cm.diameter) + " · " + area(cm.area)], " area" + hot, id);
    };
    const mirrored = vp.transform[0] * vp.transform[3] - vp.transform[1] * vp.transform[2] < 0;  // (the screen's y runs down)
    const drawArea = (pts, { draft = false, hot = "", id = null, holes = [], cutout = false, bent = null } = {}) => {
      const screen = pts.map(xy), line = bent?.line || null, cuts = bent?.holes || [];
      if (holes.length) {  // the area with its openings left out
        into.append(make("path", { d: bends.svgPath(screen, line, true, mirrored) + holes.map((h, hi) => bends.svgPath(h.map(xy), cuts[hi], true, mirrored)).join(""),
          "fill-rule": "evenodd", class: "rd-measure-area" + hot }));
        holes.forEach((h, hi) => {
          const hs = h.map(xy);
          into.append(make("path", { d: bends.svgPath(hs, cuts[hi], true, mirrored), class: "rd-measure-hole" }));
          hs.forEach(([hx, hy], vi) => dot(hx, hy, isPicked(id, vi, hi)));
        });
      } else if (line) {
        into.append(make("path", { d: bends.svgPath(screen, line, !draft, mirrored),
          class: "rd-measure-area" + (draft ? " draft" : "") + (cutout ? " cutout" : "") + hot }));
      } else {
        into.append(make(draft ? "polyline" : "polygon", { points: screen.map((p) => p.join(",")).join(" "),
          class: "rd-measure-area" + (draft ? " draft" : "") + (cutout ? " cutout" : "") + hot }));
      }
      screen.forEach(([x, y], i) => dot(x, y, isPicked(id, i)));
      if (pts.length < 3) return;
      const [cx, cy] = xy(this.#labelAt(pts, holes, bent));
      if (cutout) { label(cx, cy, ["cut-out " + area(size().area(pts, [], line))], " area"); return; }
      label(cx, cy, [area(size().area(pts, holes, line, cuts)), "perimeter " + length(size().around(pts, line))], " area" + hot, id);
    };
    // Counted things: a numbered mark on each, the count by the first.
    const drawCount = (pts, { hot = "", id = null } = {}) => {
      pts.map(xy).forEach(([x, y], i) => {
        into.append(make("circle", { cx: x, cy: y, r: isPicked(id, i) ? 11 : 9, class: "rd-measure-count" + hot }));
        const t = make("text", { x, y, class: "rd-measure-countnum", "text-anchor": "middle", dy: "0.35em" });
        t.textContent = String(i + 1);
        into.append(t);
      });
      if (!pts.length) return;
      const [x, y] = xy(pts[0]);
      label(x, y - 24, [`${pts.length} ${pts.length === 1 ? "item" : "items"}`], hot, id);
    };
    // An angle: its two arms from the corner, an arc between them, the degrees.
    const drawAngle = (pts, { draft = false, hot = "", id = null } = {}) => {
      const screen = pts.map(xy);
      if (screen.length > 1) {
        for (const i of [0, 2]) {
          if (!screen[i]) continue;
          const [ax, ay] = screen[1], [bx, by] = screen[i];
          into.append(make("line", { x1: ax, y1: ay, x2: bx, y2: by, class: "rd-measure-line" + (draft ? " draft" : "") + hot }));
        }
      }
      screen.forEach(([x, y], i) => dot(x, y, isPicked(id, i)));
      if (screen.length < 3) return;
      const [vx, vy] = screen[1];
      const a1 = Math.atan2(screen[0][1] - vy, screen[0][0] - vx), a2 = Math.atan2(screen[2][1] - vy, screen[2][0] - vx);
      let span = a2 - a1;
      while (span > Math.PI) span -= 2 * Math.PI;
      while (span < -Math.PI) span += 2 * Math.PI;
      const r = 26, mid = a1 + span / 2;
      into.append(make("path", { d: `M${vx + r * Math.cos(a1)} ${vy + r * Math.sin(a1)}A${r} ${r} 0 0 ${span > 0 ? 1 : 0} ${vx + r * Math.cos(a2)} ${vy + r * Math.sin(a2)}`,
        class: "rd-measure-arc" + hot }));
      label(vx + 50 * Math.cos(mid), vy + 50 * Math.sin(mid), [`${measure.angle(...measure.evened(pts.slice(0, 3), scale)).toFixed(1)}°`], hot, id);
    };
    // A run of lines: each segment's length beside it, the total at its end.
    const drawPath = (pts, { draft = false, hot = "", id = null, bent = null } = {}) => {
      const screen = pts.map(xy), line = bent?.line || null;
      const look = { class: "rd-measure-line rd-measure-path" + (draft ? " draft" : "") + hot };
      into.append(line ? make("path", { d: bends.svgPath(screen, line, false, mirrored), ...look }) : make("polyline", { points: screen.map((p) => p.join(",")).join(" "), ...look }));
      screen.forEach(([x, y], i) => dot(x, y, isPicked(id, i)));
      if (pts.length < 2) return;
      if (pts.length > 2) {
        for (let i = 1; i < pts.length; i++) {
          const [ax, ay] = screen[i - 1], [bx, by] = screen[i], bend = line?.[i - 1] || 0;
          if (bends.lengthOf(screen[i - 1], screen[i], bend) < 60) continue;  // too short for its own label
          let nx = -(by - ay), ny = bx - ax;
          const len = Math.hypot(nx, ny);
          nx /= len; ny /= len;
          const [mx, my] = xy(bends.middle(pts[i - 1], pts[i], bend));
          if (bend ? (mx - (ax + bx) / 2) * nx + (my - (ay + by) / 2) * ny < 0 : ny > 0) { nx = -nx; ny = -ny; }  // (a curve's: outside it)
          label(mx + nx * 13, my + ny * 13, [length(size().path([pts[i - 1], pts[i]], bend ? [bend] : null))], " seg" + hot);
        }
      }
      const [ex, ey] = screen.at(-1), [px, py] = screen.at(-2);
      const ux = ex - px, uy = ey - py, ul = Math.hypot(ux, uy) || 1;
      const lines = [(pts.length > 2 ? "total " : "") + length(size().path(pts, line))];
      if (draft && line?.at(-1)) lines.push("R " + length(size().length(bends.circleOf(pts.at(-2), pts.at(-1), line.at(-1)).r)));
      else if (draft) { const sl = slopeLine(pts.at(-2), pts.at(-1)); if (sl) lines.push(sl); }
      label(ex + (ux / ul) * 34, ey + (uy / ul) * 18 - 4, lines, (draft ? " area" : "") + " total" + hot, id);
    };
    for (const m of items) {
      scale = this.#scaleAt(n, m.pts?.[0]);
      const opts = { bent: this.#bendsOf(m), hot: m.id === this.hot || m === this.dragging?.m || (sel && sel.id === m.id) ? " hot" : "", id: m.id };
      const color = this.#groupColor(m.group);
      into = make("g", color ? { style: `--mc:${color}` } : {});
      layer.append(into);
      named = m.label || null;
      off = this.#measureValue(m).off;
      if (m.kind === "area") drawArea(m.pts, { ...opts, holes: m.holes || [] });
      else if (m.kind === "circle") drawCircle(m.pts, opts);
      else if (m.kind === "path") drawPath(m.pts, opts);
      else if (m.kind === "count") drawCount(m.pts, opts);
      else if (m.kind === "angle") drawAngle(m.pts, opts);
      else drawLine(m.pts[0], m.pts[1], opts);
    }
    into = layer;
    named = null;
    off = "";
    if (d) {
      const pts = d.hover ? [...d.pts, d.hover] : d.pts;
      let bent = null;
      if (["area", "path", "cutout"].includes(d.kind)) {  // (as it would be with a click here)
        const sofar = { page: n, kind: d.kind, pts, arcs: d.arcs };
        if (d.hover) this.#followCurves(sofar, pts, [pts.length - 2, pts.length - 1]);
        bent = { line: bends.bendsOf(sofar.arcs, pts, d.kind !== "path"), holes: [] };
      }
      scale = this.#scaleAt(n, pts[0]);
      const color = this.#groupColor(this.activeTab?.measureGroup);
      if (color) { into = make("g", { style: `--mc:${color}` }); layer.append(into); }
      if (d.kind === "area") drawArea(pts, { draft: true, bent });
      else if (d.kind === "circle") drawCircle(pts, { draft: true });
      else if (d.kind === "cutout") drawArea(pts, { draft: true, cutout: true, bent });
      else if (d.kind === "rect") { if (pts.length > 1) drawArea(measure.rectangle(pts[0], pts[1]), { draft: true }); else { const [x, y] = xy(pts[0]); dot(x, y); } }
      else if (d.kind === "path") drawPath(pts, { draft: true, bent });
      else if (d.kind === "angle") drawAngle(pts, { draft: true });
      else if (pts.length > 1) drawLine(pts[0], pts[1], { draft: true, calibrate: d.kind === "calibrate" });
      else { const [x, y] = xy(pts[0]); dot(x, y); }
      into = layer;
    }
    if (!aim || !aim.snapped) return;
    // What the next click would land on: the line(s) it's on, a mark, and
    // when there's more than one thing close by (or loupe is always-on), a magnified view and Tab.
    const geometry = this.activeTab?.geometry?.get(n) || null;
    if (geometry && aim.segs) {
      for (const i of aim.segs) {
        const [x1, y1, x2, y2] = geometry.segment(i);
        const [sx, sy] = xy([x1, y1]), [ex, ey] = xy([x2, y2]);
        layer.append(make("line", { x1: sx, y1: sy, x2: ex, y2: ey, class: "rd-snap-seg" }));
      }
    }
    const [x, y] = xy(aim.pdf), r = 7;
    const shapes = {
      end: () => make("rect", { x: x - r, y: y - r, width: 2 * r, height: 2 * r }),
      cut: () => make("path", { d: `M${x - r} ${y - r}H${x + r}V${y + r}H${x - r}ZM${x - r} ${y + r}L${x + r} ${y - r}` }),
      cross: () => make("path", { d: `M${x - r} ${y - r}L${x + r} ${y + r}M${x + r} ${y - r}L${x - r} ${y + r}` }),
      center: () => make("path", { d: `M${x - r} ${y}H${x + r}M${x} ${y - r}V${y + r}M${x - 4} ${y}a4 4 0 1 0 8 0a4 4 0 1 0 -8 0` }),
      quad: () => make("path", { d: `M${x} ${y - r}L${x + r} ${y}L${x} ${y + r}L${x - r} ${y}Z` }),
      mid: () => make("path", { d: `M${x} ${y - r}L${x + r} ${y + r}L${x - r} ${y + r}Z` }),
      perp: () => make("path", { d: `M${x - r} ${y - r}V${y + r}H${x + r}M${x - r} ${y}H${x}V${y + r}` }),
      on: () => make("circle", { cx: x, cy: y, r }),
    };
    const mark = (shapes[aim.snapped] || shapes.on)();
    mark.setAttribute("class", "rd-snap");
    layer.append(mark);
    const words = { end: "end of line", cross: "crossing", cut: "end of line, cut off here", center: "center", quad: "quadrant", mid: "middle", perp: "perpendicular", on: "on line" };
    const many = this.measureMode && aim.cands?.length > 1;
    const hint = make("text", { x: x + 12, y: y - 10, class: "rd-measure-label rd-snap-hint" });
    // Another point as likely: how many, and how far apart, so it's clear what is at stake.
    scale = this.#scaleAt(n, aim.pdf);
    const doubt = aim.doubt && measure.formatOff(aim.doubt.gap * uu, scale, this.units, this.#roundOff(scale, n)) ? aim.doubt : null;
    hint.textContent = (words[aim.snapped] || aim.snapped)
      + (doubt ? `  ·  ${doubt.n} points within ${length(size().length(doubt.gap))}${many ? "" : ": zoom in to choose"}` : "")
      + (many ? `  ·  Tab: next (${aim.index + 1} of ${aim.cands.length})` : "");
    if (doubt) hint.setAttribute("class", "rd-measure-label rd-snap-hint doubt");
    layer.append(hint);
    // Not under the list, or off the window's edge: then it's on the point's other side.
    const panel = this.measPanel.hidden ? null : this.measPanel.getBoundingClientRect(), room = this.container.getBoundingClientRect(), box = hint.getBoundingClientRect();
    const covered = panel && box.right > panel.left && box.left < panel.right && box.bottom > panel.top && box.top < panel.bottom;
    if ((covered || box.right > room.right) && box.left - box.width - 24 > room.left) { hint.setAttribute("x", x - 12); hint.setAttribute("style", "text-anchor: end"); }
    if (this.measureMode && (many || this.alwaysLoupe) && geometry && aim.raw) this.#drawLoupe(layer, make, geometry, vp, aim);
  }

  /** A magnified view of the drawing's lines around the pointer, clamped inside
   *  the page bounds so it never clips off the top/right edges. */
  #drawLoupe(layer, make, geometry, vp, aim) {
    const R = 58;  // its radius on screen
    // Five times; when it's unclear which point is meant, until they are apart, around the one taken.
    const Z = aim.doubt ? Math.max(5, Math.min(60, 24 / (aim.doubt.least * vp.scale))) : 5;
    const middle = Z > 5 ? aim.pdf : aim.raw;
    const [cx, cy] = Z > 5 ? vp.convertToViewportPoint(...middle) : [aim.x, aim.y];
    const pw = vp.width || 800, ph = vp.height || 800;
    let ox = cx + R + 28, oy = cy - R - 28;
    if (ox + R + 6 > pw) ox = cx - R - 28;
    if (oy - R - 6 < 0) oy = cy + R + 28;
    ox = Math.max(R + 6, Math.min(pw - R - 6, ox));
    oy = Math.max(R + 6, Math.min(ph - R - 6, oy));
    const toLoupe = (p) => { const [sx, sy] = vp.convertToViewportPoint(...p); return [ox + (sx - cx) * Z, oy + (sy - cy) * Z]; };
    const id = `rd-loupe-${aim.page}`;
    const g = make("g", { class: "rd-loupe" });
    const clip = make("clipPath", { id });
    clip.append(make("circle", { cx: ox, cy: oy, r: R }));
    g.append(clip, make("circle", { cx: ox, cy: oy, r: R, class: "rd-loupe-bg" }));
    const inner = make("g", { "clip-path": `url(#${id})` });
    const reach = (R / Z + 2) / vp.scale;
    const chosen = new Set(aim.segs || []);
    let drawn = 0;
    for (const i of geometry.near(middle[0], middle[1], reach)) {
      if (drawn++ > 400) break;
      const [x1, y1, x2, y2] = geometry.segment(i);
      const [ax, ay] = toLoupe([x1, y1]), [bx, by] = toLoupe([x2, y2]);
      inner.append(make("line", { x1: ax, y1: ay, x2: bx, y2: by, class: chosen.has(i) ? "rd-loupe-target" : "rd-loupe-line" }));
    }
    for (const [k, c] of (aim.cands || []).slice(0, 12).entries()) {
      const [px, py] = toLoupe([c.x, c.y]);
      inner.append(make("circle", { cx: px, cy: py, r: k === aim.index ? 5 : 3.5, class: k === aim.index ? "rd-loupe-pick" : "rd-loupe-cand" }));
    }
    const [rx, ry] = toLoupe(aim.raw);  // where the pointer itself is
    inner.append(make("path", { d: `M${rx - 7} ${ry}H${rx + 7}M${rx} ${ry - 7}V${ry + 7}`, class: "rd-loupe-cross" }));
    g.append(inner, make("circle", { cx: ox, cy: oy, r: R, class: "rd-loupe-ring" }));
    layer.append(g);
  }

  // ---- the list of measurements ---------------------------------------------------
  _toggleMeasPanel(open = this.measPanel.hidden, byHand = true) {
    this.measPanel.hidden = !open;
    this.listBtn.setAttribute("aria-pressed", String(open));
    if (byHand) store.set("pdfm-measure-list-closed", !open);
    this.#renderMeasPanel();
  }

  /** Lengths, areas and counts of ``list`` added up (in real units). */
  #totals(list) {
    const t = { lengths: 0, nLengths: 0, areas: 0, nAreas: 0, items: 0, nCounts: 0, unscaled: 0, sheet: null };
    for (const m of list) {
      const v = this.#measureValue(m);
      if (m.kind === "count") { t.items += v.count; t.nCounts++; continue; }
      if (m.kind === "angle") continue;
      if (v.real === null) { t.unscaled++; continue; }
      t.sheet ||= v.units;
      t.ratio = Math.max(t.ratio || 0, this.#scaleAt(m.page, m.pts?.[0])?.ratio || 0);
      if (m.kind === "area") { t.areas += v.real; t.nAreas++; }
      else if (m.kind === "circle") { t.areas += v.areaReal || 0; t.nAreas++; }
      else { t.lengths += v.real; t.nLengths++; }
    }
    return t;
  }

  /** A total of lengths or areas, rounded like the measurements in it. */
  #sum(t, isArea) {
    const round = this.rounds[measure.roundKind(this.units, t.sheet)] || "";
    return isArea ? measure.formatSquareInches(t.areas, this.units, t.sheet, round, t.ratio) : measure.formatInches(t.lengths, this.units, t.sheet, round, t.ratio);
  }

  #totalsText(t, group = null) {
    const parts = [
      t.nLengths ? this.#sum(t, false) : "",
      t.nAreas ? this.#sum(t, true) : "",
      t.nCounts ? `${t.items} ${t.items === 1 ? "item" : "items"}` : "",
    ].filter(Boolean);
    const meta = group ? this.activeTab?.groupMeta?.[group] : null;
    if (meta) {
      const metric = t.sheet === "m";
      const areaUnits = metric ? t.areas * 25.4 * 25.4 / 1e6 : t.areas / 144;
      const lenUnits = metric ? t.lengths * 25.4 / 1000 : t.lengths / 12;
      if (meta.depth > 0 && t.nAreas) {
        const vol = areaUnits * meta.depth;
        parts.push(`${vol.toFixed(2)} ${metric ? "m³" : "cu ft"}`);
      }
      if (meta.unitPrice > 0) {
        const qty = t.nAreas ? (meta.depth > 0 ? areaUnits * meta.depth : areaUnits)
          : t.nLengths ? lenUnits : t.nCounts ? t.items : 0;
        if (qty > 0) parts.push(`$${(qty * meta.unitPrice).toFixed(2)}`);
      }
    }
    return parts.join(" · ");
  }

  #renderMeasPanel() {
    if (!this.measPanel) return;
    const tab = this.activeTab && this.doc ? this.activeTab : null;
    const items = tab?.measures || [];
    this.#persistMeasures();
    this.listCount.hidden = !items.length;
    this.listCount.textContent = String(items.length);
    if (this.measPanel.hidden) return;
    const units = el("select", { class: "rd-zoom", "aria-label": "Units" }, ...measure.UNITS.map(([v, l]) => el("option", { value: v }, l)));
    units.value = this.units;
    units.addEventListener("change", () => { this.units = units.value; store.set("pdfm-measure-units", this.units); this._drawAllMeasures(); });
    const close = el("button", { class: "rd-btn", type: "button", title: "Close the list", "aria-label": "Close the list", html: svg("x") });
    close.addEventListener("click", () => this._toggleMeasPanel(false));
    const head = el("div", { class: "rd-mhead" }, el("strong", {}, "Measurements"), close);
    const scale = this.doc ? this.#pageScale(this.pdfViewer?.currentPageNumber || 1) : null, kind = measure.roundKind(this.units, scale?.units);
    const steps = measure.roundings(this.units, scale?.units);
    const round = el("select", { class: "rd-zoom", "aria-label": "Round to" }, ...steps.map(([v, l]) => el("option", { value: v }, l)));
    round.value = this.rounds[kind] || "";
    round.addEventListener("change", () => { this.rounds[kind] = round.value; store.set("pdfm-measure-round", this.rounds); this._drawAllMeasures(); });
    const unitRow = el("div", {}, el("label", { class: "rd-munits" }, "Show in", units), steps.length ? el("label", { class: "rd-munits" }, "Round to", round) : null);
    // The group new measurements go in (each group has its colour and subtotal).
    const groups = tab?.measureGroups || [];
    const groupSel = el("select", { class: "rd-zoom", "aria-label": "Group for new measurements" },
      el("option", { value: "" }, "No group"), ...groups.map((g) => el("option", { value: g }, g)), el("option", { value: "\u0000new" }, "New group…"));
    groupSel.value = tab?.measureGroup || "";
    groupSel.addEventListener("change", async () => {
      if (!tab) return;
      if (groupSel.value === "\u0000new") {
        const name = await this.#askGroupName();
        if (name) { if (!groups.includes(name)) (tab.measureGroups ||= []).push(name); tab.measureGroup = name; }
      } else tab.measureGroup = groupSel.value || null;
      this.#renderMeasPanel();
    });
    const groupRow = el("label", { class: "rd-munits" }, "New ones go in", groupSel);
    if (!items.length) {
      this.measPanel.replaceChildren(head, unitRow, groupRow, el("p", { class: "rd-mempty" },
        "Click two points with Distance, along a run of walls with Path, the corners of a room with Area (or two corners with Rectangle), "
        + "a centre and rim with Circle, openings inside an area with Cut-out, each fixture with Count, or three points with Angle. Drag a measurement to move it, or a point of it "
        + "to change it; Shift+click or double-click an edge to insert a vertex; arrow keys nudge. Ctrl+Z undoes."),
        el("p", { class: "rd-mempty" }, "Points land exactly on the drawing's lines. Where two are too close together to tell which one you meant, the length says how far off it may be (±): press Tab for the next point, or zoom in. Paths and areas go round the drawing's own curves (C: straight across)."),
        // (Dimensions and measurements already in the document can still be totalled up.)
        el("p", { class: "rd-mempty" }, "A quantity schedule of the dimensions and measurements already in the document:"),
        el("div", { class: "rd-mfoot" }, ...[["CSV", "csv"], ["Excel", "xlsx"]].map(([label, format]) => {
          const b = el("button", { class: "rd-btn", type: "button", title: `Save what's measured in the document as ${label === "CSV" ? "a CSV file" : "an Excel workbook"}, with totals`,
            html: svg("csv") + `<span>${label}</span>` });
          b.addEventListener("click", () => this._exportQuantities(format));
          return b;
        })));
      return;
    }
    const kindIcon = { area: "area", circle: "circle", path: "path", count: "count", angle: "angle" };
    const row = (m, i) => {
      const v = this.#measureValue(m);
      const del = el("button", { class: "rd-mdel", type: "button", title: "Delete this measurement", "aria-label": `Delete measurement ${i + 1}`, html: svg("x") });
      del.addEventListener("click", (e) => { e.stopPropagation(); this.#deleteMeasure(m.id); });
      const edit = el("button", { class: "rd-mdel", type: "button", title: "Name it, or put it in a group", "aria-label": `Name measurement ${i + 1}`, html: svg("pen") });
      edit.addEventListener("click", (e) => { e.stopPropagation(); this.#editMeasure(m); });
      let check = null;
      if (v.off && v.exact.doubt) {
        check = el("button", { class: "rd-mcheck", type: "button",
          title: `${v.exact.doubt.n} points of the drawing were close together where you clicked. Zoom in on them to see which one you meant.`, "aria-label": `Check measurement ${i + 1}` }, "Check");
        check.addEventListener("click", (e) => { e.stopPropagation(); this._checkMeasure(m); });
      }
      const color = this.#groupColor(m.group), at = m.kind === "count" || m.kind === "angle" ? null : this.#scaleAt(m.page, m.pts?.[0]);
      const against = at?.view && measure.scaleAtPoint(this.activeTab.checked?.get(m.page)?.views, m.pts[0])?.against;
      const li = el("li", { class: "rd-mrow" + (this.hot === m.id ? " hot" : ""), tabindex: "0", title: "Show it on the page", style: color ? `--mc:${color}` : null },
        el("span", { class: "rd-mkind", html: svg(kindIcon[m.kind] || "ruler") }),
        el("span", { class: "rd-mval" }, m.label ? el("em", {}, m.label) : null, v.text, v.sub ? el("small", {}, v.sub) : null,
          against ? el("small", { class: "rd-moff doubt" }, `The ${against} dimensions written here don't fit ${at.label}`) : at?.view ? el("small", {}, `at ${at.label}`) : null,
          v.off ? el("small", { class: "rd-moff" + (v.exact.doubt ? " doubt" : "") }, v.off + (v.exact.doubt ? "" : ", placed by hand"), check) : null),
        el("span", { class: "rd-mpage" }, `p. ${this.labels?.[m.page - 1] || m.page}`), edit, del);
      li.addEventListener("mouseenter", () => this.#hotMeasure(m.id));
      li.addEventListener("mouseleave", () => this.#hotMeasure(null));
      li.addEventListener("click", () => { this.selected = { id: m.id, index: null }; this.#showMeasure(m); });
      li.addEventListener("dblclick", () => this.#editMeasure(m));
      li.addEventListener("keydown", (e) => { if (e.key === "Enter") this.#showMeasure(m); if (e.key === "Delete") this.#deleteMeasure(m.id); if (e.key === "F2") this.#editMeasure(m); });
      return li;
    };
    // By group (in the order the groups were made), the ungrouped first.
    const sections = [null, ...groups].map((g) => [g, items.filter((m) => (m.group || null) === g)]).filter(([, list]) => list.length);
    const grouped = sections.some(([g]) => g);
    let k = 0;
    const list = el("ol", { class: "rd-mlist" });
    for (const [g, members] of sections) {
      if (grouped) {
        const color = this.#groupColor(g);
        const editBtn = g ? el("button", { class: "rd-mdel", type: "button", title: "Group colour, depth/volume & unit price", "aria-label": `Edit group ${g}`, html: svg("sliders") }) : null;
        if (editBtn) editBtn.addEventListener("click", (e) => { e.stopPropagation(); this.#editGroup(g); });
        list.append(el("li", { class: "rd-mgroup", style: color ? `--mc:${color}` : null },
          el("i", { class: "rd-mgroupdot" }), el("b", {}, g || "No group"), el("span", {}, this.#totalsText(this.#totals(members), g)), editBtn));
      }
      for (const m of members) list.append(row(m, k++));
    }
    const t = this.#totals(items), totals = [];
    if (t.nLengths > 1) totals.push(el("div", {}, el("span", {}, `Total length (${t.nLengths})`), el("b", {}, this.#sum(t, false))));
    if (t.nAreas > 1) totals.push(el("div", {}, el("span", {}, `Total area (${t.nAreas})`), el("b", {}, this.#sum(t, true))));
    if (t.nCounts > 1) totals.push(el("div", {}, el("span", {}, `Total count (${t.nCounts})`), el("b", {}, `${t.items} items`)));
    if (t.unscaled && totals.length) totals.push(el("small", {}, `${t.unscaled} on a sheet without a scale ${t.unscaled === 1 ? "is" : "are"} left out.`));
    const button = (icon, label, title, fn) => { const b = el("button", { class: "rd-btn", type: "button", title, html: svg(icon) + `<span>${label}</span>` }); b.addEventListener("click", fn); return b; };
    const foot = el("div", { class: "rd-mfoot" },
      button("copy", "Copy", "Copy the measurements, to paste in a spreadsheet or an email", () => this.#copyMeasures()),
      button("csv", "CSV", "A quantity schedule as a CSV file: these measurements and the dimensions in the PDF, with totals", () => this._exportQuantities("csv")),
      button("csv", "Excel", "A quantity schedule as an Excel workbook: these measurements and the dimensions in the PDF, numbers as numbers, with totals per group", () => this._exportQuantities("xlsx")),
      button("pdfin", "Into PDF", "Write the measurements into the PDF as measurement annotations, so they show in any viewer and print", () => this._measuresIntoPdf()),
      el("span", { style: "flex:1" }),
      button("trash", "", "Remove every measurement", () => this.clearMeasures()));
    this.measPanel.replaceChildren(...[head, unitRow, groupRow, list, totals.length ? el("div", { class: "rd-mtotals" }, ...totals) : null, this.#fileSteps(scale), foot].filter(Boolean));
  }

  /** How exact the file itself is, when that's coarser than the scale allows:
   *  many CAD programs put a PDF's points on a grid of 1/600 inch. */
  #fileSteps(scale) {
    const grid = this.#fileGrid(this.pdfViewer?.currentPageNumber || 1), sheet = scale?.units;
    if (!measure.finest(scale, grid)) return null;
    const apart = measure.formatInches(measure.realInches(grid, scale), sheet === "m" ? "mm" : "in", sheet, sheet === "m" ? "1" : "1/16");
    const scan = this.activeTab?.geometry?.get(this.pdfViewer?.currentPageNumber || 1)?.scan;
    return el("p", { class: "rd-mnote" }, (scan ? `This sheet is a scan, and its lines can be read to about ${apart} at this scale, so any length can be that much off. `
      : `The program that made this PDF put its points about ${apart} apart at this scale, so any length can be that much off. `)
      + (this.#round(scale) ? "Automatic rounding shows the roundest length within that." : "The roundest length within that is shown."));
  }

  /** Zoom in on the point of ``m`` that may have been another one, to put it
   *  right (drag it), or say it is. */
  _checkMeasure(m) {
    const doubt = this.#accuracy(m)?.doubt, view = this.pdfViewer.getPageView(m.page - 1);
    if (!doubt || !view) return;
    const rings = [m.pts, ...(m.holes || [])], k = rings.findIndex((r) => r.includes(doubt.p));
    if (!this.measureMode) this.measureTool("distance");
    this.selected = { id: m.id, index: rings[k].indexOf(doubt.p), hole: k ? k - 1 : null };
    this.pdfViewer.currentPageNumber = m.page;
    const now = view.viewport.scale / this.pdfViewer.currentScale;  // screen pixels in a point, at 100%
    this.pdfViewer.currentScale = Math.max(this.pdfViewer.currentScale, Math.min(MAX_ZOOM, 60 / (doubt.gap * now)));
    requestAnimationFrame(() => {
      const box = this.container.getBoundingClientRect(), page = view.div.getBoundingClientRect(), [x, y] = view.viewport.convertToViewportPoint(...doubt.p);
      this.container.scrollLeft += page.left + view.div.clientLeft + x - box.left - box.width / 2;
      this.container.scrollTop += page.top + view.div.clientTop + y - box.top - box.height / 2;
      this._drawMeasures(m.page);
    });
    this.toast("This is the point that was taken. Drag it to the one you meant, or keep it.", 15000, ["Keep it", () => {
      const at = this.activeTab?.measures?.includes(m) && m.acc?.findLast(([px, py]) => px === doubt.p[0] && py === doubt.p[1]);
      if (at) { this.#rememberMeasures(); at[2] = (this.activeTab.geometry?.get(m.page)?.step || 0) / 2; at[3] = 1; }
      this.toastEl?.remove();
      this._drawAllMeasures();
    }]);
  }

  /** Edit a group's custom colour, depth/height (for volume), and unit price. */
  async #editGroup(name) {
    const tab = this.activeTab;
    if (!tab || !name) return;
    const meta = tab.groupMeta?.[name] || {};
    const curColor = this.#groupColor(name) || "#2b6cb0";
    const color = el("input", { type: "color", value: curColor, "aria-label": "Group colour" });
    const depth = el("input", { type: "number", min: "0", step: "any", value: meta.depth > 0 ? String(meta.depth) : "", placeholder: "e.g. 0.5 (ft or m, for volume)", "aria-label": "Depth or height" });
    const price = el("input", { type: "number", min: "0", step: "0.01", value: meta.unitPrice > 0 ? String(meta.unitPrice) : "", placeholder: "e.g. 4.50", "aria-label": "Unit price" });
    const answer = await this._dialog(`Group: ${name}`, [
      el("label", { class: "rd-field" }, "Colour", color),
      el("label", { class: "rd-field" }, "Depth / height (for area volume, in sheet units)", depth),
      el("label", { class: "rd-field" }, "Unit price (optional, for takeoff cost)", price),
    ], [["cancel", "Cancel"], ["ok", "Save", true]]);
    if (answer !== "ok") return;
    tab.groupMeta ||= {};
    const dVal = parseFloat(depth.value), pVal = parseFloat(price.value);
    tab.groupMeta[name] = {
      color: color.value || undefined,
      depth: Number.isFinite(dVal) && dVal > 0 ? dVal : undefined,
      unitPrice: Number.isFinite(pVal) && pVal > 0 ? pVal : undefined,
    };
    this._drawAllMeasures();
  }

  /** Ask for a new group's name. */
  async #askGroupName(value = "") {
    const input = el("input", { type: "text", value, placeholder: "e.g. Bedroom floors, Outlets", "aria-label": "Group name" });
    setTimeout(() => input.focus(), 0);
    const answer = await this._dialog("New group", [el("p", {}, "Measurements in a group share a colour and are added up together."), input],
      [["cancel", "Cancel"], ["ok", "Make the group", true]]);
    return answer === "ok" ? input.value.trim().slice(0, 60) : "";
  }

  /** Name a measurement and pick its group. */
  async #editMeasure(m) {
    const tab = this.activeTab;
    if (!tab) return;
    const name = el("input", { type: "text", value: m.label || "", placeholder: "e.g. Living room, North wall", "aria-label": "Name" });
    const groups = tab.measureGroups || [];
    const group = el("select", { "aria-label": "Group" }, el("option", { value: "" }, "No group"), ...groups.map((g) => el("option", { value: g }, g)),
      el("option", { value: "\u0000new" }, "New group…"));
    group.value = m.group || "";
    setTimeout(() => name.select(), 0);
    const answer = await this._dialog("Measurement", [el("label", { class: "rd-field" }, "Name", name), el("label", { class: "rd-field" }, "Group", group)],
      [["cancel", "Cancel"], ["ok", "Save", true]]);
    if (answer !== "ok") return;
    let g = group.value;
    if (g === "\u0000new") {
      g = await this.#askGroupName();
      if (g && !groups.includes(g)) (tab.measureGroups ||= []).push(g);
    }
    this.#rememberMeasures();
    m.label = name.value.trim().slice(0, 80) || undefined;
    m.group = g || undefined;
    this._drawMeasures(m.page);
    this.#renderMeasPanel();
  }

  // ---- measurements kept with the file, as a spreadsheet, in the PDF ------------------
  /** Where a document's measurements are kept on this computer: by the
   *  file's place (a saved file keeps them), else by the document fingerprint +
   *  page count + page 1 size so similar unsaved PDFs don't collide. */
  #measuresStore(tab = this.activeTab) {
    if (!tab) return null;
    if (tab.path) return "pdfm-measures:path:" + tab.path.toLowerCase();
    if (tab !== this.activeTab || !this.doc) return null;
    const vp = this.pdfViewer?.getPageView?.(0)?.viewport;
    const sz = vp ? `${Math.round(vp.viewBox?.[2] || 0)}x${Math.round(vp.viewBox?.[3] || 0)}` : "";
    return `pdfm-measures:doc:${this.doc.fingerprints[0]}:${this.doc.numPages}${sz ? ":" + sz : ""}`;
  }

  #persistMeasures() {
    const tab = this.activeTab, key = tab?.measuresLoaded && this.#measuresStore(tab);
    if (!key) return;
    const data = { measures: tab.measures || [], groups: tab.measureGroups || [], group: tab.measureGroup || null, groupMeta: tab.groupMeta || {} };
    const text = JSON.stringify(data);
    if (text === tab.measuresSaved) return;
    tab.measuresSaved = text;
    if (!data.measures.length && !data.groups.length) { try { localStorage.removeItem(key); } catch (e) { /* no storage */ } return; }
    store.set(key, data);
  }

  /** Bring back the measurements made on this document before. */
  /** Another document takes the viewer's place (another tab, or this one
   *  shown again after a change): the list of measurements goes, and comes
   *  back with its own document (see _loadMeasures). */
  _putAwayMeasures() {
    const tab = this.activeTab;
    if (!this.measPanel || !tab) return;
    tab.measListOpen = !this.measPanel.hidden;
    if (tab.measListOpen) this._toggleMeasPanel(false, false);
  }

  _loadMeasures() {
    const tab = this.activeTab, key = this.#measuresStore(tab);
    if (tab?.measListOpen) { tab.measListOpen = false; this._toggleMeasPanel(true, false); }
    if (!tab || tab.measuresLoaded || !key) return;
    tab.measuresLoaded = true;
    const legacyKey = !tab.path && this.doc ? "pdfm-measures:doc:" + this.doc.fingerprints[0] : null;
    const data = store.get(key, null) || (legacyKey ? store.get(legacyKey, null) : null);
    const ok = (m) => m && Number.isInteger(m.page) && m.page >= 1 && m.page <= this.doc.numPages && Array.isArray(m.pts)
      && m.pts.every((p) => Array.isArray(p) && p.length === 2 && p.every(Number.isFinite)) && MEASURE_KINDS[m.kind];
    const kept = Array.isArray(data?.measures) ? data.measures.filter(ok) : [];
    for (const m of kept) {  // what goes with it may be from another version: only what is as it should be
      m.acc = Array.isArray(m.acc) ? m.acc.filter((a) => Array.isArray(a) && a.length === 4 && a.every(Number.isFinite)) : undefined;
      m.arcs = Array.isArray(m.arcs) ? m.arcs.filter((a) => Array.isArray(a) && a.length === 5 && a.every(Number.isFinite)) : undefined;
      if (!(m.grid > 0 && m.grid < 5)) delete m.grid;
    }
    if (tab.measures?.length || (!kept.length && !data?.groups?.length)) return;
    for (const m of kept) measureSeq = Math.max(measureSeq, m.id || 0);
    tab.measures = kept.map((m) => ({ ...m, id: m.id || ++measureSeq }));
    tab.measureGroups = Array.isArray(data.groups) ? data.groups.filter((g) => typeof g === "string") : [];
    tab.measureGroup = tab.measureGroups.includes(data.group) ? data.group : null;
    tab.groupMeta = data.groupMeta && typeof data.groupMeta === "object" ? data.groupMeta : {};
    tab.measuresSaved = JSON.stringify({ measures: tab.measures, groups: tab.measureGroups, group: tab.measureGroup, groupMeta: tab.groupMeta });
    if (kept.length) {
      this.listCount.hidden = false;
      this.listCount.textContent = String(kept.length);
      this.toast(`${kept.length} measurement${kept.length === 1 ? " from last time is" : "s from last time are"} back.`, 5000,
        ["Show", () => { this.toggleScaleBar(true); this._toggleMeasPanel(true); }]);
    }
  }

  /** The measurements as rows of a table (for Copy and CSV). */
  #measureRows() {
    const said = (v) => v.text + (v.off ? " " + v.off : "");
    const rows = [["Group", "Name", "Page", "Kind", "Measured", "Quantity", "Unit", "Perimeter"]];
    for (const m of this.activeTab?.measures || []) {
      const v = this.#measureValue(m);
      let quantity = "", unit = "";
      if (m.kind === "count") [quantity, unit] = [v.count, "items"];
      else if (m.kind === "angle") [quantity, unit] = [+v.angle.toFixed(2), "°"];
      else if (m.kind === "circle" && v.areaReal != null) [quantity, unit] = measure.plainNumber(v.areaReal, true, v.units, v.ratio);
      else if (v.real !== null) [quantity, unit] = measure.plainNumber(v.real, m.kind === "area", v.units, v.ratio);
      rows.push([m.group || "", m.label || "", this.labels?.[m.page - 1] || m.page, MEASURE_KINDS[m.kind] || "Length", said(v), quantity, unit,
        m.kind === "area" ? v.sub.replace(/^perimeter /, "").replace(/ · .*$/, "") : m.kind === "circle" ? v.sub : ""]);
    }
    return rows;
  }

  /** Write the measurements into the PDF as measurement annotations (see
   *  markup.py): they show in any viewer and print. They leave the list. */
  async _measuresIntoPdf() {
    const tab = this.activeTab, items = tab?.measures || [];
    if (!items.length) return;
    const answer = await this._dialog("Put the measurements in the PDF", [el("p", {},
      `${items.length === 1 ? "The measurement becomes" : `The ${items.length} measurements become`} part of the document: measurement `
      + "annotations with their values and names, which show in Acrobat and other viewers, print, and are listed under Comments. "
      + "They leave this list; Ctrl+Z on the page takes them out of the PDF again.")],
      [["cancel", "Cancel"], ["ok", "Put them in the PDF", true]]);
    if (answer !== "ok") return;
    const changes = items.map((m) => {
      const v = this.#measureValue(m), scale = this.#scaleAt(m.page, m.pts?.[0]), bent = this.#bendsOf(m);
      // (An annotation has straight lines only: a curve goes in as one for each degree.)
      const flat = (ring, line) => (line ? bends.flatten(ring, line, m.kind === "area", Math.PI / 180).map(([x, y]) => [x, y]) : ring);
      return { op: "add", page: m.page, kind: "measure", shape: m.kind, points: flat(m.pts, bent.line), holes: (m.holes || []).map((h, i) => flat(h, bent.holes[i])),
        ...(m.kind === "area" ? { at: this.#labelAt(m.pts, m.holes, bent) } : {}),
        label: m.label || "", group: m.group || "", value: v.text + (v.off ? " " + v.off : ""), sub: (m.kind === "area" || m.kind === "circle") ? v.sub : "",
        color: this.#groupColor(m.group) || "#1f4fd8",
        scale: scale ? { ratio: scale.ratio, units: scale.units, label: scale.label, ...(scale.tall ? { tall: scale.tall } : {}) } : null };
    });
    const version = tab.version || 0;
    await this._applyMarkup(changes, "Could not put the measurements in the PDF: ");
    if ((tab.version || 0) === version) return;  // it didn't work (and said so)
    this.#rememberMeasures();
    tab.measures = [];
    this.selected = null;
    this._drawAllMeasures();
    this.toast(`${items.length === 1 ? "The measurement is" : `${items.length} measurements are`} in the PDF now. Save to keep them.`, 4000);
  }

  /** A quantity schedule (quantities.py): the list's measurements and what
   *  is measured in the document itself (dimension lines, measurements put
   *  in the PDF, other programs' measurement annotations), with totals. */
  async _exportQuantities(format) {
    const tab = this.activeTab;
    if (!tab || !this.doc) return;
    const author = this.authorInput?.value.trim() || "";
    const measures = (tab.measures || []).map((m) => {
      const v = this.#measureValue(m), scale = this.#scaleAt(m.page, m.pts?.[0]);
      const meta = m.group ? tab.groupMeta?.[m.group] : null;
      const row = { page: m.page, sheet: String(this.labels?.[m.page - 1] || m.page), group: m.group || "", name: m.label || "",
        kind: { area: "Area", circle: "Circle", count: "Count", angle: "Angle" }[m.kind] || "Length", measured: v.text + (v.off ? " " + v.off : ""),
        scale: scale ? scale.label : "", colour: this.#groupColor(m.group) || "#1f4fd8", by: author };
      if (m.kind === "count") [row.quantity, row.unit] = [v.count, "items"];
      else if (m.kind === "angle") [row.quantity, row.unit] = [+v.angle.toFixed(2), "°"];
      else if (m.kind === "circle" && v.areaReal != null) {
        [row.quantity, row.unit] = measure.plainNumber(v.areaReal, true, v.units, v.ratio);
      } else if (v.real !== null) {
        [row.quantity, row.unit] = measure.plainNumber(v.real, m.kind === "area", v.units, v.ratio);
        if (m.kind === "area" && v.perimeter != null) [row.perimeter, row.perimeter_unit] = measure.plainNumber(v.perimeter, false, v.units, v.ratio);
      }
      if (meta?.depth > 0 && (m.kind === "area" || m.kind === "circle") && typeof row.quantity === "number") {
        row.depth = meta.depth;
        row.volume = +(row.quantity * meta.depth).toFixed(3);
        row.volume_unit = v.units === "m" ? "m³" : "cu ft";
      }
      if (meta?.unitPrice > 0 && typeof row.quantity === "number") {
        row.unit_price = meta.unitPrice;
        const basis = row.volume != null ? row.volume : row.quantity;
        row.cost = +(basis * meta.unitPrice).toFixed(2);
      }
      return row;
    });
    try {
      const res = await this._post("/api/quantities", await this._currentBytes(), tab,
        { measures: JSON.stringify(measures), format, name: this.name });
      if (!res.ok) throw new Error((await res.json().catch(() => ({}))).error || "it could not be made");
      const bytes = new Uint8Array(await res.arrayBuffer());
      const stem = this.name.replace(/\.pdf$/i, "");
      await this._saveBytes(bytes, `${stem} quantities.${format}`, () => {}, tab.fileId);
    } catch (err) {
      this.toast("Could not make the schedule: " + (err.message || err), 6000);
    }
  }

  async _exportMeasures() {
    const items = this.activeTab?.measures || [];
    if (!items.length) return;
    const cell = (c) => /[",\n]/.test(String(c)) ? `"${String(c).replace(/"/g, '""')}"` : String(c);
    const text = "﻿" + this.#measureRows().map((r) => r.map(cell).join(",")).join("\r\n") + "\r\n";  // (the BOM: Excel reads it as UTF-8)
    const stem = this.name.replace(/\.pdf$/i, "");
    await this._saveBytes(new TextEncoder().encode(text), `${stem} measurements.csv`, () => {}, this.activeTab?.fileId);
  }

  #deleteMeasure(id) {
    const tab = this.activeTab;
    const m = tab?.measures?.find((x) => x.id === id);
    if (!m) return;
    this.#rememberMeasures();
    tab.measures = tab.measures.filter((x) => x !== m);
    if (this.selected?.id === id) this.selected = null;
    if (this.hot === id) this.hot = null;
    this._drawMeasures(m.page);
    this.#renderMeasPanel();
  }

  #hotMeasure(id) {
    const pages = new Set();
    for (const m of this.activeTab?.measures || []) if (m.id === id || m.id === this.hot) pages.add(m.page);
    this.hot = id;
    for (const n of pages) this._drawMeasures(n);
    for (const row of this.measPanel.querySelectorAll(".rd-mrow")) row.classList.remove("hot");
  }

  /** Scroll to a measurement and make it stand out for a moment. */
  #showMeasure(m) {
    const xs = m.pts.map((p) => p[0]), ys = m.pts.map((p) => p[1]);
    this.pdfViewer.scrollPageIntoView({ pageNumber: m.page, destArray: [null, { name: "XYZ" }, Math.min(...xs) - 60, Math.max(...ys) + 60, null] });
    this.#hotMeasure(m.id);
    clearTimeout(this.hotTimer);
    this.hotTimer = setTimeout(() => { if (this.hot === m.id) this.#hotMeasure(null); }, 1500);
  }

  async #copyMeasures() {
    const items = this.activeTab?.measures || [];
    const lines = this.#measureRows().map((r) => r.join("\t"));
    for (const t of this.measPanel.querySelectorAll(".rd-mtotals > div")) lines.push(["", t.firstChild.textContent, "", "", t.lastChild.textContent].join("\t"));
    try {
      await navigator.clipboard.writeText(lines.join("\n"));
      this.toast(`Copied ${items.length} measurement${items.length === 1 ? "" : "s"}.`, 2000);
    } catch (e) {
      this.toast("Couldn't copy to the clipboard.");
    }
  }
};
