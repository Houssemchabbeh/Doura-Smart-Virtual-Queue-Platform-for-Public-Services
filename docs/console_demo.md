# Console demo – API Gateway, Lambda and Cognito

A step-by-step walkthrough of the deployed backend that uses only the **AWS console** and a **browser** (no VS Code
terminal). It takes about 15 minutes.

Deployed stage: **`test`**. All resources are named `doura-test-...`, in region **us-east-1 (N. Virginia)**.

---

## 1. Key ideas (read once)

### How a protected call works in real life

```
Citizen app ──(Authorization: <Cognito token>)──▶ API Gateway
                                                   │ 1. Cognito authorizer checks the token
                                                   │    (bad or missing token → 401, the Lambda is never called)
                                                   │ 2. copies the user's identity into the event:
                                                   │    requestContext.authorizer.claims = {sub, email, cognito:groups, custom:agency_id}
                                                   ▼
                                                 Lambda reads those claims
                                                   3. checks the role (CITIZEN / AGENT / MANAGER) → 403 if wrong
                                                   4. checks the agency (an agent only acts on their own agency) → 403
                                                   5. runs the business logic on DynamoDB
```

So there are **two security layers**: Cognito in API Gateway (*who are you?*), then the Lambda (*are you allowed
to do this?*).

### What each console tool tests

| Tool | Goes through Cognito? | Use it to show |
|---|---|---|
| Browser URL | yes (public routes need no token) | the real public API |
| API Gateway → Test tab | **no**, it skips the authorizer | that each route is wired to its Lambda (the logs show the call) |
| Lambda → Test tab | **no**, there is no API Gateway | the business logic, by **writing the claims by hand** to act as any user |
| CloudShell + real token | **yes** | the complete chain, with a real Cognito login |

In the Lambda test events below, `requestContext.authorizer.claims` is **written by hand**: this simulates what the
Cognito authorizer would have added. No token is generated. If you remove the `authorizer` block, the Lambda answers
**401**. That is the proof that it never trusts a request without an identity.

---

## 2. Get the URLs from the console

| What | Where in the console |
|---|---|
| **API URL** | API Gateway → APIs → `doura-test-api` → **Stages** → `v1` → **Invoke URL** |
| API URL (alternative) | Lambda → `doura-test-agencies` → **Configuration → Triggers** → API endpoint |
| **Display page URL** | S3 → `doura-test-site-211125299811` → **Properties** → *Static website hosting* → endpoint, then add `/display/index.html?agency=AG-TUN-03` |
| Cognito App client ID | Cognito → User pools → `doura-test-users` → **App integration** → App clients |

Current values:

- API: `https://5a7nlao48l.execute-api.us-east-1.amazonaws.com/v1`
- Display: `http://doura-test-site-211125299811.s3-website-us-east-1.amazonaws.com/display/index.html?agency=AG-TUN-03`
- App client ID: `331gcuv5n14c4cc4ehardnpn47`

---

## 3. Preparation (day of the demo, 10 minutes before)

1. Start the Learner Lab and open the AWS console.
2. **E-mail notifications:** SNS → Topics → `doura-test-ticket-events` → Subscriptions. If the status is
   *PendingConfirmation*, open the "AWS Notification – Subscription Confirmation" e-mail and click **Confirm
   subscription** (or use **Request confirmation** in the console).
3. **Today's queue:** the waiting tickets are created for **one day**. If the seed was not run today, *call-next*
   answers 204 (empty queue). Run the seed once, the only terminal command:
   `python infra/deploy.py --stage test --only seed`. Alternatively, create tickets yourself with tests L1 and L2
   below.
4. **The display page only shows CALLED tickets.** It is the "now calling" board of the waiting room: a WAITING
   ticket never appears there. After the seed, the screen is empty until an agent calls someone (test Q1). Run Q1
   once before the demo so the screen is not empty, then run it live to show the screen updating.
5. Open these tabs: the Display page, DynamoDB → Tables, API Gateway → `doura-test-api`, Lambda → Functions,
   CloudWatch → Log groups, and your mailbox.
6. Create the Lambda test events in section 6 in advance (Test tab → *Create new event* → name → paste → **Save**).
   During the demo, you only pick the event and click **Test**.

---

## 4. Architecture tour (2 min)

1. **DynamoDB → Tables**: the 3 tables `doura-test-agencies`, `doura-test-tickets` and `doura-test-control`.
   - `tickets` → *Indexes*: `WaitingQueue` (waiting tickets in order) and `AgencyCalled` (the display screen).
   - `tickets` → *Explore items*: only `cin_hash` is stored, **never the CIN itself**.
   - `agencies` → *Explore items*: `META`, `SERVICE#A` and `COUNTER#C01` items of one agency in the same table.
2. **Cognito → `doura-test-users` → Groups**: CITIZEN, AGENT, MANAGER, ADMIN. **Users**: fake accounts
   (`citoyen1@doura.test`, `agent.tunis@doura.test`, `manager.tunis@doura.test`...).
3. **API Gateway → `doura-test-api` → Resources**: the route tree. Click `POST /tickets` → *Method request*: the
   authorization is the **Cognito** authorizer. Click *Integration request*: **Lambda proxy** → `doura-test-tickets`.
4. **API Gateway → Authorizers**: `doura-test-cognito`, of type Cognito user pool.
5. **Lambda → Functions**: 6 functions. Open `doura-test-notifier` → its trigger is the **DynamoDB stream** of the
   tickets table.

---

## 5. Public API in the browser and the API Gateway Test tab (2 min)

### In the browser

| URL (after the API URL) | Expected |
|---|---|
| `/health` | 200 `{"status": "ok", ...}` |
| `/agencies` | 200, 3 agencies |
| `/agencies/AG-TUN-03/services` | 200, services A to D |
| `/display?agency_id=AG-TUN-03` | 200, the last tickets called |
| `/agencies/tunis` | 400 `VALIDATION_ERROR` |
| `/agencies/AG-XXX-99` | 404 `AGENCY_NOT_FOUND` |
| `/tickets/AG-TUN-03_20261115_A-001` | 401 `UNAUTHORIZED` (no token: blocked by Cognito) |

Every error uses the same format: `{"error": {"code", "message", "request_id"}}`.

### In API Gateway → Resources → method → Test tab

| Method | Field to fill in | Expected |
|---|---|---|
| `GET /agencies` | nothing | 200 |
| `GET /agencies/{agency_id}` | Path `agency_id` = `AG-TUN-03` | 200 |
| `GET /agencies/{agency_id}` | `agency_id` = `tunis` | 400 |
| `GET /display` | Query strings: `agency_id=AG-TUN-03` | 200 |
| `POST /tickets` | Request body: `{"agency_id":"AG-TUN-03","service":"A","cin":"11223344"}` | **401 from the Lambda**: the Test tab skips Cognito, so no identity reaches the Lambda and it refuses |

Show the **Logs** panel: it shows the request sent to the Lambda, the call itself and the response, which proves the
integration works.

---

## 6. Lambda console tests (main scenario, 6 min)

Lambda → function → **Test** tab → choose the saved event → **Test** → open *Details* to see the `statusCode` and the
`body`.

> Tip: the returned `body` is a JSON string. The values to reuse (such as `ticket_id`) are inside it.

### 6.1 Citizen – function `doura-test-tickets`

**L1 – Take a ticket → 201**

```json
{
  "resource": "/tickets",
  "httpMethod": "POST",
  "body": "{\"agency_id\":\"AG-TUN-03\",\"service\":\"A\",\"cin\":\"11223344\"}",
  "requestContext": {"requestId": "demo-L1",
    "authorizer": {"claims": {"sub": "demo-citizen-1", "email": "citoyen1@doura.test", "cognito:groups": "CITIZEN"}}}
}
```

Expected: `201`, with `ticket_id` (e.g. `AG-TUN-03_20261115_A-010`), `number`, `position` and the estimated wait.
**Copy the `ticket_id`.**

**L1-bis – Same event again → 409 `TICKET_ALREADY_ACTIVE`** (one active ticket per citizen and service per day).

**L2 – Another citizen → 201** (copy L1, then change `sub` to `demo-citizen-2` and `cin` to `55667788`).

**L3 – Invalid CIN → 400 `VALIDATION_ERROR`**: L1 with `"cin":"123"`.

**L4 – No identity → 401**: L1 without the `"authorizer"` block (keep `"requestContext": {"requestId": "demo-L4"}`).

**L5 – An agent tries to take a ticket → 403 `FORBIDDEN`**: L1 with `"cognito:groups": "AGENT"`.

**L6 – The citizen views their ticket → 200** (current position)

```json
{
  "resource": "/tickets/{ticket_id}",
  "httpMethod": "GET",
  "pathParameters": {"ticket_id": "PASTE_THE_TICKET_ID_FROM_L1"},
  "requestContext": {"requestId": "demo-L6",
    "authorizer": {"claims": {"sub": "demo-citizen-1", "cognito:groups": "CITIZEN"}}}
}
```

**L7 – Another citizen views it → 403 `NOT_OWNER`**: L6 with `"sub": "demo-citizen-2"`.

### 6.2 Agent at the counter – function `doura-test-queue`

**Q1 – Call the next ticket at counter C01 → 200** (keep the Display tab visible: it updates within a few seconds)

```json
{
  "resource": "/agencies/{agency_id}/counters/{counter_id}/call-next",
  "httpMethod": "POST",
  "pathParameters": {"agency_id": "AG-TUN-03", "counter_id": "C01"},
  "requestContext": {"requestId": "demo-Q1",
    "authorizer": {"claims": {"sub": "demo-agent-tunis", "cognito:groups": "AGENT", "custom:agency_id": "AG-TUN-03"}}}
}
```

Expected: `200`, the oldest waiting ticket (A-001 after a seed) with status `CALLED` and `counter_id: C01`. **Copy its
`ticket_id`.** If the queue is empty: `204` (see Preparation, step 3).

**Q2 – Agent from another agency → 403 `WRONG_AGENCY`**: Q1 with `"custom:agency_id": "AG-ARI-01"`.

**Q3 – Unknown counter → 404 `COUNTER_NOT_FOUND`**: Q1 with `"counter_id": "C09"`.

### 6.3 The agent closes the ticket – function `doura-test-tickets`

**T1 – Mark the called ticket as SERVED → 200, then an e-mail is sent**

```json
{
  "resource": "/tickets/{ticket_id}",
  "httpMethod": "PATCH",
  "pathParameters": {"ticket_id": "PASTE_THE_TICKET_ID_FROM_Q1"},
  "body": "{\"status\":\"SERVED\"}",
  "requestContext": {"requestId": "demo-T1",
    "authorizer": {"claims": {"sub": "demo-agent-tunis", "cognito:groups": "AGENT", "custom:agency_id": "AG-TUN-03"}}}
}
```

Flow to explain: ticket updated → **DynamoDB Stream** → `doura-test-notifier` Lambda → **SNS** → e-mail
"Doura - Ticket A-001 servi".

**T2 – Same event again → 409 `INVALID_TRANSITION`** (a SERVED ticket cannot be closed again).

**T3 – The citizen cancels their own ticket → 200 `CANCELLED`, then an e-mail is sent**

```json
{
  "resource": "/tickets/{ticket_id}",
  "httpMethod": "DELETE",
  "pathParameters": {"ticket_id": "PASTE_THE_TICKET_ID_FROM_L1"},
  "requestContext": {"requestId": "demo-T3",
    "authorizer": {"claims": {"sub": "demo-citizen-1", "cognito:groups": "CITIZEN"}}}
}
```

After the cancellation, the citizen can take a new ticket (L1 works again).

### 6.4 Agency manager – function `doura-test-agencies`

**M1 – Create service E → 201**

```json
{
  "resource": "/agencies/{agency_id}/services",
  "httpMethod": "POST",
  "pathParameters": {"agency_id": "AG-TUN-03"},
  "body": "{\"letter\":\"E\",\"code\":\"PERMIS_BATIR\",\"name\":\"Permis de batir (test)\",\"hours\":\"Lun-Ven 08:00-12:00\",\"required_documents\":[\"Carte d'identite\"],\"avg_service_min\":10}",
  "requestContext": {"requestId": "demo-M1",
    "authorizer": {"claims": {"sub": "demo-manager-tunis", "cognito:groups": "MANAGER", "custom:agency_id": "AG-TUN-03"}}}
}
```

Running it again gives `409 SERVICE_EXISTS`. In the browser, `/agencies/AG-TUN-03/services` now lists service E.

**M2 – Modify it → 200**: M1 with `"resource": "/agencies/{agency_id}/services/{letter}"`, `"httpMethod": "PUT"`,
`"pathParameters": {"agency_id": "AG-TUN-03", "letter": "E"}` and `"body": "{\"avg_service_min\":15}"`.

**M3 – Delete it → 204**: same as M2 with `"httpMethod": "DELETE"` and no `body`.

**M4 – Delete service A while citizens are waiting → 409 `SERVICE_HAS_WAITING_TICKETS`**: M3 with `"letter": "A"`.

**M5 – A citizen tries to create a service → 403**: M1 with `"cognito:groups": "CITIZEN"`.

### 6.5 Other functions

**`doura-test-health`, /me** (shows what the API receives from Cognito):

```json
{
  "resource": "/me",
  "httpMethod": "GET",
  "requestContext": {"authorizer": {"claims": {"sub": "x", "email": "agent.tunis@doura.test",
    "cognito:groups": "AGENT", "custom:agency_id": "AG-TUN-03"}}}
}
```

**`doura-test-display`**: `{"queryStringParameters": {"agency_id": "AG-TUN-03"}}` returns 200 and the tickets called.

**`doura-test-notifier`** (simulates a Stream record and sends a real e-mail):

```json
{
  "Records": [{
    "eventName": "MODIFY",
    "dynamodb": {
      "SequenceNumber": "1",
      "OldImage": {"status": {"S": "CALLED"}},
      "NewImage": {"status": {"S": "SERVED"}, "number": {"S": "A-001"}, "service": {"S": "A"},
                   "counter_id": {"S": "C01"}, "agency_id": {"S": "AG-TUN-03"},
                   "served_at": {"S": "2026-11-15T10:00:00Z"}}
    }
  }]
}
```

Expected: `{"batchItemFailures": []}`, then an e-mail arrives.

---

## 7. Testing Cognito with a real token (3 min)

In sections 5 and 6, Cognito was **skipped** (the API Gateway Test tab skips it, and the Lambda tests write the
identity by hand). This section proves the **real** Cognito login and authorizer.

A **token** (Cognito *ID token*) is what a user receives after logging in. It is a signed text of the form
`xxxxx.yyyyy.zzzzz` that contains their identity (`email`, `cognito:groups`, `custom:agency_id`) and is valid for
**1 hour**.

### 7.1 Show the users and their roles (Cognito console)

1. **Cognito → User pools → `doura-test-users` → Users**: the fake accounts. Click `agent.tunis@doura.test`:
   - **User attributes**: `email`, and `custom:agency_id = AG-TUN-03` (the agency this agent belongs to).
   - **Group memberships**: `AGENT`.
2. **Groups** tab: CITIZEN, AGENT, MANAGER and ADMIN, with the users in each.
3. **App integration → App clients → `doura-test-web`**: the *Client ID* (`331gcuv5n14c4cc4ehardnpn47`) and the
   allowed login flow `ALLOW_USER_PASSWORD_AUTH`.

### 7.2 Get a token – the console way (CloudShell)

The Cognito console has no "generate token" button (that would need the hosted login page, which is not set up for
this project). The console way is **CloudShell**, the terminal built into the AWS console, already logged in to
your account. It has nothing to do with VS Code.

1. In the top bar of the AWS console, click the **CloudShell** icon (`>_`), and wait for the `$` prompt.
2. Log in as the citizen (paste, then press Enter):

   ```bash
   aws cognito-idp initiate-auth --client-id 331gcuv5n14c4cc4ehardnpn47 --auth-flow USER_PASSWORD_AUTH \
     --auth-parameters 'USERNAME=citoyen1@doura.test,PASSWORD=Doura#Demo2026' \
     --query AuthenticationResult.IdToken --output text
   ```

   > **In the VS Code terminal (PowerShell)**, the `\` line breaks above do not work. Use one line instead:
   >
   > ```powershell
   > $CIT = aws cognito-idp initiate-auth --client-id 331gcuv5n14c4cc4ehardnpn47 --auth-flow USER_PASSWORD_AUTH --auth-parameters "USERNAME=citoyen1@doura.test,PASSWORD=Doura#Demo2026" --query AuthenticationResult.IdToken --output text
   > Invoke-RestMethod "https://5a7nlao48l.execute-api.us-east-1.amazonaws.com/v1/me" -Headers @{Authorization = $CIT}
   > ```

3. The long text displayed is the **token**. Select and copy it.
4. *(Optional)* Show what is inside it, decoded, without sending it to any website:

   ```bash
   TOKEN=<paste the token here>
   echo $TOKEN | cut -d. -f2 | tr '_-' '/+' | base64 -d 2>/dev/null; echo
   ```

   You will see `"cognito:groups":["CITIZEN"]`, `"email":"citoyen1@doura.test"` and `"exp"` (the expiry time).

### 7.3 Check the token in API Gateway (console, no command)

1. **API Gateway → `doura-test-api` → Authorizers → `doura-test-cognito`** → **Test authorizer**.
2. In **Token value**, paste the token from step 7.2, then click **Test authorizer**.
3. Result: **200** and the **claims** extracted by Cognito (`sub`, `email`, `cognito:groups`...). This is exactly
   what API Gateway passes to the Lambda in `requestContext.authorizer.claims`, the block written by hand in
   section 6.
4. Change one character of the token and test again: **401 Unauthorized**, because the signature no longer matches.

### 7.4 Call the real API with the token – the command way (CloudShell)

```bash
API=https://5a7nlao48l.execute-api.us-east-1.amazonaws.com/v1
CLIENT=331gcuv5n14c4cc4ehardnpn47
login() { aws cognito-idp initiate-auth --client-id $CLIENT --auth-flow USER_PASSWORD_AUTH \
  --auth-parameters "USERNAME=$1,PASSWORD=Doura#Demo2026" --query AuthenticationResult.IdToken --output text; }

CIT=$(login citoyen1@doura.test)
AGT=$(login agent.tunis@doura.test)
MGR=$(login manager.tunis@doura.test)

curl -s $API/me; echo                                                                                      # 401, no token
curl -s $API/me -H "Authorization: $CIT"; echo                                                             # 200: email, CITIZEN
curl -s $API/me -H "Authorization: $AGT"; echo                                                             # 200: AGENT, AG-TUN-03
curl -s -X POST $API/tickets -H "Authorization: $CIT" -d '{"agency_id":"AG-TUN-03","service":"B","cin":"11223344"}'; echo   # 201
curl -s -X POST $API/agencies/AG-TUN-03/counters/C01/call-next -H "Authorization: $AGT"; echo              # 200, display updates
curl -s -X POST $API/agencies/AG-TUN-03/counters/C01/call-next -H "Authorization: $CIT"; echo              # 403, a citizen is not an agent
curl -s -X POST $API/agencies/AG-TUN-03/counters/C01/call-next -H "Authorization: xxx.yyy.zzz"; echo       # 401, fake token
```

What it proves: **401** without a token or with a fake token (Cognito blocks the call before the Lambda), **403**
with a valid token but the wrong role (the Lambda blocks it), and **200/201** with the right role.

The same commands also work in the VS Code terminal (PowerShell: replace `curl` with `curl.exe`), or with
`python scripts/try_api.py --stage test`, which runs the whole scenario with real tokens.

---

## 8. Proof in the console (2 min)

1. **DynamoDB → `doura-test-tickets` → Explore items**: the ticket from L1 (`WAITING`, then `CANCELLED`), the ticket
   from Q1 (`CALLED`, then `SERVED`, with `served_at`), and `cin_hash` only.
2. **CloudWatch → Log groups → `/aws/lambda/doura-test-tickets`**: JSON logs `ticket_created` and `ticket_closed`.
   The CIN never appears (sensitive fields are masked).
3. **`/aws/lambda/doura-test-notifier`**: `notification_sent`.
4. **CloudWatch → Alarms**: one `doura-test-<function>-errors` alarm per Lambda.
5. **Mailbox**: the "Ticket ... servi" and "Ticket ... annule" e-mails.

---

## 9. Suggested order for the instructor (about 15 min)

1. Architecture tour (section 4): data model, Cognito, routes, triggers.
2. Public API in the browser, then a 401 without a token (section 5).
3. API Gateway Test tab: show the Lambda integration in the logs (section 5).
4. Citizen story: L1, L1-bis, L3, L5, L6, L7.
5. Agent story: Q1 (Display tab updates), Q2, T1 (e-mail arrives), T2.
6. Citizen cancels: T3 (e-mail).
7. Manager story: M1, M2, M3, M4.
8. Real Cognito: users and groups, a token from CloudShell, Test authorizer, real calls (section 7).
9. Proof: DynamoDB items, CloudWatch logs, alarms (section 8).

## 10. Troubleshooting

| Problem | Fix |
|---|---|
| Display page shows no ticket | Normal if nobody was called yet: it only shows CALLED tickets. Run Q1. Also check the URL ends with `?agency=AG-TUN-03`. |
| Test authorizer returns 401 with a fresh token | Paste the **IdToken** (not the AccessToken), with no extra spaces or line breaks. Tokens expire after 1 hour. |
| Q1 returns 204 | No waiting ticket today. Run L1 and L2 again, or run the seed (Preparation, step 3). |
| L1 returns 409 at the start | This citizen already has an active ticket today. Change `sub` and `cin`, or cancel it with T3. |
| No e-mail | Confirm the SNS subscription (Preparation, step 2), and check your spam folder. |
| T1 returns 409 | The ticket is not `CALLED`. Use the `ticket_id` returned by Q1. |
| CloudShell `NotAuthorizedException` | Wrong password for the test users (default: `Doura#Demo2026`, unless `DOURA_TEST_PASSWORD` was set at deploy time). |
| Expired session / `ExpiredToken` | Restart the Learner Lab and reopen the console. |
