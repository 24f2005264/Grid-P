"""
Synthetic Project Alpha dataset — 480V Switchgear Package.

ALL vendors, documents, and data are FICTIONAL and labeled as such.
Used for demonstration and testing only. No real vendor or project data.

Planted test cases (per blueprint):
  - Bid A: lowest stated price, excludes commissioning AND freight
  - Bid B: more complete scope, longer lead time
  - Bid C: conditional lead time (after approved submittal), quote validity missing
  - Submittal A: missing one specified rating, one clear deviation
  - PO Log: missing submittal approval date (triggers unknown risk)
  - Schedule: required-on-site date provided
  - Ambiguous model number: bid says "NES-480-A1", submittal says "NES480A1-X"
"""

SYNTHETIC_SOURCES = [
    # =========================================================================
    # SPECIFICATION — Section 16340 480V Metal-Clad Switchgear
    # =========================================================================
    {
        "source_id": "spec_01",
        "filename": "Project_Alpha_Spec_Section_16340.txt",
        "source_type": "specification",
        "content": """PROJECT ALPHA — SYNTHETIC DEMO DOCUMENT
Section 16340: 480V Metal-Clad Switchgear
[SYNTHETIC DATA — FOR DEMONSTRATION ONLY]

1. SCOPE
Furnish and deliver one (1) 480V Metal-Clad Switchgear lineup as specified herein.

2. APPLICABLE STANDARDS
- IEEE C37.20.1 Metal-Clad Switchgear standard shall apply.
- UL 1558 listed and labeled.
- NEMA SG-5 compliant.

3. ELECTRICAL REQUIREMENTS
The switchgear shall meet the following minimum ratings:
- Main bus: 4000A continuous current rating.
- Short circuit interrupting rating: 65kA symmetrical at 480V.
- Voltage rating: 480V / 3-phase / 60Hz.
- Bus bracing: 65kA symmetrical minimum.
- Operating voltage: 480V AC nominal.

4. PHYSICAL REQUIREMENTS
- Enclosure type: Indoor, free-standing, metal-clad.
- Degree of protection: NEMA 1 minimum.
- Operating temperature: 0°C to 40°C ambient.
- Finish: ANSI 61 gray powder coat.

5. BREAKER REQUIREMENTS
- Main breaker: Draw-out type, electrically operated.
- Feeder breakers: 100% rated, draw-out type.
- Arc flash mitigation: Remote racking capability required.

6. TESTING
- Factory acceptance testing (FAT) required at manufacturer's facility.
- Witness testing available at owner's request.
- Test report required prior to shipment.

7. DOCUMENTATION
- As-built drawings within 60 days of shipment.
- Operation and maintenance (O&M) manual required.
- Bill of materials (BOM) required.

8. WARRANTY
- Minimum 18 months from date of shipment or 12 months from commissioning, whichever is longer.

9. DELIVERY
- Vendor to state lead time in weeks from receipt of purchase order (PO) or approved submittal.
- Required on-site date: 2027-03-15.
""",
    },

    # =========================================================================
    # BID A — Northstar Electrical Systems (lowest price, missing scope)
    # =========================================================================
    {
        "source_id": "bid_a",
        "filename": "Bid_A_Northstar_Electrical_Systems.txt",
        "source_type": "bid",
        "content": """VENDOR QUOTATION — SYNTHETIC DEMO DOCUMENT
[SYNTHETIC DATA — FOR DEMONSTRATION ONLY]

Vendor: Northstar Electrical Systems (FICTIONAL)
Date: 2026-11-10
Reference: NES-Q2026-480-001
Project: Project Alpha — 480V Switchgear Package

EQUIPMENT DESCRIPTION
480V Metal-Clad Switchgear, one (1) lineup
Model: NES-480-A1
Rating: 4000A / 65kA / 480V / 3Ph / 60Hz
Standards: IEEE C37.20.1, UL 1558, NEMA SG-5

PRICING
Base Price: $312,000 USD
Taxes: Not included (purchaser's responsibility)
Freight: By others — not included in this offer

DELIVERY
Lead time: 28 weeks from receipt of purchase order (PO)
Shipment terms: EXW Manufacturer's facility, Houston TX

PAYMENT TERMS
Net 30 days from invoice date
30% with PO, 60% at shipment, 10% at startup

WARRANTY
18 months from date of shipment

QUOTE VALIDITY
Valid for 60 days from date of this quotation (expires 2027-01-09)

EXCEPTIONS AND EXCLUSIONS
- Commissioning by others — not included in this offer
- Freight and delivery to site by others
- Sales tax not included
- Permit fees not included
- Startup services not included

ALTERNATES
- Alternate 1: Add startup support — ADD $14,500
- Alternate 2: Add freight to job site — ADD $8,200

QUALIFICATIONS
Pricing based on project specification Section 16340 Rev 2.
Unit pricing only; installation scope excluded.
""",
    },

    # =========================================================================
    # BID B — Apex Power Equipment (more complete scope, longer lead time)
    # =========================================================================
    {
        "source_id": "bid_b",
        "filename": "Bid_B_Apex_Power_Equipment.txt",
        "source_type": "bid",
        "content": """VENDOR QUOTATION — SYNTHETIC DEMO DOCUMENT
[SYNTHETIC DATA — FOR DEMONSTRATION ONLY]

Vendor: Apex Power Equipment (FICTIONAL)
Date: 2026-11-12
Reference: APE-2026-PA-SWG-02
Project: Project Alpha — 480V Metal-Clad Switchgear

EQUIPMENT DESCRIPTION
480V Metal-Clad Switchgear lineup, one (1) complete assembly
Model: APX-MCS-4000
Rating: 4000A continuous / 65kA symmetrical interrupting / 480V / 3-phase / 60 Hz
Standards compliance: IEEE C37.20.1, UL 1558 Listed, NEMA SG-5

TOTAL LUMP SUM PRICE
Base Equipment: $348,500 USD
Freight to job site (Project Alpha, Chicago IL): Included
Factory Acceptance Testing (FAT): Included
Commissioning and startup support (3 days on-site): Included
Spare parts kit (per specification): $4,200 USD additional
TOTAL (excluding spare parts): $348,500 USD

TAXES
Sales tax not included; subject to applicable state and local tax.

DELIVERY
Lead time: 36 weeks from receipt of approved submittal
Shipping: FOB job site, Chicago IL (freight included)

PAYMENT TERMS
Net 45 days. Milestone billing:
  25% with purchase order
  50% at release for fabrication
  20% at shipment
  5% at commissioning sign-off

WARRANTY
24 months from date of commissioning OR 30 months from shipment, whichever is earlier.

QUOTE VALIDITY
This quotation is valid for 90 days from issue date (expires 2027-02-10).

QUALIFICATIONS AND ASSUMPTIONS
Pricing is based on Project Alpha Specification Section 16340 Rev 2.
Commissioning is based on 3 days with two-person crew. Additional days billed at $2,800/day.
Witness testing available; travel expenses billed at cost.
""",
    },

    # =========================================================================
    # BID C — Cedar Gridworks (conditional lead time, missing quote validity)
    # =========================================================================
    {
        "source_id": "bid_c",
        "filename": "Bid_C_Cedar_Gridworks.txt",
        "source_type": "bid",
        "content": """VENDOR QUOTATION — SYNTHETIC DEMO DOCUMENT
[SYNTHETIC DATA — FOR DEMONSTRATION ONLY]

Vendor: Cedar Gridworks (FICTIONAL)
Date: 2026-11-15
Reference: CGW-Q2026-1142
Project: Project Alpha

EQUIPMENT
480V Metal-Clad Switchgear, 4000A / 65kA / 480V
Model: CGW-MCS-4K65

LUMP SUM PRICE: $329,000 USD
Commissioning: Included (2 days)
Freight: Included (delivery to job site)
Sales tax: Not included

LEAD TIME
32 weeks after approved submittal

NOTE: Lead time clock starts upon receipt of stamped approved shop drawings from Engineer.
No production slot is reserved until submittal approval is received.

PAYMENT TERMS
35% with PO, 55% at factory release, 10% 30 days after delivery.

WARRANTY
18 months from shipment.

ASSUMPTIONS
Pricing based on Project Alpha Spec Rev 2.
Any RFI responses that modify scope will be subject to price adjustment.
No bid bond or performance bond included; available upon request.

EXCEPTIONS
Installation and site work are excluded.
Permits and inspections by owner.
""",
    },

    # =========================================================================
    # SUBMITTAL A — Northstar Electrical Systems submittal
    # =========================================================================
    {
        "source_id": "submittal_a",
        "filename": "Submittal_A_Northstar_Electrical_Systems.txt",
        "source_type": "submittal",
        "content": """PRODUCT SUBMITTAL — SYNTHETIC DEMO DOCUMENT
[SYNTHETIC DATA — FOR DEMONSTRATION ONLY]

Submitting Vendor: Northstar Electrical Systems (FICTIONAL)
Project: Project Alpha
Package: 480V Metal-Clad Switchgear

PRODUCT IDENTIFICATION
Manufacturer: Northstar Electrical Systems (FICTIONAL)
Model No: NES480A1-X
Description: 480V Metal-Clad Switchgear, Indoor, Free-Standing

NOTE: Model number NES480A1-X supersedes NES-480-A1 referenced in quotation.
Both designations refer to the same product family. Contact vendor for clarification.

ELECTRICAL DATA
Operating Voltage: 480V AC, 3-phase, 60 Hz
Main Bus Rating: 4000A continuous
Bus Bracing: 65kA symmetrical (per IEEE C37.20.1)
Interrupting Rating: [NOT SHOWN — see factory test report]
  ** Interrupting capacity documentation not included in this submittal.
  ** Factory test report will be provided 4 weeks prior to shipment.

STANDARDS COMPLIANCE
IEEE C37.20.1: Compliant
UL 1558: Listed (UL file number to be provided)
NEMA SG-5: Compliant
Operating temperature: 0°C to 40°C

PHYSICAL DATA
Configuration: Indoor, free-standing, metal-clad
Finish: ANSI 61 gray powder coat
Enclosure: NEMA 1

BREAKERS
Type: Draw-out, electrically operated
Arc flash mitigation: Remote racking — available as factory option (not standard)
  ** DEVIATION: Remote racking is optional, not standard. Additional cost applies.
  ** Confirm inclusion with purchase order.

WARRANTY
18 months from date of shipment (matches specification requirement).

DOCUMENTATION
O&M manual: Provided at shipment
As-built drawings: 60 days after shipment
BOM: Provided at submittal

TESTING
Factory Acceptance Testing (FAT): Standard. Test report provided 4 weeks prior to shipment.
Witness testing: Available upon 2-week notice.
""",
    },

    # =========================================================================
    # PO LOG — Procurement Log (missing submittal approval date)
    # =========================================================================
    {
        "source_id": "po_log",
        "filename": "Project_Alpha_PO_Log.txt",
        "source_type": "po_log",
        "content": """PROCUREMENT LOG — PROJECT ALPHA — SYNTHETIC DEMO DOCUMENT
[SYNTHETIC DATA — FOR DEMONSTRATION ONLY]

Package: 480V Metal-Clad Switchgear
Package ID: PA-SWG-001

PROCUREMENT MILESTONES

| Milestone                      | Planned Date   | Actual Date    | Status   |
|-------------------------------|----------------|----------------|----------|
| RFQ issued to vendors          | 2026-10-15     | 2026-10-16     | COMPLETE |
| Bids received                  | 2026-11-15     | 2026-11-15     | COMPLETE |
| Bid leveling complete          | 2026-11-30     | —              | PENDING  |
| PO award / issue               | 2026-12-10     | —              | PENDING  |
| Submittal issued by vendor     | 2027-01-10     | —              | PENDING  |
| Submittal approval by Engineer | —              | —              | NOT SCHEDULED |
| ** NOTE: Submittal approval date has not been scheduled. **
| ** This is a critical dependency for vendors with conditional lead times. **
| Production release             | TBD            | —              | PENDING  |
| Delivery to site               | 2027-03-01     | —              | PENDING  |
| Required on-site date          | 2027-03-15     | —              | REQUIRED |

VENDOR STATUS
- Northstar Electrical Systems: Bid received. Submittal not yet requested.
- Apex Power Equipment: Bid received. Submittal not yet requested.
- Cedar Gridworks: Bid received. Submittal not yet requested.

OPEN ITEMS
1. Submittal approval date not set — blocks Cedar Gridworks lead time calculation.
2. Freight cost confirmation needed from Northstar Electrical Systems.
3. Award decision pending bid leveling review.

PO NUMBER: Not yet issued
Buyer: Project Alpha Procurement (FICTIONAL)
""",
    },

    # =========================================================================
    # SCHEDULE — Project Schedule Excerpt
    # =========================================================================
    {
        "source_id": "schedule_01",
        "filename": "Project_Alpha_Schedule_Excerpt.txt",
        "source_type": "schedule",
        "content": """PROJECT SCHEDULE — PROJECT ALPHA — SYNTHETIC DEMO DOCUMENT
[SYNTHETIC DATA — FOR DEMONSTRATION ONLY]

Project: Project Alpha — Data Center Build
Package Focus: 480V Switchgear (PA-SWG-001)

KEY DATES

Required on-site date: 2027-03-15
  (Critical path — switchgear energization required for commissioning sequence)

Schedule float for switchgear delivery: 7 days
  (Minimal float — any delay directly impacts electrical commissioning start)

RELEVANT MILESTONES

| ID   | Activity                              | Planned Start  | Planned Finish |
|------|---------------------------------------|----------------|----------------|
| M-01 | Electrical room structural complete   | 2027-01-15     | 2027-02-01     |
| M-02 | Switchgear pad ready                  | 2027-02-15     | 2027-02-28     |
| M-03 | Switchgear delivery                   | 2027-03-01     | 2027-03-15     |
| M-04 | Switchgear installation complete      | 2027-03-15     | 2027-03-31     |
| M-05 | Switchgear energization               | 2027-04-01     | 2027-04-07     |
| M-06 | Critical power commissioning start    | 2027-04-07     | 2027-05-15     |

SCHEDULE NOTES
- Float for M-03 Switchgear delivery is 7 days only.
- Delay in switchgear delivery will delay M-04 through M-06 on a 1:1 basis.
- Project completion date: 2027-06-01. Any delay to M-05 jeopardizes this date.

DEPENDENCIES
- Switchgear delivery (M-03) depends on:
  (a) PO award by 2026-12-10
  (b) Submittal approval (date TBD — see PO log)
  (c) Vendor lead time commencing from trigger event
""",
    },
]

# Source manifest for reference
SOURCE_MANIFEST = {
    "project": "Project Alpha — 480V Switchgear Package",
    "provenance": "SYNTHETIC — All vendors, prices, and dates are fictional. For demonstration only.",
    "sources": [
        {"source_id": s["source_id"], "filename": s["filename"], "type": s["source_type"]}
        for s in SYNTHETIC_SOURCES
    ],
    "planted_findings": [
        "Bid A: lowest stated price but excludes commissioning and freight",
        "Bid B: most complete scope but longest lead time (36 weeks, conditional)",
        "Bid C: lead time conditional on approved submittal — approval date not scheduled",
        "Submittal A: interrupting rating NOT documented (spec requires 65kA)",
        "Submittal A: remote racking is an option, not standard — DEVIATION",
        "Submittal A: model number NES480A1-X differs from bid NES-480-A1 — flag for review",
        "PO Log: submittal approval date not scheduled — blocks Cedar Gridworks lead time",
        "Schedule: only 7-day float on switchgear delivery — tight schedule",
    ],
}
