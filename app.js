/**
 * SkyLine ValScouter — Interactive Tactical Scouting Studio Controller.
 * Zero external CDN dependencies, 100% client-side digest loading & verification.
 */

import { renderOperatorCanvas, renderUtilityCanvas } from "./canvas_renderer.js";

const FORBIDDEN_RAW_KEYS = new Set([
  "events",
  "grid_event_id",
  "seriesState",
  "seriesStateDelta",
  "occurredAt",
  "correlationId",
]);

const appState = {
  digest: null,
  activeTab: "utility",
  teamId: "",
  mapName: "",
  side: "all",
  agent: "all",
  econ: "all",
  selectedClusterIdx: 0,
  hitboxes: [],
  layers: {
    density: true,
    rays: true,
    impacts: true,
    op: true,
  },
};

const els = {
  sourcePill: document.getElementById("source-mode-pill"),
  hzBadge: document.getElementById("hz-badge"),
  corpusBadge: document.getElementById("corpus-badge"),
  filterTeam: document.getElementById("filter-team"),
  filterMap: document.getElementById("filter-map"),
  filterSide: document.getElementById("filter-side"),
  filterAgent: document.getElementById("filter-agent"),
  filterEcon: document.getElementById("filter-econ"),
  tacticalCanvas: document.getElementById("tactical-canvas"),
  opCanvas: document.getElementById("op-canvas"),
  canvasMapTitle: document.getElementById("canvas-map-title"),
  canvasMapSub: document.getElementById("canvas-map-sub"),
  clusterList: document.getElementById("cluster-list"),
  clusterCountChip: document.getElementById("cluster-count-chip"),
  selTitle: document.getElementById("sel-title"),
  selSub: document.getElementById("sel-sub"),
  selLiftPill: document.getElementById("sel-lift-pill"),
  selCount: document.getElementById("sel-count"),
  selTime: document.getElementById("sel-time"),
  selK15: document.getElementById("sel-k15"),
  selQuality: document.getElementById("sel-quality"),
  selZLabel: document.getElementById("sel-z-label"),
  pitchNeedle: document.getElementById("pitch-needle"),
  pitchSvgLabel: document.getElementById("pitch-svg-label"),
  opRiskPill: document.getElementById("op-risk-pill"),
  kpiOpTrigger: document.getElementById("kpi-op-trigger"),
  kpiOpRounds: document.getElementById("kpi-op-rounds"),
  kpiOpSplit: document.getElementById("kpi-op-split"),
  kpiOpRateSub: document.getElementById("kpi-op-rate-sub"),
  kpiOpFkConv: document.getElementById("kpi-op-fk-conv"),
  kpiOpNofkSub: document.getElementById("kpi-op-nofk-sub"),
  kpiOpEarly: document.getElementById("kpi-op-early"),
  kpiOpTotalKills: document.getElementById("kpi-op-total-kills"),
  opBankBars: document.getElementById("op-bank-bars"),
  opSniperCardTitle: document.getElementById("op-sniper-card-title"),
  opSniperCardSub: document.getElementById("op-sniper-card-sub"),
  opSniperScopeBadge: document.getElementById("op-sniper-scope-badge"),
  opAggregateNotice: document.getElementById("op-aggregate-notice"),
  opSniperTableWrap: document.getElementById("op-sniper-table-wrap"),
  opSniperTbody: document.getElementById("op-sniper-tbody"),
  opCorridorCount: document.getElementById("op-corridor-count"),
  briefHeaderTitle: document.getElementById("brief-header-title"),
  briefHeaderSub: document.getElementById("brief-header-sub"),
  briefCards: document.getElementById("brief-cards"),
  provenanceList: document.getElementById("provenance-list"),
  loaderModal: document.getElementById("loader-modal"),
  modalStatus: document.getElementById("modal-status"),
  dropZone: document.getElementById("drop-zone"),
  fileInput: document.getElementById("json-file-input"),
  toast: document.getElementById("toast"),
};

function showToast(message) {
  els.toast.textContent = message;
  els.toast.classList.remove("hidden");
  clearTimeout(showToast._timer);
  showToast._timer = setTimeout(() => els.toast.classList.add("hidden"), 2600);
}

function pct(val, digits = 1) {
  return `${(Number(val || 0) * 100).toFixed(digits)}%`;
}

function cap(str) {
  if (!str) return "";
  return str.charAt(0).toUpperCase() + str.slice(1);
}

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function formatRoundTime(sec) {
  const v = Number(sec || 0);
  if (v <= 0.5) return "0.0s (Pre-Round)";
  return `${v.toFixed(1)}s`;
}

function validateClientDigest(obj) {
  if (!obj || typeof obj !== "object") {
    return "Uploaded file must be a JSON object.";
  }
  const req = ["schema_version", "summary", "maps", "teams", "utility_clusters", "operator_profiles"];
  for (const k of req) {
    if (!(k in obj)) return `Missing required digest field: ${k}`;
  }
  for (const k of Object.keys(obj)) {
    if (FORBIDDEN_RAW_KEYS.has(k)) {
      return `Rejected raw GRID key '${k}' — only aggregate scouting digests are accepted.`;
    }
  }
  if (!Array.isArray(obj.teams) || obj.teams.length === 0) {
    return "Digest contains zero teams.";
  }
  return null;
}

function getSelectedTeam() {
  return (appState.digest?.teams || []).find((t) => t.team_id === appState.teamId) || appState.digest?.teams?.[0] || null;
}

function getFilteredClusters() {
  if (!appState.digest) return [];
  return (appState.digest.utility_clusters || []).filter((c) => {
    if (c.team_id !== appState.teamId) return false;
    if (c.map !== appState.mapName) return false;
    if (appState.side !== "all" && c.side !== appState.side) return false;
    if (appState.agent !== "all" && c.agent !== appState.agent) return false;
    if (appState.econ !== "all" && c.econ_tier !== appState.econ) return false;
    return true;
  });
}

function getActiveOpProfile() {
  if (!appState.digest) return null;
  return (
    (appState.digest.operator_profiles || []).find(
      (p) => p.team_id === appState.teamId && p.map === appState.mapName
    ) || null
  );
}

function getActiveBrief() {
  if (!appState.digest) return null;
  return (
    (appState.digest.counter_briefs || []).find(
      (b) => b.team_id === appState.teamId && b.map === appState.mapName
    ) || null
  );
}

function populateTeamSelect() {
  const teams = appState.digest.teams || [];
  els.filterTeam.innerHTML = "";
  for (const t of teams) {
    const opt = document.createElement("option");
    opt.value = t.team_id;
    opt.textContent = `${t.team_name} (${t.sampling_rate})`;
    els.filterTeam.appendChild(opt);
  }
  if (!teams.some((t) => t.team_id === appState.teamId)) {
    // Prefer Cloud9 GC (5Hz 200ms high-precision showcase) or Cloud9 VCT as default
    const pref =
      teams.find((t) => t.team_name === "Cloud9 GC") ||
      teams.find((t) => t.team_name === "Cloud9") ||
      teams[0];
    appState.teamId = pref ? pref.team_id : "";
  }
  els.filterTeam.value = appState.teamId;
}

function populateMapSelect() {
  const team = getSelectedTeam();
  const teamMaps = team ? team.maps : Object.keys(appState.digest.maps || {});
  els.filterMap.innerHTML = "";
  for (const m of teamMaps) {
    const minfo = appState.digest.maps[m];
    const opt = document.createElement("option");
    opt.value = m;
    opt.textContent = minfo ? `${minfo.display_name}` : cap(m);
    els.filterMap.appendChild(opt);
  }
  if (!teamMaps.includes(appState.mapName)) {
    appState.mapName = teamMaps[0] || "";
  }
  els.filterMap.value = appState.mapName;
}

function populateAgentSelect() {
  const baseClusters = (appState.digest.utility_clusters || []).filter(
    (c) => c.team_id === appState.teamId && c.map === appState.mapName
  );
  const agents = [...new Set(baseClusters.map((c) => c.agent))].sort();
  els.filterAgent.innerHTML = '<option value="all">All Agents</option>';
  for (const ag of agents) {
    const opt = document.createElement("option");
    opt.value = ag;
    opt.textContent = cap(ag);
    els.filterAgent.appendChild(opt);
  }
  if (appState.agent !== "all" && !agents.includes(appState.agent)) {
    appState.agent = "all";
  }
  els.filterAgent.value = appState.agent;
}

function renderTopTelemetry() {
  const d = appState.digest;
  const s = d.summary || {};
  const team = getSelectedTeam();

  const isSyn = d.source_mode === "synthetic_verification_fixture";
  const isCustom = d.source_mode === "custom_local_upload";
  els.sourcePill.textContent = isSyn
    ? "Synthetic 5Hz Fixture"
    : isCustom
    ? "Custom Local JSON"
    : "Real GRID Aggregate";
  els.sourcePill.classList.toggle("synthetic", isSyn);

  const hz = team ? team.sampling_rate : "5Hz";
  els.hzBadge.textContent = hz === "5Hz" ? "5Hz · 200ms" : "1Hz · 1000ms";
  els.hzBadge.classList.toggle("low-rate", hz !== "5Hz");

  els.corpusBadge.textContent = `${s.series_processed || 0} series · ${s.valid_games_processed || 0} games · ${(
    s.ability_casts_3d_joined || 0
  ).toLocaleString()} 3D casts`;
}

function renderSelectedClusterInspector(clusters) {
  if (!clusters.length) {
    els.selTitle.textContent = "No Matching Clusters";
    els.selSub.textContent = "Relax side, agent, or economy filters to inspect 3D casts.";
    els.selLiftPill.textContent = "0.0 pp vs Map";
    els.selLiftPill.classList.remove("negative");
    els.selCount.textContent = "0";
    els.selTime.textContent = "—";
    els.selK15.textContent = "—";
    els.selQuality.textContent = "—";
    els.selZLabel.textContent = "Cast Z: —";
    els.pitchSvgLabel.textContent = "0.0°";
    return;
  }

  if (appState.selectedClusterIdx >= clusters.length) {
    appState.selectedClusterIdx = 0;
  }
  const c = clusters[appState.selectedClusterIdx];
  els.selTitle.textContent = `${cap(c.agent)} · ${c.ability}`;
  els.selSub.textContent = `${cap(c.side)} · ${c.sector} · ${c.econ_tier.replace("_", " ").toUpperCase()} (${c.slot})`;

  const liftVal = (c.win_lift * 100).toFixed(1);
  els.selLiftPill.textContent = `${c.win_lift >= 0 ? "+" : ""}${liftVal} pp vs Map`;
  els.selLiftPill.classList.toggle("negative", c.win_lift < 0);

  els.selCount.textContent = `${c.count} casts`;
  els.selTime.textContent = formatRoundTime(c.avg_round_time_s);
  els.selK15.textContent = `${pct(c.kill_15s_rate, 0)} (FK ${pct(c.fk_15s_rate, 0)})`;
  els.selQuality.textContent =
    c.gap_fallback_count > 0
      ? `${c.gap_fallback_count} gap-safe`
      : c.hz_5_ratio >= 0.5
      ? "100% 5Hz OK"
      : "100% 1Hz OK";
  els.selZLabel.textContent = `Cast Z: ${c.cast.z_m >= 0 ? "+" : ""}${c.cast.z_m.toFixed(1)}m`;

  // Update 3D Pitch SVG needle (-60 deg to +60 deg mapped to needle angle)
  const clampedPitch = Math.max(-55, Math.min(65, c.pitch_deg));
  const rad = (clampedPitch * Math.PI) / 180;
  const r = 40;
  const x2 = 60 + Math.cos(rad) * r;
  const y2 = 62 - Math.sin(rad) * r;
  els.pitchNeedle.setAttribute("x2", x2.toFixed(1));
  els.pitchNeedle.setAttribute("y2", y2.toFixed(1));
  els.pitchSvgLabel.textContent = `${c.pitch_deg >= 0 ? "+" : ""}${c.pitch_deg.toFixed(1)}°`;
}

function renderUtilityTab() {
  const clusters = getFilteredClusters();
  const mapInfo = appState.digest.maps[appState.mapName];
  const opProfile = getActiveOpProfile();
  const team = getSelectedTeam();

  els.canvasMapTitle.textContent = `${team ? team.team_name : ""} — ${mapInfo ? mapInfo.display_name : cap(appState.mapName)}`;
  els.canvasMapSub.textContent = `3D ability cast centroids, ballistic/raycast aim cones & ${
    team ? team.sampling_rate : "5Hz"
  } telemetry (zero Riot textures)`;
  els.clusterCountChip.textContent = `${clusters.length} clusters`;

  renderSelectedClusterInspector(clusters);

  els.clusterList.innerHTML = "";
  if (clusters.length === 0) {
    els.clusterList.innerHTML = '<div class="empty-state">No clusters match these filters. Try setting Agent or Economy to All.</div>';
  } else {
    clusters.forEach((c, idx) => {
      const row = document.createElement("div");
      row.className = `cluster-row${idx === appState.selectedClusterIdx ? " selected" : ""}`;
      row.dataset.index = String(idx);
      const liftClass = c.win_lift >= 0 ? "pos" : "neg";
      const safeAgent = escapeHtml(cap(c.agent));
      const safeAbility = escapeHtml(c.ability);
      const safeSide = escapeHtml(cap(c.side));
      const safeSector = escapeHtml(c.sector);
      row.innerHTML = `
        <div class="cluster-main">
          <div class="cluster-name">${safeAgent} · ${safeAbility}</div>
          <div class="cluster-meta">${safeSide} · ${safeSector} · ${escapeHtml(formatRoundTime(c.avg_round_time_s))} · pitch ${
        c.pitch_deg >= 0 ? "+" : ""
      }${Number(c.pitch_deg || 0).toFixed(1)}°</div>
        </div>
        <div class="cluster-right">
          <span class="cluster-count">${Number(c.count || 0)} casts</span>
          <span class="cluster-lift ${liftClass}">${c.win_lift >= 0 ? "+" : ""}${(Number(c.win_lift || 0) * 100).toFixed(1)} pp</span>
        </div>
      `;
      row.addEventListener("click", () => {
        appState.selectedClusterIdx = idx;
        renderUtilityTab();
      });
      els.clusterList.appendChild(row);
    });
  }

  appState.hitboxes = renderUtilityCanvas(els.tacticalCanvas, {
    mapInfo,
    clusters,
    opProfile,
    selectedIndex: appState.selectedClusterIdx,
    layers: appState.layers,
  });
}

function renderOperatorTab() {
  const op = getActiveOpProfile();
  const mapInfo = appState.digest.maps[appState.mapName];

  if (!op) {
    els.kpiOpTrigger.textContent = "—";
    els.opBankBars.innerHTML = '<div class="empty-state">No Operator economy profile available for this selection.</div>';
    els.opSniperTbody.innerHTML = "";
    renderOperatorCanvas(els.opCanvas, mapInfo, null);
    return;
  }

  const fieldingProb = op.op_fielding_prob ?? op.op_trigger_prob ?? 0;
  const fieldedElig = op.op_fielded_when_eligible ?? op.op_bought_when_eligible ?? op.op_rounds ?? 0;
  els.opRiskPill.textContent = op.risk_level;
  els.opRiskPill.className = `risk-pill ${op.risk_level}`;
  els.kpiOpTrigger.textContent = pct(fieldingProb, 1);
  els.kpiOpRounds.textContent = `${fieldedElig} / ${op.op_eligible_rounds} eligible rds (${op.op_carry_rounds || 0} carry)`;
  els.kpiOpSplit.textContent = `${pct(op.defense_op_rate, 0)} Def / ${pct(op.attack_op_rate, 0)} Atk`;
  els.kpiOpRateSub.textContent = `${pct(op.op_round_rate, 1)} overall Op possession (${op.total_rounds} rds)`;
  const fkRds = Number(op.op_fk_rounds || 0);
  const fkWins = Number(op.op_fk_wins || 0);
  const nofkRds = Number(op.op_nofk_rounds || 0);
  els.kpiOpFkConv.textContent = fkRds > 0 ? pct(op.op_fk_round_win_rate, 1) : "—";
  els.kpiOpNofkSub.textContent =
    fkRds > 0
      ? `${fkWins}/${fkRds} qualifying rds vs ${pct(op.op_nofk_round_win_rate, 1)} (${nofkRds} rds)`
      : `0/0 Op first-kill rds`;
  els.kpiOpEarly.textContent = String(op.op_early_kills);
  els.kpiOpTotalKills.textContent = `early <=25s of ${op.op_total_kills} total Op kills`;

  // Bank curve bars (scaled against max player-level Op share >= 0.25 since only 1/5 teammates carries Op)
  els.opBankBars.innerHTML = "";
  const tiers = op.bank_curve || [];
  const barScaleMax = Math.max(0.25, ...tiers.map((t) => Number(t.op_rate || 0)));
  for (const tier of tiers) {
    const isHot = tier.tier === "4700_5999" || tier.tier === "gte_6000";
    const rate = Number(tier.op_rate || 0);
    const widthPct = rate > 0 ? Math.max(5, Math.min(100, (rate / barScaleMax) * 100)) : 0;
    const row = document.createElement("div");
    row.className = "bank-row";
    row.innerHTML = `
      <span class="bank-label">${escapeHtml(tier.label)}</span>
      <div class="bank-track"><div class="bank-fill ${isHot ? "hot" : ""}" style="width: ${widthPct.toFixed(1)}%"></div></div>
      <span class="bank-val">${pct(rate, 1)}</span>
    `;
    els.opBankBars.appendChild(row);
  }

  // Team/Map Aggregate Notice vs Synthetic Schema Preview / Local Private Breakdown
  const isSynthetic =
    Boolean(appState.digest.is_synthetic) ||
    appState.digest.source_mode === "synthetic_verification_fixture";
  const hasRows = Array.isArray(op.top_snipers) && op.top_snipers.length > 0;
  els.opSniperTbody.innerHTML = "";
  if (!hasRows && !isSynthetic) {
    els.opSniperCardTitle.textContent = "Team & Map Aggregate Scope";
    els.opSniperCardSub.textContent = "Strictly team & map statistics (0 per-person rows published)";
    els.opSniperScopeBadge.textContent = "TEAM/MAP ONLY";
    els.opSniperScopeBadge.className = "scope-badge team-only";
    els.opAggregateNotice.classList.remove("hidden");
    els.opSniperTableWrap.classList.add("hidden");
  } else {
    els.opAggregateNotice.classList.add("hidden");
    els.opSniperTableWrap.classList.remove("hidden");
    if (isSynthetic) {
      els.opSniperCardTitle.textContent = "Per-Player Breakdown Schema Preview";
      els.opSniperCardSub.textContent = "Synthetic demo slots only · aligned to eligible rounds (>=4,700 or carry)";
      els.opSniperScopeBadge.textContent = "SYNTHETIC DEMO DATA ONLY";
      els.opSniperScopeBadge.className = "scope-badge synthetic-only";
    } else {
      els.opSniperCardTitle.textContent = "Local Private Player Breakdown";
      els.opSniperCardSub.textContent = "Local private run only · aligned to eligible rounds (>=4,700 or carry)";
      els.opSniperScopeBadge.textContent = "LOCAL PRIVATE";
      els.opSniperScopeBadge.className = "scope-badge";
    }
    if (!hasRows) {
      els.opSniperTbody.innerHTML = '<tr><td colspan="6" style="text-align:center;color:#94a3b8;">No Operator rounds recorded on this map.</td></tr>';
    } else {
      for (const s of op.top_snipers) {
        const tr = document.createElement("tr");
        const fRate = s.op_fielding_rate ?? s.op_buy_rate ?? 0;
        tr.innerHTML = `
          <td>${escapeHtml(s.player)}</td>
          <td>${escapeHtml(cap(s.agent))}</td>
          <td>${Number(s.op_rounds || 0)}</td>
          <td>${pct(fRate, 1)}</td>
          <td>${Number(s.op_kills || 0)}</td>
          <td>${Number(s.op_first_kills || 0)}</td>
        `;
        els.opSniperTbody.appendChild(tr);
      }
    }
  }

  els.opCorridorCount.textContent = `${(op.sightline_corridors || []).length} sightlines`;
  renderOperatorCanvas(els.opCanvas, mapInfo, op);
}

function buildBriefMarkdown() {
  const team = getSelectedTeam();
  const mapInfo = appState.digest.maps[appState.mapName];
  const brief = getActiveBrief();
  const op = getActiveOpProfile();
  const lines = [
    `# SkyLine ValScouter — 60s Timeout Counter-Strat Brief`,
    `- **Target Team**: ${team ? team.team_name : appState.teamId} (${team ? team.circuit : ""})`,
    `- **Map**: ${mapInfo ? mapInfo.display_name : appState.mapName}`,
    `- **Sampling Cadence**: ${team ? team.sampling_rate : "5Hz"}`,
    `- **Operator Risk**: ${op ? `${op.risk_level} (${pct(op.op_fielding_prob ?? op.op_trigger_prob ?? 0, 1)} fielding rate when >= 4,700 or carrying)` : "N/A"}`,
    ``,
    `## Priority Counter-Protocols`,
  ];
  for (const act of brief?.actions || []) {
    lines.push(`### [${act.priority}] ${act.headline}`);
    lines.push(`- **Evidence**: ${act.evidence}`);
    lines.push(`- **Counter-Protocol**: ${act.protocol}`);
    lines.push(`- **Confidence**: ${act.confidence}`);
    lines.push(``);
  }
  return lines.join("\n");
}

function renderBriefTab() {
  const team = getSelectedTeam();
  const mapInfo = appState.digest.maps[appState.mapName];
  const brief = getActiveBrief();
  const s = appState.digest.summary || {};

  els.briefHeaderTitle.textContent = `60s Coach Timeout Brief — ${team ? team.team_name : ""} on ${
    mapInfo ? mapInfo.display_name : cap(appState.mapName)
  }`;
  els.briefHeaderSub.textContent = `Actionable counter-strat protocols backed by 3D utility raycast lift & Operator economy triggers`;

  els.briefCards.innerHTML = "";
  const actions = brief?.actions || [];
  if (actions.length === 0) {
    els.briefCards.innerHTML = '<div class="empty-state">No counter-strat brief cards generated for this team & map.</div>';
  } else {
    for (const act of actions) {
      const card = document.createElement("article");
      const safeCategory = escapeHtml(act.category);
      const safePriority = escapeHtml(act.priority);
      card.className = `brief-item ${safeCategory}`;
      card.innerHTML = `
        <div class="brief-item-top">
          <div class="brief-tags">
            <span class="tag-pill ${act.priority === "P1" ? "p1" : ""}">${safePriority}</span>
            <span class="tag-pill">${escapeHtml(String(act.category || "").replace("_", " "))}</span>
          </div>
          <span class="count-chip">${escapeHtml(act.confidence)} CONFIDENCE</span>
        </div>
        <h3 class="brief-headline">${escapeHtml(act.headline)}</h3>
        <div class="brief-evidence">${escapeHtml(act.evidence)}</div>
        <p class="brief-protocol">${escapeHtml(act.protocol)}</p>
      `;
      els.briefCards.appendChild(card);
    }
  }

  const isSynthDigest =
    Boolean(appState.digest.is_synthetic) ||
    appState.digest.source_mode === "synthetic_verification_fixture";
  const aggScope = s.aggregation_scope || (isSynthDigest ? "synthetic_full_preview" : "team_map_only");
  const playerRows = Number(s.per_player_rows_published ?? 0);
  const scopeLabel = isSynthDigest
    ? `Synthetic Preview (${playerRows} Synthetic Rows)`
    : (aggScope === "team_map_only" && playerRows === 0
      ? "0 Raw Events · Team/Map Only (0 Player Rows)"
      : `0 Raw Events · Local Breakdown (${playerRows} Rows)`);
  const validSeriesLabel = s.series_streamed_total
    ? `${s.series_processed || 0} valid (of ${s.series_streamed_total} streamed)`
    : `${s.series_processed || 0} valid`;
  const corpusMaps = s.total_valid_maps_in_corpus || s.maps_covered || 0;
  const demoGames = s.displayed_games_covered || s.valid_games_processed || 0;
  const coverageLabel = `Corpus: ${s.valid_games_processed || 0}g / ${corpusMaps}m · Demo: ${demoGames}g / ${s.maps_covered || 0}m`;

  const provItems = [
    ["Source Mode", appState.digest.source_mode],
    ["Valid Series", validSeriesLabel],
    ["Corpus vs Demo", coverageLabel],
    ["Rounds Audited", String(s.rounds_processed || 0)],
    ["3D Ability Casts Joined", (s.ability_casts_3d_joined || 0).toLocaleString()],
    ["gap_exceeded Safe Fallbacks", String(s.gap_exceeded_fallbacks || 0)],
    ["5Hz / 1Hz Series Split", `${s.series_5hz || 0} (5Hz) / ${s.series_1hz || 0} (1Hz)`],
    ["Aggregation Scope", scopeLabel],
  ];
  els.provenanceList.innerHTML = provItems
    .map(([k, v]) => `<div class="prov-row"><span>${escapeHtml(k)}</span><span>${escapeHtml(v)}</span></div>`)
    .join("");
}

function renderActiveView() {
  if (!appState.digest) return;
  renderTopTelemetry();
  if (appState.activeTab === "utility") {
    renderUtilityTab();
  } else if (appState.activeTab === "operator") {
    renderOperatorTab();
  } else {
    renderBriefTab();
  }
}

function applyDigest(digestObj, sourceOverride = null) {
  const err = validateClientDigest(digestObj);
  if (err) {
    els.modalStatus.textContent = err;
    els.modalStatus.classList.add("error");
    return false;
  }
  if (sourceOverride) {
    digestObj = { ...digestObj, source_mode: sourceOverride };
  }
  appState.digest = digestObj;
  appState.teamId = "";
  appState.mapName = "";
  appState.side = "all";
  appState.agent = "all";
  appState.econ = "all";
  appState.selectedClusterIdx = 0;

  els.filterSide.value = "all";
  els.filterEcon.value = "all";
  populateTeamSelect();
  populateMapSelect();
  populateAgentSelect();
  renderActiveView();
  return true;
}

async function fetchJsonDigest(url) {
  const resp = await fetch(url, { cache: "no-store" });
  if (!resp.ok) throw new Error(`HTTP ${resp.status} loading ${url}`);
  return resp.json();
}

function bindEvents() {
  // Tab switching
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      appState.activeTab = btn.dataset.tab;
      document.querySelectorAll(".tab-btn").forEach((b) => {
        const active = b.dataset.tab === appState.activeTab;
        b.classList.toggle("active", active);
        b.setAttribute("aria-selected", String(active));
      });
      document.querySelectorAll(".tab-panel").forEach((p) => {
        p.classList.toggle("active", p.id === `panel-${appState.activeTab}`);
      });
      renderActiveView();
    });
  });

  // Filters
  els.filterTeam.addEventListener("change", () => {
    appState.teamId = els.filterTeam.value;
    appState.agent = "all";
    appState.selectedClusterIdx = 0;
    populateMapSelect();
    populateAgentSelect();
    renderActiveView();
  });

  els.filterMap.addEventListener("change", () => {
    appState.mapName = els.filterMap.value;
    appState.agent = "all";
    appState.selectedClusterIdx = 0;
    populateAgentSelect();
    renderActiveView();
  });

  els.filterSide.addEventListener("change", () => {
    appState.side = els.filterSide.value;
    appState.selectedClusterIdx = 0;
    renderActiveView();
  });

  els.filterAgent.addEventListener("change", () => {
    appState.agent = els.filterAgent.value;
    appState.selectedClusterIdx = 0;
    renderActiveView();
  });

  els.filterEcon.addEventListener("change", () => {
    appState.econ = els.filterEcon.value;
    appState.selectedClusterIdx = 0;
    renderActiveView();
  });

  // Canvas layer toggles
  const layerMap = [
    ["layer-density", "density"],
    ["layer-rays", "rays"],
    ["layer-impacts", "impacts"],
    ["layer-op", "op"],
  ];
  for (const [id, key] of layerMap) {
    document.getElementById(id).addEventListener("change", (ev) => {
      appState.layers[key] = ev.target.checked;
      renderUtilityTab();
    });
  }

  // Interactive click on tactical canvas nodes
  els.tacticalCanvas.addEventListener("click", (ev) => {
    const rect = els.tacticalCanvas.getBoundingClientRect();
    const x = ev.clientX - rect.left;
    const y = ev.clientY - rect.top;
    let bestIdx = -1;
    let bestDist = Infinity;
    for (const hb of appState.hitboxes) {
      const d = Math.hypot(x - hb.x, y - hb.y);
      if (d <= hb.r && d < bestDist) {
        bestDist = d;
        bestIdx = hb.index;
      }
    }
    if (bestIdx >= 0) {
      appState.selectedClusterIdx = bestIdx;
      renderUtilityTab();
    }
  });

  // Brief copy & export
  document.getElementById("copy-brief-btn").addEventListener("click", async () => {
    const md = buildBriefMarkdown();
    try {
      await navigator.clipboard.writeText(md);
      showToast("Timeout brief copied as Markdown.");
    } catch {
      showToast("Markdown prepared (clipboard unavailable in headless context).");
    }
  });

  document.getElementById("download-brief-btn").addEventListener("click", () => {
    const md = buildBriefMarkdown();
    const blob = new Blob([md], { type: "text/markdown;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `skyline-brief-${appState.mapName || "match"}.md`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
    showToast("Downloaded Markdown playbook.");
  });

  // Loader modal
  document.getElementById("open-loader-btn").addEventListener("click", () => {
    els.modalStatus.textContent = "";
    els.modalStatus.classList.remove("error");
    els.loaderModal.classList.remove("hidden");
  });
  document.getElementById("close-loader-btn").addEventListener("click", () => {
    els.loaderModal.classList.add("hidden");
  });

  const handleFile = (file) => {
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {
      try {
        const parsed = JSON.parse(String(reader.result || ""));
        if (applyDigest(parsed, "custom_local_upload")) {
          els.modalStatus.classList.remove("error");
          els.modalStatus.textContent = `Loaded ${file.name} (${(file.size / 1024).toFixed(1)} KB) client-side.`;
          els.loaderModal.classList.add("hidden");
          showToast(`Loaded custom digest: ${file.name}`);
        }
      } catch (err) {
        els.modalStatus.classList.add("error");
        els.modalStatus.textContent = `Invalid JSON: ${err.message}`;
      }
    };
    reader.readAsText(file);
  };

  els.fileInput.addEventListener("change", () => handleFile(els.fileInput.files?.[0]));
  els.dropZone.addEventListener("dragover", (e) => {
    e.preventDefault();
    els.dropZone.classList.add("dragover");
  });
  els.dropZone.addEventListener("dragleave", () => els.dropZone.classList.remove("dragover"));
  els.dropZone.addEventListener("drop", (e) => {
    e.preventDefault();
    els.dropZone.classList.remove("dragover");
    handleFile(e.dataTransfer?.files?.[0]);
  });

  document.getElementById("load-real-demo-btn").addEventListener("click", async () => {
    const data = await fetchJsonDigest("data/demo_digest.json");
    if (applyDigest(data)) {
      els.loaderModal.classList.add("hidden");
      showToast("Switched to bundled real GRID aggregate.");
    }
  });

  document.getElementById("load-synthetic-btn").addEventListener("click", async () => {
    const data = await fetchJsonDigest("data/synthetic_fixture.json");
    if (applyDigest(data)) {
      els.loaderModal.classList.add("hidden");
      showToast("Loaded synthetic 5Hz verification fixture.");
    }
  });

  window.addEventListener("resize", () => renderActiveView());
}

async function boot() {
  bindEvents();
  try {
    const data = await fetchJsonDigest("data/demo_digest.json");
    applyDigest(data);
  } catch (err) {
    // Fallback to synthetic fixture if demo_digest is absent
    const syn = await fetchJsonDigest("data/synthetic_fixture.json");
    applyDigest(syn);
  }
}

boot();
