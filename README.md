# Doura — file d'attente virtuelle pour les services publics

Doura permet aux citoyens de prendre un ticket à distance dans une administration, de suivre leur position et
leur temps d'attente en temps réel, et d'être prévenus par e-mail quand leur tour arrive.
Plateforme 100 % serverless sur AWS, déployée entièrement par du code Python (Boto3).

> Projet ING-4-J-CIM-A, TEK-UP — « Architecture Cloud AWS » et « Approches Agiles ».
> Toutes les données de démonstration sont **fictives**. Le CIN n'est jamais stocké : seule une empreinte HMAC l'est.

---

## Architecture

| Service AWS | Rôle |
|---|---|
| **S3** (site statique) | Interfaces web : accueil, citoyen, agent, responsable, administration, écran public |
| **Cognito** | Comptes et rôles (CITIZEN, AGENT, MANAGER, ADMIN), inscription des citoyens avec code e-mail |
| **API Gateway** (REST) | 24 routes, autorisateur Cognito, CORS |
| **Lambda** (Python 3.12) | `health`, `agencies`, `tickets`, `queue`, `display` (sous-réseau privé) · `signup` (déclencheur Cognito) · `admin` (agences, guichets, comptes du personnel) |
| **DynamoDB** | Tables `agencies`, `tickets`, `control` ; compteurs atomiques et écritures conditionnelles |
| **VPC** | Sous-réseau privé sans NAT ; endpoints DynamoDB, S3 (passerelle) et SNS (interface) |
| **SNS** | E-mails au citoyen propriétaire du ticket (filtre par utilisateur) |
| **CloudWatch** | Tableau de bord de supervision, métriques métier (EMF), journaux JSON sans données personnelles (14 jours), 9 alarmes |

Contraintes AWS Academy Learner Lab respectées : région `us-east-1`, rôle `LabRole` uniquement (aucun rôle IAM
créé), une seule zone de disponibilité. Détail technique de l'API et du modèle de données : [docs/livrable3.md](docs/livrable3.md).

---

## Déploiement

**Prérequis :** Python 3.12+, un Learner Lab AWS Academy démarré.

1. **Cloner et installer**
   ```bash
   git clone <url-du-dépôt> && cd Doura-Smart-Virtual-Queue-Platform-for-Public-Services
   python -m venv .venv
   .venv\Scripts\activate            # Linux / macOS : source .venv/bin/activate
   pip install -r requirements-dev.txt
   ```

2. **Identifiants AWS** — Learner Lab → *AWS Details* → *AWS CLI* : copier le bloc dans `~/.aws/credentials`
   (à refaire à chaque nouvelle session du lab). Vérifier l'accès :
   ```bash
   python -m infra.check_access
   ```

3. **Déployer** (une commande, ≈ 2 minutes, relançable sans créer de doublon)
   ```bash
   python infra/deploy.py --stage demo
   ```
   La commande crée réseau, tables, SNS, site S3, Cognito, Lambdas, API, alarmes, données de test, puis lance
   un smoke test. Elle affiche à la fin l'URL du **site**, de l'**écran public** et de l'**API**
   (également enregistrées dans `infra/outputs-demo.json`).

4. **Options utiles**
   ```bash
   python infra/deploy.py --stage demo --only lambdas,s3_site,site_cfg   # redéployer une partie
   python infra/deploy.py --stage demo --only seed                       # remettre la file de démo à zéro (en début de journée)
   ```
   Variables facultatives : `DOURA_TEST_PASSWORD` (mot de passe des comptes de démo, valeur par défaut dans
   `infra/cognito.py`), `DOURA_ALERT_EMAILS` (adresses de l'équipe séparées par des virgules, abonnées aux seules
   alertes CloudWatch : chacun confirme l'e-mail « AWS Notification »), `DOURA_DEMO_EMAIL` (boîte de démo qui
   reçoit tous les e-mails de tickets et les alertes).

5. **Vérifier**
   ```bash
   pytest -q && flake8                                # tests sur AWS simulé (moto) et qualité du code
   python scripts/try_api.py --stage demo             # scénario complet sur l'API réelle
   ```

---

## Démonstration (interfaces web)

Guide complet de la démonstration, de bout en bout et depuis la console AWS :
[docs/console_demo.md](docs/console_demo.md).

Ouvrir l'URL **Site** affichée par le déploiement. Une seule page de connexion sert tous les rôles : après
connexion, chacun est redirigé vers son espace.

### Comptes et connexion

| Rôle | Compte | Comment se connecter |
|---|---|---|
| **Citoyen** | Votre **vraie adresse e-mail** | *Créer un compte citoyen* (lien sur la page de connexion), voir ci-dessous |
| **Agent de guichet** | `agent.tunis@doura.test` (agence AG-TUN-03) · `agent.ariana@doura.test` (AG-ARI-01) | Page de connexion, mot de passe `Doura#Demo2026` |
| **Responsable d'agence** | `manager.tunis@doura.test` (agence AG-TUN-03) | Page de connexion, mot de passe `Doura#Demo2026` |
| **Administrateur** | `admin@doura.test` | Page de connexion, mot de passe `Doura#Demo2026` |

**Citoyen : compte réel avec notifications e-mail**

1. *Créer un compte citoyen* : saisir une adresse e-mail réelle et un mot de passe (8 caractères minimum, avec
   majuscule, minuscule, chiffre et symbole).
2. Saisir le **code à 6 chiffres** reçu par e-mail (expéditeur `no-reply@verificationemail.com`).
3. Ouvrir l'e-mail **« AWS Notification - Subscription Confirmation »** et cliquer sur *Confirm subscription*
   (une seule fois). Sans cette étape, le compte fonctionne mais aucune notification n'est envoyée.
4. Le compte est automatiquement placé dans le rôle citoyen : il reçoit ensuite un e-mail à l'appel de son ticket,
   au service, en cas d'absence et à l'annulation, uniquement pour **ses** tickets.

Astuces : une adresse = un compte (avec Gmail, `nom+test1@gmail.com` crée un second compte dans la même boîte) ;
vérifier les courriers indésirables ; ne pas cliquer sur *Unsubscribe* dans les notifications.

**Agent, responsable et administrateur : comptes de démonstration**

- Créés automatiquement au déploiement (`infra/cognito.py`), avec des adresses fictives : ils ne reçoivent pas
  d'e-mail et l'inscription libre ne permet pas de créer ces rôles.
- Mot de passe commun : **`Doura#Demo2026`** (comptes fictifs de démonstration uniquement). Il peut être changé
  au déploiement avec la variable `DOURA_TEST_PASSWORD`.
- L'agence est liée au compte : un agent ne voit et n'appelle que les tickets de son agence.
- Pour jouer citoyen et agent en même temps, ouvrir l'espace agent dans une **fenêtre privée** (ou un autre
  navigateur) : chaque onglet garde sa propre session.

### Scénario

| # | Qui | Action | Résultat attendu |
|---|---|---|---|
| 1 | Citoyen | **Créer un compte** avec une vraie adresse e-mail, saisir le code reçu, puis cliquer *Confirm subscription* dans l'e-mail « AWS Notification » | Compte actif, notifications activées |
| 2 | Citoyen | Espace citoyen → agence *Tunis-Centre*, service **C**, CIN à 8 chiffres → *Prendre un ticket* | Ticket `C-00x`, position et attente estimée |
| 3 | Citoyen | Reprendre un ticket pour le même service | Refusé : un seul ticket actif par service |
| 4 | — | Ouvrir l'**écran public** dans un autre onglet | Nombre de personnes en attente par service |
| 5 | Agent | Fenêtre privée → espace agent, guichet **C03** → *Appeler le suivant* | Le ticket s'affiche à l'écran public ; le citoyen voit « C'est votre tour » **et reçoit un e-mail** |
| 6 | Agent | *Servi* (ou *Absent*) | Statut mis à jour chez le citoyen, e-mail de confirmation |
| 7 | Citoyen | Prendre un ticket service **D** puis *Annuler le ticket* | Statut « Annulé », e-mail d'annulation |
| 8 | Responsable | Espace responsable → ajouter, modifier puis supprimer un service ; fermer puis rouvrir un guichet | CRUD visible immédiatement ; suppression refusée si des citoyens attendent ; un guichet fermé n'appelle plus |
| 9 | Administrateur | Administration → *Nouvelle agence*, puis un service et un guichet | L'agence apparaît sur l'accueil et chez le citoyen |
| 10 | Administrateur | Onglet *Personnel* → *Nouveau compte* (agent de la nouvelle agence) | Mot de passe provisoire affiché ; à la première connexion, l'agent choisit son propre mot de passe |

Supervision : l'URL **Supervision** affichée par le déploiement ouvre le tableau de bord CloudWatch (console AWS
du Learner Lab) ; les compteurs du scénario y apparaissent en 1 à 3 minutes.

Vérifications côté AWS : DynamoDB (`doura-demo-tickets` : statut, `cin_hash` sans CIN), CloudWatch Logs
(`/aws/lambda/doura-demo-*` : événements `ticket_created`, `ticket_called`, `notification_sent`).

### Simulateur

Anime la démo (écran public, espaces agent et responsable, tableau de bord CloudWatch) et mesure les performances.
Rien n'est codé en dur : agences, services et guichets sont lus depuis `GET /agencies`. Les citoyens fictifs
(`sim.citoyen.<aléatoire>@doura.test`) et les agents virtuels (`sim.agent.<agence>.<guichet>@doura.test`) ont des
mots de passe générés, gardés dans `simulator/.state-<stage>.json` (ignoré par Git) ; ils ne reçoivent aucun e-mail.

```bash
# Facultatif : 1 à 4 adresses de l'équipe qui recevront les vrais e-mails « C'est votre tour »
# (utiliser un alias, ex. prenom+sim@gmail.com : le simulateur fixe le mot de passe de ces comptes).
export DOURA_SIM_TEAM_EMAILS="prenom+sim@gmail.com,autre+sim@gmail.com"
export DOURA_SIM_TEAM_PASSWORD="..."

python simulator/simulate.py --stage test setup --citizens 30     # comptes (identifiants du lab) ; idempotent
python simulator/simulate.py --stage test run --minutes 10 --speed 20 --arrivals 6 [--agency AG-TUN-03]
python simulator/simulate.py --stage test burst --tickets 50 --workers 10 --callers 4
python simulator/simulate.py --stage test cleanup [--team]       # supprime les comptes sim.* (--team : l'équipe)
```

- `setup` : chaque adresse de l'équipe reçoit un e-mail « Subscription Confirmation » à confirmer une fois.
- `run` : arrivées aléatoires (5 % d'annulations), un agent virtuel par guichet ouvert (8 % d'absents) ;
  `--speed 20` = une minute réelle pour 20 minutes simulées. Un compte de l'équipe prend un ticket toutes les
  `--team-every` minutes (3 par défaut). Les agents virtuels appellent aussi les tickets déjà en attente.
  Fermer un guichet depuis l'espace responsable l'arrête en moins de 30 s. Ctrl+C : arrêt propre.
- `burst` : choisit un service dont les files sont vides (aucun vrai ticket n'est appelé), crée les tickets en
  parallèle puis les fait appeler par plusieurs guichets à la fois ; vérifie l'absence de doublon, puis nettoie.
- Rapport : latence p50/p95/max et codes de réponse par route (429 = limite de concurrence Lambda du lab),
  enregistré dans `simulator/reports/`.

---

## Fonctionnalités réalisées

- **Infrastructure as code** : déploiement complet et idempotent en une commande (Boto3).
- **API REST sécurisée** : 24 routes, autorisation Cognito + contrôle du rôle et de l'agence dans chaque Lambda,
  validation des entrées, format d'erreur unique.
- **Tickets fiables** : numéros uniques (compteur atomique), un seul ticket actif par citoyen et service,
  appels simultanés sans doublon, position et attente estimée.
- **Espace citoyen** : inscription avec vérification e-mail, prise de ticket, suivi en temps réel, annulation.
- **Espace agent** : choix du guichet, appel du suivant, clôture (servi / absent), file d'attente de l'agence.
- **Espace responsable** : services de son agence (création, modification, suppression) et guichets
  (ajout, services traités, ouverture et fermeture).
- **Administration** : agences (création, modification, suppression), services et guichets de toutes les agences,
  comptes du personnel (création avec mot de passe provisoire, changement de rôle ou d'agence, désactivation,
  suppression). Changement du mot de passe provisoire à la première connexion.
- **Écran public** de la salle d'attente : derniers appels et nombre en attente, actualisé toutes les 5 s.
- **Notifications e-mail** personnelles (appel, service, absence, annulation), envoyées uniquement au propriétaire.
- **Données personnelles** : CIN haché (HMAC-SHA256), jamais renvoyé ni journalisé ; Lambdas en sous-réseau privé.
- **Supervision CloudWatch** : tableau de bord `doura-<stage>-supervision` (tickets pris, appelés, servis, absents,
  annulés ; attente moyenne et maximale ; durée au guichet ; par agence ; erreurs et durée des Lambdas ; trafic et
  erreurs de l'API ; état des alarmes ; dernières erreurs des journaux). Métriques métier publiées au format EMF
  (sans appel réseau depuis le sous-réseau privé). Alarmes : erreurs de chaque Lambda, erreurs 5XX de l'API,
  attente moyenne supérieure à 30 minutes ; alertes e-mail à l'équipe (`DOURA_ALERT_EMAILS`).
- **Simulateur** (`simulator/`) : citoyens fictifs et un agent virtuel par guichet qui animent une journée
  d'agence en temps accéléré ; test de charge (numéros uniques, aucun ticket appelé deux fois) ; rapport de latence.
- **Qualité** : 100 tests automatiques (pytest + moto), flake8, intégration continue GitHub Actions.

## Fonctionnalités à réaliser

- **Ouverture / fermeture des guichets** par l'agent lui-même (aujourd'hui : responsable ou administrateur).
- **Estimation d'attente** basée sur l'historique réel des temps de service.
- **Sécurité** : sel du CIN dans AWS Secrets Manager (actuellement variable d'environnement de la Lambda).

---

## Structure du dépôt

```
backend/common/       modules partagés : réponses HTTP, validation, notifications, métriques
backend/functions/    une Lambda par dossier (handler.py)
frontend/             site statique : accueil, connexion, inscription, citoyen, agent, responsable, admin, display
infra/                déploiement Boto3 (deploy.py + un module par service)
simulator/            simulateur de charge (setup, run, burst, cleanup)
scripts/              scénarios de démonstration sur l'API réelle
tests/                tests unitaires et de déploiement (moto)
docs/                 documentation technique et guides de démonstration
```

## Équipe

Houssem Ben Chabbeh · Houssem Eddine Sfaxi · Mohamed Massous · Adem Moslah
