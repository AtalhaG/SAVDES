/**
 * komuta.js — SAVDES Komuta Ekranı Ön Yüz Motoru
 * - Gerçek (lat, lon) saha haritası (SVG) + ikmal rotaları
 * - Karar bekleyen ikmal kartları (Onayla / Reddet / Hover vurgu)
 * - Kafka / DB canlı olay akışı
 * - Speech-to-SQL (Web Speech API + /api/ask + Edge-TTS)
 */

const state = {
  snapshot: null,
  highlightedDecisionId: null,
  voiceEnabled: true,
  lastAudioTs: 0,
  aiPollTimer: null,
  isListening: false,
  recognition: null,
  finalText: "",
  interimText: "",
  inspectedQuery: "",
};

function esc(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

// ── 1. Üst Başlık, Ticker & KPI ─────────────────────────────────────────────

function renderHeaderAndTicker(data) {
  const { kpis, feed } = data;

  // Header canlı durum
  const headerLive = document.getElementById("header-live");
  const headerDot = document.getElementById("header-dot");
  const headerText = document.getElementById("header-live-text");

  if (feed.kafka_connected) {
    headerLive.classList.remove("db-only");
    headerDot.className = "dot dot-ok";
    headerText.textContent = "Canlı akış";
    document.getElementById("ticker-rate").textContent =
      `CANLI AKIŞ · ${feed.msg_per_min} mesaj/dk`;
  } else {
    headerLive.classList.add("db-only");
    headerDot.className = "dot dot-warn";
    headerText.textContent = "Canlı DB";
    document.getElementById("ticker-rate").textContent = "SAHA AKIŞI · VERİTABANI";
  }

  const ago = feed.seconds_ago;
  const agoTxt = ago < 60 ? `Son veri: ${ago} sn önce` : `Son veri: ${Math.floor(ago / 60)} dk önce`;
  const dbTxt = feed.db_sync_at ? ` · DB: ${feed.db_sync_at}` : "";
  document.getElementById("header-last-data").textContent = agoTxt + dbTxt;

  // Olay şeridi
  const ticker = document.getElementById("ticker-items");
  if (feed.events && feed.events.length) {
    ticker.innerHTML = feed.events
      .map(
        (ev) => `
        <span class="ticker-event ${esc(ev.level)}">
          <span class="ticker-ts">${esc(ev.ts)}</span>
          <span class="ticker-msg">${esc(ev.text)}</span>
        </span>
      `
      )
      .join("");
  } else {
    ticker.innerHTML = `<span class="ticker-event"><span class="ticker-msg">Saha olayları bekleniyor...</span></span>`;
  }

  // KPI kartları
  document.getElementById("kpi-critical").textContent = kpis.critical_count;
  document.getElementById("kpi-total").textContent = `${kpis.total_vehicles} araçtan`;
  document.getElementById("kpi-urgent").textContent = kpis.most_urgent_value;
  document.getElementById("kpi-urgent-sub").textContent = kpis.most_urgent_sub;
  document.getElementById("kpi-pending").textContent = kpis.pending_decisions;
}

// ── 2. Gerçek Koordinatlı Taktik SVG Harita ─────────────────────────────────

function projectCoords(items, width, height, padX = 88, padY = 56) {
  const lats = items.map((i) => i.lat);
  const lons = items.map((i) => i.lon);
  const minLat = Math.min(...lats);
  const maxLat = Math.max(...lats);
  const minLon = Math.min(...lons);
  const maxLon = Math.max(...lons);

  const latSpan = maxLat - minLat || 0.01;
  const lonSpan = maxLon - minLon || 0.01;

  return (lat, lon) => ({
    x: padX + ((lon - minLon) / lonSpan) * (width - padX * 2),
    y: height - padY - ((lat - minLat) / latSpan) * (height - padY * 2),
  });
}

function renderTacticalMap(data) {
  const svg = document.getElementById("tactical-map");
  const { vehicles, depots, decisions } = data;
  const W = 820;
  const H = 420;

  const allPoints = [...vehicles, ...depots];
  if (!allPoints.length) {
    svg.innerHTML = "";
    return;
  }

  const project = projectCoords(allPoints, W, H);
  const vPos = {};
  const dPos = {};

  vehicles.forEach((v) => {
    vPos[v.id] = project(v.lat, v.lon);
  });
  depots.forEach((d) => {
    dPos[d.id] = project(d.lat, d.lon);
  });

  const parts = [];

  // 1) İnce taktik ızgara (grid)
  for (let i = 1; i < 6; i++) {
    const x = (W / 6) * i;
    parts.push(`<line x1="${x}" y1="16" x2="${x}" y2="${H - 16}" stroke="rgba(130,175,145,0.07)" stroke-width="1" />`);
  }
  for (let j = 1; j < 4; j++) {
    const y = (H / 4) * j;
    parts.push(`<line x1="20" y1="${y}" x2="${W - 20}" y2="${y}" stroke="rgba(130,175,145,0.07)" stroke-width="1" />`);
  }

  // 2) İkmal rotaları (pending = kesikli amber, approved = düz yeşil)
  decisions.forEach((dec) => {
    if (dec.status === "rejected") return;
    const p1 = vPos[dec.vehicle_id];
    const p2 = dPos[dec.depot_id];
    if (!p1 || !p2) return;

    const isHighlighted = state.highlightedDecisionId === dec.id;
    const isApproved = dec.status === "approved";
    const stroke = isApproved ? "#5cd68d" : "#c89a49";
    const dash = isApproved ? "" : 'stroke-dasharray="6 5"';
    const opacity = isHighlighted ? 1 : isApproved ? 0.85 : 0.72;
    const cls = isHighlighted ? "map-route highlighted" : "map-route";

    parts.push(
      `<line class="${cls}" data-dec-id="${esc(dec.id)}" x1="${p1.x.toFixed(1)}" y1="${p1.y.toFixed(1)}" x2="${p2.x.toFixed(1)}" y2="${p2.y.toFixed(1)}" stroke="${stroke}" stroke-width="${isHighlighted ? 2.8 : 1.7}" ${dash} opacity="${opacity}" />`
    );
  });

  // 3) Depolar (içi koyu, beyaz kare + etiket)
  depots.forEach((d) => {
    const p = dPos[d.id];
    const labelY = p.y > H - 70 ? p.y - 16 : p.y - 16;
    parts.push(`
      <g class="map-node" onclick="inspectDepot(${d.id})">
        <rect x="${(p.x - 10).toFixed(1)}" y="${(p.y - 10).toFixed(1)}" width="20" height="20"
              fill="#101612" stroke="#e4ece6" stroke-width="1.8" rx="1.5" />
        <text x="${(p.x + 14).toFixed(1)}" y="${labelY.toFixed(1)}"
              fill="#9aa99e" font-size="12.5" font-weight="500">${esc(d.short_name)}</text>
      </g>
    `);
  });

  // 4) Araçlar (Normal = yeşil nokta, Kritik = kırmızı halka + etiket)
  vehicles.forEach((v) => {
    const p = vPos[v.id];
    const isCrit = v.is_critical === 1;

    if (isCrit) {
      parts.push(`
        <g class="map-node" onclick="inspectVehicle(${v.id})">
          <circle cx="${p.x.toFixed(1)}" cy="${p.y.toFixed(1)}" r="14"
                  fill="rgba(240,106,91,0.14)" stroke="#f06a5b" stroke-width="1.8" />
          <circle cx="${p.x.toFixed(1)}" cy="${p.y.toFixed(1)}" r="6" fill="#f06a5b" />
          <text x="${(p.x + 12).toFixed(1)}" y="${(p.y + 24).toFixed(1)}"
                fill="#edf3ee" font-size="12.5" font-weight="650">${esc(v.name)}</text>
        </g>
      `);
    } else {
      parts.push(`
        <g class="map-node" onclick="inspectVehicle(${v.id})">
          <circle class="node-hover-ring" cx="${p.x.toFixed(1)}" cy="${p.y.toFixed(1)}" r="11"
                  fill="rgba(92,214,141,0.16)" opacity="0" />
          <circle cx="${p.x.toFixed(1)}" cy="${p.y.toFixed(1)}" r="5.5" fill="#5cd68d" />
          <title>${esc(v.name)} (${esc(v.type)}) — ${v.fuel_l} L · %${v.ammo_pct}</title>
        </g>
      `);
    }
  });

  svg.innerHTML = parts.join("");
}

// Harita üzeri araç / depo detay kartı
window.inspectVehicle = function (vehicleId) {
  if (!state.snapshot) return;
  const v = state.snapshot.vehicles.find((x) => x.id === vehicleId);
  if (!v) return;

  const box = document.getElementById("map-inspector");
  document.getElementById("insp-title").textContent = v.name;
  document.getElementById("insp-sub").textContent =
    `${v.type} · ${v.is_critical ? "KRİTİK DURUM" : "Normal"}`;

  const near = v.nearest_depot
    ? `${v.nearest_depot.short_name} (${v.nearest_depot.dist_km} km)`
    : "—";

  document.getElementById("insp-body").innerHTML = `
    <div class="insp-row"><span>Mevcut Yakıt</span><strong>${v.fuel_l} L</strong></div>
    <div class="insp-row"><span>Kalan Süre</span><strong>${v.hours_left} sa (${v.minutes_left} dk)</strong></div>
    <div class="insp-row"><span>Mühimmat</span><strong>%${v.ammo_pct}</strong></div>
    <div class="insp-row"><span>Tüketim</span><strong>${v.consumption_lph} L/sa</strong></div>
    <div class="insp-row"><span>En Yakın Depo</span><strong>${esc(near)}</strong></div>
  `;
  state.inspectedQuery = `${v.name}'in durumu nedir ve en yakın deposu hangisidir?`;
  box.classList.remove("hidden");
};

window.inspectDepot = function (depotId) {
  if (!state.snapshot) return;
  const d = state.snapshot.depots.find((x) => x.id === depotId);
  if (!d) return;

  const box = document.getElementById("map-inspector");
  document.getElementById("insp-title").textContent = d.name;
  document.getElementById("insp-sub").textContent = `İkmal Deposu · ${d.lat}, ${d.lon}`;
  document.getElementById("insp-body").innerHTML = `
    <div class="insp-row"><span>Yakıt Stoğu</span><strong>${d.fuel_l.toLocaleString("tr-TR")} L</strong></div>
    <div class="insp-row"><span>Mühimmat Stoğu</span><strong>${d.ammo_qty.toLocaleString("tr-TR")} adet</strong></div>
  `;
  state.inspectedQuery = `${d.name} deposundaki tüm stokları göster`;
  box.classList.remove("hidden");
};

// ── 3. Karar Bekleyenler Listesi ────────────────────────────────────────────

function renderDecisions(decisions) {
  const wrap = document.getElementById("decisions-list");
  const resetBtn = document.getElementById("reset-decisions-btn");

  const pending = decisions.filter((d) => d.status === "pending");
  const decided = decisions.filter((d) => d.status !== "pending");
  resetBtn.classList.toggle("hidden", decided.length === 0);

  const cards = [];

  if (!pending.length) {
    cards.push(`
      <div class="decision-card">
        <div class="dec-route">Bekleyen kritik karar yok</div>
        <div class="dec-reason">Tüm öneriler değerlendirildi. Yeni telemetri geldiğinde öneriler otomatik oluşur.</div>
      </div>
    `);
  }

  pending.forEach((dec, idx) => {
    const urgentCls = idx === 0 && dec.urgency_level === "critical" ? "urgent" : "";
    cards.push(`
      <div class="decision-card ${urgentCls}"
           onmouseenter="highlightRoute('${esc(dec.id)}')"
           onmouseleave="highlightRoute(null)">
        <div class="dec-top">
          <span class="dec-route">${esc(dec.vehicle_name)} → ${esc(dec.depot_short)}</span>
          <span class="dec-urgency ${esc(dec.urgency_level)}">${esc(dec.urgency_label)}</span>
        </div>
        <div class="dec-detail">${esc(dec.amount_text)} · ${esc(dec.dist_text)}</div>
        <div class="dec-reason">Gerekçe: ${esc(dec.reason)}</div>
        <div class="dec-actions">
          <button class="btn-approve" onclick="decide('${esc(dec.id)}', 'approve')">Onayla</button>
          <button class="btn-reject" onclick="decide('${esc(dec.id)}', 'reject')">Reddet</button>
        </div>
      </div>
    `);
  });

  decided.forEach((dec) => {
    const isApp = dec.status === "approved";
    cards.push(`
      <div class="decision-done ${esc(dec.status)}">
        <div>
          <span class="done-tag">${isApp ? "✓ Onaylandı" : "× Reddedildi"}</span>
          · ${esc(dec.vehicle_name)} → ${esc(dec.depot_short)}
        </div>
        <button class="undo-btn" onclick="decide('${esc(dec.id)}', 'pending')">Geri al</button>
      </div>
    `);
  });

  wrap.innerHTML = cards.join("");
}

window.highlightRoute = function (decId) {
  state.highlightedDecisionId = decId;
  if (state.snapshot) {
    renderTacticalMap(state.snapshot);
  }
};

window.decide = async function (decisionId, action) {
  try {
    await fetch(`/api/decisions/${encodeURIComponent(decisionId)}/${action}`, {
      method: "POST",
    });
    await fetchState();
  } catch (e) {
    console.error("Karar hatası:", e);
  }
};

// ── 4. Speech-to-SQL Sorgu & Sesli Yanıt ────────────────────────────────────

function playAudio(ts) {
  if (!state.voiceEnabled) return;
  const audio = document.getElementById("tts-audio");
  audio.src = `/api/tts_audio?v=${ts}`;
  audio.play().catch(() => {});
}

async function askQuestion(question) {
  const q = question.trim();
  if (!q) return;

  const drawer = document.getElementById("ai-drawer");
  const ansEl = document.getElementById("ai-answer");
  const sqlEl = document.getElementById("ai-sql");
  const tblWrap = document.getElementById("ai-table-wrap");
  const replayBtn = document.getElementById("ai-replay-btn");

  drawer.classList.remove("hidden");
  document.getElementById("ai-question").textContent = q;
  ansEl.textContent = "Sorgu işleniyor (qwen3:8b)...";
  sqlEl.textContent = "";
  tblWrap.classList.add("hidden");
  replayBtn.classList.add("hidden");

  try {
    await fetch("/api/ask", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question: q }),
    });
    pollAiStatus();
  } catch (e) {
    ansEl.textContent = "Sunucuya bağlanılamadı.";
  }
}

function pollAiStatus() {
  if (state.aiPollTimer) clearTimeout(state.aiPollTimer);

  fetch("/api/ask/status")
    .then((r) => r.json())
    .then((d) => {
      if (d.status === "thinking") {
        state.aiPollTimer = setTimeout(pollAiStatus, 600);
        return;
      }

      document.getElementById("ai-answer").textContent = d.answer || "Yanıt alınamadı.";
      document.getElementById("ai-sql").textContent = d.sql || "—";

      const tblWrap = document.getElementById("ai-table-wrap");
      if (d.cols && d.cols.length && d.rows && d.rows.length) {
        document.getElementById("ai-thead").innerHTML =
          `<tr>${d.cols.map((c) => `<th>${esc(c)}</th>`).join("")}</tr>`;
        document.getElementById("ai-tbody").innerHTML = d.rows
          .map(
            (row) =>
              `<tr>${d.cols.map((c) => `<td>${esc(row[c])}</td>`).join("")}</tr>`
          )
          .join("");
        tblWrap.classList.remove("hidden");
      } else {
        tblWrap.classList.add("hidden");
      }

      if (d.audio_ready && d.audio_ts) {
        const replayBtn = document.getElementById("ai-replay-btn");
        replayBtn.classList.remove("hidden");
        replayBtn.onclick = () => playAudio(d.audio_ts);
        if (d.audio_ts !== state.lastAudioTs) {
          state.lastAudioTs = d.audio_ts;
          playAudio(d.audio_ts);
        }
      }
    })
    .catch(() => {});
}

// ── 5. Web Speech API (Türkçe Mikrofon) ─────────────────────────────────────

const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;

function toggleMic() {
  const micBtn = document.getElementById("mic-btn");
  const input = document.getElementById("cmd-input");

  if (state.isListening) {
    state.isListening = false;
    if (state.recognition) {
      state.recognition.onend = null;
      state.recognition.stop();
      state.recognition = null;
    }
    micBtn.classList.remove("listening");
    const q = (state.finalText + state.interimText).trim();
    if (q) {
      input.value = "";
      askQuestion(q);
    }
    return;
  }

  if (!SpeechRec) {
    document.getElementById("ai-drawer").classList.remove("hidden");
    document.getElementById("ai-question").textContent = "Mikrofon Uyarısı";
    document.getElementById("ai-answer").textContent =
      "Bu tarayıcı Web Speech API desteklemiyor. Lütfen Chrome/Edge ile http://localhost:5080 üzerinden açın.";
    return;
  }

  const rec = new SpeechRec();
  rec.lang = "tr-TR";
  rec.interimResults = true;
  rec.continuous = true;

  state.recognition = rec;
  state.finalText = "";
  state.interimText = "";
  state.isListening = true;
  input.value = "";
  input.placeholder = "Dinleniyor... Konuşmanız bitince mikrofona tekrar basın";
  micBtn.classList.add("listening");

  rec.onresult = (e) => {
    state.interimText = "";
    for (let i = e.resultIndex; i < e.results.length; i++) {
      const t = e.results[i][0].transcript;
      if (e.results[i].isFinal) state.finalText += t + " ";
      else state.interimText += t;
    }
    input.value = state.finalText + state.interimText;
  };

  rec.onerror = (e) => {
    state.isListening = false;
    micBtn.classList.remove("listening");
    input.placeholder = "Sorunuzu yazın ya da konuşun: Hangi araçlar 2 saat içinde yakıtsız kalır?";
    if (e.error === "not-allowed") {
      document.getElementById("ai-drawer").classList.remove("hidden");
      document.getElementById("ai-question").textContent = "Mikrofon İzni";
      document.getElementById("ai-answer").textContent =
        "Mikrofon izni verilmedi. Adres çubuğundaki kilit simgesinden izin verin ve http://localhost:5080 adresini kullanın.";
    }
  };

  rec.onend = () => {
    if (state.isListening) {
      try {
        rec.start();
      } catch (_) {}
    }
  };

  rec.start();
}

// ── 6. Durum Çekme & Olay Dinleyicileri ─────────────────────────────────────

async function fetchState() {
  try {
    const resp = await fetch("/api/state");
    const data = await resp.json();
    state.snapshot = data;
    renderHeaderAndTicker(data);
    renderTacticalMap(data);
    renderDecisions(data.decisions);
  } catch (e) {
    console.error("Durum okunamadı:", e);
  }
}

document.getElementById("cmd-input").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !state.isListening) {
    const q = e.target.value.trim();
    if (!q) return;
    e.target.value = "";
    askQuestion(q);
  }
});

document.getElementById("mic-btn").addEventListener("click", toggleMic);

document.querySelectorAll(".q-pill").forEach((btn) => {
  btn.addEventListener("click", () => askQuestion(btn.dataset.q));
});

document.getElementById("ai-drawer-close").addEventListener("click", () => {
  document.getElementById("ai-drawer").classList.add("hidden");
});

document.getElementById("ai-sql-toggle").addEventListener("click", (e) => {
  const sqlEl = document.getElementById("ai-sql");
  const isHidden = sqlEl.classList.toggle("hidden");
  e.target.textContent = isHidden ? "SQL Göster" : "SQL Gizle";
});

document.getElementById("insp-close").addEventListener("click", () => {
  document.getElementById("map-inspector").classList.add("hidden");
});

document.getElementById("insp-ask-btn").addEventListener("click", () => {
  if (state.inspectedQuery) {
    document.getElementById("map-inspector").classList.add("hidden");
    askQuestion(state.inspectedQuery);
  }
});

document.getElementById("reset-decisions-btn").addEventListener("click", async () => {
  await fetch("/api/decisions/reset", { method: "POST" });
  fetchState();
});

document.getElementById("voice-toggle-btn").addEventListener("click", (e) => {
  state.voiceEnabled = !state.voiceEnabled;
  e.target.textContent = state.voiceEnabled ? "Ses: Açık" : "Ses: Kapalı";
});

// İlk yükleme + 3 saniyelik hafif canlı güncelleme
fetchState();
setInterval(fetchState, 3000);
