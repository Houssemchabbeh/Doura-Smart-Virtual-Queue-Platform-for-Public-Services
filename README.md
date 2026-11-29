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
| **S3** (site statique) | Interfaces web : citoyen, agent, responsable, écran public |
| **Cognito** | Comptes et rôles (CITIZEN, AGENT, MANAGER), inscription des citoyens avec code e-mail |
| **API Gateway** (REST) | 14 routes, autorisateur Cognito, CORS |
| **Lambda** (Python 3.12) | `health`, `agencies`, `tickets`, `queue`, `display` (sous-réseau privé) · `signup` (déclencheur Cognito) |
| **DynamoDB** | Tables `agencies`, `tickets`, `control` ; compteurs atomiques et écritures conditionnelles |
| **VPC** | Sous-réseau privé sans NAT ; endpoints DynamoDB, S3 (passerelle) et SNS (interface) |
| **SNS** | E-mails au citoyen propriétaire du ticket (filtre par utilisateur) |
| **CloudWatch** | Journaux JSON sans données personnelles, une alarme d'erreurs par Lambda |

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
   `infra/cognito.py`), `DOURA_DEMO_EMAIL` (boîte de l'équipe abonnée aux alertes CloudWatch).

5. **Vérifier**
   ```bash
   pytest -q && flake8                                # tests sur AWS simulé (moto) et qualité du code
   python scripts/try_api.py --stage demo             # scénario complet sur l'API réelle
   ```

---

## Démonstration (interfaces web)

Ouvrir l'URL **Site** affichée par le déploiement. Comptes de démonstration (fictifs) :
`agent.tunis@doura.test` (agent, agence AG-TUN-03) et `manager.tunis@doura.test` (responsable).

| # | Qui | Action | Résultat attendu |
|---|---|---|---|
| 1 | Citoyen | **Créer un compte** avec une vraie adresse e-mail, saisir le code reçu, puis cliquer *Confirm subscription* dans l'e-mail « AWS Notification » | Compte actif, notifications activées |
| 2 | Citoyen | Espace citoyen → agence *Tunis-Centre*, service **C**, CIN à 8 chiffres → *Prendre un ticket* | Ticket `C-00x`, position et attente estimée |
| 3 | Citoyen | Reprendre un ticket pour le même service | Refusé : un seul ticket actif par service |
| 4 | — | Ouvrir l'**écran public** dans un autre onglet | Nombre de personnes en attente par service |
| 5 | Agent | Fenêtre privée → espace agent, guichet **C03** → *Appeler le suivant* | Le ticket s'affiche à l'écran public ; le citoyen voit « C'est votre tour » **et reçoit un e-mail** |
| 6 | Agent | *Servi* (ou *Absent*) | Statut mis à jour chez le citoyen, e-mail de confirmation |
| 7 | Citoyen | Prendre un ticket service **D** puis *Annuler le ticket* | Statut « Annulé », e-mail d'annulation |
| 8 | Responsable | Espace responsable → ajouter, modifier puis supprimer un service | CRUD visible immédiatement ; suppression refusée si des citoyens attendent |

Vérifications côté AWS : DynamoDB (`doura-demo-tickets` : statut, `cin_hash` sans CIN), CloudWatch Logs
(`/aws/lambda/doura-demo-*` : événements `ticket_created`, `ticket_called`, `notification_sent`).

---

## Fonctionnalités réalisées

- **Infrastructure as code** : déploiement complet et idempotent en une commande (Boto3).
- **API REST sécurisée** : 14 routes, autorisation Cognito + contrôle du rôle et de l'agence dans chaque Lambda,
  validation des entrées, format d'erreur unique.
- **Tickets fiables** : numéros uniques (compteur atomique), un seul ticket actif par citoyen et service,
  appels simultanés sans doublon, position et attente estimée.
- **Espace citoyen** : inscription avec vérification e-mail, prise de ticket, suivi en temps réel, annulation.
- **Espace agent** : choix du guichet, appel du suivant, clôture (servi / absent), file d'attente de l'agence.
- **Espace responsable** : création, modification et suppression des services de son agence.
- **Écran public** de la salle d'attente : derniers appels et nombre en attente, actualisé toutes les 5 s.
- **Notifications e-mail** personnelles (appel, service, absence, annulation), envoyées uniquement au propriétaire.
- **Données personnelles** : CIN haché (HMAC-SHA256), jamais renvoyé ni journalisé ; Lambdas en sous-réseau privé.
- **Qualité** : 77 tests automatiques (pytest + moto), flake8, intégration continue GitHub Actions.

## Fonctionnalités à réaliser

- **Espace administrateur** : gestion des agences, des guichets et des comptes agents/responsables
  (le rôle ADMIN existe mais n'a pas encore d'écran ni de route).
- **Supervision CloudWatch** : tableau de bord (tickets par jour, temps d'attente, erreurs) et abonnement
  de l'équipe aux alarmes.
- **Simulateur de charge** (`simulator/`) : génération de citoyens et d'agents fictifs pour animer la démo
  et mesurer les performances.
- **Ouverture / fermeture des guichets** depuis l'espace agent ou responsable.
- **Estimation d'attente** basée sur l'historique réel des temps de service.
- **Sécurité** : sel du CIN dans AWS Secrets Manager (actuellement variable d'environnement de la Lambda).

---

## Structure du dépôt

```
backend/common/       modules partagés : réponses HTTP, validation, notifications
backend/functions/    une Lambda par dossier (handler.py)
frontend/             site statique : connexion, inscription, citoyen, agent, responsable, display
infra/                déploiement Boto3 (deploy.py + un module par service)
scripts/              scénarios de démonstration sur l'API réelle
tests/                tests unitaires et de déploiement (moto)
docs/                 documentation technique et guides de démonstration
```

## Équipe

Houssem Ben Chabbeh · Houssem Eddine Sfaxi · Mohamed Massous · Adem Moslah
