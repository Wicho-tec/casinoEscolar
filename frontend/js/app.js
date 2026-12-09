/* ============================================================================
   ROYAL STAKE MX - Controlador Reactivo Pro (Stake / Rollbit / Bet365 UX)
   Seguridad: El cliente NUNCA guarda saldo en localStorage ni calcula premios/pagos.
   Toda verdad proviene exclusivamente del servidor FastAPI + SQLite.
   ============================================================================ */

(function () {
  const state = {
    authenticated: false,
    user: null,
    fichas: 0,
    currentView: "lobby",
    authMode: "login",
    bjHand: null,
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
    bienvenida: "🎁 Bono Bienvenida VIP",
    bono_escolar: "🎁 Recarga Escolar",
    compra_mp: "💳 Bóveda Mercado Pago",
    contracargo_mp: "⚠️ Reverso / Devolución MP",
    blackjack_apuesta: "🃏 Mano Blackjack VIP",
    blackjack_premio: "🃏 Premio Blackjack 3:2",
    slots_giro: "🎰 Giro Cyber Olympus",
    slots_premio: "⚡ Premio Cyber Olympus",
    deportes_apuesta: "⚽ Boleto Sportsbook",
    deportes_premio: "🏆 Boleto Ganador",
  };

  // Colores oficiales inspirados en cada club/atleta para escudos vectoriales
  const TEAM_CREST_COLORS = {
    AME: ["#facc15", "#1e3a8a", "#0f172a"],
    CAZ: ["#2563eb", "#ef4444", "#ffffff"],
    MTY: ["#1e40af", "#f8fafc", "#ffffff"],
    TIG: ["#f59e0b", "#1d4ed8", "#0f172a"],
    GDL: ["#dc2626", "#f8fafc", "#ffffff"],
    PUM: ["#ca8a04", "#1e3a8a", "#ffffff"],
    RMA: ["#f8fafc", "#eab308", "#0f172a"],
    MCI: ["#38bdf8", "#0c4a6e", "#031525"],
    FCB: ["#991b1b", "#1d4ed8", "#facc15"],
    BAY: ["#dc2626", "#1e3a8a", "#ffffff"],
    LAL: ["#7e22ce", "#facc15", "#ffffff"],
    BOS: ["#15803d", "#dcfce7", "#ffffff"],
    GSW: ["#1d4ed8", "#facc15", "#ffffff"],
    DEN: ["#1e3a8a", "#fbbf24", "#ffffff"],
    KC: ["#dc2626", "#facc15", "#ffffff"],
    BUF: ["#1d4ed8", "#ef4444", "#ffffff"],
    CAN: ["#059669", "#eab308", "#ffffff"],
    BEN: ["#1e293b", "#ef4444", "#ffffff"],
  };

  const PAYLINE_COLORS = [
    "#00e701",
    "#ffbe0b",
    "#38bdf8",
    "#f72585",
    "#a855f7",
    "#fb923c",
    "#2dd4bf",
    "#f43f5e",
    "#eab308",
  ];

  // ==================== UTILIDADES ====================
  function fmtNum(n) {
    return Number(n || 0).toLocaleString("es-MX");
  }

  function fmtDate(iso) {
    if (!iso) return "-";
    try {
      return new Date(iso).toLocaleString("es-MX", {
        day: "2-digit",
        month: "short",
        hour: "2-digit",
        minute: "2-digit",
      });
    } catch {
      return iso;
    }
  }

  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function chipHtml(size = "chip-xs") {
    return `<span class="chip-token ${size}" aria-hidden="true"></span>`;
  }

  function crestHtml(code, extraClass = "") {
    const c = TEAM_CREST_COLORS[code] || ["#1e293b", "#38bdf8", "#ffffff"];
    const style = `background:linear-gradient(135deg, ${c[0]} 0%, ${c[1]} 100%);color:${c[2]};`;
    return `<span class="team-crest ${extraClass}" style="${style}">${escapeHtml(code)}</span>`;
  }

  function showToast(msg, type = "info") {
    const container = document.getElementById("toast-container");
    const el = document.createElement("div");
    el.className = `toast ${type === "success" ? "toast-success" : type === "error" ? "toast-error" : ""}`;
    el.style.cursor = "pointer";
    el.title = "Clic para cerrar";
    el.textContent = msg;
    el.addEventListener("click", () => el.remove());
    container.appendChild(el);
    setTimeout(() => {
      el.style.opacity = "0";
      setTimeout(() => el.remove(), 220);
    }, 3200);
  }

  async function api(path, options = {}) {
    const opts = {
      method: options.method || "GET",
      headers: {
        Accept: "application/json",
        ...(options.body ? { "Content-Type": "application/json" } : {}),
      },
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
      const errMsg = data.detail || `Error HTTP ${resp.status}`;
      const err = new Error(typeof errMsg === "string" ? errMsg : JSON.stringify(errMsg));
      err.status = resp.status;
      throw err;
    }
    return data;
  }

  // ==================== SALDO Y AUTENTICACIÓN ====================
  function syncBalanceFromServer(fichas) {
    state.fichas = Number(fichas || 0);
    document.getElementById("header-balance").textContent = fmtNum(state.fichas);
    const bonusBtn = document.getElementById("btn-free-bonus");
    bonusBtn.classList.toggle("hidden", !(state.authenticated && state.fichas < 100));
  }

  function renderAuthHeader() {
    const guestEl = document.getElementById("guest-actions");
    const userEl = document.getElementById("user-actions");
    const unameEl = document.getElementById("header-username");

    if (state.authenticated && state.user) {
      guestEl.classList.add("hidden");
      userEl.classList.remove("hidden");
      unameEl.textContent = state.user.username;
      syncBalanceFromServer(state.user.fichas);
    } else {
      guestEl.classList.remove("hidden");
      userEl.classList.add("hidden");
      syncBalanceFromServer(0);
    }
  }

  function requireLoginPrompt() {
    if (!state.authenticated) {
      openAuthModal("register");
      showToast("Crea tu cuenta VIP escolar gratis (+1,000 fichas) para jugar.", "info");
      return false;
    }
    return true;
  }

  // ==================== NAVEGACIÓN DE VISTAS ====================
  function switchView(viewName, extra = {}) {
    state.currentView = viewName;
    document.querySelectorAll(".view-section").forEach((sec) => {
      sec.classList.toggle("active", sec.id === `view-${viewName}`);
    });
    document.querySelectorAll(".nav-item").forEach((btn) => {
      const matchesView = btn.dataset.view === viewName;
      const matchesSport =
        !btn.dataset.sportFilter || btn.dataset.sportFilter === (extra.sportFilter || state.sportFilter);
      btn.classList.toggle("active", matchesView && (viewName !== "sports" || matchesSport));
    });

    document.getElementById("pill-casino").classList.toggle("active", viewName !== "sports");
    document.getElementById("pill-sports").classList.toggle("active", viewName === "sports");

    if (viewName === "sports") {
      if (extra.sportFilter) setSportCategory(extra.sportFilter);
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

  // ==================== MODAL AUTH ====================
  function openAuthModal(mode = "login") {
    state.authMode = mode;
    const modal = document.getElementById("auth-modal");
    const title = document.getElementById("auth-modal-title");
    const submitBtn = document.getElementById("btn-auth-submit");
    document.getElementById("auth-error").classList.add("hidden");

    document.getElementById("tab-auth-login").classList.toggle("active", mode === "login");
    document.getElementById("tab-auth-register").classList.toggle("active", mode === "register");

    if (mode === "register") {
      title.textContent = "Crear Cuenta VIP (+1,000 Fichas)";
      submitBtn.textContent = "Registrarme y Recibir 1,000 Fichas";
    } else {
      title.textContent = "Iniciar Sesión VIP";
      submitBtn.textContent = "Entrar al Casino";
    }
    modal.classList.remove("hidden");
    setTimeout(() => document.getElementById("auth-username").focus(), 60);
  }

  function closeAuthModal() {
    document.getElementById("auth-modal").classList.add("hidden");
  }

  async function handleAuthSubmit(ev) {
    ev.preventDefault();
    const username = document.getElementById("auth-username").value.trim();
    const password = document.getElementById("auth-password").value;
    const errEl = document.getElementById("auth-error");
    errEl.classList.add("hidden");

    const endpoint = state.authMode === "register" ? "/api/auth/register" : "/api/auth/login";
    try {
      const res = await api(endpoint, { method: "POST", body: { username, password } });
      state.authenticated = true;
      state.user = res.user;
      renderAuthHeader();
      closeAuthModal();
      CasinoAudio.win();
      if (state.authMode === "register" && window.CasinoFX) {
        CasinoFX.celebrateSmall();
      }
      showToast(
        state.authMode === "register"
          ? `¡Bienvenido ${res.user.username}! Recibiste ${fmtNum(res.user.fichas)} fichas de regalo.`
          : `¡Bienvenido de vuelta, ${res.user.username}!`,
        "success"
      );
      await Promise.all([
        loadActiveBlackjack(),
        loadMySportsBets(),
        loadMpConfig(),
        loadMyPurchases(),
        loadLedgerAndFeed(),
      ]);
    } catch (err) {
      errEl.textContent = err.message;
      errEl.classList.remove("hidden");
    }
  }

  async function handleLogout() {
    try {
      await api("/api/auth/logout", { method: "POST" });
    } catch {
      /* ignore */
    }
    state.authenticated = false;
    state.user = null;
    state.bjHand = null;
    state.mySportsBets = [];
    state.myPurchases = [];
    renderAuthHeader();
    renderBlackjackHand(null);
    renderMySportsBets();
    renderPurchasesTable();
    loadLedgerAndFeed();
    showToast("Sesión finalizada.");
  }

  async function claimFreeSchoolBonus() {
    if (!requireLoginPrompt()) return;
    try {
      const res = await api("/api/auth/bono-gratis", { method: "POST" });
      syncBalanceFromServer(res.fichas);
      CasinoAudio.win();
      if (window.CasinoFX) CasinoFX.celebrateSmall();
      showToast(res.message, "success");
      loadLedgerAndFeed();
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  // ==================== TICKER EN VIVO (ESTILO ROLLBIT / ROOBET) ====================
  function renderLiveTicker(serverFeed = []) {
    const track = document.getElementById("live-wins-marquee");
    if (!track) return;

    const showcaseItems = [
      { user: "ma***mx", game: "Cyber Olympus", win: "+2,250", gold: true, view: "slots" },
      { user: "ro***21", game: "Blackjack VIP", win: "+500 (3:2)", gold: false, view: "blackjack" },
      { user: "ca***99", game: "Parlay Liga MX", win: "+1,420", gold: true, view: "sports" },
      { user: "lu***07", game: "Cyber Olympus", win: "+680", gold: false, view: "slots" },
      { user: "fe***cd", game: "Blackjack VIP", win: "+400", gold: false, view: "blackjack" },
      { user: "da***un", game: "NBA + UCL Parlay", win: "+960", gold: false, view: "sports" },
    ];

    const realWins = (serverFeed || [])
      .filter((x) => x.delta > 0)
      .slice(0, 6)
      .map((x) => ({
        user: x.jugador,
        game: (LEDGER_LABELS[x.tipo] || x.tipo).replace(/^[^\s]+\s/, ""),
        win: `+${fmtNum(x.delta)}`,
        gold: x.delta >= 400,
        view: x.tipo.includes("blackjack")
          ? "blackjack"
          : x.tipo.includes("slots")
          ? "slots"
          : "sports",
      }));

    const combined = [...realWins, ...showcaseItems];
    // Duplicamos la tira para animación continua 0% -> -50% sin saltos
    const fullStrip = [...combined, ...combined];

    track.innerHTML = fullStrip
      .map(
        (it) => `
        <div class="ticker-pill" data-goto-view="${escapeHtml(it.view)}">
          <span class="ticker-user">${escapeHtml(it.user)}</span>
          <span class="ticker-game">${escapeHtml(it.game)}</span>
          <span class="ticker-win ${it.gold ? "gold" : ""}">${escapeHtml(it.win)}</span>
          ${chipHtml()}
        </div>
      `
      )
      .join("");
  }

  // ==================== 1. BLACKJACK VIP ====================
  function createCardElement(card) {
    const div = document.createElement("div");
    if (card.hidden || card.rank === "?") {
      div.className = "playing-card card-hidden";
      div.innerHTML = `<span>❖</span>`;
      return div;
    }
    const isRed = card.suit === "♥" || card.suit === "♦";
    div.className = `playing-card ${isRed ? "red-suit" : ""}`;
    div.innerHTML = `
      <div class="card-corner">${escapeHtml(card.rank)}${escapeHtml(card.suit)}</div>
      <div class="card-center-suit">${escapeHtml(card.suit)}</div>
      <div class="card-corner card-corner-bot">${escapeHtml(card.rank)}${escapeHtml(card.suit)}</div>
    `;
    return div;
  }

  function renderBlackjackHand(hand) {
    state.bjHand = hand;
    const dZone = document.getElementById("bj-dealer-cards");
    const pZone = document.getElementById("bj-player-cards");
    const dScore = document.getElementById("bj-dealer-score");
    const pScore = document.getElementById("bj-player-score");
    const stakePill = document.getElementById("bj-active-stake-pill");
    const banner = document.getElementById("bj-result-banner");

    const btnDeal = document.getElementById("btn-bj-deal");
    const btnHit = document.getElementById("btn-bj-hit");
    const btnStand = document.getElementById("btn-bj-stand");
    const btnDouble = document.getElementById("btn-bj-double");

    if (!hand) {
      dZone.innerHTML = `<div class="card-placeholder">Presiona «Repartir Mano» para comenzar</div>`;
      pZone.innerHTML = `<div class="card-placeholder">Tus cartas aparecerán aquí</div>`;
      dScore.textContent = "-";
      pScore.textContent = "-";
      stakePill.classList.add("hidden");
      banner.classList.add("hidden");
      btnDeal.disabled = false;
      btnHit.disabled = true;
      btnStand.disabled = true;
      btnDouble.disabled = true;
      return;
    }

    dZone.innerHTML = "";
    hand.dealer_cards.forEach((c) => dZone.appendChild(createCardElement(c)));

    pZone.innerHTML = "";
    hand.player_cards.forEach((c) => pZone.appendChild(createCardElement(c)));

    dScore.textContent =
      hand.status === "playing" ? `${hand.dealer_score} + ?` : String(hand.dealer_score);
    pScore.textContent =
      hand.player_soft && hand.player_score <= 21
        ? `Suave ${hand.player_score}`
        : String(hand.player_score);

    stakePill.textContent = `En mesa: ${fmtNum(hand.effective_bet)} Fichas`;
    stakePill.classList.remove("hidden");

    const isPlaying = hand.status === "playing";
    btnDeal.disabled = isPlaying;
    btnHit.disabled = !isPlaying;
    btnStand.disabled = !isPlaying;
    btnDouble.disabled = !(isPlaying && hand.can_double && state.fichas >= hand.bet);

    if (!isPlaying) {
      banner.classList.remove("hidden", "win", "lose", "push");
      const labels = {
        player_blackjack: `¡BLACKJACK IMPERIAL 3:2! +${fmtNum(hand.payout)} Fichas`,
        player_win: `¡GANASTE LA MANO! +${fmtNum(hand.payout)} Fichas`,
        dealer_bust: `¡CRUPIER SE PASÓ! +${fmtNum(hand.payout)} Fichas`,
        push: `EMPATE (PUSH) · Regresan ${fmtNum(hand.payout)} Fichas`,
        player_bust: `TE PASASTE DE 21 (-${fmtNum(hand.effective_bet)} Fichas)`,
        dealer_win: `GANA EL CRUPIER (-${fmtNum(hand.effective_bet)} Fichas)`,
      };
      banner.textContent = labels[hand.status] || hand.status;
      if (hand.payout > hand.effective_bet) {
        banner.classList.add("win");
      } else if (hand.status === "push") {
        banner.classList.add("push");
      } else {
        banner.classList.add("lose");
      }
    } else {
      banner.classList.add("hidden");
    }
  }

  async function loadActiveBlackjack() {
    if (!state.authenticated) return;
    try {
      const res = await api("/api/games/blackjack/active");
      syncBalanceFromServer(res.fichas);
      if (res.active && res.hand) renderBlackjackHand(res.hand);
    } catch {
      /* ignore */
    }
  }

  async function startBlackjack() {
    if (!requireLoginPrompt()) return;
    const bet = parseInt(document.getElementById("bj-bet-input").value, 10) || 0;
    try {
      CasinoAudio.chip();
      const res = await api("/api/games/blackjack/start", { method: "POST", body: { bet } });
      CasinoAudio.card();
      syncBalanceFromServer(res.fichas);
      renderBlackjackHand(res.hand);
      if (res.hand.status !== "playing") {
        if (res.hand.payout > res.hand.effective_bet) {
          CasinoAudio.bigWin();
          if (window.CasinoFX) CasinoFX.celebrateBig();
        } else if (res.hand.payout === 0) {
          CasinoAudio.lose();
        }
        loadLedgerAndFeed();
      }
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  async function sendBlackjackAction(action) {
    if (!state.bjHand || state.bjHand.status !== "playing") return;
    try {
      CasinoAudio.card();
      const res = await api("/api/games/blackjack/action", {
        method: "POST",
        body: { hand_id: state.bjHand.hand_id, action },
      });
      syncBalanceFromServer(res.fichas);
      renderBlackjackHand(res.hand);
      if (res.hand.status !== "playing") {
        if (res.hand.payout > res.hand.effective_bet) {
          CasinoAudio.win();
          if (window.CasinoFX) CasinoFX.celebrateSmall();
        } else if (res.hand.payout === 0) {
          CasinoAudio.lose();
        }
        loadLedgerAndFeed();
      }
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  // ==================== 2. TRAGAPERRAS 5x3 CON LÁSERES SVG ====================
  const DEFAULT_SLOT_REELS = [
    [
      { id: "DIAMOND", emoji: "💎", name: "Diamante Wild" },
      { id: "CHERRY", emoji: "🍒", name: "Cereza Neon" },
      { id: "BELL", emoji: "🔔", name: "Campana Real" },
    ],
    [
      { id: "SEVEN", emoji: "7️⃣", name: "Siete de Oro" },
      { id: "DIAMOND", emoji: "💎", name: "Diamante Wild" },
      { id: "CLOVER", emoji: "🍀", name: "Trébol Esmeralda" },
    ],
    [
      { id: "CROWN", emoji: "👑", name: "Corona Imperial" },
      { id: "DIAMOND", emoji: "💎", name: "Diamante Wild" },
      { id: "BOLT", emoji: "⚡", name: "Rayo Scatter" },
    ],
    [
      { id: "BELL", emoji: "🔔", name: "Campana Real" },
      { id: "SEVEN", emoji: "7️⃣", name: "Siete de Oro" },
      { id: "CHERRY", emoji: "🍒", name: "Cereza Neon" },
    ],
    [
      { id: "CLOVER", emoji: "🍀", name: "Trébol Esmeralda" },
      { id: "CROWN", emoji: "👑", name: "Corona Imperial" },
      { id: "DIAMOND", emoji: "💎", name: "Diamante Wild" },
    ],
  ];

  function clearPaylinesSvg() {
    const svg = document.getElementById("slots-paylines-svg");
    if (svg) svg.innerHTML = "";
  }

  function drawWinningPaylinesSvg(winningLines = []) {
    const svg = document.getElementById("slots-paylines-svg");
    if (!svg) return;
    svg.innerHTML = "";

    winningLines.forEach((wl, idx) => {
      const color = PAYLINE_COLORS[idx % PAYLINE_COLORS.length];
      const pts = (wl.positions || []).map(([col, row]) => `${col * 100 + 50},${row * 100 + 50}`);
      if (pts.length >= 2) {
        const glow = document.createElementNS("http://www.w3.org/2000/svg", "polyline");
        glow.setAttribute("points", pts.join(" "));
        glow.setAttribute("fill", "none");
        glow.setAttribute("stroke", color);
        glow.setAttribute("stroke-width", "8");
        glow.setAttribute("stroke-linecap", "round");
        glow.setAttribute("stroke-linejoin", "round");
        glow.setAttribute("opacity", "0.28");
        svg.appendChild(glow);

        const line = document.createElementNS("http://www.w3.org/2000/svg", "polyline");
        line.setAttribute("points", pts.join(" "));
        line.setAttribute("fill", "none");
        line.setAttribute("stroke", color);
        line.setAttribute("stroke-width", "3.2");
        line.setAttribute("stroke-linecap", "round");
        line.setAttribute("stroke-linejoin", "round");
        svg.appendChild(line);

        (wl.positions || []).forEach(([col, row]) => {
          const dot = document.createElementNS("http://www.w3.org/2000/svg", "circle");
          dot.setAttribute("cx", String(col * 100 + 50));
          dot.setAttribute("cy", String(row * 100 + 50));
          dot.setAttribute("r", "5");
          dot.setAttribute("fill", "#ffffff");
          dot.setAttribute("stroke", color);
          dot.setAttribute("stroke-width", "2.5");
          svg.appendChild(dot);
        });
      }
    });
  }

  function renderSlotsBoard(reels, winCoords = new Set(), scatterCoords = new Set()) {
    const grid = document.getElementById("slots-grid");
    grid.innerHTML = "";
    for (let col = 0; col < 5; col++) {
      const colEl = document.createElement("div");
      colEl.className = "slot-reel-col";
      colEl.id = `slot-col-${col}`;
      for (let row = 0; row < 3; row++) {
        const sym = reels[col][row];
        const key = `${col},${row}`;
        const cell = document.createElement("div");
        let cls = `slot-cell sym-${sym.id || ""}`;
        if (winCoords.has(key)) cls += " cell-winner";
        if (scatterCoords.has(key)) cls += " cell-scatter";
        cell.className = cls;
        cell.innerHTML = `<span>${sym.emoji}</span><small>${escapeHtml(sym.name)}</small>`;
        colEl.appendChild(cell);
      }
      grid.appendChild(colEl);
    }
  }

  async function spinSlotsOnce() {
    if (state.slotsBusy) return;
    if (!requireLoginPrompt()) {
      state.autoSpinRemaining = 0;
      updateAutoSpinBtn();
      return;
    }

    const bet = parseInt(document.getElementById("slots-bet-input").value, 10) || 0;
    const isTurbo = document.getElementById("slots-turbo").checked;
    const overlay = document.getElementById("slots-bigwin-overlay");
    const statusBar = document.getElementById("slots-status-bar");
    const chipsBox = document.getElementById("slots-winlines-chips");

    overlay.classList.add("hidden");
    clearPaylinesSvg();
    chipsBox.innerHTML = "";
    state.slotsBusy = true;
    document.getElementById("btn-slots-spin").disabled = true;

    try {
      CasinoAudio.chip();
      document.querySelectorAll(".slot-reel-col").forEach((c) => c.classList.add("spinning"));
      statusBar.innerHTML = `<span>Sincronizando giro criptográfico en servidor...</span>`;

      const res = await api("/api/games/slots/spin", { method: "POST", body: { bet } });
      const spin = res.spin;

      if (!isTurbo) {
        for (let col = 0; col < 5; col++) {
          await new Promise((r) => setTimeout(r, 110));
          const colEl = document.getElementById(`slot-col-${col}`);
          if (colEl) {
            colEl.classList.remove("spinning");
            colEl.innerHTML = "";
            for (let row = 0; row < 3; row++) {
              const sym = spin.reels[col][row];
              const cell = document.createElement("div");
              cell.className = `slot-cell sym-${sym.id || ""}`;
              cell.innerHTML = `<span>${sym.emoji}</span><small>${escapeHtml(sym.name)}</small>`;
              colEl.appendChild(cell);
            }
          }
          CasinoAudio.reelTick(col);
        }
      }

      const winSet = new Set();
      (spin.winning_lines || []).forEach((wl) => {
        wl.positions.forEach(([c, r]) => winSet.add(`${c},${r}`));
      });
      const scatterSet = new Set();
      if (spin.scatter_win) {
        spin.scatter_win.positions.forEach(([c, r]) => scatterSet.add(`${c},${r}`));
      }

      renderSlotsBoard(spin.reels, winSet, scatterSet);
      drawWinningPaylinesSvg(spin.winning_lines || []);
      syncBalanceFromServer(res.fichas);

      if (spin.total_payout > 0) {
        statusBar.innerHTML = `<strong style="color:var(--stake-green)">¡PREMIO DE +${fmtNum(spin.total_payout)} FICHAS (${spin.multiplier}×)!</strong>`;
        (spin.winning_lines || []).forEach((wl) => {
          const pill = document.createElement("span");
          pill.className = "winline-pill";
          pill.textContent = `${wl.name}: ${wl.count}× ${wl.emoji} (+${fmtNum(Math.round(wl.amount))})`;
          chipsBox.appendChild(pill);
        });
        if (spin.scatter_win) {
          const pill = document.createElement("span");
          pill.className = "winline-pill";
          pill.textContent = `⚡ ${spin.scatter_win.count} Scatters (+${fmtNum(spin.scatter_win.amount)})`;
          chipsBox.appendChild(pill);
        }

        if (["big_win", "mega_win", "jackpot"].includes(spin.win_tier)) {
          CasinoAudio.bigWin();
          if (window.CasinoFX) CasinoFX.celebrateBig();
          const tierNames = {
            big_win: "🔥 ¡GRAN PREMIO!",
            mega_win: "⚡ ¡MEGA PREMIO!",
            jackpot: "👑 ¡JACKPOT OLYMPUS!",
          };
          document.getElementById("slots-bigwin-tier").textContent = tierNames[spin.win_tier];
          document.getElementById("slots-bigwin-amount").textContent = `+${fmtNum(spin.total_payout)} Fichas`;
          overlay.classList.remove("hidden");
          setTimeout(() => overlay.classList.add("hidden"), 2500);
        } else {
          CasinoAudio.win();
          if (spin.total_payout >= bet && window.CasinoFX) CasinoFX.celebrateSmall();
        }
      } else {
        statusBar.innerHTML = `<span>Sin línea ganadora en esta ronda. ¡Vuelve a girar!</span>`;
      }
      loadLedgerAndFeed();
    } catch (err) {
      document.querySelectorAll(".slot-reel-col").forEach((c) => c.classList.remove("spinning"));
      statusBar.innerHTML = `<span style="color:var(--accent-danger)">${escapeHtml(err.message)}</span>`;
      showToast(err.message, "error");
      state.autoSpinRemaining = 0;
    } finally {
      state.slotsBusy = false;
      document.getElementById("btn-slots-spin").disabled = false;
      updateAutoSpinBtn();
    }

    if (state.autoSpinRemaining > 0) {
      state.autoSpinRemaining -= 1;
      updateAutoSpinBtn();
      setTimeout(() => spinSlotsOnce(), 450);
    }
  }

  function updateAutoSpinBtn() {
    const btn = document.getElementById("btn-slots-auto");
    btn.textContent =
      state.autoSpinRemaining > 0
        ? `⏹ Detener Auto (${state.autoSpinRemaining} restantes)`
        : "Auto-Giro (5 Rondas)";
  }

  // ==================== 3. SPORTSBOOK PRO & MATCH TRACKER ====================
  function updateStadiumTracker(ev) {
    if (!ev) return;
    document.getElementById("tracker-league").textContent = `${ev.league} · ${ev.kickoff}`;
    document.getElementById("tracker-home-name").textContent = ev.home_team;
    document.getElementById("tracker-away-name").textContent = ev.away_team;

    const hc = TEAM_CREST_COLORS[ev.home_short] || ["#1e293b", "#38bdf8", "#fff"];
    const ac = TEAM_CREST_COLORS[ev.away_short] || ["#1e293b", "#ef4444", "#fff"];
    const hEl = document.getElementById("tracker-home-crest");
    const aEl = document.getElementById("tracker-away-crest");
    hEl.textContent = ev.home_short;
    hEl.style.cssText = `background:linear-gradient(135deg,${hc[0]},${hc[1]});color:${hc[2]};`;
    aEl.textContent = ev.away_short;
    aEl.style.cssText = `background:linear-gradient(135deg,${ac[0]},${ac[1]});color:${ac[2]};`;
  }

  async function loadSportsCatalog() {
    try {
      const res = await api("/api/games/sports/events");
      state.sportsEvents = res.events || [];
      if (state.sportsEvents.length > 0) updateStadiumTracker(state.sportsEvents[0]);
      renderSportsEvents();
      renderLobbyFeaturedSports();
    } catch {
      /* ignore */
    }
  }

  function isMarketSelected(eventId, marketKey) {
    return state.betslip.some((s) => s.event_id === eventId && s.market_key === marketKey);
  }

  function buildMatchCardHtml(ev) {
    const marketButtons = Object.entries(ev.markets)
      .map(([mKey, m]) => {
        const selClass = isMarketSelected(ev.id, mKey) ? "selected" : "";
        return `
          <button class="odd-btn ${selClass}"
            data-odd-event="${escapeHtml(ev.id)}"
            data-odd-market="${escapeHtml(mKey)}">
            <span class="odd-label">${escapeHtml(m.label)}</span>
            <span class="odd-val">${Number(m.odds).toFixed(2)}</span>
          </button>
        `;
      })
      .join("");

    return `
      <div class="match-card" data-focus-match="${escapeHtml(ev.id)}">
        <div>
          <div class="match-meta">
            <span class="live-dot"></span>
            <span>${escapeHtml(ev.league)}</span>
            <span>• ${escapeHtml(ev.kickoff)}</span>
          </div>
          <div class="match-teams">
            <div class="team-line">${crestHtml(ev.home_short, "crest-sm")} <span>${escapeHtml(ev.home_team)}</span></div>
            <div class="team-line">${crestHtml(ev.away_short, "crest-sm")} <span>${escapeHtml(ev.away_team)}</span></div>
          </div>
        </div>
        <div class="match-markets-grid">
          ${marketButtons}
        </div>
      </div>
    `;
  }

  function renderLobbyFeaturedSports() {
    const box = document.getElementById("lobby-featured-sports");
    const featured = state.sportsEvents.filter((e) => e.is_featured).slice(0, 3);
    box.innerHTML = featured.map(buildMatchCardHtml).join("");
  }

  function renderSportsEvents() {
    const container = document.getElementById("sports-events-container");
    const filtered =
      state.sportFilter === "all"
        ? state.sportsEvents
        : state.sportsEvents.filter((e) => e.sport === state.sportFilter);
    if (filtered.length > 0) updateStadiumTracker(filtered[0]);
    container.innerHTML = filtered.map(buildMatchCardHtml).join("");
  }

  function setSportCategory(cat) {
    state.sportFilter = cat;
    document.querySelectorAll(".cat-pill").forEach((b) => {
      b.classList.toggle("active", b.dataset.cat === cat);
    });
    renderSportsEvents();
  }

  function toggleSelectionInSlip(eventId, marketKey) {
    const ev = state.sportsEvents.find((e) => e.id === eventId);
    if (!ev || !ev.markets[marketKey]) return;
    updateStadiumTracker(ev);

    const existingIdx = state.betslip.findIndex((s) => s.event_id === eventId);
    if (existingIdx >= 0) {
      if (state.betslip[existingIdx].market_key === marketKey) {
        state.betslip.splice(existingIdx, 1);
      } else {
        const m = ev.markets[marketKey];
        state.betslip[existingIdx] = {
          event_id: ev.id,
          match: `${ev.home_team} vs ${ev.away_team}`,
          league: ev.league,
          market_key: marketKey,
          label: m.label,
          odds: m.odds,
        };
      }
    } else {
      if (state.betslip.length >= 6) {
        showToast("Máximo 6 selecciones por Parlay.", "error");
        return;
      }
      const m = ev.markets[marketKey];
      state.betslip.push({
        event_id: ev.id,
        match: `${ev.home_team} vs ${ev.away_team}`,
        league: ev.league,
        market_key: marketKey,
        label: m.label,
        odds: m.odds,
      });
    }
    CasinoAudio.chip();
    renderBetslip();
    renderSportsEvents();
    renderLobbyFeaturedSports();
  }

  function renderBetslip() {
    const countEl = document.getElementById("betslip-count");
    const clearBtn = document.getElementById("btn-clear-slip");
    const modeBar = document.getElementById("betslip-mode-indicator");
    const itemsBox = document.getElementById("betslip-items");
    const footer = document.getElementById("betslip-footer");

    countEl.textContent = String(state.betslip.length);
    clearBtn.classList.toggle("hidden", state.betslip.length === 0);

    if (state.betslip.length === 0) {
      modeBar.textContent = "Selecciona momios para armar tu jugada";
      itemsBox.innerHTML = `
        <div class="betslip-empty">
          <div class="empty-ticket-ring">
            <svg class="ico-lg" viewBox="0 0 24 24"><path d="M6 9H4a2 2 0 0 1-2-2V5h4M18 9h2a2 2 0 0 0 2-2V5h-4M6 4h12v6a6 6 0 0 1-12 0V4zM12 16v4M8 20h8"/></svg>
          </div>
          <p>Sin selecciones activas</p>
          <small>Combina 2 o más eventos distintos para activar multiplicador <strong>Parlay</strong>.</small>
        </div>
      `;
      footer.classList.add("hidden");
      return;
    }

    modeBar.textContent =
      state.betslip.length > 1
        ? `🔥 PARLAY MULTIEVENTO (${state.betslip.length} selecciones)`
        : "🎯 APUESTA SENCILLA (1 evento)";

    itemsBox.innerHTML = state.betslip
      .map(
        (s) => `
        <div class="slip-card">
          <button class="slip-remove" data-remove-slip="${escapeHtml(s.event_id)}" title="Quitar">✕</button>
          <div class="slip-card-match">${escapeHtml(s.match)}</div>
          <div class="slip-card-pick">
            <span>${escapeHtml(s.label)}</span>
            <span class="mono-num accent-green">${Number(s.odds).toFixed(2)}×</span>
          </div>
        </div>
      `
      )
      .join("");

    footer.classList.remove("hidden");
    updateSlipCalculations();
  }

  function updateSlipCalculations() {
    const stake = parseInt(document.getElementById("slip-stake-input").value, 10) || 0;
    const totalOdds = state.betslip.reduce((acc, s) => acc * Number(s.odds), 1);
    const roundedOdds = Math.round(totalOdds * 100) / 100;
    const pot = Math.round(stake * roundedOdds);

    document.getElementById("slip-total-odds").textContent = `${roundedOdds.toFixed(2)}×`;
    document.getElementById("slip-potential-win").innerHTML = `${fmtNum(pot)} ${chipHtml()}`;
  }

  async function placeSportsBet() {
    if (!requireLoginPrompt()) return;
    if (state.betslip.length === 0) return;

    const apuesta = parseInt(document.getElementById("slip-stake-input").value, 10) || 0;
    const selecciones = state.betslip.map((s) => ({
      event_id: s.event_id,
      market_key: s.market_key,
    }));

    try {
      const res = await api("/api/games/sports/bet", {
        method: "POST",
        body: { apuesta, selecciones },
      });
      CasinoAudio.chip();
      syncBalanceFromServer(res.fichas);
      state.betslip = [];
      renderBetslip();
      renderSportsEvents();
      renderLobbyFeaturedSports();
      showToast(
        `¡Boleto registrado! Retorno potencial: ${fmtNum(res.bet.retorno_potencial)} fichas. Haz clic en «Simular Partido(s)».`,
        "success"
      );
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
      /* ignore */
    }
  }

  function renderMySportsBets() {
    const pending = state.mySportsBets.filter((b) => b.estado === "pendiente");
    document.getElementById("mybets-pending-badge").textContent = String(state.mySportsBets.length);

    const sideBox = document.getElementById("sidebar-pending-bets");
    if (pending.length === 0) {
      sideBox.innerHTML = `<div class="muted-mini">No hay boletos pendientes.</div>`;
    } else {
      sideBox.innerHTML = pending
        .slice(0, 4)
        .map(
          (b) => `
          <div class="mini-pending-card">
            <div style="display:flex;justify-content:space-between">
              <strong>${b.tipo.toUpperCase()} (${b.selecciones.length})</strong>
              <span class="mono-num accent-green">${b.momio_total.toFixed(2)}×</span>
            </div>
            <div class="muted-mini">Apuesta: ${fmtNum(b.apuesta)} → Potencial: ${fmtNum(b.retorno_potencial)} Fichas</div>
            <button class="btn-green-sm btn-full" data-sim-bet="${escapeHtml(b.id)}">
              ⚡ Simular Partido(s)
            </button>
          </div>
        `
        )
        .join("");
    }

    const mainList = document.getElementById("my-sports-bets-list");
    if (state.mySportsBets.length === 0) {
      mainList.innerHTML = `<div class="luxury-table-card" style="padding:26px;text-align:center;color:var(--text-muted)">Aún no has registrado boletos deportivos.</div>`;
      return;
    }

    mainList.innerHTML = state.mySportsBets
      .map((b) => {
        const legsSource = b.resultados || b.selecciones;
        const legsHtml = legsSource
          .map((leg) => {
            const resTag =
              typeof leg.ganada === "boolean"
                ? leg.ganada
                  ? `<span class="status-pill st-ganada">Acertada</span>`
                  : `<span class="status-pill st-perdida">Fallada</span>`
                : `<span class="status-pill st-pendiente">En espera</span>`;
            const timelineHtml = leg.marcador
              ? `<div class="leg-timeline"><strong>Marcador oficial: ${escapeHtml(leg.marcador)}</strong><br/>${(leg.timeline || []).map(escapeHtml).join(" · ")}</div>`
              : "";
            return `
              <div class="ticket-leg-item">
                <div style="display:flex;justify-content:space-between;align-items:center;gap:8px">
                  <div>
                    <strong>${escapeHtml(leg.selection_label)}</strong>
                    <span class="mono-num accent-green">@ ${Number(leg.odds).toFixed(2)}</span>
                    <div style="color:var(--text-muted);font-size:11.5px">${escapeHtml(leg.match)} · ${escapeHtml(leg.league)}</div>
                  </div>
                  ${resTag}
                </div>
                ${timelineHtml}
              </div>
            `;
          })
          .join("");

        const simBtn =
          b.estado === "pendiente"
            ? `<button class="btn-green-sm" data-sim-bet="${escapeHtml(b.id)}">⚡ Simular Resultado en Servidor</button>`
            : `<span class="mono-num" style="font-weight:800;color:${b.premio > 0 ? "var(--stake-green)" : "var(--text-muted)"}">${b.premio > 0 ? `+${fmtNum(b.premio)} Fichas acreditadas` : "Sin premio"}</span>`;

        return `
          <div class="ticket-card">
            <div class="ticket-top">
              <div>
                <strong>Boleto ${escapeHtml(b.tipo.toUpperCase())}</strong>
                <span style="color:var(--text-muted);font-size:12px;margin-left:8px">${fmtDate(b.created_at)}</span>
              </div>
              <span class="status-pill st-${escapeHtml(b.estado)}">${escapeHtml(b.estado)}</span>
            </div>
            <div class="ticket-legs">${legsHtml}</div>
            <div class="ticket-bottom">
              <div>
                Apuesta: <strong class="mono-num">${fmtNum(b.apuesta)}</strong> ·
                Momio: <strong class="mono-num accent-green">${b.momio_total.toFixed(2)}×</strong> ·
                Retorno Potencial: <strong class="mono-num">${fmtNum(b.retorno_potencial)} Fichas</strong>
              </div>
              ${simBtn}
            </div>
          </div>
        `;
      })
      .join("");
  }

  async function simulateSportsTicket(betId) {
    try {
      const res = await api(`/api/games/sports/simulate/${encodeURIComponent(betId)}`, {
        method: "POST",
      });
      syncBalanceFromServer(res.fichas);
      if (res.estado === "ganada") {
        CasinoAudio.bigWin();
        if (window.CasinoFX) CasinoFX.celebrateBig();
        showToast(`🏆 ¡Boleto GANADOR! Recibiste +${fmtNum(res.premio)} fichas.`, "success");
      } else {
        CasinoAudio.lose();
        showToast("Jornada simulada: revisa el marcador oficial en Mis Boletos.", "info");
      }
      await loadMySportsBets();
      loadLedgerAndFeed();
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  // ==================== 4. BÓVEDA MERCADO PAGO CHECKOUT PRO ====================
  function updateDailyMeter(usadoHoy, maxDiario) {
    const pct = maxDiario > 0 ? Math.min(100, Math.round((usadoHoy / maxDiario) * 100)) : 0;
    const bar = document.getElementById("mp-limit-bar-fill");
    if (bar) bar.style.width = `${pct}%`;
  }

  async function loadMpConfig() {
    try {
      const cfg = await api("/api/pagos/config");
      state.mpConfig = cfg;

      document.getElementById("mp-rate-display").textContent = `$1 MXN = ${fmtNum(cfg.fichas_por_peso)} Fichas`;
      document.getElementById("mp-daily-limit-display").textContent =
        `Disponible hoy: $${fmtNum(cfg.disponible_hoy_mxn)} / $${fmtNum(cfg.max_diario_mxn)} MXN`;
      updateDailyMeter(cfg.usado_hoy_mxn || 0, cfg.max_diario_mxn || 500);
      document.getElementById("mp-consent-text").textContent = cfg.leyenda_obligatoria;

      document.getElementById("mp-mode-badge").classList.toggle("hidden", !cfg.es_modo_prueba);
      document.getElementById("sidebar-test-badge").classList.toggle("hidden", !cfg.es_modo_prueba);
      document.getElementById("mp-disabled-alert").classList.toggle("hidden", cfg.compras_habilitadas);

      if (!state.selectedPackagePesos && cfg.paquetes && cfg.paquetes.length > 0) {
        const mid = cfg.paquetes[Math.min(1, cfg.paquetes.length - 1)];
        state.selectedPackagePesos = mid.pesos;
      }

      renderMpPackages();
      updateMpPayButtonState();
    } catch {
      /* ignore */
    }
  }

  function renderMpPackages() {
    const grid = document.getElementById("mp-packages-grid");
    if (!state.mpConfig || !state.mpConfig.paquetes) return;
    const tiers = ["PAQUETE INICIAL", "PAQUETE ORO VIP", "PAQUETE DIAMANTE"];

    grid.innerHTML = state.mpConfig.paquetes
      .map((pkg, idx) => {
        const isSelected = state.selectedPackagePesos === pkg.pesos;
        const popularBadge = idx === 1 ? `<span class="pkg-popular">MÁS ELEGIDO</span>` : "";
        return `
          <div class="pkg-card ${isSelected ? "selected" : ""}" data-pkg-pesos="${pkg.pesos}">
            ${popularBadge}
            <div class="pkg-tier-name">${tiers[idx % tiers.length]}</div>
            <div class="chip-token chip-lg"></div>
            <div class="pkg-fichas mono-num">${fmtNum(pkg.fichas)} Fichas</div>
            <div class="pkg-pesos mono-num">$${fmtNum(pkg.pesos)} MXN</div>
            <small style="color:var(--text-muted)">Acreditación verificada · Sin retiros</small>
          </div>
        `;
      })
      .join("");
  }

  function updateMpPayButtonState() {
    const consent = document.getElementById("mp-consent-checkbox").checked;
    const summaryEl = document.getElementById("mp-selected-summary");
    const payBtn = document.getElementById("btn-mp-pay");
    const cfg = state.mpConfig;

    if (!cfg) {
      payBtn.disabled = true;
      return;
    }

    const pkg = (cfg.paquetes || []).find((p) => p.pesos === state.selectedPackagePesos);
    if (pkg) {
      summaryEl.innerHTML = `Selección activa: <strong style="color:#fff">$${fmtNum(pkg.pesos)} MXN</strong> → <strong style="color:var(--stake-green)">+${fmtNum(pkg.fichas)} Fichas</strong>`;
    } else {
      summaryEl.textContent = "Selecciona un paquete arriba";
    }

    payBtn.disabled = !(cfg.compras_habilitadas && pkg && consent);
  }

  async function createMpCheckout() {
    if (!requireLoginPrompt()) return;
    const consent = document.getElementById("mp-consent-checkbox").checked;
    if (!consent) {
      showToast("Debes marcar la casilla obligatoria (+18 / sin retiros).", "error");
      return;
    }
    if (!state.selectedPackagePesos) return;

    const btn = document.getElementById("btn-mp-pay");
    btn.disabled = true;
    try {
      const res = await api("/api/pagos/crear", {
        method: "POST",
        body: { pesos: state.selectedPackagePesos, acepta_terminos: true },
      });
      await loadMyPurchases();
      await loadMpConfig();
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
      if (state.mpConfig) {
        document.getElementById("mp-daily-limit-display").textContent =
          `Disponible hoy: $${fmtNum(res.disponible_hoy_mxn)} / $${fmtNum(state.mpConfig.max_diario_mxn)} MXN`;
        updateDailyMeter(res.usado_hoy_mxn || 0, state.mpConfig.max_diario_mxn || 500);
      }
      renderPurchasesTable();
    } catch {
      /* ignore */
    }
  }

  function renderPurchasesTable() {
    const tbody = document.getElementById("mp-purchases-tbody");
    if (!state.authenticated) {
      tbody.innerHTML = `<tr><td colspan="7" class="empty-cell">Inicia sesión para consultar y verificar tus compras.</td></tr>`;
      return;
    }
    if (state.myPurchases.length === 0) {
      tbody.innerHTML = `<tr><td colspan="7" class="empty-cell">Aún no registras compras en tu cuenta.</td></tr>`;
      return;
    }

    tbody.innerHTML = state.myPurchases
      .map((c) => {
        const copyLinkBtn =
          c.estado === "pendiente" && c.checkout_url
            ? `<button class="btn-secondary-sm" data-copy-mp="${escapeHtml(c.checkout_url)}" title="Copiar link de Checkout Pro para abrir en ventana de Incógnito">Copiar Link</button>`
            : "";
        return `
          <tr>
            <td class="mono-num" style="font-size:11.5px;color:#fff">${escapeHtml(c.id.slice(0, 14))}…</td>
            <td class="mono-num">$${fmtNum(c.pesos)} MXN</td>
            <td class="mono-num" style="color:var(--stake-green)">+${fmtNum(c.fichas)} ${chipHtml()}</td>
            <td>${c.modo === "prueba" ? '<span class="badge-mini badge-warn">PRUEBA</span>' : "REAL"}</td>
            <td><span class="status-pill st-${escapeHtml(c.estado)}">${escapeHtml(c.estado)}</span></td>
            <td>${fmtDate(c.created_at)}</td>
            <td class="text-right" style="display:flex;gap:6px;justify-content:flex-end">
              ${copyLinkBtn}
              <button class="btn-secondary-sm" data-verify-compra="${escapeHtml(c.id)}">Revisar</button>
            </td>
          </tr>
        `;
      })
      .join("");
  }

  async function verifyPurchaseOnServer(compraId, fromReturnBanner = false) {
    const banner = document.getElementById("mp-return-banner");
    const bannerText = document.getElementById("mp-return-text");
    const bannerIcon = document.getElementById("mp-return-icon");

    if (fromReturnBanner) {
      banner.classList.remove("hidden", "banner-success", "banner-error");
      bannerIcon.textContent = "●";
      bannerText.textContent = `Verificando compra ${compraId} directamente con Mercado Pago...`;
    }

    try {
      const res = await api(`/api/pagos/verificar/${encodeURIComponent(compraId)}`, {
        method: "POST",
      });
      syncBalanceFromServer(res.fichas);
      const msg = res.verificacion?.message || `Estado actual: ${res.compra.estado}`;
      const estado = res.compra.estado;

      if (fromReturnBanner) {
        if (estado === "acreditada") {
          banner.classList.add("banner-success");
          bannerIcon.textContent = "✓";
          CasinoAudio.bigWin();
          if (window.CasinoFX) CasinoFX.celebrateBig();
        } else if (estado === "rechazada" || estado === "devuelta") {
          banner.classList.add("banner-error");
          bannerIcon.textContent = "!";
        }
        bannerText.textContent = msg;
      } else {
        showToast(msg, estado === "acreditada" ? "success" : "info");
        if (estado === "acreditada" && res.verificacion?.changed) {
          CasinoAudio.bigWin();
          if (window.CasinoFX) CasinoFX.celebrateBig();
        }
      }

      await Promise.all([loadMyPurchases(), loadMpConfig(), loadLedgerAndFeed()]);
    } catch (err) {
      if (fromReturnBanner) {
        banner.classList.add("banner-error");
        bannerIcon.textContent = "✕";
        bannerText.textContent = err.message;
      } else {
        showToast(err.message, "error");
      }
    }
  }

  // ==================== 5. LIBRO MAYOR Y ACTIVIDAD EN SERVIDOR ====================
  async function loadLedgerAndFeed() {
    try {
      const res = await api("/api/ledger");
      const feed = res.live_feed || [];
      renderLiveTicker(feed);

      const feedBody = document.getElementById("lobby-live-feed");
      if (feed.length === 0) {
        feedBody.innerHTML = `<tr><td colspan="4" class="empty-cell">Listo para registrar las primeras jugadas de la sesión.</td></tr>`;
      } else {
        feedBody.innerHTML = feed
          .map((item) => {
            const pos = item.delta > 0;
            const label = LEDGER_LABELS[item.tipo] || item.tipo;
            return `
              <tr>
                <td><strong style="color:#fff">${escapeHtml(item.jugador)}</strong></td>
                <td>${escapeHtml(label)}</td>
                <td>${escapeHtml(item.detalle || "")}</td>
                <td class="text-right mono-num" style="color:${pos ? "var(--stake-green)" : "var(--text-secondary)"};font-weight:800">
                  ${pos ? "+" : ""}${fmtNum(item.delta)} ${chipHtml()}
                </td>
              </tr>
            `;
          })
          .join("");
      }

      const pBody = document.getElementById("personal-ledger-tbody");
      const personal = res.personal || [];
      if (!state.authenticated) {
        pBody.innerHTML = `<tr><td colspan="5" class="empty-cell">Inicia sesión para inspeccionar tus movimientos en servidor.</td></tr>`;
      } else if (personal.length === 0) {
        pBody.innerHTML = `<tr><td colspan="5" class="empty-cell">Sin movimientos aún.</td></tr>`;
      } else {
        pBody.innerHTML = personal
          .map((m) => {
            const pos = m.delta > 0;
            const label = LEDGER_LABELS[m.tipo] || m.tipo;
            return `
              <tr>
                <td class="mono-num">#${m.id}</td>
                <td><strong style="color:#fff">${escapeHtml(label)}</strong></td>
                <td>${escapeHtml(m.detalle || "")}</td>
                <td class="text-right mono-num" style="color:${pos ? "var(--stake-green)" : "var(--accent-danger)"};font-weight:800">
                  ${pos ? "+" : ""}${fmtNum(m.delta)} ${chipHtml()}
                </td>
                <td class="text-right mono-num" style="color:#fff;font-weight:800">${fmtNum(m.saldo_despues)} ${chipHtml()}</td>
              </tr>
            `;
          })
          .join("");
      }
    } catch {
      /* ignore */
    }
  }

  // ==================== REGISTRO DE EVENTOS ====================
  function bindEvents() {
    document.querySelectorAll(".nav-item").forEach((btn) => {
      btn.addEventListener("click", () => {
        switchView(btn.dataset.view, { sportFilter: btn.dataset.sportFilter });
      });
    });

    document.getElementById("pill-casino").addEventListener("click", () => switchView("lobby"));
    document.getElementById("pill-sports").addEventListener("click", () => switchView("sports"));
    document.getElementById("brand-home").addEventListener("click", () => switchView("lobby"));

    document.getElementById("btn-sound-toggle").addEventListener("click", (e) => {
      const on = CasinoAudio.toggle();
      e.currentTarget.textContent = on ? "🔊" : "🔇";
    });
    document.getElementById("btn-free-bonus").addEventListener("click", claimFreeSchoolBonus);

    document.getElementById("btn-open-login").addEventListener("click", () => openAuthModal("login"));
    document.getElementById("btn-open-register").addEventListener("click", () => openAuthModal("register"));
    document.getElementById("btn-close-auth").addEventListener("click", closeAuthModal);
    document.getElementById("tab-auth-login").addEventListener("click", () => openAuthModal("login"));
    document.getElementById("tab-auth-register").addEventListener("click", () => openAuthModal("register"));
    document.getElementById("auth-form").addEventListener("submit", handleAuthSubmit);
    document.getElementById("btn-logout").addEventListener("click", handleLogout);

    // Blackjack
    document.getElementById("btn-bj-deal").addEventListener("click", startBlackjack);
    document.getElementById("btn-bj-hit").addEventListener("click", () => sendBlackjackAction("hit"));
    document.getElementById("btn-bj-stand").addEventListener("click", () => sendBlackjackAction("stand"));
    document.getElementById("btn-bj-double").addEventListener("click", () => sendBlackjackAction("double"));

    document.querySelectorAll("[data-bj-set]").forEach((b) => {
      b.addEventListener("click", () => {
        CasinoAudio.chip();
        document.getElementById("bj-bet-input").value = b.dataset.bjSet;
      });
    });
    document.querySelectorAll("[data-bj-mult]").forEach((b) => {
      b.addEventListener("click", () => {
        const inp = document.getElementById("bj-bet-input");
        const cur = parseInt(inp.value, 10) || 10;
        inp.value =
          b.dataset.bjMult === "max"
            ? Math.max(10, state.fichas)
            : Math.max(10, Math.floor(cur * parseFloat(b.dataset.bjMult)));
      });
    });

    // Slots
    document.getElementById("btn-slots-spin").addEventListener("click", () => {
      state.autoSpinRemaining = 0;
      updateAutoSpinBtn();
      spinSlotsOnce();
    });
    document.getElementById("btn-slots-auto").addEventListener("click", () => {
      if (state.autoSpinRemaining > 0) {
        state.autoSpinRemaining = 0;
        updateAutoSpinBtn();
      } else {
        state.autoSpinRemaining = 4;
        updateAutoSpinBtn();
        spinSlotsOnce();
      }
    });
    document.querySelectorAll("[data-slot-set]").forEach((b) => {
      b.addEventListener("click", () => {
        CasinoAudio.chip();
        document.getElementById("slots-bet-input").value = b.dataset.slotSet;
      });
    });
    document.querySelectorAll("[data-slot-mult]").forEach((b) => {
      b.addEventListener("click", () => {
        const inp = document.getElementById("slots-bet-input");
        const cur = parseInt(inp.value, 10) || 10;
        inp.value = Math.max(10, Math.floor(cur * parseFloat(b.dataset.slotMult)));
      });
    });

    // Sportsbook
    document.querySelectorAll("[data-sports-tab]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const tab = btn.dataset.sportsTab;
        document.querySelectorAll("[data-sports-tab]").forEach((x) =>
          x.classList.toggle("active", x.dataset.sportsTab === tab)
        );
        document.getElementById("sports-panel-markets").classList.toggle("hidden", tab !== "markets");
        document.getElementById("sports-panel-mybets").classList.toggle("hidden", tab !== "mybets");
        if (tab === "mybets" && state.authenticated) loadMySportsBets();
      });
    });
    document.querySelectorAll(".cat-pill").forEach((btn) => {
      btn.addEventListener("click", () => setSportCategory(btn.dataset.cat));
    });

    document.getElementById("btn-clear-slip").addEventListener("click", () => {
      state.betslip = [];
      renderBetslip();
      renderSportsEvents();
      renderLobbyFeaturedSports();
    });
    document.getElementById("slip-stake-input").addEventListener("input", updateSlipCalculations);
    document.querySelectorAll("[data-slip-set]").forEach((b) => {
      b.addEventListener("click", () => {
        document.getElementById("slip-stake-input").value = b.dataset.slipSet;
        updateSlipCalculations();
      });
    });
    document.getElementById("btn-place-sports-bet").addEventListener("click", placeSportsBet);

    // Mercado Pago
    document.getElementById("mp-consent-checkbox").addEventListener("change", updateMpPayButtonState);
    document.getElementById("btn-mp-pay").addEventListener("click", createMpCheckout);
    document.getElementById("btn-refresh-purchases").addEventListener("click", loadMyPurchases);
    document.getElementById("btn-refresh-ledger").addEventListener("click", loadLedgerAndFeed);
    document.getElementById("mp-return-close").addEventListener("click", () => {
      document.getElementById("mp-return-banner").classList.add("hidden");
    });

    // Delegación global (incluye botones data-goto-view dinámicos del ticker y pósters)
    document.body.addEventListener("click", (ev) => {
      const gotoEl = ev.target.closest("[data-goto-view]");
      if (gotoEl) {
        switchView(gotoEl.dataset.gotoView);
        return;
      }

      const oddBtn = ev.target.closest("[data-odd-event]");
      if (oddBtn) {
        toggleSelectionInSlip(oddBtn.dataset.oddEvent, oddBtn.dataset.oddMarket);
        return;
      }

      const matchRow = ev.target.closest("[data-focus-match]");
      if (matchRow) {
        const found = state.sportsEvents.find((x) => x.id === matchRow.dataset.focusMatch);
        if (found) updateStadiumTracker(found);
      }

      const remBtn = ev.target.closest("[data-remove-slip]");
      if (remBtn) {
        state.betslip = state.betslip.filter((s) => s.event_id !== remBtn.dataset.removeSlip);
        renderBetslip();
        renderSportsEvents();
        renderLobbyFeaturedSports();
        return;
      }

      const simBtn = ev.target.closest("[data-sim-bet]");
      if (simBtn) {
        simulateSportsTicket(simBtn.dataset.simBet);
        return;
      }

      const pkgCard = ev.target.closest("[data-pkg-pesos]");
      if (pkgCard) {
        state.selectedPackagePesos = parseInt(pkgCard.dataset.pkgPesos, 10);
        CasinoAudio.chip();
        renderMpPackages();
        updateMpPayButtonState();
        return;
      }

      const verBtn = ev.target.closest("[data-verify-compra]");
      if (verBtn) {
        verifyPurchaseOnServer(verBtn.dataset.verifyCompra, false);
        return;
      }

      const copyBtn = ev.target.closest("[data-copy-mp]");
      if (copyBtn) {
        navigator.clipboard
          .writeText(copyBtn.dataset.copyMp)
          .then(() =>
            showToast(
              "Link Checkout Pro copiado. Ábrelo en una ventana de Incógnito con tu comprador de prueba.",
              "success"
            )
          )
          .catch(() => showToast("No se pudo copiar automáticamente.", "error"));
      }
    });
  }

  // ==================== ARRANQUE ====================
  async function bootstrap() {
    renderSlotsBoard(DEFAULT_SLOT_REELS);
    renderLiveTicker([]);
    bindEvents();

    try {
      const me = await api("/api/auth/me");
      state.authenticated = Boolean(me.authenticated);
      state.user = me.user;
      renderAuthHeader();
    } catch {
      renderAuthHeader();
    }

    await Promise.all([loadSportsCatalog(), loadMpConfig(), loadLedgerAndFeed()]);

    if (state.authenticated) {
      await Promise.all([loadActiveBlackjack(), loadMySportsBets(), loadMyPurchases()]);
    }

    const params = new URLSearchParams(window.location.search);
    const returnedCompraId = params.get("compra_id");
    if (returnedCompraId) {
      window.history.replaceState({}, document.title, window.location.pathname);
      switchView("comprar");
      if (state.authenticated) {
        await verifyPurchaseOnServer(returnedCompraId, true);
      } else {
        showToast("Inicia sesión para verificar el resultado de tu compra.", "info");
        openAuthModal("login");
      }
    }
  }

  document.addEventListener("DOMContentLoaded", bootstrap);
})();
