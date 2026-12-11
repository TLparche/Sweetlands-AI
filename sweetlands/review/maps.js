const last = { key: "", guid: "", side: "", hex: "", zoom: 1 };

export async function mapTab(root, rows, ui) {
  const { api, el, button, field, option, raster, act, run, panel } = ui;
  const maps = rows.filter((r) => r.section === "maps" && r.key.split("/").length === 2);
  if (!maps.length) {
    root.append(el("p", "등록된 맵이 없습니다."));
    return;
  }
  const pick = el("select");
  for (const r of maps) option(pick, r.key, r.label || r.key);
  if (maps.some((r) => r.key === last.key)) pick.value = last.key;
  const bar = el("div", null, "toolbar"),
    area = el("div", null, "stack");
  bar.append(field("맵 데이터", pick));
  root.append(bar, area);
  let revision = 0;
  async function selectMap() {
    const turn = ++revision;
    last.key = pick.value;
    const item = await api("item", { key: last.key });
    const view = await api("map", { key: last.key, ...(last.guid ? { guid: last.guid } : {}) });
    if (turn !== revision || !root.isConnected) return;
    area.replaceChildren();
    const side = el("select");
    for (const s of item.data.sides) option(side, s.id, s.label || s.id);
    if (item.data.sides.some((s) => s.id === last.side)) side.value = last.side;
    const opts = el("div", null, "toolbar");
    opts.append(field("면", side));
    area.append(opts);
    if (view.guids.length) {
      const guid = el("select");
      for (const g of view.guids) option(guid, g, g);
      guid.value = view.guid;
      opts.append(field("좌표 원본", guid));
      guid.onchange = run(async () => {
        last.guid = guid.value;
        last.hex = "";
        await selectMap();
      });
    }
    const region = panel("헥스와 변"),
      editor = panel("헥스 지형");
    area.append(region, editor);
    let img = null;
    if (view.image) img = await raster(view.image);
    if (turn !== revision || !root.isConnected) return;
    const points = view.points;
    const hexPoints = points.filter((p) => p.axial !== null);
    const size = view.size || [800, 600];
    const canvas = el("canvas"),
      stage = el("div", null, "mapstage");
    const hexLabel = el("input"),
      edgeLabel = el("input"),
      snapLabel = el("input");
    const toggles = el("div", null, "toolbar");
    for (const [b, title] of [
      [hexLabel, "헥스"],
      [edgeLabel, "변"],
      [snapLabel, "스냅 번호"],
    ]) {
      b.type = "checkbox";
      b.checked = true;
      b.style.width = "auto";
      const label = el("label");
      label.append(b, document.createTextNode(title));
      toggles.append(label);
      b.onchange = paint;
    }
    const calibrator = el("select"),
      calibrationText = el("p", null, "muted");
    let marks = null;
    const calibration = el("div", null, "toolbar");
    for (const pt of hexPoints) option(calibrator, pt.id, pt.id);
    calibrator.setAttribute("aria-label", "보정할 기준 헥스");
    const saveCal = button("보정 저장", () =>
      act({ item: item.key, action: "calibrate", guid: view.guid, version: view.version, marks }),
    );
    const start = button("두 점으로 보정", () => setMarks([]));
    function setMarks(next) {
      marks = next;
      start.hidden = marks !== null;
      calibrator.hidden = saveCal.hidden = marks === null;
      saveCal.disabled = marks?.length !== 2;
      calibrationText.textContent =
        marks === null
          ? view.calibrated
            ? "저장된 보정 적용"
            : "이미지 경계 기준 추정 좌표"
          : marks.length === 2
            ? "두 점을 확인한 뒤 보정을 저장하세요."
            : marks.length + 1 + "번째 기준 헥스를 선택하고 이미지에서 해당 중심을 클릭하세요.";
      paint();
    }
    calibration.append(
      start,
      calibrator,
      saveCal,
      button("보정 취소", () => setMarks(null)),
    );
    const zoom = button("확대", () => {
      last.zoom = Math.min(6, last.zoom * 1.4);
      paint();
    });
    toggles.append(
      zoom,
      button("축소", () => {
        last.zoom = Math.max(0.5, last.zoom / 1.4);
        paint();
      }),
    );
    canvas.setAttribute("aria-label", "맵 이미지와 헥스 및 변 좌표");
    if (points.length) {
      stage.append(canvas);
      region.append(toggles, stage, calibrationText);
      if (img) region.append(calibration);
    } else region.append(el("p", "좌표 파일이 없습니다. 목록에서 헥스를 선택하세요.", "muted"));
    const hexSelect = el("select"),
      terrain = el("select"),
      info = el("div", null, "stack");
    const sideData = () => item.data.sides.find((s) => s.id === side.value);
    const current = () => sideData().hexes.find((h) => h.id === hexSelect.value);
    function showHex() {
      last.hex = hexSelect.value;
      last.side = side.value;
      const h = current();
      terrain.value = h?.terrain || "";
      info.replaceChildren(el("p", "현재 지형 · " + (h?.terrain || "미입력")));
      for (const [s, proposal] of Object.entries(item.proposals)) {
        const proposed = proposal?.sides
          ?.find((v) => v.id === side.value)
          ?.hexes?.find((v) => v.id === last.hex);
        info.append(el("p", "제안 " + s.toUpperCase() + " · " + (proposed?.terrain || "미입력")));
      }
      paint();
    }
    function loadHexes() {
      hexSelect.replaceChildren();
      const ids = new Set([...hexPoints.map((p) => p.id), ...sideData().hexes.map((h) => h.id)]);
      for (const id of ids) option(hexSelect, id, id);
      if (ids.has(last.hex)) hexSelect.value = last.hex;
      showHex();
    }
    async function saveTerrain() {
      if (!terrain.value || !hexSelect.value) throw Error("헥스와 지형을 선택하세요");
      const data = structuredClone(item.data),
        sideRow = data.sides.find((s) => s.id === side.value);
      const old = sideRow.hexes.find((h) => h.id === hexSelect.value);
      if (old) old.terrain = terrain.value;
      else {
        const pt = hexPoints.find((p) => p.id === hexSelect.value);
        sideRow.hexes.push({ id: pt.id, x: pt.axial[0], y: pt.axial[1], terrain: terrain.value });
      }
      await act({ item: item.key, version: item.version, action: "edit", data });
    }
    option(terrain, "", "지형 선택");
    for (const row of rows.filter(
      (r) => r.section === "terrain_types" && r.key.split("/").length === 2,
    )) {
      const id = row.key.split("/")[1].replaceAll("~1", "/").replaceAll("~0", "~");
      option(terrain, id, (row.label ? row.label + " · " : "") + id);
    }
    editor.append(
      field("헥스", hexSelect),
      info,
      field("변경할 지형", terrain),
      button("지형 저장", saveTerrain, "primary"),
    );
    side.onchange = loadHexes;
    hexSelect.onchange = showHex;
    function paint() {
      if (!points.length) return;
      const width = Math.max(360, stage.clientWidth || 720) * last.zoom;
      const scale = width / size[0],
        height = size[1] * scale;
      canvas.width = Math.ceil(width);
      canvas.height = Math.ceil(height);
      const ctx = canvas.getContext("2d");
      ctx.fillStyle = "#dde7df";
      ctx.fillRect(0, 0, width, height);
      if (img) ctx.drawImage(img, 0, 0, width, height);
      if (edgeLabel.checked) {
        ctx.strokeStyle = "rgba(40,65,85,.7)";
        ctx.lineWidth = 1.5;
        ctx.beginPath();
        for (const [a, b] of view.segments) {
          ctx.moveTo(a[0] * scale, a[1] * scale);
          ctx.lineTo(b[0] * scale, b[1] * scale);
        }
        ctx.stroke();
      }
      ctx.font = "12px system-ui";
      ctx.lineWidth = 3;
      ctx.strokeStyle = "#fff";
      for (const p of points) {
        const isHex = p.axial !== null;
        if (isHex ? !hexLabel.checked : !edgeLabel.checked) continue;
        const [x, y] = p.pixel.map((v) => v * scale);
        ctx.fillStyle = p.id === last.hex ? "#c74916" : isHex ? "#014d38" : "#354977";
        ctx.beginPath();
        ctx.arc(x, y, isHex ? 4 : 2, 0, Math.PI * 2);
        ctx.fill();
        const text = p.id + (snapLabel.checked ? " #" + p.snap : "");
        ctx.strokeText(text, x + 4, y - 3);
        ctx.fillText(text, x + 4, y - 3);
      }
      for (const [i, m] of (marks || []).entries()) {
        const [x, y] = m.pixel.map((v) => v * scale);
        ctx.fillStyle = "#b63520";
        ctx.fillRect(x - 4, y - 4, 8, 8);
        ctx.fillText(String(i + 1), x + 7, y);
      }
    }
    canvas.onclick = run((e) => {
      const rect = canvas.getBoundingClientRect();
      const x = ((e.clientX - rect.left) * size[0]) / rect.width,
        y = ((e.clientY - rect.top) * size[1]) / rect.height;
      if (marks !== null) {
        if (marks.length === 2) return;
        if (marks.some((v) => v.hex === calibrator.value))
          throw Error("다른 기준 헥스를 선택하세요");
        setMarks([...marks, { hex: calibrator.value, pixel: [x, y] }]);
        return;
      }
      let best = null,
        distance = Infinity;
      for (const pt of hexPoints) {
        const d = Math.hypot(pt.pixel[0] - x, pt.pixel[1] - y);
        if (d < distance) {
          best = pt;
          distance = d;
        }
      }
      if (best) {
        hexSelect.value = best.id;
        showHex();
      }
    });
    loadHexes();
    setMarks(null);
  }
  pick.onchange = run(async () => {
    last.guid = "";
    last.hex = "";
    await selectMap();
  });
  await selectMap();
}
