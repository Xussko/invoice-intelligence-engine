"use client";
import {
  ArrowLeft,
  ArrowUpRight,
  CheckCircle2,
  ChevronRight,
  CloudOff,
  Copy,
  FileText,
  FileUp,
  Inbox,
  Leaf,
  LoaderCircle,
  Search,
  Upload,
  X,
} from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import type { components } from "../api";
import { cloud, session, signIn, signOut } from "./auth";
import { badgeText, errorText, type Job, label, request, shortDate } from "./client";
import { Detail, type Draft } from "./review";

type History = components["schemas"]["History"];
type JobSummary = components["schemas"]["JobSummary"];

function Badge({ status }: { status: string }) {
  return (
    <span className={"badge " + status}>
      <i />
      {badgeText(status)}
    </span>
  );
}

function Intake({
  file,
  close,
  done,
}: {
  file: File | null;
  close: () => void;
  done: (id: string) => void;
}) {
  const [chosen, setChosen] = useState(file),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const [url, setUrl] = useState("");
  const key = useRef(""),
    dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    dialog.current?.showModal();
  }, []);
  useEffect(() => {
    key.current = crypto.randomUUID();
    setError("");
    if (chosen) {
      const href = URL.createObjectURL(chosen);
      setUrl(href);
      return () => URL.revokeObjectURL(href);
    }
  }, [chosen]);
  async function send() {
    if (!chosen) return;
    setBusy(true);
    try {
      const body = new FormData();
      body.append("file", chosen);
      const a = await request<components["schemas"]["Accepted"]>("", {
        method: "POST",
        headers: { "Idempotency-Key": key.current },
        body,
      });
      done(a.job_id);
    } catch (e) {
      setError(errorText(e));
      setBusy(false);
    }
  }
  return (
    <dialog
      ref={dialog}
      onCancel={(e) => {
        e.preventDefault();
        if (!busy) close();
      }}
    >
      <div className="spread">
        <h2>Upload invoice</h2>
        <button type="button" disabled={busy} onClick={close} aria-label="Close">
          <X />
        </button>
      </div>
      <label
        className="drop"
        onDrop={(e) => {
          e.preventDefault();
          setChosen(e.dataTransfer.files[0]);
        }}
        onDragOver={(e) => e.preventDefault()}
      >
        <FileUp size={32} />
        <strong>{chosen?.name || "Drop a document or browse files"}</strong>
        <small>PDF, JPEG or PNG · 3 MiB maximum · 10 pages</small>
        <input
          disabled={busy}
          type="file"
          accept=".pdf,.png,.jpeg,.jpg"
          onChange={(e) => setChosen(e.target.files?.[0] || null)}
        />
      </label>
      {chosen && chosen.size > 3145728 ? (
        <p role="alert">File too large. Choose a document up to 3 MiB.</p>
      ) : (
        chosen &&
        url &&
        (chosen.type === "application/pdf" ? (
          <iframe title="File preview" sandbox="" src={url} />
        ) : ["image/png", "image/jpeg"].includes(chosen.type) ? (
          <img className="thumb" src={url} alt="Selected invoice" />
        ) : null)
      )}
      {error && <p role="alert">{error}</p>}
      <div className="actions">
        <button type="button" disabled={busy} onClick={close}>
          Cancel
        </button>
        <button
          type="button"
          className="primary"
          disabled={busy || !chosen || chosen.size > 3145728}
          onClick={send}
        >
          {busy ? "Submitting…" : "Process invoice"}
          <ArrowUpRight />
        </button>
      </div>
    </dialog>
  );
}
export default function Home() {
  const [id, setId] = useState(""),
    [items, setItems] = useState<JobSummary[]>([]),
    [filter, setFilter] = useState("All"),
    [search, setSearch] = useState(""),
    [cursor, setCursor] = useState<string | null>(null),
    [loadingOlder, setLoadingOlder] = useState(false);
  const requestedPages = useRef(1);
  const loadedPages = useRef(1);
  const oldestLoaded = useRef<string | undefined>(undefined);
  const [intake, setIntake] = useState<File | null | undefined>(),
    [error, setError] = useState(""),
    [ready, setReady] = useState(false),
    [job, setJob] = useState<Job | null>(null);
  // Keep unsaved changes only in this mounted session, never in shared storage.
  const [drafts] = useState(() => new Map<string, Draft>());
  const [active, setActive] = useState(!cloud);
  useEffect(() => {
    if (cloud)
      session()
        .then(setActive)
        .catch((e) => setError(errorText(e)));
  }, []);
  const [refresh, setRefresh] = useState(0);
  const reload = useCallback(() => setRefresh((n) => n + 1), []);
  useEffect(() => {
    function update() {
      setId(/^[a-f0-9-]{36}$/.test(location.hash.slice(1)) ? location.hash.slice(1) : "");
      setJob(null);
      setError("");
    }
    update();
    window.addEventListener("hashchange", update);
    return () => window.removeEventListener("hashchange", update);
  }, []);
  useEffect(() => {
    if (!active) return;
    let live = true,
      timer: number,
      delay = 700;
    async function fetchJobs() {
      if (refresh > 0 && live) setError("");
      try {
        let pending = false;
        if (id) {
          const j = await request<Job>("/" + id);
          if (!live) return;
          setJob(j);
          pending = !!j.retry_after;
        } else {
          // Refresh a complete window, including pending jobs beyond page one.
          // Keep the old boundary if new arrivals shift the cursor between polls.
          const windowRows = new Map<string, JobSummary>();
          const boundary = oldestLoaded.current;
          const depth = requestedPages.current;
          let next: string | null = null;
          let pages = 0;
          do {
            const part: History = await request<History>(
              "?limit=50" + (next ? "&cursor=" + encodeURIComponent(next) : ""),
            );
            if (!live) return;
            for (const row of part.items) windowRows.set(row.job_id, row);
            next = part.cursor;
            pages++;
          } while (next && (pages < depth || (boundary && !windowRows.has(boundary))));
          const rows = Array.from(windowRows.values());
          if (depth > 1) oldestLoaded.current = rows.at(-1)?.job_id;
          loadedPages.current = pages;
          setItems(rows);
          setCursor(next);
          setLoadingOlder(false);
          pending = rows.some((j) => j.retry_after);
        }
        setError("");
        setReady(true);
        if (pending) {
          timer = window.setTimeout(fetchJobs, delay);
          delay = Math.min(delay * 1.5, 6000);
        }
      } catch (e) {
        if (live) {
          setLoadingOlder(false);
          setError(errorText(e));
        }
      }
    }
    fetchJobs();
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [id, refresh, active]);
  async function sample() {
    try {
      const res = await fetch("/clean.pdf");
      if (!res.ok) throw new Error("Sample unavailable");
      setIntake(new File([await res.blob()], "Sample • Office order.pdf", { type: "application/pdf" }));
    } catch (e) {
      setError(errorText(e));
    }
  }
  const tabs = ["All", "NEEDS_REVIEW", "COMPLETED", "Processing", "FAILED"];
  const match = (j: JobSummary, t: string) =>
    t === "All" || j.status === t || (t === "Processing" && j.retry_after);
  const filtered = items.filter(
    (j) =>
      match(j, filter) &&
      [j.name, j.result?.InvoiceID, j.result?.Vendor]
        .join(" ")
        .toLowerCase()
        .includes(search.toLowerCase()),
  );
  if (!active)
    return (
      <main>
        <section className="intro">
          <h1>Ledgerleaf</h1>
          <h2>Private review workspace</h2>
          <p>Sign in to view invoices in the approved sandbox.</p>
          {error && <p role="alert">{error}</p>}
          <button
            type="button"
            className="primary"
            onClick={() => signIn().catch((e) => setError(errorText(e)))}
          >
            Sign in
          </button>
        </section>
      </main>
    );
  return (
    <>
      <header>
        <nav>
          <a className="brand" href="/">
            <span>
              <Leaf size={22} />
            </span>
            Ledgerleaf
          </a>
          <span className="rule" />
          <span className="navTitle">Accounts payable</span>
          <span className="grow" />
          <span className="mode">
            {cloud ? (
              <>
                <span>Live AWS</span>
                <button type="button" onClick={signOut}>
                  Sign out
                </button>
              </>
            ) : (
              <>
                <CloudOff /> Local offline
              </>
            )}
          </span>
        </nav>
      </header>
      <main>
        {error && (
          <p role="alert">
            {error}{" "}
            <button type="button" onClick={reload}>
              Reconnect
            </button>
          </p>
        )}
        {id ? (
          <>
            <a href="/" className="back">
              <ArrowLeft /> Invoice inbox
            </a>
            {job ? (
              <Detail
                key={job.job_id + "/" + job.version}
                drafts={drafts}
                job={job}
                reload={reload}
                badge={<Badge status={job.status} />}
              />
            ) : (
              !error && <p>Loading invoice…</p>
            )}
          </>
        ) : (
          <>
            <section className="intro spread">
              <div>
                <span className="eyebrow">Review workspace</span>
                <h1>Invoice inbox</h1>
              </div>
              <div className="actions">
                <button type="button" onClick={sample}>
                  <FileText />
                  Try a sample
                </button>
                <button type="button" className="primary" onClick={() => setIntake(null)}>
                  <Upload />
                  Upload invoice
                </button>
              </div>
            </section>
            <div className="queue">
              <div className="tools spread">
                <div className="tabs">
                  {tabs.map((t) => (
                    <button
                      type="button"
                      key={t}
                      aria-pressed={filter === t}
                      onClick={() => setFilter(t)}
                    >
                      {t === "All" ? "All invoices" : badgeText(t)}{" "}
                      <b>{items.filter((j) => match(j, t)).length}</b>
                    </button>
                  ))}
                </div>
                <label className="search">
                  <Search />
                  <input
                    aria-label="Search invoices"
                    placeholder="Search vendor or reference"
                    type="search"
                    value={search}
                    onChange={(e) => setSearch(e.target.value)}
                  />
                </label>
              </div>
              <div className="grid labels">
                <span>Vendor / reference</span>
                <span>Status</span>
                <span>Review reason</span>
                <span>Received</span>
                <span>Total</span>
                <span />
              </div>
              {filtered.map((j) => (
                <a className="grid row" key={j.job_id} href={"#" + j.job_id}>
                  <span className="identity">
                    <span className="file">
                      <FileText />
                    </span>
                    <span>
                      <strong>{j.result?.Vendor || j.name}</strong>
                      <small>
                        {j.name.startsWith("Sample") && "Sample · "}
                        {j.result?.InvoiceID || j.name}
                      </small>
                    </span>
                  </span>
                  <span>
                    <Badge status={j.status} />
                  </span>
                  <span className="reason">
                    {j.duplicate && <Copy />}
                    {j.error ? (
                      label(j.error)
                    ) : j.result?.Issues[0] ? (
                      label(j.result.Issues[0])
                    ) : j.status === "COMPLETED" ? (
                      <>
                        <CheckCircle2 />
                        Reconciled
                      </>
                    ) : (
                      <>
                        <LoaderCircle className="spin" />
                        In progress
                      </>
                    )}
                  </span>
                  <span className="date">{shortDate(j.created)}</span>
                  <strong className="amount">
                    {j.result?.InvoicePostTaxTotals
                      ? j.result.Currency + " " + j.result.InvoicePostTaxTotals
                      : "—"}
                  </strong>
                  <ChevronRight />
                </a>
              ))}
              {!filtered.length && (
                <div className="empty">
                  <Inbox size={40} />
                  <h2>
                    {ready
                      ? items.length
                        ? "No matching invoices"
                        : "Your inbox is empty"
                      : "Connecting…"}
                  </h2>
                  <p>
                    {items.length
                      ? "Change the status or search term."
                      : "Upload a synthetic invoice or try the sample to see its source and tax decisions."}
                  </p>
                </div>
              )}
              <div className="spread foot">
                <span>
                  {filtered.length} shown · {items.length} loaded
                </span>
                {cursor && (
                  <button
                    type="button"
                    disabled={loadingOlder}
                    onClick={() => {
                      setLoadingOlder(true);
                      requestedPages.current = loadedPages.current + 1;
                      reload();
                    }}
                  >
                    {loadingOlder ? "Loading…" : "Load older invoices"}
                  </button>
                )}
              </div>
            </div>
            <footer>Fictional tax policy · Synthetic documents only</footer>
          </>
        )}
        {intake !== undefined && (
          <Intake
            file={intake}
            close={() => setIntake(undefined)}
            done={(key) => {
              setIntake(undefined);
              location.hash = key;
            }}
          />
        )}
      </main>
    </>
  );
}
