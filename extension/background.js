// Значок расширения запускает сканирование, а запросы к локальному сервису идут отсюда:
// у фоновой страницы есть разрешение на localhost, а у скрипта внутри чужой страницы — нет.
const DEFAULT_SERVER = "http://127.0.0.1:5050";

async function server() {
  const { server } = await chrome.storage.sync.get({ server: DEFAULT_SERVER });
  return server.replace(/\/+$/, "");
}

chrome.action.onClicked.addListener(async (tab) => {
  await chrome.scripting.executeScript({ target: { tabId: tab.id }, files: ["issn.js", "scan.js"] });
});

chrome.runtime.onMessage.addListener((message, _sender, reply) => {
  if (message?.type !== "badges") return false;
  (async () => {
    const base = await server();
    try {
      const response = await fetch(`${base}/api/badges?issn=${message.issns.map(encodeURIComponent).join(",")}`);
      if (!response.ok) throw new Error(`сервис ответил ${response.status}`);
      reply({ server: base, data: await response.json() });
    } catch (error) {
      reply({ error: String(error) });
    }
  })();
  return true; // ответ придёт позже
});
