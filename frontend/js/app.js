/* ============================================================================
   Royal Stake · controlador del frontend
   Seguridad: el cliente NUNCA guarda saldo ni calcula premios; todo viene del
   servidor. Todo dato dinámico pasa por escapeHtml antes de innerHTML.
   ============================================================================ */

(function () {
  const state = {
    authenticated: false,
    user: null,
    fichas: 0,
    currentView: "lobby",
    authMode: "login",
    bjHand: null,
    bjBet: 100,
    slotsBet: 90,
    slotsBusy: false,
    autoSpinRemaining: 0,
    sportsEvents: [],
    sportFilter: "all",
    betslip: [],
    mySportsBets: [],
    mpConfig: null,
    selectedPackagePesos: null,
    myPurchases: [],
  };

  const LEDGER_LABELS = {
    bienvenida: "Regalo de bienvenida",
    bono_escolar: "Recarga gratis",
    compra_mp: "Compra en caja",
    contracargo_mp: "Devolución de Mercado Pago",
    retiro_mp: "Retiro (devolución de compra)",
    retiro_revertido: "Retiro cancelado",
    blackjack_apuesta: "Blackjack · apuesta",
    blackjack_premio: "Blackjack · premio",
    slots_giro: "Tragamonedas · jalada",
    slots_premio: "Tragamonedas · premio",
    deportes_apuesta: "Deportes · boleto",
    deportes_premio: "Deportes · boleto ganador",
  };

  const COMPRA_ESTADOS = {
    pendiente: "Esperando pago",
    acreditada: "Pagada",
    rechazada: "Rechazada",
    devuelta: "Devuelta",
  };

  const SYMBOL_NAMES = {
    DIAMOND: "Diamante (comodín)",
    SEVEN: "Siete",
    CROWN: "Corona",
    BOLT: "Rayo",
    BELL: "Campana",
    CLOVER: "Trébol",
    CHERRY: "Cereza",
  };

  // Figuras de la tragamonedas dibujadas a mano (viewBox 64×64, contorno oscuro común)
  const SYMBOL_SVG = {
    SEVEN: `<text x="32" y="52" text-anchor="middle" font-family="Alfa Slab One, serif" font-size="52" fill="#d7261e" stroke="#2a1306" stroke-width="2.5" paint-order="stroke">7</text>`,
    CHERRY: `<path d="M22 40c4-14 10-24 22-30M44 10c0 12-4 22-4 30" fill="none" stroke="#3f6b22" stroke-width="3.5" stroke-linecap="round"/><path d="M40 10c6-4 12-2 14 2-6 2-10 2-14-2z" fill="#5f9a2c" stroke="#2a1306" stroke-width="2"/><circle cx="21" cy="45" r="11" fill="#c8211b" stroke="#2a1306" stroke-width="2.5"/><circle cx="41" cy="46" r="11" fill="#c8211b" stroke="#2a1306" stroke-width="2.5"/><circle cx="17" cy="41" r="3" fill="#ff9c8f"/><circle cx="37" cy="42" r="3" fill="#ff9c8f"/>`,
    BELL: `<path d="M32 8c-11 0-17 9-17 20v10l-5 8h44l-5-8V28c0-11-6-20-17-20z" fill="#f2b233" stroke="#2a1306" stroke-width="2.5" stroke-linejoin="round"/><circle cx="32" cy="51" r="5" fill="#c98a12" stroke="#2a1306" stroke-width="2.5"/><path d="M22 26c1-6 5-10 10-11" fill="none" stroke="#ffe39a" stroke-width="3" stroke-linecap="round"/>`,
    CLOVER: `<g fill="#2f8a3a" stroke="#1a2b10" stroke-width="2.5"><circle cx="24" cy="22" r="10"/><circle cx="40" cy="22" r="10"/><circle cx="24" cy="38" r="10"/><circle cx="40" cy="38" r="10"/></g><path d="M32 40c2 8 6 14 12 18" fill="none" stroke="#1a2b10" stroke-width="3.5" stroke-linecap="round"/>`,
    CROWN: `<path d="M10 46 8 18l13 12 11-18 11 18 13-12-2 28z" fill="#f2b233" stroke="#2a1306" stroke-width="2.5" stroke-linejoin="round"/><rect x="10" y="46" width="44" height="8" rx="2" fill="#c98a12" stroke="#2a1306" stroke-width="2.5"/><circle cx="32" cy="36" r="4" fill="#c8211b" stroke="#2a1306" stroke-width="2"/>`,
    DIAMOND: `<path d="M18 12h28l12 14-26 30L6 26z" fill="#7fd6e6" stroke="#0e2a33" stroke-width="2.5" stroke-linejoin="round"/><path d="M6 26h52M18 12l8 14 6 30M46 12l-8 14-6 30M26 26l6-14 6 14" fill="none" stroke="#0e2a33" stroke-width="2"/>`,
    BOLT: `<path d="M36 4 12 36h16l-6 24 26-34H32z" fill="#ffd23a" stroke="#2a1306" stroke-width="2.5" stroke-linejoin="round"/>`,
  };

  const PAYLINE_COLORS = ["#ffd23a", "#ff4a3d", "#7fd6e6", "#f7e04b", "#ff9a3d", "#b6f07a", "#ff7ab0", "#ffffff", "#d7a6ff"];

  // ==================== UTILIDADES ====================
  const $ = (id) => document.getElementById(id);

  function fmtNum(n) {
    return Number(n || 0).toLocaleString("es-MX");
  }

  function fmtDate(iso) {
    if (!iso) return "–";
    try {
      return new Date(iso).toLocaleString("es-MX", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" });
    } catch {
      return iso;
    }
  }

  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function symbolSvg(id) {
    const art = SYMBOL_SVG[id] || "";
    return `<svg viewBox="0 0 64 64" class="sym" aria-hidden="true">${art}</svg>`;
  }

  function showToast(msg, type = "info") {
    const el = document.createElement("div");
    el.className = `toast toast-${type}`;
    el.textContent = msg;
    el.addEventListener("click", () => el.remove());
    $("toast-container").appendChild(el);
    setTimeout(() => {
      el.classList.add("toast-out");
      setTimeout(() => el.remove(), 250);
    }, 3600);
  }

  async function api(path, options = {}) {
    const opts = {
      method: options.method || "GET",
      headers: { Accept: "application/json", ...(options.body ? { "Content-Type": "application/json" } : {}) },
      credentials: "same-origin",
    };
    if (options.body) opts.body = JSON.stringify(options.body);
    const resp = await fetch(path, opts);
    let data = {};
    try {
      data = await resp.json();
    } catch {
      data = {};
    }
    if (!resp.ok) {
      let msg = data.detail || `Error ${resp.status}`;
      if (Array.isArray(msg)) msg = "Revisa la cantidad: mínimo 10 fichas.";
      const err = new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
      err.status = resp.status;
      throw err;
    }
    return data;
  }

  // ==================== SALDO Y CUENTA ====================
  function syncBalanceFromServer(fichas) {
    const prev = state.fichas;
    state.fichas = Number(fichas || 0);
    const el = $("header-balance");
    el.textContent = fmtNum(state.fichas);
    if (state.fichas !== prev) {
      el.classList.remove("bump-up", "bump-down");
      void el.offsetWidth;
      el.classList.add(state.fichas > prev ? "bump-up" : "bump-down");
    }
    $("btn-free-bonus").classList.toggle("hidden", !(state.authenticated && state.fichas < 100));
    renderPurchasesTable();
  }

  function renderAuthHeader() {
    const logged = state.authenticated && state.user;
    $("guest-actions").classList.toggle("hidden", !!logged);
    $("user-actions").classList.toggle("hidden", !logged);
    if (logged) $("header-username").textContent = state.user.username;
    syncBalanceFromServer(logged ? state.user.fichas : 0);
  }

  function requireLoginPrompt() {
    if (!state.authenticated) {
      openAuthModal("register");
      showToast("Abre tu cuenta (te regalamos 1,000 fichas) para jugar.");
      return false;
    }
    return true;
  }

  // ==================== NAVEGACIÓN ====================
  function switchView(viewName) {
    state.currentView = viewName;
    document.querySelectorAll(".view-section").forEach((sec) => sec.classList.toggle("active", sec.id === `view-${viewName}`));
    document.querySelectorAll(".nav-item").forEach((btn) => {
      const on = btn.dataset.view === viewName;
      btn.classList.toggle("active", on);
      if (on) btn.setAttribute("aria-current", "page");
      else btn.removeAttribute("aria-current");
    });
    window.scrollTo({ top: 0 });

    if (viewName === "sports") {
      if (state.authenticated) loadMySportsBets();
    } else if (viewName === "comprar") {
      loadMpConfig();
      if (state.authenticated) loadMyPurchases();
    } else if (viewName === "historial" || viewName === "lobby") {
      loadLedgerAndFeed();
    } else if (viewName === "blackjack" && state.authenticated) {
      loadActiveBlackjack();
    }
  }

  // ==================== ACCESO ====================
  function openAuthModal(mode = "login") {
    state.authMode = mode;
    $("auth-error").classList.add("hidden");
    $("tab-auth-login").classList.toggle("active", mode === "login");
    $("tab-auth-register").classList.toggle("active", mode === "register");
    $("auth-modal-title").textContent = mode === "register" ? "Abrir cuenta" : "Entrar";
    $("btn-auth-submit").textContent = mode === "register" ? "Abrir cuenta y recibir 1,000 fichas" : "Entrar";
    $("auth-password").autocomplete = mode === "register" ? "new-password" : "current-password";
    $("auth-modal").classList.remove("hidden");
    setTimeout(() => $("auth-username").focus(), 50);
  }

  function closeAuthModal() {
    $("auth-modal").classList.add("hidden");
  }

  async function handleAuthSubmit(ev) {
    ev.preventDefault();
    const username = $("auth-username").value.trim();
    const password = $("auth-password").value;
    const errEl = $("auth-error");
    errEl.classList.add("hidden");
    const endpoint = state.authMode === "register" ? "/api/auth/register" : "/api/auth/login";
    try {
      const res = await api(endpoint, { method: "POST", body: { username, password } });
      state.authenticated = true;
      state.user = res.user;
      renderAuthHeader();
      closeAuthModal();
      CasinoAudio.win();
      if (state.authMode === "register" && window.CasinoFX) CasinoFX.celebrateSmall();
      showToast(
        state.authMode === "register"
          ? `Bienvenido, ${res.user.username}. Ahí van ${fmtNum(res.user.fichas)} fichas de la casa.`
          : `Qué onda, ${res.user.username}.`,
        "success"
      );
      await Promise.all([loadActiveBlackjack(), loadMySportsBets(), loadMpConfig(), loadMyPurchases(), loadLedgerAndFeed()]);
    } catch (err) {
      errEl.textContent = err.message;
      errEl.classList.remove("hidden");
    }
  }

  async function handleLogout() {
    try {
      await api("/api/auth/logout", { method: "POST" });
    } catch {
      /* ignorar */
    }
    state.authenticated = false;
    state.user = null;
    state.mySportsBets = [];
    state.myPurchases = [];
    renderAuthHeader();
    renderBlackjackHand(null);
    renderMySportsBets();
    renderPurchasesTable();
    loadLedgerAndFeed();
    showToast("Sesión cerrada. Vuelva pronto.");
  }

  async function claimFreeSchoolBonus() {
    if (!requireLoginPrompt()) return;
    try {
      const res = await api("/api/auth/bono-gratis", { method: "POST" });
      syncBalanceFromServer(res.fichas);
      CasinoAudio.win();
      showToast(res.message, "success");
      loadLedgerAndFeed();
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  // ==================== BLACKJACK ====================
  function setBjBet(v) {
    state.bjBet = Math.max(0, Math.min(100000, Math.floor(v)));
    $("bj-bet-input").value = state.bjBet;
    $("bj-bet-display").textContent = fmtNum(state.bjBet);
  }

  function createCardElement(card, idx) {
    const div = document.createElement("div");
    div.style.setProperty("--i", idx);
    if (card.hidden || card.rank === "?") {
      div.className = "card card-back";
      div.setAttribute("aria-label", "Carta tapada");
      return div;
    }
    const red = card.suit === "♥" || card.suit === "♦";
    div.className = `card ${red ? "card-red" : ""}`;
    div.setAttribute("aria-label", `${card.rank} ${card.suit}`);
    div.innerHTML = `
      <span class="card-corner">${escapeHtml(card.rank)}<br>${escapeHtml(card.suit)}</span>
      <span class="card-pip">${escapeHtml(card.suit)}</span>
      <span class="card-corner card-corner-b">${escapeHtml(card.rank)}<br>${escapeHtml(card.suit)}</span>`;
    return div;
  }

  function bjHintFor(hand) {
    const p = hand.player_score;
    const d = hand.dealer_score;
    if (p === 21) return `Tienes <strong>21</strong>. Quédate.`;
    let tip = "";
    if (p <= 11) tip = "No te puedes pasar con una carta más: pide.";
    else if (p >= 17) tip = "Con 17 o más casi siempre conviene quedarse.";
    else if (d >= 7) tip = "El crupier enseña carta alta; muchos pedirían otra.";
    else tip = "El crupier enseña carta baja; puede que él se pase.";
    return `Tienes <strong>${p}</strong>, el crupier enseña <strong>${d}</strong>. ${tip}`;
  }

  function renderBlackjackHand(hand) {
    state.bjHand = hand;
    const banner = $("bj-result-banner");
    const hint = $("bj-hint");
    const btnDeal = $("btn-bj-deal");
    const [btnHit, btnStand, btnDouble] = [$("btn-bj-hit"), $("btn-bj-stand"), $("btn-bj-double")];

    if (!hand) {
      $("bj-dealer-cards").innerHTML = `<div class="card-slot"></div><div class="card-slot"></div>`;
      $("bj-player-cards").innerHTML = `<div class="card-slot"></div><div class="card-slot"></div>`;
      $("bj-dealer-score").textContent = "–";
      $("bj-player-score").textContent = "–";
      $("bj-active-stake-pill").classList.add("hidden");
      banner.classList.add("hidden");
      hint.innerHTML = `Pon tu apuesta con las fichas y dale a <strong>Repartir</strong>.`;
      hint.classList.remove("hidden");
      btnDeal.disabled = false;
      btnDeal.textContent = "Repartir";
      [btnHit, btnStand, btnDouble].forEach((b) => (b.disabled = true));
      return;
    }

    const dZone = $("bj-dealer-cards");
    const pZone = $("bj-player-cards");
    dZone.innerHTML = "";
    pZone.innerHTML = "";
    hand.dealer_cards.forEach((c, i) => dZone.appendChild(createCardElement(c, i)));
    hand.player_cards.forEach((c, i) => pZone.appendChild(createCardElement(c, i)));

    const playing = hand.status === "playing";
    $("bj-dealer-score").textContent = playing ? `${hand.dealer_score} + ?` : String(hand.dealer_score);
    $("bj-player-score").textContent = hand.player_soft && hand.player_score <= 21 ? `${hand.player_score} (As = 11)` : String(hand.player_score);
    const pill = $("bj-active-stake-pill");
    pill.textContent = `${fmtNum(hand.effective_bet)} en la mesa`;
    pill.classList.remove("hidden");

    btnDeal.disabled = playing;
    btnDeal.textContent = playing ? "Mano en juego" : "Otra mano";
    btnHit.disabled = !playing;
    btnStand.disabled = !playing;
    btnDouble.disabled = !(playing && hand.can_double && state.fichas >= hand.bet);

    if (playing) {
      banner.classList.add("hidden");
      hint.innerHTML = bjHintFor(hand);
      hint.classList.remove("hidden");
      return;
    }

    hint.classList.add("hidden");
    const labels = {
      player_blackjack: `¡Blackjack! +${fmtNum(hand.payout)}`,
      player_win: `Ganaste +${fmtNum(hand.payout)}`,
      dealer_bust: `El crupier se pasó · +${fmtNum(hand.payout)}`,
      push: `Empate · regresan ${fmtNum(hand.payout)}`,
      player_bust: `Te pasaste · −${fmtNum(hand.effective_bet)}`,
      dealer_win: `Gana la casa · −${fmtNum(hand.effective_bet)}`,
    };
    banner.textContent = labels[hand.status] || hand.status;
    banner.className = `result-stamp ${hand.payout > hand.effective_bet ? "win" : hand.status === "push" ? "push" : "lose"}`;
  }

  async function loadActiveBlackjack() {
    if (!state.authenticated) return;
    try {
      const res = await api("/api/games/blackjack/active");
      syncBalanceFromServer(res.fichas);
      if (res.active && res.hand) renderBlackjackHand(res.hand);
    } catch {
      /* ignorar */
    }
  }

  async function startBlackjack() {
    if (!requireLoginPrompt()) return;
    if (state.bjBet < 10) {
      showToast("La apuesta mínima es de 10 fichas.", "error");
      return;
    }
    try {
      CasinoAudio.chip();
      const res = await api("/api/games/blackjack/start", { method: "POST", body: { bet: state.bjBet } });
      CasinoAudio.card();
      syncBalanceFromServer(res.fichas);
      renderBlackjackHand(res.hand);
      if (res.hand.status !== "playing") afterBjEnd(res.hand);
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  function afterBjEnd(hand) {
    if (hand.payout > hand.effective_bet) {
      CasinoAudio.win();
      if (window.CasinoFX) CasinoFX.celebrateSmall();
    } else if (hand.payout === 0) {
      CasinoAudio.lose();
    }
    loadLedgerAndFeed();
  }

  async function sendBlackjackAction(action) {
    if (!state.bjHand || state.bjHand.status !== "playing") return;
    try {
      CasinoAudio.card();
      const res = await api("/api/games/blackjack/action", { method: "POST", body: { hand_id: state.bjHand.hand_id, action } });
      syncBalanceFromServer(res.fichas);
      renderBlackjackHand(res.hand);
      if (res.hand.status !== "playing") afterBjEnd(res.hand);
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  // ==================== TRAGAMONEDAS ====================
  const DEFAULT_SLOT_REELS = [
    ["CHERRY", "SEVEN", "BELL"],
    ["CLOVER", "SEVEN", "CROWN"],
    ["BELL", "SEVEN", "CHERRY"],
    ["CROWN", "DIAMOND", "CLOVER"],
    ["CHERRY", "BOLT", "BELL"],
  ].map((col) => col.map((id) => ({ id })));

  function setSlotsBet(v) {
    state.slotsBet = v;
    $("slots-bet-input").value = v;
    $("slots-bet-display").textContent = fmtNum(v);
    document.querySelectorAll("[data-slot-set]").forEach((b) => b.classList.toggle("active", Number(b.dataset.slotSet) === v));
  }

  function slotCellHtml(sym) {
    const name = SYMBOL_NAMES[sym.id] || sym.id;
    return `${symbolSvg(sym.id)}<span class="sr-only">${escapeHtml(name)}</span>`;
  }

  function renderSlotsBoard(reels, winCoords = new Set(), scatterCoords = new Set()) {
    const grid = $("slots-grid");
    grid.innerHTML = "";
    grid.classList.toggle("has-win", winCoords.size + scatterCoords.size > 0);
    for (let col = 0; col < 5; col++) {
      const colEl = document.createElement("div");
      colEl.className = "reel";
      colEl.id = `slot-col-${col}`;
      for (let row = 0; row < 3; row++) {
        const sym = reels[col][row];
        const key = `${col},${row}`;
        const cell = document.createElement("div");
        cell.className = `reel-cell${winCoords.has(key) ? " hit" : ""}${scatterCoords.has(key) ? " hit scatter" : ""}`;
        cell.innerHTML = slotCellHtml(sym);
        colEl.appendChild(cell);
      }
      grid.appendChild(colEl);
    }
  }

  function drawWinningPaylinesSvg(lines = []) {
    const svg = $("slots-paylines-svg");
    svg.innerHTML = "";
    lines.forEach((wl, idx) => {
      const pts = (wl.positions || []).map(([c, r]) => `${c * 100 + 50},${r * 100 + 50}`).join(" ");
      const line = document.createElementNS("http://www.w3.org/2000/svg", "polyline");
      line.setAttribute("points", pts);
      line.setAttribute("fill", "none");
      line.setAttribute("stroke", PAYLINE_COLORS[idx % PAYLINE_COLORS.length]);
      line.setAttribute("stroke-width", "5");
      line.setAttribute("stroke-linecap", "round");
      line.setAttribute("stroke-linejoin", "round");
      line.setAttribute("vector-effect", "non-scaling-stroke");
      svg.appendChild(line);
    });
  }

  async function loadPaytable() {
    try {
      const res = await api("/api/games/slots/paytable");
      $("paytable-rows").innerHTML = (res.symbols || [])
        .map((s) => {
          const p = s.payouts || {};
          const unit = s.is_scatter ? "× apuesta" : "× línea";
          return `<div class="pt-row">
            ${symbolSvg(s.id)}
            <span class="pt-name">${escapeHtml(SYMBOL_NAMES[s.id] || s.name)}</span>
            <span class="pt-pay num">${escapeHtml(p["3"] ?? "–")} · ${escapeHtml(p["4"] ?? "–")} · <b>${escapeHtml(p["5"] ?? "–")}</b><small>${unit}</small></span>
          </div>`;
        })
        .join("") + `<div class="pt-legend">3 · 4 · 5 iguales</div>`;
    } catch {
      /* ignorar */
    }
  }

  async function spinSlotsOnce() {
    if (state.slotsBusy) return;
    if (!requireLoginPrompt()) {
      state.autoSpinRemaining = 0;
      updateAutoSpinBtn();
      return;
    }
    const bet = state.slotsBet;
    const turbo = $("slots-turbo").checked;
    const overlay = $("slots-bigwin-overlay");
    const status = $("slots-status-bar");
    const chips = $("slots-winlines-chips");
    const lever = $("btn-slots-spin");

    overlay.classList.add("hidden");
    $("slots-paylines-svg").innerHTML = "";
    chips.innerHTML = "";
    state.slotsBusy = true;
    lever.disabled = true;
    lever.classList.add("pulled");

    try {
      CasinoAudio.chip();
      document.querySelectorAll(".reel").forEach((c) => c.classList.add("spinning"));
      status.textContent = "Girando…";
      const res = await api("/api/games/slots/spin", { method: "POST", body: { bet } });
      const spin = res.spin;

      if (!turbo) {
        for (let col = 0; col < 5; col++) {
          await new Promise((r) => setTimeout(r, 140));
          const colEl = $(`slot-col-${col}`);
          if (colEl) {
            colEl.classList.remove("spinning");
            colEl.innerHTML = spin.reels[col].map((s) => `<div class="reel-cell">${slotCellHtml(s)}</div>`).join("");
          }
          CasinoAudio.reelTick(col);
        }
      }

      const winSet = new Set();
      (spin.winning_lines || []).forEach((wl) => wl.positions.forEach(([c, r]) => winSet.add(`${c},${r}`)));
      const scatterSet = new Set();
      if (spin.scatter_win) spin.scatter_win.positions.forEach(([c, r]) => scatterSet.add(`${c},${r}`));
      renderSlotsBoard(spin.reels, winSet, scatterSet);
      drawWinningPaylinesSvg(spin.winning_lines || []);
      syncBalanceFromServer(res.fichas);

      if (spin.total_payout > 0) {
        status.innerHTML =
          spin.total_payout >= bet
            ? `<b>¡Pagó ${fmtNum(spin.total_payout)} fichas!</b> (${escapeHtml(spin.multiplier)}× tu apuesta)`
            : `Recuperaste <b>${fmtNum(spin.total_payout)}</b> de tus ${fmtNum(bet)} fichas.`;
        status.classList.add("win");
        (spin.winning_lines || []).forEach((wl) => {
          const pill = document.createElement("span");
          pill.className = "winline";
          pill.innerHTML = `${escapeHtml(wl.count)} × ${symbolSvg(wl.symbol || wl.symbol_id || "")} ${escapeHtml(wl.name)} <b>+${fmtNum(Math.round(wl.amount))}</b>`;
          chips.appendChild(pill);
        });
        if (spin.scatter_win) {
          const pill = document.createElement("span");
          pill.className = "winline";
          pill.innerHTML = `${escapeHtml(spin.scatter_win.count)} × ${symbolSvg("BOLT")} rayos <b>+${fmtNum(spin.scatter_win.amount)}</b>`;
          chips.appendChild(pill);
        }
        if (["big_win", "mega_win", "jackpot"].includes(spin.win_tier)) {
          CasinoAudio.bigWin();
          if (window.CasinoFX) CasinoFX.celebrateBig();
          $("slots-bigwin-tier").textContent = { big_win: "¡Premio gordo!", mega_win: "¡Premiazo!", jackpot: "¡Se reventó la máquina!" }[spin.win_tier];
          $("slots-bigwin-amount").textContent = `+${fmtNum(spin.total_payout)}`;
          overlay.classList.remove("hidden");
          setTimeout(() => overlay.classList.add("hidden"), 2600);
        } else {
          CasinoAudio.win();
        }
      } else {
        status.classList.remove("win");
        status.textContent = "Nada esta vez. Otra jalada…";
      }
      loadLedgerAndFeed();
    } catch (err) {
      document.querySelectorAll(".reel").forEach((c) => c.classList.remove("spinning"));
      status.textContent = err.message;
      status.classList.remove("win");
      showToast(err.message, "error");
      state.autoSpinRemaining = 0;
    } finally {
      state.slotsBusy = false;
      lever.disabled = false;
      lever.classList.remove("pulled");
      updateAutoSpinBtn();
    }

    if (state.autoSpinRemaining > 0) {
      state.autoSpinRemaining -= 1;
      updateAutoSpinBtn();
      setTimeout(spinSlotsOnce, 500);
    }
  }

  function updateAutoSpinBtn() {
    $("btn-slots-auto").textContent = state.autoSpinRemaining > 0 ? `Parar (${state.autoSpinRemaining} restantes)` : "5 jaladas seguidas";
  }

  // ==================== DEPORTES ====================
  const SPORT_NAMES = { futbol: "Fútbol", basquetbol: "Básquet", americano: "Americano", combate: "Box" };

  async function loadSportsCatalog() {
    try {
      const res = await api("/api/games/sports/events");
      state.sportsEvents = res.events || [];
      renderSportsEvents();
      renderLobbyFeaturedSports();
    } catch {
      /* ignorar */
    }
  }

  function isMarketSelected(eventId, marketKey) {
    return state.betslip.some((s) => s.event_id === eventId && s.market_key === marketKey);
  }

  function oddBtnHtml(ev, key, m) {
    const sel = isMarketSelected(ev.id, key);
    const per100 = Math.round(100 * Number(m.odds));
    return `<button class="odd ${sel ? "selected" : ""}" data-odd-event="${escapeHtml(ev.id)}" data-odd-market="${escapeHtml(key)}" aria-pressed="${sel}">
      <span class="odd-label">${escapeHtml(m.label)}</span>
      <span class="odd-val num">${Number(m.odds).toFixed(2)}</span>
      <span class="odd-hint">100 → ${fmtNum(per100)}</span>
    </button>`;
  }

  function buildMatchCardHtml(ev) {
    const groups = {};
    Object.entries(ev.markets).forEach(([k, m]) => {
      (groups[m.group || "Otros"] ||= []).push([k, m]);
    });
    const groupHtml = Object.entries(groups)
      .map(([g, list]) => {
        const title = g === "1X2" ? "¿Quién gana?" : g === "Totales" ? "¿Cuántos puntos/goles?" : g;
        return `<div class="market">
          <div class="market-title">${escapeHtml(title)}</div>
          <div class="market-odds cols-${list.length}">${list.map(([k, m]) => oddBtnHtml(ev, k, m)).join("")}</div>
        </div>`;
      })
      .join("");
    return `<article class="match">
      <div class="match-meta"><span>${escapeHtml(SPORT_NAMES[ev.sport] || ev.sport)}</span> · ${escapeHtml(ev.league)} · ${escapeHtml(ev.kickoff)}</div>
      <h3 class="match-teams">${escapeHtml(ev.home_team)} <span class="vs">vs</span> ${escapeHtml(ev.away_team)}</h3>
      ${groupHtml}
    </article>`;
  }

  function renderLobbyFeaturedSports() {
    const featured = state.sportsEvents.filter((e) => e.is_featured).slice(0, 2);
    $("lobby-featured-sports").innerHTML = featured.map(buildMatchCardHtml).join("");
  }

  function renderSportsEvents() {
    const list = state.sportFilter === "all" ? state.sportsEvents : state.sportsEvents.filter((e) => e.sport === state.sportFilter);
    $("sports-events-container").innerHTML = list.length ? list.map(buildMatchCardHtml).join("") : `<p class="fine">No hay partidos de este deporte.</p>`;
  }

  function setSportCategory(cat) {
    state.sportFilter = cat;
    document.querySelectorAll(".cat-pill").forEach((b) => b.classList.toggle("active", b.dataset.cat === cat));
    renderSportsEvents();
  }

  function toggleSelectionInSlip(eventId, marketKey) {
    const ev = state.sportsEvents.find((e) => e.id === eventId);
    if (!ev || !ev.markets[marketKey]) return;
    const m = ev.markets[marketKey];
    const pick = { event_id: ev.id, match: `${ev.home_team} vs ${ev.away_team}`, league: ev.league, market_key: marketKey, label: m.label, odds: m.odds };
    const idx = state.betslip.findIndex((s) => s.event_id === eventId);
    if (idx >= 0) {
      if (state.betslip[idx].market_key === marketKey) state.betslip.splice(idx, 1);
      else state.betslip[idx] = pick; // un solo pronóstico por partido
    } else {
      if (state.betslip.length >= 6) {
        showToast("Máximo 6 partidos por boleto.", "error");
        return;
      }
      state.betslip.push(pick);
    }
    CasinoAudio.chip();
    if (state.currentView !== "sports") switchView("sports");
    refreshSlipAndOdds();
  }

  function refreshSlipAndOdds() {
    renderBetslip();
    renderSportsEvents();
    renderLobbyFeaturedSports();
  }

  function renderBetslip() {
    const n = state.betslip.length;
    $("betslip-count").textContent = String(n);
    $("betslip-count").classList.toggle("hidden", n === 0);
    $("btn-clear-slip").classList.toggle("hidden", n === 0);
    $("betslip").classList.toggle("has-picks", n > 0);
    const mode = $("betslip-mode-indicator");
    const items = $("betslip-items");
    const foot = $("betslip-footer");

    if (n === 0) {
      mode.textContent = "Toca un momio para agregarlo.";
      items.innerHTML = "";
      foot.classList.add("hidden");
      return;
    }
    mode.innerHTML =
      n > 1
        ? `<b>Combinada de ${n}</b> — tienes que atinarle a todos, pero los momios se multiplican.`
        : `<b>Sencilla</b> — agrega otro partido para hacer combinada.`;
    items.innerHTML = state.betslip
      .map(
        (s) => `<div class="slip-pick">
          <div>
            <div class="slip-pick-label">${escapeHtml(s.label)}</div>
            <div class="slip-pick-match">${escapeHtml(s.match)}</div>
          </div>
          <span class="num">${Number(s.odds).toFixed(2)}</span>
          <button class="icon-btn" data-remove-slip="${escapeHtml(s.event_id)}" aria-label="Quitar"><svg class="ico"><use href="#i-x"/></svg></button>
        </div>`
      )
      .join("");
    foot.classList.remove("hidden");
    updateSlipCalculations();
  }

  function updateSlipCalculations() {
    const stake = parseInt($("slip-stake-input").value, 10) || 0;
    const odds = Math.round(state.betslip.reduce((a, s) => a * Number(s.odds), 1) * 100) / 100;
    $("slip-total-odds").textContent = `${odds.toFixed(2)}`;
    $("slip-potential-win").textContent = `${fmtNum(Math.round(stake * odds))} fichas`;
  }

  async function placeSportsBet() {
    if (!requireLoginPrompt()) return;
    if (!state.betslip.length) return;
    const apuesta = parseInt($("slip-stake-input").value, 10) || 0;
    const selecciones = state.betslip.map((s) => ({ event_id: s.event_id, market_key: s.market_key }));
    try {
      const res = await api("/api/games/sports/bet", { method: "POST", body: { apuesta, selecciones } });
      CasinoAudio.chip();
      syncBalanceFromServer(res.fichas);
      state.betslip = [];
      refreshSlipAndOdds();
      showToast(`Boleto apostado. Si aciertas cobras ${fmtNum(res.bet.retorno_potencial)}. Dale a «Jugar partido».`, "success");
      await loadMySportsBets();
      loadLedgerAndFeed();
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  async function loadMySportsBets() {
    if (!state.authenticated) return;
    try {
      const res = await api("/api/games/sports/my-bets");
      state.mySportsBets = res.bets || [];
      renderMySportsBets();
    } catch {
      /* ignorar */
    }
  }

  function renderMySportsBets() {
    const pending = state.mySportsBets.filter((b) => b.estado === "pendiente");
    $("mybets-pending-badge").textContent = String(pending.length);
    $("mybets-pending-badge").classList.toggle("hidden", pending.length === 0);

    $("sidebar-pending-bets").innerHTML = pending.length
      ? pending
          .slice(0, 4)
          .map(
            (b) => `<div class="pending">
            <div class="pending-top"><b>${b.selecciones.length > 1 ? `Combinada de ${b.selecciones.length}` : escapeHtml(b.selecciones[0]?.selection_label || "Sencilla")}</b><span class="num">${fmtNum(b.apuesta)} → ${fmtNum(b.retorno_potencial)}</span></div>
            <button class="btn btn-amber btn-sm btn-block" data-sim-bet="${escapeHtml(b.id)}">Jugar partido</button>
          </div>`
          )
          .join("")
      : `<p class="fine">Nada pendiente.</p>`;

    const main = $("my-sports-bets-list");
    if (!state.mySportsBets.length) {
      main.innerHTML = `<p class="fine">Todavía no apuestas en deportes.</p>`;
      return;
    }
    main.innerHTML = state.mySportsBets
      .map((b) => {
        const legs = (b.resultados || b.selecciones)
          .map((leg) => {
            const tag =
              typeof leg.ganada === "boolean"
                ? `<span class="stamp ${leg.ganada ? "stamp-ok" : "stamp-no"}">${leg.ganada ? "Atinaste" : "Fallaste"}</span>`
                : `<span class="stamp">Por jugar</span>`;
            const marcador = leg.marcador
              ? `<div class="leg-score">Final: <b>${escapeHtml(leg.marcador)}</b>${leg.timeline?.length ? ` · ${leg.timeline.map(escapeHtml).join(" · ")}` : ""}</div>`
              : "";
            return `<li class="leg">
              <div class="leg-row"><div><b>${escapeHtml(leg.selection_label)}</b> <span class="num">@ ${Number(leg.odds).toFixed(2)}</span><div class="leg-match">${escapeHtml(leg.match)}</div></div>${tag}</div>
              ${marcador}
            </li>`;
          })
          .join("");
        const end =
          b.estado === "pendiente"
            ? `<button class="btn btn-amber btn-sm" data-sim-bet="${escapeHtml(b.id)}">Jugar partido</button>`
            : `<span class="ticket-result ${b.premio > 0 ? "pos" : ""}">${b.premio > 0 ? `Cobraste +${fmtNum(b.premio)}` : "Sin premio"}</span>`;
        return `<article class="ticket">
          <div class="ticket-top"><b>${b.tipo === "parlay" ? "Combinada" : "Sencilla"}</b><span>${fmtDate(b.created_at)}</span></div>
          <ul class="legs">${legs}</ul>
          <div class="ticket-bottom"><span>Apostaste <b class="num">${fmtNum(b.apuesta)}</b> · momio <b class="num">${b.momio_total.toFixed(2)}</b> · cobras <b class="num">${fmtNum(b.retorno_potencial)}</b></span>${end}</div>
        </article>`;
      })
      .join("");
  }

  function showSportsTab(tab) {
    document.querySelectorAll("[data-sports-tab]").forEach((x) => x.classList.toggle("active", x.dataset.sportsTab === tab));
    $("sports-panel-markets").classList.toggle("hidden", tab !== "markets");
    $("sports-panel-mybets").classList.toggle("hidden", tab !== "mybets");
    if (tab === "mybets" && state.authenticated) loadMySportsBets();
  }

  async function simulateSportsTicket(betId) {
    try {
      const res = await api(`/api/games/sports/simulate/${encodeURIComponent(betId)}`, { method: "POST" });
      syncBalanceFromServer(res.fichas);
      if (res.estado === "ganada") {
        CasinoAudio.bigWin();
        if (window.CasinoFX) CasinoFX.celebrateBig();
        showToast(`¡Boleto ganador! Cobraste +${fmtNum(res.premio)} fichas.`, "success");
      } else {
        CasinoAudio.lose();
        showToast("No se dio. Mira el marcador en Mis boletos.");
      }
      if (state.currentView !== "sports") switchView("sports");
      showSportsTab("mybets");
      loadLedgerAndFeed();
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  // ==================== CAJA (MERCADO PAGO) ====================
  function updateDailyLimit(usado, max, disponible) {
    $("mp-daily-limit-display").textContent = `Te quedan $${fmtNum(disponible)} de $${fmtNum(max)} MXN hoy`;
    $("mp-limit-bar-fill").style.width = `${max > 0 ? Math.min(100, Math.round((usado / max) * 100)) : 0}%`;
  }

  async function loadMpConfig() {
    try {
      const cfg = await api("/api/pagos/config");
      state.mpConfig = cfg;
      $("mp-rate-display").textContent = `$1 MXN = ${fmtNum(cfg.fichas_por_peso)} fichas`;
      $("lobby-rate").textContent = fmtNum(cfg.fichas_por_peso);
      updateDailyLimit(cfg.usado_hoy_mxn || 0, cfg.max_diario_mxn || 0, cfg.disponible_hoy_mxn || 0);
      $("mp-consent-text").textContent = cfg.leyenda_obligatoria;
      $("mp-mode-badge").classList.toggle("hidden", !cfg.es_modo_prueba);
      $("sidebar-test-badge").classList.toggle("hidden", !cfg.es_modo_prueba);
      $("mp-disabled-alert").classList.toggle("hidden", cfg.compras_habilitadas);
      if (!state.selectedPackagePesos && cfg.paquetes?.length) state.selectedPackagePesos = cfg.paquetes[Math.min(1, cfg.paquetes.length - 1)].pesos;
      renderMpPackages();
      updateMpPayButtonState();
    } catch {
      /* ignorar */
    }
  }

  function renderMpPackages() {
    if (!state.mpConfig?.paquetes) return;
    $("mp-packages-grid").innerHTML = state.mpConfig.paquetes
      .map((pkg) => {
        const sel = state.selectedPackagePesos === pkg.pesos;
        return `<button class="pkg ${sel ? "selected" : ""}" role="radio" aria-checked="${sel}" data-pkg-pesos="${Number(pkg.pesos)}">
          <span class="pkg-price num">$${fmtNum(pkg.pesos)}</span>
          <span class="pkg-chips"><span class="chip-token" aria-hidden="true"></span>${fmtNum(pkg.fichas)} fichas</span>
        </button>`;
      })
      .join("");
  }

  function updateMpPayButtonState() {
    const cfg = state.mpConfig;
    const btn = $("btn-mp-pay");
    if (!cfg) {
      btn.disabled = true;
      return;
    }
    const pkg = (cfg.paquetes || []).find((p) => p.pesos === state.selectedPackagePesos);
    $("mp-selected-summary").innerHTML = pkg
      ? `Pagas <b>$${fmtNum(pkg.pesos)} MXN</b> y recibes <b>${fmtNum(pkg.fichas)} fichas</b>.`
      : "Escoge un paquete.";
    btn.disabled = !(cfg.compras_habilitadas && pkg && $("mp-consent-checkbox").checked);
  }

  async function createMpCheckout() {
    if (!requireLoginPrompt()) return;
    if (!$("mp-consent-checkbox").checked) {
      showToast("Marca la casilla de condiciones (+18).", "error");
      return;
    }
    if (!state.selectedPackagePesos) return;
    const btn = $("btn-mp-pay");
    btn.disabled = true;
    try {
      const res = await api("/api/pagos/crear", { method: "POST", body: { pesos: state.selectedPackagePesos, acepta_terminos: true } });
      window.location.href = res.checkout_url;
    } catch (err) {
      showToast(err.message, "error");
      updateMpPayButtonState();
    }
  }

  async function loadMyPurchases() {
    if (!state.authenticated) return;
    try {
      const res = await api("/api/pagos/mis-compras");
      state.myPurchases = res.compras || [];
      if (state.mpConfig) updateDailyLimit(res.usado_hoy_mxn || 0, state.mpConfig.max_diario_mxn || 0, res.disponible_hoy_mxn || 0);
      renderPurchasesTable();
    } catch {
      /* ignorar */
    }
  }

  function renderPurchasesTable() {
    const tbody = $("mp-purchases-tbody");
    if (!state.authenticated) {
      tbody.innerHTML = `<tr><td colspan="5" class="empty">Entra a tu cuenta para ver tus compras.</td></tr>`;
      return;
    }
    if (!state.myPurchases.length) {
      tbody.innerHTML = `<tr><td colspan="5" class="empty">Todavía no compras fichas.</td></tr>`;
      return;
    }
    tbody.innerHTML = state.myPurchases
      .map((c) => {
        const actions = [];
        if (c.estado === "pendiente" && c.checkout_url) actions.push(`<button class="btn btn-ghost btn-sm" data-copy-mp="${escapeHtml(c.checkout_url)}">Copiar link</button>`);
        if (c.estado !== "devuelta") actions.push(`<button class="btn btn-ghost btn-sm" data-verify-compra="${escapeHtml(c.id)}">Revisar</button>`);
        if (c.estado === "acreditada") {
          const ok = state.fichas >= c.fichas;
          actions.push(
            `<button class="btn btn-amber btn-sm" data-retirar-compra="${escapeHtml(c.id)}" ${ok ? "" : "disabled"} title="${ok ? "Devolver esta compra a tu tarjeta" : `Necesitas ${fmtNum(c.fichas)} fichas para retirarla`}">Retirar $${fmtNum(c.pesos)}</button>`
          );
        }
        return `<tr>
          <td>${fmtDate(c.created_at)}${c.modo === "prueba" ? ' <span class="tag-test">prueba</span>' : ""}</td>
          <td class="num">$${fmtNum(c.pesos)}</td>
          <td class="num">${fmtNum(c.fichas)}</td>
          <td><span class="stamp st-${escapeHtml(c.estado)}">${escapeHtml(COMPRA_ESTADOS[c.estado] || c.estado)}</span></td>
          <td class="r"><div class="row-actions">${actions.join("")}</div></td>
        </tr>`;
      })
      .join("");
  }

  async function withdrawPurchase(compraId) {
    const c = state.myPurchases.find((x) => x.id === compraId);
    if (!c) return;
    const ok = window.confirm(
      `¿Retirar $${fmtNum(c.pesos)} MXN?\n\nSe te quitan ${fmtNum(c.fichas)} fichas y Mercado Pago devuelve el pago a la misma tarjeta. No se puede deshacer.`
    );
    if (!ok) return;
    try {
      const res = await api(`/api/pagos/retirar/${encodeURIComponent(compraId)}`, { method: "POST" });
      syncBalanceFromServer(res.fichas);
      showToast(res.message, "success");
      await Promise.all([loadMyPurchases(), loadLedgerAndFeed()]);
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  async function verifyPurchaseOnServer(compraId, fromReturnBanner = false) {
    const banner = $("mp-return-banner");
    const text = $("mp-return-text");
    const icon = $("mp-return-icon");
    if (fromReturnBanner) {
      banner.classList.remove("hidden", "ok", "bad");
      icon.textContent = "●";
      text.textContent = "Preguntándole a Mercado Pago por tu compra…";
    }
    try {
      const res = await api(`/api/pagos/verificar/${encodeURIComponent(compraId)}`, { method: "POST" });
      syncBalanceFromServer(res.fichas);
      const msg = res.verificacion?.message || `Estado: ${COMPRA_ESTADOS[res.compra.estado] || res.compra.estado}`;
      const estado = res.compra.estado;
      if (fromReturnBanner) {
        if (estado === "acreditada") {
          banner.classList.add("ok");
          icon.textContent = "✓";
          CasinoAudio.bigWin();
          if (window.CasinoFX) CasinoFX.celebrateBig();
        } else if (estado === "rechazada" || estado === "devuelta") {
          banner.classList.add("bad");
          icon.textContent = "!";
        }
        text.textContent = msg;
      } else {
        showToast(msg, estado === "acreditada" ? "success" : "info");
      }
      await Promise.all([loadMyPurchases(), loadMpConfig(), loadLedgerAndFeed()]);
    } catch (err) {
      if (fromReturnBanner) {
        banner.classList.add("bad");
        icon.textContent = "✕";
        text.textContent = err.message;
      } else {
        showToast(err.message, "error");
      }
    }
  }

  // ==================== MOVIMIENTOS Y PIZARRÓN ====================
  async function loadLedgerAndFeed() {
    try {
      const res = await api("/api/ledger");
      const wins = (res.live_feed || []).filter((x) => x.delta > 0 && !["compra_mp", "bienvenida", "bono_escolar"].includes(x.tipo)).slice(0, 8);
      $("lobby-live-feed").innerHTML = wins.length
        ? wins
            .map(
              (w) => `<li><span class="chalk-user">${escapeHtml(w.jugador)}</span><span class="chalk-game">${escapeHtml((LEDGER_LABELS[w.tipo] || w.tipo).split(" · ")[0])}</span><span class="chalk-win num">+${fmtNum(w.delta)}</span></li>`
            )
            .join("")
        : `<li class="chalk-empty">Nadie ha ganado todavía. Sé el primero.</li>`;

      const body = $("personal-ledger-tbody");
      const personal = res.personal || [];
      if (!state.authenticated) {
        body.innerHTML = `<tr><td colspan="5" class="empty">Entra a tu cuenta para ver tus movimientos.</td></tr>`;
      } else if (!personal.length) {
        body.innerHTML = `<tr><td colspan="5" class="empty">Sin movimientos todavía.</td></tr>`;
      } else {
        body.innerHTML = personal
          .map((m) => {
            const pos = m.delta > 0;
            return `<tr>
              <td class="num">#${Number(m.id)}</td>
              <td>${escapeHtml(LEDGER_LABELS[m.tipo] || m.tipo)}</td>
              <td class="muted">${escapeHtml(m.detalle || "")}</td>
              <td class="r num ${pos ? "pos" : "neg"}">${pos ? "+" : "−"}${fmtNum(Math.abs(m.delta))}</td>
              <td class="r num">${fmtNum(m.saldo_despues)}</td>
            </tr>`;
          })
          .join("");
      }
    } catch {
      /* ignorar */
    }
  }

  // ==================== EVENTOS ====================
  function bindEvents() {
    document.querySelectorAll(".nav-item").forEach((btn) => btn.addEventListener("click", () => switchView(btn.dataset.view)));
    $("brand-home").addEventListener("click", () => switchView("lobby"));

    $("btn-sound-toggle").addEventListener("click", (e) => {
      const on = CasinoAudio.toggle();
      e.currentTarget.querySelector("use").setAttribute("href", on ? "#i-sound" : "#i-mute");
      e.currentTarget.setAttribute("aria-label", on ? "Sonido encendido" : "Sonido apagado");
    });
    $("btn-free-bonus").addEventListener("click", claimFreeSchoolBonus);

    $("btn-open-login").addEventListener("click", () => openAuthModal("login"));
    $("btn-open-register").addEventListener("click", () => openAuthModal("register"));
    $("btn-close-auth").addEventListener("click", closeAuthModal);
    $("auth-modal").addEventListener("click", (e) => {
      if (e.target.id === "auth-modal") closeAuthModal();
    });
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") closeAuthModal();
    });
    $("tab-auth-login").addEventListener("click", () => openAuthModal("login"));
    $("tab-auth-register").addEventListener("click", () => openAuthModal("register"));
    $("auth-form").addEventListener("submit", handleAuthSubmit);
    $("btn-logout").addEventListener("click", handleLogout);

    // Blackjack
    $("btn-bj-deal").addEventListener("click", startBlackjack);
    $("btn-bj-hit").addEventListener("click", () => sendBlackjackAction("hit"));
    $("btn-bj-stand").addEventListener("click", () => sendBlackjackAction("stand"));
    $("btn-bj-double").addEventListener("click", () => sendBlackjackAction("double"));
    document.querySelectorAll("[data-bj-add]").forEach((b) =>
      b.addEventListener("click", () => {
        CasinoAudio.chip();
        setBjBet(state.bjBet + Number(b.dataset.bjAdd));
      })
    );
    document.querySelectorAll("[data-bj-mult]").forEach((b) =>
      b.addEventListener("click", () => {
        const m = b.dataset.bjMult;
        setBjBet(m === "clear" ? 0 : state.bjBet * Number(m));
      })
    );

    // Tragamonedas
    $("btn-slots-spin").addEventListener("click", () => {
      state.autoSpinRemaining = 0;
      spinSlotsOnce();
    });
    $("btn-slots-auto").addEventListener("click", () => {
      if (state.autoSpinRemaining > 0) {
        state.autoSpinRemaining = 0;
        updateAutoSpinBtn();
      } else {
        state.autoSpinRemaining = 4;
        spinSlotsOnce();
      }
    });
    document.querySelectorAll("[data-slot-set]").forEach((b) =>
      b.addEventListener("click", () => {
        CasinoAudio.chip();
        setSlotsBet(Number(b.dataset.slotSet));
      })
    );

    // Deportes
    document.querySelectorAll("[data-sports-tab]").forEach((btn) => btn.addEventListener("click", () => showSportsTab(btn.dataset.sportsTab)));
    document.querySelectorAll(".cat-pill").forEach((btn) => btn.addEventListener("click", () => setSportCategory(btn.dataset.cat)));
    $("btn-clear-slip").addEventListener("click", () => {
      state.betslip = [];
      refreshSlipAndOdds();
    });
    $("slip-stake-input").addEventListener("input", updateSlipCalculations);
    document.querySelectorAll("[data-slip-set]").forEach((b) =>
      b.addEventListener("click", () => {
        $("slip-stake-input").value = b.dataset.slipSet;
        updateSlipCalculations();
      })
    );
    $("btn-place-sports-bet").addEventListener("click", placeSportsBet);

    // Caja
    $("mp-consent-checkbox").addEventListener("change", updateMpPayButtonState);
    $("btn-mp-pay").addEventListener("click", createMpCheckout);
    $("btn-refresh-purchases").addEventListener("click", loadMyPurchases);
    $("btn-refresh-ledger").addEventListener("click", loadLedgerAndFeed);
    $("mp-return-close").addEventListener("click", () => $("mp-return-banner").classList.add("hidden"));

    // Delegación para elementos dinámicos
    document.body.addEventListener("click", (ev) => {
      const t = ev.target;
      const goto = t.closest("[data-goto-view]");
      if (goto) return switchView(goto.dataset.gotoView);
      const odd = t.closest("[data-odd-event]");
      if (odd) return toggleSelectionInSlip(odd.dataset.oddEvent, odd.dataset.oddMarket);
      const rem = t.closest("[data-remove-slip]");
      if (rem) {
        state.betslip = state.betslip.filter((s) => s.event_id !== rem.dataset.removeSlip);
        return refreshSlipAndOdds();
      }
      const sim = t.closest("[data-sim-bet]");
      if (sim) return simulateSportsTicket(sim.dataset.simBet);
      const pkg = t.closest("[data-pkg-pesos]");
      if (pkg) {
        state.selectedPackagePesos = parseInt(pkg.dataset.pkgPesos, 10);
        CasinoAudio.chip();
        renderMpPackages();
        return updateMpPayButtonState();
      }
      const ver = t.closest("[data-verify-compra]");
      if (ver) return verifyPurchaseOnServer(ver.dataset.verifyCompra, false);
      const ret = t.closest("[data-retirar-compra]");
      if (ret) return withdrawPurchase(ret.dataset.retirarCompra);
      const copy = t.closest("[data-copy-mp]");
      if (copy) {
        navigator.clipboard
          .writeText(copy.dataset.copyMp)
          .then(() => showToast("Link copiado. Ábrelo en incógnito con tu comprador de prueba.", "success"))
          .catch(() => showToast("No se pudo copiar.", "error"));
      }
    });
  }

  // ==================== ARRANQUE ====================
  async function bootstrap() {
    renderSlotsBoard(DEFAULT_SLOT_REELS);
    renderBlackjackHand(null);
    setBjBet(100);
    setSlotsBet(90);
    bindEvents();

    try {
      const me = await api("/api/auth/me");
      state.authenticated = Boolean(me.authenticated);
      state.user = me.user;
    } catch {
      /* ignorar */
    }
    renderAuthHeader();

    await Promise.all([loadSportsCatalog(), loadMpConfig(), loadLedgerAndFeed(), loadPaytable()]);
    if (state.authenticated) await Promise.all([loadActiveBlackjack(), loadMySportsBets(), loadMyPurchases()]);

    const params = new URLSearchParams(window.location.search);
    const returned = params.get("compra_id");
    if (returned) {
      window.history.replaceState({}, document.title, window.location.pathname);
      switchView("comprar");
      if (state.authenticated) await verifyPurchaseOnServer(returned, true);
      else {
        showToast("Entra a tu cuenta para revisar tu compra.");
        openAuthModal("login");
      }
    }
  }

  document.addEventListener("DOMContentLoaded", bootstrap);
})();
