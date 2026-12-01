# Classmate Usability Review Script

**Project:** Autonomous Multi-Agent Disaster Relief & Emergency Dispatch Engine (ResQ Command)
**Purpose:** Short, neutral walkthrough script (10–12 minutes per participant) to observe whether a first-time user can understand the interface and complete the core incident-to-decision workflow without coaching.

> **Instructions for the facilitator**
> - Use a disposable demo database (`RELIEF_DATABASE_PATH`) pre-seeded with at least two sample resources (e.g., an ambulance pool and a community shelter) so recommendations have inventory to match.
> - Read the opening note aloud, then hand the mouse/keyboard to your classmate.
> - Ask them to think aloud. **Do not point at buttons or explain rules while a task is in progress**—note any hesitation or confusion in `USABILITY_RESULTS_TEMPLATE.md`.
> - Do **not** record sensitive personal data; first names or participant codes (`P1`, `P2`, …) are sufficient.

---

## 1. Opening note (read to participant — 1 minute)

> *"Thank you for helping us test our college prototype, ResQ Command. This is an academic decision-support dashboard using simulated disaster data—it does not contact emergency services or dispatch real teams, and it does not verify operator login identities. We are testing the interface, not you. Please think out loud as you try four short tasks, and tell us whenever a label, number, or step feels unclear."*

---

## 2. Tasks (8–10 minutes)

### Task 1 — Report a new incident
> *"Imagine a field report just arrived: flooding near Riverfront Primary School affecting about 60 people, who need medical help and shelter. Please record this incident in the dashboard (you may either enter sample coordinates or leave coordinates blank)."*

**What to observe:**
- Did they find the **Report Incident** button without help?
- Were required fields, validation hints, and `Help Needed` checkboxes clear?
- Did they understand that coordinates are optional?

---

### Task 2 — Understand the severity score and priority rank
> *"Find the incident you just created and tell us: what severity level and score did it receive, where is it placed in the open-incident priority queue, and why did the system give it that score and rank?"*

**What to observe:**
- Could they locate the Priority Queue on the Dashboard or open the Incident Details view?
- Could they find the per-factor point breakdown (0–100) and the tie-breaker/ranking explanation?
- Did they understand that the score comes from documented prototype rules rather than a live forecast?

---

### Task 3 — Inspect the resource recommendation
> *"Locate the resource recommendation for this incident. Tell us which resources and quantities were suggested, whether any need could not be fully covered, and why those resources were chosen."*

**What to observe:**
- Did they find the recommendation on either **Incident Details** or the **Recommendations** page?
- Were matched quantities, available stock, and any unavailable/insufficient shortfall messages easy to distinguish?

---

### Task 4 — Record an operator decision
> *"Add a short note and approve (or reject) the recommendation. After confirming, explain in your own words what changed in the system and whether any real-world dispatch happened."*

**What to observe:**
- Was the confirmation dialog clear before they committed the decision?
- Did they understand that approving reserves units in the prototype's virtual inventory ledger (and prevents double-booking) without changing physical stock, verifying operator identity, or dispatching real responders?
- Could they find the recorded decision afterward in **Incident Details** or **Activity History**?

---

## 3. Post-task questions (2 minutes)

1. Which screen, label, or step was the most confusing or hardest to find?
2. Was it clear why the incident received its severity score and priority rank?
3. Was the boundary between *prototype virtual reservation* and *real-world emergency dispatch* clear?
4. On a 1–5 scale (`1 = very confusing`, `5 = very clear`), how understandable was the overall workflow?
5. What is one change you would make before a live demonstration?
