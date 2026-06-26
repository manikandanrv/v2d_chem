# Gouldston-Rewiring: V2D-ERP Gap Analysis and Rewiring Plan

## Overview

This document evaluates the changes needed to adapt V2D-ERP for Goulston Technologies, a specialty chemical manufacturer focused on fiber lubricants, nonwoven finishes, surface modification technologies, polymer additives, and specialty surfactants.[cite:10][cite:12][cite:17] The analysis compares Goulston's operating model with the current capabilities visible in V2D-ERP and defines the major gaps, rewiring needs, module additions, screen requirements, workflow changes, and a phased implementation plan.[cite:3][cite:6][cite:8][cite:17]

Goulston is not a conventional textile mill; it operates as a specialty chemical company with strong application engineering, laboratory development, controlled batch manufacturing, and technical-commercial support requirements.[cite:3][cite:6][cite:9][cite:17] V2D-ERP already provides strong foundations in production, lot-based inventory, traceability, quality, finance, sales, and analytics, but it appears designed primarily around textile and manufacturing flows rather than formulation-centric specialty chemical operations.[cite:1]

## Business fit

### Goulston operating model

Goulston's public site presents the company as a world leader in surface modification technologies for fiber lubrication, polymer additives, chemical admixtures, and specialty surfactants.[cite:10] Its product footprint spans fiber and nonwovens, industrial fibers, filament spin finishes, plastics and films, carpet-related finishes, and other specialty chemical lines.[cite:3][cite:5][cite:6][cite:8][cite:12]

The company also emphasizes innovation, specialty chemical manufacturing expansion, and topical treatment development for nonwovens, which indicates a business model built around custom chemistry, process performance, and application outcomes rather than generic make-to-stock manufacturing alone.[cite:4][cite:9][cite:13] This implies that any ERP offered to Goulston must support formulation lifecycle control, technical service, batch genealogy, compliance documentation, and lab-to-production transfer.[cite:3][cite:8][cite:9]

### V2D-ERP current baseline

V2D-ERP is organized as modular suites covering production planning and quality, materials management and inventory, accounting, HRM, sales and merchandising, analytics and AI, and AI defect management.[cite:1] The current repository description and user manual show existing coverage for BOMs, recipes, routings, production orders, material issues, production outputs, inventory lots, traceability, QC plans, inspections, subcontracting, shipments, finance, and analytics.[cite:1]

This is a strong starting point because the platform already contains key manufacturing primitives such as lots, traceability links, inspection lots, non-conformance records, and modular workflows across procurement, production, quality, and dispatch.[cite:1] However, the documentation does not indicate first-class support for formulation governance, laboratory workflows, SDS/TDS control, customer-specific chemical specifications, retained samples, or QA release by batch, all of which are central for a specialty chemical company.[cite:1][cite:3][cite:17]

## Gap summary

| Domain | Current V2D baseline | Goulston need | Gap level |
|---|---|---|---|
| Product definition | Products, variants, BOMs, recipes, routings.[cite:1] | Formula master, revision control, active-content logic, customer-specific formulas, packaging variants.[cite:3][cite:8][cite:12] | High |
| Manufacturing | Production orders, material issue, outputs, subcontracting.[cite:1] | Controlled batch manufacturing, vessel/tank assignment, process parameters, rework, retained samples.[cite:4][cite:17] | High |
| Quality | QC plans, inspections, non-conformance, CAPA, certificates.[cite:1] | QA release, COA generation, customer-specific specs, stability and retest control.[cite:8][cite:9] | High |
| Inventory | Lots, balances, locations, traceability.[cite:1] | Chemical lots, drums/IBCs/tanks, FEFO, expiry, retest, quarantine, hazardous zoning.[cite:12] | High |
| Regulatory | Limited certificate-oriented baseline visible.[cite:1] | SDS, TDS, labels, declarations, regulatory flags, shipment document packs.[cite:3][cite:9] | High |
| Sales and customer service | Orders, pricing, shipments, credit exposure.[cite:1] | Sample requests, technical trials, complaint trace-back, application-specific commercial handling.[cite:6][cite:9] | Medium-High |
| R&D and lab | No clear first-class module in the visible baseline.[cite:1] | Experiments, test methods, sample registry, scale-up, formula transfer, trial reports.[cite:3][cite:17] | Very High |
| Analytics | KPI and drill-down support exists.[cite:1] | Batch yield, complaint trends, spec deviation, formula performance by customer/application.[cite:4][cite:9] | Medium |

## Rewiring architecture

### Core rewiring principle

The right strategy is not to replace the current V2D-ERP foundation but to rewire it into a specialty-chemicals edition that keeps the existing modular stack and adds a new domain layer for formulation, lab, compliance, and QA release.[cite:1][cite:17] The current production, lot traceability, procurement, finance, and sales engines are reusable, but several business objects need to be redefined and elevated to first-class entities.[cite:1][cite:3]

The main entity rewiring should be as follows:

- Product Variant -> Chemical Product / Commercial SKU.[cite:1][cite:12]
- Recipe / BOM -> Formula Revision with approval and confidentiality controls.[cite:1][cite:3]
- Production Order -> Batch Order / Batch Ticket.[cite:1][cite:4]
- Inspection Lot -> QA / QC Test Lot with release decision.[cite:1][cite:8]
- Shipment Certificate -> COA / SDS / TDS packet bundle.[cite:1][cite:3]
- Partner interaction -> Customer Trial / Technical Service Case / Complaint Case.[cite:1][cite:9]

### Proposed new modules

| Module code | Module name | Purpose |
|---|---|---|
| FML | Formulation Lifecycle Management | Formula master, revisions, approvals, substitution rules, scale-up packs, confidential compositions.[cite:3][cite:12][cite:17] |
| LAB | Laboratory and Application Development | Experiments, test methods, sample preparation, trial tracking, customer application support.[cite:3][cite:17] |
| QAR | Quality Assurance Release | Specification master, COA generation, retained samples, release/block logic, retest management.[cite:8][cite:9] |
| REG | Regulatory and Document Compliance | SDS, TDS, labels, declarations, compliance attributes, controlled document issuance.[cite:3][cite:9] |
| CTS | Customer Technical Service | Sample requests, trial follow-up, claims, issue-resolution workflows, application feedback loops.[cite:6][cite:9] |

These modules should plug into the existing V2D suites rather than become isolated products.[cite:1] FML and LAB would extend production and product master logic, QAR would extend quality and inventory release controls, REG would extend product master and shipping documentation, and CTS would bridge sales, quality, and analytics.[cite:1][cite:3][cite:8]

## Module-wise requirements

### 1. Formulation Lifecycle Management

This module should manage controlled formulas as intellectual property and as executable manufacturing instructions.[cite:3][cite:17] Unlike a normal BOM, a chemical formula needs confidentiality tiers, revision history, effective dating, approved substitutions, target actives, solids, viscosity ranges, and processing envelopes.[cite:3][cite:12]

#### Functional requirements

- Formula master with formula code, description, market segment, product family, and status.
- Revision control with draft, under review, approved, obsolete states.
- Raw material composition lines with percentage, tolerance, sequence, addition phase, and substitution matrix.
- Formula parameters: pH target, solids, viscosity, temperature band, mixing time, hold time, density, and yield target.
- Scale-up rules from lab batch to pilot batch to commercial batch.
- Formula costing by raw material, packaging, utility, and process overhead.
- Customer-specific or regional formula variants under controlled inheritance.
- Approval workflow by R&D, QA, manufacturing, and regulatory.

#### Required screens

- Formula master list.
- Formula revision detail.
- Formula comparison screen.
- Formula approval workflow screen.
- Formula scale-up sheet.
- Formula cost breakdown.
- Formula change impact analysis.

### 2. Batch manufacturing and process execution

The current production framework should be extended into chemical batch manufacturing with explicit batch genealogy and parameter capture.[cite:1][cite:4] Goulston's operations will likely require tank, mixer, and vessel-oriented execution rather than only operation routing through textile-style work centers.[cite:4][cite:17]

#### Functional requirements

- Batch order creation from sales demand, forecast, or replenishment.
- Equipment assignment by reactor, blender, tank, line, or filling station.
- Batch ticket with controlled process steps and digital sign-off.
- In-process parameter capture for temperature, pH, viscosity, conductivity, density, and mix duration.
- Material charging by raw material lot and quantity tolerance.
- Intermediate holds, deviations, and rework loops.
- Fill-and-pack stage for drums, pails, totes, IBCs, or bulk transfer.
- Finished batch genealogy from raw lot to package lot.
- Retained sample generation automatically on batch close.

#### Required screens

- Batch planning board.
- Batch ticket execution screen.
- Raw material charging screen.
- In-process test capture screen.
- Deviation and rework screen.
- Filling and packaging confirmation screen.
- Batch genealogy view.

### 3. Quality assurance release

The visible V2D quality base is useful, but a specialty chemical business requires a much stronger release workflow that blocks commercial movement until a batch is approved.[cite:1][cite:8] QA release must sit between production completion and shipment eligibility.[cite:8][cite:9]

#### Functional requirements

- Specification master by product, revision, and optionally customer.
- Test methods and parameter templates.
- Sample registration for raw material, in-process, finished batch, and retained sample.
- Test result capture with limits, pass/fail, and trend history.
- COA generation by shipped lot or batch.
- Batch release states: quarantine, under test, approved, blocked, expired, retest due.
- Non-conformance and CAPA linkage.
- Stability, retest, and shelf-life review workflow.

#### Required screens

- Specification master screen.
- Lab result entry screen.
- QA release decision screen.
- COA generation and preview screen.
- Retained sample register.
- Stability and retest dashboard.
- Non-conformance review screen.

### 4. Inventory and warehouse controls for chemicals

V2D already supports lots and locations, but Goulston requires containerized chemical inventory logic and stronger expiry/retest handling.[cite:1][cite:12] This is especially important when the same finished chemistry may exist in tanks, bulk storage, and multiple package configurations.[cite:12]

#### Functional requirements

- Inventory by raw material lot, intermediate batch, finished batch, and package lot.
- Container hierarchy: tank -> bulk batch -> fill lot -> shipping unit.
- Packaging UOM conversion for kg, lb, drum, pail, tote, IBC, and bulk.
- FEFO allocation using expiry or retest date.
- Quarantine and blocked stock controls.
- Hazard class, storage condition, and warehouse zoning attributes.
- Sample draw-down transactions and retained-sample reservations.
- Bulk-to-pack and pack-to-pack conversion records.

#### Required screens

- Chemical lot master.
- Container inventory view.
- FEFO allocation dashboard.
- Quarantine and release board.
- Packaging conversion screen.
- Inventory aging and retest due report.

### 5. Regulatory and document compliance

For specialty chemicals, documentation is part of the product, not an afterthought.[cite:3][cite:9] Goulston's portfolio across nonwovens, fibers, plastics, and specialty applications implies the need for structured technical and compliance documents tied to product revisions and shipment flows.[cite:3][cite:12]

#### Functional requirements

- Controlled document masters for SDS, TDS, labels, declarations, and application notes.
- Versioning and effective-date control for each document type.
- Country, market, and customer applicability rules.
- Compliance attributes on formulas and finished products.
- Shipment document pack generation by order or destination.
- Audit log of issued documents.
- Customer portal or email dispatch hooks for technical documents.

#### Required screens

- Document master dashboard.
- SDS/TDS editor metadata screen.
- Product compliance attribute screen.
- Shipment document bundle screen.
- Document issuance history screen.

### 6. Laboratory and application development

This is one of the most important additions because Goulston's business clearly depends on custom chemistry, problem-solving, and innovation.[cite:3][cite:17] The ERP should therefore include an R&D-to-commercialization layer rather than treating all products as static masters.[cite:3]

#### Functional requirements

- Development project master.
- Trial request intake from sales or technical service.
- Experimental run sheets with formula variations.
- Test method registry and reusable parameter sets.
- Lab sample preparation and custody tracking.
- Comparative evaluation of trial outcomes.
- Pilot scale approval and handoff to commercial formula.
- Knowledge base of solved application issues.

#### Required screens

- Development project board.
- Trial request screen.
- Experiment run screen.
- Sample tracking register.
- Test method library.
- Trial result comparison screen.
- Scale-up approval screen.

### 7. Customer technical service and complaint handling

Goulston likely wins business partly through application support and product performance in the customer's process.[cite:6][cite:8] That means the ERP should support technical-service cases, sample requests, complaints, and claims linked to product, batch, shipment, and application context.[cite:6][cite:9]

#### Functional requirements

- Sample request tied to customer, application, product candidate, and expected test.
- Trial order and evaluation workflow.
- Customer complaint and claim intake.
- Root-cause investigation linked to lot genealogy, specs, shipment, and prior complaints.
- Corrective action, replacement, credit note, or technical guidance closure path.
- Technical visit notes and application observations.
- Complaint analytics by product family, customer, batch, and issue type.

#### Required screens

- Sample request entry.
- Trial tracking board.
- Complaint case register.
- Root-cause investigation workspace.
- Corrective action workflow.
- Complaint analytics dashboard.

## Workflow changes

### Target end-to-end workflow

The Goulston-ready operating workflow should look like this:[cite:3][cite:8][cite:9]

1. Customer request, application problem, or demand signal is logged in sales or technical service.
2. LAB creates or updates an experimental or commercial formula revision.
3. FML routes the formula for approval by R&D, QA, manufacturing, and regulatory.
4. Approved formula drives a batch order.
5. Production executes the batch ticket with raw material lot charging and parameter capture.
6. QA/QC tests the batch and issues release or block decision.
7. REG assembles SDS, TDS, COA, and any declarations required for the destination or customer.
8. Inventory allocates stock by FEFO and shipment eligibility.
9. Sales dispatches the order with document packet.
10. CTS tracks customer trial results, complaints, and performance feedback into the next formulation cycle.

### Key workflow rewiring from current V2D logic

| Current logic | Rewired logic for Goulston |
|---|---|
| BOM / recipe explosion drives production.[cite:1] | Formula revision approval drives batch manufacturing authorization.[cite:3] |
| Production completion can flow toward stock and shipment.[cite:1] | Batch completion must wait for QA release before availability to sales/shipment.[cite:8] |
| Generic inspection lot model.[cite:1] | Structured raw, in-process, final, retained, and stability sample workflow.[cite:8][cite:9] |
| Generic item/variant inventory.[cite:1] | Lot + container + expiry/retest + hazardous storage inventory model.[cite:12] |
| Basic partner-driven sales flow.[cite:1] | Sales + technical service + sample-trial-commercialization lifecycle.[cite:6][cite:9] |

## Data model changes

The following new or upgraded entities are recommended:

- FormulaMaster
- FormulaRevision
- FormulaComponent
- FormulaApproval
- BatchOrder
- BatchStepLog
- InProcessObservation
- PackagingConfiguration
- RetainedSample
- ProductSpecification
- TestMethod
- TestResult
- COADocument
- SDSDocument
- TDSDocument
- ComplianceAttribute
- TrialRequest
- ExperimentRun
- CustomerComplaint
- TechnicalServiceCase
- RetestSchedule

Several existing entities should be extended rather than replaced, especially ProductVariant, InventoryLot, InspectionLot, SalesOrder, Shipment, and ProductionOrder.[cite:1] The safest architectural pattern is inheritance or composition on top of the current multi-tenant core instead of destructive schema replacement.[cite:1]

## Integration and reporting needs

The Goulston edition should expose analytics that matter to specialty chemicals rather than only textile throughput.[cite:1][cite:4] Recommended KPI domains are:

- Batch yield variance by formula family.
- Raw material consumption variance by revision.
- First-pass QA release rate.
- Complaint rate per million pounds or kilograms shipped.
- COA issue turnaround time.
- Retest/expiry exposure.
- Trial-to-commercial conversion rate.
- Margin by customer/application/product family.

The existing analytics and AI layer in V2D can likely support this after the underlying specialty-chemical entities are added.[cite:1] This can become a strong selling point because few mid-market ERPs connect lab, quality, inventory, finance, and customer feedback into one traceable graph.[cite:1][cite:17]

## Phased implementation estimate

### Phase 0: Discovery and blueprint (3-4 weeks)

- Fit-gap workshops with business, QA, lab, production, regulatory, and sales.
- Product hierarchy and formula governance blueprint.
- Batch manufacturing and QA release process mapping.
- Regulatory document scope and compliance matrix.
- Demo storyboard and pilot scope definition.

### Phase 1: Core rewiring MVP (8-12 weeks)

- Formula master and revision control.
- Batch order / batch ticket layer.
- QA release workflow.
- COA generation.
- Containerized lot inventory with quarantine and retest date.
- Initial technical-service case logging.

This phase is the minimum credible version to demonstrate to Goulston because it covers the most visible specialty-chemical requirements.[cite:3][cite:8][cite:17]

### Phase 2: Commercial and compliance expansion (8-10 weeks)

- SDS/TDS/document control.
- Shipment document packs.
- Sample request and trial tracking.
- Customer-specific specifications.
- Complaint root-cause and corrective action flows.
- Specialty analytics dashboards.

### Phase 3: R&D and enterprise optimization (10-14 weeks)

- Experiment and development project management.
- Lab sample tracking.
- Formula comparison and scale-up logic.
- Advanced costing and margin analytics.
- Deviation, rework, and campaign scheduling refinement.
- Optional portal for customer document access.

### Indicative delivery effort

A realistic first production-ready specialty-chemical edition will likely need about 5 to 7 months if delivered by a focused team and if the first release is limited to core formulation, batch manufacturing, QA release, inventory rewiring, and compliance documentation. This estimate follows from the scope of first-class module additions and workflow hardening required beyond the visible textile-manufacturing baseline.[cite:1][cite:3][cite:17]

## Priority recommendations

### Must-have before approaching Goulston

- Formula master and revision approval.
- Batch ticket execution with parameter capture.
- QA release gate and COA generation.
- Chemical lot/container/expiry inventory logic.
- SDS/TDS document control.
- Sample/trial and complaint linkage.

### Should-have for competitive differentiation

- Customer-specific specifications.
- Retained sample and stability management.
- Technical-service workflow.
- Formula cost simulation.
- Complaint and quality trend analytics.
- Pilot-to-commercial scale-up support.

### Nice-to-have after first deployment

- Customer portal for documents and complaint status.
- Advanced regulatory rules by region.
- AI-assisted formulation recommendations.
- Predictive quality deviation alerts.
- Mobile lab capture and barcode-based sample custody.

## Sales positioning for Goulston

The offer should be positioned as a specialty-chemicals extension of an already mature traceability-oriented ERP, not as a generic textile ERP trying to fit chemicals.[cite:1][cite:10] The most effective message is that V2D can provide a connected operating system from formulation revision and application-lab trials through batch manufacturing, QA release, compliance documentation, shipment, and complaint trace-back.[cite:3][cite:8][cite:9]

That positioning aligns with Goulston's public identity as a surface-modification and specialty chemical company with strong innovation and application support focus.[cite:10][cite:17] It also avoids forcing Goulston into textile-heavy language and instead shows that the existing V2D foundation can be rewired into a specialty-chemical manufacturing platform with high traceability and controlled execution.[cite:1][cite:17]
