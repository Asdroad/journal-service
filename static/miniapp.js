// Mini App: те же данные, что сайт и бот, через JSON API. Всё, что пришло с сервера, вставляется
// через textContent — названия журналов не должны становиться разметкой.
const tg = window.Telegram?.WebApp;
if (tg?.initData) {
  document.documentElement.classList.add("tg");
  tg.ready();
  tg.expand();
}

const VAK = {
  yes: ["good", "Засчитается: журнал был в перечне ВАК"],
  part: ["warn", "Зависит от даты: журнал был в перечне часть периода"],
  other: ["bad", "Был в перечне, но не по этой специальности"],
  no: ["bad", "Не засчитается: журнала тогда не было в перечне"],
  not_listed: ["bad", "Журнала нет в перечне ВАК"],
  unknown: ["warn", "Нельзя сказать по данным перечня"],
};
const WL = {
  in: "был в Белом списке", part: "в Белом списке часть периода", not_yet: "ещё не был в Белом списке",
  excluded: "уже исключён из Белого списка", not_in: "нет в Белом списке", unknown: "сайт РЦНИ не ответил",
};

function el(tag, cls, text) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text != null) node.textContent = text;
  return node;
}
const card = (...children) => {
  const box = el("div", "rounded-lg border border-border bg-card p-4");
  box.append(...children);
  return box;
};
const note = (text, tone = "muted-foreground") => el("p", `text-sm text-${tone}`, text);
const passportLink = (issn, text = "Паспорт журнала") => {
  const a = el("a", "mt-3 inline-block text-sm font-medium text-primary underline-offset-4 hover:underline", text);
  a.href = `/?q=${encodeURIComponent(issn)}`;
  return a;
};

function buzz(kind) {
  tg?.HapticFeedback?.notificationOccurred(kind);
}

async function api(url, options) {
  const response = await fetch(url, options);
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || `сервис ответил ${response.status}`);
  return data;
}

// --- вкладки ---
const tabs = [...document.querySelectorAll(".tab")];
function show(name) {
  for (const tab of tabs) tab.setAttribute("aria-selected", String(tab.dataset.tab === name));
  for (const panel of document.querySelectorAll(".panel")) panel.classList.toggle("hidden", panel.id !== `tab-${name}`);
  try { sessionStorage.setItem("tab", name); } catch {}
}
tabs.forEach((tab) => tab.addEventListener("click", () => show(tab.dataset.tab)));
try { const saved = sessionStorage.getItem("tab"); if (saved) show(saved); } catch {}

// --- что рисует каждая вкладка ---
const render = {
  async journal(form) {
    const q = form.q.value.trim();
    const data = await api(`/api/journal?q=${encodeURIComponent(q)}`).catch((e) => ({ error: e.message }));
    if (data.error && !data.vak_specialties) return [card(note(data.error, "warn"))];
    if (data.found === false) {
      const box = card(note(data.candidates.length ? "Точного совпадения нет. Возможно, это:" : "В Белом списке не найден."));
      for (const c of data.candidates.slice(0, 8)) {
        const row = el("button", "mt-2 block w-full rounded-md border border-border px-3 py-2 text-left text-sm", `${c.title} · ${c.issn.join(", ")}`);
        row.type = "button";
        row.addEventListener("click", () => { form.q.value = c.issn[0] || c.title; form.requestSubmit(); });
        box.append(row);
      }
      return [box];
    }
    const box = card();
    if (data.found) {
      box.append(el("p", `font-medium text-${data.in_white_list ? "good" : "bad"}`,
        data.in_white_list ? "Входит в Белый список" : (data.excluded ? `Исключён из Белого списка ${data.excluded}` : "Не входит в Белый список")));
      box.append(el("h2", "mt-2 text-lg font-semibold", data.title), note(`ISSN ${data.issn.join(", ")}`));
      const facts = el("dl", "mt-3 grid grid-cols-2 gap-2 text-sm");
      const best = data.quartiles.length ? data.quartiles.map((x) => x.value).sort()[0] : "—";
      for (const [label, value] of [["Уровень", data.level ? `${data.level} (${data.level_year})` : "—"], ["Квартиль", best]]) {
        const cell = el("div", "rounded-md bg-muted p-3");
        cell.append(el("dt", "text-muted-foreground", label), el("dd", "mt-0.5 text-xl font-semibold", value));
        facts.append(cell);
      }
      box.append(facts);
      if (data.saved_on) box.append(note(`Сайт РЦНИ не ответил, данные на ${data.saved_on}.`, "warn"));
    } else {
      box.append(note("Сайт Белого списка не отвечает; ниже — перечень ВАК, он хранится на сервере.", "warn"));
    }
    const codes = data.vak_specialties || [];
    box.append(el("p", "mt-3 text-sm", codes.length ? `ВАК: ${codes.join(", ")}` : "В перечне ВАК не найден."));
    if (data.issn?.length || /\d{4}-?\d{3}[\dX]/i.test(q)) box.append(passportLink(data.issn?.[0] || q));
    buzz(data.in_white_list || codes.length ? "success" : "warning");
    return [box];
  },

  async vak(form) {
    const code = form.code.value.trim();
    const data = await api(`/api/rating?code=${encodeURIComponent(code)}`);
    if (!data.journals.length) return [card(note(`По коду ${code} журналов нет.`, "warn"))];
    const known = data.journals.filter((j) => j.complete).length;
    const list = el("ol", "divide-y divide-border overflow-hidden rounded-lg border border-border bg-card text-sm");
    for (const j of data.journals.slice(0, 50)) {
      const li = el("li", "grid grid-cols-[1.75rem_1fr_auto] gap-x-2 px-3 py-2.5");
      const body = el("div", "min-w-0");
      const title = el("a", "font-medium underline-offset-4 hover:underline", j.title);
      title.href = j.issn.length ? `/?q=${encodeURIComponent(j.issn[0])}` : "#";
      body.append(title, el("p", "text-muted-foreground", j.parts.map((p) => p.text).join(" · ")));
      li.append(el("span", "font-semibold text-muted-foreground tabular-nums", String(j.place)), body,
        el("b", "tabular-nums", (j.complete ? "" : "*") + String(Math.round(j.score * 10) / 10)));
      list.append(li);
    }
    buzz("success");
    return [note(`Журналов: ${data.journals.length}, полные данные у ${known}. Показаны первые 50; * — данных не хватает.`), el("div", "mt-2"), list];
  },

  async eligible(form) {
    const params = new URLSearchParams({ q: form.q.value.trim(), when: form.when.value.trim(), code: form.code.value.trim() });
    const data = await api(`/api/eligible?${params}`);
    const [tone, text] = VAK[data.vak.status];
    const box = card(el("p", `font-semibold text-${tone}`, text));
    box.append(note(`${data.journal || form.q.value} · ${data.period}${data.codes.length ? " · " + data.codes.join(" + ") : ""}`));
    if (data.vak.note) box.append(el("p", "mt-2 text-sm", data.vak.note));
    // У журнала бывает по две записи на код (разные отрасли науки) с одними датами.
    const fmt = (d) => d.split("-").reverse().join(".");
    const spans = new Set(data.vak.periods.map((p) => `${p.code}: с ${p.start ? fmt(p.start) : "?"}${p.end ? " по " + fmt(p.end) : ""}`));
    for (const line of spans) box.append(note(line));
    const wl = data.white_list;
    box.append(el("p", "mt-3 text-sm", `Белый список: ${WL[wl.status]}${wl.level ? `, уровень ${wl.level} (${wl.level_year})` : ""}`));
    box.append(note(`По перечню на ${data.as_of.split("-").reverse().join(".")}. Окончательно решает диссертационный совет.`));
    buzz(data.vak.status === "yes" ? "success" : data.vak.status === "part" ? "warning" : "error");
    return [box];
  },

  async match(form) {
    const data = await api("/api/match", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text: form.text.value, code: form.code.value.trim() }),
    });
    if (!data.journals.length) return [card(note("Близких журналов не нашлось.", "warn"))];
    const head = card(el("p", "text-sm font-medium", "Похоже на специальности"),
      el("p", "mt-1 text-sm", data.specialties.map((s) => `${s.code} ${s.name}`).join("; ")));
    const list = el("ul", "mt-3 divide-y divide-border overflow-hidden rounded-lg border border-border bg-card text-sm");
    for (const j of data.journals.slice(0, 20)) {
      const li = el("li", "px-3 py-2.5");
      const title = el("a", "font-medium underline-offset-4 hover:underline", j.title);
      title.href = j.issn.length ? `/?q=${encodeURIComponent(j.issn[0])}` : "#";
      li.append(title, note(`Коды: ${j.codes.join(", ")}${j.reasons.length ? " · по словам: " + j.reasons.join(", ") : ""}`));
      list.append(li);
    }
    buzz("success");
    return [head, list];
  },
};

for (const form of document.querySelectorAll("form[data-form]")) {
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const out = form.parentElement.querySelector(".out");
    const button = form.querySelector("button:not([type=button])");
    button.disabled = true;
    out.replaceChildren(note("Проверяю…"));
    try {
      out.replaceChildren(...(await render[form.dataset.form](form)));
    } catch (error) {
      out.replaceChildren(card(note(error.message, "warn")));
      buzz("error");
    } finally {
      button.disabled = false;
    }
  });
}
