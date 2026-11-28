// Вставляется в страницу по нажатию на значок расширения: находит ISSN и ставит рядом значки.
(async () => {
  const { find, label } = globalThis.JournalIssn;
  const SKIP = new Set(["SCRIPT", "STYLE", "NOSCRIPT", "TEXTAREA", "INPUT", "SELECT", "CODE", "PRE"]);
  const MAX = 30;

  // Повторное нажатие не должно удваивать значки.
  document.querySelectorAll("journal-badge").forEach((el) => el.remove());

  const nodes = [];
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT, {
    acceptNode(node) {
      const parent = node.parentElement;
      if (!parent || SKIP.has(parent.tagName) || parent.isContentEditable) return NodeFilter.FILTER_REJECT;
      return find(node.nodeValue).length ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_SKIP;
    },
  });
  while (walker.nextNode()) nodes.push(walker.currentNode);

  const issns = [...new Set(nodes.flatMap((n) => find(n.nodeValue).map((f) => f.issn)))].slice(0, MAX);
  if (!issns.length) {
    alert("На странице не нашлось ISSN.");
    return;
  }

  let answer;
  try {
    answer = await chrome.runtime.sendMessage({ type: "badges", issns });
  } catch (error) {
    answer = { error: String(error) };
  }
  if (!answer || answer.error) {
    alert("Сервис проверки журналов не ответил. Запущен ли он (make run)? Адрес меняется в настройках расширения.");
    return;
  }

  // Shadow DOM, чтобы стили страницы не ломали значок, а значок — страницу.
  function badge(issn, info) {
    const host = document.createElement("journal-badge");
    const shadow = host.attachShadow({ mode: "open" });
    const good = info && info.vak && info.vak.length;
    shadow.innerHTML = `<style>
      a { all: initial; display: inline-block; margin: 0 0 0 .35em; padding: .05em .45em; border-radius: .6em;
          font: 500 12px/1.5 system-ui, sans-serif; cursor: pointer; white-space: nowrap; text-decoration: none;
          color: ${good ? "#0f5132" : "#5d6779"}; background: ${good ? "#d9f2e3" : "#eceff4"}; border: 1px solid ${good ? "#9fd6b5" : "#d0d6df"}; }
      a:hover { text-decoration: underline; }</style><a target="_blank" rel="noopener"></a>`;
    const link = shadow.querySelector("a");
    link.textContent = label(info);
    link.title = (info && info.title ? info.title + " — " : "") + "открыть паспорт журнала";
    link.href = `${answer.server}/?q=${encodeURIComponent(issn)}`;
    return host;
  }

  const wanted = new Set(issns);
  for (const node of nodes) {
    const hits = find(node.nodeValue).filter((f) => wanted.has(f.issn));
    for (const hit of hits.reverse()) {
      // Разрез справа налево, чтобы позиции левых совпадений не сдвигались.
      const after = node.splitText(hit.end);
      node.parentNode.insertBefore(badge(hit.issn, answer.data[hit.issn]), after);
    }
  }
})();
