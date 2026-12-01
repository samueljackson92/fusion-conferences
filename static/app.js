// Past/future state is computed in the browser, so the page stays correct
// between rebuilds.
(function () {
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  const parse = (iso) => (iso ? new Date(iso + "T00:00:00") : null);

  let filter = "all";
  const showPast = document.getElementById("show-past");
  const rows = Array.from(document.querySelectorAll("#editions tbody tr"));

  rows.forEach((tr) => {
    const end = parse(tr.dataset.end);
    tr.classList.toggle("past", end !== null && end < today);
    const dl = parse(tr.dataset.deadline);
    if (dl && dl >= today) tr.querySelector(".deadline-cell").classList.add("open");
  });

  function apply() {
    rows.forEach((tr) => {
      const okSeries = filter === "all" || tr.dataset.series === filter;
      const okTime = showPast.checked || !tr.classList.contains("past");
      tr.hidden = !(okSeries && okTime);
    });
  }

  document.querySelectorAll(".chip").forEach((btn) => {
    btn.addEventListener("click", () => {
      filter = btn.dataset.filter;
      document.querySelectorAll(".chip").forEach((b) => {
        const on = b === btn;
        b.classList.toggle("active", on);
        b.setAttribute("aria-pressed", on ? "true" : "false");
      });
      apply();
    });
  });
  showPast.addEventListener("change", apply);
  apply();
})();
