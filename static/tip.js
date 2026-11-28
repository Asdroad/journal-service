// Подсказка по наведению и фокусу для меток графиков с data-tip: title у SVG появляется
// с задержкой и не работает с клавиатуры.
(() => {
  const tip = document.createElement("div");
  tip.className = "chart-tip";
  tip.setAttribute("role", "tooltip");
  tip.hidden = true;
  document.body.append(tip);

  function place(target, x, y) {
    tip.textContent = target.dataset.tip;
    tip.hidden = false;
    const box = tip.getBoundingClientRect();
    const left = Math.min(Math.max(8, x - box.width / 2), innerWidth - box.width - 8);
    const top = y - box.height - 12 < 8 ? y + 16 : y - box.height - 12;
    tip.style.left = `${left + scrollX}px`;
    tip.style.top = `${top + scrollY}px`;
  }
  const hide = () => { tip.hidden = true; };
  const find = (e) => e.target.closest?.("[data-tip]");

  document.addEventListener("pointerover", (e) => { const t = find(e); if (t) place(t, e.clientX, e.clientY); });
  document.addEventListener("pointermove", (e) => { const t = find(e); if (t) place(t, e.clientX, e.clientY); });
  document.addEventListener("pointerout", (e) => { if (find(e)) hide(); });
  document.addEventListener("focusin", (e) => {
    const t = find(e);
    if (!t) return hide();
    const r = t.getBoundingClientRect();
    place(t, r.left + r.width / 2, r.top);
  });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") hide(); });
})();
