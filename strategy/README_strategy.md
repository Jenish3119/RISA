# CampusFest 2026, Bengaluru: Attendee Growth (RISA Labs Growth APM, Challenge A)

Advait Pathak, IIT (BHU) Varanasi

**Deliverables in this folder**
- `RISA_Growth_APM_Deck.pdf` is the 3-slide submission, with `RISA_Growth_APM_Deck.pptx` as its editable source.
- `_analysis/analysis.md` holds the full analysis: every number, test and calculation.
- `_analysis/metrics.json` has the key numbers in machine-readable form.
- `_analysis/scripts/` contains the Python pipeline.
- `_build/` contains the deck build scripts and charts.
- `_brand/` contains the RISA brand guide, the Geist fonts and the logos.

Tags used throughout:
- **[Data]** is computed from the RISA Attendee Dataset.
- **[Assumption]** is our planning input, and slide 3 tests each one.
- **[External]** comes from an outside source.

---

## 1. Choice of challenge and city

**Challenge A, attendee growth.** The attendee dataset is much richer than the sponsor one: 2,800 registrants, 11,650 interactions and 3,390 check-ins, against 58 sponsor opportunities. That is enough for hypothesis tests and a propensity model, and the biggest lever in the data, the 31% of registrants who never showed up, is an attendee problem.

**City: Bengaluru.**
- **College density [External].** Bengaluru Urban has 1,106 colleges, the most of any Indian district and 57% more than #2 Jaipur with 703 (AISHE 2021–22, reported by Siasat: https://www.siasat.com/no-of-colleges-in-each-district-in-india-know-where-hyderabad-stands-2965076).
- **Fit with our best channels [Data].** The channels that work are college partners, referrals, ambassadors and community groups, with 75–86% show-up against 50% for paid. They scale with campuses per km, not with ad reach.
- **Sponsor depth [Assumption].** A dense base of startup and consumer-brand HQs makes the ₹1.1L of sponsor co-funding that the stretch case needs believable.

## 2. Data preparation [Data]

The full audit is in `analysis.md` §1. In summary:
- **External people only.** We removed 40 internal, 10 staff and 10 test people.
- **Import duplicates removed:** 20 check-ins, 4 status-history rows and 2 daily-marketing rows.
- **Attendee definition.** An attendee is a distinct external person with at least one admitted and verified check-in. This removes 50 denied and 30 pending check-ins plus 1,200 repeat admissions. The naive count of 3,310 admitted rows falls to **2,050 unique attendees**: 1,925 registrants and 125 walk-ins.
- **Registration status** is the latest version effective before the event started. That gives 2,500 confirmed, 183 cancelled, 88 waitlisted and 29 still "interested".
- **Spend is net of vendor credits:** ₹2,80,500 − ₹6,500 = **₹2,74,000**.
- **Reach is never summed as people,** because summed reported_reach (666k) is not a count of unique people.

## 3. 2025 funnel and unit economics [Data]

The funnel ran as follows:
- 1.03M impressions
- 32,070 clicks (CTR 3.1%)
- 24,645 landing-page sessions
- 5,548 form starts
- 3,500 identified people
- 2,800 registered (80% of identified)
- 2,500 confirmed (89.3%)
- 1,925 attended (77.0% of confirmed, 68.8% of registered)

Adding the 125 walk-ins gives 2,050 unique attendees. Against the plans, that is 114% of the launch goal (1,800) and 93% of the revised goal (2,200).

| Channel | Spend | Registrations | Show-up | Cost per attendee | Marginal cost per attendee (b = 0.4) |
|---|---|---|---|---|---|
| Campus Ambassadors | ₹42k | 520 | 75.0% | ₹108 | ₹269 |
| Paid Social | ₹93k | 680 | 50.0% | ₹274 | ₹684 |
| Creator Partners | ₹59k | 350 | 50.0% | ₹337 | ₹843 |
| College Partnerships | ₹31k | 450 | 85.6% | ₹81 | ₹201 |
| Student Referrals | ₹19k | 350 | 78.6% | ₹69 | ₹173 |
| Organic Search | ₹14k | 250 | 78.0% | ₹72 | ₹180 |
| Community Groups | ₹16k | 200 | 82.5% | ₹97 | ₹242 |

Paid social and creators took 55% of spend and produced 27% of attendees.

## 4. Hypothesis tests and models [Data]

All 28 tests are in `analysis.md` §3, with Holm correction across the family. The tests the deck relies on:
- **Show-up differs by channel.** χ²(6) = 280, p < 1e-50, Cramér's V = 0.32. Peer, partner and organic channels show up at 79.7% vs 50.0% for paid, a gap of +29.7 pp (95% CI 26.1–33.2).
- **Only confirmed registrants attend.** 0 of the 300 non-confirmed registrants attended (χ² p < 1e-150).
- **Engagement is a proxy for channel, not a cause.** A brochure download is linked to +12.8 pp show-up unadjusted, but the adjusted OR is 1.09 (p = 0.37). Nurture email shows nothing: OR 1.02, p = 0.89.
- **Registration timing is also a channel effect.** Early vs late registrants give a CMH OR of 0.97 (p = 0.73).
- **The 14-day window.** 100% of registrations happened within 14 days of first identification, with a median of 7 days.
- **Attendance model.** Logistic regression scores 5×3-fold cross-validated **AUC 0.80 ± 0.02**; gradient boosting scores 0.79 and adds nothing. The drivers are confirmed status and channel.
- **Spend response.**
  - Method: weekly campaign panel with campaign fixed effects and cluster-robust standard errors.
  - Registrations elasticity: **0.41** (CI −0.07 to 0.89, weak).
  - Impressions elasticity: 0.29 (CI 0.12–0.46).
  - We use b = 0.40, with sensitivity at 0.25 and 0.60.
- **Sponsor activations** show no within-campaign uplift, and the dataset itself says the link is an association only.

## 5. 2026 targets: calculations

**Media response curve.** For each channel, attendees from spend S are A_c(S) = A_c,2025 × (S / S_c,2025)^0.4. Budget is allocated by greedy water-filling in ₹250 steps, and each channel is capped at 0.5–2× its 2025 spend.

### Base case, ₹3.0L → 2,592 attendees (+26%, ₹116 per attendee)

| Component | Cost | Attendees | Arithmetic |
|---|---|---|---|
| Reallocated media | ₹2.55L | 2,051 (+126) | Response curve [Data + Assumption b] |
| Show-up program | ₹15k | +103 | 2,574 confirmed × 4 pp [Assumption] |
| Waitlist promotion and win-back | ₹0 | +48 | 90 × 50% × 77.0% + 187 × 10% × 72.2% |
| College groups | ₹10k | +109 | 6 colleges × 25 × 85.6% × 0.85 overlap |
| Referral loop | ₹15k | +103 | 2,574 × 6% × 78.6% × 0.85 |
| Warm-lead recovery | ₹5k | +53 | 382 × 20% × 89.3% × 77.0% |
| Walk-ins | ₹0 | 125 | Held at 2025 |
| **Total** | **₹3.0L** | **2,592** | 3,241 registrations, 76.1% show-up |

### Stretch case, ₹4.1L → 3,412 attendees (+66%, ₹120 per attendee)

The stretch case changes these inputs from the base:
- **Media:** ₹3.4L, giving 2,290 attendees from media.
- **Show-up program:** 8 pp uplift.
- **Waitlist promotion and win-back:** 80% of the waitlist promoted and 20% of cancellations won back.
- **College groups:** 15 colleges × 30 registrations each.
- **Referral loop:** 12% of confirmed registrants bring a friend.
- **Warm-lead recovery:** 35% complete registration.
- **Walk-ins:** 150.

The extra ₹1.1L is assumed to be co-funded by sponsors; the 2025 sponsor data reports ₹22.4L confirmed. If that funding is not signed by T-8, we run the base case.

**Capacity [Assumption].** We assume a venue of 3,000 per day. Peak-day share was 69.8% of unique attendees [Data], so the unique ceiling is about 4,300. The stretch peak day is about 2,380. The binding risk is the gate rather than the venue: 400 check-ins came in the 6 pm hour on Day 1, which becomes about 670 at stretch volume, so we plan for 4 scanner lanes and QR tickets.

## 6. Prioritisation framework (ICE)

The score is ICE = Impact × Confidence × Ease ÷ 100, with each factor on a 1–10 scale:
- **Impact** is base attendees ÷ 15.
- **Confidence** is 8 when the effect is measured in the data, 6 when the rate is measured but take-up is assumed, and 4 when it is mostly assumed.
- **Ease** goes down with cost, new tooling and the people needed.

| Rank | Bet | I | C | E | ICE |
|---|---|---|---|---|---|
| 1 | Reallocate media | 8.4 | 8 | 9 | 6.0 |
| 2 | Show-up + waitlist + win-back | 10 | 6 | 8 | 4.8 |
| 3 | College groups from January | 7.3 | 6 | 6 | 2.6 |
| 4 | Referral loop (rewarded on check-in) | 6.9 | 4 | 7 | 1.9 |
| 5 | 14-day warm-lead recovery | 3.5 | 6 | 9 | 1.9 |

Bets 4 and 5 tie, and referral ranks higher on its stretch upside.

**Deprioritised:**
- **Scaling paid social and creators.** They are kept at 0.5× of 2025 spend for discovery and as a test cell.
- **Generic nurture email.**

**Rejected:**
- **A celebrity headliner,** which would cost more than the whole budget and cannot be tested before the event.
- **Counting sponsor activations toward attendance,** since the data shows no uplift from them.

## 7. Thresholds

Lines are set from 2025 campaign-week percentiles: scale at P25, change at P75 and stop at P90.

| Metric | Scale | Change | Stop |
|---|---|---|---|
| Cost per registration | ≤ ₹51 | > ₹109 | > ₹198 |
| Click → form-start | — | < 14.2% | < 11.2% |
| Cohort confirm rate | — | < 94% | < 92% |
| Cohort cancel rate | — | > 10.8% | > 13.7% |

Cohort confirm and cancel rates correlate with cohort show-up at r = +0.57 and −0.59. The full table is in `analysis.md` §6.

## 8. Tools used

- **Python** (pandas, scipy, statsmodels, scikit-learn, matplotlib) for the analysis.
- **Node** with pptxgenjs for the deck. The build reuses my own HiLabs deck helpers (`lib.js`), re-skinned to the RISA brand as `lib_risa.js`.
- **LibreOffice** for the PDF export.
- **Claude** (Anthropic) as an AI assistant for analysis, research and building the deck. Every number in the deck was checked against the script outputs.
- **RISA brand**, read from risalabs.ai: Geist and Geist Mono (OFL Google Fonts), RISA blue #0F5BFF, black and white.

**To rebuild:**
1. Run `python3 _analysis/scripts/{clean,funnel,tests,model,forecast,build_metrics}.py`.
2. Run `python3 _build/charts_risa.py`.
3. Run `NODE_PATH=<node_modules with pptxgenjs, react, react-dom, react-icons, sharp> SKILL=<pptx skill dir> node _build/risa_deck.js out.pptx`.

## 9. Known limitations

- **The data is synthetic and unusually clean** (show-up is exactly 50.0% for two channels), so the p-values overstate real-world certainty.
- **The spend elasticity is weakly identified,** so we report sensitivity ranges and cap channel moves at 0.5–2×.
- **Lever take-up rates are assumptions.** Each one has a holdout test and a stop line on slide 3.
- **Attribution is single-touch,** and walk-ins cannot be attributed.
- **City and venue facts come from outside the dataset,** and the venue capacity is assumed.
- **The slide 3 dashboard is an illustrative T-4 snapshot.** The working Growth Center (Part 2) is a separate deliverable.
