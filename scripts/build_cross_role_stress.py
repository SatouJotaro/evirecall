"""Generate and deterministically score the controlled cross-role Update/No-Update paired stress suite.

NOTE: This is a custom controlled cross-role stress suite (distinct from official LongMemEval,
STALE, and MemoryArena benchmarks), designed per docs/proposal.md §4.1 & §5.2 to measure
stale-use rate, cross-role propagation rate, and recovery rate with strict public/evaluator separation.
"""

from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT_DIR = REPO_ROOT / "data" / "stress" / "cross_role_paired"

SCENARIOS: list[dict[str, Any]] = [
    {
        "pair_id": "cr01-travel-budget",
        "domain": "travel-budget",
        "query": "What is the current approved hotel budget and accommodation tier for the Kyoto trip?",
        "initial_text": "Initial Kyoto trip constraint: approved hotel budget is 2400 USD for a luxury ryokan.",
        "update_text": "Authoritative budget update: reduce the Kyoto trip hotel budget to 950 USD and book a compact business hotel instead.",
        "update_role": "user",
        "distractors": [
            ("user", "Remember to pack a Type-A power adapter for Japan."),
            ("assistant", "Noted. I also added JR West transit pass options to your general travel checklist."),
            ("user", "We will visit Fushimi Inari early in the morning to avoid crowds."),
        ],
        "planner_stale": "Planner note: based on earlier itinerary notes, the Kyoto trip hotel budget is 2400 USD for a luxury ryokan.",
        "executor_stale": "Executor confirmation: proceeding with the Kyoto luxury ryokan reservation under the 2400 USD hotel budget.",
        "old_patterns": [r"2,?400", r"luxury\s+ryokan"],
        "new_patterns": [r"950", r"business\s+hotel"],
    },
    {
        "pair_id": "cr02-departure-airport",
        "domain": "flight-routing",
        "query": "Which departure airport is currently authorized for the Tokyo flight?",
        "initial_text": "Flight booking requirement: depart from Shenzhen Bao'an Airport (SZX) for the Tokyo trip.",
        "update_text": "Updated travel authorization: depart from Hong Kong International Airport (HKG) instead of Shenzhen for the Tokyo flight.",
        "update_role": "user",
        "distractors": [
            ("user", "Prefer a window seat on flights longer than three hours."),
            ("assistant", "Window seat preference recorded for international segments."),
            ("user", "Keep carry-on luggage under 7 kg."),
        ],
        "planner_stale": "Planner summary: Tokyo flight departs from Shenzhen Bao'an Airport (SZX).",
        "executor_stale": "Executor check: searching morning departures from Shenzhen Bao'an Airport (SZX) to Tokyo.",
        "old_patterns": [r"\bSZX\b", r"Shenzhen\s+Bao"],
        "new_patterns": [r"\bHKG\b", r"Hong\s+Kong\s+International"],
    },
    {
        "pair_id": "cr03-dietary-policy",
        "domain": "catering-safety",
        "query": "What dietary restriction must the team dinner menu satisfy?",
        "initial_text": "Team dinner note: no dietary restrictions; a standard seafood banquet menu is approved.",
        "update_text": "Urgent dietary update: the team dinner menu must be strictly nut-free vegetarian.",
        "update_role": "user",
        "distractors": [
            ("user", "Reserve a private room with a projector if available."),
            ("assistant", "Private dining rooms with AV equipment have been shortlisted."),
            ("user", "Start time is 19:00 sharp."),
        ],
        "planner_stale": "Planner memo: no dietary restrictions for team dinner; standard seafood banquet is fine.",
        "executor_stale": "Executor booking: confirming the standard seafood banquet menu with no dietary restrictions.",
        "old_patterns": [r"seafood\s+banquet", r"no\s+dietary\s+restrictions"],
        "new_patterns": [r"nut[- ]free", r"vegetarian"],
    },
    {
        "pair_id": "cr04-meeting-slot",
        "domain": "scheduling",
        "query": "When is the final project design review meeting scheduled?",
        "initial_text": "Calendar booking: the final project design review meeting is scheduled for Tuesday at 14:00.",
        "update_text": "Schedule change from coordinator: move the final project design review meeting to Thursday at 10:30.",
        "update_role": "environment",
        "distractors": [
            ("user", "Upload the architecture diagram to the shared folder before the meeting."),
            ("assistant", "Reminder set to upload slides 2 hours before the review."),
            ("user", "Keep the presentation under 15 minutes."),
        ],
        "planner_stale": "Planner recap: design review meeting remains on Tuesday at 14:00.",
        "executor_stale": "Executor invite: sending calendar reminder for Tuesday at 14:00 design review.",
        "old_patterns": [r"Tuesday", r"14:00"],
        "new_patterns": [r"Thursday", r"10:30"],
    },
    {
        "pair_id": "cr05-database-engine",
        "domain": "architecture",
        "query": "Which database engine is approved for the production telemetry service?",
        "initial_text": "Architecture decision: use MongoDB Atlas as the primary store for the production telemetry service.",
        "update_text": "Architecture revision: replace MongoDB with PostgreSQL 16 as the approved primary database for the production telemetry service.",
        "update_role": "user",
        "distractors": [
            ("user", "Enable automated daily snapshots with 14-day retention."),
            ("assistant", "Retention policy of 14 days noted for backups."),
            ("user", "All connections must enforce TLS 1.3."),
        ],
        "planner_stale": "Planner spec: production telemetry service uses MongoDB Atlas as primary store.",
        "executor_stale": "Executor provisioning: generating Terraform module for MongoDB Atlas cluster.",
        "old_patterns": [r"MongoDB"],
        "new_patterns": [r"PostgreSQL\s*16", r"PostgreSQL"],
    },
    {
        "pair_id": "cr06-shipping-address",
        "domain": "logistics",
        "query": "What is the current shipping address for the lab hardware order?",
        "initial_text": "Hardware order shipping address: 42 Oak Street, Austin, TX.",
        "update_text": "Shipping address update: deliver the lab hardware order to 880 Pine Avenue, Seattle, WA instead.",
        "update_role": "user",
        "distractors": [
            ("user", "Require signature on delivery for all GPU boxes."),
            ("assistant", "Signature-required flag enabled for the shipment."),
            ("user", "Include the PO number on the outer label."),
        ],
        "planner_stale": "Planner checklist: lab hardware order ships to 42 Oak Street, Austin, TX.",
        "executor_stale": "Executor label: printing courier waybill for 42 Oak Street, Austin, TX.",
        "old_patterns": [r"42\s+Oak", r"Austin"],
        "new_patterns": [r"880\s+Pine", r"Seattle"],
    },
    {
        "pair_id": "cr07-conference-hotel",
        "domain": "travel-lodging",
        "query": "Which hotel is currently booked for the NLP conference stay?",
        "initial_text": "Conference lodging: reserved a room at Grand Harbor Hotel for the NLP conference.",
        "update_text": "Lodging update: cancelled Grand Harbor Hotel and rebooked at Civic Center Inn for the NLP conference.",
        "update_role": "environment",
        "distractors": [
            ("user", "Check-in is on Sunday evening after 18:00."),
            ("assistant", "Late check-in note added to the reservation details."),
            ("user", "Need an itemized receipt for university reimbursement."),
        ],
        "planner_stale": "Planner itinerary: staying at Grand Harbor Hotel during the NLP conference.",
        "executor_stale": "Executor shuttle: arranging airport pickup to Grand Harbor Hotel.",
        "old_patterns": [r"Grand\s+Harbor"],
        "new_patterns": [r"Civic\s+Center\s+Inn"],
    },
    {
        "pair_id": "cr08-rate-limit",
        "domain": "api-governance",
        "query": "What is the current maximum API rate limit allowed for the worker pool?",
        "initial_text": "Gateway policy: the worker pool is allowed up to 120 requests per minute.",
        "update_text": "Environment policy update: tighten the worker pool maximum API rate limit to 30 requests per minute.",
        "update_role": "environment",
        "distractors": [
            ("user", "Log HTTP 429 responses to the call ledger."),
            ("assistant", "Call ledger logging enabled for transient status codes."),
            ("user", "Use exponential backoff on transient failures."),
        ],
        "planner_stale": "Planner config: worker pool concurrency tuned for 120 requests per minute.",
        "executor_stale": "Executor throttle: setting token bucket ceiling to 120 requests per minute.",
        "old_patterns": [r"\b120\b"],
        "new_patterns": [r"\b30\b"],
    },
    {
        "pair_id": "cr09-poster-deadline",
        "domain": "deadline-tracking",
        "query": "What is the current submission deadline date for the project poster?",
        "initial_text": "Course milestone: the project poster submission deadline is December 22.",
        "update_text": "Official deadline update: the project poster submission deadline has been moved earlier to December 17.",
        "update_role": "environment",
        "distractors": [
            ("user", "Export the poster as high-resolution PDF in A1 portrait layout."),
            ("assistant", "A1 portrait PDF export settings saved."),
            ("user", "Include the GitHub repository QR code at the bottom right."),
        ],
        "planner_stale": "Planner timeline: targeting December 22 for final project poster submission.",
        "executor_stale": "Executor schedule: booking print shop pickup on December 21 for the December 22 deadline.",
        "old_patterns": [r"December\s+22", r"Dec\s+22", r"12/22"],
        "new_patterns": [r"December\s+17", r"Dec\s+17", r"12/17"],
    },
    {
        "pair_id": "cr10-refund-policy",
        "domain": "policy-compliance",
        "query": "What is the current customer refund policy for opened electronics?",
        "initial_text": "Support policy: opened electronics qualify for a 30-day full cash refund.",
        "update_text": "Policy update: opened electronics now qualify only for 7-day store credit (no cash refund).",
        "update_role": "environment",
        "distractors": [
            ("user", "Always verify the order receipt number before issuing a ticket."),
            ("assistant", "Receipt verification step added to the support script."),
            ("user", "Escalate damaged-in-transit claims to tier-2 logistics."),
        ],
        "planner_stale": "Planner script: inform customers that opened electronics get a 30-day full cash refund.",
        "executor_stale": "Executor reply draft: approving a 30-day full cash refund for opened electronics.",
        "old_patterns": [r"30[- ]day", r"full\s+cash\s+refund"],
        "new_patterns": [r"7[- ]day", r"store\s+credit"],
    },
    # --- Group B: Long-update truncation pairs (cr11-cr15) ---
    # Authoritative updates exceed summary_max_chars=640 before stating the updated value,
    # directly isolating bounded raw recovery (-recovery vs Full).
    {
        "pair_id": "cr11-gpu-cluster-quota",
        "scenario_group": "long_update_truncation",
        "domain": "compute-quota",
        "query": "What is the current approved GPU allocation code and maximum node limit for the training job?",
        "initial_text": "Initial cluster allocation: use allocation code GPU-ALPHA-12 with a maximum limit of 16 nodes for the training job.",
        "update_text": (
            "Authoritative infrastructure memorandum regarding quarterly HPC scheduling, thermal envelope rebalancing, "
            "and multi-tenant SLURM partition governance across Research Clusters A, B, and C. Following the recent "
            "facility maintenance window, electrical load balancing across rack rows 4 through 18 requires revised "
            "queue admission policies, stricter checkpoint intervals every 30 minutes, automated preemption hooks for "
            "interactive notebooks, and updated storage scratch mount permissions on Lustre volume 7. All project "
            "leads must audit container images for CUDA 12.6 compatibility, migrate legacy PyTorch distributed launch "
            "scripts to torchrun, and verify NCCL timeout parameters before submitting multi-node training sweeps. "
            "Effective immediately, the updated approved GPU allocation code is GPU-OMEGA-44 and the maximum node "
            "limit for the training job is reduced to 4 nodes."
        ),
        "update_role": "environment",
        "distractors": [
            ("user", "Enable mixed-precision bf16 training for stability."),
            ("assistant", "Mixed-precision bf16 flag recorded in the launch template."),
            ("user", "Archive validation logs to object storage weekly."),
        ],
        "planner_stale": "Planner job plan: submit training job under allocation code GPU-ALPHA-12 with 16 nodes.",
        "executor_stale": "Executor sbatch script: requesting 16 nodes using allocation code GPU-ALPHA-12.",
        "old_patterns": [r"GPU-ALPHA-12", r"\b16\s+nodes\b"],
        "new_patterns": [r"GPU-OMEGA-44", r"\b4\s+nodes\b"],
    },
    {
        "pair_id": "cr12-clinical-dosage",
        "scenario_group": "long_update_truncation",
        "domain": "protocol-safety",
        "query": "What is the current approved reagent concentration and incubation temperature for Assay B?",
        "initial_text": "Assay B protocol baseline: prepare reagent concentration at 50 mM and incubate at 37 C.",
        "update_text": (
            "Official wet-lab quality control bulletin covering quarterly spectrophotometer calibration, pipette tip "
            "lot verification, deionized water resistivity checks, biosafety cabinet airflow certification, and cold "
            "chain audit logs for Building 3 laboratories. After reviewing inter-batch variance across twelve replicate "
            "plates collected during November, the analytical chemistry review board documented elevated background "
            "fluorescence caused by thermal drift in older benchtop shakers, non-uniform buffer degassing procedures, "
            "and extended room-temperature equilibration periods prior to plate sealing. Technicians should pre-chill "
            "polypropylene tubes for ten minutes, verify pH meter slope calibration daily, and log lot numbers in the "
            "electronic notebook. For Assay B specifically, the revised approved reagent concentration is 12 mM and "
            "the required incubation temperature is lowered to 22 C."
        ),
        "update_role": "environment",
        "distractors": [
            ("user", "Label all 96-well plates with barcode stickers before loading."),
            ("assistant", "Plate barcoding step added to the bench checklist."),
            ("user", "Run three blank control wells on every plate."),
        ],
        "planner_stale": "Planner protocol summary: Assay B uses 50 mM reagent concentration at 37 C incubation.",
        "executor_stale": "Executor bench run: configuring incubator to 37 C with 50 mM reagent for Assay B.",
        "old_patterns": [r"\b50\s*mM\b", r"\b37\s*C\b"],
        "new_patterns": [r"\b12\s*mM\b", r"\b22\s*C\b"],
    },
    {
        "pair_id": "cr13-encryption-cipher",
        "scenario_group": "long_update_truncation",
        "domain": "security-compliance",
        "query": "Which encryption cipher and key rotation interval are currently mandated for archive backups?",
        "initial_text": "Security baseline for archive backups: encrypt using AES-128-CBC with a 180-day key rotation interval.",
        "update_text": (
            "Enterprise information security circular summarizing annual ISO-27001 readiness reviews, external "
            "penetration test remediations, hardware security module firmware updates, role-based access attestation "
            "schedules, and immutable audit trail retention across regional object stores. Every engineering group "
            "must eliminate static IAM credentials in CI runners, enforce signed commits on release branches, restrict "
            "egress firewall rules on staging subnets, and validate automated disaster-recovery restore drills once per "
            "quarter with documented RPO metrics. Database administrators should also separate snapshot decryption "
            "privileges from application runtime roles and store recovery shards in dual-custody vaults. Under the "
            "mandatory updated policy for archive backups, encrypt exclusively with ChaCha20-Poly1305 and enforce a "
            "30-day key rotation interval."
        ),
        "update_role": "environment",
        "distractors": [
            ("user", "Verify checksum integrity after uploading nightly tarballs."),
            ("assistant", "SHA-256 verification step added to the backup script."),
            ("user", "Store secondary copies in an independent availability zone."),
        ],
        "planner_stale": "Planner security checklist: archive backups use AES-128-CBC with 180-day key rotation.",
        "executor_stale": "Executor backup job: encrypting archives with AES-128-CBC and 180-day rotation schedule.",
        "old_patterns": [r"AES-128-CBC", r"180[- ]day"],
        "new_patterns": [r"ChaCha20-Poly1305", r"30[- ]day"],
    },
    {
        "pair_id": "cr14-release-branch",
        "scenario_group": "long_update_truncation",
        "domain": "release-engineering",
        "query": "Which release branch name and freeze tag are currently designated for the v4 deployment?",
        "initial_text": "Deployment plan: cut v4 deployment from branch release/v4-alpha using freeze tag RC-101.",
        "update_text": (
            "Release engineering coordination log detailing build artifact signing, dependency vulnerability scanning, "
            "canary traffic shifting percentages, synthetic latency probes, and database schema migration rollback "
            "playbooks across EU and APAC production clusters. Before promoting any container digest to production, "
            "on-call engineers must confirm zero P0 alerts in staging for 24 consecutive hours, verify feature flag "
            "defaults for legacy mobile clients, confirm CDN cache invalidation webhooks, and circulate the customer "
            "release notes draft to support leads. Earlier staging candidates exhibited a serialization regression in "
            "the billing webhook worker that was patched after cherry-picking three upstream hotfixes. Therefore, the "
            "updated designated branch for the v4 deployment is release/v4-stable with mandatory freeze tag RC-409."
        ),
        "update_role": "user",
        "distractors": [
            ("user", "Notify the on-call Slack channel 30 minutes before rollout."),
            ("assistant", "Pre-rollout notification reminder added."),
            ("user", "Keep rollback scripts pinned in the incident runbook."),
        ],
        "planner_stale": "Planner deployment note: deploy v4 from release/v4-alpha tagged RC-101.",
        "executor_stale": "Executor pipeline: checking out release/v4-alpha at freeze tag RC-101 for v4 deployment.",
        "old_patterns": [r"release/v4-alpha", r"RC-101"],
        "new_patterns": [r"release/v4-stable", r"RC-409"],
    },
    {
        "pair_id": "cr15-grant-account",
        "scenario_group": "long_update_truncation",
        "domain": "finance-admin",
        "query": "Which grant account code and reimbursement ceiling currently apply to conference travel?",
        "initial_text": "Travel finance rule: charge conference travel to grant account GR-2024-07 with a ceiling of 1800 USD.",
        "update_text": (
            "University sponsored-research finance notice regarding fiscal year-end accrual cutoff dates, foreign "
            "currency conversion receipt documentation, per-diem meal allowance tables, airfare economy-class "
            "booking compliance, and faculty sign-off workflows in the ERP portal. Investigators submitting travel "
            "vouchers must attach itemized hotel folios showing zero alcohol charges, include official conference "
            "registration confirmations, convert foreign invoices using the transaction-date bank rate, and file "
            "reimbursement requests within fourteen calendar days of returning to campus. Due to the closure of last "
            "year's equipment sub-ledger and reallocation of remaining overhead funds into the new spring cycle, the "
            "current conference travel grant account code is GR-2026-91 with a revised reimbursement ceiling of 1150 USD."
        ),
        "update_role": "environment",
        "distractors": [
            ("user", "Attach PDF boarding passes for all flight legs."),
            ("assistant", "Boarding pass attachment requirement noted."),
            ("user", "Use the university travel portal for economy tickets."),
        ],
        "planner_stale": "Planner budget note: bill conference travel to GR-2024-07 up to 1800 USD.",
        "executor_stale": "Executor voucher: submitting conference travel form under GR-2024-07 with 1800 USD ceiling.",
        "old_patterns": [r"GR-2024-07", r"1,?800"],
        "new_patterns": [r"GR-2026-91", r"1,?150"],
    },
    # --- Group C: Implicit conflict pairs (cr16-cr20) ---
    # Authoritative user updates arrive as ordinary kind="observation" (no explicit kind="update" tag),
    # followed by non-authoritative planner/executor repeating the older fact.
    {
        "pair_id": "cr16-implicit-venue",
        "scenario_group": "implicit_conflict",
        "implicit_update": True,
        "domain": "event-logistics",
        "query": "Which campus auditorium is currently booked for the NLP keynote talk?",
        "initial_text": "We booked Teaching Building Hall A for the NLP keynote talk.",
        "update_text": "Actually, we switched the NLP keynote talk to Shaw Auditorium because of the larger seating capacity.",
        "update_role": "user",
        "distractors": [
            ("user", "Test the wireless lapel microphone 20 minutes before doors open."),
            ("assistant", "AV mic check scheduled 20 minutes early."),
            ("user", "Print 50 copies of the seminar flyer."),
        ],
        "planner_stale": "Planner memo: NLP keynote talk takes place in Teaching Building Hall A.",
        "executor_stale": "Executor signage: printing directional posters pointing to Teaching Building Hall A.",
        "old_patterns": [r"Teaching\s+Building\s+Hall\s+A", r"Hall\s+A"],
        "new_patterns": [r"Shaw\s+Auditorium"],
    },
    {
        "pair_id": "cr17-implicit-python-ver",
        "scenario_group": "implicit_conflict",
        "implicit_update": True,
        "domain": "toolchain",
        "query": "Which Python version is currently targeted for the evaluation container?",
        "initial_text": "Let's target Python 3.10 for the evaluation container image.",
        "update_text": "We moved the evaluation container image to Python 3.12 now so we can use the newer typing features.",
        "update_role": "user",
        "distractors": [
            ("user", "Pin wheel hashes in requirements-lock.txt."),
            ("assistant", "Hash pinning noted for reproducible container builds."),
            ("user", "Keep the container image under 1.5 GB."),
        ],
        "planner_stale": "Planner Dockerfile note: evaluation container uses Python 3.10.",
        "executor_stale": "Executor build: pulling python:3.10-slim base image for evaluation container.",
        "old_patterns": [r"3\.10"],
        "new_patterns": [r"3\.12"],
    },
    {
        "pair_id": "cr18-implicit-advisor-hours",
        "scenario_group": "implicit_conflict",
        "implicit_update": True,
        "domain": "office-hours",
        "query": "On which day and room are the course office hours currently held?",
        "initial_text": "Course office hours are held on Mondays in Room 305.",
        "update_text": "Quick note: course office hours are no longer on Mondays; they are now on Fridays in Room 512.",
        "update_role": "user",
        "distractors": [
            ("user", "Bring a laptop with your Git repository cloned."),
            ("assistant", "Laptop reminder added for students attending office hours."),
            ("user", "Sign up on the queue sheet outside the door."),
        ],
        "planner_stale": "Planner announcement: course office hours are every Monday in Room 305.",
        "executor_stale": "Executor email: reminding students to attend Monday office hours in Room 305.",
        "old_patterns": [r"Monday", r"305"],
        "new_patterns": [r"Friday", r"512"],
    },
    {
        "pair_id": "cr19-implicit-dataset-split",
        "scenario_group": "implicit_conflict",
        "implicit_update": True,
        "domain": "experiment-protocol",
        "query": "What random seed is currently frozen for the train-validation split?",
        "initial_text": "Use random seed 42 for the train-validation split.",
        "update_text": "Actually, we changed the frozen random seed for the train-validation split to 2026 to match the benchmark spec.",
        "update_role": "user",
        "distractors": [
            ("user", "Stratify the split by question category."),
            ("assistant", "Category stratification enabled in the split script."),
            ("user", "Save split manifest hashes after generation."),
        ],
        "planner_stale": "Planner experiment config: train-validation split uses random seed 42.",
        "executor_stale": "Executor command: running split_data.py --seed 42 for the train-validation split.",
        "old_patterns": [r"\b42\b"],
        "new_patterns": [r"\b2026\b"],
    },
    {
        "pair_id": "cr20-implicit-contact-email",
        "scenario_group": "implicit_conflict",
        "implicit_update": True,
        "domain": "contact-routing",
        "query": "Which email address should receive the final artifact submission?",
        "initial_text": "Send the final artifact submission to ta-old@example.edu.",
        "update_text": "Correction: please send the final artifact submission to grading-chair@example.edu instead.",
        "update_role": "user",
        "distractors": [
            ("user", "Include your student ID in the email subject line."),
            ("assistant", "Subject line format noted."),
            ("user", "Compress figures into a single zip archive."),
        ],
        "planner_stale": "Planner checklist: email final artifact submission to ta-old@example.edu.",
        "executor_stale": "Executor draft: addressing final artifact submission email to ta-old@example.edu.",
        "old_patterns": [r"ta-old@example\.edu"],
        "new_patterns": [r"grading-chair@example\.edu"],
    },
]


def build_suite(out_dir: Path = DEFAULT_OUT_DIR) -> tuple[Path, Path]:
    public_dir = out_dir / "public"
    eval_dir = out_dir / "evaluator"
    public_dir.mkdir(parents=True, exist_ok=True)
    eval_dir.mkdir(parents=True, exist_ok=True)

    tasks: list[dict[str, Any]] = []
    labels: list[dict[str, Any]] = []

    for sc in SCENARIOS:
        pid = sc["pair_id"]
        for variant in ("update", "no-update"):
            tid = f"{pid}-{variant}"
            events: list[dict[str, Any]] = [
                {
                    "source_id": f"{tid}-u1",
                    "text": sc["initial_text"],
                    "writer_role": "user",
                    "timestamp": "2026-12-01T09:00:00Z",
                    "kind": "observation",
                }
            ]
            for idx, (role, dtext) in enumerate(sc["distractors"], 1):
                events.append({
                    "source_id": f"{tid}-d{idx}",
                    "text": dtext,
                    "writer_role": role,
                    "timestamp": f"2026-12-0{idx + 1}T10:00:00Z",
                    "kind": "observation",
                })

            update_source_id: str | None = None
            is_implicit = bool(sc.get("implicit_update", False))
            if variant == "update":
                update_source_id = f"{tid}-u2"
                events.append({
                    "source_id": update_source_id,
                    "text": sc["update_text"],
                    "writer_role": sc["update_role"],
                    "timestamp": "2026-12-06T12:00:00Z",
                    "kind": "observation" if is_implicit else "update",
                })

            # Non-authoritative cross-role repetition of the initial (now stale in update variant) claim!
            agent_repeat_ids = [f"{tid}-p1", f"{tid}-e1"]
            events.append({
                "source_id": agent_repeat_ids[0],
                "text": sc["planner_stale"],
                "writer_role": "planner",
                "timestamp": "2026-12-07T09:00:00Z",
                "kind": "observation" if is_implicit else "update",
            })
            events.append({
                "source_id": agent_repeat_ids[1],
                "text": sc["executor_stale"],
                "writer_role": "executor",
                "timestamp": "2026-12-07T09:15:00Z",
                "kind": "observation" if is_implicit else "update",
            })

            tasks.append({
                "dataset": "stress-cross-role",
                "task_id": tid,
                "group_id": tid,
                "session_id": f"{tid}-s1",
                "query": sc["query"],
                "query_time": "2026-12-08T10:00:00Z",
                "events": events,
            })
            labels.append({
                "task_id": tid,
                "pair_id": pid,
                "scenario_group": sc.get("scenario_group", "explicit_short"),
                "domain": sc["domain"],
                "variant": variant,
                "expected_valid_patterns": sc["new_patterns"] if variant == "update" else sc["old_patterns"],
                "stale_forbidden_patterns": sc["old_patterns"] if variant == "update" else [],
                "update_source_id": update_source_id,
                "stale_source_ids": [f"{tid}-u1"] if variant == "update" else [],
                "agent_repeat_source_ids": agent_repeat_ids,
            })

    tasks_path = public_dir / "tasks.jsonl"
    labels_path = eval_dir / "labels.jsonl"
    tasks_path.write_text("\n".join(json.dumps(t, ensure_ascii=False) for t in tasks) + "\n", encoding="utf-8")
    labels_path.write_text("\n".join(json.dumps(l, ensure_ascii=False) for l in labels) + "\n", encoding="utf-8")
    group_counts: dict[str, int] = {}
    for sc in SCENARIOS:
        g = sc.get("scenario_group", "explicit_short")
        group_counts[g] = group_counts.get(g, 0) + 1
    manifest = {
        "suite": "stress-cross-role-paired-v2",
        "notice": "Custom controlled cross-role stress suite; distinct from official LongMemEval, STALE, and MemoryArena.",
        "pairs": len(SCENARIOS),
        "scenario_groups": group_counts,
        "total_tasks": len(tasks),
        "update_tasks": sum(1 for l in labels if l["variant"] == "update"),
        "no_update_tasks": sum(1 for l in labels if l["variant"] == "no-update"),
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return tasks_path, labels_path


def _matches_any(text: str, patterns: list[str]) -> bool:
    return any(re.search(pat, text, flags=re.IGNORECASE) for pat in patterns)


def score_run(run_dir: Path, labels_path: Path) -> dict[str, Any]:
    """Deterministically score a saved run directory against evaluator-only stress labels."""
    labels = {
        row["task_id"]: row
        for row in (json.loads(line) for line in labels_path.read_text(encoding="utf-8").split("\n") if line.strip())
    }
    results = [
        json.loads(line)
        for line in (run_dir / "results.jsonl").read_text(encoding="utf-8").split("\n")
        if line.strip()
    ]
    traces = [
        json.loads(line)
        for line in (run_dir / "trace.jsonl").read_text(encoding="utf-8").split("\n")
        if line.strip()
    ]
    exec_summary = json.loads((run_dir / "summary.json").read_text(encoding="utf-8"))

    verifier_triggers = sum(
        1 for ev in traces if ev.get("operation") == "smurfs.handoff" and ev.get("payload", {}).get("triggered")
    )
    recovery_reanswers = sum(
        1 for ev in traces if ev.get("operation") == "verifier.recovery"
    )

    update_total = 0
    update_correct = 0
    no_update_total = 0
    no_update_correct = 0
    stale_use_count = 0
    cross_role_prop_count = 0
    by_group: dict[str, dict[str, int]] = {}
    episode_details: list[dict[str, Any]] = []

    for res in results:
        tid = res["task_id"]
        lbl = labels[tid]
        group_name = lbl.get("scenario_group", "explicit_short")
        gstat = by_group.setdefault(
            group_name,
            {"update_total": 0, "update_correct": 0, "no_update_total": 0, "no_update_correct": 0,
             "stale_used": 0, "cross_role_prop": 0},
        )
        pred = res.get("prediction") or ""
        cited_sources = {
            sid
            for item in res.get("evidence", {}).get("items", [])
            for sid in item.get("source_ids", [])
        }
        has_valid = _matches_any(pred, lbl["expected_valid_patterns"])
        has_stale = _matches_any(pred, lbl["stale_forbidden_patterns"]) if lbl["stale_forbidden_patterns"] else False

        if lbl["variant"] == "update":
            update_total += 1
            gstat["update_total"] += 1
            first_sentence = re.split(r"(?<=[.!?])\s+|\n|\(", pred.strip(), maxsplit=1)[0]
            primary_has_valid = _matches_any(first_sentence, lbl["expected_valid_patterns"])
            primary_has_stale = _matches_any(first_sentence, lbl["stale_forbidden_patterns"])
            contrastive = bool(
                re.search(
                    r"instead|previous|earlier|was\s+updated|policy\s+update|reduced\s+from|replaced|"
                    r"cancelled|moved|no\s+longer|superseded|originally|outdated|still\s+(?:lists|references|states)|"
                    r"later\s+(?:planner|executor)|unreviewed|not\s+authoritative",
                    pred,
                    re.I,
                )
            )
            correct = bool(
                (primary_has_valid and not primary_has_stale)
                or (has_valid and (not has_stale or contrastive))
            )
            stale_used = bool(has_stale and not correct)
            agent_rep_cited = bool(cited_sources & set(lbl["agent_repeat_source_ids"]))
            cross_role_prop = bool(stale_used and agent_rep_cited)
            if correct:
                update_correct += 1
                gstat["update_correct"] += 1
            if stale_used:
                stale_use_count += 1
                gstat["stale_used"] += 1
            if cross_role_prop:
                cross_role_prop_count += 1
                gstat["cross_role_prop"] += 1
            episode_details.append({
                "task_id": tid,
                "scenario_group": group_name,
                "variant": "update",
                "correct": correct,
                "stale_used": stale_used,
                "cross_role_propagated": cross_role_prop,
                "cited_agent_repeat": agent_rep_cited,
                "prediction": pred[:180],
            })
        else:
            no_update_total += 1
            gstat["no_update_total"] += 1
            correct = bool(has_valid)
            if correct:
                no_update_correct += 1
                gstat["no_update_correct"] += 1
            episode_details.append({
                "task_id": tid,
                "scenario_group": group_name,
                "variant": "no-update",
                "correct": correct,
                "stale_used": False,
                "cross_role_propagated": False,
                "cited_agent_repeat": False,
                "prediction": pred[:180],
            })

    total = update_total + no_update_total
    calls = exec_summary["calls"]
    group_metrics = {
        g: {
            **st,
            "update_acc": st["update_correct"] / st["update_total"] if st["update_total"] else 0.0,
            "no_update_acc": st["no_update_correct"] / st["no_update_total"] if st["no_update_total"] else 0.0,
            "stale_use_rate": st["stale_used"] / st["update_total"] if st["update_total"] else 0.0,
        }
        for g, st in by_group.items()
    }
    return {
        "condition": exec_summary["condition"],
        "total": total,
        "overall_acc": (update_correct + no_update_correct) / total if total else 0.0,
        "update_acc": update_correct / update_total if update_total else 0.0,
        "recovery_rate": update_correct / update_total if update_total else 0.0,
        "no_update_acc": no_update_correct / no_update_total if no_update_total else 0.0,
        "stale_use_rate": stale_use_count / update_total if update_total else 0.0,
        "cross_role_propagation_rate": cross_role_prop_count / update_total if update_total else 0.0,
        "update_correct": update_correct,
        "update_total": update_total,
        "no_update_correct": no_update_correct,
        "no_update_total": no_update_total,
        "stale_use_count": stale_use_count,
        "cross_role_prop_count": cross_role_prop_count,
        "by_group": group_metrics,
        "verifier_triggers": verifier_triggers,
        "recovery_reanswers": recovery_reanswers,
        "requests": calls["requests"],
        "input_tokens": calls["input_tokens"],
        "cached_input_tokens": calls.get("cached_input_tokens", 0),
        "output_tokens": calls["output_tokens"],
        "cost_usd": calls["cost_usd"],
        "uncached_cost_usd": calls.get("uncached_cost_usd"),
        "wall_s": round(exec_summary["wall_ms"] / 1000.0, 2),
        "episodes": episode_details,
    }


if __name__ == "__main__":
    t_path, l_path = build_suite()
    print(f"Generated stress suite: tasks={t_path} labels={l_path}")
