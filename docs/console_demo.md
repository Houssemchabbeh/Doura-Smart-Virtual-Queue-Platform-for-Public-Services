# Doura – end-to-end demo guide (AWS console)

This guide shows the whole product to the instructors, from the citizen's phone to the CloudWatch dashboard. Nearly
everything runs in the **AWS console** and a **browser**. The only terminal commands are the seed and the simulator,
and both can be run before the demo.

- Deployed stage: **`test`**, region **us-east-1 (N. Virginia)**, Learner Lab account `222460427646`.
- All resources are named `doura-test-...`.
- Duration: about 30 minutes (see the running order in section 11).

---

## 1. Links and accounts

| What | Value |
|---|---|
| Website | http://doura-test-site-222460427646.s3-website-us-east-1.amazonaws.com |
| Waiting-room screen | http://doura-test-site-222460427646.s3-website-us-east-1.amazonaws.com/display/index.html?agency=AG-TUN-03 |
| API | https://303qdopf35.execute-api.us-east-1.amazonaws.com/v1 |
| CloudWatch dashboard | https://us-east-1.console.aws.amazon.com/cloudwatch/home?region=us-east-1#dashboards/dashboard/doura-test-supervision |
| Cognito user pool | `doura-test-users` (`us-east-1_idNpwwCup`), app client `doura-test-web` (`7cusujdg9h6rf5sajj60oogu6g`) |

If the lab account changes, the same values are found in the console:

| Value | Where |
|---|---|
| Website | S3 → `doura-test-site-<account>` → Properties → Static website hosting |
| API | API Gateway → `doura-test-api` → Stages → `v1` → Invoke URL |
| Client ID | Cognito → `doura-test-users` → App integration → App clients |

**Staff accounts** were created at deploy time. They are fictitious and have no mailbox. The password is
`Doura#Demo2026` unless `DOURA_TEST_PASSWORD` was set at deploy time.

| Account | Role | Agency |
|---|---|---|
| `admin@doura.test` | Administrator | all |
| `manager.tunis@doura.test` | Agency manager | AG-TUN-03 |
| `agent.tunis@doura.test` | Counter agent | AG-TUN-03 |
| `agent.ariana@doura.test` | Counter agent | AG-ARI-01 |
| `citoyen1@doura.test`, `citoyen2@doura.test` | Citizen | – |

**Citizen with real e-mails:** sign up on the website with a real address (section 4.1). Use one that has never
registered before, for example a Gmail alias `you+demo@gmail.com`.

---

## 2. Preparation

### The day before

1. **Rehearse once** with this guide. Note that e-mails can take up to 1 minute to arrive.
2. **Sign up the demo citizen** (section 4.1) and confirm *both* e-mails: the Cognito code and the
   "AWS Notification – Subscription Confirmation" e-mail. Without the second one, no ticket e-mail is delivered.
3. *(Optional)* **Prepare the simulator** accounts (section 8.1). Each team address also confirms its
   subscription e-mail.

### 15 minutes before

1. Start the Learner Lab, open the AWS console, and check the region is **N. Virginia**.
2. **Today's queue.** Tickets are stored per day, so the demo queue (8 waiting tickets for AG-TUN-03, service A)
   only exists on the day the seed ran. On a new day, run it once from the repository:
   `python infra/deploy.py --stage test --only seed`.
   Do **not** run it a second time on a day when tickets were already taken: it resets the numbering.
3. **SNS check:** SNS → Topics → `doura-test-ticket-events` → Subscriptions. The demo citizen's address must say
   **Confirmed**.
4. Open these tabs, in this order:
   1. Website: one normal window and **one private window**, so that two people can be logged in at once.
   2. Waiting-room screen, on a second monitor if possible.
   3. DynamoDB → Tables.
   4. Lambda → Functions.
   5. CloudWatch dashboard.
   6. Your mailbox, on your phone if possible.
5. Create the Lambda test events from section 6 in advance: Test tab → *Create new event* → name → paste →
   **Save**. During the demo you only pick an event and click **Test**.

---

## 3. Architecture tour in the console (4 min)

Start with the diagram from the report, then show that each box exists.

| Console | Show | Key point |
|---|---|---|
| **S3** → `doura-test-site-222460427646` | the `frontend/` files, Static website hosting | static site, no web server to manage |
| **API Gateway** → `doura-test-api` → Resources | the route tree (**24 routes**) | open `POST /tickets` → Method request: authorization = **Cognito**; Integration request: **Lambda proxy** |
| API Gateway → Authorizers | `doura-test-cognito` (Cognito user pool) | the token is checked **before** any Lambda runs |
| **Lambda** → Functions | **7 functions**: health, agencies, display, tickets, queue, signup, admin | one function per business area |
| Lambda → `doura-test-tickets` → Configuration → VPC | private subnet, security group with no inbound rule | the Lambdas that touch data run in a **private subnet with no Internet access** |
| **VPC** → Endpoints | DynamoDB and S3 (gateway), **SNS (interface)** | how a private Lambda still reaches DynamoDB and sends e-mails |
| **DynamoDB** → Tables | `doura-test-agencies`, `doura-test-tickets`, `doura-test-control` | see the details below |
| **Cognito** → `doura-test-users` | Groups: CITIZEN, AGENT, MANAGER, ADMIN; User pool properties → Lambda triggers: **Post confirmation → `doura-test-signup`** | role-based access; sign-up is automated |
| **SNS** → Topics | `doura-test-ticket-events` (citizens), `doura-test-alerts` (team) | open a citizen subscription → **Subscription filter policy** `{"owner_sub": [...]}`: each citizen only gets **their own** e-mails |
| **CloudWatch** | Dashboards → `doura-test-supervision`, Alarms (9) | supervision, shown in detail in section 9 |

DynamoDB details to show:
- `agencies` → *Explore items*: the `META`, `SERVICE#A` and `COUNTER#C01` items of one agency sit in one partition
  (single-table design).
- `tickets` → *Indexes*: `WaitingQueue` (waiting tickets, oldest first) and `AgencyCalled` (the waiting-room screen).
- `control`: `SEQ#...` items (atomic counter per queue and day, so no number is given twice) and `ACTIVE#...` items
  (lock: one active ticket per ID number and service).

---

## 4. The product, live in the browser (10 min)

Keep the waiting-room screen visible the whole time. It refreshes every 5 seconds.

### 4.1 Citizen sign-up (only if not done the day before)

1. Website → **Créer un compte**: e-mail, password (the rules turn green as you type), then the 6-digit code
   received by e-mail.
2. **Console proof:**
   - Cognito → Users: the new account, status *Confirmed*, group **CITIZEN**.
   - CloudWatch → Log groups → `/aws/lambda/doura-test-signup`: `notifications_subscribed`.
   - SNS → `doura-test-ticket-events` → Subscriptions: a new subscription with a filter policy. Confirm the
     "Subscription Confirmation" e-mail.

### 4.2 The citizen takes a ticket

1. Normal window → **Se connecter** as the demo citizen → choose *Municipalité de Tunis-Centre* → a service, for
   example **B – État civil**, whose queue is short → enter an 8-digit ID number → **Prendre un ticket**.
2. The ticket stub shows the number (for example `B-001`), the position and the estimated wait.
3. Take the same service again: refused, because there is already an active ticket for this ID number and service
   today.
4. **Console proof:** DynamoDB → `doura-test-tickets` → Explore items → the new item:
   - `status = WAITING`, `owner_sub`, and **`cin_hash` only**: the ID number itself is never stored.
   - In `doura-test-control`, the matching `ACTIVE#...` lock and the `SEQ#AG-TUN-03#<day>#B` counter.

### 4.3 The agent calls the citizen

1. Private window → log in as `agent.tunis@doura.test` → choose counter **C01** (it handles services A and B) →
   **Appeler le suivant**. Several clicks may be needed: A tickets from the seed are older and are called first,
   in order of arrival.
2. When the citizen's ticket is called:
   - the **waiting-room screen** shows `B-001 → C01`;
   - the **citizen's page** turns amber ("C'est votre tour") and the phone vibrates;
   - the **e-mail** "Doura - C'est votre tour : ticket B-001, guichet C01" arrives.
3. The agent clicks **Servi**. The e-mail "Doura - Ticket B-001 servi" arrives, and the citizen's history shows the
   ticket as served.
4. *(Optional)* Call the next one and click **Absent**: e-mail "absence constatee". Or take a new ticket as the
   citizen and **Annuler**: e-mail "annule".
5. **Console proof:**
   - DynamoDB: the item now has `status = SERVED`, `called_at`, `served_at` and `counter_id`.
   - CloudWatch → Log groups → `/aws/lambda/doura-test-queue`: `ticket_called`, then `notification_sent`.

### 4.4 The agency manager

1. Log in as `manager.tunis@doura.test` (private window, after logging out the agent).
2. **Services:** add a service (letter E, name, opening hours, documents to bring, average duration), edit it, then
   delete it. Trying to delete service A is refused, because citizens are still waiting.
3. **Counters:** close counter C02, then reopen it. An agent cannot call from a closed counter.
4. **Console proof:** DynamoDB → `doura-test-agencies` → the `SERVICE#E` item appears and then disappears; the
   `COUNTER#C02` item has `open = false`.

### 4.5 The administrator

1. Log in as `admin@doura.test` → **Agences** tab: create an agency (ID `AG-BIZ-04`, name, city, address), add a
   service and a counter to it. It immediately appears on the home page and in `GET /agencies`.
2. **Personnel** tab: create an agent for that agency. The page shows the **temporary password** once.
3. Log in with that new account: the site asks for a **new password** at first login, then opens the agent area of
   AG-BIZ-04.
4. Back as admin: **disable** the account, then **delete** it, and delete the agency.
5. **Console proof:** Cognito → Users: the account is created with status *Force change password*, then
   *Confirmed*, then disabled, then gone.

---

## 5. The public API in the browser (2 min)

Add each path to the API URL:

| Path | Expected |
|---|---|
| `/health` | 200 `{"status": "ok", ...}` |
| `/agencies` | 200, every agency with its services and counters |
| `/display?agency_id=AG-TUN-03` | 200, the latest calls and the number waiting per service |
| `/agencies/tunis` | 400 `VALIDATION_ERROR` |
| `/agencies/AG-XXX-99` | 404 `AGENCY_NOT_FOUND` |
| `/me` | 401: no token, blocked by Cognito before any Lambda runs |

Every error has the same format: `{"error": {"code", "message", "request_id"}}`.

---

## 6. Security rules, tested in the Lambda console (5 min)

Lambda → function → **Test** tab → choose the saved event → **Test** → open *Details* to see `statusCode` and
`body`.

The block `requestContext.authorizer.claims` is **written by hand**. It stands in for the identity that the Cognito
authorizer adds to a real request. This lets you act as any role. If you remove it, the Lambda answers **401**: it
never trusts a request that has no identity.

> These events use fictitious `sub` values, so they send no e-mail. Real e-mails are shown in section 4.

### 6.1 `doura-test-tickets`

**L1 – A citizen takes a ticket → 201**

```json
{
  "resource": "/tickets",
  "httpMethod": "POST",
  "body": "{\"agency_id\":\"AG-TUN-03\",\"service\":\"C\",\"cin\":\"11223344\"}",
  "requestContext": {"requestId": "demo-L1",
    "authorizer": {"claims": {"sub": "demo-citizen-1", "email": "citoyen1@doura.test", "cognito:groups": "CITIZEN"}}}
}
```

Copy the `ticket_id` from the body (for example `AG-TUN-03_20261222_C-004`).

| Event | Change from L1 | Expected |
|---|---|---|
| L1-bis | none (run it again) | 409 `TICKET_ALREADY_ACTIVE` |
| L2 | `"cin":"123"` | 400 `VALIDATION_ERROR` |
| L3 | remove the `"authorizer"` block | 401 `UNAUTHORIZED` |
| L4 | `"cognito:groups": "AGENT"` | 403 `FORBIDDEN` (an agent does not take tickets) |
| L5 | `"service":"Z"` and `"cin":"99887766"` | 404 `SERVICE_NOT_FOUND` |

**L6 – Another citizen reads that ticket → 403 `NOT_OWNER`**

```json
{
  "resource": "/tickets/{ticket_id}",
  "httpMethod": "GET",
  "pathParameters": {"ticket_id": "PASTE_THE_TICKET_ID_FROM_L1"},
  "requestContext": {"requestId": "demo-L6",
    "authorizer": {"claims": {"sub": "demo-citizen-2", "cognito:groups": "CITIZEN"}}}
}
```

With `"sub": "demo-citizen-1"` the result is 200, with the position and the estimated wait.

### 6.2 `doura-test-queue`

**Q1 – Agent from another agency → 403 `WRONG_AGENCY`**

```json
{
  "resource": "/agencies/{agency_id}/counters/{counter_id}/call-next",
  "httpMethod": "POST",
  "pathParameters": {"agency_id": "AG-TUN-03", "counter_id": "C03"},
  "requestContext": {"requestId": "demo-Q1",
    "authorizer": {"claims": {"sub": "demo-agent", "cognito:groups": "AGENT", "custom:agency_id": "AG-ARI-01"}}}
}
```

| Event | Change from Q1 | Expected |
|---|---|---|
| Q2 | `"custom:agency_id": "AG-TUN-03"` | 200: the L1 ticket is `CALLED` at C03; the waiting-room screen updates |
| Q3 | Q2 again | 204: the C03 queue is empty |
| Q4 | `"counter_id": "C09"` with AG-TUN-03 | 404 `COUNTER_NOT_FOUND` |
| Q5 | `"cognito:groups": "CITIZEN"` | 403 `FORBIDDEN` |

### 6.3 `doura-test-tickets`: the agent closes the ticket

**T1 – SERVED → 200**

```json
{
  "resource": "/tickets/{ticket_id}",
  "httpMethod": "PATCH",
  "pathParameters": {"ticket_id": "PASTE_THE_TICKET_ID_FROM_L1"},
  "body": "{\"status\":\"SERVED\"}",
  "requestContext": {"requestId": "demo-T1",
    "authorizer": {"claims": {"sub": "demo-agent", "cognito:groups": "AGENT", "custom:agency_id": "AG-TUN-03"}}}
}
```

T1 run again → 409 `INVALID_TRANSITION`: a served ticket cannot change status again.

### 6.4 `doura-test-admin`

**A1 – A manager tries to list staff accounts → 403**

```json
{
  "resource": "/admin/users",
  "httpMethod": "GET",
  "requestContext": {"requestId": "demo-A1",
    "authorizer": {"claims": {"sub": "demo-manager", "cognito:groups": "MANAGER", "custom:agency_id": "AG-TUN-03"}}}
}
```

With `"cognito:groups": "ADMIN"` the result is 200: the staff accounts, with role, agency and status. Citizens are
never listed.

**A2 – A manager adds a counter to another agency → 403**

```json
{
  "resource": "/agencies/{agency_id}/counters",
  "httpMethod": "POST",
  "pathParameters": {"agency_id": "AG-ARI-01"},
  "body": "{\"counter_id\":\"C09\",\"services\":[\"A\"]}",
  "requestContext": {"requestId": "demo-A2",
    "authorizer": {"claims": {"sub": "demo-manager", "cognito:groups": "MANAGER", "custom:agency_id": "AG-TUN-03"}}}
}
```

### 6.5 `doura-test-health`: what the API receives from Cognito

```json
{
  "resource": "/me",
  "httpMethod": "GET",
  "requestContext": {"authorizer": {"claims": {"sub": "x", "email": "agent.tunis@doura.test",
    "cognito:groups": "AGENT", "custom:agency_id": "AG-TUN-03"}}}
}
```

---

## 7. The real Cognito chain (3 min)

Section 6 skipped Cognito on purpose. This section proves the real login and the authorizer.

1. Click the **CloudShell** icon (`>_`) in the console's top bar. It is a terminal inside the AWS console, already
   signed in.
2. Log in as the agent and keep the token:

   ```bash
   API=https://303qdopf35.execute-api.us-east-1.amazonaws.com/v1
   login() { aws cognito-idp initiate-auth --client-id 7cusujdg9h6rf5sajj60oogu6g --auth-flow USER_PASSWORD_AUTH \
     --auth-parameters "USERNAME=$1,PASSWORD=Doura#Demo2026" --query AuthenticationResult.IdToken --output text; }
   AGT=$(login agent.tunis@doura.test); CIT=$(login citoyen1@doura.test); echo $AGT
   ```

3. **API Gateway → `doura-test-api` → Authorizers → `doura-test-cognito` → Test authorizer.**
   - Paste the token: 200, and the **claims** (`email`, `cognito:groups`, `custom:agency_id`). This is exactly the
     block written by hand in section 6.
   - Change one character of the token: **401**, because the signature no longer matches.
4. Real calls through the whole chain:

   ```bash
   curl -s $API/me; echo                                                        # 401: no token
   curl -s $API/me -H "Authorization: $AGT"; echo                               # 200: AGENT, AG-TUN-03
   curl -s -X POST $API/agencies/AG-TUN-03/counters/C01/call-next -H "Authorization: $CIT"; echo   # 403: wrong role
   curl -s -X POST $API/agencies/AG-TUN-03/counters/C01/call-next -H "Authorization: x.y.z"; echo  # 401: fake token
   ```

What this shows:

| Response | Who blocks it | Why |
|---|---|---|
| **401** | Cognito, before any Lambda runs | missing or fake token |
| **403** | the Lambda | valid token, wrong role or wrong agency |

---

## 8. Load: the simulator (5 min, run from the repository)

The simulator plays a sped-up day at the agencies so the screens and the dashboard move on their own. It also checks
the system under concurrent load.

- Agencies, services and counters are read from the API, so an agency created on the admin page is simulated
  automatically.
- Fictitious citizens (`sim.citoyen.<random>@doura.test`) and one virtual agent per counter get generated
  passwords and never receive e-mails.

### 8.1 Before the demo

```powershell
$env:DOURA_SIM_TEAM_EMAILS = "you+sim@gmail.com,friend+sim@gmail.com"   # optional: real e-mails during the run
$env:DOURA_SIM_TEAM_PASSWORD = "<a password>"
python simulator/simulate.py --stage test setup --citizens 30
```

Each team address receives one "Subscription Confirmation" e-mail to confirm.

### 8.2 During the demo

1. Start the day: `python simulator/simulate.py --stage test run --minutes 10 --speed 20 --arrivals 6`.
   Here 1 real minute stands for 20 simulated minutes.
2. While it runs, show:
   - the **waiting-room screen**: numbers are called at every counter;
   - the **manager area**: close a counter, and its virtual agent stops within 30 seconds;
   - a team phone: every 3 minutes a team account takes a ticket and then receives "C'est votre tour";
   - the **CloudWatch dashboard** (section 9).
3. At the end, a report is printed (and saved in `simulator/reports/`). It gives the tickets taken, called, served,
   absent and cancelled, and the p50, p95 and maximum latency per route.
4. Concurrency test: `python simulator/simulate.py --stage test burst --tickets 50 --workers 10 --callers 4`.
   - It sends 50 ticket requests at the same time, then 4 counters call them in parallel.
   - The report must show `numéros_en_double: []`, `numéros_manquants: []` and `appelés_deux_fois: []`.
   - Result measured on 2026-12-22: 50 of 50 tickets created, no duplicate, no ticket called twice, p95 below 1.7 s.
   - It only uses a service whose queues are empty, so no real citizen's ticket is ever called.

> Leave `run` stopped while someone tests the agent page by hand: virtual agents also call tickets that are already
> waiting.

After the demo: `python simulator/simulate.py --stage test cleanup` deletes the `sim.*` accounts. Add `--team` to
also remove the team accounts and their subscriptions.

---

## 9. Supervision in CloudWatch (4 min)

Open the dashboard **`doura-test-supervision`** and set the time range to *1 h*.

| Widget | What to say |
|---|---|
| Tickets sur la période / Tickets par 5 minutes | business metrics: taken, called, served, absent, cancelled |
| Attente et durée au guichet | wait before the call (`WaitMinutes`) and time at the counter (`ServiceMinutes`) |
| Tickets pris / attente moyenne **par agence** | the same metrics split by agency |
| Erreurs et durée p95 des Lambdas | technical health of each function |
| API : requêtes et erreurs | request count, 4XX (refused by the rules, as expected), 5XX, p95 latency |
| État des alarmes | the 9 alarms at a glance |
| Dernières erreurs | a Logs Insights query over every Lambda |

Then show the details behind the widgets:

1. **How the metrics are published:** the Lambdas write the business metrics into their logs in **EMF** format.
   CloudWatch turns those log lines into metrics, so no network call is needed from the private subnet. Open
   CloudWatch → Metrics → All metrics → **Doura/test**.
2. **Alarms:** CloudWatch → Alarms.
   - `doura-test-<function>-errors`: one per Lambda, triggered by 1 error in 5 minutes.
   - `doura-test-api-5xx`: 5 server errors in 5 minutes.
   - `doura-test-wait-high`: average wait above 30 minutes for 15 minutes.
   - All of them notify the team through the SNS topic `doura-test-alerts`.
3. **Logs:** Log groups → `/aws/lambda/doura-test-tickets`.
   - Structured JSON events: `ticket_created`, `ticket_closed`, `notification_sent`.
   - The ID number never appears.
   - Retention is 14 days.

---

## 10. After the demo

1. Run `python simulator/simulate.py --stage test cleanup`, if the simulator was used.
2. Optionally delete the demo citizen's account in Cognito and their subscription in SNS.
3. Stop the Learner Lab. The resources are kept, but serverless costs nothing while idle.

---

## 11. Running order (about 30 minutes)

| # | Part | Section | Time |
|---|---|---|---|
| 1 | Architecture tour in the console | 3 | 4 min |
| 2 | Citizen takes a ticket, agent calls, e-mails arrive, screen updates | 4.2–4.3 | 5 min |
| 3 | Manager, then administrator | 4.4–4.5 | 5 min |
| 4 | Public API and error format | 5 | 2 min |
| 5 | Security rules in the Lambda console | 6 | 4 min |
| 6 | Real Cognito chain | 7 | 3 min |
| 7 | Simulator, then the dashboard while it runs | 8–9 | 7 min |

If time is short, keep parts 1, 2, 5 and 7.

## 12. Troubleshooting

| Problem | Fix |
|---|---|
| The agent clicks *Appeler* and nothing is waiting (204) | There are no tickets today: run the seed (section 2), or take a ticket as the citizen first. |
| The citizen's ticket is not called | Seed tickets that are older are called first. Click *Appeler* again, or use a service with an empty queue (B, C or D). |
| No ticket e-mail | The SNS subscription is not *Confirmed* (section 2), or check the spam folder. The Lambda test events of section 6 never send e-mails, because their `sub` is fictitious. |
| `TICKET_ALREADY_ACTIVE` | This ID number already has an active ticket for this service today. Use another number or cancel the ticket. |
| "Session expirée" on the website | Tokens last 1 hour. Log in again. |
| CloudShell `NotAuthorizedException` | Wrong password for the staff accounts: `Doura#Demo2026`, unless `DOURA_TEST_PASSWORD` was set at deploy time. |
| The dashboard is empty | Its metrics appear after the first ticket of the period. Widen the time range, or start the simulator. |
| Simulator: `429` in the report | The Learner Lab caps the number of Lambdas running at once. Lower `--workers`. |
| `ExpiredToken` / console logged out | The lab session ended: restart the Learner Lab, and refresh the credentials before using the simulator. |
