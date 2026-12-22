// Administration - Responsable : Houssem.
// Routes : GET /agencies, GET /agencies/{id}, GET /display (publiques) ;
//          POST /agencies, PUT et DELETE /agencies/{id} (ADMIN) ;
//          services et guichets de n'importe quelle agence (shared/editors.js) ;
//          GET, POST /admin/users, PATCH et DELETE /admin/users/{username} (ADMIN).
// Chaque Lambda revérifie le rôle ADMIN : cette page ne fait qu'afficher.
(function () {
  "use strict";

  var A = window.DouraAuth;
  var el = A.el;
  var s = A.requireRole(["ADMIN"]);
  if (!s) { return; }
  A.renderHeader(s, "Administration");

  var agencies = [];
  var selected = null;        // agence affichée (objet complet de GET /agencies/{id})
  var creating = false;
  var users = [];
  var editingUser = null;     // compte en cours de modification, null pour un nouveau
  var usersLoaded = false;

  var $ = function (id) { return document.getElementById(id); };

  // --- Onglets ----------------------------------------------------------------------------------------------
  var TABS = ["agencies", "staff"];
  function showTab(name, focus) {
    TABS.forEach(function (t) {
      var tab = $("tab-" + t);
      var on = t === name;
      tab.setAttribute("aria-selected", on ? "true" : "false");
      tab.tabIndex = on ? 0 : -1;
      $("view-" + t).hidden = !on;
      if (on && focus) { tab.focus(); }
    });
    if (name === "staff" && !usersLoaded) { loadUsers(); }
    history.replaceState(null, "", name === "staff" ? "#personnel" : "#agences");
  }
  TABS.forEach(function (t, i) {
    var tab = $("tab-" + t);
    tab.addEventListener("click", function () { showTab(t); });
    tab.addEventListener("keydown", function (e) {
      if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") { return; }
      var next = TABS[(i + (e.key === "ArrowRight" ? 1 : TABS.length - 1)) % TABS.length];
      showTab(next, true);
    });
  });

  // --- Agences : liste --------------------------------------------------------------------------------------
  var servicesEd = window.DouraEditors.services($("services-panel"), { onChanged: reloadSelected });
  var countersEd = window.DouraEditors.counters($("counters-panel"), { onChanged: reloadSelected });

  function loadAgencies() {
    return A.api("GET", "/agencies").then(function (res) {
      agencies = res.body.agencies || [];
      renderAgencyList();
      fillAgencySelects();
      if (usersLoaded) { renderUsers(); }
    }).catch(function (err) {
      A.clear($("agency-list")).appendChild(el("li", { className: "notice error", text: "Impossible de charger les agences. " + err.message }));
    });
  }

  function renderAgencyList() {
    var list = A.clear($("agency-list"));
    $("agency-count").textContent = agencies.length ? String(agencies.length) : "";
    if (!agencies.length) { list.appendChild(el("li", { className: "muted small", text: "Aucune agence pour l'instant." })); }
    agencies.forEach(function (a) {
      var current = selected && selected.agency_id === a.agency_id && !creating;
      list.appendChild(el("li", {}, [el("button", {
        type: "button", className: "pick", "aria-current": current ? "true" : "false",
        onclick: function () { selectAgency(a.agency_id); }
      }, [el("strong", { text: a.name }), el("span", { text: a.agency_id + ", " + a.city })])]));
    });
  }

  function fillAgencySelects() {
    [["f-agency", "Toutes les agences"], ["u-agency", null]].forEach(function (pair) {
      var sel = $(pair[0]);
      var keep = sel.value;
      A.clear(sel);
      if (pair[1]) { sel.appendChild(el("option", { value: "", text: pair[1] })); }
      agencies.forEach(function (a) { sel.appendChild(el("option", { value: a.agency_id, text: a.name })); });
      if (keep) { sel.value = keep; }
    });
  }

  // --- Agences : détail -------------------------------------------------------------------------------------
  function showDetail(mode) {
    $("agency-empty").hidden = mode !== "empty";
    $("agency-form-panel").hidden = mode === "empty";
    $("services-panel").hidden = mode !== "edit";
    $("counters-panel").hidden = mode !== "edit";
  }

  function selectAgency(id) {
    creating = false;
    A.flash($("agency-msg"), "");
    return Promise.all([
      A.api("GET", "/agencies/" + encodeURIComponent(id)),
      A.api("GET", "/display?agency_id=" + encodeURIComponent(id)).catch(function () { return { body: {} }; })
    ]).then(function (res) {
      selected = res[0].body;
      var waiting = {};
      var total = 0;
      (res[1].body.waiting || []).forEach(function (w) { waiting[w.letter] = w.waiting; total += w.waiting; });
      $("agency-form-title").textContent = selected.name;
      $("agency-form-sub").textContent = selected.agency_id + ", " + selected.services.length + " service(s), " +
        selected.counters.length + " guichet(s)";
      $("agency-wait").hidden = false;
      $("agency-wait-n").textContent = res[1].body.waiting ? String(total) : "—";
      $("agency-id-field").hidden = true;
      $("a-name").value = selected.name || "";
      $("a-city").value = selected.city || "";
      $("a-address").value = selected.address || "";
      $("agency-save").textContent = "Enregistrer";
      $("agency-cancel").hidden = true;
      $("agency-delete").hidden = false;
      showDetail("edit");
      servicesEd.set(selected, waiting);
      countersEd.set(selected);
      renderAgencyList();
    }).catch(function (err) {
      A.toast("Impossible d'ouvrir l'agence. " + err.message, "error");
    });
  }

  function reloadSelected() {
    return selected ? selectAgency(selected.agency_id).then(loadAgencies) : loadAgencies();
  }

  function suggestId(city) {
    var code = city.normalize("NFD").replace(/[̀-ͯ]/g, "").toUpperCase().replace(/[^A-Z]/g, "").slice(0, 3);
    if (code.length < 3) { return ""; }
    var used = agencies.map(function (a) { return a.agency_id; });
    for (var i = 1; i < 100; i++) {
      var id = "AG-" + code + "-" + String(i).padStart(2, "0");
      if (used.indexOf(id) < 0) { return id; }
    }
    return "";
  }
  var idTouched = false;
  $("a-id").addEventListener("input", function (e) { idTouched = true; e.target.value = e.target.value.toUpperCase(); });
  $("a-city").addEventListener("input", function () { if (creating && !idTouched) { $("a-id").value = suggestId($("a-city").value); } });

  $("new-agency-btn").addEventListener("click", function () {
    creating = true;
    idTouched = false;
    selected = null;
    $("agency-form").reset();
    $("agency-form-title").textContent = "Nouvelle agence";
    $("agency-form-sub").textContent = "Ajoutez ensuite ses services et ses guichets, puis créez le compte de son responsable.";
    $("agency-wait").hidden = true;
    $("agency-id-field").hidden = false;
    $("agency-save").textContent = "Créer l'agence";
    $("agency-cancel").hidden = false;
    $("agency-delete").hidden = true;
    A.flash($("agency-msg"), "");
    showDetail("create");
    renderAgencyList();
    $("a-name").focus();
  });

  $("agency-cancel").addEventListener("click", function () {
    creating = false;
    showDetail("empty");
    renderAgencyList();
  });

  $("agency-form").addEventListener("submit", function (e) {
    e.preventDefault();
    var msg = $("agency-msg");
    var d = { name: $("a-name").value.trim(), city: $("a-city").value.trim(), address: $("a-address").value.trim() };
    var bad = [];
    if (creating && !/^AG-[A-Z]{3}-\d{2}$/.test($("a-id").value.trim())) { bad.push("un identifiant au format AG-TUN-04"); }
    if (d.name.length < 3 || d.name.length > 80) { bad.push("un nom de 3 à 80 caractères"); }
    if (d.city.length < 2 || d.city.length > 40) { bad.push("une ville de 2 à 40 caractères"); }
    if (d.address.length < 5 || d.address.length > 120) { bad.push("une adresse de 5 à 120 caractères"); }
    if (bad.length) { A.flash(msg, "Indiquez " + bad.join(", ") + ".", "error"); return; }

    var done = A.busy($("agency-save"), "Enregistrement…");
    var req = creating ?
      A.api("POST", "/agencies", Object.assign({ agency_id: $("a-id").value.trim() }, d)) :
      A.api("PUT", "/agencies/" + encodeURIComponent(selected.agency_id), d);
    req.then(function (res) {
      var id = creating ? res.body.agency_id : selected.agency_id;
      A.toast(creating ? "Agence " + d.name + " créée." : "Agence enregistrée.");
      return loadAgencies().then(function () { return selectAgency(id); });
    }).catch(function (err) { A.flash(msg, err.message, "error"); }).then(done);
  });

  $("agency-delete").addEventListener("click", function (e) {
    var a = selected;
    var btn = e.currentTarget;
    var staff = users.filter(function (u) { return u.agency_id === a.agency_id; }).length;
    A.confirm({
      title: "Supprimer " + a.name + " ?", danger: true, ok: "Supprimer l'agence",
      text: "Ses services et ses guichets seront supprimés. Elle ne sera plus proposée aux citoyens." +
        (staff ? " " + staff + " compte(s) du personnel y sont rattachés : rattachez-les à une autre agence." : "")
    }).then(function (yes) {
      if (!yes) { return; }
      var done = A.busy(btn, "Suppression…");
      A.api("DELETE", "/agencies/" + encodeURIComponent(a.agency_id))
        .then(function () {
          selected = null;
          showDetail("empty");
          A.toast("Agence " + a.name + " supprimée.");
          return loadAgencies();
        })
        .catch(function (err) {
          A.flash($("agency-msg"), err.code === "AGENCY_HAS_WAITING_TICKETS" ?
            "Suppression impossible : des citoyens attendent encore dans cette agence aujourd'hui." : err.message, "error");
        })
        .then(done);
    });
  });

  // --- Personnel --------------------------------------------------------------------------------------------
  function agencyName(id) {
    var a = agencies.filter(function (x) { return x.agency_id === id; })[0];
    return a ? a.name : (id || "");
  }

  function loadUsers() {
    return A.api("GET", "/admin/users").then(function (res) {
      users = res.body.users || [];
      usersLoaded = true;
      renderUsers();
    }).catch(function (err) {
      A.clear($("users")).appendChild(el("tr", {}, [el("td", { colSpan: 5, className: "empty", text: "Impossible de charger les comptes. " + err.message })]));
    });
  }

  function stateBadge(u) {
    if (!u.enabled) { return el("span", { className: "badge off", text: "Désactivé" }); }
    if (u.status === "FORCE_CHANGE_PASSWORD") { return el("span", { className: "badge info", text: "Première connexion à faire" }); }
    return el("span", { className: "badge on", text: "Actif" });
  }

  function renderUsers() {
    var tbody = A.clear($("users"));
    var role = $("f-role").value;
    var agency = $("f-agency").value;
    var shown = users.filter(function (u) { return (!role || u.role === role) && (!agency || u.agency_id === agency); });
    if (!shown.length) {
      tbody.appendChild(el("tr", {}, [el("td", { colSpan: 5, className: "empty" }, users.length ?
        ["Aucun compte ne correspond à ces filtres."] :
        [el("strong", { text: "Aucun compte du personnel" }), "Créez le premier compte avec le bouton Nouveau compte."])]));
      return;
    }
    shown.forEach(function (u) {
      var self = u.email === s.email;
      var toggle = el("button", { type: "button", className: "btn btn-quiet btn-sm", text: u.enabled ? "Désactiver" : "Activer",
        disabled: self, onclick: function () { setEnabled(u, !u.enabled, toggle); } });
      tbody.appendChild(el("tr", { className: editingUser && editingUser.username === u.username ? "is-editing" : "" }, [
        el("td", {}, [el("strong", { text: u.email || u.username }), self ? el("div", { className: "mono-id", text: "Vous" }) : null]),
        el("td", { text: A.roleLabel(u.role) }),
        el("td", { text: u.role === "ADMIN" ? "Toutes" : agencyName(u.agency_id) || "Aucune" }),
        el("td", {}, [stateBadge(u)]),
        el("td", { className: "end" }, self ? [] : [
          el("button", { type: "button", className: "btn btn-quiet btn-sm", text: "Modifier", onclick: function () { openUserForm(u); } }),
          toggle,
          el("button", { type: "button", className: "btn btn-danger btn-sm", text: "Supprimer",
            onclick: function (e) { removeUser(u, e.currentTarget); } })
        ])
      ]));
    });
  }
  $("f-role").addEventListener("change", renderUsers);
  $("f-agency").addEventListener("change", renderUsers);

  function syncRole() {
    $("u-agency-field").hidden = $("u-role").value === "ADMIN";
  }
  $("u-role").addEventListener("change", syncRole);

  function generatePassword() {
    var sets = ["ABCDEFGHJKLMNPQRSTUVWXYZ", "abcdefghijkmnpqrstuvwxyz", "23456789", "#$%&*+-=?@"];
    var all = sets.join("");
    var rnd = new Uint32Array(14);
    window.crypto.getRandomValues(rnd);
    var chars = sets.map(function (set, i) { return set[rnd[i] % set.length]; });
    for (var i = sets.length; i < rnd.length; i++) { chars.push(all[rnd[i] % all.length]); }
    for (var j = chars.length - 1; j > 0; j--) {  // mélange
      var k = rnd[j] % (j + 1);
      var tmp = chars[j]; chars[j] = chars[k]; chars[k] = tmp;
    }
    return chars.join("");
  }
  A.bindPasswordRules($("u-pw"), $("u-pw-rules"));
  $("u-pw-gen").addEventListener("click", function () {
    $("u-pw").value = generatePassword();
    $("u-pw").dispatchEvent(new Event("input"));
  });

  function openUserForm(u) {
    editingUser = u || null;
    $("user-form").hidden = false;
    $("user-form-title").textContent = u ? "Modifier " + (u.email || u.username) : "Nouveau compte";
    $("u-email-field").hidden = !!u;
    $("u-pw-field").hidden = !!u;
    $("u-email").value = "";
    $("u-pw").value = u ? "" : generatePassword();
    $("u-pw").dispatchEvent(new Event("input"));
    $("u-role").value = u ? u.role : "AGENT";
    if (u && u.agency_id) { $("u-agency").value = u.agency_id; }
    else if (!u && $("f-agency").value) { $("u-agency").value = $("f-agency").value; }
    $("user-save").textContent = u ? "Enregistrer" : "Créer le compte";
    A.flash($("user-msg"), "");
    syncRole();
    renderUsers();
    (u ? $("u-role") : $("u-email")).focus();
  }

  function closeUserForm() {
    editingUser = null;
    $("user-form").hidden = true;
    renderUsers();
  }
  $("new-user-btn").addEventListener("click", function () { openUserForm(null); });
  $("user-cancel").addEventListener("click", closeUserForm);

  $("user-form").addEventListener("submit", function (e) {
    e.preventDefault();
    var msg = $("user-msg");
    var role = $("u-role").value;
    var agencyId = role === "ADMIN" ? null : $("u-agency").value;
    if (role !== "ADMIN" && !agencyId) { A.flash(msg, "Choisissez l'agence de rattachement.", "error"); return; }
    var req;
    var u = editingUser;
    if (u) {
      var body = {};
      if (role !== u.role) { body.role = role; }
      if (agencyId && agencyId !== u.agency_id) { body.agency_id = agencyId; }
      if (!Object.keys(body).length) { closeUserForm(); return; }
      req = A.api("PATCH", "/admin/users/" + encodeURIComponent(u.username), body);
    } else {
      var email = $("u-email").value.trim().toLowerCase();
      var pw = $("u-pw").value;
      if (!/^[^@\s]+@[^@\s]+\.[^@\s]{2,}$/.test(email)) { A.flash(msg, "Saisissez une adresse e-mail valide.", "error"); return; }
      if (!A.passwordOk(pw)) { A.flash(msg, "Le mot de passe provisoire ne respecte pas toutes les règles.", "error"); return; }
      var payload = { email: email, role: role, temporary_password: pw };
      if (agencyId) { payload.agency_id = agencyId; }
      req = A.api("POST", "/admin/users", payload);
    }
    var done = A.busy($("user-save"), "Enregistrement…");
    req.then(function (res) {
      if (u) {
        closeUserForm();
        A.toast("Compte " + (u.email || u.username) + " enregistré." +
          (res.body.agency_id !== u.agency_id || res.body.role !== u.role ? " Effet à sa prochaine connexion." : ""));
      } else {
        var pw = $("u-pw").value;
        closeUserForm();
        A.flash($("users-msg"), "Compte " + res.body.email + " créé. Mot de passe provisoire à lui transmettre : " + pw, "ok");
      }
      return loadUsers();
    }).catch(function (err) { A.flash(msg, err.message, "error"); }).then(done);
  });

  function setEnabled(u, enabled, btn) {
    var go = enabled ? Promise.resolve(true) : A.confirm({
      title: "Désactiver " + (u.email || u.username) + " ?", ok: "Désactiver", danger: true,
      text: "La personne ne pourra plus se connecter. Vous pourrez réactiver le compte à tout moment."
    });
    go.then(function (yes) {
      if (!yes) { return; }
      var done = A.busy(btn);
      A.api("PATCH", "/admin/users/" + encodeURIComponent(u.username), { enabled: enabled })
        .then(function () { A.toast("Compte " + (enabled ? "réactivé." : "désactivé.")); return loadUsers(); })
        .catch(function (err) { done(); A.flash($("users-msg"), err.message, "error"); });
    });
  }

  function removeUser(u, btn) {
    A.confirm({ title: "Supprimer " + (u.email || u.username) + " ?", ok: "Supprimer", danger: true,
      text: "Le compte est supprimé définitivement. Pour une absence temporaire, désactivez-le plutôt." })
      .then(function (yes) {
        if (!yes) { return; }
        var done = A.busy(btn);
        A.api("DELETE", "/admin/users/" + encodeURIComponent(u.username))
          .then(function () {
            if (editingUser && editingUser.username === u.username) { closeUserForm(); }
            A.toast("Compte supprimé.");
            return loadUsers();
          })
          .catch(function (err) { done(); A.flash($("users-msg"), err.message, "error"); });
      });
  }

  // --- Démarrage --------------------------------------------------------------------------------------------
  showDetail("empty");
  loadAgencies().then(function () {
    var wanted = new URLSearchParams(window.location.search).get("agency");
    var first = agencies.filter(function (a) { return a.agency_id === wanted; })[0] || agencies[0];
    if (first) { selectAgency(first.agency_id); }
  });
  loadUsers();  // aussi pour avertir avant de supprimer une agence qui a du personnel
  showTab(window.location.hash === "#personnel" ? "staff" : "agencies");
})();
