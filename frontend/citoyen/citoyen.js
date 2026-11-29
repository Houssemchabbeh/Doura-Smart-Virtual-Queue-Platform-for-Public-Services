// Espace citoyen - Responsable : Houssem.
// Routes : GET /agencies (public), POST /tickets, GET /tickets/{id}, DELETE /tickets/{id} (CITIZEN).
// L'API n'a pas de route « mes tickets » : les identifiants des tickets pris sont gardés dans le
// navigateur (localStorage, par utilisateur) puis relus à l'API toutes les N secondes.
(function () {
  "use strict";

  var A = window.DouraAuth;
  var s = A.requireRole(["CITIZEN"]);
  if (!s) { return; }
  A.renderHeader(s, "Espace citoyen");

  var cfg = A.config;
  var refreshSeconds = cfg.refreshSeconds || 5;
  var STORE = "doura.tickets." + s.sub;
  var ACTIVE = ["WAITING", "CALLED"];

  var agencies = [];
  var serviceNames = {};          // code -> nom lisible
  var tickets = {};               // ticket_id -> dernière version connue
  var baseTitle = document.title;

  var agencySel = document.getElementById("agency");
  var servicesEl = document.getElementById("services");
  var formMsg = document.getElementById("form-msg");
  var listEl = document.getElementById("tickets");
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
      agencySel.textContent = "";
      var first = document.createElement("option");
      first.value = "";
      first.textContent = "— Choisir une agence —";
      agencySel.appendChild(first);
      agencies.forEach(function (a) {
        a.services.forEach(function (sv) { serviceNames[sv.code] = sv.name; });
        var opt = document.createElement("option");
        opt.value = a.agency_id;
        opt.textContent = a.name + " — " + a.city;
        agencySel.appendChild(opt);
      });
      var preferred = new URLSearchParams(window.location.search).get("agency") || cfg.defaultAgency;
      if (agencies.some(function (a) { return a.agency_id === preferred; })) {
        agencySel.value = preferred;
      }
      renderServices();
      render();
    }).catch(function (err) {
      agencySel.innerHTML = "<option value=''>Indisponible</option>";
      A.flash(formMsg, "Impossible de charger les agences : " + err.message, "error");
    });
  }

  function renderServices() {
    var agency = agencies.filter(function (a) { return a.agency_id === agencySel.value; })[0];
    servicesEl.textContent = "";
    if (!agency) {
      servicesEl.innerHTML = "<span class='muted'>Choisissez d'abord une agence.</span>";
      return;
    }
    if (!agency.services.length) {
      servicesEl.innerHTML = "<span class='muted'>Aucun service dans cette agence.</span>";
      return;
    }
    agency.services.forEach(function (sv, i) {
      var label = document.createElement("label");
      label.className = "choice";
      var input = document.createElement("input");
      input.type = "radio";
      input.name = "service";
      input.value = sv.letter;
      if (i === 0) { input.checked = true; }
      var letter = document.createElement("span");
      letter.className = "letter";
      letter.textContent = sv.letter;
      var name = document.createElement("strong");
      name.textContent = sv.name;
      var meta = document.createElement("span");
      meta.className = "meta";
      meta.textContent = sv.hours + " · ≈ " + sv.avg_service_min + " min par personne" +
        (sv.required_documents && sv.required_documents.length ? " · Pièces : " + sv.required_documents.join(", ") : "");
      label.appendChild(input);
      label.appendChild(letter);
      label.appendChild(name);
      label.appendChild(meta);
      servicesEl.appendChild(label);
    });
  }

  agencySel.addEventListener("change", renderServices);

  // --- Prise de ticket -----------------------------------------------------------------------------------
  document.getElementById("ticket-form").addEventListener("submit", function (e) {
    e.preventDefault();
    var agencyId = agencySel.value;
    var service = (document.querySelector("input[name=service]:checked") || {}).value;
    var cinEl = document.getElementById("cin");
    var cin = cinEl.value.trim();
    var problems = [];
    if (!agencyId) { problems.push("l'agence"); }
    if (!service) { problems.push("le service"); }
    if (!/^\d{8}$/.test(cin)) { problems.push("un CIN de 8 chiffres"); }
    if (problems.length) {
      A.flash(formMsg, "Veuillez indiquer " + problems.join(", ") + ".", "error");
      return;
    }
    var btn = document.getElementById("take-btn");
    btn.disabled = true;
    A.flash(formMsg, "Envoi de la demande…");
    A.api("POST", "/tickets", { agency_id: agencyId, service: service, cin: cin })
      .then(function (res) {
        var t = res.body;
        cinEl.value = "";  // le CIN ne reste pas affiché
        tickets[t.ticket_id] = t;
        rememberId(t.ticket_id);
        render();
        A.flash(formMsg, "Ticket " + t.number + " créé : position " + t.position +
          ", attente estimée " + t.estimated_wait_min + " min.", "ok");
      })
      .catch(handleError(formMsg))
      .then(function () { btn.disabled = false; });
  });

  function handleError(el) {
    return function (err) {
      if (err.status === 401) { A.logout(); return; }
      var text = err.message;
      if (err.code === "TICKET_ALREADY_ACTIVE") {
        text = "Vous avez déjà un ticket actif pour ce service aujourd'hui (un seul par citoyen et par service).";
      }
      A.flash(el, text, "error");
    };
  }

  // --- Suivi des tickets ---------------------------------------------------------------------------------
  function refreshTickets() {
    var ids = storedIds();
    var toFetch = ids.filter(function (id) {
      return !tickets[id] || ACTIVE.indexOf(tickets[id].status) >= 0;  // un ticket clos ne change plus
    });
    if (!toFetch.length) { render(); return Promise.resolve(); }
    return Promise.all(toFetch.map(function (id) {
      return A.api("GET", "/tickets/" + encodeURIComponent(id))
        .then(function (res) { tickets[id] = res.body; })
        .catch(function (err) {
          if (err.status === 401) { throw err; }
          if (err.status === 404 || err.status === 403) { forgetId(id); }  // ticket supprimé ou d'un autre compte
        });
    })).then(function () {
      render();
      refreshEl.textContent = "Actualisé à " + A.timeOf(new Date().toISOString()) +
        " · toutes les " + refreshSeconds + " s";
    }).catch(function (err) {
      if (err.status === 401) { A.logout(); return; }
      refreshEl.textContent = "Actualisation impossible : " + err.message;
    });
  }

  function cancelTicket(t, btn) {
    if (!window.confirm("Annuler le ticket " + t.number + " ? Vous perdrez votre place dans la file.")) { return; }
    btn.disabled = true;
    A.api("DELETE", "/tickets/" + encodeURIComponent(t.ticket_id))
      .then(function (res) { tickets[t.ticket_id] = res.body; render(); })
      .catch(function (err) {
        if (err.status === 401) { A.logout(); return; }
        window.alert(err.message);
        btn.disabled = false;
      });
  }

  function stat(value, label) {
    var d = document.createElement("div");
    d.className = "stat";
    var v = document.createElement("div");
    v.className = "value";
    v.textContent = value;
    var l = document.createElement("div");
    l.className = "label";
    l.textContent = label;
    d.appendChild(v);
    d.appendChild(l);
    return d;
  }

  function render() {
    var ids = storedIds().filter(function (id) { return tickets[id]; });
    listEl.textContent = "";
    if (!ids.length) {
      listEl.innerHTML = "<p class='muted'>Aucun ticket pour le moment.</p>";
    }
    var anyCalled = null;
    ids.forEach(function (id) {
      var t = tickets[id];
      var active = ACTIVE.indexOf(t.status) >= 0;
      var box = document.createElement("div");
      box.className = "ticket" + (t.status === "CALLED" ? " is-called" : "") + (active ? "" : " is-closed");

      var top = document.createElement("div");
      top.className = "ticket-top";
      var num = document.createElement("div");
      num.className = "ticket-number";
      num.textContent = t.number;
      var info = document.createElement("div");
      info.className = "ticket-info";
      var svc = document.createElement("strong");
      svc.textContent = serviceNames[t.service] || t.service;
      info.appendChild(svc);
      info.appendChild(document.createElement("br"));
      info.appendChild(document.createTextNode(t.agency_name || t.agency_id));
      info.appendChild(document.createElement("br"));
      info.appendChild(document.createTextNode("Pris à " + A.timeOf(t.created_at)));
      var pill = document.createElement("span");
      pill.className = "pill " + t.status;
      pill.textContent = A.STATUS_LABELS[t.status] || t.status;
      top.appendChild(num);
      top.appendChild(info);
      top.appendChild(pill);
      box.appendChild(top);

      if (t.status === "WAITING") {
        var stats = document.createElement("div");
        stats.className = "ticket-stats";
        stats.appendChild(stat(t.position, t.position === 1 ? "Vous êtes le prochain" : "Position"));
        stats.appendChild(stat("≈ " + t.estimated_wait_min + " min", "Attente estimée"));
        stats.appendChild(stat(Math.max(0, t.position - 1), "Devant vous"));
        box.appendChild(stats);
      }
      if (t.status === "CALLED") {
        anyCalled = t;
        var turn = document.createElement("div");
        turn.className = "your-turn";
        turn.textContent = "C'est votre tour ! Présentez-vous au guichet " + (t.counter_id || "") +
          " (appelé à " + A.timeOf(t.called_at) + ").";
        box.appendChild(turn);
      }
      if (!active) {
        var when = { SERVED: t.served_at, NO_SHOW: t.no_show_at, CANCELLED: t.cancelled_at }[t.status];
        var closed = document.createElement("p");
        closed.className = "muted";
        closed.textContent = (A.STATUS_LABELS[t.status] || t.status) + " à " + A.timeOf(when) +
          (t.counter_id ? " · guichet " + t.counter_id : "");
        box.appendChild(closed);
      }

      var actions = document.createElement("div");
      actions.className = "ticket-actions";
      if (active) {
        var cancel = document.createElement("button");
        cancel.type = "button";
        cancel.className = "btn danger small";
        cancel.textContent = "Annuler le ticket";
        cancel.addEventListener("click", function () { cancelTicket(t, cancel); });
        actions.appendChild(cancel);
      } else {
        var hide = document.createElement("button");
        hide.type = "button";
        hide.className = "btn ghost small";
        hide.textContent = "Retirer de la liste";
        hide.addEventListener("click", function () { forgetId(id); });
        actions.appendChild(hide);
      }
      box.appendChild(actions);
      listEl.appendChild(box);
    });
    document.title = anyCalled ? "🔔 " + anyCalled.number + " — guichet " + anyCalled.counter_id : baseTitle;
  }

  // Les comptes de démonstration (@doura.test) n'ont pas de boîte réelle : pas d'abonnement e-mail.
  document.getElementById("notif-info").textContent = /@doura\.test$/.test(s.email || "") ?
    "Compte de démonstration : aucune notification e-mail (créez un compte avec votre vrai e-mail pour les recevoir)." :
    "Notifications e-mail (appel au guichet, service, absence, annulation) envoyées à " + s.email +
    ", après confirmation de l'abonnement « AWS Notification » reçu à l'inscription.";

  loadAgencies().then(refreshTickets);
  setInterval(refreshTickets, refreshSeconds * 1000);
})();
