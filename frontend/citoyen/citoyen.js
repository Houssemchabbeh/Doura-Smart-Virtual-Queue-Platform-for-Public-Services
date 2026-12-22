// Espace citoyen - Responsable : Houssem.
// Routes : GET /agencies et GET /display (publiques), POST /tickets, GET /tickets/{id}, DELETE /tickets/{id} (CITIZEN).
// L'API n'a pas de route « mes tickets » : les identifiants des tickets pris sont gardés dans le
// navigateur (localStorage, par utilisateur) puis relus à l'API toutes les N secondes.
(function () {
  "use strict";

  var A = window.DouraAuth;
  var el = A.el;
  var s = A.requireRole(["CITIZEN"]);
  if (!s) { return; }
  A.renderHeader(s, "Espace citoyen");

  var cfg = A.config;
  var refreshSeconds = cfg.refreshSeconds || 5;
  var STORE = "doura.tickets." + s.sub;
  var ACTIVE = ["WAITING", "CALLED"];

  var agencies = [];
  var serviceNames = {};          // code -> nom lisible
  var waitingByLetter = {};       // attente de l'agence choisie
  var tickets = {};               // ticket_id -> dernière version connue
  var justCalled = {};            // ticket_id -> passé à CALLED pendant cette visite
  var baseTitle = document.title;

  var agencySel = document.getElementById("agency");
  var servicesEl = document.getElementById("services");
  var formMsg = document.getElementById("form-msg");
  var refreshEl = document.getElementById("refresh-status");

  // --- Stockage local des identifiants -------------------------------------------------------------------
  function storedIds() {
    try { return JSON.parse(localStorage.getItem(STORE)) || []; } catch (e) { return []; }
  }
  function storeIds(ids) { localStorage.setItem(STORE, JSON.stringify(ids)); }
  function rememberId(id) {
    var ids = storedIds().filter(function (x) { return x !== id; });
    ids.unshift(id);
    storeIds(ids.slice(0, 20));
  }
  function forgetId(id) {
    storeIds(storedIds().filter(function (x) { return x !== id; }));
    delete tickets[id];
    render();
  }

  // --- Agences et services -------------------------------------------------------------------------------
  function loadAgencies() {
    return A.api("GET", "/agencies").then(function (res) {
      agencies = res.body.agencies || [];
      A.clear(agencySel);
      agencySel.appendChild(el("option", { value: "", text: "Choisissez une agence" }));
      agencies.forEach(function (a) {
        a.services.forEach(function (sv) { serviceNames[sv.code] = sv.name; });
        agencySel.appendChild(el("option", { value: a.agency_id, text: a.name + " (" + a.city + ")" }));
      });
      var preferred = new URLSearchParams(window.location.search).get("agency") || cfg.defaultAgency;
      if (agencies.some(function (a) { return a.agency_id === preferred; })) { agencySel.value = preferred; }
      onAgencyChange();
      render();
    }).catch(function (err) {
      A.clear(agencySel).appendChild(el("option", { value: "", text: "Indisponible" }));
      A.flash(formMsg, "Impossible de charger les agences. " + err.message, "error");
    });
  }

  function selectedAgency() {
    return agencies.filter(function (a) { return a.agency_id === agencySel.value; })[0] || null;
  }

  function onAgencyChange() {
    waitingByLetter = {};
    renderServices();
    var agency = selectedAgency();
    if (!agency) { return; }
    A.api("GET", "/display?agency_id=" + encodeURIComponent(agency.agency_id)).then(function (res) {
      if (agencySel.value !== agency.agency_id) { return; }
      (res.body.waiting || []).forEach(function (w) { waitingByLetter[w.letter] = w.waiting; });
      renderServices();
    }).catch(function () { /* l'attente est un plus : on garde la liste sans elle */ });
  }

  function renderServices() {
    var agency = selectedAgency();
    var checked = (servicesEl.querySelector("input:checked") || {}).value;
    A.clear(servicesEl);
    if (!agency) { servicesEl.appendChild(el("p", { className: "muted", text: "Choisissez d'abord une agence." })); return; }
    if (!agency.services.length) {
      servicesEl.appendChild(el("p", { className: "muted", text: "Cette agence ne propose encore aucun service." }));
      return;
    }
    agency.services.forEach(function (sv, i) {
      var input = el("input", { type: "radio", name: "service", value: sv.letter });
      input.checked = checked ? checked === sv.letter : i === 0;
      var docs = sv.required_documents && sv.required_documents.length ? "À apporter : " + sv.required_documents.join(", ") : "";
      var w = waitingByLetter[sv.letter];
      servicesEl.appendChild(el("label", { className: "choice" }, [
        input,
        el("span", { className: "letter", text: sv.letter, "aria-hidden": "true" }),
        el("span", {}, [
          el("span", { className: "name", text: sv.name }),
          el("span", { className: "meta", text: sv.hours + (docs ? ". " + docs : "") })
        ]),
        el("span", { className: "wait" }, w === undefined ? [] : [el("b", { text: String(w) }), "en attente"])
      ]));
    });
  }

  agencySel.addEventListener("change", onAgencyChange);

  // --- Prise de ticket -----------------------------------------------------------------------------------
  var cinEl = document.getElementById("cin");
  cinEl.addEventListener("input", function () {
    cinEl.value = cinEl.value.replace(/\D/g, "").slice(0, 8);
    cinEl.removeAttribute("aria-invalid");
  });

  document.getElementById("ticket-form").addEventListener("submit", function (e) {
    e.preventDefault();
    var agencyId = agencySel.value;
    var service = (servicesEl.querySelector("input:checked") || {}).value;
    var cin = cinEl.value.trim();
    if (!agencyId) { A.flash(formMsg, "Choisissez une agence.", "error"); agencySel.focus(); return; }
    if (!service) { A.flash(formMsg, "Choisissez un service.", "error"); return; }
    if (!/^\d{8}$/.test(cin)) {
      cinEl.setAttribute("aria-invalid", "true");
      A.flash(formMsg, "Le numéro de carte d'identité compte 8 chiffres.", "error");
      cinEl.focus();
      return;
    }
    var done = A.busy(document.getElementById("take-btn"), "Envoi…");
    A.flash(formMsg, "");
    A.api("POST", "/tickets", { agency_id: agencyId, service: service, cin: cin })
      .then(function (res) {
        var t = res.body;
        cinEl.value = "";  // le CIN ne reste pas affiché
        tickets[t.ticket_id] = t;
        rememberId(t.ticket_id);
        render();
        A.toast("Ticket " + t.number + " pris.");
        document.getElementById("active-section").scrollIntoView({ behavior: "smooth", block: "start" });
        onAgencyChange();
      })
      .catch(function (err) {
        A.flash(formMsg, err.code === "TICKET_ALREADY_ACTIVE" ?
          "Vous avez déjà un ticket en cours pour ce service aujourd'hui." : err.message, "error");
      })
      .then(done);
  });

  // --- Suivi des tickets ---------------------------------------------------------------------------------
  function refreshTickets() {
    var ids = storedIds();
    var toFetch = ids.filter(function (id) {
      return !tickets[id] || ACTIVE.indexOf(tickets[id].status) >= 0;  // un ticket clos ne change plus
    });
    if (!toFetch.length) { render(); return Promise.resolve(); }
    return Promise.all(toFetch.map(function (id) {
      return A.api("GET", "/tickets/" + encodeURIComponent(id))
        .then(function (res) {
          var before = tickets[id] && tickets[id].status;
          if (before === "WAITING" && res.body.status === "CALLED") { justCalled[id] = true; notifyCalled(res.body); }
          tickets[id] = res.body;
        })
        .catch(function (err) {
          if (err.status === 401) { throw err; }
          if (err.status === 404 || err.status === 403) { forgetId(id); }  // ticket supprimé ou d'un autre compte
        });
    })).then(function () {
      render();
      refreshEl.className = "updated";
      refreshEl.textContent = "Actualisé à " + A.timeOf(new Date(), true);
    }).catch(function (err) {
      if (err.status === 401) { return; }
      refreshEl.className = "updated error";
      refreshEl.textContent = "Connexion perdue, nouvel essai dans " + refreshSeconds + " s";
    });
  }

  function notifyCalled(t) {
    if (navigator.vibrate) { navigator.vibrate([300, 150, 300]); }
    A.toast("Ticket " + t.number + " : présentez-vous au guichet " + (t.counter_id || "") + ".");
  }

  function cancelTicket(t, btn) {
    A.confirm({ title: "Annuler le ticket " + t.number + " ?", text: "Vous perdrez votre place dans la file.",
      ok: "Annuler le ticket", cancel: "Garder", danger: true }).then(function (yes) {
      if (!yes) { return; }
      var done = A.busy(btn, "Annulation…");
      A.api("DELETE", "/tickets/" + encodeURIComponent(t.ticket_id))
        .then(function (res) { tickets[t.ticket_id] = res.body; render(); A.toast("Ticket " + t.number + " annulé."); })
        .catch(function (err) { done(); A.toast(err.message, "error"); });
    });
  }

  function stat(value, label) {
    return el("div", { className: "stub-stat" }, [el("div", { className: "v", text: value }), el("div", { className: "l", text: label })]);
  }

  function activeStub(t) {
    var called = t.status === "CALLED";
    var cancel = el("button", { type: "button", className: "btn btn-quiet btn-sm", text: "Annuler le ticket" });
    cancel.addEventListener("click", function () { cancelTicket(t, cancel); });

    var main = el("div", { className: "stub-main" }, [
      el("div", {}, [
        el("div", { className: "stub-number num", text: t.number }),
        el("div", { className: "stub-service", text: serviceNames[t.service] || t.service }),
        el("div", { className: "stub-where", text: t.agency_name || t.agency_id })
      ]),
      el("span", { className: "badge " + t.status, text: A.STATUS_LABELS[t.status] })
    ]);
    var foot = called ?
      el("div", { className: "stub-foot" }, [
        el("div", { className: "turn", text: "C'est votre tour. Présentez-vous au guichet" }),
        el("div", { className: "turn-counter num", text: t.counter_id || "—" }),
        el("div", { className: "stub-actions" }, [
          el("span", { className: "small", style: "margin-right:auto;align-self:center", text: "Appelé à " + A.timeOf(t.called_at) }),
          cancel
        ])
      ]) :
      el("div", { className: "stub-foot" }, [
        el("div", { className: "stub-stats" }, [
          stat(t.position === 1 ? "Prochain" : String(t.position), t.position === 1 ? "c'est bientôt vous" : "position"),
          stat("≈ " + t.estimated_wait_min + " min", "attente estimée"),
          stat(A.timeOf(t.created_at), "ticket pris à")
        ]),
        el("div", { className: "stub-actions" }, [cancel])
      ]);
    var box = el("article", { className: "stub" + (called ? " is-called" : "") + (justCalled[t.ticket_id] ? " just-called" : "") }, [main, foot]);
    delete justCalled[t.ticket_id];
    return box;
  }

  function closedStub(t, id) {
    var when = { SERVED: t.served_at, NO_SHOW: t.no_show_at, CANCELLED: t.cancelled_at }[t.status];
    return el("article", { className: "stub is-closed" }, [
      el("div", { className: "stub-main" }, [
        el("div", {}, [
          el("div", { className: "stub-number num", text: t.number }),
          el("div", { className: "stub-where", text: (serviceNames[t.service] || t.service) + ", " + (t.agency_name || t.agency_id) })
        ]),
        el("span", { className: "badge " + t.status, text: A.STATUS_LABELS[t.status] })
      ]),
      el("div", { className: "stub-foot", style: "display:flex;justify-content:space-between;align-items:center;gap:12px" }, [
        el("span", { className: "small muted", text: (A.STATUS_LABELS[t.status] || t.status) + " à " + A.timeOf(when) +
          (t.counter_id && t.status !== "CANCELLED" ? ", guichet " + t.counter_id : "") }),
        el("button", { type: "button", className: "btn btn-link small", text: "Retirer", onclick: function () { forgetId(id); } })
      ])
    ]);
  }

  function render() {
    var ids = storedIds().filter(function (id) { return tickets[id]; });
    var active = ids.filter(function (id) { return ACTIVE.indexOf(tickets[id].status) >= 0; });
    var closed = ids.filter(function (id) { return ACTIVE.indexOf(tickets[id].status) < 0; });

    var activeEl = A.clear(document.getElementById("active"));
    document.getElementById("active-section").hidden = !active.length;
    document.getElementById("active-title").textContent = active.length > 1 ? "Vos tickets" : "Votre ticket";
    active.forEach(function (id) { activeEl.appendChild(activeStub(tickets[id])); });

    var historyEl = A.clear(document.getElementById("history"));
    document.getElementById("history-section").hidden = !closed.length;
    closed.forEach(function (id) { historyEl.appendChild(closedStub(tickets[id], id)); });

    var called = active.map(function (id) { return tickets[id]; }).filter(function (t) { return t.status === "CALLED"; })[0];
    document.title = called ? "À vous : " + called.number + ", guichet " + called.counter_id : baseTitle;
  }

  // Comptes sans vraie boîte e-mail (domaine de test) : pas de mention des notifications.
  if (!/@doura\.test$/.test(s.email || "")) {
    document.getElementById("notif-info").textContent = "Nous vous écrivons à " + s.email + " quand votre numéro est appelé.";
  }

  loadAgencies().then(refreshTickets);
  setInterval(refreshTickets, refreshSeconds * 1000);
})();
