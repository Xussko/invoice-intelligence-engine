# Reading documents

Use one synthetic invoice per file. PDF, PNG and JPEG signatures select the decoder. Maximum input is 3 MiB, 10 PDF pages and 50 million aggregate pixels at 180 dpi. A standalone image is limited to 16 million pixels, 8,000 per side. Encrypted or malformed inputs should be resubmitted unlocked. Use USD or EUR, labelled dates and a table with product, quantity and price headers. Discount is an explicit line amount. Unallocated fees need review.

PDFium reads text and positions on each page. When a page has both native lines and eligible image regions, the worker renders it once and sends the crops to Tesseract. It matches each OCR line against nearby evidence using position and normalized text. Matching overlays count once. Equal items at different positions can both count. Conflicts, unreadable crops and exhausted coverage budgets carry source boxes into review and block final totals.

If the mixed-page branch does not apply, fewer than 40 characters of extracted text or a Unicode replacement character triggers full-page OCR. If recognition returns no rows, the reader retains any native rows. Standalone PNG and JPEG files go directly to OCR.

The Windows wheel uses the pinned English tessdata file. Linux uses the distribution CLI and English model. For sideways scans we try rotations until a mean word score reaches 80. Below 85 we flag the page for inspection. These thresholds are heuristics, not calibrated probabilities. Boxes use fractions of the displayed page measured from its top left. Inverse rotation maps OCR evidence back to the original. Native text with non-ASCII characters or PDF rotation may have excerpt-only evidence.

The parser runs in a subprocess with a 90 second deadline and additional Linux CPU and virtual memory limits. This is incomplete isolation. It cannot authenticate hidden PDF text, guarantee detection of omitted rows or protect the host from every malicious decoder input. Windows has no process memory limit here. Use a disposable container and synthetic files. Review any unfamiliar layout before relying on a result.

ReportLab supplies Bitstream Vera for generated documents under the bundled font license. Tesseract and tessdata_fast use Apache 2.0. pypdfium2 bundles PDFium and third party notices. Keep upstream licenses when redistributing binaries. The sample embeds a subset of Vera.

## Review image limits

Local extraction, preflight for expense analysis and page previews share a
3 MiB document limit. PDFs accept 1–10 pages of 10–3,200 points per side and
50 million pixels across all pages at 2.5x. Single-frame PNG and JPEG inputs
have an 8,000 pixel side limit and a 16 million pixel area limit. The preview
validates all page dimensions before rendering the requested page, caps that
render at 1,600 by 2,000 and serializes access to PDFium in the HTTP process.
Missing pages return 404 and invalid preview documents return 422. The API also
counts incoming POST bytes before parsing with 64 KiB for the form envelope.

The offline extraction worker runs its parser in a disposable process.
Native preview parsing runs inside the API and remains dependent on the
host's resource limits and parser updates. Use only synthetic documents here.
