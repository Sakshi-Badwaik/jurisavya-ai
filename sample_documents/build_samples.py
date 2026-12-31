"""Build the three fictional demonstration contracts.

The PDF, DOCX, and TXT files are generated from the same reviewed sentences so
retrieval tests can look for exact lines.
"""

from __future__ import annotations

from pathlib import Path

from docx import Document

ROOT = Path(__file__).resolve().parent

NDA_PAGE_1 = [
    "SYNTHETIC DEMONSTRATION DOCUMENT. NOT A REAL CONTRACT. FICTIONAL PARTIES ONLY.",
    "Contract title: Mutual Non-Disclosure Agreement",
    "Contract type: Mutual Non-Disclosure Agreement",
    "Contracting parties: Northwind Analytics LLC and Harbor & Pine Legal Ops LLP.",
    "Northwind Analytics LLC is the Disclosing Party. Harbor & Pine Legal Ops LLP is the Receiving Party.",
    "Effective date: March 1, 2026.",
    "Expiry date: March 1, 2028.",
    "Contract duration: two (2) years from the effective date.",
    "Section 1: Purpose",
    "The parties will share confidential information to evaluate a fictional analytics partnership.",
    "Section 2: Confidentiality obligations",
    "The confidentiality obligations are mutual.",
    "The confidentiality obligations last for three (3) years after termination.",
    "Each party shall protect confidential information and shall not disclose it to third parties.",
    "Section 3: Exclusions",
    "Confidential information does not include information that is public, already known, or independently developed.",
]

NDA_PAGE_2 = [
    "Section 4: Return of materials",
    "Upon request, each party shall return or destroy confidential materials.",
    "Section 5: Intellectual property ownership",
    "Each party retains intellectual property ownership of its own information.",
    "Section 6: Liability provisions",
    "Liability under this Agreement is unlimited and is not capped.",
    "Section 7: Termination conditions",
    "Either party may terminate this Agreement on thirty (30) days written notice.",
    "Section 8: One-sided termination",
    "The Disclosing Party may terminate this Agreement immediately for convenience.",
    "The Receiving Party may not terminate for convenience.",
    "These termination conditions conflict: thirty (30) days notice versus immediate termination.",
    "Section 9: Governing law",
    "The governing law is the State of Delaware.",
    "Section 10: Renewal conditions",
    "The renewal conditions are that this agreement does not automatically renew.",
    "Section 11: Key contractual obligations",
    "Key contractual obligations: each party must protect confidential information and return it when asked.",
    "Section 12: Notice period",
    "The notice period is thirty (30) days written notice.",
]

VENDOR_LINES = [
    "SYNTHETIC DEMONSTRATION DOCUMENT. NOT A REAL CONTRACT. FICTIONAL PARTIES ONLY.",
    "Contract title: Vendor Services Agreement",
    "Contract type: Vendor Services Agreement",
    "Contracting parties: Lumen Procurement Co and BrightLedger Services Inc.",
    "Lumen Procurement Co is the Customer. BrightLedger Services Inc is the Vendor.",
    "Effective date: January 15, 2026.",
    "Expiry date: January 14, 2027.",
    "Contract duration: twelve (12) months.",
    "Section 1: Services",
    "The Vendor shall provide monthly reconciliation services.",
    "Section 2: Key contractual obligations",
    "Key contractual obligations: the Customer pays the fees and the Vendor provides the services.",
    "Section 3: Payment terms",
    "The payment terms require the Customer to pay undisputed invoices within forty-five (45) days.",
    "Section 3.1: Conflicting payment timing",
    "All fees are due immediately upon invoice.",
    "These payment terms conflict: payment within forty-five (45) days versus fees due immediately upon invoice.",
    "Section 4: Confidentiality obligations",
    "The confidentiality obligations are mutual and last for five (5) years.",
    "Section 5: Liability provisions",
    "The Vendor aggregate liability is capped at the fees paid in the prior three (3) months.",
    "The Customer indemnity liability is unlimited and is not capped.",
    "Section 6: Indemnification",
    "The Customer shall indemnify and hold harmless the Vendor from any and all claims of any kind, whether or not caused by the Vendor.",
    "Section 7: Intellectual property ownership",
    "All work product, including custom deliverables, is owned exclusively by the Vendor.",
    "Section 8: Governing law",
    "The governing law is the State of California.",
    "Section 9: Dispute resolution",
    "The dispute resolution method is binding arbitration in San Francisco.",
    "Section 10: Renewal conditions",
    "The renewal conditions say this agreement automatically renews unless the Customer gives ninety (90) days written notice.",
    "Section 11: Notice period",
    "The notice period for non-renewal is ninety (90) days.",
    "Section 12: Termination conditions",
    "Either party may terminate for material breach that is not cured within fifteen (15) days.",
    "The Vendor may terminate this Agreement immediately if the Customer disputes an invoice.",
    "The Customer may not terminate immediately for a disputed invoice.",
]

EMPLOYMENT_LINES = [
    "SYNTHETIC DEMONSTRATION DOCUMENT. NOT A REAL CONTRACT. FICTIONAL PARTIES ONLY.",
    "Contract title: Employment Agreement",
    "Contract type: Employment Agreement",
    "Contracting parties: Example Retail Group and Alex Morgan.",
    "Example Retail Group is the Employer. Alex Morgan is the Employee.",
    "Effective date: June 1, 2026.",
    "Contract duration: at-will employment with no fixed term.",
    "Section 1: Role",
    "The Employee will serve as Operations Coordinator.",
    "Section 2: Key contractual obligations",
    "The Employee shall perform assigned duties and devote full business time to the Employer.",
    "Section 3: Payment terms",
    "The payment terms are an annual salary of $92,000 paid biweekly.",
    "Section 4: Confidentiality obligations",
    "The confidentiality obligations prohibit disclosure during employment and for two (2) years after it ends.",
    "Section 5: Termination conditions",
    "The Employer may terminate this Agreement immediately without notice.",
    "The Employee must give thirty (30) days written notice before resigning.",
    "Section 6: Notice period",
    "The notice period is thirty (30) days for the Employee and none for the Employer.",
    "Section 7: Intellectual property ownership",
    "The Employee retains ownership of all inventions conceived during employment.",
    "All work product created during employment is a work made for hire and is owned by the Employer.",
    "These intellectual property clauses conflict.",
]


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def build_pdf(pages: list[list[str]]) -> bytes:
    """Build a small text PDF. An empty page extracts as no text."""
    page_ids = []
    content_ids = []
    next_id = 4
    for _page in pages:
        page_ids.append(next_id)
        content_ids.append(next_id + 1)
        next_id += 2
    objects: dict[int, bytes] = {
        1: b"<< /Type /Catalog /Pages 2 0 R >>",
        3: b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    }
    kids = " ".join(f"{page_id} 0 R" for page_id in page_ids)
    objects[2] = f"<< /Type /Pages /Count {len(pages)} /Kids [{kids}] >>".encode()
    for page_id, content_id, lines in zip(page_ids, content_ids, pages, strict=True):
        stream = _page_stream(lines)
        objects[content_id] = b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream"
        objects[page_id] = (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 792 612] "
            f"/Contents {content_id} 0 R /Resources << /Font << /F1 3 0 R >> >> >>"
        ).encode()
    return _serialize(objects)


def _page_stream(lines: list[str]) -> bytes:
    visible = [line for line in lines if line.strip()]
    if not visible:
        return b"BT ET"
    commands = ["BT", "/F1 10 Tf", "36 560 Td", "14 TL"]
    for index, line in enumerate(visible):
        shown = _escape(line)
        if index == 0:
            commands.append(f"({shown}) Tj")
        else:
            commands.append(f"T* ({shown}) Tj")
    commands.append("ET")
    return "\n".join(commands).encode("latin-1")


def _serialize(objects: dict[int, bytes]) -> bytes:
    max_id = max(objects)
    output = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for number in range(1, max_id + 1):
        offsets.append(len(output))
        output.extend(f"{number} 0 obj\n".encode())
        output.extend(objects[number])
        output.extend(b"\nendobj\n")
    xref = len(output)
    output.extend(f"xref\n0 {max_id + 1}\n".encode())
    output.extend(b"0000000000 65535 f \n")
    for number in range(1, max_id + 1):
        output.extend(f"{offsets[number]:010d} 00000 n \n".encode())
    output.extend(f"trailer << /Size {max_id + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return bytes(output)


def _assert_line_lengths(lines: list[str]) -> None:
    for line in lines:
        if len(line) > 138:
            raise ValueError(f"Line is too long for the sample PDF ({len(line)}): {line}")


def write_samples(directory: Path | None = None) -> None:
    directory = directory or ROOT
    directory.mkdir(parents=True, exist_ok=True)
    _assert_line_lengths(NDA_PAGE_1 + NDA_PAGE_2 + VENDOR_LINES)
    (directory / "mutual-nda.pdf").write_bytes(build_pdf([NDA_PAGE_1, NDA_PAGE_2]))
    document = Document()
    for line in VENDOR_LINES:
        document.add_paragraph(line)
    document.save(directory / "vendor-services-agreement.docx")
    (directory / "employment-agreement.txt").write_text("\n".join(EMPLOYMENT_LINES) + "\n", encoding="utf-8")


if __name__ == "__main__":
    write_samples()
    print("Wrote sample contracts to", ROOT)
