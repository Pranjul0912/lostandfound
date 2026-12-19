document.addEventListener("DOMContentLoaded", () => {
  // Collapsible Sidebar Toggle (Desktop & Mobile)
  const sidebar = document.getElementById("portalSidebar");
  const toggleBtn = document.getElementById("sidebarToggleBtn");
  const closeBtn = document.getElementById("sidebarCloseBtn");
  const backdrop = document.getElementById("portalSidebarBackdrop");

  const closeMobileSidebar = () => {
    if (sidebar) sidebar.classList.remove("mobile-open");
    if (backdrop) backdrop.classList.remove("show");
  };

  if (sidebar && toggleBtn) {
    toggleBtn.addEventListener("click", () => {
      if (window.innerWidth < 992) {
        const opening = !sidebar.classList.contains("mobile-open");
        sidebar.classList.toggle("mobile-open", opening);
        if (backdrop) backdrop.classList.toggle("show", opening);
      } else {
        sidebar.classList.toggle("collapsed");
      }
    });
  }
  if (closeBtn) {
    closeBtn.addEventListener("click", closeMobileSidebar);
  }
  if (backdrop) {
    backdrop.addEventListener("click", closeMobileSidebar);
  }

  // Auto-dismiss transient toast alerts after 6 seconds
  document.querySelectorAll(".alert.auto-dismiss").forEach((el) => {
    setTimeout(() => {
      try {
        const bsAlert = bootstrap.Alert.getOrCreateInstance(el);
        bsAlert.close();
      } catch (e) {
        el.remove();
      }
    }, 6000);
  });

  // Campus directory location auto-fill on report forms
  const locDataEl = document.getElementById("campusLocationsData");
  const locSelect = document.querySelector('select[name="location"]');
  if (locDataEl && locSelect) {
    try {
      const locMap = JSON.parse(locDataEl.textContent || "{}");
      const buildingInput = document.querySelector('input[name="building"]');
      const floorInput = document.querySelector('input[name="floor"]');
      const spotInput = document.querySelector('input[name="specific_location"]');
      locSelect.addEventListener("change", () => {
        const meta = locMap[locSelect.value];
        if (!meta) return;
        if (buildingInput) buildingInput.value = meta.building || "";
        if (floorInput) floorInput.value = meta.floor || "";
        if (spotInput && !spotInput.value.trim()) {
          spotInput.value = meta.room || "";
        }
      });
    } catch (e) {
      // ignore invalid JSON
    }
  }

  // Live client-side photo preview for report upload inputs
  document.querySelectorAll('input[type="file"][data-preview-target]').forEach((input) => {
    const previewContainer = document.getElementById(input.dataset.previewTarget);
    if (!previewContainer) return;
    input.addEventListener("change", () => {
      const file = input.files && input.files[0];
      if (!file || !file.type.startsWith("image/")) {
        previewContainer.innerHTML = "";
        previewContainer.classList.add("d-none");
        return;
      }
      const reader = new FileReader();
      reader.onload = (ev) => {
        const img = document.createElement("img");
        img.src = ev.target.result;
        img.alt = "Selected item preview";
        previewContainer.innerHTML = "";
        previewContainer.appendChild(img);
        previewContainer.classList.remove("d-none");
      };
      reader.readAsDataURL(file);
    });
  });

  // Form submit loading indicator (non-blocking visual feedback + duplicate-submit guard)
  const restoreLoadingForm = (form) => {
    delete form.dataset.submitting;
    form.querySelectorAll('button[type="submit"]').forEach((btn) => {
      if (btn.dataset.originalText) {
        btn.innerHTML = btn.dataset.originalText;
      }
      btn.classList.remove("disabled");
      btn.removeAttribute("aria-disabled");
      btn.disabled = false;
    });
  };

  document.querySelectorAll("form[data-loading-btn]").forEach((form) => {
    form.addEventListener("submit", (event) => {
      if (event.defaultPrevented) {
        return;
      }
      if (form.dataset.submitting === "true") {
        event.preventDefault();
        return;
      }
      form.dataset.submitting = "true";
      const btn = form.querySelector('button[type="submit"]');
      if (btn && !btn.disabled) {
        if (!btn.dataset.originalText) {
          btn.dataset.originalText = btn.innerHTML;
        }
        btn.innerHTML = '<span class="spinner-border spinner-border-sm me-2" role="status" aria-hidden="true"></span>Processing...';
        btn.classList.add("disabled");
        btn.setAttribute("aria-disabled", "true");
      }
    });
  });

  window.addEventListener("pageshow", () => {
    document.querySelectorAll("form[data-loading-btn]").forEach(restoreLoadingForm);
  });
});
