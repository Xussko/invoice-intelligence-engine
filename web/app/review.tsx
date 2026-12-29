import {
  AlertCircle,
  ArrowRight,
  ChevronLeft,
  ChevronRight,
  Download,
  History,
  Minus,
  Plus,
  ScanLine,
} from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { cloud } from "./auth";
import {
  api,
  type Change,
  type Evidence,
  errorText,
  fetchApi,
  type Job,
  label,
  percentage,
  type Result,
  request,
  shortDate,
} from "./client";

type Event = {
  kind: string;
  time: string;
  details: { reason?: string; actor?: string; version?: number; error?: string };
};

function FileLink({
  href,
  children,
  className,
}: {
  href: string;
  children: React.ReactNode;
  className?: string;
}) {
  const [error, setError] = useState("");
  if (!cloud)
    return (
      <a href={href} className={className}>
        {children}
      </a>
    );
  async function download() {
    try {
      const res = await fetchApi(href.slice(api.length));
      if (!res.ok) throw new Error("Download unavailable");
      const blob = await res.blob();
      const el = document.createElement("a");
      el.href = URL.createObjectURL(blob);
      el.download =
        "invoice." +
        ({ "image/jpeg": "jpg", "image/png": "png", "application/pdf": "pdf" }[blob.type] || "json");
      el.click();
      setTimeout(() => URL.revokeObjectURL(el.href), 1000);
    } catch (e) {
      setError(errorText(e));
    }
  }
  return (
    <>
      <button type="button" className={className} onClick={download}>
        {children}
      </button>
      {error && <span role="alert">{error}</span>}
    </>
  );
}
type Category = { category_id: string; label: string; rate: string };
function Timeline({ job }: { job: Job }) {
  const [events, setEvents] = useState<Event[]>([]);
  const [error, setError] = useState("");
  useEffect(() => {
    let live = true;
    async function load() {
      let cursor: number | null = 0;
      const rows: Event[] = [];
      try {
        while (cursor !== null && live) {
          const part: { items: Event[]; cursor: number | null } = await request(
            "/" + job.job_id + "/events?cursor=" + cursor,
          );
          rows.push(...part.items);
          cursor = part.cursor;
        }
        if (live) setEvents(rows.reverse());
      } catch (e) {
        setError(errorText(e));
      }
    }
    load();
    return () => {
      live = false;
    };
  }, [job.job_id]);
  return (
    <details>
      <summary>
        <History />
        Activity &amp; revisions
      </summary>
      {error && <p role="alert">{error}</p>}
      {events.map((e) => (
        <p key={e.time + e.kind}>
          <small>
            {shortDate(e.time)} · {label(e.kind)}
          </small>
          {e.details.actor} {e.details.reason || e.details.error}
          {e.details.version && (
            <FileLink href={api + "/" + job.job_id + "/result?version=" + e.details.version}>
              Download revision {e.details.version}
            </FileLink>
          )}
        </p>
      ))}
    </details>
  );
}
export type Draft = { changes: Change[]; reason: string; ack: string[] };

export function Detail({
  drafts,
  job,
  reload,
  badge,
}: {
  drafts: Map<string, Draft>;
  job: Job;
  reload: () => void;
  badge: React.ReactNode;
}) {
  const r = job.result,
    base = "/" + job.job_id;
  const [evidence, setEvidence] = useState<Evidence>(),
    [page, setPage] = useState(1),
    [zoom, setZoom] = useState(100),
    [error, setError] = useState("");
  const draftKey = job.job_id + "/" + job.version;
  const saved = job.can_review ? drafts.get(draftKey) : undefined;
  const [changes, setChanges] = useState<Change[]>(saved?.changes ?? []),
    [reason, setReason] = useState(saved?.reason ?? ""),
    [ack, setAck] = useState<string[]>(saved?.ack ?? []),
    [proposal, setProposal] = useState<{ body: string; result: Result; decision: string }>(),
    [busy, setBusy] = useState(false),
    [saving, setSaving] = useState(false);
  const requestNumber = useRef(0);
  const body = JSON.stringify({ expected_version: job.version, reason, changes, acknowledge: ack });
  const preview = proposal?.body === body ? proposal.result : undefined;
  function edited(field: Change["field"], line?: string) {
    return changes.find((c) => c.field === field && c.line_id === line)?.value;
  }
  const mark = useRef<HTMLSpanElement>(null);
  const [pageCount, setPageCount] = useState<number>();
  const pages =
    pageCount ??
    Math.max(
      1,
      ...(r?.InvoiceLineItems.flatMap((i) => i.Evidence.map((e) => e.Page)) || []),
      ...Object.values(r?.Fields || {}).map((e) => e.Page),
    );
  const cats = job.categories as unknown as Category[];
  const editable = job.can_review;
  const dirty = !!(changes.length || reason || ack.length);
  useEffect(() => {
    if (dirty && editable) drafts.set(draftKey, { changes, reason, ack });
    else drafts.delete(draftKey);
  }, [drafts, draftKey, dirty, editable, changes, reason, ack]);
  useEffect(() => {
    if (!dirty) return;
    const warn = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = true;
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);
  function show(ev: Evidence) {
    setEvidence(ev);
    setPage(ev.Page);
    setTimeout(
      () => mark.current?.scrollIntoView({ behavior: "smooth", block: "center", inline: "center" }),
      80,
    );
  }
  function edit(field: Change["field"], value: string, line_id?: string) {
    invalidate();
    const rest = changes.filter((c) => !(c.field === field && c.line_id === line_id));
    setChanges(value ? [...rest, { field, value, line_id }] : rest);
  }
  // Edits supersede outstanding previews. A late response must never enable
  // confirmation for another request, even if the operator changes back.
  function invalidate() {
    requestNumber.current++;
    setBusy(false);
    setProposal(undefined);
  }
  async function submit(commit: boolean) {
    if (busy || (commit && (!preview || !proposal?.decision))) return;
    const sequence = ++requestNumber.current;
    setBusy(true);
    setSaving(commit);
    setError("");
    try {
      const headers = new Headers({ "Content-Type": "application/json" });
      if (commit && proposal) headers.set("Review-Decision", proposal.decision);
      const response = await fetchApi(base + "/reviews?preview=" + !commit, {
        method: "POST",
        headers,
        body,
      });
      const next = await response.json();
      if (sequence !== requestNumber.current) return;
      if (!response.ok) throw new Error(next.message || "Review failed. Preview again.");
      const decision = response.headers.get("Review-Decision");
      if (next.JobID !== job.job_id || next.ResultVersion !== job.version + 1)
        throw new Error("Unexpected revision. Reload to compare.");
      if (commit) {
        drafts.delete(draftKey);
        setProposal(undefined);
        setChanges([]);
        setReason("");
        setAck([]);
        reload();
      } else {
        if (!decision) throw new Error("Preview is missing its decision. Preview again.");
        setProposal({ body, result: next, decision });
      }
    } catch (e) {
      if (sequence === requestNumber.current) {
        // Keep the draft and pinned download. Only a new deliberate preview
        // can re-enable confirmation after a dependency or transport failure.
        setProposal(undefined);
        setError(errorText(e));
      }
    } finally {
      if (sequence === requestNumber.current) {
        setSaving(false);
        setBusy(false);
      }
    }
  }
  const [image, setImage] = useState("");
  useEffect(() => {
    if (!r) return;
    let current = true,
      href = "";
    setImage("");
    fetchApi(base + "/preview?page=" + page)
      .then((res) => {
        if (!res.ok) throw new Error("Preview unavailable");
        // Evidence may cover only part of the file, for example a terms-only page.
        const count = Number(res.headers.get("X-Pages"));
        if (current && Number.isInteger(count) && count >= 1 && count <= 10) setPageCount(count);
        return res.blob();
      })
      .then((blob) => {
        if (current) {
          href = URL.createObjectURL(blob);
          setImage(href);
        }
      })
      .catch((e) => {
        if (current) setError(errorText(e));
      });
    return () => {
      current = false;
      if (href) URL.revokeObjectURL(href);
    };
  }, [base, page, r]);
  const box = evidence?.Box;
  const issues = r?.Issues || [];
  const observations = Object.entries(r?.Fields ?? {}).filter(
    ([key]) => key.startsWith("risk.") || issues.includes("ambiguous_" + key.split(".")[0]),
  );
  const headers = ["Vendor", "InvoiceID", "InvoiceDate", "Currency", "PurchaseOrder"] as const;
  return (
    <>
      <div className="spread heading">
        <div>
          <div className="flex">
            {badge}
            <small>
              {job.mode} · Attempt {job.attempt} · v{job.version}
            </small>
          </div>
          <h1>{r?.Vendor || job.name}</h1>
        </div>
        <div className="actions">
          <FileLink href={api + base + "/source"}>
            <Download />
            Source
          </FileLink>
          {r && (
            <FileLink className="primary" href={api + base + "/result?version=" + r.ResultVersion}>
              <Download />
              Result JSON
            </FileLink>
          )}
        </div>
      </div>
      {!r ? (
        <section className="panel">
          <h2 aria-live="polite">{job.error ? label(job.error) : "Processing invoice…"}</h2>
          {job.can_retry ? (
            <button
              type="button"
              onClick={async () => {
                try {
                  await request(base + "/retry", { method: "POST" });
                  reload();
                } catch (e) {
                  setError(errorText(e));
                }
              }}
            >
              Retry processing
            </button>
          ) : (
            job.error === "invalid_document" && <p>Upload an unlocked, readable PDF or image.</p>
          )}
          {error && <p role="alert">{error}</p>}
          <Timeline key={job.status + job.version} job={job} />
        </section>
      ) : (
        <div className="split">
          <section className="viewer">
            <div className="spread bar">
              <div className="flex">
                <button
                  type="button"
                  aria-label="Previous page"
                  disabled={page === 1}
                  onClick={() => {
                    setEvidence(undefined);
                    setPage(page - 1);
                  }}
                >
                  <ChevronLeft />
                </button>
                {page} / {pages}
                <button
                  type="button"
                  aria-label="Next page"
                  disabled={page >= pages}
                  onClick={() => {
                    setEvidence(undefined);
                    setPage(page + 1);
                  }}
                >
                  <ChevronRight />
                </button>
              </div>
              <div className="flex">
                <button
                  type="button"
                  aria-label="Zoom out"
                  disabled={zoom <= 75}
                  onClick={() => setZoom(zoom - 25)}
                >
                  <Minus />
                </button>
                {zoom}%
                <button
                  type="button"
                  aria-label="Zoom in"
                  disabled={zoom >= 225}
                  onClick={() => setZoom(zoom + 25)}
                >
                  <Plus />
                </button>
              </div>
            </div>
            <div className="paper">
              <div style={{ width: zoom + "%" }}>
                {image ? (
                  <img
                    src={image}
                    alt={"Invoice page " + page}
                    onLoad={() => mark.current?.scrollIntoView({ block: "nearest" })}
                  />
                ) : (
                  <p>{error || "Loading page…"}</p>
                )}
                {box && (
                  <span
                    ref={mark}
                    className="highlight"
                    style={{
                      left: box[0] * 100 + "%",
                      top: box[1] * 100 + "%",
                      width: (box[2] - box[0]) * 100 + "%",
                      height: (box[3] - box[1]) * 100 + "%",
                    }}
                  />
                )}
              </div>
            </div>
            <div className="caption">
              <ScanLine />
              {evidence
                ? evidence.Source + " · " + evidence.Text + (box ? "" : " · Position unavailable")
                : "Select a field or product to locate it on the page."}
            </div>
          </section>
          <section className="panel">
            {issues.length > 0 && (
              <aside>
                <strong>
                  <AlertCircle />
                  Review required
                </strong>
                {issues.map((i) => (
                  <div key={i}>{label(i)}</div>
                ))}
                {observations.map(([key, source]) => (
                  <div key={key}>
                    <button type="button" className="link" onClick={() => show(source)}>
                      {source.Text}
                    </button>
                    <small>Page {source.Page}</small>
                  </div>
                ))}
                {issues.some((issue) => issue.startsWith("unsupported_")) && (
                  <p>Request a corrected invoice before approving these terms.</p>
                )}
                {job.duplicate && (
                  <a target="_blank" rel="noreferrer" href={"#" + job.duplicate}>
                    Open related invoice
                  </a>
                )}
              </aside>
            )}
            <div className="spread">
              <h2>Invoice details</h2>
              <small>{r.CatalogVersion}</small>
            </div>
            <div className="fields">
              {headers.map((k, i) => (
                <div key={k}>
                  <small>
                    {["Vendor", "Invoice reference", "Invoice date", "Currency", "Purchase order"][i]}
                  </small>
                  <button
                    className="link"
                    type="button"
                    disabled={!r.Fields[k]}
                    onClick={() => show(r.Fields[k])}
                  >
                    {r[k] || "Unresolved"}
                  </button>
                  {editable && !r[k] && k !== "PurchaseOrder" && (
                    <input
                      disabled={saving}
                      defaultValue={edited(k)}
                      placeholder={"Enter " + k}
                      aria-label={k}
                      onChange={(e) => edit(k, e.target.value)}
                    />
                  )}
                </div>
              ))}
            </div>
            <h2>
              Line items <b>{r.InvoiceLineItems.length}</b>
            </h2>
            {r.InvoiceLineItems.map((line) => (
              <article
                className={evidence && line.Evidence.some((e) => e.ID === evidence.ID) ? "selected" : ""}
                key={line.LineID}
              >
                <div className="spread">
                  <button type="button" className="link" onClick={() => show(line.Evidence[0])}>
                    <ScanLine />
                    {line.Description}
                  </button>
                  <strong>{line.LinePreTax || "—"}</strong>
                </div>
                <small>
                  {line.LineID} · {line.Quantity || "?"} × {line.UnitPrice || "?"}{" "}
                  {line.Discount !== "0.00" && " less " + line.Discount} · Tax{" "}
                  {line.TaxAmount || "pending"}
                </small>
                {editable ? (
                  <select
                    disabled={saving}
                    aria-label={"Category " + line.LineID}
                    value={
                      changes.find((c) => c.field === "TaxCategory" && c.line_id === line.LineID)
                        ?.value ||
                      line.TaxCategory ||
                      ""
                    }
                    onChange={(e) => edit("TaxCategory", e.target.value, line.LineID)}
                  >
                    <option value="">Choose category…</option>
                    {cats.map((c) => (
                      <option key={c.category_id} value={c.category_id}>
                        {c.label} · {percentage(c.rate)}
                      </option>
                    ))}
                  </select>
                ) : (
                  <p>
                    {line.TaxCategory
                      ? label(line.TaxCategory) + " · " + percentage(line.TaxRate || "0")
                      : "Unresolved"}
                  </p>
                )}
                <small>{line.Explanation}</small>
              </article>
            ))}
            {r.InvoicePreTaxTotals === null &&
              r.InvoiceLineItems.some((line) => line.LinePreTax !== null) && (
                <p>Known line amounts are provisional. Invoice totals are pending.</p>
              )}
            <table className="totals">
              <caption>Delta = calculated minus printed</caption>
              <thead>
                <tr>
                  <th scope="col">{r.Currency || "Currency unknown"}</th>
                  <th scope="col">Printed</th>
                  <th scope="col">Calculated</th>
                  <th scope="col">Delta</th>
                </tr>
              </thead>
              <tbody>
                {(
                  [
                    ["subtotal", "Subtotal", r.InvoicePreTaxTotals],
                    ["tax", "Tax", r.InvoiceTaxTotals],
                    ["total", "Total", r.InvoicePostTaxTotals],
                  ] as const
                ).map(([key, name, calculated]) => (
                  <tr key={key}>
                    <th scope="row">{name}</th>
                    <td>{r.Printed[key] ?? "—"}</td>
                    <td className="calculated">{calculated ?? "Pending"}</td>
                    <td aria-label={r.Deltas[key] === undefined ? "Unavailable" : undefined}>
                      {r.Deltas[key] ?? "—"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {editable && (
              <section className="edit">
                <h2>Resolve review</h2>
                {issues
                  .filter((i) =>
                    [
                      "duplicate_content",
                      "duplicate_reference",
                      "conflicting_revision",
                      "low_ocr_quality",
                      "instruction_like_text",
                      "invalid_decision",
                      "model_input_review",
                      "model_budget",
                      "invalid_tool",
                      "invalid_model_action",
                    ].includes(i),
                  )
                  .map((i) => (
                    <label key={i}>
                      <input
                        disabled={saving}
                        type="checkbox"
                        checked={ack.includes(i)}
                        onChange={(e) => {
                          invalidate();
                          setAck(e.target.checked ? [...ack, i] : ack.filter((a) => a !== i));
                        }}
                      />{" "}
                      I verified this issue · {label(i)}
                    </label>
                  ))}
                <details>
                  <summary>Correct extracted values</summary>
                  {headers
                    .filter((k) => r[k] || k === "PurchaseOrder")
                    .map((k) => (
                      <label key={k}>
                        {k}
                        <input
                          disabled={saving}
                          defaultValue={edited(k) ?? r[k] ?? ""}
                          onChange={(e) => edit(k, e.target.value)}
                        />
                      </label>
                    ))}
                  {r.InvoiceLineItems.map((l) => (
                    <div key={l.LineID}>
                      <strong>{l.Description}</strong>
                      {(["Quantity", "UnitPrice", "Discount"] as const).map((k) => (
                        <label key={k}>
                          {k}
                          <input
                            disabled={saving}
                            defaultValue={edited(k, l.LineID) ?? l[k] ?? ""}
                            onChange={(e) => edit(k, e.target.value, l.LineID)}
                          />
                        </label>
                      ))}
                    </div>
                  ))}
                </details>
                <label>
                  Reason for correction
                  <textarea
                    disabled={saving}
                    value={reason}
                    onChange={(e) => {
                      invalidate();
                      setReason(e.target.value);
                    }}
                    placeholder="What did you verify?"
                  />
                </label>
                {preview && (
                  <aside>
                    <strong>Proposed total</strong>
                    {r.InvoicePostTaxTotals || "Pending"} <ArrowRight />{" "}
                    {preview.InvoicePostTaxTotals || "Pending"}
                    <p>{preview.Issues.map(label).join(", ") || "All issues resolved"}</p>
                  </aside>
                )}
                {error && (
                  <p role="alert">
                    {error}{" "}
                    <a href={location.href} target="_blank" rel="noreferrer">
                      Compare latest in new tab
                    </a>
                  </p>
                )}
                <button
                  type="button"
                  disabled={busy || reason.trim().length < 3 || !(changes.length || ack.length)}
                  className="primary"
                  onClick={() => submit(!!preview)}
                >
                  {preview ? "Confirm revision" : "Preview changes"}
                </button>
              </section>
            )}
            <Timeline key={job.status + job.version} job={job} />
            <small>
              {r.Mode} · {r.AIPromptTokens ?? "Unknown"} input / {r.AICompletionTokens ?? "Unknown"}{" "}
              output tokens
            </small>
          </section>
        </div>
      )}
    </>
  );
}
