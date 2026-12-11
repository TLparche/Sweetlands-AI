import { mapTab } from "./maps.js";

const $ = (selector) => document.querySelector(selector);
const token = new URLSearchParams(location.hash.slice(1)).get("token");
if (token) {
  sessionStorage.setItem("review-token", token);
  history.replaceState(null, "", location.pathname + location.search);
}
const state = {
  rows: [],
  tab: "items",
  key: new URL(location.href).searchParams.get("item"),
  serial: 0,
  dirty: false,
  busy: false,
  sections: new Set(),
};
const statuses = { draft: "초안", reviewed: "승인됨", disputed: "이의 있음" };
const names = {
  meta: "기본 정보",
  resources: "자원",
  score_kinds: "점수 분류",
  terrain_types: "지형 분류",
  selectors: "조회 조건",
  spaces: "행동 공간",
  buildings: "건물",
  tracks: "트랙",
  personal_boards: "개인 보드",
  characters: "캐릭터",
  tech_tiles: "기술 타일",
  cards: "카드",
  support_tiles: "지원 타일",
  solo_decks: "1인용 덱",
  maps: "맵",
  milestones: "목표",
  final_tiles: "종료 타일",
  rounds: "라운드",
  income: "수입",
  passing: "패스",
  conversions: "교환",
  scoring: "점수 계산",
};
const pretty = (value) => JSON.stringify(value, null, 2);
function el(tag, text, cls) {
  const node = document.createElement(tag);
  if (text != null) node.textContent = text;
  if (cls) node.className = cls;
  return node;
}
function run(fn) {
  return async (...args) => {
    try {
      $("#error").hidden = true;
      await fn(...args);
    } catch (e) {
      $("#error").textContent = e.message;
      $("#error").hidden = false;
    }
  };
}
function button(text, fn, cls) {
  const b = el("button", text, cls);
  b.onclick = run(fn);
  return b;
}
function field(text, element) {
  const label = el("label", text, "field");
  label.append(element);
  return label;
}
function panel(title) {
  const p = el("section", null, "panel");
  p.append(el("h3", title));
  return p;
}
function option(select, value, text) {
  select.add(new Option(text, value));
}
async function api(route, params = {}, body) {
  const address = new URL("/api/" + route, location.origin);
  address.search = new URLSearchParams(params);
  const headers = { "X-Review-Token": sessionStorage.getItem("review-token") || "" };
  const init = { headers };
  if (body) {
    init.method = "POST";
    headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(body);
  }
  const res = await fetch(address, init);
  if (!res.ok) throw Error((await res.json()).error || res.statusText);
  return route === "image" ? res.blob() : res.json();
}
async function raster(path) {
  const blob = await api("image", { path });
  const url = URL.createObjectURL(blob);
  const img = new Image();
  try {
    img.src = url;
    await img.decode();
    return img;
  } finally {
    URL.revokeObjectURL(url);
  }
}
function picture(region) {
  const fig = el("figure");
  fig.append(el("figcaption", region.label || region.image || "출처"));
  if (!region.image) return fig;
  const viewport = el("div", null, "viewport"),
    layer = el("div", null, "picture");
  viewport.append(layer);
  const toolbar = el("div", null, "toolbar");
  fig.append(viewport, toolbar);
  raster(region.image)
    .then((img) => {
      layer.append(img);
      const w = img.naturalWidth,
        h = img.naturalHeight;
      let zoom = 1;
      const box = region.box;
      function scale(factor, focus = false) {
        const previous = zoom;
        const width = viewport.clientWidth || 300;
        const height = viewport.clientHeight || 220;
        const cx =
          focus && box
            ? (box[0] + box[2]) / (2 * w)
            : (viewport.scrollLeft + width / 2) / (width * previous);
        const cy =
          focus && box
            ? (box[1] + box[3]) / (2 * h)
            : (viewport.scrollTop + height / 2) / ((width * previous * h) / w);
        zoom = Math.max(1, Math.min(32, factor));
        layer.style.width = zoom * 100 + "%";
        viewport.scrollLeft = cx * width * zoom - width / 2;
        viewport.scrollTop = (cy * width * zoom * h) / w - height / 2;
      }
      if (box) {
        const [x, y, right, bottom] = box;
        const mark = el("span", null, "box");
        Object.assign(mark.style, {
          left: (100 * x) / w + "%",
          top: (100 * y) / h + "%",
          width: (100 * (right - x)) / w + "%",
          height: (100 * (bottom - y)) / h + "%",
        });
        layer.append(mark);
        const focus = () =>
          scale(
            Math.min(
              w / (right - x),
              ((viewport.clientHeight || 220) * w) / ((bottom - y) * (viewport.clientWidth || 300)),
            ) * 0.86,
            true,
          );
        toolbar.append(button("영역 맞춤", focus));
        focus();
      }
      toolbar.append(
        button("축소", () => scale(zoom / 1.5)),
        button("확대", () => scale(zoom * 1.5)),
        button("전체", () => scale(1)),
      );
      let drag;
      viewport.onpointerdown = (e) => {
        if (e.pointerType !== "mouse") return;
        e.preventDefault();
        viewport.setPointerCapture(e.pointerId);
        drag = [e.clientX, e.clientY, viewport.scrollLeft, viewport.scrollTop];
      };
      viewport.onpointermove = (e) => {
        if (drag) viewport.scrollTo(drag[2] + drag[0] - e.clientX, drag[3] + drag[1] - e.clientY);
      };
      viewport.onlostpointercapture = () => {
        drag = null;
      };
    })
    .catch((e) => {
      viewport.textContent = e.message;
    });
  return fig;
}
function validation(data) {
  const view = $("#validation"),
    msgs = [...data.errors, ...data.warnings];
  view.hidden = !msgs.length;
  view.querySelector("summary").textContent =
    "전체 데이터 검사 · 오류 " + data.errors.length + " · 알림 " + data.warnings.length;
  view.querySelector("ul").replaceChildren(...msgs.map((m) => el("li", m)));
}
function filtered() {
  const f = $("#filter").value,
    query = $("#search").value.trim().toLowerCase();
  return state.rows.filter(
    (r) =>
      (!f ||
        r.status === f ||
        (f === "pending" && r.pending.length) ||
        (f === "different" && r.different)) &&
      (r.key + " " + r.label + " " + (names[r.section] || "")).toLowerCase().includes(query),
  );
}
function tree() {
  const rows = filtered(),
    root = $("#tree");
  root.replaceChildren();
  const groups = Map.groupBy(rows, (r) => r.section);
  const scanning = $("#filter").value || $("#search").value.trim();
  if (!rows.length) root.append(el("p", "일치하는 항목이 없습니다.", "muted"));
  for (const [section, members] of groups) {
    const d = el("details"),
      total = state.rows.filter((r) => r.section === section);
    d.open = Boolean(scanning || state.sections.has(section));
    d.append(
      el(
        "summary",
        (names[section] || section) +
          " · " +
          total.filter((r) => r.status === "reviewed").length +
          "/" +
          total.length,
      ),
    );
    d.ontoggle = () => {
      if (!d.isConnected || scanning) return;
      if (d.open) state.sections.add(section);
      else state.sections.delete(section);
    };
    for (const r of members) {
      const key = r.key.split("/").slice(1).join(" / ");
      const b = button(
        (r.status === "reviewed" ? "✓ " : r.status === "disputed" ? "! " : "") +
          (r.label ? r.label + " · " : "") +
          key,
        () => navigate("items", r.key),
      );
      b.title = statuses[r.status];
      if (state.key === r.key) b.className = "active";
      d.append(b);
    }
    root.append(d);
  }
}
async function list() {
  const data = await api("items");
  state.rows = data.items;
  const done = state.rows.filter((r) => r.status === "reviewed").length;
  const meter = el("progress");
  meter.max = state.rows.length || 1;
  meter.value = done;
  $("#progress").replaceChildren(
    document.createTextNode("전체 승인 " + done + " / " + state.rows.length),
    meter,
  );
  validation(data.validation);
}
function mayLeave() {
  return !state.busy && (!state.dirty || window.confirm("저장하지 않은 입력을 닫을까요?"));
}
async function navigate(tab, key = state.key, force = false) {
  if (!force && !mayLeave()) return;
  const serial = ++state.serial;
  state.tab = tab;
  state.key = key;
  state.dirty = false;
  $("#notice").textContent = "";
  for (const b of document.querySelectorAll("[data-tab]")) {
    if (b.dataset.tab === tab) b.setAttribute("aria-current", "page");
    else b.removeAttribute("aria-current");
  }
  $("aside").hidden = tab !== "items";
  $("#layout").classList.toggle("wide", tab !== "items");
  $("#heading").replaceChildren();
  $("#content").replaceChildren(el("p", "불러오는 중…", "muted"));
  const url = new URL(location.href);
  if (key) url.searchParams.set("item", key);
  url.searchParams.set("tab", tab);
  history.replaceState(null, "", url);
  if (key) state.sections.add(key.split("/")[0]);
  tree();
  if (tab === "items") {
    if (!key) {
      $("#content").textContent = "검수할 항목이 없습니다.";
      return;
    }
    const d = await api("item", { key });
    if (serial !== state.serial) return;
    showItem(d);
  } else if (tab === "glossary" || tab === "rulings") {
    const rows = await api(tab);
    if (serial !== state.serial) return;
    $("#heading").append(el("h2", tab === "glossary" ? "용어집" : "판정"));
    const cards = el("div", null, "cards");
    $("#content").replaceChildren(cards);
    if (!rows.length) cards.append(el("p", "등록된 항목이 없습니다.", "muted"));
    for (const row of rows) cards.append(tab === "glossary" ? gloss(row) : ruling(row));
  } else {
    $("#heading").append(el("h2", "맵 검수"));
    const root = el("div", null, "stack");
    $("#content").replaceChildren(root);
    await mapTab(root, state.rows, { api, el, button, field, option, raster, act, run, panel });
  }
}
function move(step) {
  const rows = filtered(),
    i = rows.findIndex((r) => r.key === state.key);
  const next = rows[i + step];
  if (next) return navigate("items", next.key);
}
async function act(body, card) {
  if (state.busy) return;
  state.busy = true;
  try {
    const result = await api("action", {}, body);
    validation(result.validation);
    if (card) {
      const rows = await api(state.tab);
      const term = state.tab === "glossary";
      const row = rows.find((r) => (term ? r.entry.id : r.id) === body.id);
      card.replaceWith(term ? gloss(row) : ruling(row));
      state.dirty = Boolean($("[data-dirty]"));
    } else {
      state.dirty = false;
      await list();
      await navigate(state.tab, state.key, true);
    }
    $("#notice").textContent = "검수 기록을 저장했습니다.";
  } finally {
    state.busy = false;
  }
}
function diffBlock(rows) {
  const root = el("div");
  if (!rows.length) root.append(el("small", "차이 없음"));
  for (const row of rows) {
    const part = el("div", null, "diff");
    part.append(el("code", row.path));
    if ("before" in row) part.append(el("del", "− " + JSON.stringify(row.before)));
    if ("after" in row) part.append(el("ins", "+ " + JSON.stringify(row.after)));
    root.append(part);
  }
  return root;
}
function jsonView(label, value) {
  const details = el("details");
  details.append(el("summary", label), el("pre", pretty(value)));
  return details;
}
function showItem(d) {
  const top = el("div");
  top.append(
    el("p", d.key, "eyebrow"),
    el("h2", d.data.label || d.data.id || d.key.split("/").slice(-2).join(" / ")),
  );
  const pager = el("div", null, "actions");
  pager.append(
    el("span", statuses[d.review.status], "badge"),
    button("← 이전", () => move(-1)),
    button("다음 →", () => move(1)),
  );
  $("#heading").replaceChildren(top, pager);
  const grid = el("div", null, "grid"),
    source = panel("원본 이미지"),
    current = panel("현재 데이터"),
    proposals = panel("전사 제안");
  grid.append(source, current, proposals);
  for (const r of d.regions) source.append(picture(r));
  if (!d.regions.length) source.append(el("p", "연결된 이미지가 없습니다.", "muted"));
  source.append(
    el("p", "출처 · " + d.review.source),
    el("p", "확인 대기 · " + (d.review.pending.join(", ") || "없음")),
    el("p", "메모 · " + (d.review.note || "없음")),
  );
  if (d.preview.length) {
    const ul = el("ul");
    d.preview.forEach((line) => ul.append(el("li", line)));
    current.append(ul);
  } else {
    const scalar = Object.entries(d.data).filter(
      ([k, v]) => !["label", "id"].includes(k) && v !== null && typeof v !== "object",
    );
    current.append(
      el(
        "p",
        scalar.map(([k, v]) => k + " · " + v).join(" / ") ||
          d.data.label ||
          d.data.id ||
          "항목 정보",
      ),
    );
  }
  const editor = el("textarea", null, "code");
  editor.spellcheck = false;
  editor.value = pretty(d.data);
  const initial = editor.value;
  const note = el("textarea");
  note.rows = 2;
  note.value = d.review.note;
  function dirty() {
    state.dirty = editor.value !== initial || note.value !== d.review.note;
  }
  editor.oninput = note.oninput = dirty;
  function send(action, fields = {}) {
    if (action !== "edit" && editor.value !== initial)
      throw Error("JSON 수정을 먼저 저장하거나 되돌리세요");
    if (!["note", "dispute"].includes(action) && note.value !== d.review.note)
      throw Error("입력한 메모를 먼저 저장하세요");
    return act({ action, item: d.key, version: d.version, ...fields });
  }
  current.append(
    field("JSON 편집기", editor),
    button("수정 저장", () => send("edit", { data: JSON.parse(editor.value) })),
  );
  if (!Object.keys(d.proposals).length)
    proposals.append(el("p", "이 항목에 대한 제안이 없습니다.", "muted"));
  for (const [name, value] of Object.entries(d.proposals)) {
    const title = "제안 " + name.toUpperCase();
    proposals.append(el("h4", title), diffBlock(d.diffs[name]), jsonView("제안 JSON 보기", value));
    if (value !== null)
      proposals.append(
        button(title + " 채택", () =>
          send("adopt", { source: name, proposal_version: d.proposal_versions[name] }),
        ),
      );
    else proposals.append(el("small", "상위 항목에서 삭제 제안을 확인하세요."));
  }
  for (const pair of d.pairs)
    proposals.append(
      el("h4", pair.left.toUpperCase() + " ↔ " + pair.right.toUpperCase()),
      diffBlock(pair.diff),
    );
  const footer = el("section", null, "panel review-actions"),
    actions = el("div", null, "actions");
  const approve = button("승인", () => send("approve"), "primary");
  approve.id = "approve";
  approve.title = "Ctrl+Enter";
  actions.append(
    approve,
    button("메모 저장", () => send("note", { note: note.value })),
    button("이의 제기", () => {
      if (!note.value.trim()) {
        note.focus();
        throw Error("이의 사유를 입력하세요");
      }
      return send("dispute", { note: note.value });
    }),
    el("small", "Alt + ← / → 이동 · Ctrl + Enter 승인"),
  );
  footer.append(field("메모 또는 이의 사유", note), actions);
  $("#content").replaceChildren(grid, footer);
}
function gloss(row) {
  const d = row.entry,
    p = panel(d.id),
    meaning = el("textarea"),
    dsl = el("textarea", null, "code");
  p.append(el("span", row.approved ? "승인됨" : "승인 대기", "badge"));
  for (const r of d.examples || []) p.append(picture(r));
  meaning.value = d.meaning;
  dsl.value = pretty(d.dsl);
  dsl.style.minHeight = "5rem";
  meaning.oninput = dsl.oninput = () => {
    p.toggleAttribute("data-dirty", meaning.value !== d.meaning || dsl.value !== pretty(d.dsl));
    state.dirty = Boolean($("[data-dirty]"));
  };
  const base = { id: d.id, version: row.version };
  p.append(
    field("의미", meaning),
    field("DSL 매핑", dsl),
    button("수정 저장", () =>
      act(
        { ...base, action: "glossary_edit", meaning: meaning.value, dsl: JSON.parse(dsl.value) },
        p,
      ),
    ),
    button(
      "승인",
      () => {
        if (p.hasAttribute("data-dirty")) throw Error("용어집 수정을 먼저 저장하세요");
        return act({ ...base, action: "glossary_approve" }, p);
      },
      "primary",
    ),
  );
  return p;
}
function ruling(row) {
  const p = panel(row.question || row.id),
    select = el("select");
  p.append(
    el("small", row.id + " · " + (row.pages || "")),
    el("p", "임시 판정 · " + (row.provisional || "없음")),
  );
  option(select, "", "후보 선택");
  for (const cand of row.candidates) option(select, cand, cand);
  select.value = row.choice || "";
  select.onchange = () => {
    p.toggleAttribute("data-dirty", select.value !== (row.choice || ""));
    state.dirty = Boolean($("[data-dirty]"));
  };
  p.append(
    field("채택안", select),
    button("판정 저장", () =>
      act({ action: "ruling", id: row.id, version: row.version, choice: select.value }, p),
    ),
  );
  return p;
}
window.addEventListener("beforeunload", (e) => {
  if (state.dirty) {
    e.preventDefault();
    e.returnValue = "";
  }
});
$("#search").oninput = tree;
$("#filter").onchange = tree;
document
  .querySelectorAll("[data-tab]")
  .forEach((b) => (b.onclick = run(() => navigate(b.dataset.tab))));
document.addEventListener(
  "keydown",
  run(async (e) => {
    if (state.tab !== "items" || e.repeat || e.isComposing) return;
    if (e.ctrlKey && e.key === "Enter") {
      e.preventDefault();
      $("#approve")?.click();
    }
    if (e.altKey && ["ArrowLeft", "ArrowRight"].includes(e.key)) {
      e.preventDefault();
      await move(e.key === "ArrowLeft" ? -1 : 1);
    }
  }),
);
run(async () => {
  await list();
  const query = new URL(location.href).searchParams;
  const tab = ["items", "glossary", "map", "rulings"].includes(query.get("tab"))
    ? query.get("tab")
    : "items";
  await navigate(tab, state.key || state.rows[0]?.key, true);
})();
