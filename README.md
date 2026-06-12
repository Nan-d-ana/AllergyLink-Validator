# ⚕️ Intelli-Guard: Intelligent Prescription Safety Validator & Audit Engine

An enterprise-ready Clinical Decision Support System (CDSS) featuring an upstream dynamic patient intake portal, an automated unstructured clinical text parsing pipeline, and a deep relational cross-screening rule validation database matrix.

## 🚀 Key Innovation Pillars
- **Excipient-Level Matrix Mapping:** Cross-screens dynamic patient free-text food and drug entries directly against underlying active chemical components and manufacturing vehicle excipients.
- **Structural Cross-Reactivity Engine:** Implements relational query sets to compute structural category conflicts, preventing accidental allergen exposure (e.g., catching cross-reactivities across drug groupings).
- **Zero-Friction Ingestion Pipeline:** Uses an NLP-driven clinical text parser with strict word-boundary regular expressions to seamlessly extract valid formulary items from doctor dictation notes, dropping input latency.
- **Immutable Compliance Audit Logging:** Secures an accountability trail via a strict risk-override workflow modal that locks explicit clinician justifications directly to the relational database cluster.

---

## 🏗️ System Architecture & Folder Layout
The system is built as a highly responsive Single Page Application (SPA) architecture utilizing a thread-safe, lazy-loading connection pool manager to minimize socket handshake overhead.

```text
prescription-validator/
│
├── app.py                  # Core Flask Backend, Connection Pool, & Safety Verification Routes
├── .gitignore              # Local environment cache file ignoring rules
└── templates/
    └── index.html          # Unified Portal UI Framework (Tailwind CSS Gateway Architecture)