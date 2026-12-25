# Rollout plan

[← Back to the README](../../README.md)

**Status: a plan, not a commitment.** Nothing here is built yet. It's the route from one person's setup to something other people can use, in two phases:

1. **Quick self-host.** Someone technical goes from nothing to their first Telegram question in about 15 minutes.
2. **Quick start for anyone.** Someone non-technical signs up, approves their bank and gets their first question, with nothing to install.

Phase 1 is worth doing on its own. Phase 2 is a different kind of project, with regulation, running costs and other people's bank data, so it only starts if the [checks between the phases](#between-the-phases-is-it-worth-going-on) pass.

## What the product is

A money diary that fills itself in. A payment happens, you say what it was in a tap or a few words, and later you can ask about it. That's the part to protect. Budgets, rules, taxonomy reviews and the rest support it, and a new user shouldn't meet them on the first day.

## Where it starts from

| Area | Today | In the way of |
|---|---|---|
| Accounts to create | Telegram bot, Anthropic key, Monzo developer client, DuckDNS | Both phases |
| Database | Bring your own Postgres | Phase 1 |
| Dashboard | Runs on your own computer, with Python and Poetry (WSL on some Windows machines) | Both |
| Configuration | A terminal wizard on your computer, then `config/.env` copied to the server | Phase 1 |
| Monzo webhook | Registered by hand in Monzo's API Playground | Phase 1 |
| Public address | Needed for the Monzo and Telegram webhooks | Phase 1 |
| Bank | Monzo only: its payload shape is read directly in the schema's views and the server | Phase 2 |
| Users | One: no owner on any table, one chat ID, one Monzo login | Phase 2 |

The parts that carry over to both phases are the classification pipeline, the context and label history, the rules, the Ask agent and the tests.

---

## Phase 1: quick self-host

**For:** Monzo customers who are comfortable with Docker.

**The setup to aim for:**

1. Download one Compose file and run `docker compose up -d`.
2. Open the setup page and paste in a Telegram bot token, an Anthropic key and a Monzo client.
3. Press **Connect Monzo** and approve it in the Monzo app.
4. Past payments load, and the next payment asks its question.

### Decide first: does it need a public address?

This decides how simple Phase 1 can get, so test it before building the rest.

| Option | How payments arrive | For | Against |
|---|---|---|---|
| **A. Polling** | The app asks Monzo for new transactions every minute or so, and Telegram for new messages | No domain, open ports or certificate. Runs on a home machine or a Raspberry Pi | Questions arrive slightly later. Monzo publishes no rate limit figure |
| **B. A tunnel** | Webhooks, through Cloudflare Tunnel or Tailscale Funnel | Instant, with no open ports | One more account and one more service |
| **C. A domain and Caddy** | Webhooks, as now | Instant, and already works | The most setup |

**Recommendation:** make A the default if the test passes, and keep C for people who already have a server.

**The test:** run polling beside the webhook for a week. It passes if no payment is missed, questions arrive within two minutes, Monzo doesn't rate-limit it, and Monzo accepts a local redirect address for the approval step. If only the last one fails, look at another way to finish the approval before giving up on A.

### The work

Sizes are relative: S is one small PR, M is a few, L is a project of its own.

| # | Piece | Size | Done when |
|---|---|---|---|
| 1 | **Demo mode** | M | One command opens the dashboard on made-up data, with no accounts or keys |
| 2 | **Dashboard in Compose** | M | It runs as its own service, and is private by default |
| 3 | **Optional bundled Postgres** | S | A new install needs no database, and existing installs keep theirs |
| 4 | **Published images** | S | Installing needs no clone or build, on both amd64 and arm64 |
| 5 | **Connect Monzo** | M | Approving in the app is the only step after pasting in the client |
| 6 | **Setup page** | L | Nobody edits a file or uses `scp` |
| 7 | **History import** | M | The dashboard has data on the first day |
| 8 | **Simple first run** | M | A new user sees questions, an overview and Ask, and turns on the rest later |
| 9 | **Automatic backups and upgrades** | M | A lost disk or a bad release is recoverable by following one page |

#### 1. Demo mode

Made-up transactions, contexts and labels loaded into a throwaway database. Ask and classification show saved examples, since there's no key. It comes first because it lets people judge the project before setting anything up, and gives screenshots and tests a safe data set.

#### 2. Dashboard in Compose

- A separate image, so the server and worker images stay small.
- Bound to `127.0.0.1` by default. Reaching it from a phone goes through a private network such as Tailscale.
- Putting it on the public internet stays unsupported until it has a proper login. It shows a full bank history, so a shared password isn't enough.
- Measure memory with everything running before stating a minimum. The current 1 GB target doesn't include Postgres or Streamlit.

#### 3. Optional bundled Postgres

- A Compose profile, on for new installs and off for anyone who sets `DB_HOST`.
- No published port, a generated password, and a named volume.
- It creates the Ask agent's read-only login too, so Ask works without running SQL by hand.

#### 4. Published images

Built by CI, tagged by version, and published to GitHub's container registry. Installs pin a version rather than following `latest`.

#### 5. Connect Monzo

`/oauth/start` already handles the approval. After it, the app should:

1. Wait until the user has approved access in the Monzo app. The token [has no permissions until then](https://docs.monzo.com/).
2. List the accounts and let the user choose, if there's more than one.
3. If using webhooks, register its own, and remove only older ones pointing at this same app. Never touch webhooks belonging to something else.
4. Confirm on Telegram.

Creating the Monzo developer client stays manual. A shared one can't ship in a public repository, because its secret would be public too, and Monzo limits each client to its owner and a small set of allowed users. The setup page should show the exact values to paste.

#### 6. Setup page

The terminal wizard's checks already exist and can be reused behind a web form. What's new:

- The server needs a setup mode, since today it won't start without its secrets.
- The page must need a one-time code, printed in the container's log, and shut itself off when setup finishes. Otherwise the first visitor could claim the install.
- Saved secrets are never shown again, only replaced.
- Telegram: open a `t.me/<bot>?start=<code>` link and press Start, which gives the app the chat ID.

#### 7. History import

Monzo allows [the full history for 5 minutes after approval, then the last 90 days](https://docs.monzo.com/), so the import has to start as soon as access is approved.

- Imported payments must not send Telegram questions.
- Show an estimated Claude cost before classifying them, and let the user choose how far back to go.
- Mark them as imported without context, so they aren't mistaken for payments someone explained.

#### 8. Simple first run

Start with a small set of categories. Offer rules once there's a pattern to suggest, budgets after a full month, and taxonomy reviews when there's enough history. Everything stays available in Settings.

#### 9. Automatic backups and upgrades

- With Postgres bundled, the app becomes responsible for backups: a scheduled database dump, a copy somewhere other than the same disk, and a tested restore.
- A dump before each upgrade, release notes, and a documented way back.

### Order

Polling test → 1 → 2 and 3 → 4 → 5 → 7 → 6 → 8 → 9.

Backups (9) must be finished before bundled Postgres is recommended to anyone else.

### Phase 1 is finished when

- Three people who haven't seen the project set it up from the docs alone, in 15 minutes or less once they have their accounts.
- None of them needs Python, a database or a text editor.
- An existing install upgrades without losing data or changing its database.

---

## Between the phases: is it worth going on?

The biggest risk isn't technical. It's whether people other than the author keep answering the questions. Find out before paying for anything in Phase 2.

Run Phase 1 with 5 to 10 people for at least four weeks. The thresholds below are starting points; fix them before the trial begins.

| Question | Go on if |
|---|---|
| Do people keep answering? | At least half still answer most questions in week four |
| Do they get something back? | At least half use Ask or the overview weekly, unprompted |
| Would they pay? | Several say yes to a specific price, not to the idea |
| Does the cost work? | Claude's cost per active user, measured from `llm_calls`, leaves room under that price |
| Is a later question still useful? | People answer nearly as often when the question arrives hours late (see below) |

If people stop answering, fix that first: fewer questions, only the ambiguous payments, or one evening round-up. If it can't be fixed, stop at Phase 1. That's still a good open-source project.

**Ways to stop short of Phase 2:** keep it as a self-hosted project, or offer paid setup help. Hosting private copies for other people isn't a shortcut, because it brings most of Phase 2's duties with it.

---

## Phase 2: quick start for anyone

**For:** people in the UK with any major bank and no technical knowledge.

**The sign-up to aim for:** create an account → choose a bank → approve in the bank's app → choose where questions arrive → done.

### Decision 1: how to get bank data

Monzo's developer API is ruled out. [Monzo says](https://docs.monzo.com/) it "is not suitable for building public applications". This needs open banking, which is a regulated activity.

| Option | What it means | For | Against |
|---|---|---|---|
| **A. Agent of a regulated provider** | A provider such as TrueLayer supplies the connections, and this project acts as its registered agent | No authorisation of our own. [TrueLayer documents this route](https://support.truelayer.com/hc/en-us/sections/360004625517-Being-an-Agent-of-TrueLayer) | Provider's fees, checks and terms. Tied to one provider |
| **B. Register with the FCA** | Become a registered account information service provider (RAISP) | Independent of any one provider's agent terms | [£1,130 application fee](https://www.fca.org.uk/firms/authorisation/apply/fees), [professional indemnity insurance or a comparable guarantee](https://www.fca.org.uk/firms/apply-emoney-payment-institution/raisp), and ongoing duties |
| **C. Statement upload** | Users upload a CSV from their bank | No bank connection to build | Loses the question at the point of purchase, which is the product |

**Recommendation:** A, moving to B only if volume justifies it. C is useful for loading history, not as the main route.

Get quotes from at least two providers. Ask each about agent terms, minimum spend, UK bank coverage, how quickly new and pending transactions appear, and any limit on background refreshes.

**This isn't legal advice.** Get a specialist's view before connecting anyone's account under Phase 2. Also confirm how often users must renew their consent: the FCA's pages mention 90 days, but the page found was from 2023.

### Test before building: is the data quick enough?

Monzo's webhook is close to instant. Open banking usually means checking the bank for changes, so questions may come much later. Connect a few accounts at different banks through a provider's trial and time the gap between payment and data. Then choose:

- **Minutes:** keep the question at the point of purchase.
- **Hours:** switch to one evening round-up ("5 payments today, what were they?").
- **A day or more:** rethink the product before going further.

### Decision 2: keeping users apart

| Option | For | Against |
|---|---|---|
| **A. A separate copy per user** | Almost no code changes, strong separation | Cost and upkeep grow with every user |
| **B. A database per user, shared app** | Strong separation, few query changes | Upgrades and connections get harder with numbers |
| **C. Shared tables with an owner on every row** | Cheapest to run, standard for hosted apps | Touches every table, view and query. One mistake could show someone another person's data |

**Recommendation:** C for a public launch, enforced by Postgres row-level security as well as in the app, with tests that try to read across users on every table. A is acceptable for a small pilot.

The Ask agent needs particular care, because it queries the database itself. Its login must be limited to one user by the database, not by its prompt.

### Decision 3: where questions arrive

| Option | For | Against |
|---|---|---|
| **A. One shared Telegram bot** | Mostly built. Joining is one link | Many people don't use Telegram. Payment details pass through it |
| **B. An installable web app with notifications** | One codebase, no app store | Notifications need the app added to the home screen on iPhone |
| **C. iPhone and Android apps** | The best experience, with quick replies from a notification | The most work, plus store reviews |

**Recommendation:** B with A as an option, then C if people stay.

### Decision 4: the interface

Streamlit suits a private dashboard, not a public product with accounts and phone screens. Keep it for self-hosting. Build a JSON API over the existing pipeline code, and a small web app on top with four screens: questions, overview, Ask and settings.

### The work

| # | Piece | Size |
|---|---|---|
| 1 | Bank-neutral transactions: one internal format, with Monzo as the first adapter | L |
| 2 | Accounts and sign-in: passkeys or email links, recovery, sessions | M |
| 3 | Data ownership on every table, with row-level security | L |
| 4 | Bank connection: choose, approve, renew, disconnect | L |
| 5 | JSON API and web app | L |
| 6 | Notifications, on the channels chosen above | M |
| 7 | A job queue, replacing one hourly worker for one person | M |
| 8 | Claude cost limits per user, and a fallback when one is reached | S |
| 9 | Billing | M |
| 10 | Export and full deletion, by the user | M |
| 11 | Monitoring, support tools and an incident plan | M |

Piece 1 can be done in Phase 1 if there's demand for other banks. Don't add user ownership to the self-hosted version early: it makes everything harder for no benefit there.

**When data moves to the internal format, keep the original payload too.** Being able to rebuild from the raw record is one of the project's strengths.

### Duties that come with other people's data

Finish these before the first outside user, not before launch:

- **Data protection:** a privacy notice, a lawful basis, a data protection impact assessment, ICO registration if required, and agreements with every company that handles the data (hosting, bank provider, Anthropic, notifications).
- **Sensitive notes:** people will write about health, relationships and beliefs. Treat what they type as more sensitive than the transactions.
- **Claude:** say plainly what's sent and why. Send only what each job needs.
- **Security:** encrypted secrets and bank tokens, staff access that's limited and logged, and an outside penetration test before launch.
- **Leaving:** disconnecting stops collection straight away, and deletion covers backups within a stated time.
- **Advice:** describe spending, and don't recommend financial products. Get this line checked with the regulatory advice.

### Money

Work out the monthly cost per active user before choosing a price:

> bank connection + Claude + hosting + notifications + payment fees + support

Claude's share can be measured today from `llm_calls`. The bank provider's minimum fee matters most at the start, because it's owed however few users there are. Rules and one-tap answers reduce Claude calls, so they cut cost as well as effort.

**Licence:** the project is MIT, so anyone can host their own version, including commercially. Either accept that and compete on being the easy, trusted option, or keep the hosted parts in a separate private repository. Decide before writing them.

**Name:** pick something friendlier than "Bank Enrichment" for a public product, and check it's free to use.

### Order

1. Regulatory advice and provider quotes.
2. The data speed test.
3. **Stop or go.** Continue only if the route is allowed, affordable and quick enough.
4. Pieces 1 to 3, then 4 to 8.
5. A closed pilot of up to 20 people, free of charge.
6. Pieces 9 to 11 and the penetration test.
7. A public waiting list, let in gradually.

Steps 1 and 2 need almost no code, and they can end Phase 2 cheaply.

### Phase 2 is finished when

- Someone non-technical goes from sign-up to a connected bank in under 3 minutes, without help.
- The tests show no user can reach another's data, through the app or through Ask.
- A user can export and delete everything themselves.
- Income per active user covers the cost of serving them.

---

## Not planned

- Moving money or making payments.
- Investment, credit or product recommendations.
- Selling or sharing transaction data.
- Countries other than the UK.

## Still to find out

| Question | Blocks | How |
|---|---|---|
| Will Monzo tolerate polling, and accept a local redirect address? | Phase 1's design | One-week test |
| How much memory does the full stack need? | Phase 1's minimum server | Measure it |
| What does Claude cost per active user? | Importing history, and Phase 2's price | Query `llm_calls` |
| Do other people keep answering? | Phase 2 | The four-week trial |
| How quickly does open banking data arrive? | Phase 2 | Provider trial |
| What does the agent route cost and require? | Phase 2 | Provider quotes and a specialist |

## If you only do one thing

Build demo mode. It helps in every version of this plan, needs none of the decisions above, and is the quickest way to find out whether anyone else wants this.

*Outside facts (Monzo's API terms, FCA fees and rules, provider routes) were checked in December 2026. Check them again before relying on them.*
