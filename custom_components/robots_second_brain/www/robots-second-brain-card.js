/**
 * Lovelace card: golden-map room editor + live robot projection.
 * type: custom:robots-second-brain-card
 *
 * Coordinate contract: painting uses CSS pixels via ctx.setTransform(dpr, …).
 * Pointer events must map into that same CSS space (not canvas backing-store pixels).
 * Keep this file classic-script-safe (no import/export) — HA also loads it via add_extra_js_url.
 *
 * Color contract (F12): golden map data is always warm amber; live map data is always
 * cool blue — across Live / Golden / Overlay / Update. Rooms use distinct mid-tones that stay
 * readable against both wall colors.
 */
const MAP_PALETTE = {
  background: "#141414",
  // Warm family — golden floor + walls (and golden-only UI accents).
  goldenFloor: "#3a3228",
  goldenWall: "#e8913a",
  goldenAccent: "#ffb74d",
  // Cool family — live floor + walls (and live robot / overlay).
  liveFloor: "#283038",
  liveWall: "#3d9cf0",
  liveWallOverlay: "rgba(61, 156, 240, 0.78)",
  liveFloorOverlay: "rgba(61, 156, 240, 0.18)",
  liveAccent: "#64b5f6",
  // Room fills: avoid amber and sky-blue so walls stay recognizable.
  rooms: [
    "rgba(72, 150, 110, 0.42)", // green
    "rgba(140, 100, 180, 0.42)", // purple
    "rgba(190, 90, 130, 0.40)", // magenta
    "rgba(60, 140, 145, 0.42)", // teal
    "rgba(150, 140, 70, 0.40)", // olive
    "rgba(100, 120, 150, 0.40)", // slate
    "rgba(170, 110, 80, 0.38)", // soft terracotta (darker than golden wall)
    "rgba(90, 150, 90, 0.42)", // leaf
  ],
  // Selected room = same orange as GoTo/Tab aktiv (#ef6c00), denser than idle fills.
  roomFillSelected: "rgba(239, 108, 0, 0.58)",
  roomStroke: "#eceff1",
  roomStrokeSelected: "#ef6c00",
  zoneDebugFill: "rgba(255, 235, 59, 0.28)",
  zoneDebugStroke: "#ffeb3b",
  zoneDebugOverlap: "rgba(255, 112, 67, 0.35)",
  // Fusion / Golden-Update preview (F32) — distinct from pure golden/live.
  fusionFloor: "#2a332c",
  fusionWall: "#8bc34a",
  fusionAccent: "#c5e1a5",
  // Forbidden zones: red/white diagonal hatch (see forbiddenHatchPattern).
  forbiddenFill: "rgba(180, 40, 40, 0.45)", // fallback if createPattern fails
  forbiddenHatchRed: "rgba(220, 50, 50, 0.72)",
  forbiddenHatchWhite: "rgba(255, 255, 255, 0.78)",
  forbiddenStroke: "#ef5350",
  path: "#ffeb3b",
  pathDot: "#fdd835",
  // Driven mission track (F33) — solid cyan, distinct from planned GoTo dashes.
  track: "#26c6da",
  trackDot: "#4dd0e1",
  goalFill: "rgba(255, 112, 67, 0.35)",
  goalStroke: "#ff7043",
  charger: "#66bb6a",

  robotMuted: "#90a4ae",
  text: "#ffffff",
};

function eventOffsetToCss(clientX, clientY, rect, cssW, cssH) {
  if (!rect || rect.width < 1 || rect.height < 1 || cssW < 1 || cssH < 1) return null;
  return [
    ((clientX - rect.left) / rect.width) * cssW,
    ((clientY - rect.top) / rect.height) * cssH,
  ];
}

function canvasToCm(cx, cy, view) {
  const px = cx / view.scale + view.minX - view.pad;
  const py = cy / view.scale + view.minY - view.pad;
  return [px * view.ps, py * view.ps];
}

function cmToCanvas(xcm, ycm, view) {
  const px = xcm / view.ps;
  const py = ycm / view.ps;
  return [
    (px - view.minX + view.pad) * view.scale,
    (py - view.minY + view.pad) * view.scale,
  ];
}

/** Golden→live using MapTransform fields from the editor payload. */
function transformApplyCm(x, y, t) {
  if (!t || t.dx_cm == null || t.dy_cm == null) return null;
  const th =
    t.theta_rad != null
      ? Number(t.theta_rad)
      : ((Number(t.theta_deg) || 0) * Math.PI) / 180;
  const c = Math.cos(th);
  const s = Math.sin(th);
  return [c * x - s * y + Number(t.dx_cm), s * x + c * y + Number(t.dy_cm)];
}

/** Live→golden. */
function transformInvertCm(x, y, t) {
  if (!t || t.dx_cm == null || t.dy_cm == null) return null;
  const th =
    t.theta_rad != null
      ? Number(t.theta_rad)
      : ((Number(t.theta_deg) || 0) * Math.PI) / 180;
  const c = Math.cos(th);
  const s = Math.sin(th);
  const xr = x - Number(t.dx_cm);
  const yr = y - Number(t.dy_cm);
  return [c * xr + s * yr, -s * xr + c * yr];
}

function projectPointOnSegment(px, py, ax, ay, bx, by) {
  const dx = bx - ax;
  const dy = by - ay;
  const len2 = dx * dx + dy * dy;
  if (len2 < 1e-9) return { x: ax, y: ay, t: 0 };
  const t = Math.max(0, Math.min(1, ((px - ax) * dx + (py - ay) * dy) / len2));
  return { x: ax + t * dx, y: ay + t * dy, t };
}

/** Hit-test in the same units as the polygon (centimetres). Vertex wins over edge. */
function nearestPolygonHit(poly, x, y, maxDist) {
  if (!poly || poly.length < 2 || !(maxDist > 0)) return null;
  let bestV = null;
  for (let i = 0; i < poly.length; i++) {
    const d = Math.hypot(poly[i][0] - x, poly[i][1] - y);
    if (!bestV || d < bestV.d) bestV = { d, index: i };
  }
  if (bestV && bestV.d <= maxDist) {
    return { kind: "vertex", index: bestV.index, dist: bestV.d };
  }
  let bestE = null;
  for (let i = 0; i < poly.length; i++) {
    const a = poly[i];
    const b = poly[(i + 1) % poly.length];
    const proj = projectPointOnSegment(x, y, a[0], a[1], b[0], b[1]);
    const d = Math.hypot(proj.x - x, proj.y - y);
    if (!bestE || d < bestE.d) {
      bestE = { d, insertAt: i + 1, x: proj.x, y: proj.y };
    }
  }
  if (bestE && bestE.d <= maxDist) {
    return {
      kind: "edge",
      insertAt: bestE.insertAt,
      x: bestE.x,
      y: bestE.y,
      dist: bestE.d,
    };
  }
  return null;
}

/** Drop one vertex. Refuses to go below 3 points. Returns a new array or null. */
function removePolygonVertex(poly, index) {
  if (!Array.isArray(poly) || poly.length <= 3) return null;
  if (!Number.isInteger(index) || index < 0 || index >= poly.length) return null;
  return poly.filter((_, i) => i !== index);
}

function roomFillColor(name, idx) {
  const palette = MAP_PALETTE.rooms;
  const key = String(name || idx || "");
  let hash = 0;
  for (let i = 0; i < key.length; i++) {
    hash = (hash * 31 + key.charCodeAt(i)) >>> 0;
  }
  return palette[(hash || idx || 0) % palette.length];
}

/** Red/white diagonal hatch for forbidden zones (F25-G02). Cached per document. */
let _forbiddenHatchPattern = null;
function forbiddenHatchPattern(ctx) {
  if (_forbiddenHatchPattern) return _forbiddenHatchPattern;
  try {
    const size = 10;
    const tile = document.createElement("canvas");
    tile.width = size;
    tile.height = size;
    const g = tile.getContext("2d");
    g.fillStyle = MAP_PALETTE.forbiddenHatchWhite;
    g.fillRect(0, 0, size, size);
    g.strokeStyle = MAP_PALETTE.forbiddenHatchRed;
    g.lineWidth = 4;
    g.lineCap = "square";
    g.beginPath();
    // Three segments so the diagonal wraps seamlessly at tile edges.
    g.moveTo(-2, size * 0.35);
    g.lineTo(size * 0.35, -2);
    g.moveTo(-2, size + 2);
    g.lineTo(size + 2, -2);
    g.moveTo(size * 0.65, size + 2);
    g.lineTo(size + 2, size * 0.65);
    g.stroke();
    _forbiddenHatchPattern = ctx.createPattern(tile, "repeat");
  } catch (_err) {
    _forbiddenHatchPattern = null;
  }
  return _forbiddenHatchPattern || MAP_PALETTE.forbiddenFill;
}

window.__vmmCardMath = {
  eventOffsetToCss,
  canvasToCm,
  cmToCanvas,
  roomFillColor,
  projectPointOnSegment,
  nearestPolygonHit,
  removePolygonVertex,
};
window.__vmmMapPalette = MAP_PALETTE;

// English is the default. German is used when Home Assistant's locale starts with "de".
const RSB_UI = {
  en: {
    statusLoading: "Loading…",
    statusWaiting: "Waiting for data…",
    statusPleaseWait: "Please wait…",
    tabMap: "Map",
    tabRooms: "Rooms",
    tabMissions: "Missions",
    viewLiveMap: "Live map",
    viewReference: "Reference map",
    viewReferenceTrack: "Reference map · track: {hist}",
    viewFusion: "Fusion (reference update)",
    viewOverlay: "Overlay (reference map + live walls)",
    viewOverlayOnly: "Overlay (reference map only — no live match)",
    viewTrackSuffix: "{base} · track: {hist}",
    viewMap: "Map",
    viewLabelReference: "Reference map",
    busyNav: "Starting navigation…",
    busyDriveClean: "Starting drive and clean…",
    busyAllRooms: "Starting clean of all rooms…",
    busyCancel: "Cancelling the action…",
    busyPause: "Pausing the action…",
    busyResume: "Resuming the action…",
    busySaveRef: "Saving the reference map…",
    busyRevertRef: "Reverting the reference map…",
    busySaveRoom: "Saving the room…",
    busyDeleteRoom: "Deleting the room…",
    busyRename: "Renaming the room…",
    busySavePlan: "Saving the mission…",
    busyStartMission: "Starting the mission…",
    busyCancelMission: "Cancelling the mission…",
    busyDeleteMission: "Deleting the mission…",
    busyClosePoly: "Creating the room…",
    busyCommand: "Running the command…",
    busyMatch: "Computing the match…",
    busyLoadMap: "Loading map data…",
    busyGoto: "Driving to the target…",
    busyClean: "Starting cleaning…",
    scanRunning: "Search run…",
    ready: "Ready",
    noReference: "No reference map",
    noMission: "No mission",
    probeApproach: "Door probe: driving up to the door…",
    probePush: "Door probe: onboard GoTo past the door…",
    probeReplan: "Door blocked — planning a way around…",
    mission: "Mission",
    failed: "Error",
    pausedWith: "Paused · {headline}",
    pausedReady: "Paused ({headline})",
    historyHeadline: "History: {label}",
    navStatus: "Navigation: {status}",
    viewDetail: "{view} view",
    roomCountOne: "1 room",
    roomCountMany: "{n} rooms",
    inBackground: "In the background: {what}",
    counts: "{done} done · {open} open · {blocked} blocked",
    legendTrackNamed: "track {label}",
    legendTrack: "Track",
    legendFusion: "Fusion (update)",
    legendRooms: "Rooms",
    legendNote: "Note: {text}",
    legendReference: "Reference map",
    legendLiveOver: "Live on top",
    scanHintRunning: "Search run… match {conf} (target ≥ {min}%), 10 min max.",
    scanHintWeak: "Weak match ({conf}, needs ≥ {min}%). Drive and clean starts with a search run first (10 min max).",
    confNone: "none",
    missionViewOnlyOverlay: "Mission view shows overlay only",
    gotoOff: "GoTo off",
    navOnly: "Drive there",
    driveAndClean: "Drive and clean",
    allRooms: "Drive to all rooms and clean",
    cancelAction: "Cancel current action",
    resumeAction: "Resume current action",
    pauseAction: "Pause current action",
    sessionNoNav: "The session does not allow navigation right now",
    sessionNoClean: "The session does not allow cleaning right now",
    headingMap: "Map",
    headingRooms: "Rooms",
    drawCancel: "Cancel drawing",
    drawRoom: "Draw room",
    headingReference: "Reference map",
    fusionTitle: "Real fused map to review before the reference update",
    fusionUnavailable: "No live or fused map for an update",
    saveReference: "Save or update reference map",
    revertReference: "Revert reference map",
    closePolygon: "Close polygon",
    undoPoint: "Undo point",
    roomNameExample: "Room name (e.g. office)",
    editDone: "Stop editing",
    editRoom: "Edit: {name}",
    roomName: "Room name",
    forbiddenZone: "Keep-out (do not clean)",
    rename: "Rename",
    pointsHint: "{n} points — click selects a point, click an edge to insert one",
    pointSelected: "Point {i} of {n} selected",
    removePoint: "Remove point",
    minPoints: "A room needs at least 3 points",
    saveRoom: "Save room",
    discard: "Discard changes",
    deleteRoom: "Delete room",
    hintDraw: "Draw on the reference map. Place points; double-click or “Close polygon” finishes. Then tick “Keep-out” if needed (for example stairs).",
    hintEdit: "Click a point to select and drag it. Click an edge to insert a point. “Remove point” deletes the selected point. Then “Save room” — the 5-second refresh leaves unsaved points alone.",
    hintFusionError: "Fusion failed: {err}. Saving can still take the live map.",
    hintFusion: "Fusion for a map update: new live walls are added, live floor clears old occupancy. Save or revert here.",
    hintNoGolden: "No reference map yet — this is the live map as a candidate. “Save or update reference map” creates it.",
    hintPickRoom: "Click a room to select it. Maps match themselves once a new live map arrives. You can then turn on overlay.",
    hintGoto: "GoTo: click the map and the robot drives there immediately. A new click sets a new target.",
    hintLive: "Live map. Tap a room to select it. “Draw room” switches to the reference map.",
    hintMissionOverlay: "Mission view: overlay (reference + live). The selected mission track is drawn on top. Live and reference are disabled here.",
    hintOverlay: "Overlay: reference map and live walls on top of each other. A history track does not replace the map. Fusion for an update is under Rooms.",
    hintDefault: "Click a room to select it. Under “Missions” you plan which rooms are cleaned when.",
    savedPlans: "Saved plans",
    noPlanYet: "No cleaning plan yet. Set rooms, weekdays and a time below.",
    noRooms: "no rooms",
    running: "Running…",
    start: "Start",
    cancel: "Cancel",
    delete: "Delete",
    newPlan: "New plan",
    planNamePh: "Name, e.g. morning rooms",
    suctionLast: "Suction: as last used",
    suctionMin: "Suction: minimum",
    suctionLow: "Suction: quiet",
    suctionMed: "Suction: medium",
    suctionHigh: "Suction: strong",
    suctionMax: "Suction: maximum",
    dayMon: "Mon",
    dayTue: "Tue",
    dayWed: "Wed",
    dayThu: "Thu",
    dayFri: "Fri",
    daySat: "Sat",
    daySun: "Sun",
    startNow: "Start once immediately",
    planHelp: "With weekdays the robot drives on those days at that time. With no weekdays and “Start once immediately” it drives now and the plan leaves the list afterwards. The run stays in history.",
    savePlan: "Save plan",
    planNeedsName: "A plan needs a name and at least one room",
    pastRuns: "Past runs",
    historyTip: "Tip: tap a run to see the driven path and the overlay from then. You stay on Missions.",
    run: "Run",
    runningLower: "running",
    startedAt: "Start {time}",
    endedAt: "End {time}",
    failedRooms: "Failed: {rooms}",
    blockedRooms: "Blocked: {rooms}",
    partialMissing: "Partial — this run has no further detail.",
    minPointsShort: "At least 3 points are required",
    roomDefault: "Room {n}",
    creatingRoom: "Creating the room…",
    canvasLoading: "Loading the map…",
    canvasNone: "No drawable map.",
    canvasNoLive: "No live map — check Valetudo. Then save it under “Update”.",
    forbiddenSuffix: "(no clean)",
    once: "once",
    cardDescription: "Map matching, rooms and mission planning for Valetudo robots",
    editorEntry: "Config entry ID (empty = first instance)",
    editorRefresh: "Live refresh (seconds)",
    historyFallback: "History",
  },
  de: {
    statusLoading: "Lade…",
    statusWaiting: "Warte auf Daten…",
    statusPleaseWait: "Bitte warten…",
    tabMap: "Karte",
    tabRooms: "Räume",
    tabMissions: "Missionen",
    viewLiveMap: "Live-Karte",
    viewReference: "Referenzkarte",
    viewReferenceTrack: "Referenzkarte · Spur: {hist}",
    viewFusion: "Fusion (Referenzkarte-Update)",
    viewOverlay: "Overlay (Referenzkarte + Live-Wände)",
    viewOverlayOnly: "Overlay (nur Referenzkarte — kein Live-Match)",
    viewTrackSuffix: "{base} · Spur: {hist}",
    viewMap: "Karte",
    viewLabelReference: "Referenzkarte",
    busyNav: "Navigation wird gestartet…",
    busyDriveClean: "Anfahren und Putzen wird gestartet…",
    busyAllRooms: "Reinigung aller Räume wird gestartet…",
    busyCancel: "Aktion wird abgebrochen…",
    busyPause: "Aktion wird pausiert…",
    busyResume: "Aktion wird fortgesetzt…",
    busySaveRef: "Referenzkarte wird gespeichert…",
    busyRevertRef: "Referenzkarte wird zurückgesetzt…",
    busySaveRoom: "Raum wird gespeichert…",
    busyDeleteRoom: "Raum wird gelöscht…",
    busyRename: "Raum wird umbenannt…",
    busySavePlan: "Mission wird gespeichert…",
    busyStartMission: "Mission wird gestartet…",
    busyCancelMission: "Mission wird abgebrochen…",
    busyDeleteMission: "Mission wird gelöscht…",
    busyClosePoly: "Raum wird angelegt…",
    busyCommand: "Befehl wird ausgeführt…",
    busyMatch: "Match wird berechnet…",
    busyLoadMap: "Kartendaten werden geladen…",
    busyGoto: "Ziel wird angefahren…",
    busyClean: "Reinigung wird gestartet…",
    scanRunning: "Suchfahrt läuft…",
    ready: "Bereit",
    noReference: "keine Referenzkarte",
    noMission: "Keine Mission",
    probeApproach: "Tür-Probe: Anfahrt vor die Tür…",
    probePush: "Tür-Probe: Onboard-GoTo hinter die Tür…",
    probeReplan: "Tür blockiert — Umweg wird geplant…",
    mission: "Mission",
    failed: "Fehler",
    pausedWith: "Pausiert · {headline}",
    pausedReady: "Pausiert ({headline})",
    historyHeadline: "Historie: {label}",
    navStatus: "Navigation: {status}",
    viewDetail: "Ansicht {view}",
    roomCountOne: "1 Raum",
    roomCountMany: "{n} Räume",
    inBackground: "Im Hintergrund: {what}",
    counts: "{done} fertig · {open} offen · {blocked} blockiert",
    legendTrackNamed: "Spur {label}",
    legendTrack: "Strecke",
    legendFusion: "Fusion (Update)",
    legendRooms: "Räume",
    legendNote: "Hinweis: {text}",
    legendReference: "Referenzkarte",
    legendLiveOver: "Live darüber",
    scanHintRunning: "Suchfahrt läuft… Match {conf} (Ziel ≥ {min}%), max. 10 Min.",
    scanHintWeak: "Match schwach ({conf}, braucht ≥ {min}%). Anfahren/Putzen startet zuerst eine Suchfahrt (max. 10 Min.).",
    confNone: "keiner",
    missionViewOnlyOverlay: "In der Missionsansicht nur Overlay",
    gotoOff: "GoTo aus",
    navOnly: "Nur hin navigieren",
    driveAndClean: "Anfahren + putzen",
    allRooms: "Alle Räume anfahren + putzen",
    cancelAction: "Aktuelle Aktion abbrechen",
    resumeAction: "Aktuelle Aktion fortsetzen",
    pauseAction: "Aktuelle Aktion pausieren",
    sessionNoNav: "Session erlaubt gerade keine Navigation",
    sessionNoClean: "Session erlaubt gerade kein Putzen",
    headingMap: "Karte",
    headingRooms: "Räume",
    drawCancel: "Zeichnen abbrechen",
    drawRoom: "Raum zeichnen",
    headingReference: "Referenzkarte",
    fusionTitle: "Echte Fusionskarte zur Prüfung vor dem Referenzkarte-Update",
    fusionUnavailable: "Keine Live-/Fusionskarte für Update",
    saveReference: "Referenzkarte speichern/updaten",
    revertReference: "Referenzkarte zurücksetzen",
    closePolygon: "Polygon schließen",
    undoPoint: "Punkt zurück",
    roomNameExample: "Raumname (z.B. Büro)",
    editDone: "Bearbeiten beenden",
    editRoom: "Bearbeiten: {name}",
    roomName: "Raumname",
    forbiddenZone: "Verbotszone (nicht putzen)",
    rename: "Umbenennen",
    pointsHint: "{n} Punkte — Klick wählt einen Punkt, Klick auf eine Kante fügt einen ein",
    pointSelected: "Punkt {i} von {n} gewählt",
    removePoint: "Punkt entfernen",
    minPoints: "Ein Raum braucht mindestens 3 Punkte",
    saveRoom: "Raum speichern",
    discard: "Änderungen verwerfen",
    deleteRoom: "Raum löschen",
    hintDraw: "Zeichnen auf der Referenzkarte. Punkte setzen; Doppelklick oder „Polygon schließen“ beendet. Danach ggf. „Verbotszone“ anhaken (z. B. Treppe).",
    hintEdit: "Punkt anklicken zum Auswählen und Ziehen. Auf eine Kante klicken fügt einen Punkt ein. „Punkt entfernen“ löscht den gewählten Punkt. Danach „Raum speichern“ — der 5-Sekunden-Abruf lässt ungespeicherte Punkte in Ruhe.",
    hintFusionError: "Fusion fehlerhaft: {err}. Speichern kann trotzdem die Live-Karte übernehmen.",
    hintFusion: "Fusion zum Kartenupdate: neue Live-Wände dazu, Live-Boden räumt alte Belegung. Hier speichern oder zurücksetzen.",
    hintNoGolden: "Noch keine Referenzkarte — hier siehst du die Live-Karte als Kandidat. „Referenzkarte speichern/updaten“ legt sie an.",
    hintPickRoom: "Klicke einen Raum zum Auswählen. Die Karten werden von selbst abgeglichen, sobald eine neue Live-Karte da ist. Overlay kannst du dann einschalten.",
    hintGoto: "GoTo-Modus: Klicke auf die Karte — der Roboter fährt sofort dorthin. Neuer Klick = neues Ziel.",
    hintLive: "Live-Karte. Räume antippen zum Auswählen. „Raum zeichnen“ wechselt automatisch auf die Referenzkarte.",
    hintMissionOverlay: "Missionsansicht: Overlay (Referenz + Live). Die Spur der gewählten Mission liegt darüber. Live und Referenzkarte sind hier ausgegraut.",
    hintOverlay: "Overlay: Referenzkarte und Live-Wände übereinander. Eine Historie-Spur ersetzt die Karte nicht. Fusion zum Update findest du unter Räume.",
    hintDefault: "Klicke einen Raum zum Auswählen. Unter „Missionen“ planst du, welche Räume wann geputzt werden.",
    savedPlans: "Gespeicherte Pläne",
    noPlanYet: "Noch kein Putzplan. Unten Räume, Wochentage und Uhrzeit festlegen.",
    noRooms: "keine Räume",
    running: "Läuft…",
    start: "Starten",
    cancel: "Abbrechen",
    delete: "Löschen",
    newPlan: "Neuer Plan",
    planNamePh: "Name, z.B. Morgens Wohnbereich",
    suctionLast: "Saugstufe: wie zuletzt",
    suctionMin: "Saugstufe: Minimum",
    suctionLow: "Saugstufe: Leise",
    suctionMed: "Saugstufe: Mittel",
    suctionHigh: "Saugstufe: Stark",
    suctionMax: "Saugstufe: Maximum",
    dayMon: "Mo",
    dayTue: "Di",
    dayWed: "Mi",
    dayThu: "Do",
    dayFri: "Fr",
    daySat: "Sa",
    daySun: "So",
    startNow: "Sofort einmal starten",
    planHelp: "Mit Wochentagen fährt der Roboter an diesen Tagen zur Uhrzeit. Ohne Wochentage und mit „Sofort einmal starten“ fährt er gleich und der Plan verschwindet danach aus der Liste. Der Lauf bleibt in der Historie.",
    savePlan: "Plan speichern",
    planNeedsName: "Plan braucht einen Namen und mindestens einen Raum",
    pastRuns: "Vergangene Läufe",
    historyTip: "Tipp: Lauf antippen → gefahrene Strecke und damaliges Overlay. Du bleibst im Reiter Missionen.",
    run: "Lauf",
    runningLower: "läuft",
    startedAt: "Start {time}",
    endedAt: "Ende {time}",
    failedRooms: "Fehlgeschlagen: {rooms}",
    blockedRooms: "Blockiert: {rooms}",
    partialMissing: "Teilweise — Details fehlen in diesem Lauf.",
    minPointsShort: "Mindestens 3 Punkte nötig",
    roomDefault: "Raum {n}",
    creatingRoom: "Raum wird angelegt…",
    canvasLoading: "Karte wird geladen…",
    canvasNone: "Keine darstellbare Karte.",
    canvasNoLive: "Keine Live-Karte — Valetudo prüfen. Danach unter „Update“ speichern.",
    forbiddenSuffix: "(verboten)",
    once: "einmalig",
    cardDescription: "Karten-Matching, Räume und Missionsplanung für Valetudo-Roboter",
    editorEntry: "Config Entry ID (leer = erste Instanz)",
    editorRefresh: "Live-Refresh (Sekunden)",
    historyFallback: "Historie",
  },
};

function rsbUiLang(hass) {
  const locale = hass && hass.locale;
  const raw =
    (locale && typeof locale === "object" && locale.language) ||
    (typeof locale === "string" ? locale : "") ||
    (hass && hass.language) ||
    "";
  return String(raw).toLowerCase().startsWith("de") ? "de" : "en";
}

function rsbT(hass, key, vars) {
  const pack = RSB_UI[rsbUiLang(hass)] || RSB_UI.en;
  let text = pack[key] ?? RSB_UI.en[key] ?? key;
  if (vars) {
    for (const [name, value] of Object.entries(vars)) {
      text = text.split(`{${name}}`).join(String(value));
    }
  }
  return text;
}

class RobotsSecondBrainCard extends HTMLElement {
  static getConfigElement() {
    return document.createElement("robots-second-brain-card-editor");
  }

  static getStubConfig() {
    return { refresh_seconds: 5 };
  }

  setConfig(config) {
    this._config = { refresh_seconds: 5, ...config };
    this._mode = "view"; // view | draw | edit | goto
    // F33-G10: default map view is Overlay (falls back until live_on_golden exists).
    this._viewMode = "overlay"; // live | golden | overlay | golden_update
    this._userPickedView = false;
    this._historyPreview = null; // { runId, fusion_view, path_golden_cm, label }
    this._draft = [];
    this._selected = null;
    this._dragVertex = null;
    this._editVertex = null;
    this._unsavedRoomEdit = false;
    this._forbiddenDraft = null; // { name, value } until „Raum speichern“
    this._sideTab = "map"; // F34-G02: Karte is the default main area
    this._historyAutoApplied = false; // F34-G08: auto-show last run once
    this._zoneDebug = false; // driven by dashboard switch / config.zone_debug_entity
    this._zoneDebugOverlay = []; // [{room, zones_golden_cm: [[x1,y1,x2,y2], ...]}]
    this._zoneDebugLoadedFor = null;
    // Live rematch is armed server-side via this helper (dashboard tile).
    this._liveMatchEntity =
      this._config.live_match_entity ||
      "input_boolean.robotssecondbrain_live_matching";
    this._missionDraft = {
      name: "",
      roomIds: [],
      suction: "",
      time: "13:15",
      days: { mon: false, tue: false, wed: false, thu: false, fri: false, sat: false, sun: false },
      startNow: false,
    };
    this._payload = null;
    this._error = null;
    // F35: local in-flight action feedback (spinner + Klartext).
    this._busyDepth = 0;
    this._busyLabel = null;
    this._busyStack = [];
    this._renderShell();
  }

  get hass() {
    return this._hass;
  }

  set hass(hass) {
    this._hass = hass;
    this._syncZoneDebugFromHass();
    if (!this._started) {
      this._started = true;
      this._refresh();
      this._timer = setInterval(
        () => this._refresh({ silent: true }),
        (this._config.refresh_seconds || 5) * 1000
      );
    }
  }

  _zoneDebugEntityId() {
    return (
      this._config?.zone_debug_entity || "input_boolean.robotssecondbrain_zonen_debug"
    );
  }

  _syncZoneDebugFromHass() {
    const entityId = this._zoneDebugEntityId();
    const state = this._hass?.states?.[entityId]?.state;
    const wanted = state === "on" || this._config?.zone_debug === true;
    if (wanted === this._zoneDebug) return;
    this._zoneDebug = wanted;
    if (wanted) {
      this._loadZoneDebugOverlay()
        .then(() => this._draw())
        .catch((err) => {
          this._error = err?.message || String(err);
          this._updateChrome?.();
        });
    } else {
      this._zoneDebugOverlay = [];
      this._zoneDebugLoadedFor = null;
      this._draw?.();
    }
  }

  disconnectedCallback() {
    if (this._timer) clearInterval(this._timer);
  }

  getCardSize() {
    return 12;
  }

  async _ws(type, data = {}) {
    if (!this._hass) throw new Error("Home Assistant not ready");
    return this._hass.connection.sendMessagePromise({ type, ...data });
  }

  _isEditingText() {
    const root = this.shadowRoot;
    if (!root) return false;
    const active = root.activeElement;
    if (!active) return false;
    const tag = (active.tagName || "").toLowerCase();
    return tag === "input" || tag === "textarea" || tag === "select";
  }

  _cloneRooms(rooms) {
    return JSON.parse(JSON.stringify(rooms || []));
  }

  async _refresh({ silent = false } = {}) {
    try {
      // Unsaved polygon edits live only in the card until „Raum speichern“.
      const holdRooms = this._unsavedRoomEdit
        ? this._cloneRooms(this._payload?.rooms)
        : null;
      const entry_id = this._config.entry_id;
      // Silent polls must not flash a Busy-Spinner (F35-S04).
      this._payload = await this._ws("robots_second_brain/get_editor", {
        entry_id,
        fetch_live: true,
      });
      if (holdRooms && this._unsavedRoomEdit && this._payload) {
        this._payload.rooms = holdRooms;
      }
      if (!this._config.entry_id && this._payload?.entry_id) {
        this._config.entry_id = this._payload.entry_id;
      }
      this._syncViewMode();
      // Keep local busy/error: silent refresh must not wipe in-flight feedback.
      if (!silent && !(this._busyDepth > 0)) this._error = null;
      this._draw();
      const protect =
        silent ||
        this._busyDepth > 0 ||
        this._isEditingText() ||
        this._mode === "edit" ||
        this._mode === "draw" ||
        this._dragVertex != null ||
        this._unsavedRoomEdit;
      if (protect) {
        this._updateChromeMetaOnly();
      } else {
        this._updateChrome();
      }
    } catch (err) {
      if (!(this._busyDepth > 0)) {
        this._error = err?.message || String(err);
      }
      if (!silent) this._updateChromeMetaOnly();
    }
  }

  _entryId() {
    return this._config.entry_id || this._payload?.entry_id;
  }

  /** Always resolve against the current payload — never close over a stale room ref. */
  _selectedRoom() {
    const name = this._selected;
    if (!name || !this._payload?.rooms) return null;
    return this._payload.rooms.find((r) => r.name === name) || null;
  }

  _roomIsForbidden(room) {
    if (!room) return false;
    if (this._forbiddenDraft && this._forbiddenDraft.name === room.name) {
      return !!this._forbiddenDraft.value;
    }
    return !!room.forbidden;
  }

  _canShowGoldenUpdate() {
    const p = this._payload;
    return !!(p?.golden_update || (!p?.has_golden && p?.live));
  }

  _syncViewMode() {
    const p = this._payload;
    if (!p?.has_golden) {
      if (this._viewMode === "golden_update" && this._canShowGoldenUpdate()) {
        return;
      }
      this._viewMode = p?.live ? "live" : "live";
      if (this._mode === "draw" || this._mode === "edit") {
        this._mode = "view";
        this._draft = [];
        this._selected = null;
      }
      return;
    }
    // Prefer Overlay as the standard view until the user picks another tab.
    if (!this._userPickedView && p.live_on_golden) {
      this._viewMode = "overlay";
    } else if (this._viewMode === "overlay" && !p.live_on_golden) {
      this._viewMode = "golden";
    }
    if (this._viewMode === "golden_update" && !this._canShowGoldenUpdate()) {
      this._viewMode = p.live_on_golden && !this._userPickedView ? "overlay" : "golden";
    }
    if (!this._viewMode || (this._viewMode === "live" && !p.live && p.golden)) {
      this._viewMode =
        !this._userPickedView && p.live_on_golden ? "overlay" : "golden";
    }
  }

  /** Local-time label for mission history (F33-G01 / S23). */
  _t(key, vars) {
    return rsbT(this._hass, key, vars);
  }

  _roomCount(n) {
    const num = Number(n) || 0;
    if (num === 1) return this._t("roomCountOne");
    return this._t("roomCountMany", { n: num });
  }

  _formatMissionTime(iso) {
    if (!iso) return "—";
    try {
      const d = new Date(iso);
      if (Number.isNaN(d.getTime())) return String(iso);
      const tag = rsbUiLang(this._hass) === "de" ? "de-DE" : "en";
      return d.toLocaleString(tag, {
        dateStyle: "short",
        timeStyle: "short",
      });
    } catch (_err) {
      return String(iso);
    }
  }

  _canDrawRooms() {
    // Drawing always stores golden-cm polygons. Overlay/Live may start draw
    // mode — we auto-switch to Golden so the button is not a dead end.
    return !!this._payload?.has_golden;
  }

  _ensureGoldenForDraw() {
    if (this._viewMode === "golden") return;
    this._userPickedView = true;
    this._viewMode = "golden";
    this._syncViewMode();
  }

  _historyTrackVisible() {
    // Historie-Spur nur unter Missionen (F34-G08) — nicht auf Live/Karte/Räume.
    return (
      (this._sideTab || "map") === "mission" &&
      !!this._historyPreview &&
      Array.isArray(this._historyPreview.path_golden_cm) &&
      this._historyPreview.path_golden_cm.length > 0
    );
  }

  _resolveMissionTrack() {
    const p = this._payload;
    let goldTrack = [];
    if (this._historyTrackVisible()) {
      goldTrack = this._historyPreview.path_golden_cm;
    } else if (
      (this._sideTab || "map") !== "mission" &&
      Array.isArray(p?.mission_track_golden_cm)
    ) {
      // Aktuelle Roboter-Strecke (laufende Mission), nicht Historie.
      goldTrack = p.mission_track_golden_cm;
    }
    if (goldTrack.length > 2500) {
      const step = Math.ceil(goldTrack.length / 2500);
      goldTrack = goldTrack.filter((_, i) => i % step === 0 || i === goldTrack.length - 1);
    }
    if (!goldTrack.length) return [];
    if (this._viewMode === "live") {
      const t = p?.transform || p?.asset?.transform || null;
      if (!t) return [];
      const out = [];
      for (const pt of goldTrack) {
        if (!Array.isArray(pt) || pt.length < 2) continue;
        const mapped = transformApplyCm(Number(pt[0]), Number(pt[1]), t);
        if (mapped) out.push(mapped);
      }
      return out;
    }
    return goldTrack;
  }

  _baseMap() {
    const p = this._payload;
    if (!p) return null;
    // Historie liefert nur die Spur — nie die Basiskarte (F34-G08/G09).
    // Overlay = Referenzkarte (+ Live-Wände), nicht Historie-fusion_view.
    if (this._viewMode === "live") return p.live || null;
    if (this._viewMode === "golden_update") {
      return p.golden_update || (!p.has_golden ? p.live : null) || null;
    }
    if (this._viewMode === "overlay") {
      return p.golden || null;
    }
    return p.golden || null;
  }

  _mapViewCaption() {
    const hist =
      this._historyTrackVisible() ? this._historyPreview?.label : null;
    if (this._viewMode === "live") {
      return this._t("viewLiveMap");
    }
    if (this._viewMode === "golden") {
      return hist
        ? this._t("viewReferenceTrack", { hist })
        : this._t("viewReference");
    }
    if (this._viewMode === "golden_update") {
      return this._t("viewFusion");
    }
    if (this._viewMode === "overlay") {
      const base = this._payload?.live_on_golden
        ? this._t("viewOverlay")
        : this._t("viewOverlayOnly");
      return hist ? this._t("viewTrackSuffix", { base, hist }) : base;
    }
    return this._t("viewMap");
  }

  _renderShell() {
    if (this.shadowRoot) return;
    const root = this.attachShadow({ mode: "open" });
    root.innerHTML = `
      <style>
        :host { display: block; }
        .card {
          background: var(--ha-card-background, var(--card-background-color, #1c1c1c));
          border-radius: var(--ha-card-border-radius, 12px);
          border: var(--ha-card-border-width, 1px) solid var(--ha-card-border-color, #333);
          overflow: hidden;
          color: var(--primary-text-color, #eee);
          font-family: var(--paper-font-body1_-_font-family, Roboto, sans-serif);
          container-type: inline-size;
        }
        .header {
          display: flex; flex-wrap: wrap; gap: 8px; align-items: center;
          padding: 12px 14px 8px; justify-content: space-between;
        }
        .title { font-weight: 600; font-size: 1.05rem; }
        .status-box {
          margin: 0 12px 10px;
          padding: 10px 12px;
          border: 1px solid #3a6d8c;
          border-radius: 10px;
          background: linear-gradient(180deg, rgba(3, 169, 244, 0.12), rgba(20, 20, 20, 0.55));
          box-shadow: inset 0 0 0 1px rgba(3, 169, 244, 0.15);
        }
        .status-box.busy {
          border-color: #0288d1;
          background: linear-gradient(180deg, rgba(3, 169, 244, 0.22), rgba(20, 20, 20, 0.55));
        }
        .status-head {
          display: flex; align-items: center; gap: 10px; margin-bottom: 6px;
        }
        .status-box .status-label {
          font-size: 0.72rem; letter-spacing: 0.06em; text-transform: uppercase;
          color: #81d4fa; font-weight: 600;
        }
        .status-spinner {
          width: 16px; height: 16px; flex: 0 0 16px;
          border: 2px solid rgba(129, 212, 250, 0.25);
          border-top-color: #81d4fa;
          border-radius: 50%;
          animation: rsb-spin 0.7s linear infinite;
        }
        @keyframes rsb-spin {
          to { transform: rotate(360deg); }
        }
        .status-box .status-line { font-size: 0.9rem; line-height: 1.35; margin: 2px 0; }
        .status-box .status-line.dim { opacity: 0.78; font-size: 0.84rem; }
        .status-box.errorish {
          border-color: #c62828;
          background: linear-gradient(180deg, rgba(198, 40, 40, 0.18), rgba(20, 20, 20, 0.55));
        }
        .status-box.errorish .status-label { color: #ff8a80; }
        .status-box.errorish .status-spinner {
          border-color: rgba(255, 138, 128, 0.25);
          border-top-color: #ff8a80;
        }
        .status-assets {
          margin-top: 6px;
          display: flex;
          flex-direction: column;
          gap: 3px;
          font-size: 0.86rem;
          line-height: 1.35;
        }
        .status-assets .asset-row {
          display: flex;
          flex-wrap: wrap;
          gap: 0.35rem 0.6rem;
        }
        .status-assets .asset-name { font-weight: 600; color: #e3f2fd; }
        .status-assets .asset-phase { color: #fff; }
        .status-assets .asset-vac { opacity: 0.72; }
        .main-tabs {
          display: flex; gap: 6px; padding: 0 12px 10px;
        }
        .main-tabs button {
          flex: 1; text-align: center; padding: 10px 8px; font-weight: 600;
        }
        .layout {
          display: grid;
          grid-template-columns: minmax(0, 1fr) minmax(240px, 300px);
          gap: 12px;
          padding: 0 12px 12px;
          align-items: start;
        }
        .viewbar {
          display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 8px;
          align-items: center;
        }
        .viewbar button { flex: 1; text-align: center; min-width: 4.5rem; }
        .view-caption {
          flex: 1 1 100%;
          font-size: 0.84rem; line-height: 1.3;
          padding: 4px 2px 0; color: #b3e5fc;
        }
        .side .toolbar, .side .footer, .side .panel {
          display: flex; flex-direction: column; gap: 8px; padding: 0;
        }
        .side .toolbar button, .side .footer button, .side .panel button {
          width: 100%; text-align: left;
        }
        .room-name { font-weight: 600; font-size: 0.95rem; }
        .panel-title {
          font-size: 0.75rem; letter-spacing: 0.03em;
          text-transform: uppercase; opacity: 0.65; margin-top: 4px;
        }
        .mission-item, .history-item {
          border: 1px solid #3c3c3c; border-radius: 8px; padding: 8px;
          display: flex; flex-direction: column; gap: 6px; font-size: 0.84rem;
        }
        .history-item {
          cursor: pointer; transition: border-color 0.12s, background 0.12s;
        }
        .history-item:hover { border-color: #03a9f4; }
        .history-item.selected {
          border-color: #03a9f4; background: rgba(3, 169, 244, 0.12);
        }
        .history-item .times { opacity: 0.8; font-size: 0.78rem; }
        .history-item .outcome { margin-top: 0.25rem; font-size: 0.8rem; line-height: 1.35; }
        .history-item .outcome .ok { color: #81c784; }
        .history-item .outcome .bad { color: #ef9a9a; }
        .history-item .outcome .err { color: #ffcc80; margin-top: 0.15rem; }
        .checks { display: flex; flex-wrap: wrap; gap: 6px 12px; font-size: 0.84rem; }
        .checks label { display: inline-flex; gap: 4px; align-items: center; }
        /* F33 UX: clickable = blue; disabled = grey; active mode = orange; click feedback. */
        button {
          background: var(--primary-color, #03a9f4);
          color: #fff; border: 1px solid transparent; border-radius: 8px;
          padding: 6px 10px; cursor: pointer; font: inherit;
          transition: transform 0.08s ease, filter 0.08s ease, box-shadow 0.08s ease;
        }
        button.primary { background: var(--primary-color, #03a9f4); border-color: transparent; color: #fff; }
        button.warn { background: #8b2942; border-color: transparent; color: #fff; }
        /* Active selection/mode (tabs, viewbar, GoTo, Fusion) — same orange. */
        button.is-active,
        button.goto-active {
          background: #ef6c00; border-color: transparent; color: #fff;
          box-shadow: 0 0 0 1px rgba(239, 108, 0, 0.45);
        }
        button:active:not(:disabled), button.clicked:not(:disabled) {
          transform: scale(0.96);
          filter: brightness(0.82);
        }
        button:disabled {
          background: #4a4a4a; color: #9e9e9e; border-color: #555;
          opacity: 0.7; cursor: default; transform: none; filter: none;
          box-shadow: none;
        }
        [hidden] { display: none !important; }
        .stage {
          position: relative;
          background: #111; border-radius: 8px; overflow: hidden;
          min-height: 280px;
        }
        canvas { display: block; width: 100%; height: auto; touch-action: none; cursor: crosshair; }
        .legend {
          display: flex; flex-wrap: wrap; gap: 10px 14px;
          padding: 8px 2px 0; font-size: 0.78rem; color: #b0b0b0;
        }
        .legend span { display: inline-flex; align-items: center; gap: 5px; }
        .legend i {
          display: inline-block; width: 11px; height: 11px; border-radius: 2px;
        }
        .hint { opacity: 0.7; padding: 8px 2px 0; font-size: 0.85rem; }
        @container (max-width: 720px) {
          .layout { grid-template-columns: 1fr; }
        }
        input[type="text"], input[type="number"], input[type="time"], select {
          background: #2a2a2a;
          color: #f0f0f0;
          caret-color: #f0f0f0;
          border: 1px solid #666;
          border-radius: 6px;
          padding: 6px 8px;
          min-width: 140px;
        }
        input.field {
          background: #f7f7f7;
          color: #1a1a1a;
          caret-color: #1a1a1a;
          border: 2px solid #64b5f6;
          width: 100%;
          min-width: 0;
          box-sizing: border-box;
        }
        input.field::placeholder { color: #5c5c5c; }
        select {
          background: #2a2a2a; color: #f0f0f0; border: 1px solid #666;
          border-radius: 6px; padding: 6px 8px;
        }
      </style>
      <div class="card">
        <div class="header">
          <div class="title">RobotsSecondBrain</div>
        </div>
        <div class="status-box" id="statusbox" aria-busy="false">
          <div class="status-head">
            <div class="status-label">Status</div>
            <div class="status-spinner" id="status-spinner" hidden></div>
          </div>
          <div class="status-line" id="status-main">Loading…</div>
          <div class="status-line dim" id="status-detail"></div>
          <div class="status-assets" id="status-assets" hidden></div>
        </div>
        <div class="main-tabs" id="maintabs">
          <button type="button" id="tab-map">Map</button>
          <button type="button" id="tab-room">Rooms</button>
          <button type="button" id="tab-mission">Missions</button>
        </div>
        <div class="layout">
          <div class="mapcol">
            <div class="stage"><canvas id="c"></canvas></div>
            <div class="viewbar" id="viewbar"></div>
            <div class="legend" id="maplegend"></div>
            <div class="hint" id="hint"></div>
          </div>
          <aside class="side">
            <div id="panel-map"><div class="toolbar" id="toolbar"></div></div>
            <div id="panel-room"><div class="footer" id="footer"></div></div>
            <div id="panel-mission" class="panel"></div>
          </aside>
        </div>
      </div>
    `;
    this._canvas = root.getElementById("c");
    this._ctx = this._canvas.getContext("2d");
    this._canvas.addEventListener("pointerdown", (e) => this._onPointerDown(e));
    this._canvas.addEventListener("pointermove", (e) => this._onPointerMove(e));
    this._canvas.addEventListener("pointerup", () => {
      const dragged = this._dragVertex != null;
      this._dragVertex = null;
      if (dragged && this._mode === "edit") this._updateChrome();
    });
    this._canvas.addEventListener("dblclick", (e) => this._onDblClick(e));
    for (const name of ["map", "room", "mission"]) {
      root.getElementById(`tab-${name}`).addEventListener("click", () => {
        this._sideTab = name;
        // Missionsansicht: Overlay (nicht Fusion) — Live/Referenzkarte ausgrauen.
        if (name === "mission" && this._viewMode !== "overlay") {
          const p = this._payload;
          if (p?.live_on_golden || p?.has_golden) {
            this._userPickedView = true;
            this._viewMode = "overlay";
          }
        }
        if (name === "mission") {
          this._maybeApplyLastHistory(this._payload);
        }
        this._applySideTab();
        this._draw();
        this._updateChrome();
      });
    }
    this._applySideTab();
  }

  _applySideTab() {
    const root = this.shadowRoot;
    if (!root) return;
    const tab = this._sideTab || "map";
    for (const name of ["map", "room", "mission"]) {
      const panel = root.getElementById(`panel-${name}`);
      const button = root.getElementById(`tab-${name}`);
      if (panel) panel.hidden = name !== tab;
      if (button) {
        button.classList.toggle("is-active", name === tab);
        button.classList.remove("primary", "goto-active");
        button.setAttribute("aria-pressed", name === tab ? "true" : "false");
      }
    }
  }

  _missionViewLocksLiveGolden() {
    return (this._sideTab || "map") === "mission";
  }

  _viewLabel() {
    if (this._viewMode === "live") return "Live";
    if (this._viewMode === "overlay") return "Overlay";
    if (this._viewMode === "golden_update") return "Fusion";
    return this._t("viewLabelReference");
  }

  _busyLabelForAction(label) {
    const raw = String(label || "").trim();
    const pairs = [
      ["navOnly", "busyNav"],
      ["driveAndClean", "busyDriveClean"],
      ["allRooms", "busyAllRooms"],
      ["cancelAction", "busyCancel"],
      ["pauseAction", "busyPause"],
      ["resumeAction", "busyResume"],
      ["saveReference", "busySaveRef"],
      ["revertReference", "busyRevertRef"],
      ["saveRoom", "busySaveRoom"],
      ["deleteRoom", "busyDeleteRoom"],
      ["rename", "busyRename"],
      ["savePlan", "busySavePlan"],
      ["start", "busyStartMission"],
      ["cancel", "busyCancelMission"],
      ["delete", "busyDeleteMission"],
      ["closePolygon", "busyClosePoly"],
    ];
    for (const [labelKey, busyKey] of pairs) {
      if (raw === this._t(labelKey)) return this._t(busyKey);
    }
    return raw ? `${raw}…` : this._t("busyCommand");
  }

  _busyLabelForWs(type) {
    const key = String(type || "").replace(/^robots_second_brain\//, "");
    const map = {
      navigate_to_room: "busyNav",
      navigate_to_point: "busyGoto",
      clean_rooms: "busyClean",
      cancel_navigation: "busyCancel",
      pause_action: "busyPause",
      resume_action: "busyResume",
      save_golden: "busySaveRef",
      revert_golden: "busyRevertRef",
      upsert_room: "busySaveRoom",
      remove_room: "busyDeleteRoom",
      rename_room: "busyRename",
      start_mission: "busyStartMission",
      cancel_mission: "busyCancelMission",
      delete_mission: "busyDeleteMission",
      upsert_mission: "busySavePlan",
      match: "busyMatch",
      get_editor: "busyLoadMap",
    };
    return map[key] ? this._t(map[key]) : this._t("busyCommand");
  }

  _beginBusy(label) {
    this._busyDepth = (this._busyDepth || 0) + 1;
    this._busyStack = this._busyStack || [];
    this._busyStack.push(label || this._t("busyCommand"));
    this._busyLabel = this._busyStack[this._busyStack.length - 1];
    this._error = null;
    this._updateChromeMetaOnly();
  }

  _endBusy() {
    if (!this._busyDepth) return;
    this._busyDepth = Math.max(0, this._busyDepth - 1);
    this._busyStack = this._busyStack || [];
    this._busyStack.pop();
    this._busyLabel = this._busyDepth
      ? this._busyStack[this._busyStack.length - 1]
      : null;
    this._updateChromeMetaOnly();
  }

  async _runBusy(label, fn) {
    this._beginBusy(label);
    try {
      return await fn();
    } finally {
      this._endBusy();
    }
  }

  _serverBusyReason(p) {
    if (!p?.state) return null;
    // A match that is still running keeps the status spinner. Debug-only
    // rematch flags do not.
    const mv = p.missions?.mission_view;
    if (mv && mv.busy && mv.headline) return mv.headline;
    const fleet = Array.isArray(p.fleet) ? p.fleet : [];
    for (const asset of fleet) {
      if (asset?.session_busy && asset.session_headline) {
        return asset.session_headline;
      }
    }
    const sv = p.state.session_view;
    if (sv && sv.busy && sv.headline) return sv.headline;
    if (p.state.match_in_progress) return this._t("busyMatch");
    if (p.state.scan?.status === "scanning") return this._t("scanRunning");
    const nav = p.state.navigation?.status;
    if (nav && nav !== "idle" && nav !== "arrived" && nav !== "cancelled") {
      return `Navigation: ${nav}…`;
    }
    return null;
  }

  _assetDisplayName(asset, p) {
    const raw =
      asset?.title ||
      asset?.vacuum_name ||
      asset?.friendly_name ||
      "";
    const name = String(raw || "").trim();
    // Never show the system/integration label as if it were the robot.
    if (
      !name ||
      /^robots.?second.?brain$/i.test(name) ||
      name === String(p?.title || "").trim()
    ) {
      const vac = String(asset?.vacuum_entity || p?.vacuum_entity || "").trim();
      if (vac) {
        // vacuum.valetudo_mi_robot_v1 → mi_robot_v1
        const leaf = vac.includes(".") ? vac.split(".").pop() : vac;
        return leaf.replace(/_/g, " ");
      }
      return "Roboter";
    }
    return name;
  }

  _renderStatusAssets(host, p) {
    if (!host) return;
    const fleet = Array.isArray(p?.fleet) && p.fleet.length
      ? p.fleet
      : [
          {
            title: null,
            vacuum_entity: p?.vacuum_entity,
            session_headline: p?.state?.session_view?.headline,
            session_busy: p?.state?.session_view?.busy,
            vacuum_state: null,
            confidence: p?.state?.confidence,
          },
        ];
    host.innerHTML = "";
    host.hidden = false;
    for (const asset of fleet) {
      const row = document.createElement("div");
      row.className = "asset-row";
      const name = document.createElement("span");
      name.className = "asset-name";
      name.textContent = this._assetDisplayName(asset, p);
      const phase = document.createElement("span");
      phase.className = "asset-phase";
      const phaseName =
        asset.session_headline ||
        asset.session_view?.headline ||
        this._t("ready");
      const sessionPhase =
        asset.session_phase || asset.session_view?.phase || "";
      phase.textContent = phaseName;
      row.append(name, phase);
      // After a failed probe/nav Valetudo often stays MQTT-paused. Do not
      // append "(paused)" next to "Fehler" — that reads as user pause.
      const vacState = String(asset.vacuum_state || "").toLowerCase();
      const hideVacPaused =
        sessionPhase === "failed" &&
        (vacState === "paused" || vacState === "idle");
      if (asset.vacuum_state && !hideVacPaused) {
        const vac = document.createElement("span");
        vac.className = "asset-vac";
        vac.textContent = `(${asset.vacuum_state})`;
        row.append(vac);
      }
      host.append(row);
    }
  }

  _updateChromeMetaOnly() {
    const root = this.shadowRoot;
    if (!root) return;
    const p = this._payload;
    const box = root.getElementById("statusbox");
    const main = root.getElementById("status-main");
    const detail = root.getElementById("status-detail");
    const assetsEl = root.getElementById("status-assets");
    const spinner = root.getElementById("status-spinner");
    if (!box || !main || !detail) return;

    const localBusy = (this._busyDepth || 0) > 0 && !!this._busyLabel;
    const serverBusy = this._serverBusyReason(p);
    const showSpinner = localBusy || !!serverBusy;

    if (spinner) spinner.hidden = !showSpinner;
    box.classList.toggle("busy", showSpinner);
    box.setAttribute("aria-busy", showSpinner ? "true" : "false");

    if (this._error && !localBusy) {
      box.classList.add("errorish");
      box.classList.remove("busy");
      if (spinner) spinner.hidden = true;
      box.setAttribute("aria-busy", "false");
      main.textContent = this._error;
      detail.textContent = p
        ? `${p.title || "RobotsSecondBrain"} · ${this._t("viewDetail", { view: this._viewLabel() })}`
        : "";
      if (assetsEl) {
        assetsEl.hidden = true;
        assetsEl.innerHTML = "";
      }
      return;
    }
    box.classList.remove("errorish");

    if (localBusy) {
      main.textContent = this._busyLabel;
      detail.textContent = serverBusy
        ? this._t("inBackground", { what: serverBusy.replace(/…$/, "") })
        : p
          ? `${this._t("viewDetail", { view: this._viewLabel() })} · ${this._roomCount(p.rooms?.length || 0)}`
          : this._t("statusPleaseWait");
      if (p) this._renderStatusAssets(assetsEl, p);
      return;
    }

    if (!p) {
      main.textContent = showSpinner
        ? serverBusy || this._t("statusLoading")
        : this._t("statusWaiting");
      detail.textContent = "";
      if (assetsEl) {
        assetsEl.hidden = true;
        assetsEl.innerHTML = "";
      }
      return;
    }

    const paused = !!p.state?.action_paused;
    const mv = p.missions?.mission_view;
    const sv = p.state?.session_view;
    const missionBusy = !!(mv && mv.busy);
    const sessionFailed = sv?.phase === "failed";
    const navStatus = String(p.state?.navigation?.status || "");
    const navProbing =
      navStatus === "probe_approach" ||
      navStatus === "probe_push" ||
      navStatus === "sticky_replan";
    let headline = this._t("noMission");
    if (navProbing) {
      const msg = String(p.state?.navigation?.message || "").trim();
      if (navStatus === "probe_approach") {
        headline = msg || this._t("probeApproach");
      } else if (navStatus === "probe_push") {
        headline = msg || this._t("probePush");
      } else {
        headline = msg || this._t("probeReplan");
      }
    } else if (sessionFailed) {
      // Nav/Probe-Fail without an active mission must not look like "idle".
      headline = sv.headline || this._t("failed");
    } else if (mv && (mv.busy || mv.headline)) {
      headline = mv.headline || this._t("mission");
    } else if (sv?.busy && sv.headline) {
      headline = sv.headline;
    } else if (navStatus && navStatus !== "idle" && navStatus !== "arrived") {
      headline = this._t("navStatus", { status: navStatus });
    }
    if (paused && !sessionFailed && !navProbing && missionBusy) {
      headline = this._t("pausedWith", { headline });
    } else if (paused && !sessionFailed && !navProbing && !missionBusy) {
      headline = this._t("pausedReady", { headline: (sv && sv.headline) || this._t("ready") });
    }
    // Historie-Headline nur im Missionsreiter mit sichtbarer Spur.
    if (this._historyTrackVisible() && !missionBusy && !sessionFailed && !navProbing) {
      headline = this._t("historyHeadline", {
        label: this._historyPreview.label || this._t("run"),
      });
    }
    if (serverBusy && headline === this._t("noMission")) {
      headline = serverBusy;
    }

    main.textContent = headline;

    const detailBits = [];
    if (navProbing && p.state?.navigation?.message) {
      detailBits.push(String(p.state.navigation.message));
    } else if (sessionFailed && (sv.detail || sv.last_error)) {
      detailBits.push(String(sv.detail || sv.last_error));
    } else if (mv && (mv.busy || mv.detail || mv.counts)) {
      if (mv.detail) detailBits.push(mv.detail);
      const counts = mv.counts || {};
      if (counts.done != null || counts.pending != null) {
        detailBits.push(
          this._t("counts", {
            done: counts.done || 0,
            open: (counts.pending || 0) + (counts.deferred || 0),
            blocked: counts.blocked || 0,
          })
        );
      }
      if (mv.mission_name) detailBits.push(mv.mission_name);
    } else {
      if (!p.has_golden) detailBits.push(this._t("noReference"));
      detailBits.push(this._t("viewDetail", { view: this._viewLabel() }));
      detailBits.push(this._roomCount(p.rooms?.length || 0));
      const conf = p.state?.confidence;
      if (conf != null && conf !== "") {
        detailBits.push(`${Math.round(Number(conf) * 100)}%`);
      }
    }
    detail.textContent = detailBits.filter(Boolean).join(" · ");
    this._renderStatusAssets(assetsEl, p);
  }

  /** Active GoTo route in the current view frame (F13-G08…G10 / F11 scan). */
  _resolveNavPathAndGoal() {
    const p = this._payload;
    const st = p?.state || {};
    const scan = st.scan || {};
    const t = p?.transform || p?.asset?.transform || null;
    let livePath = Array.isArray(st.last_nav_path_cm) ? st.last_nav_path_cm : [];
    let goldPath = Array.isArray(st.last_nav_path_golden_cm)
      ? st.last_nav_path_golden_cm
      : [];
    let liveGoal = Array.isArray(st.last_nav_goal_cm) ? st.last_nav_goal_cm : null;
    let goldGoal = Array.isArray(st.last_nav_goal_golden_cm)
      ? st.last_nav_goal_golden_cm
      : null;
    // Scan GoTo hops may only live under scan.* until coordinator mirrors them.
    if (!livePath.length && Array.isArray(scan.path_cm) && scan.path_cm.length) {
      livePath = scan.path_cm;
    }
    if (!liveGoal && Array.isArray(scan.target_cm) && scan.target_cm.length >= 2) {
      liveGoal = scan.target_cm;
    }
    const wantLive = this._viewMode === "live";
    const mapPts = (pts, fn) => {
      if (!t || !pts.length) return [];
      const out = [];
      for (const pt of pts) {
        if (!Array.isArray(pt) || pt.length < 2) continue;
        const mapped = fn(Number(pt[0]), Number(pt[1]), t);
        if (mapped) out.push(mapped);
      }
      return out;
    };
    if (wantLive) {
      if (livePath.length) return { path: livePath, goal: liveGoal };
      const mapped = mapPts(goldPath, transformApplyCm);
      const goal =
        liveGoal ||
        (goldGoal && goldGoal.length >= 2
          ? transformApplyCm(goldGoal[0], goldGoal[1], t)
          : null);
      return { path: mapped, goal };
    }
    if (goldPath.length) return { path: goldPath, goal: goldGoal };
    const mapped = mapPts(livePath, transformInvertCm);
    const goal =
      goldGoal ||
      (liveGoal && liveGoal.length >= 2
        ? transformInvertCm(liveGoal[0], liveGoal[1], t)
        : null);
    return { path: mapped, goal };
  }

  _wireTextInput(input, onChange) {
    // Keep Lovelace/HA from stealing keystrokes while renaming.
    for (const evt of ["keydown", "keyup", "keypress", "input"]) {
      input.addEventListener(evt, (e) => e.stopPropagation());
    }
    input.addEventListener("input", () => onChange(input.value));
    return input;
  }

  _updateChrome() {
    const root = this.shadowRoot;
    if (!root) return;
    const p = this._payload;
    const maplegend = root.getElementById("maplegend");
    const hint = root.getElementById("hint");
    const toolbar = root.getElementById("toolbar");
    const footer = root.getElementById("footer");
    const viewbar = root.getElementById("viewbar");
    const tabMap = root.getElementById("tab-map");
    const tabRoom = root.getElementById("tab-room");
    const tabMission = root.getElementById("tab-mission");
    if (tabMap) tabMap.textContent = this._t("tabMap");
    if (tabRoom) tabRoom.textContent = this._t("tabRooms");
    if (tabMission) tabMission.textContent = this._t("tabMissions");

    // Historie-Auto nur im Missionsreiter — nicht unter Karte/Live (F34-G08).
    if ((this._sideTab || "map") === "mission") {
      this._maybeApplyLastHistory(p);
    }
    this._updateChromeMetaOnly();

    if (!p) {
      return;
    }

    if (maplegend) {
      const trackBit = this._historyTrackVisible()
        ? `<span><i style="background:${MAP_PALETTE.track}"></i>${this._t("legendTrackNamed", { label: this._historyPreview.label || this._t("historyFallback") })}</span>`
        : `<span><i style="background:${MAP_PALETTE.track}"></i>${this._t("legendTrack")}</span>`;
      if (this._viewMode === "golden_update") {
        maplegend.innerHTML =
          `<span><i style="background:${MAP_PALETTE.fusionWall}"></i>${this._t("legendFusion")}</span>` +
          `<span><i style="background:${MAP_PALETTE.rooms[0]}"></i>${this._t("legendRooms")}</span>` +
          (p.golden_update_error
            ? `<span>${this._t("legendNote", { text: String(p.golden_update_error).slice(0, 80) })}</span>`
            : "");
      } else if (this._viewMode === "live") {
        maplegend.innerHTML =
          `<span><i style="background:${MAP_PALETTE.liveWall}"></i>Live</span>` + trackBit;
      } else if (this._viewMode === "overlay") {
        maplegend.innerHTML =
          `<span><i style="background:${MAP_PALETTE.goldenWall}"></i>${this._t("legendReference")}</span>` +
          `<span><i style="background:${MAP_PALETTE.liveWall}"></i>${this._t("legendLiveOver")}</span>` +
          trackBit +
          `<span><i style="background:${MAP_PALETTE.rooms[0]}"></i>${this._t("legendRooms")}</span>`;
      } else {
        maplegend.innerHTML =
          `<span><i style="background:${MAP_PALETTE.goldenWall}"></i>${this._t("legendReference")}</span>` +
          trackBit +
          `<span><i style="background:${MAP_PALETTE.rooms[0]}"></i>${this._t("legendRooms")}</span>`;
      }
    }

    toolbar.innerHTML = "";
    footer.innerHTML = "";
    if (viewbar) viewbar.innerHTML = "";

    const minConf = Number(p.min_confidence_post ?? p.state?.min_confidence_post ?? 0.60);
    const scanning =
      p.state?.session_view?.phase === "ensuring_match" ||
      p.state?.scan?.status === "scanning";
    const scanConf = p.state?.scan?.confidence;
    const conf =
      scanning && scanConf != null ? scanConf : p.state?.confidence;
    const navReady =
      typeof p.nav_ready === "boolean"
        ? p.nav_ready
        : conf != null && Number(conf) >= minConf - 1e-9;
    const confText =
      conf == null ? this._t("confNone") : `${Math.round(Number(conf) * 100)}%`;
    const minText = `${Math.round(minConf * 100)}%`;
    const scanHint = scanning
      ? this._t("scanHintRunning", { conf: confText, min: minText })
      : !navReady
        ? this._t("scanHintWeak", { conf: confText, min: minText })
        : "";

    const btn = (label, onClick, cls = "", disabled = false, title = "", busyLabel = null) => {
      const b = document.createElement("button");
      b.textContent = label;
      if (cls) b.className = cls;
      b.disabled = !!disabled;
      if (title) b.title = title;
      const viewNames = [
        "Live",
        "Overlay",
        "Fusion",
        "GoTo",
        this._t("viewLabelReference"),
        this._t("gotoOff"),
      ].map((s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
      if (new RegExp(`^(${viewNames.join("|")})$`).test(String(label).trim())) {
        b.setAttribute(
          "aria-pressed",
          /\b(is-active|goto-active)\b/.test(cls || "") ? "true" : "false"
        );
      }
      b.addEventListener("click", async (ev) => {
        if (b.disabled) return;
        b.classList.add("clicked");
        window.setTimeout(() => b.classList.remove("clicked"), 160);
        let startedBusy = false;
        try {
          const result = onClick(ev);
          if (result && typeof result.then === "function") {
            // F35-G01/G10: only async work gets spinner + Klartext.
            this._beginBusy(
              busyLabel || this._busyLabelForAction(label)
            );
            startedBusy = true;
            await result;
          }
        } catch (err) {
          // F07-S24 / F08-S24: never paint a success chrome after a failed action.
          this._error = err?.message || String(err);
          this._updateChrome();
        } finally {
          if (startedBusy) this._endBusy();
        }
      });
      return b;
    };

    const missionLocks = this._missionViewLocksLiveGolden();
    // Overlay = Live auf Referenz. Historie-fusion_view zählt nicht als Overlay-Daten.
    const overlayAvailable = missionLocks
      ? !!(p.live_on_golden || p.has_golden)
      : !!p.live_on_golden;
    const setView = (mode) => {
      if (mode === "overlay" && !overlayAvailable) return;
      if (mode === "live" && (!p.live || missionLocks)) return;
      if (mode === "golden" && (!p.has_golden || missionLocks)) return;
      if (mode === "golden_update" && !this._canShowGoldenUpdate()) return;
      this._userPickedView = true;
      this._viewMode = mode;
      if (mode !== "golden" && (this._mode === "draw" || this._mode === "edit")) {
        this._mode = "view";
        this._draft = [];
        this._selected = null;
      }
      // Fusion (Update-Vorschau) ist nur unter Räume — GoTo dort aus (F32-S07).
      if (mode === "golden_update" && this._mode === "goto") {
        this._mode = "view";
      }
      // GoTo stays active across Live/Golden/Overlay (F13-G08…G10).
      this._draw();
      this._updateChrome();
    };

    if ((p.has_golden || p.live) && viewbar) {
      const liveDisabled = !p.live || missionLocks;
      const refDisabled = !p.has_golden || missionLocks;
      viewbar.append(
        btn(
          "Live",
          () => setView("live"),
          this._viewMode === "live" ? "is-active" : "",
          liveDisabled,
          missionLocks ? this._t("missionViewOnlyOverlay") : ""
        ),
        btn(
          this._t("viewLabelReference"),
          () => setView("golden"),
          this._viewMode === "golden" ? "is-active" : "",
          refDisabled,
          missionLocks ? this._t("missionViewOnlyOverlay") : ""
        ),
        btn(
          "Overlay",
          () => setView("overlay"),
          this._viewMode === "overlay" ? "is-active" : "",
          !overlayAvailable
        )
      );
      // Echte Fusion (Kartenupdate) sitzt nur in der Räume-Buttonliste (F32/F34-S16),
      // damit unter der Karte immer nur Live / Referenzkarte / Overlay stehen.
      const caption = document.createElement("div");
      caption.className = "view-caption";
      caption.id = "viewcaption";
      caption.textContent = this._mapViewCaption();
      viewbar.append(caption);
    }

    const onUpdateView = this._viewMode === "golden_update";
    const heading = (text) => {
      const el = document.createElement("div");
      el.className = "panel-title";
      el.textContent = text;
      return el;
    };

    const sessionView = p.state?.session_view || null;
    const allowed = sessionView?.allowed_actions || {};
    const missionView = p.missions?.mission_view || null;
    const sessionBusy = !!sessionView?.busy;
    const missionBusy = !!missionView?.busy;
    const actionBusy =
      !!p.state?.action_paused ||
      scanning ||
      sessionBusy ||
      missionBusy ||
      (p.state?.navigation?.status && p.state.navigation.status !== "idle");
    const paused = !!p.state?.action_paused;
    // Keep weak-match clickable (backend starts scan). Block only when the
    // session is already busy or explicitly forbids the action.
    const canNavigate =
      allowed.start_navigate !== false && !scanning && !sessionBusy;
    const canClean =
      !scanning &&
      !sessionBusy &&
      (allowed.start_navigate !== false || allowed.start_clean !== false);
    const canPause = allowed.pause !== false && actionBusy && !paused;
    const canResume = paused && allowed.resume !== false;

    // --- Karte panel ---
    toolbar.append(heading(this._t("headingMap")));
    if (!onUpdateView) {
      toolbar.append(
        btn(
          this._mode === "goto" ? this._t("gotoOff") : "GoTo",
          () => {
            // F13-S07: activating GoTo ends draw/edit.
            if (this._mode === "goto") {
              this._mode = "view";
            } else {
              this._mode = "goto";
              this._draft = [];
              this._selected = null;
              this._historyPreview = null;
            }
            this._sideTab = "map";
            this._draw();
            this._updateChrome();
          },
          this._mode === "goto" ? "goto-active" : "",
          !(p.has_golden || p.live),
          scanHint
        )
      );
      if (this._selected) {
        toolbar.append(
          btn(
            this._t("navOnly"),
            async () => {
              this._historyPreview = null;
              this._payload = await this._ws("robots_second_brain/navigate_to_room", {
                entry_id: this._entryId(),
                room: this._selected,
              });
              this._draw();
              this._updateChrome();
            },
            "",
            !canNavigate,
            !canNavigate
              ? scanning
                ? scanHint
                : allowed.start_navigate === false
                  ? this._t("sessionNoNav")
                  : scanHint
              : ""
          ),
          btn(
            this._t("driveAndClean"),
            async () => {
              this._historyPreview = null;
              this._payload = await this._ws("robots_second_brain/clean_rooms", {
                entry_id: this._entryId(),
                rooms: [this._selected],
                navigate: true,
              });
              this._draw();
              this._updateChrome();
            },
            "",
            !canClean,
            !canClean
              ? scanning
                ? scanHint
                : this._t("sessionNoClean")
              : ""
          )
        );
      }
      toolbar.append(
        btn(
          this._t("allRooms"),
          async () => {
            this._historyPreview = null;
            this._payload = await this._ws("robots_second_brain/clean_rooms", {
              entry_id: this._entryId(),
              navigate: true,
            });
            this._draw();
            this._updateChrome();
          },
          "",
          !canClean,
          !canClean
            ? scanning
              ? scanHint
              : this._t("sessionNoClean")
            : ""
        ),
        btn(
          this._t("cancelAction"),
          async () => {
            this._payload = await this._ws("robots_second_brain/cancel_navigation", {
              entry_id: this._entryId(),
            });
            this._draw();
            this._updateChrome();
          },
          "primary"
          // Always clickable: idle cancel is a harmless no-op / clear (F34-G04).
        ),
        btn(
          paused ? this._t("resumeAction") : this._t("pauseAction"),
          async () => {
            const type = paused
              ? "robots_second_brain/resume_action"
              : "robots_second_brain/pause_action";
            this._payload = await this._ws(type, {
              entry_id: this._entryId(),
            });
            this._draw();
            this._updateChrome();
          },
          "primary",
          paused ? !canResume : !canPause
        )
      );
    }

    // --- Räume panel ---
    footer.append(
      heading(this._t("headingRooms")),
      btn(
        this._mode === "draw" ? this._t("drawCancel") : this._t("drawRoom"),
        () => {
          if (!this._canDrawRooms()) return;
          if (this._mode !== "draw") {
            this._ensureGoldenForDraw();
            this._mode = "draw";
          } else {
            this._mode = "view";
          }
          this._draft = [];
          this._selected = null;
          this._sideTab = "room";
          this._draw();
          this._updateChrome();
        },
        this._mode === "draw" ? "primary" : "",
        !this._canDrawRooms()
      )
    );
    footer.append(
      heading(this._t("headingReference")),
      btn(
        "Fusion",
        () => setView("golden_update"),
        this._viewMode === "golden_update" ? "is-active" : "",
        !this._canShowGoldenUpdate(),
        this._canShowGoldenUpdate()
          ? this._t("fusionTitle")
          : this._t("fusionUnavailable")
      ),
      btn(this._t("saveReference"), async () => {
        this._payload = await this._ws("robots_second_brain/save_golden", {
          entry_id: this._entryId(),
          keep_rooms: true,
        });
        this._viewMode = "golden";
        this._syncViewMode();
        this._error = null;
        this._draw();
        this._updateChrome();
      }, "primary", !p.live && !p.golden_update),
      btn(
        this._t("revertReference"),
        async () => {
          this._payload = await this._ws("robots_second_brain/revert_golden", {
            entry_id: this._entryId(),
          });
          this._viewMode = "golden";
          this._syncViewMode();
          this._error = null;
          this._draw();
          this._updateChrome();
        },
        "",
        !p.has_previous_golden
      )
    );
    if (this._mode === "draw") {
      footer.append(
        btn(this._t("closePolygon"), () => this._finishDraft(), "primary"),
        btn(this._t("undoPoint"), () => {
          this._draft.pop();
          this._draw();
        })
      );
      const name = document.createElement("input");
      name.type = "text";
      name.className = "field";
      name.placeholder = this._t("roomNameExample");
      name.id = "roomname";
      name.value = this._draftName || "";
      this._wireTextInput(name, (v) => (this._draftName = v));
      footer.append(name);
    }

    if (this._selected) {
      const selectedRoom = (p.rooms || []).find((r) => r.name === this._selected);
      const displayName =
        selectedRoom?.label || selectedRoom?.name || this._selected;
      const editingThis = this._mode === "edit";
      const pointCount = (selectedRoom?.polygon_cm || []).length;
      const shown = document.createElement("div");
      shown.id = "room-display-name";
      shown.className = "room-name";
      shown.textContent = displayName;
      footer.append(
        shown,
        btn(editingThis ? this._t("editDone") : this._t("editRoom", { name: displayName }), () => {
          this._mode = editingThis ? "view" : "edit";
          if (this._mode === "edit") this._editVertex = null;
          this._sideTab = "room";
          this._draw();
          this._updateChrome();
        }, "primary")
      );
      if (editingThis) {
        const labelInput = document.createElement("input");
        labelInput.type = "text";
        labelInput.className = "field";
        labelInput.placeholder = this._t("roomName");
        labelInput.id = "rename-label";
        labelInput.autocomplete = "off";
        labelInput.spellcheck = false;
        labelInput.value = this._renameLabel ?? displayName;
        this._wireTextInput(labelInput, (v) => (this._renameLabel = v));
        const forbiddenRow = document.createElement("label");
        forbiddenRow.className = "field";
        forbiddenRow.style.display = "flex";
        forbiddenRow.style.alignItems = "center";
        forbiddenRow.style.gap = "8px";
        const forbiddenCb = document.createElement("input");
        forbiddenCb.type = "checkbox";
        forbiddenCb.checked = this._roomIsForbidden(selectedRoom);
        // Stop Lovelace from swallowing the click; always resolve room by name
        // (silent refresh replaces room objects — a closed-over ref goes stale).
        forbiddenCb.addEventListener("click", (e) => e.stopPropagation());
        // F34-G06 / F34-S09: only local draft until „Raum speichern“.
        forbiddenCb.addEventListener("change", (e) => {
          e.stopPropagation();
          const room = this._selectedRoom();
          if (!room) return;
          const wanted = !!forbiddenCb.checked;
          this._forbiddenDraft = { name: room.name, value: wanted };
          room.forbidden = wanted;
          this._unsavedRoomEdit = true;
          this._draw();
          this._updateChrome();
        });
        forbiddenRow.append(forbiddenCb, document.createTextNode(this._t("forbiddenZone")));
        footer.append(
          labelInput,
          forbiddenRow,
          btn(
            this._t("rename"),
            async () => {
              const oldName = this._selected;
              const newLabel = (this._renameLabel ?? labelInput.value ?? "").trim();
              if (!oldName || !newLabel) return;
              const localRoom = (this._payload?.rooms || []).find((r) => r.name === oldName);
              const localForbidden = !!localRoom?.forbidden;
              const localPoly = localRoom?.polygon_cm
                ? this._cloneRooms([{ polygon_cm: localRoom.polygon_cm }])[0].polygon_cm
                : null;
              this._payload = await this._ws("robots_second_brain/rename_room", {
                entry_id: this._entryId(),
                old_name: oldName,
                new_label: newLabel,
              });
              this._selected = this._payload?.renamed_to || oldName;
              // Rename returns storage state; re-apply unsaved local geometry/flag.
              const renamed = (this._payload?.rooms || []).find(
                (r) => r.name === this._selected
              );
              if (renamed) {
                if (localPoly) renamed.polygon_cm = localPoly;
                if (localForbidden !== !!renamed.forbidden) {
                  renamed.forbidden = localForbidden;
                  this._unsavedRoomEdit = true;
                }
              }
              this._renameLabel = null;
              this._error = null;
              this._draw();
              this._updateChrome();
            },
            "primary"
          ),
          heading(
            this._editVertex == null
              ? this._t("pointsHint", { n: pointCount })
              : this._t("pointSelected", { i: this._editVertex + 1, n: pointCount })
          ),
          btn(
            this._t("removePoint"),
            () => {
              const room = (this._payload?.rooms || []).find((r) => r.name === this._selected);
              if (!room) return;
              const next = removePolygonVertex(room.polygon_cm, this._editVertex);
              if (!next) {
                this._error = this._t("minPoints");
                this._updateChrome();
                return;
              }
              room.polygon_cm = next;
              this._unsavedRoomEdit = true;
              this._editVertex = Math.min(this._editVertex, next.length - 1);
              this._error = null;
              this._draw();
              this._updateChrome();
            },
            "warn",
            this._editVertex == null || pointCount <= 3
          ),
          btn(
            this._t("saveRoom"),
            async () => {
              const room = this._selectedRoom();
              if (!room) return;
              const forbidden = this._roomIsForbidden(room);
              this._payload = await this._ws("robots_second_brain/upsert_room", {
                entry_id: this._entryId(),
                room: {
                  name: room.name,
                  label: room.label,
                  polygon: room.polygon_cm,
                  iterations: room.iterations || 1,
                  cover_mode: "bounding_box",
                  slack_cm: room.slack_cm ?? 50,
                  snap_cm: room.snap_cm ?? 25,
                  forbidden,
                },
              });
              this._forbiddenDraft = null;
              this._unsavedRoomEdit = false;
              this._editVertex = null;
              this._mode = "view";
              this._draw();
              this._updateChrome();
            },
            "primary"
          ),
          btn(this._t("discard"), async () => {
            this._unsavedRoomEdit = false;
            this._forbiddenDraft = null;
            this._editVertex = null;
            this._mode = "view";
            await this._refresh({ silent: false });
          })
        );
      }
      footer.append(
        btn(
          this._t("deleteRoom"),
          async () => {
            this._payload = await this._ws("robots_second_brain/remove_room", {
              entry_id: this._entryId(),
              name: this._selected,
            });
            this._selected = null;
            this._renameLabel = null;
            this._unsavedRoomEdit = false;
            this._editVertex = null;
            this._mode = "view";
            this._draw();
            this._updateChrome();
          },
          "warn"
        )
      );
    }

    if (scanHint) {
      hint.textContent = scanHint;
    } else if (this._mode === "draw") {
      hint.textContent = this._t("hintDraw");
    } else if (this._mode === "edit") {
      hint.textContent = this._t("hintEdit");
    } else if (this._viewMode === "golden_update") {
      hint.textContent = p.golden_update_error
        ? this._t("hintFusionError", { err: p.golden_update_error })
        : p.has_golden
          ? this._t("hintFusion")
          : this._t("hintNoGolden");
    } else if (!p.live_on_golden && p.has_golden && this._viewMode === "golden") {
      hint.textContent = this._t("hintPickRoom");
    } else if (this._mode === "goto") {
      hint.textContent = this._t("hintGoto");
    } else if (this._viewMode === "live") {
      hint.textContent = this._t("hintLive");
    } else if (this._viewMode === "overlay") {
      hint.textContent = missionLocks
        ? this._t("hintMissionOverlay")
        : this._t("hintOverlay");
    } else {
      hint.textContent = this._t("hintDefault");
    }
    this._renderMissions(btn);
    this._applySideTab();
  }

  _applyHistoryRun(run, { preferOverlay = false } = {}) {
    if (!run) {
      this._historyPreview = null;
      return;
    }
    const swept =
      (run.swept_paths || []).find(
        (s) => Array.isArray(s?.path_golden_cm) && s.path_golden_cm.length
      ) ||
      (run.swept_paths || [])[0] ||
      null;
    this._historyPreview = {
      runId: run.run_id,
      label: run.mission_name || this._t("run"),
      // Keep payload for storage/debug; drawing must not use it as Overlay base.
      fusion_view: swept?.fusion_view || null,
      path_golden_cm: Array.isArray(swept?.path_golden_cm)
        ? swept.path_golden_cm
        : [],
    };
    // Manual Historie-Klick: Spur auf Overlay zeigen, wenn möglich — ohne
    // fusion_view als Basiskarte. Auto-Last-Mission lässt die View-Wahl.
    if (preferOverlay) {
      const p = this._payload;
      if (p?.live_on_golden || p?.has_golden) {
        this._userPickedView = true;
        this._viewMode = "overlay";
      }
    }
  }

  _maybeApplyLastHistory(p) {
    // F34-G08: default to last driven mission once; empty map if none.
    // F33: while a run is live, do not paint a finished Historie over the
    // current mission trail on the map.
    const history = p?.missions?.history || [];
    const liveRun = history.find((h) => h && h.status === "running");
    if (liveRun) {
      if (
        this._historyPreview &&
        this._historyPreview.runId !== liveRun.run_id
      ) {
        this._historyPreview = null;
      }
      this._historyAutoApplied = true;
      return;
    }
    if (this._historyAutoApplied || this._historyPreview) return;
    if (!history.length) {
      this._historyAutoApplied = true;
      return;
    }
    this._applyHistoryRun(history[0]);
    this._historyAutoApplied = true;
  }

  _roomLabel(roomId) {
    const room = (this._payload?.rooms || []).find((r) => r.name === roomId);
    return room?.label || room?.name || roomId;
  }

  _scheduleSummary(schedule) {
    if (!schedule) return this._t("once");
    const names = {
      mon: this._t("dayMon"),
      tue: this._t("dayTue"),
      wed: this._t("dayWed"),
      thu: this._t("dayThu"),
      fri: this._t("dayFri"),
      sat: this._t("daySat"),
      sun: this._t("daySun"),
    };
    const parts = [];
    for (const [day, label] of Object.entries(names)) {
      if (schedule[day]) parts.push(`${label} ${schedule[day]}`);
    }
    return parts.length ? parts.join(", ") : this._t("once");
  }

  _renderMissions(btn) {
    const root = this.shadowRoot;
    const host = root?.getElementById("panel-mission");
    if (!host || !btn) return;
    const p = this._payload;
    host.innerHTML = "";
    const heading = (text) => {
      const el = document.createElement("div");
      el.className = "panel-title";
      el.textContent = text;
      return el;
    };
    host.append(heading(this._t("savedPlans")));
    const missionView = p?.missions?.mission_view;
    if (missionView && (missionView.busy || missionView.headline)) {
      const live = document.createElement("div");
      live.className = "hint";
      const counts = missionView.counts || {};
      const bits = [
        missionView.headline || this._t("mission"),
        missionView.detail || null,
        counts.done != null
          ? this._t("counts", {
              done: counts.done || 0,
              open: (counts.pending || 0) + (counts.deferred || 0),
              blocked: counts.blocked || 0,
            })
          : null,
      ].filter(Boolean);
      live.textContent = bits.join(" — ");
      host.append(live);
    }
    const missions = p?.missions?.missions || [];
    if (!missions.length) {
      const empty = document.createElement("div");
      empty.className = "hint";
      empty.textContent = this._t("noPlanYet");
      host.append(empty);
    }
    for (const mission of missions) {
      const item = document.createElement("div");
      item.className = "mission-item";
      const title = document.createElement("strong");
      title.textContent = mission.name;
      const detail = document.createElement("div");
      const rooms = (mission.room_ids || []).map((id) => this._roomLabel(id)).join(", ");
      detail.textContent = `${rooms || this._t("noRooms")} · ${this._scheduleSummary(mission.schedule)} · ${mission.status || "idle"}`;
      const actions = document.createElement("div");
      actions.style.display = "flex";
      actions.style.gap = "6px";
      const running = mission.status === "running";
      actions.append(
        btn(running ? this._t("running") : this._t("start"), async () => {
          const overview = await this._ws("robots_second_brain/start_mission", {
            mission_id: mission.id,
          });
          if (this._payload) this._payload.missions = overview;
          this._updateChrome();
        }, "primary", running),
        btn(running ? this._t("cancel") : this._t("delete"), async () => {
          const type = running
            ? "robots_second_brain/cancel_mission"
            : "robots_second_brain/delete_mission";
          const overview = await this._ws(type, { mission_id: mission.id });
          if (this._payload) this._payload.missions = overview;
          this._updateChrome();
        }, running ? "warn" : "")
      );
      item.append(title, detail, actions);
      host.append(item);
    }

    host.append(heading(this._t("newPlan")));
    const draft = this._missionDraft;
    const name = document.createElement("input");
    name.type = "text";
    name.placeholder = this._t("planNamePh");
    name.value = draft.name || "";
    this._wireTextInput(name, (v) => (draft.name = v));

    const roomBox = document.createElement("div");
    roomBox.className = "checks";
    for (const room of p?.rooms || []) {
      if (room.forbidden) continue;
      const label = document.createElement("label");
      const cb = document.createElement("input");
      cb.type = "checkbox";
      cb.checked = draft.roomIds.includes(room.name);
      cb.addEventListener("change", () => {
        const set = new Set(draft.roomIds);
        if (cb.checked) set.add(room.name);
        else set.delete(room.name);
        draft.roomIds = [...set];
      });
      label.append(cb, document.createTextNode(room.label || room.name));
      roomBox.append(label);
    }

    const suction = document.createElement("select");
    for (const [value, label] of [
      ["", this._t("suctionLast")],
      ["min", this._t("suctionMin")],
      ["low", this._t("suctionLow")],
      ["medium", this._t("suctionMed")],
      ["high", this._t("suctionHigh")],
      ["max", this._t("suctionMax")],
    ]) {
      const opt = document.createElement("option");
      opt.value = value;
      opt.textContent = label;
      if (draft.suction === value) opt.selected = true;
      suction.append(opt);
    }
    suction.addEventListener("change", () => (draft.suction = suction.value));

    const time = document.createElement("input");
    time.type = "time";
    time.value = draft.time || "13:15";
    this._wireTextInput(time, (v) => (draft.time = v || "13:15"));

    const days = document.createElement("div");
    days.className = "checks";
    for (const [key, label] of [
      ["mon", this._t("dayMon")], ["tue", this._t("dayTue")], ["wed", this._t("dayWed")], ["thu", this._t("dayThu")],
      ["fri", this._t("dayFri")], ["sat", this._t("daySat")], ["sun", this._t("daySun")],
    ]) {
      const lab = document.createElement("label");
      const cb = document.createElement("input");
      cb.type = "checkbox";
      cb.checked = !!draft.days[key];
      cb.addEventListener("change", () => (draft.days[key] = cb.checked));
      lab.append(cb, document.createTextNode(label));
      days.append(lab);
    }

    const startNowLab = document.createElement("label");
    startNowLab.className = "checks";
    const startNow = document.createElement("input");
    startNow.type = "checkbox";
    startNow.checked = !!draft.startNow;
    startNow.addEventListener("change", () => (draft.startNow = startNow.checked));
    startNowLab.append(startNow, document.createTextNode(this._t("startNow")));

    const help = document.createElement("div");
    help.className = "hint";
    help.textContent = this._t("planHelp");

    host.append(
      name,
      roomBox,
      suction,
      time,
      days,
      startNowLab,
      help,
      btn(this._t("savePlan"), async () => {
        const roomIds = draft.roomIds.slice();
        if (!draft.name.trim() || !roomIds.length) {
          this._error = this._t("planNeedsName");
          this._updateChrome();
          return;
        }
        const anyDay = Object.values(draft.days).some(Boolean);
        const schedule = anyDay
          ? {
              mon: draft.days.mon ? draft.time : null,
              tue: draft.days.tue ? draft.time : null,
              wed: draft.days.wed ? draft.time : null,
              thu: draft.days.thu ? draft.time : null,
              fri: draft.days.fri ? draft.time : null,
              sat: draft.days.sat ? draft.time : null,
              sun: draft.days.sun ? draft.time : null,
            }
          : null;
        const msg = {
          name: draft.name.trim(),
          room_ids: roomIds,
          primary_entry_id: this._entryId(),
          schedule,
          start_now: !schedule && !!draft.startNow,
        };
        if (draft.suction) msg.suction_level = draft.suction;
        const overview = await this._ws("robots_second_brain/upsert_mission", msg);
        if (this._payload) this._payload.missions = overview;
        draft.name = "";
        draft.roomIds = [];
        draft.startNow = false;
        this._error = null;
        this._sideTab = "mission";
        this._updateChrome();
      }, "primary")
    );

    const history = p?.missions?.history || [];
    if (history.length) {
      host.append(heading(this._t("pastRuns")));
      const hint = document.createElement("div");
      hint.className = "hint";
      hint.textContent = this._t("historyTip");
      host.append(hint);
      for (const run of history.slice(0, 8)) {
        const item = document.createElement("div");
        item.className = "history-item";
        if (this._historyPreview?.runId === run.run_id) {
          item.classList.add("selected");
        }
        const title = document.createElement("strong");
        title.textContent = `${run.mission_name || this._t("run")} · ${run.status || ""}`;
        const rooms = document.createElement("div");
        rooms.textContent = (run.scheduled_room_ids || [])
          .map((id) => this._roomLabel(id))
          .join(", ") || this._t("noRooms");
        const times = document.createElement("div");
        times.className = "times";
        const endLabel = run.ended_at
          ? this._formatMissionTime(run.ended_at)
          : run.status === "running"
            ? this._t("runningLower")
            : "—";
        times.textContent = `${this._t("startedAt", { time: this._formatMissionTime(run.started_at) })} · ${this._t("endedAt", { time: endLabel })}`;
        const outcome = document.createElement("div");
        outcome.className = "outcome";
        const cleaned = (run.cleaned_room_ids || []).map((id) => this._roomLabel(id));
        const failed = (run.failed_room_ids || []).map((id) => this._roomLabel(id));
        const blocked = (run.blocked_room_ids || []).map((id) => this._roomLabel(id));
        let hasOutcome = false;
        const addLine = (cls, text) => {
          const line = document.createElement("div");
          if (cls) line.className = cls;
          line.textContent = text;
          outcome.append(line);
          hasOutcome = true;
        };
        if (cleaned.length) addLine("ok", `OK: ${cleaned.join(", ")}`);
        if (failed.length) addLine("bad", this._t("failedRooms", { rooms: failed.join(", ") }));
        if (blocked.length) addLine("bad", this._t("blockedRooms", { rooms: blocked.join(", ") }));
        if (run.error) addLine("err", String(run.error));
        else if (run.status === "partial" && !failed.length && !blocked.length) {
          addLine("err", this._t("partialMissing"));
        }
        item.append(title, rooms, times);
        if (hasOutcome) item.append(outcome);
        item.addEventListener("click", () => {
          // F34-G07 / F34-S11: stay on Missionen when previewing a past run.
          this._sideTab = "mission";
          if (this._historyPreview?.runId === run.run_id) {
            this._historyPreview = null;
            this._historyAutoApplied = true; // F34-S13: do not auto-reselect
          } else {
            this._applyHistoryRun(run, { preferOverlay: true });
          }
          this._draw();
          this._updateChrome();
        });
        host.append(item);
      }
    }
  }

  _slugRoomId(label) {
    const raw = String(label || "").trim();
    const ascii = raw
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .toLowerCase()
      .replace(/ä/g, "ae")
      .replace(/ö/g, "oe")
      .replace(/ü/g, "ue")
      .replace(/ß/g, "ss")
      .replace(/[^a-z0-9]+/g, "_")
      .replace(/^_+|_+$/g, "")
      .slice(0, 40);
    return ascii || `raum_${Date.now() % 10000}`;
  }

  async _finishDraft() {
    if (this._draft.length < 3) {
      this._error = this._t("minPointsShort");
      this._updateChrome();
      return;
    }
    const label =
      (this._draftName || "").trim() || this._t("roomDefault", { n: Date.now() % 10000 });
    const existing = new Set((this._payload?.rooms || []).map((r) => r.name));
    let name = this._slugRoomId(label);
    if (existing.has(name)) {
      let n = 2;
      while (existing.has(`${name}_${n}`)) n += 1;
      name = `${name}_${n}`;
    }
    await this._runBusy(this._t("creatingRoom"), async () => {
      this._payload = await this._ws("robots_second_brain/upsert_room", {
        entry_id: this._entryId(),
        room: {
          name,
          label,
          polygon: this._draft.map(([x, y]) => [Math.round(x), Math.round(y)]),
          cover_mode: "bounding_box",
          slack_cm: 50,
          snap_cm: 25,
          iterations: 1,
          forbidden: false,
        },
      });
      this._mode = "view";
      this._draft = [];
      this._draftName = "";
      this._selected = name;
      this._draw();
      this._updateChrome();
    });
  }

  _view() {
    // Overlay uses golden frame so rooms/transform stay aligned.
    const base =
      this._viewMode === "overlay"
        ? this._payload?.golden
        : this._baseMap();
    if (!base) return null;
    const bbox = base.bbox_px;
    if (!Array.isArray(bbox) || bbox.length < 4) return null;
    const [minX, minY, maxX, maxY] = bbox;
    const pad = 8;
    const cssW = this._canvas.clientWidth || 640;
    const mapW = maxX - minX + 1 + pad * 2;
    const mapH = maxY - minY + 1 + pad * 2;
    const scale = cssW / mapW;
    const height = Math.max(240, Math.round(mapH * scale));
    return { minX, minY, maxX, maxY, pad, scale, cssW, height, ps: base.pixel_size || 5 };
  }

  _cmToCanvas(xcm, ycm, view) {
    return cmToCanvas(xcm, ycm, view);
  }

  _canvasToCm(cx, cy, view) {
    return canvasToCm(cx, cy, view);
  }

  _eventToCm(e) {
    // Use the view from the last paint so scale matches what the user sees,
    // and map into CSS pixels (setTransform space) — never backing-store pixels.
    const view = this._paintView || this._view();
    if (!view) return null;
    const rect = this._canvas.getBoundingClientRect();
    const css = eventOffsetToCss(e.clientX, e.clientY, rect, view.cssW, view.height);
    if (!css) return null;
    return canvasToCm(css[0], css[1], view);
  }

  _paintRuns(ctx, runs, view, color) {
    ctx.fillStyle = color;
    for (let i = 0; i < runs.length; i += 3) {
      const x0 = runs[i];
      const y = runs[i + 1];
      const count = runs[i + 2];
      const [sx, sy] = [
        (x0 - view.minX + view.pad) * view.scale,
        (y - view.minY + view.pad) * view.scale,
      ];
      ctx.fillRect(sx, sy, Math.max(view.scale * count, 1), Math.max(view.scale, 1));
    }
  }

  _paintRoomFills(ctx, p, view) {
    (p.rooms || []).forEach((room, idx) => {
      const poly = room.polygon_cm || [];
      if (poly.length < 2) return;
      ctx.beginPath();
      poly.forEach((pt, i) => {
        const [x, y] = this._cmToCanvas(pt[0], pt[1], view);
        if (i === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      });
      ctx.closePath();
      if (this._roomIsForbidden(room)) {
        ctx.fillStyle = forbiddenHatchPattern(ctx);
      } else if (room.name === this._selected) {
        ctx.fillStyle = MAP_PALETTE.roomFillSelected;
      } else {
        ctx.fillStyle = roomFillColor(room.name, idx);
      }
      ctx.fill();
    });
  }

  _paintRoomStrokes(ctx, p, view) {
    (p.rooms || []).forEach((room) => {
      const poly = room.polygon_cm || [];
      if (poly.length < 2) return;
      ctx.beginPath();
      poly.forEach((pt, i) => {
        const [x, y] = this._cmToCanvas(pt[0], pt[1], view);
        if (i === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      });
      ctx.closePath();
      const forbidden = this._roomIsForbidden(room);
      const selected = !forbidden && room.name === this._selected;
      ctx.strokeStyle = forbidden
        ? MAP_PALETTE.forbiddenStroke
        : selected
          ? MAP_PALETTE.roomStrokeSelected
          : MAP_PALETTE.roomStroke;
      ctx.lineWidth = selected ? 3 : 1.5;
      ctx.stroke();

      const cx = poly.reduce((s, pt) => s + pt[0], 0) / poly.length;
      const cy = poly.reduce((s, pt) => s + pt[1], 0) / poly.length;
      const [lx, ly] = this._cmToCanvas(cx, cy, view);
      ctx.fillStyle = MAP_PALETTE.text;
      ctx.font = "12px sans-serif";
      const label = room.label || room.name;
      ctx.fillText(forbidden ? `${label} ${this._t("forbiddenSuffix")}` : label, lx + 4, ly);

      if (this._mode === "edit" && room.name === this._selected) {
        poly.forEach((pt, idx) => {
          const [x, y] = this._cmToCanvas(pt[0], pt[1], view);
          const selected = idx === this._editVertex;
          ctx.beginPath();
          ctx.arc(x, y, selected ? 8 : 5, 0, Math.PI * 2);
          ctx.fillStyle = selected ? MAP_PALETTE.goldenAccent : MAP_PALETTE.text;
          ctx.fill();
          if (selected) {
            ctx.lineWidth = 2;
            ctx.strokeStyle = "#ffffff";
            ctx.stroke();
          }
        });
      }
    });
  }

  _draw() {
    const ctx = this._ctx;
    const p = this._payload;
    const view = this._view();
    if (!ctx) return;
    const guMap =
      this._viewMode === "golden_update"
        ? p?.golden_update || (!p?.has_golden ? p?.live : null)
        : null;
    // Historie zeichnet nur die Spur — niemals fusion_view als Overlay-Basiskarte
    // (sonst wirkt Overlay wie Fusion, F34-G08/G09).
    const hasMap =
      view &&
      ((this._viewMode === "live" && p?.live) ||
        (this._viewMode === "golden" && p?.golden) ||
        (this._viewMode === "overlay" && p?.golden) ||
        (this._viewMode === "golden_update" && guMap));
    if (!hasMap) {
      this._paintView = null;
      this._canvas.width = 640;
      this._canvas.height = 240;
      this._canvas.style.width = "100%";
      this._canvas.style.height = "240px";
      ctx.setTransform(1, 0, 0, 1, 0, 0);
      ctx.fillStyle = "#111";
      ctx.fillRect(0, 0, 640, 240);
      ctx.fillStyle = "#aaa";
      ctx.font = "14px sans-serif";
      const msg = p?.live
        ? this._t("canvasLoading")
        : p?.has_golden
          ? this._t("canvasNone")
          : this._t("canvasNoLive");
      ctx.fillText(msg, 16, 40);
      return;
    }

    const dpr = window.devicePixelRatio || 1;
    this._paintView = view;
    this._canvas.width = Math.round(view.cssW * dpr);
    this._canvas.height = Math.round(view.height * dpr);
    this._canvas.style.width = "100%";
    this._canvas.style.height = `${view.height}px`;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

    ctx.fillStyle = MAP_PALETTE.background;
    ctx.fillRect(0, 0, view.cssW, view.height);

    const onGoldenFrame =
      this._viewMode === "golden" ||
      this._viewMode === "overlay" ||
      this._viewMode === "golden_update";

    // Paint order (F12-G03): floor → room fills → walls → room strokes.
    // Walls stay on top of translucent room fills so Overlay can show whether
    // golden (amber) and live (blue) walls actually coincide — rooms alone
    // must not look like a "map delta" when the matcher already aligned walls.
    if (this._viewMode === "live") {
      this._paintRuns(ctx, p.live.floor || [], view, MAP_PALETTE.liveFloor);
      this._paintRuns(ctx, p.live.wall || [], view, MAP_PALETTE.liveWall);
    } else if (this._viewMode === "golden_update" && guMap) {
      this._paintRuns(ctx, guMap.floor || [], view, MAP_PALETTE.fusionFloor);
      this._paintRoomFills(ctx, p, view);
      this._paintRuns(ctx, guMap.wall || [], view, MAP_PALETTE.fusionWall);
      this._paintRoomStrokes(ctx, p, view);
      this._paintZoneDebug(ctx, view);
    } else {
      this._paintRuns(ctx, p.golden.floor || [], view, MAP_PALETTE.goldenFloor);
      if (this._viewMode === "overlay" && p.live_on_golden) {
        this._paintRuns(
          ctx,
          p.live_on_golden.floor || [],
          view,
          MAP_PALETTE.liveFloorOverlay
        );
      }
      if (onGoldenFrame) {
        this._paintRoomFills(ctx, p, view);
      }
      this._paintRuns(ctx, p.golden.wall || [], view, MAP_PALETTE.goldenWall);
      if (this._viewMode === "overlay" && p.live_on_golden) {
        this._paintRuns(
          ctx,
          p.live_on_golden.wall || [],
          view,
          MAP_PALETTE.liveWallOverlay
        );
      }
      if (onGoldenFrame) {
        this._paintRoomStrokes(ctx, p, view);
        this._paintZoneDebug(ctx, view);
      }
    }

    // draft (golden draw only) — golden accent, never live blue
    if (this._draft.length && this._canDrawRooms()) {
      ctx.beginPath();
      this._draft.forEach((pt, i) => {
        const [x, y] = this._cmToCanvas(pt[0], pt[1], view);
        if (i === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
        ctx.fillStyle = MAP_PALETTE.goldenAccent;
        ctx.fillRect(x - 3, y - 3, 6, 6);
      });
      ctx.strokeStyle = MAP_PALETTE.goldenAccent;
      ctx.lineWidth = 2;
      ctx.stroke();
    }

    // Driven mission track (F33) — solid line; history preview preferred.
    const missionTrack = this._resolveMissionTrack();
    if (missionTrack.length >= 2) {
      ctx.beginPath();
      missionTrack.forEach((pt, i) => {
        const [x, y] = this._cmToCanvas(pt[0], pt[1], view);
        if (i === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      });
      ctx.strokeStyle = MAP_PALETTE.track;
      ctx.lineWidth = 2.5;
      ctx.setLineDash([]);
      ctx.stroke();
      const last = missionTrack[missionTrack.length - 1];
      const [tx, ty] = this._cmToCanvas(last[0], last[1], view);
      ctx.fillStyle = MAP_PALETTE.trackDot;
      ctx.beginPath();
      ctx.arc(tx, ty, 4, 0, Math.PI * 2);
      ctx.fill();
    }

    // planned GoTo route in ALL view modes while active (F13-G08…G10)
    const { path, goal } = this._resolveNavPathAndGoal();
    if (!this._historyTrackVisible() && path.length) {
      ctx.beginPath();
      path.forEach((pt, i) => {
        const [x, y] = this._cmToCanvas(pt[0], pt[1], view);
        if (i === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      });
      ctx.strokeStyle = MAP_PALETTE.path;
      ctx.lineWidth = 2;
      ctx.setLineDash([6, 4]);
      ctx.stroke();
      ctx.setLineDash([]);
      path.forEach((pt) => {
        const [x, y] = this._cmToCanvas(pt[0], pt[1], view);
        ctx.fillStyle = MAP_PALETTE.pathDot;
        ctx.beginPath();
        ctx.arc(x, y, 3.5, 0, Math.PI * 2);
        ctx.fill();
      });
    }
    // Hide Nav goal once zone/other cleaning owns the robot (F33-G05).
    const phase = p?.state?.session_view?.phase;
    const hideGoal =
      this._historyTrackVisible() ||
      phase === "cleaning" ||
      phase === "suppressing_dock" ||
      phase === "mapping";
    if (!hideGoal && Array.isArray(goal) && goal.length >= 2) {
      const [gx, gy] = this._cmToCanvas(goal[0], goal[1], view);
      ctx.strokeStyle = MAP_PALETTE.goalStroke;
      ctx.fillStyle = MAP_PALETTE.goalFill;
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.arc(gx, gy, 8, 0, Math.PI * 2);
      ctx.fill();
      ctx.stroke();
    }

    // charger
    const charger =
      this._viewMode === "live"
        ? p.live?.charger_cm
        : this._viewMode === "golden_update"
          ? guMap?.charger_cm || p.golden?.charger_cm || p.live?.charger_cm
          : p.golden?.charger_cm;
    if (charger) {
      const [x, y] = this._cmToCanvas(charger[0], charger[1], view);
      ctx.fillStyle = MAP_PALETTE.charger;
      ctx.beginPath();
      ctx.arc(x, y, 7, 0, Math.PI * 2);
      ctx.fill();
    }

    // robot — live accent when pose is known; muted only without projection
    const robot =
      this._viewMode === "live" ? p.robot_on_live : p.robot_on_golden;
    if (robot) {
      const [x, y] = this._cmToCanvas(robot.x_cm, robot.y_cm, view);
      ctx.fillStyle =
        this._viewMode === "live" || robot.projected
          ? MAP_PALETTE.liveAccent
          : MAP_PALETTE.robotMuted;
      ctx.beginPath();
      ctx.arc(x, y, 9, 0, Math.PI * 2);
      ctx.fill();
      if (robot.angle_deg != null) {
        const rad = ((robot.angle_deg - 90) * Math.PI) / 180;
        ctx.strokeStyle = MAP_PALETTE.text;
        ctx.lineWidth = 2;
        ctx.beginPath();
        ctx.moveTo(x, y);
        ctx.lineTo(x + Math.cos(rad) * 16, y + Math.sin(rad) * 16);
        ctx.stroke();
      }
    }
  }

  _liveToGoldenCm(x, y) {
    const t = this._payload?.transform || this._payload?.asset?.transform;
    if (!t) return [x, y];
    const dx = Number(t.dx_cm) || 0;
    const dy = Number(t.dy_cm) || 0;
    const theta =
      t.theta_rad != null
        ? Number(t.theta_rad)
        : ((Number(t.theta_deg) || 0) * Math.PI) / 180;
    const cos = Math.cos(theta);
    const sin = Math.sin(theta);
    const x0 = x - dx;
    const y0 = y - dy;
    return [cos * x0 + sin * y0, -sin * x0 + cos * y0];
  }

  _hitRoom(cm) {
    const rooms = this._payload?.rooms || [];
    for (let i = rooms.length - 1; i >= 0; i--) {
      const poly = rooms[i].polygon_cm || [];
      if (this._pointInPoly(cm[0], cm[1], poly)) return rooms[i].name;
    }
    return null;
  }

  _pointInPoly(x, y, poly) {
    let inside = false;
    for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
      const xi = poly[i][0], yi = poly[i][1];
      const xj = poly[j][0], yj = poly[j][1];
      const intersect =
        yi > y !== yj > y && x < ((xj - xi) * (y - yi)) / (yj - yi + 0.0) + xi;
      if (intersect) inside = !inside;
    }
    return inside;
  }

  async _gotoAtClick(cm) {
    const frame = this._viewMode === "live" ? "live" : "golden";
    // F13-G04: each click retargets. Keep a generation so an older in-flight
    // request cannot overwrite chrome/path after a newer click.
    this._gotoClickGen = (this._gotoClickGen || 0) + 1;
    const gen = this._gotoClickGen;
    // F35-S11: map GoTo must show spinner immediately.
    await this._runBusy("Ziel wird angefahren…", async () => {
      const payload = await this._ws("robots_second_brain/navigate_to_point", {
        entry_id: this._entryId(),
        x_cm: Math.round(cm[0]),
        y_cm: Math.round(cm[1]),
        frame,
      });
      if (gen !== this._gotoClickGen) return;
      this._payload = payload;
      this._error = null;
      this._draw();
      this._updateChrome();
    });
  }

  _onPointerDown(e) {
    const cm = this._eventToCm(e);
    if (!cm) return;
    if (this._mode === "goto") {
      // Always accept a new click while a previous GoTo request is in flight —
      // backend cancels the old chain (F13-G04).
      this._gotoAtClick(cm).catch((err) => {
        this._error = err?.message || String(err);
        this._updateChrome();
      });
      return;
    }
    if (this._mode === "draw") {
      if (!this._canDrawRooms()) return;
      // Polygons are golden-cm only — ignore points until the view is Golden
      // (button click auto-switches; forced draw in Live must not poison the draft).
      if (this._viewMode !== "golden") return;
      this._draft.push(cm);
      this._draw();
      return;
    }
    if (!this._payload?.golden) return;
    // Live clicks are in live-cm; room polygons are golden-cm — invert for hit-test.
    const hitCm =
      this._viewMode === "live" ? this._liveToGoldenCm(cm[0], cm[1]) : cm;
    if (!hitCm) return;
    if (this._mode === "edit" && this._selected) {
      if (this._viewMode === "live") return;
      const room = (this._payload.rooms || []).find((r) => r.name === this._selected);
      if (!room) return;
      const view = this._paintView || this._view();
      const maxDist = view && view.scale ? (18 * view.ps) / view.scale : 15;
      const hit = nearestPolygonHit(room.polygon_cm, hitCm[0], hitCm[1], maxDist);
      if (hit?.kind === "vertex") {
        this._editVertex = hit.index;
        this._dragVertex = hit.index;
        this._canvas.setPointerCapture(e.pointerId);
        this._draw();
        return;
      }
      if (hit?.kind === "edge") {
        room.polygon_cm.splice(hit.insertAt, 0, [Math.round(hit.x), Math.round(hit.y)]);
        this._editVertex = hit.insertAt;
        this._dragVertex = hit.insertAt;
        this._unsavedRoomEdit = true;
        this._canvas.setPointerCapture(e.pointerId);
        this._draw();
        return;
      }
      return;
    }
    this._selected = this._hitRoom(hitCm);
    this._renameLabel = null;
    this._editVertex = null;
    if (this._zoneDebug) {
      this._loadZoneDebugOverlay()
        .then(() => {
          this._updateChrome();
          this._draw();
        })
        .catch((err) => {
          this._error = err?.message || String(err);
          this._updateChrome();
          this._draw();
        });
      return;
    }
    this._updateChrome();
    this._draw();
  }

  async _loadZoneDebugOverlay() {
    const rooms = this._payload?.rooms || [];
    const clean = rooms.filter((r) => !r.forbidden);
    const targets = this._selected
      ? clean.filter((r) => r.name === this._selected)
      : clean;
    const overlays = [];
    for (const room of targets) {
      const preview = await this._ws("robots_second_brain/preview_room_zones", {
        entry_id: this._entryId(),
        room: room.name,
      });
      overlays.push({
        room: room.name,
        zones_golden_cm: preview.zones_golden_cm || [],
        uncovered_cells: preview.uncovered_cells || 0,
      });
    }
    this._zoneDebugOverlay = overlays;
  }

  _paintZoneDebug(ctx, view) {
    if (!this._zoneDebug || this._viewMode === "live") return;
    const overlays = this._zoneDebugOverlay || [];
    overlays.forEach((entry) => {
      (entry.zones_golden_cm || []).forEach((rect, idx) => {
        if (!rect || rect.length < 4) return;
        const [x1, y1] = this._cmToCanvas(rect[0], rect[1], view);
        const [x2, y2] = this._cmToCanvas(rect[2], rect[3], view);
        const left = Math.min(x1, x2);
        const top = Math.min(y1, y2);
        const w = Math.abs(x2 - x1);
        const h = Math.abs(y2 - y1);
        ctx.fillStyle = MAP_PALETTE.zoneDebugFill;
        ctx.fillRect(left, top, w, h);
        ctx.strokeStyle = MAP_PALETTE.zoneDebugStroke;
        ctx.lineWidth = 2;
        ctx.strokeRect(left, top, w, h);
        ctx.fillStyle = MAP_PALETTE.text;
        ctx.font = "11px sans-serif";
        ctx.fillText(String(idx + 1), left + 4, top + 14);
      });
    });
  }

  _onPointerMove(e) {
    if (this._dragVertex == null || !this._selected) return;
    const cm = this._eventToCm(e);
    if (!cm) return;
    const room = (this._payload.rooms || []).find((r) => r.name === this._selected);
    if (!room) return;
    room.polygon_cm[this._dragVertex] = [Math.round(cm[0]), Math.round(cm[1])];
    this._editVertex = this._dragVertex;
    this._unsavedRoomEdit = true;
    this._draw();
  }

  _onDblClick(e) {
    if (this._mode === "draw") {
      e.preventDefault();
      this._finishDraft();
    }
  }
}

class RobotsSecondBrainCardEditor extends HTMLElement {
  setConfig(config) {
    this._config = config || {};
    this.innerHTML = `
      <div style="padding:8px;display:grid;gap:8px">
        <label>${rsbT(this._hass, "editorEntry")}
          <input id="entry" type="text" style="width:100%" />
        </label>
        <label>${rsbT(this._hass, "editorRefresh")}
          <input id="refresh" type="number" min="2" max="60" style="width:100%" />
        </label>
      </div>`;
    this.querySelector("#entry").value = this._config.entry_id || "";
    this.querySelector("#refresh").value = this._config.refresh_seconds || 5;
    this.querySelector("#entry").addEventListener("change", () => this._emit());
    this.querySelector("#refresh").addEventListener("change", () => this._emit());
  }
  _emit() {
    const detail = {
      ...this._config,
      entry_id: this.querySelector("#entry").value || undefined,
      refresh_seconds: Number(this.querySelector("#refresh").value) || 5,
    };
    this.dispatchEvent(new CustomEvent("config-changed", { detail: { config: detail } }));
  }
}

customElements.define("robots-second-brain-card", RobotsSecondBrainCard);
customElements.define("robots-second-brain-card-editor", RobotsSecondBrainCardEditor);

window.customCards = window.customCards || [];
window.customCards.push({
  type: "robots-second-brain-card",
  name: "RobotsSecondBrain",
  description: RSB_UI.en.cardDescription,
  preview: true,
});
