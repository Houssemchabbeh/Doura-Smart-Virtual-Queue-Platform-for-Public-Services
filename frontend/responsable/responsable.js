// Espace responsable d'agence - Responsable : Houssem.
// Routes : GET /agencies/{id}, GET /display (publiques) ; services et guichets de son agence
// (shared/editors.js). La Lambda revérifie le rôle MANAGER et l'agence du jeton.
(function () {
  "use strict";

  var A = window.DouraAuth;
  var s = A.requireRole(["MANAGER"]);
  if (!s) { return; }
  A.renderHeader(s, "Mon agence");

  var agencyId = s.agencyId;
  var loadMsg = document.getElementById("load-msg");
  var servicesEd = window.DouraEditors.services(document.getElementById("services-panel"), { onChanged: load });
  var countersEd = window.DouraEditors.counters(document.getElementById("counters-panel"), { onChanged: load });

  function load() {
    if (!agencyId) {
      document.getElementById("agency-line").textContent = "Ce compte n'est rattaché à aucune agence. Contactez l'administrateur.";
      document.getElementById("services-panel").hidden = true;
      document.getElementById("counters-panel").hidden = true;
      return Promise.resolve();
    }
    return Promise.all([
      A.api("GET", "/agencies/" + encodeURIComponent(agencyId)),
      A.api("GET", "/display?agency_id=" + encodeURIComponent(agencyId)).catch(function () { return { body: {} }; })
    ]).then(function (res) {
      var agency = res[0].body;
      var waiting = {};
      var total = 0;
      (res[1].body.waiting || []).forEach(function (w) { waiting[w.letter] = w.waiting; total += w.waiting; });
      document.getElementById("agency-name").textContent = agency.name;
      document.getElementById("agency-line").textContent = agency.address || agency.city || "";
      document.getElementById("waiting-total").textContent = res[1].body.waiting ? String(total) : "—";
      document.getElementById("display-link").href = "../display/index.html?agency=" + encodeURIComponent(agencyId);
      A.setHeaderContext(agency.name);
      A.flash(loadMsg, "");
      servicesEd.set(agency, waiting);
      countersEd.set(agency);
    }).catch(function (err) {
      A.flash(loadMsg, "Impossible de charger l'agence. " + err.message, "error");
    });
  }

  load();
  setInterval(function () {
    // L'attente change en continu ; on ne recharge pas pendant une saisie pour ne rien perdre.
    if (!document.querySelector("form:not([hidden])")) { load(); }
  }, 30000);
})();
