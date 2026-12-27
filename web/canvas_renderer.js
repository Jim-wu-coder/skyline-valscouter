/**
 * SkyLine ValScouter — Procedural Zero-Trademark Tactical Canvas Renderer.
 *
 * Renders normalized [0, 1] GRID map-bounds topology (16x16 engagement contours +
 * aggregated bomb site centroids), 3D utility raycast clusters with aim cones & pitch
 * elevation indicators, and Operator sniper kill corridors (early <=25s vs late >25s).
 * Zero Riot Games map artwork or team logos are ever loaded.
 */

export function mapToCanvas(nx, ny, pad, w, h, inset = 16) {
  const usableW = Math.max(10, w - pad * 2 - inset * 2);
  const usableH = Math.max(10, h - pad * 2 - inset * 2);
  return {
    x: pad + inset + Math.max(0.01, Math.min(0.99, nx)) * usableW,
    y: pad + inset + Math.max(0.01, Math.min(0.99, ny)) * usableH,
  };
}

function boxesOverlap(a, b, margin = 2) {
  return !(
    a.x2 + margin < b.x1 ||
    a.x1 - margin > b.x2 ||
    a.y2 + margin < b.y1 ||
    a.y1 - margin > b.y2
  );
}

function drawBaseTopology(ctx, mapInfo, width, height, pad, showDensity, layoutOut) {
  // Deep tactical slate background
  const bg = ctx.createRadialGradient(
    width * 0.5,
    height * 0.5,
    30,
    width * 0.5,
    height * 0.5,
    Math.max(width, height) * 0.72
  );
  bg.addColorStop(0, "#0d182d");
  bg.addColorStop(1, "#050912");
  ctx.fillStyle = bg;
  ctx.fillRect(0, 0, width, height);

  const usableW = width - pad * 2;
  const usableH = height - pad * 2;

  // Fine tactical coordinate grid (8x8)
  ctx.strokeStyle = "rgba(56, 189, 248, 0.08)";
  ctx.lineWidth = 1;
  for (let i = 0; i <= 8; i++) {
    const gx = pad + (usableW * i) / 8;
    const gy = pad + (usableH * i) / 8;
    ctx.beginPath();
    ctx.moveTo(gx, pad);
    ctx.lineTo(gx, pad + usableH);
    ctx.stroke();

    ctx.beginPath();
    ctx.moveTo(pad, gy);
    ctx.lineTo(pad + usableW, gy);
    ctx.stroke();
  }

  // Outer tactical frame
  ctx.strokeStyle = "rgba(56, 189, 248, 0.28)";
  ctx.lineWidth = 1.2;
  ctx.strokeRect(pad, pad, usableW, usableH);

  // Axis coordinate ticks
  ctx.fillStyle = "rgba(148, 163, 184, 0.55)";
  ctx.font = "600 10px ui-monospace, SFMono-Regular, Menlo, monospace";
  const cols = ["A", "B", "C", "D", "E", "F", "G", "H"];
  for (let i = 0; i < 8; i++) {
    ctx.fillText(cols[i], pad + (usableW * (i + 0.5)) / 8 - 3, pad - 8);
    ctx.fillText(String(i + 1), pad - 16, pad + (usableH * (i + 0.5)) / 8 + 3);
  }

  if (!mapInfo) return;

  // Procedural Engagement Density Contours (derived strictly from coarse 16x16 grid)
  const inset = 16;
  const innerW = usableW - inset * 2;
  const innerH = usableH - inset * 2;
  if (showDensity && Array.isArray(mapInfo.density_grid)) {
    const n = mapInfo.grid_size || mapInfo.density_grid.length || 16;
    const cellW = innerW / n;
    const cellH = innerH / n;
    for (let gy = 0; gy < n; gy++) {
      const row = mapInfo.density_grid[gy];
      if (!row) continue;
      for (let gx = 0; gx < n; gx++) {
        const val = Number(row[gx] || 0);
        if (val <= 0) continue;
        const intensity = Math.min(1, val / 9);
        const cx = pad + inset + (gx + 0.5) * cellW;
        const cy = pad + inset + (gy + 0.5) * cellH;
        const rad = Math.max(cellW, cellH) * 1.15;
        const g = ctx.createRadialGradient(cx, cy, 1, cx, cy, rad);
        g.addColorStop(0, `rgba(56, 189, 248, ${(0.06 + intensity * 0.24).toFixed(3)})`);
        g.addColorStop(1, "rgba(56, 189, 248, 0)");
        ctx.fillStyle = g;
        ctx.beginPath();
        ctx.arc(cx, cy, rad, 0, Math.PI * 2);
        ctx.fill();

        if (val >= 3) {
          ctx.strokeStyle = `rgba(148, 163, 184, ${(0.07 + intensity * 0.14).toFixed(3)})`;
          ctx.lineWidth = 0.8;
          ctx.strokeRect(pad + inset + gx * cellW + 1, pad + inset + gy * cellH + 1, cellW - 2, cellH - 2);
        }
      }
    }
  }

  // Aggregated Bomb-Plant Site Anchors (clamped safely inside frame so rings never touch borders or bounds text)
  const zones = mapInfo.plant_zones || [];
  const siteRadius = 21;
  for (const z of zones) {
    const rawPt = mapToCanvas(z.nx, z.ny, pad, width, height, inset);
    const pt = {
      x: Math.max(pad + siteRadius + 4, Math.min(pad + usableW - siteRadius - 4, rawPt.x)),
      y: Math.max(pad + siteRadius + 4, Math.min(pad + usableH - siteRadius - 4, rawPt.y)),
    };
    ctx.save();
    ctx.strokeStyle = "rgba(248, 250, 252, 0.34)";
    ctx.fillStyle = "rgba(15, 23, 42, 0.74)";
    ctx.lineWidth = 1.4;
    ctx.setLineDash([4, 3]);
    ctx.beginPath();
    ctx.arc(pt.x, pt.y, siteRadius, 0, Math.PI * 2);
    ctx.fill();
    ctx.stroke();
    ctx.setLineDash([]);

    ctx.fillStyle = "#e2e8f0";
    ctx.font = "700 10.5px -apple-system, BlinkMacSystemFont, sans-serif";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    const lbl = z.label.toUpperCase();
    ctx.fillText(lbl, pt.x, pt.y);
    const tw = ctx.measureText(lbl).width;
    layoutOut.siteLabelBoxes.push({
      label: lbl,
      cx: pt.x,
      cy: pt.y,
      x1: pt.x - tw / 2 - 2,
      y1: pt.y - 7,
      x2: pt.x + tw / 2 + 2,
      y2: pt.y + 7,
    });
    ctx.restore();
  }

  // Bounds scale footer placed cleanly outside the tactical plot frame at bottom-left
  if (mapInfo.bounds_span) {
    const text = `GRID BOUNDS ${mapInfo.bounds_span.width_m}m × ${mapInfo.bounds_span.height_m}m · ${mapInfo.games_analyzed}g`;
    ctx.save();
    ctx.fillStyle = "rgba(148, 163, 184, 0.78)";
    ctx.font = "600 10px ui-monospace, SFMono-Regular, Menlo, monospace";
    ctx.textAlign = "left";
    ctx.textBaseline = "alphabetic";
    const bx = pad + 2;
    const by = pad + usableH + 17;
    ctx.fillText(text, bx, by);
    const tw = ctx.measureText(text).width;
    layoutOut.boundsTextBox = { x1: bx, y1: by - 10, x2: bx + tw, y2: by + 2 };
    ctx.restore();
  }
}

function drawArrowHead(ctx, x1, y1, x2, y2, size, color) {
  const angle = Math.atan2(y2 - y1, x2 - x1);
  ctx.save();
  ctx.fillStyle = color;
  ctx.beginPath();
  ctx.moveTo(x2, y2);
  ctx.lineTo(x2 - size * Math.cos(angle - Math.PI / 6), y2 - size * Math.sin(angle - Math.PI / 6));
  ctx.lineTo(x2 - size * Math.cos(angle + Math.PI / 6), y2 - size * Math.sin(angle + Math.PI / 6));
  ctx.closePath();
  ctx.fill();
  ctx.restore();
}

function placeBadgeAvoidingObstacles(x, y, r, dirX, dirY, obstacles, boundsRect) {
  const mkBox = (cx, cy) => ({ x1: cx - r, y1: cy - r, x2: cx + r, y2: cy + r });
  const inside = (cx, cy) =>
    cx - r >= boundsRect.x1 &&
    cx + r <= boundsRect.x2 &&
    cy - r >= boundsRect.y1 &&
    cy + r <= boundsRect.y2;
  const clear = (cx, cy) =>
    inside(cx, cy) && obstacles.every((ob) => !boxesOverlap(mkBox(cx, cy), ob, 3));

  if (clear(x, y)) return { x, y, shifted: false };

  const norm = Math.hypot(dirX, dirY) || 1;
  const ux = dirX / norm;
  const uy = dirY / norm;
  const angles = [
    Math.atan2(uy, ux),
    Math.atan2(-uy, -ux),
    Math.atan2(ux, -uy),
    Math.atan2(-ux, uy),
    0,
    Math.PI / 2,
    Math.PI,
    -Math.PI / 2,
  ];
  for (const dist of [24, 32, 42, 52]) {
    for (const ang of angles) {
      const cx = x + Math.cos(ang) * dist;
      const cy = y + Math.sin(ang) * dist;
      if (clear(cx, cy)) return { x: cx, y: cy, shifted: true };
    }
  }
  return {
    x: Math.max(boundsRect.x1 + r, Math.min(boundsRect.x2 - r, x)),
    y: Math.max(boundsRect.y1 + r, Math.min(boundsRect.y2 - r, y)),
    shifted: true,
  };
}

export function renderUtilityCanvas(canvas, state) {
  if (!canvas) return [];
  const dpr = window.devicePixelRatio || 1;
  const rect = canvas.getBoundingClientRect();
  const cssW = Math.max(320, Math.round(rect.width || canvas.width));
  const cssH = Math.max(260, Math.round(rect.height || canvas.height));

  if (canvas.width !== Math.round(cssW * dpr) || canvas.height !== Math.round(cssH * dpr)) {
    canvas.width = Math.round(cssW * dpr);
    canvas.height = Math.round(cssH * dpr);
  }

  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

  const pad = 28;
  const inset = 16;
  const layoutOut = { siteLabelBoxes: [], badgeBoxes: [], boundsTextBox: null };
  drawBaseTopology(ctx, state.mapInfo, cssW, cssH, pad, state.layers.density, layoutOut);

  // Optional Operator Sightline Overlay
  if (state.layers.op && state.opProfile && Array.isArray(state.opProfile.sightline_corridors)) {
    for (const lane of state.opProfile.sightline_corridors) {
      const p1 = mapToCanvas(lane.origin.nx, lane.origin.ny, pad, cssW, cssH, inset);
      const p2 = mapToCanvas(lane.target.nx, lane.target.ny, pad, cssW, cssH, inset);
      ctx.save();
      const isEarly = Number(lane.early_kills || 0) > 0;
      ctx.strokeStyle = isEarly ? "rgba(251, 113, 133, 0.58)" : "rgba(245, 158, 11, 0.45)";
      ctx.lineWidth = Math.min(4, 1.5 + lane.kills * 0.45);
      ctx.setLineDash([6, 4]);
      ctx.beginPath();
      ctx.moveTo(p1.x, p1.y);
      ctx.lineTo(p2.x, p2.y);
      ctx.stroke();
      ctx.setLineDash([]);
      drawArrowHead(ctx, p1.x, p1.y, p2.x, p2.y, 7, isEarly ? "rgba(251, 113, 133, 0.85)" : "rgba(245, 158, 11, 0.75)");
      ctx.restore();
    }
  }

  // Render 3D Utility Raycast Clusters (draw selected cluster last so its node & label stay on top)
  const hitboxes = [];
  const clusters = state.clusters || [];
  const drawOrder = clusters
    .map((_, idx) => idx)
    .sort((a, b) => (a === state.selectedIndex ? 1 : b === state.selectedIndex ? -1 : a - b));

  for (const i of drawOrder) {
    const c = clusters[i];
    const isSel = i === state.selectedIndex;
    const pCast = mapToCanvas(c.cast.nx, c.cast.ny, pad, cssW, cssH, inset);
    const pTgt = mapToCanvas(c.target.nx, c.target.ny, pad, cssW, cssH, inset);

    const isHighLift = c.win_lift >= 0.08;
    const baseColor = isHighLift
      ? "#34d399"
      : c.side === "attacker"
      ? "#38bdf8"
      : "#f59e0b";
    const glowColor = isHighLift
      ? "rgba(52, 211, 153, 0.28)"
      : c.side === "attacker"
      ? "rgba(56, 189, 248, 0.28)"
      : "rgba(245, 158, 11, 0.28)";

    // Aim raycast cone + vector
    if (state.layers.rays) {
      const dx = pTgt.x - pCast.x;
      const dy = pTgt.y - pCast.y;
      const dist = Math.hypot(dx, dy);
      if (dist > 4) {
        const ang = Math.atan2(dy, dx);
        const spread = isSel ? 0.22 : 0.16;
        ctx.save();
        ctx.fillStyle = isSel ? glowColor : glowColor.replace("0.28", "0.14");
        ctx.beginPath();
        ctx.moveTo(pCast.x, pCast.y);
        ctx.arc(pCast.x, pCast.y, Math.min(dist, 92), ang - spread, ang + spread);
        ctx.closePath();
        ctx.fill();

        ctx.strokeStyle = baseColor;
        ctx.globalAlpha = isSel ? 0.98 : 0.68;
        ctx.lineWidth = isSel ? 2.6 : 1.6;
        ctx.beginPath();
        ctx.moveTo(pCast.x, pCast.y);
        ctx.lineTo(pTgt.x, pTgt.y);
        ctx.stroke();
        drawArrowHead(ctx, pCast.x, pCast.y, pTgt.x, pTgt.y, isSel ? 8 : 6, baseColor);
        ctx.restore();
      }
    }

    // Estimated landing/impact zone ring
    if (state.layers.impacts) {
      ctx.save();
      const impR = isSel ? 15 : 10;
      ctx.strokeStyle = baseColor;
      ctx.fillStyle = glowColor;
      ctx.globalAlpha = isSel ? 0.95 : 0.55;
      ctx.lineWidth = isSel ? 2 : 1.2;
      ctx.setLineDash([3, 2]);
      ctx.beginPath();
      ctx.arc(pTgt.x, pTgt.y, impR, 0, Math.PI * 2);
      ctx.fill();
      ctx.stroke();
      ctx.restore();
    }

    // Cast origin anchor circle
    const nodeR = Math.min(13, 6 + Math.sqrt(c.count) * 1.35);
    ctx.save();
    if (isSel) {
      ctx.strokeStyle = "#ffffff";
      ctx.lineWidth = 2.4;
      ctx.beginPath();
      ctx.arc(pCast.x, pCast.y, nodeR + 4, 0, Math.PI * 2);
      ctx.stroke();
    }
    ctx.fillStyle = baseColor;
    ctx.beginPath();
    ctx.arc(pCast.x, pCast.y, nodeR, 0, Math.PI * 2);
    ctx.fill();

    // Count inside node
    ctx.fillStyle = "#040812";
    ctx.font = "800 10px ui-monospace, SFMono-Regular, Menlo, monospace";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(String(c.count), pCast.x, pCast.y + 0.5);

    // Compact label for selected cluster only (zero text collisions!)
    if (isSel) {
      const label = `${c.agent.toUpperCase()} · ${c.ability} (${c.pitch_deg >= 0 ? "+" : ""}${c.pitch_deg}°)`;
      ctx.font = "700 11px -apple-system, BlinkMacSystemFont, sans-serif";
      const tw = ctx.measureText(label).width + 14;
      const lx = Math.max(pad + 4, Math.min(cssW - pad - tw - 4, pCast.x - tw / 2));
      const ly = pCast.y > pad + 38 ? pCast.y - nodeR - 26 : pCast.y + nodeR + 10;
      ctx.fillStyle = "rgba(8, 13, 24, 0.94)";
      ctx.strokeStyle = baseColor;
      ctx.lineWidth = 1.2;
      ctx.beginPath();
      ctx.roundRect(lx, ly, tw, 20, 5);
      ctx.fill();
      ctx.stroke();
      ctx.fillStyle = "#f8fafc";
      ctx.textAlign = "left";
      ctx.textBaseline = "middle";
      ctx.fillText(label, lx + 7, ly + 10);
    }
    ctx.restore();

    hitboxes.push({ index: i, x: pCast.x, y: pCast.y, r: nodeR + 6 });
  }

  if (clusters.length === 0) {
    ctx.fillStyle = "rgba(148, 163, 184, 0.85)";
    ctx.font = "600 13px -apple-system, BlinkMacSystemFont, sans-serif";
    ctx.textAlign = "center";
    ctx.fillText("No 3D utility clusters match the active filter combination.", cssW / 2, cssH / 2);
  }

  canvas.__skylineLayout = layoutOut;
  return hitboxes;
}

export function renderOperatorCanvas(canvas, mapInfo, opProfile) {
  if (!canvas) return;
  const dpr = window.devicePixelRatio || 1;
  const rect = canvas.getBoundingClientRect();
  const cssW = Math.max(320, Math.round(rect.width || canvas.width));
  const cssH = Math.max(240, Math.round(rect.height || canvas.height));

  if (canvas.width !== Math.round(cssW * dpr) || canvas.height !== Math.round(cssH * dpr)) {
    canvas.width = Math.round(cssW * dpr);
    canvas.height = Math.round(cssH * dpr);
  }

  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

  const pad = 28;
  const inset = 16;
  const layoutOut = { siteLabelBoxes: [], badgeBoxes: [], boundsTextBox: null };
  drawBaseTopology(ctx, mapInfo, cssW, cssH, pad, true, layoutOut);

  const corridors = (opProfile && opProfile.sightline_corridors) || [];
  if (corridors.length === 0) {
    ctx.fillStyle = "rgba(148, 163, 184, 0.85)";
    ctx.font = "600 12px -apple-system, BlinkMacSystemFont, sans-serif";
    ctx.textAlign = "center";
    ctx.fillText("No repeated (n >= 2) Operator sightline corridors on this map.", cssW / 2, cssH / 2);
    canvas.__skylineLayout = layoutOut;
    return;
  }

  const boundsRect = {
    x1: pad + 4,
    y1: pad + 4,
    x2: cssW - pad - 4,
    y2: cssH - pad - 4,
  };
  const obstacles = [...layoutOut.siteLabelBoxes];
  if (layoutOut.boundsTextBox) obstacles.push(layoutOut.boundsTextBox);

  for (const lane of corridors) {
    const p1 = mapToCanvas(lane.origin.nx, lane.origin.ny, pad, cssW, cssH, inset);
    const p2 = mapToCanvas(lane.target.nx, lane.target.ny, pad, cssW, cssH, inset);
    const isEarly = Number(lane.early_kills || 0) > 0;
    const col = isEarly ? "#fb7185" : "#f59e0b";
    const glow = isEarly ? "rgba(251, 113, 133, 0.24)" : "rgba(245, 158, 11, 0.2)";

    ctx.save();
    // Sightline glow
    ctx.strokeStyle = glow;
    ctx.lineWidth = 7 + lane.kills * 1.2;
    ctx.lineCap = "round";
    ctx.beginPath();
    ctx.moveTo(p1.x, p1.y);
    ctx.lineTo(p2.x, p2.y);
    ctx.stroke();

    // Crisp laser sightline (solid crimson for early <=25s picks, dashed amber for late >25s kills)
    ctx.strokeStyle = col;
    ctx.lineWidth = 2.1 + Math.min(2.2, lane.kills * 0.35);
    if (!isEarly) ctx.setLineDash([6, 4]);
    ctx.beginPath();
    ctx.moveTo(p1.x, p1.y);
    ctx.lineTo(p2.x, p2.y);
    ctx.stroke();
    ctx.setLineDash([]);
    drawArrowHead(ctx, p1.x, p1.y, p2.x, p2.y, 8, col);

    // Small origin dot at exact sniper spot
    ctx.fillStyle = col;
    ctx.beginPath();
    ctx.arc(p1.x, p1.y, 3.5, 0, Math.PI * 2);
    ctx.fill();

    // Anti-collision placement for kill badge (never overlaps SITE labels, other badges, or GRID BOUNDS)
    const badgeR = 10;
    const placed = placeBadgeAvoidingObstacles(
      p1.x,
      p1.y,
      badgeR,
      p2.x - p1.x,
      p2.y - p1.y,
      obstacles,
      boundsRect
    );

    if (placed.shifted) {
      ctx.strokeStyle = "rgba(248, 250, 252, 0.45)";
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(p1.x, p1.y);
      ctx.lineTo(placed.x, placed.y);
      ctx.stroke();
    }

    ctx.fillStyle = "#080d18";
    ctx.strokeStyle = col;
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.arc(placed.x, placed.y, badgeR, 0, Math.PI * 2);
    ctx.fill();
    ctx.stroke();

    ctx.fillStyle = "#f8fafc";
    ctx.font = "800 9px ui-monospace, SFMono-Regular, Menlo, monospace";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(`${lane.kills}K`, placed.x, placed.y + 0.5);

    const bBox = {
      label: `${lane.kills}K`,
      x1: placed.x - badgeR,
      y1: placed.y - badgeR,
      x2: placed.x + badgeR,
      y2: placed.y + badgeR,
    };
    obstacles.push(bBox);
    layoutOut.badgeBoxes.push(bBox);
    ctx.restore();
  }

  canvas.__skylineLayout = layoutOut;
}
