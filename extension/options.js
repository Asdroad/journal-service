const input = document.getElementById("server");
chrome.storage.sync.get({ server: "http://127.0.0.1:5050" }).then(({ server }) => { input.value = server; });
document.getElementById("save").addEventListener("click", async () => {
  await chrome.storage.sync.set({ server: input.value.trim() || "http://127.0.0.1:5050" });
  document.getElementById("state").textContent = "Сохранено.";
});
