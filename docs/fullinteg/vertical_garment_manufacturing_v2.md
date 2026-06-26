# Vertical Integration Case Study: Organic Cotton Polo Shirt
## Comprehensive Manufacturing, Merchandising & Quality Control Documentation

This document provides an end-to-end operational flow for a vertically integrated garment manufacturer (Spinning → Knitting → Dyeing → Cutting → Sewing → Finishing). It is designed for ERP implementation and software test case generation.

---

### 1. Style & Merchandising Details
* **Style Name:** Classic Pique Polo - SS24
* **Style Number:** POLO-ORG-789
* **Season:** Spring/Summer 2024
* **Customer:** Global Retailer X
* **Lead Time:** 90 Days (Spinning to Despatch)
* **Order Quantity:** 50,000 Pcs
* **Fabric Type:** 100% Organic Cotton Pique, 220 GSM

---

### 2. Bill of Materials (BoM)
| Item Category | Item Description | Consumption /Garment | UoM |
| :--- | :--- | :--- | :--- |
| **Yarn** | 30s Combed Organic Cotton | 0.35 | kg |
| **Fabric** | 220 GSM Pique (Body) | 1.15 | meters |
| **Fabric** | 1x1 Rib (Collar & Cuffs) | 0.12 | meters |
| **Thread** | 40/2 Spun Polyester | 120 | meters |
| **Buttons** | 18L Resin Buttons (4-hole) | 3 | pcs |
| **Interlining** | Non-woven Fusible (Placket) | 0.05 | meters |
| **Labels** | Main Label, Care Label, Size Tab | 1 | set |
| **Packaging** | Recycled Polybag, Hanger, Tag | 1 | set |

---

### 3. Manufacturing Process Flow

#### Phase I: Spinning (Yarn Production)
* **Process:** Blowroom → Carding → Combing → Drawing → Simplex → Ring Spinning → Auto-coning.
* **Key Machines:** Rieter Blowroom, Rieter C70 Carding, Murata Autoconer.
* **Output:** 30s Ne Combed Yarn.

#### Phase II: Fabric Production (Knitting & Dyeing)
* **Knitting:** Circular Knitting (Terrot S296, 30 inch, 24 Gauge).
* **Dyeing:** Reactive Exhaust Dyeing in Soft Flow machines.
* **Finishing:** Hydro-extraction → Stentering (Compacting).

#### Phase III: Garment Manufacturing
* **Cutting:** CAD Pattern Grading → Automatic Spreading → CNC Cutting (Lectra/Gerber).
* **Sewing Line:** 25 Operators per line.
* **Key Machines:** 4-thread Overlock, Single Needle Lockstitch (SNLS), Flatlock, Button Hole/Stitch.

---

### 4. Quality Control (QC) & Defect Matrix

#### A. Defect Classification (AQL Standards)
| Category | Definition | Examples |
| :--- | :--- | :--- |
| **Critical** | Harmful or illegal. **Zero Tolerance.** | Broken needles, mold, missing origin labels, sharp points. |
| **Major** | Affects appearance/performance. | Holes, significant shading, wrong measurements, open seams. |
| **Minor** | Small deviations; general look ok. | Loose threads (>1cm), tilted label, wavy topstitching. |

#### B. Points of Measurement (POM) & Tolerance
| POM Code | Description | Method | Tolerance (+/-) |
| :--- | :--- | :--- | :--- |
| **POM-01** | Total Body Length | HPS to bottom hem | 1.0 cm |
| **POM-02** | Chest Width | 2.5cm below armhole | 0.5 cm |
| **POM-03** | Sleeve Length | Shoulder seam to cuff edge | 0.5 cm |
| **POM-04** | Shoulder Width | Seam to seam across back | 0.7 cm |
| **POM-05** | Neck Opening | Edge to edge at collar base | 0.3 cm |
| **POM-06** | Placket Length | Neck seam to box stitch | 0.5 cm |

#### C. Continuous QC Checkpoints
1. **Yarn QC:** Testing IPI (Imperfections) and RKM (Strength).
2. **Fabric QC:** 4-Point System (Pass < 40 pts / 100 sq. yards).
3. **In-Line (Traffic Light):** Hourly 5-piece random checks on sewing lines.
4. **End-of-Line:** 100% garment inspection.

---

### 5. Final Despatch & Logistics
* **Folding/Pressing:** Vacuum steam tables.
* **Packing:** Ratio packing (S:1, M:2, L:2, XL:1) in 7-ply cartons.
* **Despatch:** Barcode scanning (EAN-13) → Container stuffing → GOH/Flat Pack.

---

### 6. ERP Integration Metrics
* **DHU Calculation:** (Total Defects / Total Units Inspected) * 100.
* **Work Order Linking:** Traceability from Yarn Lot # to Carton ID.
* **Status Flags:** Quarantine (Critical), Rework (Major), Pass (Minor/No Defect).
