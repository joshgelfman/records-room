// Download: ask for a five-minute link, then follow it. Citations: scroll the viewer to the page.
document.addEventListener("click", async (e) => {
  const dl = e.target.closest("button.dl");
  if (dl) {
    dl.disabled = true;
    const csrf = document.querySelector('meta[name="csrf"]').content;
    const r = await fetch(`/records/${dl.dataset.record}/download`, {method: "POST", headers: {"X-CSRF": csrf}});
    if (r.ok) { window.location = (await r.json()).url; }
    dl.disabled = false;
    return;
  }
  const cite = e.target.closest("a.cite");
  if (cite) {
    const fig = document.getElementById("p-" + cite.dataset.page);
    if (fig) {
      e.preventDefault();
      fig.scrollIntoView({behavior: "smooth", block: "start"});
      fig.classList.add("flash");
      setTimeout(() => fig.classList.remove("flash"), 1400);
    }
  }
});
