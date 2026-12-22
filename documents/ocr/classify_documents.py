import re
import pandas as pd
import pymupdf
from pathlib import Path


# ==================================================
# CONFIGURATION
# ==================================================

INVENTORY_FILE = Path("pdf_inventory.csv")
OUTPUT_FILE = Path("document_classification.csv")

MIN_TEXT_LENGTH = 30


# ==================================================
# DOCUMENT CLASSIFICATION RULES
# ==================================================

DOCUMENT_RULES = {

    "Bill of Entry": [
        r"bill\s+of\s+entry\s+for",
        r"indian\s+customs",
        r"\bbe\s+no\b",
        r"assessment\s+value",
        r"customs\s+duty",
        r"icegate",
    ],

    "Commercial Invoice": [
        r"commercial\s+invoice",
        r"invoice\s+number",
        r"invoice\s+no",
        r"invoice\s+date",
        r"total\s+invoice\s+value",
        r"unit\s+price",
        r"incoterms",
    ],

    "Bill of Lading": [
        r"bill\s+of\s+lading",
        r"port\s+of\s+loading",
        r"port\s+of\s+discharge",
        r"place\s+of\s+delivery",
        r"vessel",
        r"notify\s+party",
    ],

    "HAWB": [
        r"house\s+air\s+waybill",
        r"\bhawb\b",
        r"house\s+waybill",
    ],

    "Air Waybill": [
        r"air\s+waybill",
        r"airport\s+of\s+departure",
        r"airport\s+of\s+destination",
        r"\bmawb\b",
    ],

    "Packing List": [
        r"packing\s+list",
        r"number\s+of\s+packages",
        r"gross\s+weight",
        r"net\s+weight",
        r"measurement",
        r"shipping\s+mark",
    ],

    "Cargo Manifest": [
        r"cargo\s+manifest",
        r"manifest\s+number",
        r"flight\s+number",
        r"manifest\s+no",
    ],

    "Certificate of Origin": [
        r"certificate\s+of\s+origin",
        r"country\s+of\s+origin",
        r"goods\s+have\s+been\s+produced",
        r"manufactured\s+in",
    ],
}


# ==================================================
# BILL OF ENTRY SECTION RULES
# ==================================================

SECTION_RULES = {

    "Bill of Entry Summary": [
        r"\bpart\s*[-–—]?\s*i\b.{0,120}bill\s+of\s+entry\s+summary"
    ],

    "Invoice & Valuation Details": [
        r"\bpart\s*[-–—]?\s*ii\b.{0,120}invoice\s*&\s*valuation\s+details"
    ],

    "Item Details & Duties": [
        r"\bpart\s*[-–—]?\s*iii\b.{0,120}duties"
    ],

    "Additional Details": [
        r"\bpart\s*[-–—]?\s*iv\b.{0,120}additional\s+details"
    ],

    "Other Compliances": [
        r"\bpart\s*[-–—]?\s*v\b.{0,120}other\s+compliances"
    ],

    "Declaration": [
        r"\bpart\s*[-–—]?\s*vi\b.{0,120}declaration"
    ],
}


# ==================================================
# TEXT NORMALIZATION
# ==================================================

def normalize_text(text):

    text = str(text).lower()
    text = re.sub(r"\s+", " ", text)

    return text.strip()


# ==================================================
# GET DOCUMENT TYPE SCORES
# ==================================================

def get_document_scores(text):

    normalized = normalize_text(text)

    scores = {}

    for document_type, patterns in DOCUMENT_RULES.items():

        matched = []

        for pattern in patterns:

            if re.search(pattern, normalized):
                matched.append(pattern)

        scores[document_type] = matched

    return scores


# ==================================================
# CLASSIFY BILL OF ENTRY SECTION
# ==================================================

def classify_bill_of_entry_section(text):

    normalized = normalize_text(text)

    for section, patterns in SECTION_RULES.items():

        for pattern in patterns:

            if re.search(pattern, normalized):
                return section

    return "Bill of Entry - Other Section"


# ==================================================
# CLASSIFY INDIVIDUAL PAGE
# ==================================================

def classify_page(text, filename=""):

    normalized = normalize_text(text)

    if len(normalized) < MIN_TEXT_LENGTH:

        return (
            "Needs OCR",
            "Low Text / Needs OCR",
            0,
            ""
        )

    # ----------------------------------------------
    # BILL OF ENTRY
    # ----------------------------------------------

    if (
        re.search(r"bill\s+of\s+entry\s+for", normalized)
        and re.search(r"indian\s+customs", normalized)
    ):

        section = classify_bill_of_entry_section(normalized)

        return (
            "Bill of Entry",
            section,
            100,
            "Bill of Entry identifying keywords"
        )

    # ----------------------------------------------
    # CERTIFICATE OF ORIGIN
    # ----------------------------------------------

    if re.search(r"\bcertificate\s+of\s+origin\b", normalized):

        return (
            "Certificate of Origin",
            "Certificate of Origin Details",
            100,
            "certificate of origin"
        )

    # ----------------------------------------------
    # COMMERCIAL INVOICE ATTACHED SHEETS
    # ----------------------------------------------

    if re.search(r"\binvoice\s+attached\s+sheets\b", normalized):

        return (
            "Commercial Invoice",
            "Invoice Attached Sheets",
            100,
            "invoice attached sheets"
        )

    # ----------------------------------------------
    # PACKING ATTACHED SHEETS
    # ----------------------------------------------

    if re.search(r"\bpacking\s+attached\s+sheets\b", normalized):

        return (
            "Packing List",
            "Packing Attached Sheets",
            100,
            "packing attached sheets"
        )

    # ----------------------------------------------
    # PACKING ATTACHMENT IDENTIFICATION
    # ----------------------------------------------

    if (
        re.search(r"\bb/l\s*no\b", normalized)
        and re.search(r"\b\d+\s*pallet\b", normalized)
        and re.search(r"component\s*part", normalized)
        and re.search(r"\binvoice\s+amount\b", normalized)
    ):

        return (
            "Packing List",
            "Packing Attached Sheets",
            100,
            "B/L No, pallets, component parts, invoice amount"
        )

    # ----------------------------------------------
    # SHIPPING MARKS
    # ----------------------------------------------

    if (
        re.search(r"\bshipping\s+mark\b", normalized)
        and re.search(r"\binvoice\s+no\b", normalized)
    ):

        return (
            "Packing List",
            "Shipping Marks",
            100,
            "shipping mark, invoice no"
        )

    # ----------------------------------------------
    # COMMERCIAL INVOICE
    # ----------------------------------------------

    if re.search(r"^\s*invoice\b", normalized):

        return (
            "Commercial Invoice",
            "Invoice Details",
            100,
            "invoice heading"
        )

    if re.search(r"\bcommercial\s+invoice\b", normalized):

        return (
            "Commercial Invoice",
            "Invoice Details",
            100,
            "commercial invoice"
        )

    # ----------------------------------------------
    # PACKING LIST
    # ----------------------------------------------

    if re.search(r"^\s*packing\s+list\b", normalized):

        return (
            "Packing List",
            "Packing Details",
            100,
            "packing list heading"
        )

    if re.search(r"\bpacking\s+list\b", normalized):

        return (
            "Packing List",
            "Packing Details",
            90,
            "packing list"
        )

    # ----------------------------------------------
    # HOUSE AIR WAYBILL
    # ----------------------------------------------

    if (
        re.search(
            r"house\s+air\s+waybill|\bhawb\b|house\s+waybill",
            normalized
        )
        or (
            "hawb" in str(filename).lower()
            and re.search(r"freight\s+collect", normalized)
            and re.search(r"\b(?:pudong|del)\b", normalized)
            and re.search(r"\bas\s+per\s+inv\b", normalized)
        )
    ):

        return (
            "HAWB",
            "HAWB Details",
            100,
            "HAWB text indicators or HAWB filename with air-cargo fields"
        )

    # ----------------------------------------------
    # BILL OF LADING
    # ----------------------------------------------

    if (
        re.search(r"\bbill\s+of\s+lading\b", normalized)
        or (
            re.search(r"\bon\s+board\b", normalized)
            and re.search(r"\bas\s+carrier\b", normalized)
            and re.search(r"\b\d+\s+pallets?\b", normalized)
            and re.search(r"\bfreight\s+collect\b", normalized)
            and re.search(r"\bdestination\b", normalized)
        )
    ):

        return (
            "Bill of Lading",
            "Bill of Lading Details",
            100,
            "Bill of Lading / on board, carrier, pallets, freight collect"
        )


    # ----------------------------------------------
    # AIR WAYBILL
    # ----------------------------------------------

    if re.search(r"\bair\s+waybill\b", normalized):

        return (
            "Air Waybill",
            "Air Waybill Details",
            100,
            "air waybill"
        )

    # ----------------------------------------------
    # CARGO MANIFEST
    # ----------------------------------------------

    if re.search(r"\bcargo\s+manifest\b", normalized):

        return (
            "Cargo Manifest",
            "Cargo Manifest Details",
            100,
            "cargo manifest"
        )

    # ----------------------------------------------
    # FALLBACK SCORE-BASED CLASSIFICATION
    # ----------------------------------------------

    scores = get_document_scores(normalized)

    ranked = sorted(
        scores.items(),
        key=lambda item: len(item[1]),
        reverse=True
    )

    if not ranked:

        return "Needs Review", "Needs Review", 0, ""

    best_type, best_matches = ranked[0]

    if len(best_matches) < 2:

        return (
            "Needs Review",
            "Needs Review",
            0,
            ", ".join(best_matches)
        )

    if (
        len(ranked) > 1
        and len(ranked[0][1]) == len(ranked[1][1])
    ):

        return (
            "Needs Review",
            "Needs Review",
            0,
            ", ".join(best_matches)
        )

    confidence = round(
        len(best_matches) /
        len(DOCUMENT_RULES[best_type]) * 100,
        2
    )

    section_names = {

        "Bill of Lading": "Bill of Lading Details",
        "Commercial Invoice": "Invoice Details",
        "Packing List": "Packing Details",
        "HAWB": "HAWB Details",
        "Air Waybill": "Air Waybill Details",
        "Cargo Manifest": "Cargo Manifest Details",
        "Certificate of Origin": "Certificate of Origin Details",

    }

    section = section_names.get(best_type, best_type)

    return (
        best_type,
        section,
        confidence,
        ", ".join(best_matches)
    )


# ==================================================
# CLASSIFY COMPLETE PDF
# ==================================================

def classify_pdf(page_results):

    valid_types = []

    for result in page_results:

        document_type = result["Page Document Type"]

        if document_type not in [
            "Needs OCR",
            "Needs Review"
        ]:

            valid_types.append(document_type)

    unique_types = list(set(valid_types))

    if len(unique_types) > 1:
        return "Multi-Document"

    if len(unique_types) == 1:
        return unique_types[0]

    return "Needs Review"


# ==================================================
# PAGE STATUS
# ==================================================

def get_page_status(document_type, section):

    if document_type == "Needs OCR":
        return "Needs OCR"

    if document_type == "Needs Review":
        return "Needs Review"

    if section == "Bill of Entry - Other Section":
        return "Needs Review"

    return "Classified"


# ==================================================
# MAIN PROCESS
# ==================================================

def main():

    if not INVENTORY_FILE.exists():

        print("ERROR: pdf_inventory.csv not found.")
        return

    inventory = pd.read_csv(INVENTORY_FILE)

    required_columns = [
        "Country",
        "File",
        "Path",
        "Duplicate"
    ]

    missing_columns = [
        column for column in required_columns
        if column not in inventory.columns
    ]

    if missing_columns:

        print("Missing columns:", missing_columns)
        return

    # Process only unique PDFs

    inventory = inventory[
        inventory["Duplicate"]
        .astype(str)
        .str.strip()
        .str.lower() == "no"
    ]

    results = []

    total_pdfs = len(inventory)

    print("\n========================================")
    print("MULTI-DOCUMENT CLASSIFICATION")
    print("========================================")

    print("Unique PDFs:", total_pdfs)

    # ----------------------------------------------
    # PROCESS EACH PDF
    # ----------------------------------------------

    for _, row in inventory.iterrows():

        pdf_path = Path(str(row["Path"]))

        print(f"\nProcessing: {pdf_path.name}")

        if not pdf_path.exists():

            print("FILE NOT FOUND")

            results.append({

                "Country": row["Country"],
                "PDF File": row["File"],
                "PDF Path": row["Path"],
                "PDF Document Type": "File Not Found",
                "Page": None,
                "Page Document Type": "Not Available",
                "Page Section": "Not Available",
                "Confidence (%)": 0,
                "Matched Keywords": "",
                "Text Characters": 0,
                "Status": "Needs Review"

            })

            continue

        try:

            with pymupdf.open(pdf_path) as pdf:

                page_results = []

                # ----------------------------------
                # CLASSIFY EACH PAGE
                # ----------------------------------

                for page_number, page in enumerate(pdf, start=1):

                    text = page.get_text("text")

                    (
                        page_type,
                        section,
                        confidence,
                        matched_keywords
                    ) = classify_page(text, pdf_path.name)

                    page_results.append({

                        "Page": page_number,
                        "Text": text,
                        "Page Document Type": page_type,
                        "Page Section": section,
                        "Confidence (%)": confidence,
                        "Matched Keywords": matched_keywords,
                        "Text Characters": len(text)

                    })

                # ----------------------------------
                # PDF LEVEL CLASSIFICATION
                # ----------------------------------

                pdf_type = classify_pdf(page_results)

                print("PDF Type:", pdf_type)

                # ----------------------------------
                # SAVE PAGE RESULTS
                # ----------------------------------

                for page in page_results:

                    status = get_page_status(
                        page["Page Document Type"],
                        page["Page Section"]
                    )

                    results.append({

                        "Country": row["Country"],
                        "PDF File": row["File"],
                        "PDF Path": row["Path"],

                        "PDF Document Type": pdf_type,

                        "Page": page["Page"],

                        "Page Document Type": page["Page Document Type"],

                        "Page Section": page["Page Section"],

                        "Confidence (%)": page["Confidence (%)"],

                        "Matched Keywords": page["Matched Keywords"],

                        "Text Characters": page["Text Characters"],

                        "Status": status

                    })

                    print(
                        f"Page {page['Page']}: "
                        f"{page['Page Document Type']} | "
                        f"{page['Page Section']} | "
                        f"{status}"
                    )

        except Exception as error:

            print("ERROR:", error)

            results.append({

                "Country": row["Country"],
                "PDF File": row["File"],
                "PDF Path": row["Path"],
                "PDF Document Type": "Processing Error",
                "Page": None,
                "Page Document Type": "Processing Error",
                "Page Section": "Processing Error",
                "Confidence (%)": 0,
                "Matched Keywords": "",
                "Text Characters": 0,
                "Status": "Needs Review"

            })

    # ==================================================
    # SAVE CSV
    # ==================================================

    output_df = pd.DataFrame(results)

    output_df.to_csv(
        OUTPUT_FILE,
        index=False,
        encoding="utf-8-sig"
    )

    # ==================================================
    # FINAL SUMMARY
    # ==================================================

    print("\n========================================")
    print("CLASSIFICATION COMPLETED")
    print("========================================")

    print("PDFs processed:", total_pdfs)
    print("Total pages:", len(output_df))

    if not output_df.empty:

        print("\nPDF TYPE SUMMARY:")

        print(
            output_df.groupby("PDF Document Type")["PDF File"]
            .nunique()
            .to_string()
        )

        print("\nPAGE DOCUMENT TYPE SUMMARY:")

        print(
            output_df["Page Document Type"]
            .value_counts()
            .to_string()
        )

        print("\nPAGE SECTION SUMMARY:")

        print(
            output_df["Page Section"]
            .value_counts()
            .to_string()
        )

        print("\nSTATUS SUMMARY:")

        print(
            output_df["Status"]
            .value_counts()
            .to_string()
        )

    print("\nOutput saved:", OUTPUT_FILE)


# ==================================================
# PROGRAM ENTRY POINT
# ==================================================

if __name__ == "__main__":
    main()