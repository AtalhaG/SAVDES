/**
 * dashboard.js — SAVDES Geliştirici Paneli Ön Yüz Kontrolcüsü
 * Modüler sekme yönetimi, canlı sağlık takibi, servis başlat/durdur ve log izleyicisi.
 */

const VIEW_META = {
  overview: {
    title: "Genel Bakış",
    subtitle: "SAVDES servis sağlığı, canlı filo özeti ve modül yönetimi",
  },
  fleet: {
    title: "Filo & Depolar",
    subtitle: "vehicles.db üzerinden salt-okunur araç ve depo envanter görünümü",
  },
  logs: {
    title: "Canlı Loglar",
    subtitle: "Geliştirici paneli tarafından başlatılan servislerin çıktı akışı",
  },
  modules: {
    title: "Modül Mimarisi",
    subtitle: "SAVDES proje bileşenleri ve genişleme haritası",
  },
};

const state = {
  activeView: "overview",
  fleetFilter: "all",
  overviewData: null,
  selectedLogService: null,
  autoRefresh: true,
  refreshMs: 15000,
  refreshTimer: null,
};

// ── Yardımcılar ─────────────────────────────────────────────────────────────

function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function showToast(msg, type = "ok") {
  const wrap = document.getElementById("toast-container");
  const el = document.createElement("div");
  el.className = `toast ${type}`;
  el.textContent = msg;
  wrap.appendChild(el);
  setTimeout(() => el.remove(), 3500);
}

// ── Sekme Geçişi ────────────────────────────────────────────────────────────

function switchView(viewId) {
  state.activeView = viewId;
  document.querySelectorAll(".nav-item").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.view === viewId);
  });
  document.querySelectorAll(".view").forEach((sec) => {
    sec.classList.toggle("active", sec.id === `view-${viewId}`);
  });
  const meta = VIEW_META[viewId];
  if (meta) {
    document.getElementById("page-title").textContent = meta.title;
    document.getElementById("page-subtitle").textContent = meta.subtitle;
  }
  if (viewId === "logs") {
    fetchLogs();
  }
}

// ── Render: Genel Bakış ─────────────────────────────────────────────────────

function renderKPIs(data) {
  const { online_count, total_services, telemetry } = data;
  const kpis = telemetry.kpis;

  document.getElementById("kpi-services").textContent = `${online_count} / ${total_services}`;
  document.getElementById("kpi-services-sub").textContent =
    online_count > 0 ? "Canlı port ve süreç takibi aktif" : "Şu an çalışan servis görünmüyor";

  document.getElementById("kpi-vehicles").textContent = telemetry.available ? kpis.total_vehicles : "—";
  document.getElementById("kpi-depots-sub").textContent = telemetry.available
    ? `${kpis.depot_count} ikmal deposu kayıtlı`
    : telemetry.error || "DB erişilemiyor";

  document.getElementById("kpi-critical").textContent = telemetry.available ? kpis.critical_count : "—";

  document.getElementById("kpi-fuel").textContent = telemetry.available
    ? `${kpis.total_fuel_l.toLocaleString("tr-TR")} L`
    : "—";
  document.getElementById("kpi-ammo-sub").textContent = telemetry.available
    ? `Ortalama mühimmat: %${kpis.avg_ammo_pct}`
    : "—";

  const pill = document.getElementById("global-pill");
  const pillDot = pill.querySelector(".dot");
  const pillText = document.getElementById("global-pill-text");
  pillDot.className = `dot ${online_count > 0 ? "online" : "offline"}`;
  pillText.textContent = `${online_count}/${total_services} Servis Aktif`;
  document.getElementById("last-sync").textContent = data.timestamp;
}

function renderPipelineStrip(services) {
  const map = Object.fromEntries(services.map((s) => [s.id, s]));
  const nodes = [
    { label: "Simülatör", ok: map["kafka-producer"]?.status === "online" },
    { label: "Kafka :9092", ok: map["kafka-broker"]?.status === "online" },
    { label: "Consumer", ok: map["kafka-consumer"]?.status === "online" },
    { label: "Ollama :11434", ok: map["ollama"]?.status === "online" },
    { label: "Speech-to-SQL :5050", ok: map["speech-to-sql"]?.status === "online" },
    { label: "Odoo :8069", ok: map["odoo"]?.status === "online" },
  ];

  const html = nodes
    .map(
      (n, idx) => `
      <div class="pipe-node">
        <span class="dot ${n.ok ? "online" : "offline"}"></span>
        <span>${escapeHtml(n.label)}</span>
      </div>
      ${idx < nodes.length - 1 ? '<span class="pipe-arrow">→</span>' : ""}
    `
    )
    .join("");
  document.getElementById("pipeline-strip").innerHTML = html;
}

function renderServices(services) {
  const grid = document.getElementById("services-grid");
  grid.innerHTML = services
    .map((svc) => {
      const isOnline = svc.status === "online";
      const badge = isOnline
        ? `<span class="badge badge-ok"><span class="dot online"></span>Çalışıyor</span>`
        : `<span class="badge badge-off"><span class="dot offline"></span>Kapalı</span>`;

      const portInfo = svc.port ? `Port: ${svc.port}` : "Yerel Süreç";
      const latInfo = isOnline && svc.latency_ms ? `• ${svc.latency_ms} ms` : "";
      const pidInfo = svc.pid ? `• PID ${svc.pid}` : "";

      let actions = "";
      if (svc.manageable) {
        if (svc.managed_running) {
          actions += `<button class="btn btn-danger" onclick="controlService('${svc.id}', 'stop')">Durdur</button>`;
        } else if (!isOnline) {
          actions += `<button class="btn btn-primary" onclick="controlService('${svc.id}', 'start')">Başlat</button>`;
        } else {
          actions += `<button class="btn btn-secondary" disabled title="Harici terminalde çalışıyor">Harici Aktif</button>`;
        }
        actions += `<button class="btn btn-ghost" onclick="openServiceLogs('${svc.id}')">Loglar</button>`;
      }

      if (svc.open_url) {
        actions += `<a class="btn btn-secondary" href="${svc.open_url}" target="_blank" rel="noopener">Aç ↗</a>`;
      }

      if (!actions) {
        actions = `<span class="muted">Harici / Docker üzerinden yönetilir</span>`;
      }

      return `
        <div class="service-card">
          <div class="service-top">
            <div>
              <div class="service-cat">${escapeHtml(svc.category)}</div>
              <div class="service-name">${escapeHtml(svc.name)}</div>
            </div>
            ${badge}
          </div>
          <div class="service-desc">${escapeHtml(svc.description)}</div>
          <div class="service-meta">${portInfo} ${latInfo} ${pidInfo}</div>
          <div class="service-actions">${actions}</div>
        </div>
      `;
    })
    .join("");
}

// ── Render: Filo & Depolar ──────────────────────────────────────────────────

function renderFleet(telemetry) {
  const tbody = document.getElementById("vehicles-tbody");
  const depotsGrid = document.getElementById("depots-grid");

  if (!telemetry.available) {
    tbody.innerHTML = `<tr><td colspan="7" class="muted">${escapeHtml(telemetry.error)}</td></tr>`;
    depotsGrid.innerHTML = "";
    return;
  }

  let list = telemetry.vehicles;
  if (state.fleetFilter === "critical") {
    list = list.filter((v) => v.is_critical === 1);
  } else if (state.fleetFilter !== "all") {
    list = list.filter((v) => v.type === state.fleetFilter);
  }

  if (!list.length) {
    tbody.innerHTML = `<tr><td colspan="7" class="muted">Bu filtreye uygun araç bulunamadı.</td></tr>`;
  } else {
    tbody.innerHTML = list
      .map((v) => {
        const fuelPct = Math.min(100, Math.round((v.fuel_l / 500) * 100));
        const fuelCls = v.hours_left < 2 ? "danger" : v.hours_left < 4 ? "warn" : "ok";
        const ammoCls = v.ammo_pct < 20 ? "danger" : v.ammo_pct < 50 ? "warn" : "ok";
        const statusBadge =
          v.is_critical === 1
            ? `<span class="badge badge-danger">Kritik</span>`
            : `<span class="badge badge-ok">Normal</span>`;

        return `
          <tr>
            <td><strong>${escapeHtml(v.name)}</strong></td>
            <td>${escapeHtml(v.type)}</td>
            <td>
              <div class="bar-cell">
                <div class="bar-track"><div class="bar-fill ${fuelCls}" style="width:${fuelPct}%"></div></div>
                <span>${v.fuel_l} L</span>
              </div>
            </td>
            <td>${v.consumption_lph} L/sa</td>
            <td>${v.hours_left} sa</td>
            <td>
              <div class="bar-cell">
                <div class="bar-track"><div class="bar-fill ${ammoCls}" style="width:${v.ammo_pct}%"></div></div>
                <span>%${v.ammo_pct}</span>
              </div>
            </td>
            <td>${statusBadge}</td>
          </tr>
        `;
      })
      .join("");
  }

  depotsGrid.innerHTML = telemetry.depots
    .map(
      (d) => `
      <div class="depot-card">
        <div>
          <div class="depot-name">${escapeHtml(d.name)}</div>
          <div class="depot-coords">${d.lat}, ${d.lon}</div>
        </div>
        <div>
          ${d.inventory
            .map(
              (inv) => `
            <div class="inv-row">
              <span>${escapeHtml(inv.resource)}</span>
              <strong>${inv.quantity.toLocaleString("tr-TR")} ${escapeHtml(inv.unit)}</strong>
            </div>
          `
            )
            .join("")}
        </div>
      </div>
    `
    )
    .join("");
}

// ── Log Yönetimi ────────────────────────────────────────────────────────────

function syncLogSelect(services) {
  const select = document.getElementById("log-service-select");
  const manageable = services.filter((s) => s.manageable);
  if (!select.options.length && manageable.length) {
    select.innerHTML = manageable
      .map((s) => `<option value="${s.id}">${escapeHtml(s.name)}</option>`)
      .join("");
    state.selectedLogService = manageable[0].id;
  }
  if (state.selectedLogService) {
    select.value = state.selectedLogService;
  }
}

async function fetchLogs() {
  const sid = state.selectedLogService || document.getElementById("log-service-select").value;
  if (!sid) return;
  const term = document.getElementById("log-terminal");
  try {
    const resp = await fetch(`/api/services/${encodeURIComponent(sid)}/logs`);
    const data = await resp.json();
    if (!data.logs || !data.logs.length) {
      term.textContent = "Henüz log kaydı yok. Bu servisi Genel Bakış sekmesinden başlatabilirsiniz.";
    } else {
      term.textContent = data.logs.join("\n");
      term.scrollTop = term.scrollHeight;
    }
  } catch (e) {
    term.textContent = `Log okunamadı: ${e.message}`;
  }
}

window.openServiceLogs = function (serviceId) {
  state.selectedLogService = serviceId;
  switchView("logs");
  document.getElementById("log-service-select").value = serviceId;
  fetchLogs();
};

// ── Servis Başlat / Durdur ──────────────────────────────────────────────────

window.controlService = async function (serviceId, action) {
  try {
    const resp = await fetch(`/api/services/${encodeURIComponent(serviceId)}/${action}`, {
      method: "POST",
    });
    const data = await resp.json();
    showToast(`${serviceId}: ${data.message}`, data.ok ? "ok" : "err");
    setTimeout(fetchOverview, 600);
  } catch (e) {
    showToast(`İstek hatası: ${e.message}`, "err");
  }
};

// ── Veri Çekme & Döngü ──────────────────────────────────────────────────────

async function fetchOverview() {
  try {
    const resp = await fetch("/api/overview");
    const data = await resp.json();
    state.overviewData = data;
    renderKPIs(data);
    renderPipelineStrip(data.services);
    renderServices(data.services);
    renderFleet(data.telemetry);
    syncLogSelect(data.services);
    if (state.activeView === "logs") {
      fetchLogs();
    }
  } catch (e) {
    document.getElementById("global-pill-text").textContent = "Panel Bağlantı Hatası";
  }
}

// ── Olay Dinleyicileri ──────────────────────────────────────────────────────

document.querySelectorAll(".nav-item").forEach((btn) => {
  btn.addEventListener("click", () => switchView(btn.dataset.view));
});

document.getElementById("refresh-btn").addEventListener("click", fetchOverview);

function restartRefreshTimer() {
  if (state.refreshTimer) {
    clearInterval(state.refreshTimer);
    state.refreshTimer = null;
  }
  if (state.autoRefresh) {
    state.refreshTimer = setInterval(fetchOverview, state.refreshMs);
  }
}

document.getElementById("auto-refresh-toggle").addEventListener("change", (e) => {
  state.autoRefresh = e.target.checked;
  restartRefreshTimer();
});

document.getElementById("refresh-interval-select").addEventListener("change", (e) => {
  state.refreshMs = Number(e.target.value) || 15000;
  restartRefreshTimer();
});

document.getElementById("fleet-filters").addEventListener("click", (e) => {
  const chip = e.target.closest(".chip");
  if (!chip) return;
  state.fleetFilter = chip.dataset.filter;
  document.querySelectorAll("#fleet-filters .chip").forEach((c) => {
    c.classList.toggle("active", c === chip);
  });
  if (state.overviewData) {
    renderFleet(state.overviewData.telemetry);
  }
});

document.getElementById("log-service-select").addEventListener("change", (e) => {
  state.selectedLogService = e.target.value;
  fetchLogs();
});

document.getElementById("refresh-logs-btn").addEventListener("click", fetchLogs);

// Başlangıç ve seçili aralıkla yenileme
fetchOverview();
restartRefreshTimer();
