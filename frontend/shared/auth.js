// Connexion Cognito et appels à l'API Doura, partagés par les espaces citoyen, agent et responsable.
// Responsable : Houssem.
//
// Connexion : flux USER_PASSWORD_AUTH du client web Cognito (sans secret), appelé directement en HTTPS,
// sans bibliothèque externe. Le jeton d'identité (IdToken) est gardé dans sessionStorage (effacé à la
// fermeture de l'onglet) et envoyé dans l'en-tête Authorization de chaque appel protégé.
// Le rôle (groupe Cognito) et l'agence (custom:agency_id) lus ici servent seulement à l'affichage :
// chaque Lambda les revérifie côté serveur.
(function () {
  "use strict";

  var cfg = window.DOURA_CONFIG;
  var STORAGE_KEY = "doura.session";

  // Page d'accueil de chaque rôle (chemins relatifs à la racine du site).
  var HOME_BY_ROLE = { CITIZEN: "citoyen/", AGENT: "agent/", MANAGER: "responsable/" };
  var ROLE_LABELS = { CITIZEN: "Citoyen", AGENT: "Agent de guichet", MANAGER: "Responsable d'agence", ADMIN: "Administrateur" };

  var COGNITO_ERRORS = {
    NotAuthorizedException: "E-mail ou mot de passe incorrect.",
    UserNotFoundException: "E-mail ou mot de passe incorrect.",
    UserNotConfirmedException: "Compte non confirmé.",
    PasswordResetRequiredException: "Réinitialisation du mot de passe requise.",
    TooManyRequestsException: "Trop de tentatives : réessayez dans un instant.",
    UsernameExistsException: "Un compte existe déjà avec cet e-mail.",
    InvalidPasswordException: "Mot de passe trop faible : 8 caractères minimum, avec majuscule, minuscule, chiffre et symbole.",
    CodeMismatchException: "Code incorrect : vérifiez le code reçu par e-mail.",
    ExpiredCodeException: "Code expiré : demandez un nouveau code.",
    LimitExceededException: "Trop de demandes : réessayez dans quelques minutes.",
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
    if (!cfg) { return Promise.reject(new Error("config.js introuvable : lancer infra/deploy.py.")); }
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
      throw new Error("Cognito injoignable : vérifiez la connexion Internet.");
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

  function login(email, password) {
    return cognito("InitiateAuth", {
      AuthFlow: "USER_PASSWORD_AUTH",
      AuthParameters: { USERNAME: email, PASSWORD: password }
    }).then(function (body) {
      return (function () {
        if (!body.AuthenticationResult) { throw new Error("Étape de connexion supplémentaire non prise en charge."); }
        var token = body.AuthenticationResult.IdToken;
        var claims = decodeJwt(token);
        var groups = claims["cognito:groups"] || [];
        var s = {
          token: token,
          exp: claims.exp,
          sub: claims.sub,
          email: claims.email,
          groups: groups,
          role: ["MANAGER", "AGENT", "CITIZEN", "ADMIN"].filter(function (g) { return groups.indexOf(g) >= 0; })[0] || null,
          agencyId: claims["custom:agency_id"] || null
        };
        sessionStorage.setItem(STORAGE_KEY, JSON.stringify(s));
        return s;
      })();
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
  function api(method, path, body) {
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
        if (r.status === 401) {
          sessionStorage.removeItem(STORAGE_KEY);
          var err401 = new Error("Session expirée : reconnectez-vous.");
          err401.status = 401;
          err401.code = "UNAUTHORIZED";
          throw err401;
        }
        if (r.status >= 400) {
          var err = new Error(data && data.error ? data.error.message : "Erreur HTTP " + r.status);
          err.status = r.status;
          err.code = data && data.error ? data.error.code : null;
          throw err;
        }
        return { status: r.status, body: data };
      });
    }, function () {
      throw new Error("API injoignable : vérifiez la connexion ou le déploiement.");
    });
  }

  // En-tête commun des espaces connectés : titre, utilisateur, rôle, agence, déconnexion.
  function renderHeader(s, title, rootPath) {
    var header = document.getElementById("app-header");
    if (!header) { return; }
    header.innerHTML =
      '<div class="app-header-inner">' +
      '  <a class="brand" href="' + (rootPath || "../") + '">Doura</a>' +
      '  <span class="app-title"></span>' +
      '  <span class="spacer"></span>' +
      '  <span class="user"><span class="user-email"></span><span class="pill role"></span></span>' +
      '  <button type="button" class="btn ghost small" id="logout-btn">Déconnexion</button>' +
      '</div>';
    header.querySelector(".app-title").textContent = title;
    header.querySelector(".user-email").textContent = s.email || "";
    header.querySelector(".role").textContent = ROLE_LABELS[s.role] + (s.agencyId ? " · " + s.agencyId : "");
    document.getElementById("logout-btn").addEventListener("click", function () { logout(rootPath); });
  }

  // Message d'état sous un formulaire ou une section.
  function flash(el, text, kind) {
    el.textContent = text || "";
    el.className = "flash-msg" + (kind ? " " + kind : "");
    el.hidden = !text;
  }

  function timeOf(iso) {
    if (!iso) { return "—"; }
    var d = new Date(iso);
    if (isNaN(d)) { return "—"; }
    return String(d.getHours()).padStart(2, "0") + ":" + String(d.getMinutes()).padStart(2, "0");
  }

  window.DouraAuth = {
    config: cfg,
    login: login,
    signUp: signUp,
    confirmSignUp: confirmSignUp,
    resendCode: resendCode,
    logout: logout,
    session: session,
    requireRole: requireRole,
    api: api,
    renderHeader: renderHeader,
    flash: flash,
    timeOf: timeOf,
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
