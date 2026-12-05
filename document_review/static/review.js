"use strict";

const intake = document.querySelector("[data-import]");
intake?.addEventListener("formdata", ({formData}) => {
  for (const name of ["page_1", "page_2", "page_3"]) {
    if (!formData.get(name)?.name) formData.delete(name);
  }
});

const regionData = document.getElementById("regions-data");
if (regionData) {
  const regions = JSON.parse(regionData.textContent);
  const selector = document.getElementById("region-selector");
  const figures = [...document.querySelectorAll(".page-figure")];
  const summary = document.getElementById("region-summary");
  for (const figure of figures) {
    const raster = figure.querySelector(".raster");
    const image = raster.querySelector("img");
    const ratio = Number(image.getAttribute("width")) / Number(image.getAttribute("height"));
    raster.style.setProperty("--raster-width", `${75 * ratio}vh`);
  }

  function display(region, focus = false, number = regions[0]?.page_number ?? Number(figures[0]?.dataset.page)) {
    for (const figure of figures) {
      const current = Number(figure.dataset.page) === (region?.page_number ?? number);
      figure.hidden = !current;
      const highlight = figure.querySelector(".highlight");
      highlight.hidden = !current || !region;
      if (current && region) {
        const [left, top, right, bottom] = region.bbox;
        const bounds = {
          left: left / region.width, top: top / region.height,
          width: (right - left) / region.width, height: (bottom - top) / region.height,
        };
        for (const [attribute, fraction] of Object.entries(bounds)) {
          highlight.style[attribute] = `${fraction * 100}%`;
        }
      }
    }
    if (!selector) return;
    selector.value = region?.key ?? JSON.stringify([number, null]);
    if (region) {
      const use = region.eligible ? "Eligible for visual confirmation." : "Reference only.";
      const authorization = region.extraction_authorized ? "Router extraction authorized." : "Router extraction authorization absent.";
      const decision = region.decision_reason ? ` ${region.decision_reason}` : "";
      summary.textContent = `${region.class} · ${region.status} · ${region.route}. ${use} ${authorization}${decision}`;
    } else {
      summary.textContent = "Entire supplied page.";
    }
    if (focus) document.getElementById("evidence").focus();
  }

  function showPair(encoded, focus = false) {
    if (!encoded) return;
    const [page, id] = JSON.parse(encoded);
    const region = regions.find(item => item.page_number === page && item.id === id);
    if (region || id === null) display(region, focus, page);
  }

  selector?.addEventListener("change", () => showPair(selector.value));
  document.querySelectorAll("[data-show-pair]").forEach(button => {
    button.addEventListener("click", () => showPair(button.dataset.showPair, true));
  });
  document.querySelectorAll("[data-confirm-form]").forEach(form => {
    const evidence = form.elements.evidence;
    evidence.addEventListener("change", () => showPair(evidence.value));
    form.querySelector("[data-show-selection]").addEventListener("click", () => {
      if (evidence.value) showPair(evidence.value, true);
      else evidence.focus();
    });
  });
  const firstEvidence = document.querySelector("[data-confirm-form] select[name=evidence]");
  const firstConfirmed = document.querySelector("[data-show-pair]");
  showPair(firstEvidence?.value || firstConfirmed?.dataset.showPair);
}
