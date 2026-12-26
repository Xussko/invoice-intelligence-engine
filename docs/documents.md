# Reading documents

Use one synthetic invoice per file. PDF, PNG and JPEG signatures select the decoder. Maximum input is 3 MiB, 10 PDF pages and 50 million aggregate pixels at 180 dpi. A standalone image is limited to 16 million pixels, 8,000 per side. Encrypted or malformed inputs should be resubmitted unlocked. Use USD or EUR, labelled dates and a table with product, quantity and price headers. Discount is an explicit line amount. Unallocated fees need review.

PDFium reads text and positions on each page. Less than 40 characters or replacement glyphs trigger Tesseract. The Windows wheel uses the pinned English tessdata file. Linux uses the distribution CLI and English model. For sideways scans we try rotations until a mean word score reaches 80. Below 85 we flag the page for inspection. These thresholds are heuristics, not calibrated probabilities. Boxes use fractions of the displayed page measured from its top left. Inverse rotation maps OCR evidence back to the original. Native text with non-ASCII characters or PDF rotation may have excerpt-only evidence.

The parser runs in a subprocess with a 90 second deadline and additional Linux CPU and virtual memory limits. This is incomplete isolation. It cannot authenticate hidden PDF text, guarantee detection of omitted rows or protect the host from every malicious decoder input. Windows has no process memory limit here. Use a disposable container and synthetic files. Review any unfamiliar layout before relying on a result.

ReportLab supplies Bitstream Vera for generated documents under the bundled font license. Tesseract and tessdata_fast use Apache 2.0. pypdfium2 bundles PDFium and third party notices. Keep upstream licenses when redistributing binaries. The sample embeds a subset of Vera.
