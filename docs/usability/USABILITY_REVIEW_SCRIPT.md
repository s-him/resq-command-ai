# Three-Classmate Usability Review Script

**Project:** Autonomous Multi-Agent Disaster Relief & Emergency Dispatch Engine (ResQ Command)
**Purpose:** Short, neutral walkthrough script (10–12 minutes per participant, for 3 classmates) to observe whether first-time users can complete the core workflow without coaching.

> **Instructions for the facilitator**
> - Run the app offline (`RESQ_ALERT_AUTO_SYNC_ENABLED=false`, `LLM_ENABLED=false`, `RESQ_ALLOW_AUTO_DISPATCH=false`) on a disposable SQLite database (`RELIEF_DATABASE_PATH`) pre-seeded with at least two sample resources (e.g., an ambulance pool and a community shelter).
> - Read the opening note aloud, then hand the mouse/keyboard to your classmate.
> - Ask them to think aloud. **Do not point at buttons or explain rules while a task is in progress**—record any hesitation or confusion in `USABILITY_RESULTS_TEMPLATE.md`.
> - Do **not** record sensitive personal data; participant codes (`P1`, `P2`, `P3`) are sufficient.

---

## 1. Opening note (read to participant — 1 minute)

> *"Thank you for helping us test our college prototype, ResQ Command. This is an academic decision-support dashboard using simulated disaster data—it does not contact emergency services or dispatch real teams, and it does not verify operator login identities. We are testing the interface, not you. Please think out loud as you try five short tasks, and tell us whenever a label, number, or step feels unclear."*

---

## 2. Five Tasks (8–10 minutes)

### Task 1 — Create an incident
> *"Imagine a field report just arrived: flooding near Riverfront Primary School affecting about 120 people, who need medical help and shelter. Please record this incident in the dashboard (you may enter sample coordinates or leave coordinates blank)."*

**Observe:** Did they find **Report Incident**, understand required fields and `Help Needed` checkboxes, and submit cleanly?

---

### Task 2 — Understand its severity and priority explanation
> *"Open or locate the incident you just created and tell us: what severity level and score did it receive, what is its rank in the open-incident priority queue, and why did the system assign that score and rank?"*

**Observe:** Could they find the per-factor severity breakdown (0–100) and the priority ranking explanation, and tell that both come from documented prototype rules?

---

### Task 3 — Find a resource recommendation
> *"Locate the resource recommendation for this incident. Tell us which resources and quantities were suggested, whether any need was only partially covered or unavailable, and why those resources were chosen."*

**Observe:** Did they locate the recommendation on **Incident Details** or **Recommendations**, and distinguish matched quantities from shortfall/unavailable notices?

---

### Task 4 — Record an operator decision
> *"Add a short note and approve (or reject) the recommendation. After confirming, explain in your own words what changed in the system and whether any real-world dispatch occurred."*

**Observe:** Was the confirmation dialog clear that approval reserves units in the prototype's virtual ledger without deducting physical stock, verifying operator identity, or dispatching real responders?

---

### Task 5 — Locate the activity history
> *"Find the recorded action history for this incident in the interface and confirm your decision appears there with its timestamp and note."*

**Observe:** Could they locate the audit entry on **Incident Details** (Decision / Operational Timeline) or the **Activity History** page?

---

## 3. Post-task questions (2 minutes)

1. Which screen, label, or step was the most confusing or hardest to find?
2. Was it clear why the incident received its severity score and priority rank?
3. Was the boundary between *prototype virtual reservation* and *real-world emergency dispatch* clear?
4. On a 1–5 scale (`1 = very confusing`, `5 = very clear`), how understandable was the overall workflow?
5. What is one change you would make before a live demonstration?
