# dXine Tax Document Sorter 4.0.0

Local Windows-first utility to organize exported tax-related documents in PDF, Outlook MSG and standard EML formats. It parses text rather than trusting the original filename. This is a file organization tool, not tax advice, a tax return preparer, a determination of residency/deductibility, or a substitute for retaining original records.

## Launch on Windows

1. Extract the ZIP to a short local folder, e.g. `C:\dXine\TaxSorter`. Do not run from inside the ZIP.
2. Install Python 3.10 or newer from https://www.python.org/downloads/windows/ if necessary. During installation enable the Python launcher/PATH option. The batch file creates an isolated virtual environment and installs the Python dependencies before running.
3. Double-click `Launch-Tax-Sorter.bat`. It asks whether to request normal closure of classic Outlook and Adobe PDF viewers. Save work first; no processes are force-killed. Close other document viewers manually if a file is locked.
4. Enter the input folder and a **separate, non-nested** destination folder. Paste full paths (quoted paths are accepted).
5. Choose **preview** first. It writes an audit CSV but does not copy, rename, move, or delete source documents. Review the planned paths; run again using **copy** with a backup. **Move** requires typing MOVE and removes each source only after verifying the copied file. Existing names are never overwritten. All duplicate documents remain available for review.

## Folder and naming convention

Example with synthetic invoice identifiers:

```text
SA Tax/
  2024-2025/
    2024-03/
      2024-03-09/
        Apple/
          2024-03-09-SAAS-Apple-123456789012-2-987654321-ABC123XYZ-iCloud200GB-TaxInvoice-Visa9876.pdf
          2024-03-09-SAAS-Apple-123456789012-2-987654321-ABC123XYZ-iCloud200GB-TaxInvoice-Visa9876 (Duplicate).pdf
_Duplicates/
  <group-id>/
    ... (Duplicate).pdf
    ... (Duplicate).eml
_Review/
  Unreadable-or-Ambiguous/
tax-sorter-<timestamp>.csv
```

Filename: invoice date, category, company, document number, sequence number, order ID, product, document type, payment method and last four masked digits. Missing optional fields are omitted. Separate document and sequence numbers are kept. A source email date is not substituted for the invoice date. The company is inferred from the sender's organization/domain or an explicit merchant name, never from the recipient's personal mailbox. Names and categories are heuristics, not verified company identities. The program strips technical headers and common boilerplate from its parsing text only; it never rewrites the evidence PDFs or messages. Shortening and invalid-character cleanup make filenames Windows-friendly.

The SA directory uses a March–February filing convention, and US uses the calendar year. Jurisdiction is inferred conservatively from supported country/currency/tax evidence; a dollar symbol alone is insufficient. Conflicting or incomplete evidence goes to review. An explicit `--region SA` or `--region US` is available for a batch whose filing jurisdiction you already know. Consult the appropriate tax professional for actual filing classification; dates and currency do not establish tax residency.

## Duplicate review

* SHA-256 binary identical PDFs are copied/moved beside their canonical original with **(Duplicate)** appended.
* Strong matching across file types requires company, invoice date, region, currency and total, plus a common document/sequence ID or corroborated order identity. Conflicting IDs, payment suffixes, or financial values are not grouped.
* Matching PDF and MSG/EML pairs share a review folder. Both formats use the canonical naming profile, marked **(Duplicate)**. The primary stays in the ordinary tax folder. The review PDF copy may already have a separate exact duplicate beside the original.
* Never delete automatically. Weak or ambiguous cases are retained separately. Prior canonical documents in the output are indexed and previously verified successful source copies are skipped using the audit CSV.
* If the same input bank statement, refund, or other evidence should be reviewed separately, retain both. Financial records should not be discarded just because an order matches.

## Command line

```bat
py -3 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe tax_sorter.py --input "C:\TaxInput" --output "D:\TaxSorted" --mode preview
.venv\Scripts\python.exe -m unittest discover -s tests -v
```

## Scope and limitations

- PDF text extraction via pypdf. Scanned/no-text, encrypted, corrupt, or ambiguous documents are kept in review; OCR is not included.
- MSG reading uses extract-msg (adapter behavior tested with a mock; a real Outlook MSG binary and Windows batch execution still need local validation).
- EML supports plain text, HTML and a single attached PDF. MSG supports body/HTML and a single attached PDF. Multiple PDF attachments or conflicts are flagged for review; attachments remain in original email containers.
- Not a live Outlook mailbox, PST or OST reader. Export messages before running. No full document text is sent to external services.
- No forced deletion, no antivirus or spam/phishing detection, no online company lookup, no guaranteed parsing of arbitrary invoice layouts. Check logs and sample inventory before moving. Local CSV contains original paths and financial metadata; keep it private.
- Limit the input to tax-related exports where possible. Nonfinancial/unknown documents route to review. Unrelated source extensions are not changed.
- Keep a backup. For long Windows paths choose a short output root. Locked files are reported when inaccessible; files may be retained if copying or deleting fails. Reconcile the audit before any cleanup.

## GitHub

See [docs/GITHUB.md](docs/GITHUB.md). The public upload intentionally contains program, test suite and generic instructions only, not invoices, private transcripts or legacy archives. Historical artifacts are supplied separately.
