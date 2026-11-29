// Espace agent de guichet - Responsable : Houssem.
// Routes : GET /agencies/{id} et GET /display (publiques), POST .../counters/{c}/call-next,
// GET /tickets/{id} et PATCH /tickets/{id} {status: SERVED | NO_SHOW} (AGENT de l'agence).
// L'agence vient du jeton Cognito (custom:agency_id) ; la Lambda la revérifie (403 WRONG_AGENCY sinon).
(function () {
  "use strict";

  var A = window.DouraAuth;
  var s = A.requireRole(["AGENT"]);
  if (!s) { return; }
  A.renderHeader(s, "Espace agent");

  var cfg = A.config;
  var refreshSeconds = cfg.refreshSeconds || 5;
  var agencyId = s.agencyId;
  var COUNTER_KEY = "doura.agent.counter." + s.sub;
  var CURRENT_KEY = "doura.agent.current." + s.sub;
  var HISTORY_KEY = "doura.agent.history." + s.sub + "." + new Date().toISOString().slice(0, 10);

  var agency = null;
  var serviceNames = {};   // code -> nom
  var current = null;      // ticket CALLED en cours à ce guichet

  var counterSel = document.getElementById("counter");
  var msg = document.getElementById("msg");
  var callBtn = document.getElementById("call-btn");

  function load(key, fallback) {
    try { return JSON.parse(localStorage.getItem(key)) || fallback; } catch (e) { return fallback; }
  }
  function save(key, value) { localStorage.setItem(key, JSON.stringify(value)); }

  function fail(err) {
    if (err.status === 401) { A.logout(); return; }
    A.flash(msg, err.message, "error");
  }

  function counter() {
    return (agency && agency.counters.filter(function (c) { return c.counter_id === counterSel.value; })[0]) || null;
  }

  // --- Agence et guichets --------------------------------------------------------------------------------
  function loadAgency() {
    if (!agencyId) {
      document.getElementById("agency-line").textContent = "Ce compte n'est rattaché à aucune agence.";
      callBtn.disabled = true;
      return Promise.reject(new Error("no agency"));
    }
    return A.api("GET", "/agencies/" + encodeURIComponent(agencyId)).then(function (res) {
      agency = res.body;
      agency.services.forEach(function (sv) { serviceNames[sv.code] = sv.name; });
      document.getElementById("agency-line").textContent = agency.name + " · " + agency.address;
      document.getElementById("display-link").href = "../display/index.html?agency=" + encodeURIComponent(agencyId);
      counterSel.textContent = "";
      agency.counters.forEach(function (c) {
        var opt = document.createElement("option");
        opt.value = c.counter_id;
        opt.textContent = c.counter_id + " — services " + c.services.join(", ") + (c.open ? "" : " (fermé)");
        counterSel.appendChild(opt);
      });
      var saved = localStorage.getItem(COUNTER_KEY);
      if (saved && agency.counters.some(function (c) { return c.counter_id === saved; })) {
        counterSel.value = saved;
      }
      onCounterChange();
    });
  }

  function onCounterChange() {
    localStorage.setItem(COUNTER_KEY, counterSel.value);
    var c = counter();
    var names = c ? c.services.map(function (l) {
      var sv = agency.services.filter(function (x) { return x.letter === l; })[0];
      return l + " · " + (sv ? sv.name : "?");
    }) : [];
    document.getElementById("counter-services").textContent = c ?
      "Ce guichet traite : " + names.join(" ; ") + (c.open ? "" : " — guichet fermé") : "";
    renderCurrent();
    refreshQueue();
  }
  counterSel.addEventListener("change", onCounterChange);

  // --- Ticket en cours -----------------------------------------------------------------------------------
  function setCurrent(t) {
    current = t && t.status === "CALLED" ? t : null;
    save(CURRENT_KEY, current ? current.ticket_id : null);
    renderCurrent();
  }

  function renderCurrent() {
    var box = document.getElementById("current");
    var mine = current && current.counter_id === counterSel.value;
    box.className = "current-call" + (mine ? "" : " empty");
    document.getElementById("current-number").textContent = mine ? current.number : "—";
    document.getElementById("current-service").textContent = mine ?
      (serviceNames[current.service] || current.service) + " · appelé à " + A.timeOf(current.called_at) :
      (current ? "Ticket " + current.number + " en cours au guichet " + current.counter_id + "." : "Aucun ticket appelé.");
    document.getElementById("close-actions").hidden = !mine;
    var c = counter();
    callBtn.disabled = !!current || !c || !c.open;
    callBtn.textContent = current ? "Clôturez le ticket en cours d'abord" : "Appeler le suivant";
  }

  function restoreCurrent() {
    var id = load(CURRENT_KEY, null);
    if (!id) { return Promise.resolve(); }
    return A.api("GET", "/tickets/" + encodeURIComponent(id))
      .then(function (res) { setCurrent(res.body); })
      .catch(function () { setCurrent(null); });
  }

  callBtn.addEventListener("click", function () {
    callBtn.disabled = true;
    A.flash(msg, "Appel en cours…");
    var path = "/agencies/" + encodeURIComponent(agencyId) + "/counters/" + encodeURIComponent(counterSel.value) + "/call-next";
    A.api("POST", path)
      .then(function (res) {
        if (res.status === 204) {
          A.flash(msg, "File vide : aucun citoyen en attente pour les services de ce guichet.", "ok");
          renderCurrent();
          return;
        }
        setCurrent(res.body);
        addHistory(res.body, "CALLED");
        A.flash(msg, "Ticket " + res.body.number + " appelé au guichet " + res.body.counter_id + ".", "ok");
      })
      .catch(function (err) { fail(err); renderCurrent(); })
      .then(refreshQueue);
  });

  function close(status) {
    if (!current) { return; }
    var t = current;
    document.getElementById("served-btn").disabled = true;
    document.getElementById("noshow-btn").disabled = true;
    A.api("PATCH", "/tickets/" + encodeURIComponent(t.ticket_id), { status: status })
      .then(function (res) {
        addHistory(res.body, status);
        setCurrent(null);
        A.flash(msg, "Ticket " + t.number + " : " + A.STATUS_LABELS[status].toLowerCase() + ".", "ok");
      })
      .catch(function (err) {
        fail(err);
        if (err.code === "INVALID_TRANSITION") { setCurrent(null); }  // annulé par le citoyen entre-temps
      })
      .then(function () {
        document.getElementById("served-btn").disabled = false;
        document.getElementById("noshow-btn").disabled = false;
        refreshQueue();
      });
  }
  document.getElementById("served-btn").addEventListener("click", function () { close("SERVED"); });
  document.getElementById("noshow-btn").addEventListener("click", function () { close("NO_SHOW"); });

  // --- Historique local de l'agent -----------------------------------------------------------------------
  function addHistory(t, result) {
    var h = load(HISTORY_KEY, []).filter(function (x) { return x.ticket_id !== t.ticket_id; });
    h.unshift({ ticket_id: t.ticket_id, number: t.number, service: t.service, called_at: t.called_at, result: result });
    save(HISTORY_KEY, h.slice(0, 50));
    renderHistory();
  }

  function renderHistory() {
    var tbody = document.getElementById("history");
    var h = load(HISTORY_KEY, []);
    tbody.textContent = "";
    if (!h.length) {
      tbody.innerHTML = "<tr><td colspan='4' class='empty-row'>Aucun ticket traité.</td></tr>";
      return;
    }
    h.forEach(function (x) {
      var tr = document.createElement("tr");
      [x.number, serviceNames[x.service] || x.service, A.timeOf(x.called_at)].forEach(function (v) {
        var td = document.createElement("td");
        td.textContent = v;
        tr.appendChild(td);
      });
      var td = document.createElement("td");
      var pill = document.createElement("span");
      pill.className = "pill " + x.result;
      pill.textContent = A.STATUS_LABELS[x.result] || x.result;
      td.appendChild(pill);
      tr.appendChild(td);
      tbody.appendChild(tr);
    });
  }

  // --- File d'attente et derniers appels (GET /display, public) ------------------------------------------
  function refreshQueue() {
    if (!agencyId) { return Promise.resolve(); }
    return A.api("GET", "/display?agency_id=" + encodeURIComponent(agencyId)).then(function (res) {
      var data = res.body;
      var c = counter();
      var mine = c ? c.services : [];
      var ul = document.getElementById("queue");
      ul.textContent = "";
      var total = 0;
      (data.waiting || []).forEach(function (w) {
        total += w.waiting;
        var li = document.createElement("li");
        if (mine.indexOf(w.letter) >= 0) { li.className = "mine"; }
        var name = document.createElement("span");
        name.className = "name";
        name.textContent = w.letter + " · " + (w.name || w.service) + (mine.indexOf(w.letter) >= 0 ? " (mon guichet)" : "");
        var count = document.createElement("span");
        count.className = "count";
        count.textContent = w.waiting;
        li.appendChild(name);
        li.appendChild(count);
        ul.appendChild(li);
      });
      document.getElementById("queue-status").textContent = total + " personne(s) en attente · actualisé à " +
        A.timeOf(data.generated_at) + " · toutes les " + refreshSeconds + " s";

      var tbody = document.getElementById("called");
      tbody.textContent = "";
      if (!data.called.length) {
        tbody.innerHTML = "<tr><td colspan='4' class='empty-row'>Aucun appel aujourd'hui.</td></tr>";
      }
      data.called.forEach(function (t) {
        var tr = document.createElement("tr");
        [t.number, t.counter_id || "—", A.timeOf(t.called_at)].forEach(function (v) {
          var td = document.createElement("td");
          td.textContent = v;
          tr.appendChild(td);
        });
        var td = document.createElement("td");
        var pill = document.createElement("span");
        pill.className = "pill " + t.status;
        pill.textContent = A.STATUS_LABELS[t.status] || t.status;
        td.appendChild(pill);
        tr.appendChild(td);
        tbody.appendChild(tr);
      });
    }).catch(function (err) {
      document.getElementById("queue-status").textContent = "Actualisation impossible : " + err.message;
    });
  }

  renderHistory();
  loadAgency().then(restoreCurrent).catch(function (err) { if (err.message !== "no agency") { fail(err); } });
  setInterval(refreshQueue, refreshSeconds * 1000);
})();
