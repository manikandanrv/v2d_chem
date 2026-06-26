# Vertical Integration Case Study: Organic Cotton Polo Shirt
## From Spinning to Garment Despatch

This document outlines the end-to-end manufacturing flow for a vertically integrated garment manufacturer (Spinning → Knitting → Dyeing → Cutting → Sewing → Finishing).

---

### 1. Style & Merchandising Details
* **Style Name:** Classic Pique Polo - SS24
* **Style Number:** POLO-ORG-789
* **Season:** Spring/Summer 2024
* **Customer:** Global Retailer X
* **Lead Time:** 90 Days (Spinning to Despatch)
* **Order Quantity:** 50,000 Pcs
* **Fabric Type:** 100% Organic Cotton Pique, 220 GSM

### 2. Bill of Materials (BoM)
| Item Category | Item Description | Consumption /Garment | UoM |
| :--- | :--- | :--- | :--- |
| **Yarn** | 30s Combed Organic Cotton | 0.35 | kg |
| **Fabric** | 220 GSM Pique (Body) | 1.15 | meters |
| **Fabric** | 1x1 Rib (Collar & Cuffs) | 0.12 | meters |
| **Thread** | 40/2 Spun Polyester (Matching Color) | 120 | meters |
| **Buttons** | 18L Resin Buttons (4-hole) | 3 | pcs |
| **Interlining** | Non-woven Fusible (Placket) | 0.05 | meters |
| **Labels** | Main Label, Care Label, Size Tab | 1 | set |
| **Packaging** | Recycled Polybag, Hanger, Price Tag | 1 | set |

### 3. Manufacturing Process Flow

#### Phase I: Spinning (Yarn Production)
* **Process:** Blowroom → Carding → Combing → Drawing → Simplex → Ring Spinning → Auto-coning.
* **Input:** Raw Organic Cotton Bales.
* **Output:** 30s Ne Combed Yarn.
* **Key Machines:** Rieter Blowroom line, Rieter C70 Carding, Murata Autoconer.

#### Phase II: Fabric Production (Knitting & Dyeing)
* **Knitting:** Circular Knitting (Pique structure).
    * *Machine:* Terrot S296 (30 inch, 24 Gauge).
* **Dyeing:** Reactive Exhaust Dyeing in Soft Flow machines.
    * *Process:* Pre-treatment → Dyeing → Soap wash → Softening → Hydro-extraction → Stentering (Compacting/Finishing).

#### Phase III: Garment Manufacturing (Cutting & Sewing)
* **Cutting:**
    * CAD Pattern Grading → Automatic Spreading → CNC Cutting (Lectra/Gerber).
* **Sewing (Production Line Setup):**
    * **Line Layout:** 25 Operators per line.
    * **Key Machines:**
        1.  *Overlock (4-thread):* Side seams, shoulder joining.
        2.  *Single Needle Lockstitch (SNLS):* Placket attachment, pocket (if any).
        3.  *Flatlock:* Hemming sleeves and bottom.
        4.  *Button Hole/Button Stitch:* Automatic specialized machines.

### 4. Quality Control (QC) Checkpoints
1.  **Yarn QC:** RKM (strength), Uster CV%, IPI (imperfections).
2.  **Fabric QC:** 4-Point System inspection, Shrinkage test, Color Fastness (to wash/rubbing).
3.  **In-Line Sewing QC:** Traffic light system (hourly checks on dimensions and seam strength).
4.  **End-of-Line QC:** 100% garment inspection for "critical, major, minor" defects.
5.  **Pre-Final Inspection:** AQL 1.5 or 2.5 based on buyer protocol.

### 5. Final Despatch & Logistics
* **Folding:** Steam pressing (Vacuum tables) → Standard folding with tissue paper.
* **Packing:** Ratio packing (S:1, M:2, L:2, XL:1) in 7-ply corrugated cartons.
* **Scanning:** EAN-13 Barcode scanning for ERP inventory deduction.
* **Loading:** Container stuffing (FCL) → GOH (Garment on Hanger) or Flat Pack.
* **Documentation:** Commercial Invoice, Packing List, Certificate of Origin (GOTS for Organic), Bill of Lading.

---

### ERP Integration Data Nodes
* **Work Order (WO):** Links Yarn Lot to Fabric Batch to Garment Bundle.
* **Costing:** Weighted average of internal spinning costs vs market yarn prices.
* **Tracking:** RFID/Barcode tracking from fabric rolls to finished cartons.
