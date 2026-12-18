document.getElementById("logout").onclick = async () => {
  if (typeof priceDrafts !== "undefined" && (priceDrafts.size || dirty)) {
    if (!confirm("Несохранённые изменения будут потеряны. Выйти?")) return;
    priceDrafts.clear();
    dirty = false;
  }
  const r = await fetch("/auth/logout", {
    method: "POST",
    headers: { "X-Forma": "local" },
  });
  if (r.ok) location.replace("/login");
};
window.addEventListener("pageshow", (e) => {
  if (e.persisted) location.reload();
});
