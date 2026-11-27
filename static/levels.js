// Уровни подгружаются по кнопке и порциями: журналов до сотен, а сайт РЦНИ — чужой.
const button = document.getElementById("levels");
const status = document.getElementById("levels-status");
const body = document.querySelector("#journals tbody");
const rows = [...body.rows];
const CHUNK = 10;
// На странице подбора уровень только поправляет порядок по теме, в перечне — задаёт его.
const weights = body.parentElement.dataset.weights ? JSON.parse(body.parentElement.dataset.weights) : null;

function show(row, text, rank) {
  row.querySelector(".level").textContent = text;
  row.dataset.rank = rank;
}

function order(row) {
  if (!weights) return Number(row.dataset.rank);
  const rank = row.dataset.rank;
  const weight = weights[rank] ?? (rank === "7" || rank === "8" ? weights.none : 1);
  return -Number(row.dataset.score) * weight;
}

function describe(info) {
  if (info === null) return ["нет в БС", 8];
  if (info.excluded) return ["исключён", 7];
  return info.level ? [`${info.level} (${info.year})`, info.level] : ["без уровня", 6];
}

button.addEventListener("click", async () => {
  button.disabled = true;
  document.querySelectorAll("#journals .level").forEach((cell) => cell.classList.remove("hidden"));
  let failed = 0;
  rows.filter((row) => !row.dataset.issn).forEach((row) => show(row, "нет ISSN", 10));
  // Повторное нажатие спрашивает только тех, кто не ответил.
  const pending = rows.filter((row) => row.dataset.issn && (!row.dataset.rank || row.dataset.rank === "9"));
  for (let i = 0; i < pending.length; i += CHUNK) {
    const chunk = pending.slice(i, i + CHUNK);
    status.textContent = `Спрашиваю Белый список: ${i} из ${pending.length}`;
    let levels = {};
    try {
      const response = await fetch("/api/levels?issn=" + chunk.map((row) => row.dataset.issn).join(","));
      if (response.ok) levels = await response.json();
    } catch {
      // Сеть пропала: строки останутся без ответа и попадут в счётчик ниже.
    }
    let answered = 0;
    for (const row of chunk) {
      if (row.dataset.issn in levels) {
        show(row, ...describe(levels[row.dataset.issn]));
        answered += 1;
      } else {
        show(row, "нет ответа", 9);
        failed += 1;
      }
    }
    if (answered === 0) {
      // Сайт лежит: дальше спрашивать — только ждать впустую.
      pending.slice(i + CHUNK).forEach((row) => { show(row, "нет ответа", 9); failed += 1; });
      break;
    }
  }
  rows.sort((a, b) => order(a) - order(b));
  body.append(...rows);
  status.textContent = failed
    ? `Белый список не ответил по ${failed} журналам, их можно запросить ещё раз.`
    : weights
      ? "Порядок учитывает уровень: 1 — высший."
      : "Журналы отсортированы по уровню: 1 — высший.";
  button.disabled = failed === 0;
  button.textContent = failed ? "Запросить оставшиеся" : "Уровни показаны";
});
