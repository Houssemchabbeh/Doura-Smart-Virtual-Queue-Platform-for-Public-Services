// Connexion Cognito, appels à l'API Doura et petits outils d'interface partagés par toutes les pages.
// Responsable : Houssem.
//
// Connexion : flux USER_PASSWORD_AUTH du client web Cognito (sans secret), appelé directement en HTTPS,
// sans bibliothèque externe. Premier accès d'un compte créé par l'administration : défi
// NEW_PASSWORD_REQUIRED (le mot de passe provisoire est remplacé). Le jeton d'identité (IdToken) est gardé
// dans sessionStorage (effacé à la fermeture de l'onglet) et envoyé dans l'en-tête Authorization.
// Le rôle (groupe Cognito) et l'agence (custom:agency_id) lus ici servent seulement à l'affichage :
// chaque Lambda les revérifie côté serveur.
(function () {
  "use strict";

  var cfg = window.DOURA_CONFIG;
  var STORAGE_KEY = "doura.session";

  // Page d'accueil de chaque rôle (chemins relatifs à la racine du site).
  var HOME_BY_ROLE = { CITIZEN: "citoyen/", AGENT: "agent/", MANAGER: "responsable/", ADMIN: "admin/" };
  var ROLE_LABELS = { CITIZEN: "Citoyen", AGENT: "Agent de guichet", MANAGER: "Responsable d'agence", ADMIN: "Administrateur" };
  var ROLE_ORDER = ["ADMIN", "MANAGER", "AGENT", "CITIZEN"];

  var COGNITO_ERRORS = {
    NotAuthorizedException: "E-mail ou mot de passe incorrect.",
    UserNotFoundException: "E-mail ou mot de passe incorrect.",
    UserNotConfirmedException: "Compte non activé : saisissez le code reçu par e-mail.",
    PasswordResetRequiredException: "Réinitialisation du mot de passe requise.",
    TooManyRequestsException: "Trop de tentatives. Réessayez dans un instant.",
    UsernameExistsException: "Un compte existe déjà avec cet e-mail.",
    InvalidPasswordException: "Mot de passe trop faible : 8 caractères minimum, avec majuscule, minuscule, chiffre et symbole.",
    CodeMismatchException: "Code incorrect. Vérifiez le code reçu par e-mail.",
    ExpiredCodeException: "Code expiré. Demandez un nouveau code.",
    LimitExceededException: "Trop de demandes. Réessayez dans quelques minutes.",
    CodeDeliveryFailureException: "L'e-mail de vérification n'a pas pu être envoyé à cette adresse.",
    InvalidParameterException: "Adresse e-mail ou mot de passe invalide."
  };

  function decodeJwt(token) {
    var part = token.split(".")[1].replace(/-/g, "+").replace(/_/g, "/");
    while (part.length % 4) { part += "="; }
    var json = decodeURIComponent(atob(part).split("").map(function (c) {
      return "%" + ("00" + c.charCodeAt(0).toString(16)).slice(-2);
    }).join(""));
    return JSON.parse(json);
  }

  function session() {
    try {
      var s = JSON.parse(sessionStorage.getItem(STORAGE_KEY));
      if (s && s.exp * 1000 > Date.now() + 30000) { return s; }  // marge de 30 s avant l'expiration
    } catch (e) { /* session illisible : on repart de zéro */ }
    sessionStorage.removeItem(STORAGE_KEY);
    return null;
  }

  // Appel d'une action publique de Cognito (sans jeton) : InitiateAuth, SignUp, ConfirmSignUp...
  function cognito(action, payload) {
    if (!cfg) { return Promise.reject(new Error("Configuration du site introuvable.")); }
    return fetch("https://cognito-idp." + cfg.region + ".amazonaws.com/", {
      method: "POST",
      headers: {
        "Content-Type": "application/x-amz-json-1.1",
        "X-Amz-Target": "AWSCognitoIdentityProviderService." + action
      },
      body: JSON.stringify(Object.assign({ ClientId: cfg.userPoolClientId }, payload))
    }).then(function (r) {
      return r.json().then(function (body) {
        if (!r.ok) {
          var type = String(body.__type || "").split("#").pop();
          var err = new Error(COGNITO_ERRORS[type] || body.message || "Opération impossible.");
          err.code = type;
          throw err;
        }
        return body;
      });
    }, function () {
      throw new Error("Service de connexion injoignable. Vérifiez votre connexion Internet.");
    });
  }

  // Inscription libre : crée un compte citoyen ; Cognito envoie un code de vérification à l'adresse.
  function signUp(email, password) {
    return cognito("SignUp", {
      Username: email,
      Password: password,
      UserAttributes: [{ Name: "email", Value: email }]
    });
  }

  function confirmSignUp(email, code) {
    return cognito("ConfirmSignUp", { Username: email, ConfirmationCode: code });
  }

  function resendCode(email) {
    return cognito("ResendConfirmationCode", { Username: email });
  }

  function storeSession(token) {
    var claims = decodeJwt(token);
    var groups = claims["cognito:groups"] || [];
    var s = {
      token: token,
      exp: claims.exp,
      sub: claims.sub,
      email: claims.email,
      groups: groups,
      role: ROLE_ORDER.filter(function (g) { return groups.indexOf(g) >= 0; })[0] || null,
      agencyId: claims["custom:agency_id"] || null
    };
    sessionStorage.setItem(STORAGE_KEY, JSON.stringify(s));
    return s;
  }

  // Renvoie la session, ou {challenge: "NEW_PASSWORD_REQUIRED", ...} pour un premier accès.
  function login(email, password) {
    return cognito("InitiateAuth", {
      AuthFlow: "USER_PASSWORD_AUTH",
      AuthParameters: { USERNAME: email, PASSWORD: password }
    }).then(function (body) {
      if (body.ChallengeName === "NEW_PASSWORD_REQUIRED") {
        var params = body.ChallengeParameters || {};
        return { challenge: body.ChallengeName, session: body.Session, username: params.USER_ID_FOR_SRP || email };
      }
      if (!body.AuthenticationResult) { throw new Error("Étape de connexion non prise en charge pour ce compte."); }
      return storeSession(body.AuthenticationResult.IdToken);
    });
  }

  function completeNewPassword(challenge, newPassword) {
    return cognito("RespondToAuthChallenge", {
      ChallengeName: "NEW_PASSWORD_REQUIRED",
      Session: challenge.session,
      ChallengeResponses: { USERNAME: challenge.username, NEW_PASSWORD: newPassword }
    }).then(function (body) {
      if (!body.AuthenticationResult) { throw new Error("Étape de connexion non prise en charge pour ce compte."); }
      return storeSession(body.AuthenticationResult.IdToken);
    });
  }

  function logout(rootPath) {
    sessionStorage.removeItem(STORAGE_KEY);
    window.location.href = (rootPath || "../") + "connexion/";
  }

  // Protège une page : redirige vers la connexion si pas de session ou mauvais rôle.
  function requireRole(roles, rootPath) {
    var s = session();
    var here = window.location.pathname.split("/").slice(-2, -1)[0] + "/";
    if (!s) {
      window.location.replace((rootPath || "../") + "connexion/?next=" + encodeURIComponent(here));
      return null;
    }
    if (roles.indexOf(s.role) < 0) {
      window.location.replace((rootPath || "../") + "connexion/?denied=" + encodeURIComponent(here));
      return null;
    }
    return s;
  }

  // Appel d'API : renvoie {status, body}. Lève une erreur (message en français) pour tout statut >= 400.
  // Une session expirée (401) renvoie vers la connexion.
  function api(method, path, body) {
    if (!cfg) { return Promise.reject(new Error("Configuration du site introuvable.")); }
    var s = session();
    var headers = {};
    if (s) { headers.Authorization = s.token; }
    if (body !== undefined) { headers["Content-Type"] = "application/json"; }
    return fetch(cfg.apiUrl + path, {
      method: method,
      headers: headers,
      body: body === undefined ? undefined : JSON.stringify(body)
    }).then(function (r) {
      return r.text().then(function (text) {
        var data = null;
        try { data = text ? JSON.parse(text) : null; } catch (e) { data = null; }
        if (r.status === 401 && s) {
          sessionStorage.removeItem(STORAGE_KEY);
          toast("Session expirée. Reconnectez-vous.", "error");
          setTimeout(function () { logout(); }, 1200);
        }
        if (r.status >= 400) {
          var err = new Error(data && data.error ? data.error.message : "Le service a répondu par une erreur (" + r.status + ").");
          err.status = r.status;
          err.code = data && data.error ? data.error.code : null;
          throw err;
        }
        return { status: r.status, body: data };
      });
    }, function () {
      throw new Error("Service injoignable. Vérifiez votre connexion Internet.");
    });
  }

  // --- Outils d'interface ---------------------------------------------------------------------------------

  // el("p", {className: "x", text: "..."}, [enfants]) : création d'élément sans innerHTML (pas d'injection).
  function el(tag, props, children) {
    var node = document.createElement(tag);
    Object.keys(props || {}).forEach(function (k) {
      var v = props[k];
      if (v === undefined || v === null || v === false) { return; }
      if (k === "text") { node.textContent = v; }
      else if (k === "className") { node.className = v; }
      else if (k.slice(0, 2) === "on") { node.addEventListener(k.slice(2), v); }
      else if (k in node && typeof v !== "string") { node[k] = v; }
      else { node.setAttribute(k, v === true ? "" : v); }
    });
    (children || []).forEach(function (c) {
      if (c === null || c === undefined || c === false) { return; }
      node.appendChild(typeof c === "string" || typeof c === "number" ? document.createTextNode(String(c)) : c);
    });
    return node;
  }

  function clear(node) { while (node.firstChild) { node.removeChild(node.firstChild); } return node; }

  // En-tête des espaces connectés : marque, titre, utilisateur, rôle, déconnexion.
  function renderHeader(s, title, rootPath) {
    var header = document.getElementById("app-header");
    if (!header) { return; }
    header.className = "topbar";
    clear(header).appendChild(el("div", { className: "topbar-in" }, [
      el("a", { className: "brand", href: rootPath || "../", text: "doura" }),
      el("span", { className: "topbar-title", text: title }),
      el("span", { className: "spacer" }),
      el("span", { className: "who" }, [
        el("span", { className: "who-mail", text: s.email || "" }),
        el("span", { className: "who-role", id: "who-role", text: ROLE_LABELS[s.role] || "" })
      ]),
      el("button", { type: "button", className: "btn btn-quiet btn-sm", text: "Se déconnecter",
        onclick: function () { logout(rootPath); } })
    ]));
  }

  // Complète la ligne du rôle avec le nom de l'agence, une fois chargé.
  function setHeaderContext(text) {
    var role = document.getElementById("who-role");
    var s = session();
    if (role && s) { role.textContent = (ROLE_LABELS[s.role] || "") + (text ? " · " + text : ""); }
  }

  // Message sous un formulaire ou une section (vide = masqué).
  function flash(node, text, kind) {
    node.textContent = text || "";
    node.className = "notice" + (kind ? " " + kind : "");
    node.setAttribute("role", kind === "error" ? "alert" : "status");
  }

  // Message bref en bas de l'écran, confirmant une action.
  function toast(text, kind) {
    var box = document.getElementById("toasts");
    if (!box) {
      box = el("div", { id: "toasts", className: "toasts", "aria-live": "polite" });
      document.body.appendChild(box);
    }
    var t = el("div", { className: "toast" + (kind ? " " + kind : ""), text: text });
    box.appendChild(t);
    setTimeout(function () { if (t.parentNode) { t.parentNode.removeChild(t); } }, kind === "error" ? 6000 : 3500);
  }

  // Confirmation avant une action irréversible : renvoie une promesse de booléen.
  function confirmAction(opts) {
    return new Promise(function (resolve) {
      var dlg = el("dialog", { className: "confirm" });
      if (typeof dlg.showModal !== "function") { resolve(window.confirm(opts.text || opts.title)); return; }
      var done = function (value) { dlg.close(); dlg.remove(); resolve(value); };
      dlg.appendChild(el("h2", { text: opts.title }));
      if (opts.text) { dlg.appendChild(el("p", { text: opts.text })); }
      var ok = el("button", { type: "button", className: "btn" + (opts.danger ? " btn-danger-solid" : ""),
        text: opts.ok || "Confirmer", onclick: function () { done(true); } });
      dlg.appendChild(el("div", { className: "actions actions-end" }, [
        el("button", { type: "button", className: "btn btn-quiet", text: opts.cancel || "Annuler",
          onclick: function () { done(false); } }),
        ok
      ]));
      dlg.addEventListener("cancel", function (e) { e.preventDefault(); done(false); });
      document.body.appendChild(dlg);
      dlg.showModal();
      ok.focus();
    });
  }

  // Bouton occupé pendant une requête : désactivé, libellé provisoire, puis restauré.
  function busy(btn, label) {
    var original = btn.textContent;
    btn.disabled = true;
    if (label) { btn.textContent = label; }
    // Le libellé n'est rétabli que s'il n'a pas été changé entre-temps (ex. « Créer » devenu « Enregistrer »).
    return function () { btn.disabled = false; if (!label || btn.textContent === label) { btn.textContent = original; } };
  }

  function timeOf(iso, withSeconds) {
    if (!iso) { return "—"; }
    var d = iso instanceof Date ? iso : new Date(iso);
    if (isNaN(d)) { return "—"; }
    var p = function (n) { return String(n).padStart(2, "0"); };
    return p(d.getHours()) + ":" + p(d.getMinutes()) + (withSeconds ? ":" + p(d.getSeconds()) : "");
  }

  // Règles de mot de passe du user pool (infra/cognito.py), vérifiées avant l'envoi.
  var PASSWORD_RULES = [
    ["len", "8 caractères minimum", function (p) { return p.length >= 8; }],
    ["upper", "une majuscule", function (p) { return /[A-Z]/.test(p); }],
    ["lower", "une minuscule", function (p) { return /[a-z]/.test(p); }],
    ["digit", "un chiffre", function (p) { return /\d/.test(p); }],
    ["symbol", "un symbole", function (p) { return /[^A-Za-z0-9]/.test(p); }]
  ];
  function passwordOk(p) { return PASSWORD_RULES.every(function (r) { return r[2](p); }); }

  // Liste des règles mise à jour pendant la saisie.
  function bindPasswordRules(input, list) {
    clear(list);
    var items = PASSWORD_RULES.map(function (r) { var li = el("li", { text: r[1] }); list.appendChild(li); return li; });
    var update = function () {
      PASSWORD_RULES.forEach(function (r, i) { items[i].className = r[2](input.value) ? "ok" : ""; });
    };
    input.addEventListener("input", update);
    update();
  }

  window.DouraAuth = {
    config: cfg,
    login: login,
    completeNewPassword: completeNewPassword,
    signUp: signUp,
    confirmSignUp: confirmSignUp,
    resendCode: resendCode,
    logout: logout,
    session: session,
    requireRole: requireRole,
    api: api,
    el: el,
    clear: clear,
    renderHeader: renderHeader,
    setHeaderContext: setHeaderContext,
    flash: flash,
    toast: toast,
    confirm: confirmAction,
    busy: busy,
    timeOf: timeOf,
    passwordOk: passwordOk,
    bindPasswordRules: bindPasswordRules,
    homeFor: function (role) { return HOME_BY_ROLE[role] || null; },
    roleLabel: function (role) { return ROLE_LABELS[role] || role; },
    STATUS_LABELS: {
      WAITING: "En attente",
      CALLED: "Appelé",
      SERVED: "Servi",
      NO_SHOW: "Absent",
      CANCELLED: "Annulé"
    }
  };
})();
