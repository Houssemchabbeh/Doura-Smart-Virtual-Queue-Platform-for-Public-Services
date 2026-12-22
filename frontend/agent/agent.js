// Espace agent de guichet - Responsable : Houssem.
// Routes : GET /agencies/{id} et GET /display (publiques), POST .../counters/{c}/call-next,
// GET /tickets/{id} et PATCH /tickets/{id} {status: SERVED | NO_SHOW} (AGENT de l'agence).
// L'agence vient du jeton Cognito (custom:agency_id) ; la Lambda la revérifie (403 WRONG_AGENCY sinon).
(function () {
  "use strict";

  var A = window.DouraAuth;
  var el = A.el;
  var s = A.requireRole(["AGENT"]);
  if (!s) { return; }
  A.renderHeader(s, "Guichet");

  var cfg = A.config;
  var refreshSeconds = cfg.refreshSeconds || 5;
  var agencyId = s.agencyId;
  var COUNTER_KEY = "doura.agent.counter." + s.sub;
  var CURRENT_KEY = "doura.agent.current." + s.sub;
  var HISTORY_KEY = "doura.agent.history." + s.sub + "." + new Date().toISOString().slice(0, 10);

  var agency = null;
  var serviceNames = {};   // code -> nom
  var current = null;      // ticket CALLED en cours à ce guichet
  var calling = false;

  var counterSel = document.getElementById("counter");
  var msg = document.getElementById("msg");
  var callBtn = document.getElementById("call-btn");
  var servedBtn = document.getElementById("served-btn");
  var noShowBtn = document.getElementById("noshow-btn");

  function load(key, fallback) {
    try { return JSON.parse(localStorage.getItem(key)) || fallback; } catch (e) { return fallback; }
  }
  function save(key, value) { localStorage.setItem(key, JSON.stringify(value)); }

  function counter() {
    return (agency && agency.counters.filter(function (c) { return c.counter_id === counterSel.value; })[0]) || null;
  }

  // --- Agence et guichets --------------------------------------------------------------------------------
  function loadAgency() {
    if (!agencyId) {
      document.getElementById("agency-line").textContent = "Ce compte n'est rattaché à aucune agence. Contactez l'administrateur.";
      callBtn.disabled = true;
      return Promise.resolve(false);
    }
    return A.api("GET", "/agencies/" + encodeURIComponent(agencyId)).then(function (res) {
      agency = res.body;
      agency.services.forEach(function (sv) { serviceNames[sv.code] = sv.name; });
      document.getElementById("agency-name").textContent = agency.name;
      document.getElementById("agency-line").textContent = agency.address || agency.city || "";
      A.setHeaderContext(agency.name);
      document.getElementById("display-link").href = "../display/index.html?agency=" + encodeURIComponent(agencyId);

      var keep = counterSel.value || localStorage.getItem(COUNTER_KEY);
      A.clear(counterSel);
      if (!agency.counters.length) {
        counterSel.appendChild(el("option", { value: "", text: "Aucun guichet dans cette agence" }));
      }
      agency.counters.forEach(function (c) {
        counterSel.appendChild(el("option", { value: c.counter_id,
          text: "Guichet " + c.counter_id + (c.open ? "" : " (fermé)") }));
      });
      if (keep && agency.counters.some(function (c) { return c.counter_id === keep; })) { counterSel.value = keep; }
      onCounterChange(true);
      return true;
    }).catch(function (err) {
      document.getElementById("agency-line").textContent = "Impossible de charger l'agence. " + err.message;
      return false;
    });
  }

  function onCounterChange(silent) {
    if (counterSel.value) { localStorage.setItem(COUNTER_KEY, counterSel.value); }
    var c = counter();
    var names = c ? c.services.map(function (l) {
      var sv = agency.services.filter(function (x) { return x.letter === l; })[0];
      return l + " · " + (sv ? sv.name : "service supprimé");
    }) : [];
    document.getElementById("counter-services").textContent = c ? "Services : " + names.join(", ") : "";
    if (c && !c.open) {
      A.flash(msg, "Ce guichet est fermé. Le responsable de l'agence peut l'ouvrir.", "error");
    } else if (!silent || msg.classList.contains("error")) {
      A.flash(msg, "");
    }
    renderCurrent();
    if (!silent) { refreshQueue(); }
  }
  counterSel.addEventListener("change", function () { onCounterChange(false); });

  // --- Ticket en cours -----------------------------------------------------------------------------------
  function setCurrent(t) {
    current = t && t.status === "CALLED" ? t : null;
    save(CURRENT_KEY, current ? current.ticket_id : null);
    renderCurrent();
  }

  function renderCurrent() {
    var desk = document.getElementById("desk");
    var mine = current && current.counter_id === counterSel.value;
    desk.className = "stub desk " + (mine ? "is-called" : "is-idle");
    document.getElementById("desk-label").textContent = mine ? "Ticket en cours au guichet " + current.counter_id :
      (current ? "Ticket " + current.number + " en cours au guichet " + current.counter_id : "Aucun ticket en cours");
    document.getElementById("current-number").textContent = mine ? current.number : "—";
    document.getElementById("current-service").textContent = mine ?
      (serviceNames[current.service] || current.service) + ", appelé à " + A.timeOf(current.called_at) : "";
    document.getElementById("close-actions").hidden = !mine;
    callBtn.hidden = !!mine;
    var c = counter();
    callBtn.disabled = calling || !!current || !c || !c.open;
    callBtn.textContent = current && !mine ? "Clôturez d'abord le ticket " + current.number : "Appeler le suivant";
  }

  function restoreCurrent() {
    var id = load(CURRENT_KEY, null);
    if (!id) { return Promise.resolve(); }
    return A.api("GET", "/tickets/" + encodeURIComponent(id))
      .then(function (res) {
        setCurrent(res.body);
        if (current && current.counter_id !== counterSel.value &&
            agency.counters.some(function (c) { return c.counter_id === current.counter_id; })) {
          counterSel.value = current.counter_id;  // reprendre au guichet où le ticket a été appelé
          onCounterChange(true);
        }
      })
      .catch(function () { setCurrent(null); });
  }

  callBtn.addEventListener("click", function () {
    calling = true;
    renderCurrent();
    callBtn.textContent = "Appel…";
    A.flash(msg, "");
    var path = "/agencies/" + encodeURIComponent(agencyId) + "/counters/" + encodeURIComponent(counterSel.value) + "/call-next";
    A.api("POST", path)
      .then(function (res) {
        calling = false;
        if (res.status === 204) {
          A.flash(msg, "Personne n'attend pour les services de ce guichet.");
          renderCurrent();
          return;
        }
        setCurrent(res.body);
        addHistory(res.body, "CALLED");
        servedBtn.focus();
      })
      .catch(function (err) {
        calling = false;
        A.flash(msg, err.code === "CALL_CONFLICT_RETRY" ? "D'autres guichets appelaient en même temps. Appuyez de nouveau." :
          err.message, "error");
        renderCurrent();
      })
      .then(refreshQueue);
  });

  function close(status) {
    if (!current) { return; }
    var t = current;
    servedBtn.disabled = noShowBtn.disabled = true;
    A.api("PATCH", "/tickets/" + encodeURIComponent(t.ticket_id), { status: status })
      .then(function (res) {
        addHistory(res.body, status);
        setCurrent(null);
        A.toast(t.number + (status === "SERVED" ? " servi." : " marqué absent."));
        callBtn.focus();
      })
      .catch(function (err) {
        if (err.code === "INVALID_TRANSITION") {  // annulé par le citoyen entre-temps
          addHistory(t, "CANCELLED");
          setCurrent(null);
          A.flash(msg, "Le citoyen a annulé le ticket " + t.number + ".");
          return;
        }
        A.flash(msg, err.message, "error");
      })
      .then(function () {
        servedBtn.disabled = noShowBtn.disabled = false;
        refreshQueue();
      });
  }
  servedBtn.addEventListener("click", function () { close("SERVED"); });
  noShowBtn.addEventListener("click", function () { close("NO_SHOW"); });

  // --- Historique local de l'agent -----------------------------------------------------------------------
  function addHistory(t, result) {
    var h = load(HISTORY_KEY, []).filter(function (x) { return x.ticket_id !== t.ticket_id; });
    h.unshift({ ticket_id: t.ticket_id, number: t.number, service: t.service, called_at: t.called_at, result: result });
    save(HISTORY_KEY, h.slice(0, 100));
    renderHistory();
  }

  function renderHistory() {
    var tbody = A.clear(document.getElementById("history"));
    var h = load(HISTORY_KEY, []);
    var closed = h.filter(function (x) { return x.result !== "CALLED"; }).length;
    document.getElementById("history-count").textContent = closed ? closed + " clôturé" + (closed > 1 ? "s" : "") : "";
    if (!h.length) {
      tbody.appendChild(el("tr", {}, [el("td", { colSpan: 4, className: "empty", text: "Les tickets que vous appelez s'afficheront ici." })]));
      return;
    }
    h.forEach(function (x) {
      tbody.appendChild(el("tr", {}, [
        el("td", { className: "letter-cell", text: x.number }),
        el("td", { text: serviceNames[x.service] || x.service }),
        el("td", { text: A.timeOf(x.called_at) }),
        el("td", {}, [el("span", { className: "badge " + x.result, text: A.STATUS_LABELS[x.result] || x.result })])
      ]));
    });
  }

  // --- File d'attente et derniers appels (GET /display, public) ------------------------------------------
  function refreshQueue() {
    if (!agencyId) { return Promise.resolve(); }
    var status = document.getElementById("queue-status");
    return A.api("GET", "/display?agency_id=" + encodeURIComponent(agencyId)).then(function (res) {
      var data = res.body;
      var c = counter();
      var mine = c ? c.services : [];
      var ul = A.clear(document.getElementById("queue"));
      var total = 0;
      var forMe = 0;
      (data.waiting || []).forEach(function (w) {
        total += w.waiting;
        var isMine = mine.indexOf(w.letter) >= 0;
        if (isMine) { forMe += w.waiting; }
        ul.appendChild(el("li", { className: isMine ? "is-mine" : "" }, [
          el("span", {}, [el("span", { className: "queue-letter", text: w.letter }), el("span", { className: "queue-name", text: w.name || w.service })]),
          el("span", { className: "queue-count", text: String(w.waiting) })
        ]));
      });
      if (!(data.waiting || []).length) { ul.appendChild(el("li", { className: "empty", text: "Aucun service dans cette agence." })); }
      document.getElementById("queue-total").textContent = total + (total > 1 ? " personnes attendent" : " personne attend") +
        (c ? ", dont " + forMe + " pour votre guichet" : "") + ".";
      status.className = "updated";
      status.textContent = "Actualisé à " + A.timeOf(data.generated_at, true);

      var tbody = A.clear(document.getElementById("called"));
      if (!data.called.length) {
        tbody.appendChild(el("tr", {}, [el("td", { colSpan: 4, className: "empty", text: "Aucun appel aujourd'hui." })]));
      }
      data.called.forEach(function (t) {
        tbody.appendChild(el("tr", {}, [
          el("td", { className: "letter-cell", text: t.number }),
          el("td", { text: t.counter_id || "—" }),
          el("td", { text: A.timeOf(t.called_at) }),
          el("td", {}, [el("span", { className: "badge " + t.status, text: A.STATUS_LABELS[t.status] || t.status })])
        ]));
      });
    }).catch(function () {
      status.className = "updated error";
      status.textContent = "Connexion perdue, nouvel essai dans " + refreshSeconds + " s";
    });
  }

  renderHistory();
  loadAgency().then(function (ok) {
    if (!ok) { return; }
    return restoreCurrent().then(refreshQueue);
  });
  setInterval(refreshQueue, refreshSeconds * 1000);
  setInterval(function () { if (agency) { loadAgency(); } }, 30000);  // guichets ouverts ou fermés par le responsable
})();
