// Espace responsable d'agence - Responsable : Houssem.
// Routes : GET /agencies/{id}, GET /display (publiques), POST /agencies/{id}/services,
// PUT et DELETE /agencies/{id}/services/{letter} (MANAGER de l'agence, revérifié par la Lambda).
(function () {
  "use strict";

  var A = window.DouraAuth;
  var s = A.requireRole(["MANAGER"]);
  if (!s) { return; }
  A.renderHeader(s, "Espace responsable");

  var agencyId = s.agencyId;
  var base = "/agencies/" + encodeURIComponent(agencyId || "");
  var services = [];
  var waiting = {};       // lettre -> nombre en attente
  var editing = null;     // lettre du service en cours de modification

  var form = document.getElementById("service-form");
  var formMsg = document.getElementById("form-msg");
  var listMsg = document.getElementById("list-msg");
  var letterSel = document.getElementById("letter");

  function fail(el) {
    return function (err) {
      if (err.status === 401) { A.logout(); return; }
      A.flash(el, err.message, "error");
    };
  }

  // --- Chargement ----------------------------------------------------------------------------------------
  function load() {
    if (!agencyId) {
      document.getElementById("agency-line").textContent = "Ce compte n'est rattaché à aucune agence.";
      return Promise.resolve();
    }
    return Promise.all([
      A.api("GET", base),
      A.api("GET", "/display?agency_id=" + encodeURIComponent(agencyId)).catch(function () { return { body: {} }; })
    ]).then(function (res) {
      var agency = res[0].body;
      services = agency.services;
      waiting = {};
      (res[1].body.waiting || []).forEach(function (w) { waiting[w.letter] = w.waiting; });
      document.getElementById("agency-line").textContent = agency.name + " · " + agency.address + " · " + agency.agency_id;
      document.getElementById("display-link").href = "../display/index.html?agency=" + encodeURIComponent(agencyId);
      renderServices();
      renderCounters(agency.counters);
      if (!editing) { fillLetters(); }
    }).catch(fail(listMsg));
  }

  function cell(tr, text) {
    var td = document.createElement("td");
    td.textContent = text;
    tr.appendChild(td);
    return td;
  }

  function renderServices() {
    var tbody = document.getElementById("services");
    tbody.textContent = "";
    if (!services.length) {
      tbody.innerHTML = "<tr><td colspan='7' class='empty-row'>Aucun service.</td></tr>";
    }
    services.forEach(function (sv) {
      var tr = document.createElement("tr");
      if (editing === sv.letter) { tr.className = "editing"; }
      var l = cell(tr, sv.letter);
      l.style.fontWeight = "800";
      var nameTd = cell(tr, sv.name);
      var code = document.createElement("div");
      code.className = "hint";
      code.textContent = sv.code;
      nameTd.appendChild(code);
      cell(tr, sv.hours);
      cell(tr, sv.avg_service_min + " min");
      cell(tr, (sv.required_documents || []).join(", ") || "—");
      cell(tr, waiting[sv.letter] === undefined ? "—" : String(waiting[sv.letter]));
      var actions = cell(tr, "");
      actions.className = "actions";
      var edit = document.createElement("button");
      edit.type = "button";
      edit.className = "btn ghost small";
      edit.textContent = "Modifier";
      edit.addEventListener("click", function () { startEdit(sv); });
      var del = document.createElement("button");
      del.type = "button";
      del.className = "btn danger small";
      del.textContent = "Supprimer";
      del.style.marginLeft = "6px";
      del.addEventListener("click", function () { remove(sv, del); });
      actions.appendChild(edit);
      actions.appendChild(del);
      tbody.appendChild(tr);
    });
  }

  function renderCounters(counters) {
    var tbody = document.getElementById("counters");
    tbody.textContent = "";
    counters.forEach(function (c) {
      var tr = document.createElement("tr");
      cell(tr, c.counter_id);
      cell(tr, c.services.join(", "));
      var td = cell(tr, "");
      var pill = document.createElement("span");
      pill.className = "pill " + (c.open ? "SERVED" : "CANCELLED");
      pill.textContent = c.open ? "Ouvert" : "Fermé";
      td.appendChild(pill);
      tbody.appendChild(tr);
    });
  }

  // Lettres libres pour un nouveau service.
  function fillLetters() {
    var used = services.map(function (sv) { return sv.letter; });
    letterSel.textContent = "";
    "ABCDEFGHIJKLMNOPQRSTUVWXYZ".split("").forEach(function (l) {
      if (used.indexOf(l) >= 0) { return; }
      var opt = document.createElement("option");
      opt.value = l;
      opt.textContent = l;
      letterSel.appendChild(opt);
    });
  }

  // --- Formulaire (création et modification) -------------------------------------------------------------
  function readForm() {
    var docs = document.getElementById("docs").value.split("\n")
      .map(function (d) { return d.trim(); }).filter(Boolean);
    return {
      letter: letterSel.value,
      code: document.getElementById("code").value.trim().toUpperCase(),
      name: document.getElementById("name").value.trim(),
      hours: document.getElementById("hours").value.trim(),
      required_documents: docs,
      avg_service_min: parseInt(document.getElementById("avg").value, 10)
    };
  }

  // Mêmes règles que backend/common/doura_validation.py : l'API reste la référence.
  function check(d) {
    var bad = [];
    if (!/^[A-Z]$/.test(d.letter || "")) { bad.push("lettre"); }
    if (!/^[A-Z_]{3,30}$/.test(d.code)) { bad.push("code (3 à 30 majuscules ou _)"); }
    if (d.name.length < 3 || d.name.length > 80) { bad.push("nom (3 à 80 caractères)"); }
    if (d.hours.length < 5 || d.hours.length > 60) { bad.push("horaires (5 à 60 caractères)"); }
    if (!(d.avg_service_min >= 1 && d.avg_service_min <= 120)) { bad.push("durée (1 à 120 min)"); }
    if (d.required_documents.length > 10 ||
        d.required_documents.some(function (x) { return x.length < 2 || x.length > 80; })) {
      bad.push("pièces (10 au maximum, 2 à 80 caractères chacune)");
    }
    return bad;
  }

  function resetForm() {
    editing = null;
    form.reset();
    document.getElementById("hours").value = "Lun-Ven 08:00-16:00";
    document.getElementById("avg").value = 5;
    document.getElementById("form-title").textContent = "Ajouter un service";
    document.getElementById("save-btn").textContent = "Ajouter le service";
    document.getElementById("cancel-edit").hidden = true;
    letterSel.disabled = false;
    fillLetters();
    renderServices();
  }

  function startEdit(sv) {
    editing = sv.letter;
    letterSel.textContent = "";
    var opt = document.createElement("option");
    opt.value = sv.letter;
    opt.textContent = sv.letter;
    letterSel.appendChild(opt);
    letterSel.disabled = true;  // la lettre est la clé du service : non modifiable
    document.getElementById("code").value = sv.code;
    document.getElementById("name").value = sv.name;
    document.getElementById("hours").value = sv.hours;
    document.getElementById("avg").value = sv.avg_service_min;
    document.getElementById("docs").value = (sv.required_documents || []).join("\n");
    document.getElementById("form-title").textContent = "Modifier le service " + sv.letter;
    document.getElementById("save-btn").textContent = "Enregistrer les modifications";
    document.getElementById("cancel-edit").hidden = false;
    A.flash(formMsg, "");
    renderServices();
    form.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  document.getElementById("cancel-edit").addEventListener("click", function () {
    resetForm();
    A.flash(formMsg, "");
  });

  form.addEventListener("submit", function (e) {
    e.preventDefault();
    var d = readForm();
    var bad = check(d);
    if (bad.length) {
      A.flash(formMsg, "Champs invalides : " + bad.join(", ") + ".", "error");
      return;
    }
    var btn = document.getElementById("save-btn");
    btn.disabled = true;
    var request;
    if (editing) {
      var letter = editing;
      var body = { code: d.code, name: d.name, hours: d.hours, required_documents: d.required_documents,
        avg_service_min: d.avg_service_min };
      request = A.api("PUT", base + "/services/" + encodeURIComponent(letter), body).then(function () {
        resetForm();
        A.flash(formMsg, "Service " + letter + " modifié.", "ok");
      });
    } else {
      request = A.api("POST", base + "/services", d).then(function (res) {
        resetForm();
        A.flash(formMsg, "Service " + res.body.letter + " · " + res.body.name + " créé.", "ok");
      });
    }
    request.then(load).catch(fail(formMsg)).then(function () { btn.disabled = false; });
  });

  function remove(sv, btn) {
    if (!window.confirm("Supprimer le service " + sv.letter + " · " + sv.name + " ?")) { return; }
    btn.disabled = true;
    A.api("DELETE", base + "/services/" + encodeURIComponent(sv.letter))
      .then(function () {
        if (editing === sv.letter) { resetForm(); }
        A.flash(listMsg, "Service " + sv.letter + " supprimé.", "ok");
        return load();
      })
      .catch(function (err) {
        btn.disabled = false;
        if (err.code === "SERVICE_HAS_WAITING_TICKETS") {
          A.flash(listMsg, "Suppression refusée : " + (waiting[sv.letter] || "des") +
            " citoyen(s) attendent encore pour le service " + sv.letter + " aujourd'hui.", "error");
          return;
        }
        fail(listMsg)(err);
      });
  }

  load();
})();
