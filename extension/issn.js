// Поиск ISSN в тексте. Отдельный файл, чтобы его можно было проверить в Node без браузера.
(function (root) {
  // Дефис бывает любым, а X — и кириллической Х: так ISSN выглядят после копирования из PDF.
  const PATTERN = /(^|[^\d])(\d{4})[-‐‑–—]?(\d{3}[\dXxХх])(?![\d])/g;

  // Контрольная цифра ISSN (веса 8…2, mod 11) отсекает номера телефонов, годы «2019-2023» и страницы.
  function isValid(digits) {
    let sum = 0;
    for (let i = 0; i < 7; i += 1) sum += Number(digits[i]) * (8 - i);
    const rest = (11 - (sum % 11)) % 11;
    return digits[7] === (rest === 10 ? "X" : String(rest));
  }

  function normalize(a, b) {
    const digits = (a + b).toUpperCase().replace("Х", "X");
    return isValid(digits) ? `${digits.slice(0, 4)}-${digits.slice(4)}` : null;
  }

  // Все ISSN строки с позициями: [{issn, start, end}], где start/end — границы самого номера.
  function find(text) {
    const found = [];
    for (const m of text.matchAll(PATTERN)) {
      const issn = normalize(m[2], m[3]);
      if (!issn) continue;
      const start = m.index + m[1].length;
      found.push({ issn, start, end: start + m[0].length - m[1].length });
    }
    return found;
  }

  // Короткий текст значка: что важно увидеть, не открывая сервис.
  function label(info) {
    if (!info) return "нет данных";
    const parts = [];
    if (info.vak && info.vak.length) {
      const codes = info.vak.slice(0, 3).join(", ") + (info.vak.length > 3 ? ` +${info.vak.length - 3}` : "");
      parts.push(`ВАК: ${codes}`);
    } else {
      parts.push("нет в ВАК");
    }
    if (info.white_list === "in") parts.push(info.level ? `БС: ур. ${info.level}` : "БС: без уровня");
    else if (info.white_list === "excluded") parts.push("БС: исключён");
    else if (info.white_list === "not_in") parts.push("нет в БС");
    else parts.push("БС: нет ответа");
    return parts.join(" · ");
  }

  const api = { find, label, isValid };
  if (typeof module !== "undefined") module.exports = api;
  else root.JournalIssn = api;
})(typeof globalThis !== "undefined" ? globalThis : this);
