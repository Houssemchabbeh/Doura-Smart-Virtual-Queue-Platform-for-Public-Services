// Éditeurs partagés par l'espace responsable et l'administration : services et guichets d'une agence.
// Responsable : Houssem.
// Routes : POST /agencies/{id}/services, PUT et DELETE /agencies/{id}/services/{lettre} (agencies),
//          POST /agencies/{id}/counters, PUT et DELETE /agencies/{id}/counters/{guichet} (admin).
// Usage : var ed = DouraEditors.services(conteneur, {onChanged: recharger}); ed.set(agence, attente);
(function () {
  "use strict";

  var A = window.DouraAuth;
  var el = A.el;
  var LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ".split("");

  function codeFrom(name) {
    return name.normalize("NFD").replace(/[̀-ͯ]/g, "").toUpperCase()
      .replace(/[^A-Z]+/g, "_").replace(/^_+|_+$/g, "").slice(0, 30);
  }

  function field(label, input, help) {
    return el("div", { className: "field" }, [
      el("label", { htmlFor: input.id, text: label }), input, help ? el("span", { className: "help", text: help }) : null
    ]);
  }

  // --- Services ---------------------------------------------------------------------------------------------
  function services(root, opts) {
    var agency = null;
    var waiting = {};
    var editing = null;      // lettre en cours de modification, "" pour un nouveau service, null si fermé
    var codeTouched = false;

    var tbody = el("tbody");
    var addBtn = el("button", { type: "button", className: "btn btn-sm", text: "Ajouter un service" });
    var msg = el("p", { className: "notice" });

    var fLetter = el("select", { id: uid("letter") });
    var fName = el("input", { id: uid("name"), type: "text", maxLength: 80, autocomplete: "off" });
    var fCode = el("input", { id: uid("code"), type: "text", maxLength: 30, autocomplete: "off" });
    var fHours = el("input", { id: uid("hours"), type: "text", maxLength: 60 });
    var fAvg = el("input", { id: uid("avg"), type: "number", min: "1", max: "120", step: "1" });
    var fDocs = el("textarea", { id: uid("docs"), rows: 3 });
    var formTitle = el("h3");
    var saveBtn = el("button", { type: "submit", className: "btn" });
    var formMsg = el("p", { className: "notice" });
    var form = el("form", { className: "panel-form", noValidate: true, hidden: true }, [
      el("hr", { className: "sep" }),
      formTitle,
      el("div", { className: "field-row", style: "margin-top:16px" }, [
        field("Lettre des tickets", fLetter),
        field("Durée moyenne (minutes)", fAvg, "Sert à estimer l'attente.")
      ]),
      field("Nom du service", fName),
      field("Code", fCode, "Majuscules et _ uniquement, par exemple ETAT_CIVIL."),
      field("Horaires", fHours),
      field("Pièces à apporter", fDocs, "Une par ligne, 10 au maximum."),
      el("div", { className: "actions" }, [
        saveBtn, el("button", { type: "button", className: "btn btn-quiet", text: "Annuler", onclick: closeForm })
      ]),
      formMsg
    ]);

    root.appendChild(el("div", { className: "panel-head" }, [
      el("div", {}, [el("h2", { text: "Services" }), el("p", { text: "Ce que les citoyens peuvent choisir en prenant un ticket." })]),
      addBtn
    ]));
    root.appendChild(el("div", { className: "table-wrap" }, [el("table", { className: "data" }, [
      el("thead", {}, [el("tr", {}, ["Lettre", "Service", "Horaires", "Durée", "Pièces", "En attente", ""].map(function (h) {
        return el("th", { text: h });
      }))]),
      tbody
    ])]));
    root.appendChild(msg);
    root.appendChild(form);

    fName.addEventListener("input", function () { if (!codeTouched) { fCode.value = codeFrom(fName.value); } });
    fCode.addEventListener("input", function () { codeTouched = true; fCode.value = fCode.value.toUpperCase(); });
    addBtn.addEventListener("click", function () { openForm(null); });

    function render() {
      A.clear(tbody);
      if (!agency.services.length) {
        tbody.appendChild(el("tr", {}, [el("td", { colSpan: 7, className: "empty" }, [
          el("strong", { text: "Aucun service" }), "Ajoutez un premier service pour que les citoyens puissent prendre un ticket."
        ])]));
        return;
      }
      agency.services.forEach(function (sv) {
        var docs = (sv.required_documents || []).join(", ");
        tbody.appendChild(el("tr", { className: editing === sv.letter ? "is-editing" : "" }, [
          el("td", { className: "letter-cell", text: sv.letter }),
          el("td", {}, [el("strong", { text: sv.name }), el("div", { className: "mono-id", text: sv.code })]),
          el("td", { text: sv.hours }),
          el("td", { text: sv.avg_service_min + " min" }),
          el("td", { className: "small", text: docs || "Aucune" }),
          el("td", { text: waiting[sv.letter] === undefined ? "—" : String(waiting[sv.letter]) }),
          el("td", { className: "end" }, [
            el("button", { type: "button", className: "btn btn-quiet btn-sm", text: "Modifier",
              onclick: function () { openForm(sv); } }),
            el("button", { type: "button", className: "btn btn-danger btn-sm", text: "Supprimer",
              onclick: function (e) { remove(sv, e.currentTarget); } })
          ])
        ]));
      });
    }

    function openForm(sv) {
      editing = sv ? sv.letter : "";
      codeTouched = !!sv;
      A.clear(fLetter);
      var used = agency.services.map(function (x) { return x.letter; });
      (sv ? [sv.letter] : LETTERS.filter(function (l) { return used.indexOf(l) < 0; })).forEach(function (l) {
        fLetter.appendChild(el("option", { value: l, text: l }));
      });
      fLetter.disabled = !!sv;  // la lettre est la clé du service : non modifiable
      fName.value = sv ? sv.name : "";
      fCode.value = sv ? sv.code : "";
      fHours.value = sv ? sv.hours : "Lun-Ven 08:00-16:00";
      fAvg.value = sv ? sv.avg_service_min : 5;
      fDocs.value = sv ? (sv.required_documents || []).join("\n") : "";
      formTitle.textContent = sv ? "Modifier le service " + sv.letter : "Nouveau service";
      saveBtn.textContent = sv ? "Enregistrer" : "Ajouter le service";
      A.flash(formMsg, "");
      form.hidden = false;
      render();
      fName.focus();
    }

    function closeForm() {
      editing = null;
      form.hidden = true;
      A.flash(formMsg, "");
      if (agency) { render(); }
    }

    // Mêmes règles que backend/common/doura_validation.py : l'API reste la référence.
    form.addEventListener("submit", function (e) {
      e.preventDefault();
      var d = {
        code: fCode.value.trim().toUpperCase(),
        name: fName.value.trim(),
        hours: fHours.value.trim(),
        required_documents: fDocs.value.split("\n").map(function (x) { return x.trim(); }).filter(Boolean),
        avg_service_min: parseInt(fAvg.value, 10)
      };
      var bad = [];
      if (!editing && !/^[A-Z]$/.test(fLetter.value)) { bad.push("la lettre"); }
      if (d.name.length < 3 || d.name.length > 80) { bad.push("un nom de 3 à 80 caractères"); }
      if (!/^[A-Z_]{3,30}$/.test(d.code)) { bad.push("un code de 3 à 30 majuscules ou _"); }
      if (d.hours.length < 5 || d.hours.length > 60) { bad.push("des horaires de 5 à 60 caractères"); }
      if (!(d.avg_service_min >= 1 && d.avg_service_min <= 120)) { bad.push("une durée de 1 à 120 minutes"); }
      if (d.required_documents.length > 10 ||
          d.required_documents.some(function (x) { return x.length < 2 || x.length > 80; })) {
        bad.push("au plus 10 pièces de 2 à 80 caractères");
      }
      if (bad.length) { A.flash(formMsg, "Indiquez " + bad.join(", ") + ".", "error"); return; }

      var base = "/agencies/" + encodeURIComponent(agency.agency_id) + "/services";
      var letter = editing;
      var done = A.busy(saveBtn, "Enregistrement…");
      var req = letter ?
        A.api("PUT", base + "/" + encodeURIComponent(letter), d) :
        A.api("POST", base, Object.assign({ letter: fLetter.value }, d));
      req.then(function (res) {
        closeForm();
        A.toast(letter ? "Service " + letter + " enregistré." : "Service " + res.body.letter + " ajouté.");
        return opts.onChanged();
      }).catch(function (err) { A.flash(formMsg, err.message, "error"); }).then(done);
    });

    function remove(sv, btn) {
      A.confirm({ title: "Supprimer le service " + sv.letter + " ?", danger: true, ok: "Supprimer",
        text: sv.name + " ne sera plus proposé aux citoyens. Les guichets qui le traitent ne l'appelleront plus." })
        .then(function (yes) {
          if (!yes) { return; }
          var done = A.busy(btn);
          A.api("DELETE", "/agencies/" + encodeURIComponent(agency.agency_id) + "/services/" + encodeURIComponent(sv.letter))
            .then(function () {
              if (editing === sv.letter) { closeForm(); }
              A.toast("Service " + sv.letter + " supprimé.");
              return opts.onChanged();
            })
            .catch(function (err) {
              done();
              A.flash(msg, err.code === "SERVICE_HAS_WAITING_TICKETS" ?
                "Suppression impossible : " + (waiting[sv.letter] || "des") + " citoyen(s) attendent encore pour " +
                sv.name + " aujourd'hui." : err.message, "error");
            });
        });
    }

    return {
      set: function (a, w) {
        agency = a;
        waiting = w || {};
        A.flash(msg, "");
        if (editing && !a.services.some(function (x) { return x.letter === editing; })) { closeForm(); }
        render();
      }
    };
  }

  // --- Guichets ---------------------------------------------------------------------------------------------
  function counters(root, opts) {
    var agency = null;
    var editing = null;   // identifiant du guichet modifié, "" pour un nouveau, null si fermé

    var list = el("ul", { className: "rows" });
    var addBtn = el("button", { type: "button", className: "btn btn-sm", text: "Ajouter un guichet" });
    var msg = el("p", { className: "notice" });
    var fId = el("input", { id: uid("counter"), type: "text", maxLength: 3, autocomplete: "off" });
    var fServices = el("div", { className: "choices-inline" });
    var fOpen = el("input", { type: "checkbox", id: uid("open") });
    var formTitle = el("h3");
    var saveBtn = el("button", { type: "submit", className: "btn" });
    var formMsg = el("p", { className: "notice" });
    var form = el("form", { noValidate: true, hidden: true }, [
      el("hr", { className: "sep" }),
      formTitle,
      el("div", { style: "margin-top:16px" }, [field("Numéro du guichet", fId, "C suivi de deux chiffres, par exemple C05.")]),
      el("div", { className: "field" }, [el("span", { className: "label", text: "Services traités" }), fServices]),
      el("label", { className: "check" }, [fOpen, "Guichet ouvert"]),
      el("div", { className: "actions" }, [
        saveBtn, el("button", { type: "button", className: "btn btn-quiet", text: "Annuler", onclick: closeForm })
      ]),
      formMsg
    ]);

    root.appendChild(el("div", { className: "panel-head" }, [
      el("div", {}, [el("h2", { text: "Guichets" }), el("p", { text: "Un guichet fermé n'appelle plus de tickets." })]),
      addBtn
    ]));
    root.appendChild(list);
    root.appendChild(msg);
    root.appendChild(form);
    addBtn.addEventListener("click", function () { openForm(null); });

    function serviceName(letter) {
      var sv = agency.services.filter(function (x) { return x.letter === letter; })[0];
      return sv ? sv.name : "service supprimé";
    }

    function render() {
      A.clear(list);
      addBtn.disabled = !agency.services.length;
      addBtn.title = agency.services.length ? "" : "Ajoutez d'abord un service.";
      if (!agency.counters.length) {
        list.appendChild(el("li", { className: "empty" }, [el("div", {}, [
          el("strong", { text: "Aucun guichet" }),
          agency.services.length ? "Ajoutez un guichet pour que les agents puissent appeler les tickets." :
            "Ajoutez d'abord un service, puis les guichets qui le traitent."
        ])]));
        return;
      }
      agency.counters.forEach(function (c) {
        var toggle = el("button", { type: "button", className: "btn btn-quiet btn-sm", text: c.open ? "Fermer" : "Ouvrir",
          onclick: function () { setOpen(c, !c.open, toggle); } });
        list.appendChild(el("li", { className: editing === c.counter_id ? "is-editing" : "" }, [
          el("div", { style: "display:flex;gap:16px;align-items:center;min-width:0" }, [
            el("span", { className: "num", style: "font-size:1.5rem;min-width:3.2ch", text: c.counter_id }),
            el("div", { style: "min-width:0" }, [
              el("span", { className: "badge " + (c.open ? "on" : "off"), text: c.open ? "Ouvert" : "Fermé" }),
              el("div", { className: "small muted", style: "margin-top:4px",
                text: c.services.map(function (l) { return l + " · " + serviceName(l); }).join(", ") })
            ])
          ]),
          el("div", { className: "end", style: "display:flex;gap:6px;flex-wrap:wrap;justify-content:flex-end" }, [
            toggle,
            el("button", { type: "button", className: "btn btn-quiet btn-sm", text: "Modifier", onclick: function () { openForm(c); } }),
            el("button", { type: "button", className: "btn btn-danger btn-sm", text: "Supprimer",
              onclick: function (e) { remove(c, e.currentTarget); } })
          ])
        ]));
      });
    }

    function nextId() {
      var used = agency.counters.map(function (c) { return c.counter_id; });
      for (var i = 1; i < 100; i++) {
        var id = "C" + String(i).padStart(2, "0");
        if (used.indexOf(id) < 0) { return id; }
      }
      return "";
    }

    function openForm(c) {
      editing = c ? c.counter_id : "";
      fId.value = c ? c.counter_id : nextId();
      fId.disabled = !!c;
      fOpen.checked = c ? !!c.open : true;
      A.clear(fServices);
      agency.services.forEach(function (sv) {
        var box = el("input", { type: "checkbox", value: sv.letter });
        box.checked = c ? c.services.indexOf(sv.letter) >= 0 : false;
        fServices.appendChild(el("label", { className: "check", style: "margin:6px 0" }, [box, sv.letter + " · " + sv.name]));
      });
      formTitle.textContent = c ? "Modifier le guichet " + c.counter_id : "Nouveau guichet";
      saveBtn.textContent = c ? "Enregistrer" : "Ajouter le guichet";
      A.flash(formMsg, "");
      form.hidden = false;
      render();
      (c ? fServices.querySelector("input") : fId).focus();
    }

    function closeForm() {
      editing = null;
      form.hidden = true;
      A.flash(formMsg, "");
      if (agency) { render(); }
    }

    function base() { return "/agencies/" + encodeURIComponent(agency.agency_id) + "/counters"; }

    form.addEventListener("submit", function (e) {
      e.preventDefault();
      var id = fId.value.trim().toUpperCase();
      var letters = Array.prototype.filter.call(fServices.querySelectorAll("input"), function (b) { return b.checked; })
        .map(function (b) { return b.value; });
      if (!editing && !/^C\d{2}$/.test(id)) { A.flash(formMsg, "Numéro de guichet invalide : C suivi de deux chiffres.", "error"); return; }
      if (!letters.length) { A.flash(formMsg, "Choisissez au moins un service.", "error"); return; }
      var current = editing;
      var done = A.busy(saveBtn, "Enregistrement…");
      var req = current ?
        A.api("PUT", base() + "/" + encodeURIComponent(current), { services: letters, open: fOpen.checked }) :
        A.api("POST", base(), { counter_id: id, services: letters, open: fOpen.checked });
      req.then(function () {
        closeForm();
        A.toast("Guichet " + (current || id) + (current ? " enregistré." : " ajouté."));
        return opts.onChanged();
      }).catch(function (err) { A.flash(formMsg, err.message, "error"); }).then(done);
    });

    function setOpen(c, open, btn) {
      var done = A.busy(btn);
      A.api("PUT", base() + "/" + encodeURIComponent(c.counter_id), { open: open })
        .then(function () {
          A.toast("Guichet " + c.counter_id + (open ? " ouvert." : " fermé."));
          return opts.onChanged();
        })
        .catch(function (err) { done(); A.flash(msg, err.message, "error"); });
    }

    function remove(c, btn) {
      A.confirm({ title: "Supprimer le guichet " + c.counter_id + " ?", danger: true, ok: "Supprimer",
        text: "Les agents ne pourront plus le choisir. Pour une pause, fermez-le plutôt." })
        .then(function (yes) {
          if (!yes) { return; }
          var done = A.busy(btn);
          A.api("DELETE", base() + "/" + encodeURIComponent(c.counter_id))
            .then(function () {
              if (editing === c.counter_id) { closeForm(); }
              A.toast("Guichet " + c.counter_id + " supprimé.");
              return opts.onChanged();
            })
            .catch(function (err) { done(); A.flash(msg, err.message, "error"); });
        });
    }

    return {
      set: function (a) {
        agency = a;
        A.flash(msg, "");
        if (editing && !a.counters.some(function (x) { return x.counter_id === editing; })) { closeForm(); }
        render();
      }
    };
  }

  var seq = 0;
  function uid(name) { seq += 1; return "ed-" + name + "-" + seq; }

  window.DouraEditors = { services: services, counters: counters };
})();
