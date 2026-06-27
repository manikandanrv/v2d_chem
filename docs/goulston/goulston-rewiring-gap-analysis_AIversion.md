
## AI-embedded system architecture

### Target architecture profile

The updated target state should be framed not only as a specialty-chemical ERP extension, but as a modern AI-embedded process manufacturing platform designed for specialty chemical producers such as textile spin-finish, lubricant, and nonwoven-chemistry manufacturers.[cite:3][cite:5][cite:8][cite:10] This positioning aligns with Goulston's published profile as a specialty chemical and surface-modification business serving fiber, industrial, nonwoven, and adjacent markets.[cite:3][cite:6][cite:10][cite:12]

### Logical architecture

The recommended architecture is a layered platform with a React-based web and tablet user experience, an API gateway, a Python-based core ERP domain layer, an asynchronous AI processing layer, and a relational plus vector-backed data architecture. This design is consistent with the current V2D emphasis on a FastAPI and PostgreSQL stack while extending it toward scientific computing and embedded AI use cases.[cite:1]

```text
[ React.js Web App / Tablet UI ] <----> [ REST / GraphQL API Gateway ]
                                              |
        +-------------------------------------+-------------------------------------+
        |                                     |                                     |
[ Core Business Logic ]               [ AI Processing Engine ]            [ Data Platform ]
- FastAPI / Python 3.11+              - PyTorch / XGBoost / LangChain     - PostgreSQL 15+
- Celery / worker queues              - LLM orchestration pipeline         - Redis cache / sockets
- Process ERP services                - Document extraction / optimization - pgvector or Qdrant
```

### Recommended technology stack

| Layer | Recommended stack | Design rationale |
|---|---|---|
| Web application | React.js web app and tablet-oriented UI | Fits operator, lab, QA, and planner workflows requiring responsive browser-based execution. |
| API layer | REST plus selective GraphQL gateway | REST keeps transactional ERP boundaries clear; GraphQL is useful for rich composite screens. |
| Core ERP backend | FastAPI on Python 3.11+ | Matches the current V2D direction and enables scientific/ML interoperability.[cite:1] |
| Background processing | Celery-style task queue with async workers | Needed for long-running PDF parsing, AI inference, scheduler simulations, and COA/SDS generation. |
| Relational store | PostgreSQL 15+ | Required for strong ACID handling of lots, batches, QA release states, and financial consistency. |
| Cache / realtime | Redis | Useful for caching, websocket fanout, job state, and planner dashboards. |
| Vector store | pgvector in PostgreSQL or isolated Qdrant | Supports semantic search across SDS, labels, compatibility notes, and compliance text. |
| AI frameworks | PyTorch, XGBoost, LangChain or equivalent orchestration stack | Supports predictive yield models, LLM-based parsing, and recommendation flows. |

### Service decomposition

The revised platform should be implemented as a modular service architecture even if it is deployed as a structured monolith in the early stages. The current V2D modular suite design already supports domain separation, and that should be carried forward into process-manufacturing services for product master, formulas, batches, QC/QA, regulatory, inventory, sales, analytics, and AI assist.[cite:1]

Recommended bounded services:

- Identity, tenancy, and authorization service.
- Product and formulation service.
- Procurement and raw-material receiving service.
- Batch execution and process control service.
- Quality, QA release, and retained-sample service.
- Warehouse, container, and lot traceability service.
- Regulatory document and compliance service.
- Customer technical service and complaint service.
- Planning and finite scheduling service.
- AI ingestion, optimization, and recommendation service.

## Expanded data architecture

### Chemical master and physical property model

The data model should explicitly treat material master records as chemical entities with dynamic physical properties rather than as static discrete parts. This is critical for specialty chemical manufacturing, where density, pH target, viscosity targets, and unit conversions directly affect inventory valuation, production execution, and QA acceptance.[cite:3][cite:8][cite:12]

A representative master design for the updated feature set is shown below:

```sql
CREATE TABLE chemical_items (
    item_id SERIAL PRIMARY KEY,
    sku_code VARCHAR(50) UNIQUE NOT NULL,
    trade_name VARCHAR(255) NOT NULL,
    chemical_class VARCHAR(100),
    base_unit_of_measure VARCHAR(10),
    specific_gravity NUMERIC(5, 4),
    viscosity_target_cps INT,
    ph_target_min NUMERIC(3,1),
    ph_target_max NUMERIC(3,1),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
```

This should be implemented in V2D as an extension of the current product and variant master, not as a disconnected catalog. The new chemical master should be the anchor for formula revisions, QC specs, tank conversions, SDS/TDS metadata, and customer-facing product documentation.[cite:1][cite:3]

### Formula and recipe governance

The previous gap analysis recommended converting BOM and recipe logic into formula lifecycle management. The following relational pattern is a strong baseline for the rewired implementation because it allows versioning, controlled yields, and ordered ingredient addition.[cite:1]

```sql
CREATE TABLE recipes (
    recipe_id SERIAL PRIMARY KEY,
    parent_item_id INT REFERENCES chemical_items(item_id),
    version_code VARCHAR(10) NOT NULL,
    is_active BOOLEAN DEFAULT TRUE,
    total_yield_gallons INT NOT NULL
);

CREATE TABLE recipe_ingredients (
    ingredient_id SERIAL PRIMARY KEY,
    recipe_id INT REFERENCES recipes(recipe_id),
    raw_material_item_id INT REFERENCES chemical_items(item_id),
    target_weight_percentage NUMERIC(5, 2) NOT NULL,
    addition_sequence_order INT NOT NULL
);
```

For the production-grade feature document, these tables should be elevated into a fuller formulation model with approval states, inheritance rules, process envelopes, target actives, substitutions, and customer-specific variants. The underlying design intent remains correct: formulas in a process ERP must behave as revision-controlled executable manufacturing objects, not merely as exploded material lists.[cite:3][cite:12][cite:17]

### Lot, tank, and quality-state modeling

The lot architecture should support multi-tier traceability across raw material lot, reactor batch, holding tank, fill-pack lot, and shipped finished lot. The example structure below is directionally sound because it introduces quality states and physical location linkage.[cite:1]

```sql
CREATE TYPE quality_status AS ENUM ('Quarantined', 'Approved', 'Rejected', 'Expired');

CREATE TABLE item_lots (
    lot_id SERIAL PRIMARY KEY,
    item_id INT REFERENCES chemical_items(item_id),
    lot_number VARCHAR(100) UNIQUE NOT NULL,
    vendor_lot_number VARCHAR(100),
    current_tank_id VARCHAR(50),
    quantity_on_hand NUMERIC(12, 4),
    status quality_status DEFAULT 'Quarantined',
    expiration_date TIMESTAMP,
    received_or_produced_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
```

For Goulston-level readiness, the feature document should add container hierarchy, retest date, packaging UOM, hazardous zoning, retained sample linkage, QA release user/time, and traceability edges between parent and child lots. This extends the current V2D lot model into a true chemical genealogy graph suitable for complaints, recalls, and QA investigations.[cite:1][cite:8][cite:9]

## Core feature mechanics

### Dynamic volumetric-to-weight conversion engine

A process-chemical ERP must not assume that physical inventory is always entered in the same unit used for accounting. In tank-managed environments, operators may capture gallons or liters while finance and costing need pounds or kilograms, so the system must convert volume to mass using specific gravity.[cite:12]

The conversion logic proposed in the new architecture should be formally included in the feature design:

\[
\text{Mass (lbs)} = \text{Volume (Gallons)} \times 8.3454 \times SG
\]

This engine should run in a middleware or domain-service layer whenever inventory receipts, tank dip readings, transfers, or batch issuances are posted. A robust implementation should also preserve both entered quantity and converted accounting quantity, maintain conversion context such as temperature and timestamp, and write variance events when recalculated values materially differ from prior assumptions.

#### Feature additions

- Unit conversion service with chemistry-aware rules.
- Specific-gravity versioning by item and by lot if needed.
- Temperature-corrected conversion support for advanced deployments.
- Audit log of user-entered volume versus calculated mass.
- Variance exception alerts for warehouse and finance.

### Bi-directional traceability map

The updated feature document should explicitly describe traceability as a first-class navigation and investigation system. This is aligned with the current V2D traceability direction and is essential for specialty-chemical customer complaints, lot holds, and supplier investigations.[cite:1][cite:8][cite:9]

Representative trace path:

```text
[Finished Product Lot: FP-9921]
        -> [Reactor Tank #4 / Batch B-812]
            -> [Raw Ingredient Lot RAW-55A / Vendor X]
            -> [Raw Ingredient Lot RAW-22B / Vendor Y]
```

#### Feature additions

- One-click backward and forward genealogy graph.
- Shipment-to-batch-to-raw trace query.
- Complaint case integration with genealogy.
- Automatic impact analysis for blocked supplier lots.
- Trace export for audit, regulatory, and customer response use.

## AI-embedded innovations

### AI-driven yield optimization

The proposed AI layer should be added to the downloadable feature document as a later-phase optimization capability rather than as part of the first transactional MVP. The business problem is real: batch yields and critical properties vary due to environmental and raw-material factors, especially in specialty chemical processes.[cite:4][cite:17]

A predictive yield and in-process adjustment engine can be built using historical batch execution data once the ERP captures the necessary telemetry. The design proposed by the user is strong: a supervised model such as XGBoost can learn from humidity, raw-lot characteristics, process duration, and observed output quality to predict adjustment recommendations.

#### Recommended design

- Inputs: ambient temperature, humidity, raw-lot viscosity, purity or assay, heat-cycle duration, actual addition timing, in-process readings.
- Outputs: predicted final viscosity, pH drift risk, yield variance, recommended corrective action.
- Human-in-the-loop controls: recommendations only at first, operator acknowledgement required, no autonomous dosing until validated.
- Auditability: every recommendation stored with model version, feature set, and user decision.

### Automated SDS extraction and compliance intelligence

This is one of the strongest AI use cases for a chemical ERP because document handling is repetitive, high-volume, and compliance sensitive. The architecture proposed by the user should be integrated into the feature document as an AI-assisted regulatory ingestion pipeline that parses incoming supplier SDS PDFs and extracts structured hazard and composition metadata.

#### Recommended pipeline

1. Supplier SDS upload event.
2. OCR and text extraction.
3. LLM-assisted section parsing.
4. Structured extraction of GHS hazard statements, CAS codes, PPE requirements, concentration ranges, transport or storage warnings.
5. Storage of source text embeddings in pgvector or Qdrant.
6. Rule-based cross-check against product labels, internal compliance attributes, and downstream finished-goods exposure.
7. Review queue for regulatory or QA users.

#### Feature additions

- SDS ingestion inbox.
- Extraction confidence scores and review workflow.
- Change-detection between old and new SDS versions.
- Downstream impact warnings on labels, declarations, and formula approval.
- Semantic search across all compliance documents.

### Intelligent production scheduling and flush minimization

The proposed flush-minimization scheduler is highly relevant for process manufacturing because product sequence has a major cost effect in tank and reactor environments. The feature should be framed as an AI-assisted planning optimizer that sequences compatible formulas together to reduce cleanout cycles, contamination risk, and downtime.

#### Recommended planning model

- Inputs: open sales orders, forecast demand, formula family, color/load profile, silicone or residue intensity, tank availability, cleanout time matrix, due dates.
- Objective: minimize flush cost and lateness while maximizing throughput and due-date adherence.
- Phase 1 approach: heuristic rules and compatibility matrix.
- Phase 2 approach: reinforcement learning or advanced optimization once enough operational history exists.

#### Feature additions

- Compatibility matrix maintenance screen.
- Sequence-simulation planner dashboard.
- Flush cost estimator.
- AI-recommended versus planner-approved schedule compare view.
- Schedule adherence and realized flush-savings analytics.

## User experience design additions

### Role-based interface model

The expanded feature document should specify that the UI is not only a desktop ERP but also a tablet-first execution layer for lab and shop-floor users. This aligns with the roadmap requirement for technician-facing data capture and the current V2D direction toward capture-oriented workflows.[cite:1]

Recommended personas and primary surfaces:

| Persona | Primary interface | Key functions |
|---|---|---|
| Production operator | Tablet batch execution UI | Batch tickets, charging confirmation, in-process logs, deviations |
| Lab technician | Tablet / workstation lab UI | Sample registration, viscosity/pH entry, spec checks, release support |
| QA manager | Web quality console | Batch release, non-conformance, COA, retest, audit review |
| Planner | Web planning cockpit | Batch sequencing, tank allocation, flush minimization, shortage views |
| Regulatory specialist | Web compliance workspace | SDS/TDS review, extracted hazard checks, label impact assessment |
| Technical sales / CTS | Web CRM-technical view | Sample requests, trial status, complaints, lot-linked customer issues |
| Finance / costing | Web back-office view | Lot valuation, conversion variances, production costing, margin analysis |

### Key screens to add to the document

- Tank dip entry and conversion validation screen.
- Batch ticket calculator and execution screen.
- Lab lot test entry with spec pass/fail visualization.
- COA PDF generation and release preview.
- SDS extraction review console.
- Compatibility-based scheduling board.
- Complaint genealogy navigator.
- AI recommendation inbox with acknowledgement controls.

## Delivery roadmap update

### Revised phase model

The phase model proposed by the user should be incorporated into the updated feature document because it creates a practical delivery order from transactional foundation to AI optimization. It also fits the earlier gap-analysis recommendation that AI should be layered on after core specialty-chemical controls are stable.[cite:1][cite:3][cite:17]

| Phase | Timeline | Scope |
|---|---|---|
| Phase 1 | Months 1-3 | Core chemical database, product master extension, formula setup, unit conversion engine, base security and tenancy |
| Phase 2 | Months 4-6 | Inventory lots, QC lab capture, tablet UI for technicians, quality-state management, retained sample baseline |
| Phase 3 | Months 7-9 | Batch execution, batch ticket calculators, genealogy, COA generation, production control |
| Phase 4 | Months 10-12 | AI ingestion pipeline, vector database, SDS extraction, predictive yield analytics, optimization recommendations |

### Delivery principle

The implementation sequence should prioritize traceable transactions first, then digitized process execution, and only then AI optimization. In practical terms, the AI layer will only create value if the ERP has already captured high-quality batch, lab, and inventory data from the earlier phases.[cite:1][cite:17]

## Final design implications for V2D-ERP

Adding the architecture provided by the user materially strengthens the Goulston-focused feature document because it shifts the proposal from a gap-remediation narrative to a future-state platform narrative. Instead of saying only that V2D must adapt to specialty chemicals, the updated design now shows how V2D can evolve into an AI-embedded process manufacturing ERP built on Python, PostgreSQL, vector search, tablet execution, and optimization services.[cite:1][cite:10][cite:17]

This makes the solution more compelling for specialty chemical manufacturers that expect not just ERP recordkeeping, but integrated formulation governance, batch execution, regulatory intelligence, and operational optimization. For a company like Goulston, that combined message is stronger than a plain module list because it aligns ERP modernization with the realities of chemical process control, product performance, and technical service differentiation.[cite:3][cite:6][cite:8][cite:17]
