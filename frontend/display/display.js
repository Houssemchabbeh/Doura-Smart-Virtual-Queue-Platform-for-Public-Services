// Écran d'affichage public : interroge GET /display toutes les N secondes (5 par défaut).
// Page publique : aucune authentification. Mode hors ligne : ?demo=1 (voir demo.js).
// Responsable : Adem.
(function () {
  "use strict";

  var cfg = window.DOURA_CONFIG;
  var statusEl = document.getElementById("status");
  var progressEl = document.getElementById("refresh-progress");
  var params = new URLSearchParams(window.location.search);
  var demoMode = params.get("demo") === "1" || !cfg;
  var refreshSeconds = (cfg && cfg.refreshSeconds) || 5;
  var LIMIT = 5;  // les 5 derniers tickets appelés
  var lastShown = null;
  var failures = 0;

  // Libellés de secours ; les noms à jour viennent de la réponse (liste « waiting »).
  var serviceNames = {
    LEGALISATION: "Légalisation de signature",
    ETAT_CIVIL: "Extrait d'état civil",
    PAIEMENT: "Paiement de factures et taxes",
    RECLAMATION: "Réclamations"
  };

  function pad(n) { return String(n).padStart(2, "0"); }

  function node(tag, className, text) {
    var n = document.createElement(tag);
    if (className) { n.className = className; }
    if (text !== undefined) { n.textContent = text; }
    return n;
  }

  function setStatus(text, isError) {
    statusEl.textContent = text;
    statusEl.className = isError ? "status-text error" : "status-text";
  }

  function tick() {
    var now = new Date();
    document.getElementById("clock").textContent = pad(now.getHours()) + ":" + pad(now.getMinutes());
  }

  function timeOf(iso, withSeconds) {
    if (!iso) { return ""; }
    var d = new Date(iso);
    if (isNaN(d)) { return ""; }
    return pad(d.getHours()) + ":" + pad(d.getMinutes()) + (withSeconds ? ":" + pad(d.getSeconds()) : "");
  }

  // Barre de progression : se vide en refreshSeconds, relancée à chaque actualisation.
  function restartProgress() {
    progressEl.style.animation = "none";
    void progressEl.offsetWidth;
    progressEl.style.animation = "countdown " + refreshSeconds + "s linear forwards";
  }

  function render(data) {
    var name = data.agency_name || data.agency_id;
    document.getElementById("agency-name").textContent = name;
    document.title = "Doura · " + name;
    (data.waiting || []).forEach(function (w) { if (w.service && w.name) { serviceNames[w.service] = w.name; } });

    var called = (data.called || []).slice(0, LIMIT);
    var current = called[0];
    var numberEl = document.getElementById("current-number");
    numberEl.textContent = current ? current.number : "—";
    document.getElementById("current-counter").textContent = current ? (current.counter_id || "—") : "—";
    document.getElementById("current-service").textContent = current ? (serviceNames[current.service] || current.service || "") :
      "Aucun ticket appelé pour l'instant.";

    // Nouvel appel : faire clignoter le numéro pour attirer l'attention.
    var key = current ? current.number + "|" + current.called_at : null;
    if (key && key !== lastShown) {
      if (lastShown !== null) {
        numberEl.classList.remove("flash");
        void numberEl.offsetWidth;  // relance l'animation
        numberEl.classList.add("flash");
      }
      lastShown = key;
    }

    var list = document.getElementById("history");
    list.textContent = "";
    if (called.length <= 1) { list.appendChild(node("li", "empty", "Aucun appel précédent.")); }
    called.slice(1).forEach(function (t) {
      var li = node("li");
      li.appendChild(node("span", "n", t.number));
      var c = node("span", "c");
      c.appendChild(node("small", "", "guichet"));
      c.appendChild(document.createTextNode(t.counter_id || "—"));
      li.appendChild(c);
      li.appendChild(node("span", "t", timeOf(t.called_at)));
      list.appendChild(li);
    });

    // Nombre de personnes en attente par service.
    var waitingEl = document.getElementById("waiting");
    waitingEl.textContent = "";
    (data.waiting || []).forEach(function (w) {
      var li = node("li");
      li.appendChild(node("span", "l", w.letter));
      li.appendChild(node("span", "s", w.name || w.service));
      li.appendChild(node("span", "w", String(w.waiting)));
      waitingEl.appendChild(li);
    });
    document.getElementById("waiting-label").hidden = !(data.waiting && data.waiting.length);
  }

  function fetchApi(agency) {
    return fetch(cfg.apiUrl + "/display?agency_id=" + encodeURIComponent(agency))
      .then(function (r) {
        return r.json().then(function (body) { return { ok: r.ok, status: r.status, body: body }; });
      })
      .then(function (res) {
        if (!res.ok) {
          var err = new Error(res.body && res.body.error ? res.body.error.message : "HTTP " + res.status);
          err.status = res.status;
          throw err;
        }
        return res.body;
      });
  }

  function refresh(agency) {
    restartProgress();
    var source = demoMode ? window.DOURA_DEMO.fetchDisplay(agency) : fetchApi(agency);
    source
      .then(function (body) {
        failures = 0;
        render(body);
        setStatus("Mis à jour à " + timeOf(body.generated_at, true), false);
      })
      .catch(function (err) {
        failures += 1;
        if (err.status === 404) {
          document.getElementById("agency-name").textContent = "Agence inconnue";
          setStatus("Cette agence n'existe pas. Vérifiez l'adresse de l'écran.", true);
          return;
        }
        setStatus(failures > 1 ? "Connexion perdue. Nouvel essai dans " + refreshSeconds + " s." :
          "Actualisation en cours…", failures > 1);
      });
  }

  tick();
  setInterval(tick, 10000);

  if (demoMode) { document.getElementById("demo-badge").hidden = false; }
  var agency = params.get("agency") || (cfg && cfg.defaultAgency) || "AG-TUN-03";
  refresh(agency);
  setInterval(function () { refresh(agency); }, refreshSeconds * 1000);
})();
